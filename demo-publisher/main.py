import dataclasses
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import requests as http_requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from jwt import exceptions as jwt_exc

import cache
import jwt_verify

# ── Config ────────────────────────────────────────────────────────────────────

CLEARINGHOUSE_URL = os.environ.get("CLEARINGHOUSE_URL", "http://localhost:8080")
PORT = int(os.environ.get("PORT", "8081"))

# Add scraper to path so we can import extractor / benchmark / schema
_SCRAPER_DIR = Path(__file__).resolve().parent.parent / "scraper"
if str(_SCRAPER_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRAPER_DIR))

from extractor import extract          # noqa: E402
from benchmark import run_benchmark    # noqa: E402

# ── App ───────────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    jwt_verify.init(CLEARINGHOUSE_URL)
    print(f"[demo-publisher] clearinghouse={CLEARINGHOUSE_URL}")
    print(f"[demo-publisher] scraper path={_SCRAPER_DIR}")
    yield


app = FastAPI(
    title="MLTP Demo Publisher",
    description="Serves the same URL as raw HTML or structured MLTP JSON based on Accept header + JWT",
    version="1.0.0",
    lifespan=lifespan,
)

# ── Auth helper ───────────────────────────────────────────────────────────────

def _require_jwt(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing_jwt")
    token = auth.removeprefix("Bearer ").strip()
    try:
        return jwt_verify.verify(token)
    except jwt_exc.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="jwt_expired")
    except jwt_exc.InvalidTokenError as e:
        raise HTTPException(status_code=401, detail=f"invalid_jwt: {e}")


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/fetch")
async def fetch(url: str, request: Request):
    if not url:
        raise HTTPException(status_code=400, detail="url parameter required")

    accept = request.headers.get("Accept", "")
    wants_mltp = "application/mltp+json" in accept

    if not wants_mltp:
        # Proxy raw HTML — no auth required, just like a browser
        try:
            proxied = http_requests.get(
                url,
                timeout=15,
                headers={"User-Agent": "Mozilla/5.0 (compatible; MLTP-Demo/1.0)"},
                stream=True,
            )
            proxied.raise_for_status()
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"upstream fetch failed: {e}")
        content_type = proxied.headers.get("Content-Type", "text/html")
        return Response(content=proxied.content, media_type=content_type)

    # MLTP path — JWT required
    jwt_payload = _require_jwt(request)
    tier = jwt_payload.get("tier", "basic")

    # Cache hit
    entry = cache.get(url)
    if entry:
        print(f"[fetch] CACHE HIT  url={url}  mltp={len(json.dumps(entry.payload_dict))}B")
        return _mltp_response(entry.payload_dict, entry.html_bytes)

    # Cache miss — scrape
    try:
        payload, html_bytes = extract(url)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"extraction failed: {e}")

    payload_dict = payload.to_dict()
    mltp_bytes = len(json.dumps(payload_dict).encode())
    cache.set(url, payload_dict, html_bytes)

    reduction = html_bytes / mltp_bytes if mltp_bytes else 0
    print(
        f"[fetch] url={url}  html={html_bytes:,}B  mltp={mltp_bytes:,}B  "
        f"reduction={reduction:.1f}x  tier={tier}"
    )
    return _mltp_response(payload_dict, html_bytes)


def _mltp_response(payload_dict: dict, html_bytes: int) -> JSONResponse:
    mltp_bytes = len(json.dumps(payload_dict).encode())
    reduction = round(html_bytes / mltp_bytes, 1) if mltp_bytes else 0
    return JSONResponse(
        content=payload_dict,
        media_type="application/mltp+json",
        headers={
            "X-MLTP-Version": "1.0",
            "X-MLTP-HTML-Bytes": str(html_bytes),
            "X-MLTP-MLTP-Bytes": str(mltp_bytes),
            "X-MLTP-Size-Reduction": f"{reduction}x",
        },
    )


@app.get("/benchmark")
async def benchmark(url: str, request: Request):
    if not url:
        raise HTTPException(status_code=400, detail="url parameter required")
    _require_jwt(request)
    try:
        result = run_benchmark(url, trials=3)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"benchmark failed: {e}")
    return JSONResponse(content=dataclasses.asdict(result))


@app.get("/health")
async def health():
    return {"status": "ok", "cache_size": cache.size()}
