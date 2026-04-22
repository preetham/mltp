"""
End-to-end validation against the live deployed stack.

Measures per site:
  - HTML bytes (raw origin size)
  - MLTP bytes (structured payload size)
  - Size reduction (from X-MLTP-Size-Reduction header)
  - Cache MISS latency  (first fetch, cold)
  - Cache HIT latency   (subsequent fetches, n=10)

Also measures:
  - Edge-to-edge cache HIT latency distribution (n=20, single URL)

Run:
  cd mltp/scraper && .venv/bin/python results/e2e_test.py
"""

import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

# ── Config ────────────────────────────────────────────────────────────────────

CLEARINGHOUSE  = "https://mltp-clearinghouse.fly.dev"
EDGE_WORKER    = "https://mltp-edge.code-3b6.workers.dev"
HIT_TRIALS     = 10
HIT_TRIALS_DEEP = 20   # deeper distribution on single URL

SITES = [
    {
        "id": "wikipedia_rss",
        "label": "Wikipedia (RSS)",
        "url": "https://en.wikipedia.org/wiki/RSS",
        "category": "encyclopedia",
    },
    {
        "id": "wikipedia_llm",
        "label": "Wikipedia (LLM)",
        "url": "https://en.wikipedia.org/wiki/Large_language_model",
        "category": "encyclopedia",
    },
    {
        "id": "techcrunch",
        "label": "TechCrunch",
        "url": "https://techcrunch.com/2026/04/21/spacex-is-working-with-cursor-and-has-an-option-to-buy-the-startup-for-60-billion/",
        "category": "news",
    },
    {
        "id": "dailymail",
        "label": "Daily Mail",
        "url": "https://www.dailymail.co.uk/lifestyle/article-15685913/professor-one-word-ai-students-essays.html",
        "category": "news",
    },
    {
        "id": "stackoverflow",
        "label": "Stack Overflow",
        "url": "https://stackoverflow.com/questions/11227809/why-is-processing-a-sorted-array-faster-than-processing-an-unsorted-array",
        "category": "developer_qa",
    },
    {
        "id": "target",
        "label": "Target",
        "url": "https://www.target.com/p/apple-airpods-pro-2nd-generation/-/A-85978622",
        "category": "ecommerce",
    },
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def register_client(name: str) -> str:
    r = requests.post(f"{CLEARINGHOUSE}/register", json={
        "client_name": name,
        "billing_email": "e2e@test.com",
        "tier": "basic",
    }, timeout=10)
    r.raise_for_status()
    return r.json()["jwt"]


def fetch_mltp(jwt: str, url: str, timeout: int = 60) -> tuple[float, requests.structures.CaseInsensitiveDict]:
    """Returns (elapsed_ms, response_headers)."""
    t0 = time.perf_counter()
    r = requests.get(
        f"{EDGE_WORKER}/fetch",
        params={"url": url},
        headers={
            "Accept": "application/mltp+json",
            "Authorization": f"Bearer {jwt}",
        },
        timeout=timeout,
    )
    elapsed = (time.perf_counter() - t0) * 1000
    r.raise_for_status()
    return elapsed, r.headers


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("=== MLTP E2E Validation (live stack) ===\n")
    print(f"  Clearinghouse : {CLEARINGHOUSE}")
    print(f"  Edge worker   : {EDGE_WORKER}\n")

    # Verify stack is up
    try:
        requests.get(f"{CLEARINGHOUSE}/health", timeout=5).raise_for_status()
        requests.get(f"{EDGE_WORKER}/health", timeout=5).raise_for_status()
    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    jwt = register_client("e2e-tester")
    print(f"Registered test client.\n")

    results = []

    # ── Per-site: cache MISS then HIT ────────────────────────────────────────
    for site in SITES:
        print(f"--- {site['label']} ---")

        # Cache MISS (first fetch)
        print(f"  MISS  ", end="", flush=True)
        try:
            miss_ms, headers = fetch_mltp(jwt, site["url"], timeout=90)
        except Exception as e:
            print(f"FAILED: {e}")
            results.append({"id": site["id"], "error": str(e)})
            continue

        html_bytes  = int(headers.get("x-mltp-html-bytes", 0))
        mltp_bytes  = int(headers.get("x-mltp-mltp-bytes", 0))
        reduction   = headers.get("x-mltp-size-reduction", "?")
        print(f"{miss_ms:.0f}ms  html={html_bytes:,}B  mltp={mltp_bytes:,}B  reduction={reduction}")

        # Cache HITs
        print(f"  HITs  ", end="", flush=True)
        hit_times = []
        for _ in range(HIT_TRIALS):
            try:
                ms, _ = fetch_mltp(jwt, site["url"])
                hit_times.append(ms)
                print(".", end="", flush=True)
            except Exception as e:
                print(f"x", end="", flush=True)
        print()

        h_median = round(statistics.median(hit_times), 1) if hit_times else None
        h_p95    = round(sorted(hit_times)[int(len(hit_times) * 0.95)], 1) if hit_times else None
        print(f"  HIT median={h_median}ms  p95={h_p95}ms\n")

        results.append({
            "id": site["id"],
            "label": site["label"],
            "url": site["url"],
            "category": site["category"],
            "html_bytes": html_bytes,
            "mltp_bytes": mltp_bytes,
            "size_reduction": reduction,
            "cache_miss_ms": round(miss_ms, 1),
            "cache_hit_ms": {
                "all": [round(t, 1) for t in hit_times],
                "median": h_median,
                "p95": h_p95,
            },
        })

    # ── Deep cache HIT distribution (Wikipedia RSS, n=20) ────────────────────
    print(f"--- Deep cache HIT distribution (Wikipedia RSS, n={HIT_TRIALS_DEEP}) ---")
    deep_times = []
    for _ in range(HIT_TRIALS_DEEP):
        try:
            ms, _ = fetch_mltp(jwt, SITES[0]["url"])
            deep_times.append(ms)
            print(".", end="", flush=True)
        except Exception:
            print("x", end="", flush=True)
    print()

    deep_sorted = sorted(deep_times)
    deep_result = {
        "url": SITES[0]["url"],
        "n": len(deep_times),
        "median_ms": round(statistics.median(deep_times), 2),
        "p95_ms": round(deep_sorted[int(len(deep_sorted) * 0.95)], 2),
        "p99_ms": round(deep_sorted[int(len(deep_sorted) * 0.99)], 2),
        "min_ms": round(deep_sorted[0], 2),
        "max_ms": round(deep_sorted[-1], 2),
        "all_ms": [round(t, 1) for t in deep_times],
    }
    print(f"  median={deep_result['median_ms']}ms  p95={deep_result['p95_ms']}ms  p99={deep_result['p99_ms']}ms\n")

    # ── Summary table ─────────────────────────────────────────────────────────
    print("=" * 70)
    print(f"{'Site':<20} {'HTML':>10} {'MLTP':>10} {'Reduction':>10} {'MISS':>8} {'HIT p50':>8}")
    print("=" * 70)
    for r in results:
        if "error" in r:
            print(f"{r['id']:<20}  ERROR: {r['error']}")
            continue
        print(
            f"{r['label']:<20}"
            f"{r['html_bytes']:>10,}"
            f"{r['mltp_bytes']:>10,}"
            f"{r['size_reduction']:>10}"
            f"{r['cache_miss_ms']:>7.0f}ms"
            f"{r['cache_hit_ms']['median']:>7.1f}ms"
        )
    print()

    # ── Save ──────────────────────────────────────────────────────────────────
    output = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stack": {
            "clearinghouse": CLEARINGHOUSE,
            "edge_worker": EDGE_WORKER,
        },
        "note": (
            "Recipe sites (AllRecipes, BBC Good Food, Serious Eats) blocked Fly.io datacenter IPs "
            "during e2e testing. Recipe category benchmarked locally — see benchmark_evidence.json."
        ),
        "sites": results,
        "cache_hit_distribution": deep_result,
    }

    out = Path(__file__).parent / "e2e_evidence.json"
    out.write_text(json.dumps(output, indent=2))
    print(f"Saved to {out}")


if __name__ == "__main__":
    main()
