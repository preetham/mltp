import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

import crypto
import registry
from models import (
    HealthResponse,
    JWKSResponse,
    PubkeyResponse,
    RegisterRequest,
    RegisterResponse,
    SettleRequest,
    SettleResponse,
)

_DATA_DIR = Path(os.environ.get("DATA_DIR", "."))
_SETTLEMENTS_FILE = _DATA_DIR / "settlements.jsonl"


@asynccontextmanager
async def lifespan(app: FastAPI):
    crypto.init_keys()
    yield


app = FastAPI(
    title="MLTP Clearinghouse",
    description="JWT issuance and settlement service for the MLTP protocol",
    version="1.0.0",
    lifespan=lifespan,
)


@app.post("/register", response_model=RegisterResponse)
async def register(req: RegisterRequest):
    client_id = "mltp-client-" + uuid.uuid4().hex[:12]
    token, expires_at = crypto.issue_jwt(client_id, req.tier.value, req.billing_email)

    registry.register_client(
        client_id=client_id,
        client_name=req.client_name,
        billing_email=req.billing_email,
        tier=req.tier.value,
        registered_at=datetime.now(timezone.utc),
        expires_at=expires_at,
        jwt=token,
    )

    print(f"[register] {client_id}  tier={req.tier.value}  client={req.client_name!r}")
    return RegisterResponse(
        client_id=client_id,
        jwt=token,
        expires_at=expires_at.isoformat(),
    )


@app.post("/settle", response_model=SettleResponse)
async def settle(req: SettleRequest):
    settlement_id = str(uuid.uuid4())
    accepted = 0
    rejected = 0

    with _SETTLEMENTS_FILE.open("a") as f:
        for log in req.logs:
            if not registry.client_exists(log.client_id):
                print(f"[settle] REJECTED unknown client_id={log.client_id}")
                rejected += 1
                continue
            entry = {
                "settlement_id": settlement_id,
                "timestamp": log.timestamp,
                "client_id": log.client_id,
                "publisher_id": log.publisher_id,
                "content_hash": log.content_hash,
                "token_count": log.token_count,
            }
            f.write(json.dumps(entry) + "\n")
            accepted += 1

    print(f"[settle] settlement_id={settlement_id}  accepted={accepted}  rejected={rejected}")
    return SettleResponse(
        accepted=accepted,
        rejected=rejected,
        settlement_id=settlement_id,
    )


@app.get("/.well-known/jwks.json", response_model=JWKSResponse)
async def jwks():
    return crypto.get_jwks()


@app.get("/pubkey", response_model=PubkeyResponse)
async def pubkey():
    return PubkeyResponse(
        algorithm="ES256",
        public_key=crypto.get_public_key_pem(),
    )


@app.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(
        status="ok",
        registered_clients=registry.client_count(),
    )
