import json
import statistics
import time
import tracemalloc
from dataclasses import dataclass

from bs4 import BeautifulSoup

from extractor import extract, fetch_html


@dataclass
class TrialResult:
    html_bytes: int
    html_parse_ms: float
    html_parse_mb: float
    mltp_bytes: int
    mltp_marshal_ms: float
    mltp_marshal_mb: float
    title: str
    section_count: int
    token_count: int
    content_hash: str
    author_count: int
    entity_count: int
    topics: list[str]


@dataclass
class BenchmarkResult:
    url: str
    trials: int
    html_bytes: int
    html_parse_ms: float
    html_parse_mb: float
    mltp_bytes: int
    mltp_marshal_ms: float
    mltp_marshal_mb: float
    size_reduction: float
    speed_improvement: float
    title: str
    section_count: int
    token_count: int
    content_hash: str
    author_count: int
    entity_count: int
    topics: list[str]


def _run_trial(url: str) -> TrialResult:
    raw_bytes, html_text = fetch_html(url)
    html_bytes = len(raw_bytes)

    # Measure HTML parse
    tracemalloc.start()
    t0 = time.perf_counter()
    soup = BeautifulSoup(html_text, "lxml")
    html_parse_ms = (time.perf_counter() - t0) * 1000
    _, html_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    html_parse_mb = html_peak / (1024 * 1024)

    # Re-use extractor (soup already parsed; re-call extract for clean payload)
    payload, _ = extract(url)

    # Measure MLTP marshal
    tracemalloc.start()
    t0 = time.perf_counter()
    mltp_json = json.dumps(payload.to_dict(), ensure_ascii=False)
    mltp_marshal_ms = (time.perf_counter() - t0) * 1000
    _, mltp_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    mltp_marshal_mb = mltp_peak / (1024 * 1024)

    mltp_bytes = len(mltp_json.encode("utf-8"))

    return TrialResult(
        html_bytes=html_bytes,
        html_parse_ms=html_parse_ms,
        html_parse_mb=html_parse_mb,
        mltp_bytes=mltp_bytes,
        mltp_marshal_ms=mltp_marshal_ms,
        mltp_marshal_mb=mltp_marshal_mb,
        title=payload.content.title,
        section_count=len(payload.content.sections),
        token_count=payload.meta.token_count,
        content_hash=payload.meta.content_hash,
        author_count=len(payload.content.authors),
        entity_count=len(payload.content.entities),
        topics=payload.content.topics,
    )


def run_benchmark(url: str, trials: int = 3) -> BenchmarkResult:
    results = [_run_trial(url) for _ in range(trials)]

    html_bytes = int(statistics.median(r.html_bytes for r in results))
    html_parse_ms = statistics.median(r.html_parse_ms for r in results)
    html_parse_mb = statistics.median(r.html_parse_mb for r in results)
    mltp_bytes = int(statistics.median(r.mltp_bytes for r in results))
    mltp_marshal_ms = statistics.median(r.mltp_marshal_ms for r in results)
    mltp_marshal_mb = statistics.median(r.mltp_marshal_mb for r in results)

    size_reduction = html_bytes / mltp_bytes if mltp_bytes else 0
    speed_improvement = html_parse_ms / mltp_marshal_ms if mltp_marshal_ms else 0

    last = results[-1]
    return BenchmarkResult(
        url=url,
        trials=trials,
        html_bytes=html_bytes,
        html_parse_ms=round(html_parse_ms, 2),
        html_parse_mb=round(html_parse_mb, 2),
        mltp_bytes=mltp_bytes,
        mltp_marshal_ms=round(mltp_marshal_ms, 3),
        mltp_marshal_mb=round(mltp_marshal_mb, 3),
        size_reduction=round(size_reduction, 1),
        speed_improvement=round(speed_improvement, 1),
        title=last.title,
        section_count=last.section_count,
        token_count=last.token_count,
        content_hash=last.content_hash,
        author_count=last.author_count,
        entity_count=last.entity_count,
        topics=last.topics,
    )


def print_report(r: BenchmarkResult):
    print(f"\n{'='*22} MLTP Benchmark {'='*22}")
    print(f"URL:    {r.url}")
    print(f"Trials: {r.trials} (median reported)\n")

    print("--- Payload Size ---")
    print(f"HTML raw bytes:    {r.html_bytes:>12,}")
    print(f"MLTP JSON bytes:   {r.mltp_bytes:>12,}")
    print(f"Size reduction:    {r.size_reduction:>11.1f}x\n")

    print("--- Parse / Marshal Time ---")
    print(f"HTML DOM parse:    {r.html_parse_ms:>10.1f} ms  (peak: {r.html_parse_mb:.2f} MB)")
    print(f"MLTP JSON marshal: {r.mltp_marshal_ms:>10.3f} ms  (peak: {r.mltp_marshal_mb:.3f} MB)")
    print(f"Speed improvement: {r.speed_improvement:>10.1f}x\n")

    print("--- Content ---")
    print(f"Title:       {r.title}")
    print(f"Sections:    {r.section_count}")
    print(f"Token count: ~{r.token_count:,}")
    print(f"Hash:        {r.content_hash[:30]}...\n")

    print("--- Extraction ---")
    print(f"Authors:  {r.author_count}")
    print(f"Entities: {r.entity_count}")
    print(f"Topics:   {r.topics}")
    print("=" * 59)
