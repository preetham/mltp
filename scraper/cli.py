#!/usr/bin/env python3
import argparse
import json
import sys
from dataclasses import asdict

from benchmark import BenchmarkResult, print_report, run_benchmark
from extractor import extract


def main():
    parser = argparse.ArgumentParser(
        description="Fetch a URL, convert to MLTP JSON, optionally benchmark.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python cli.py --url https://en.wikipedia.org/wiki/RSS --out rss.mltp.json
  python cli.py --url https://en.wikipedia.org/wiki/RSS --benchmark
  python cli.py --url https://en.wikipedia.org/wiki/RSS --benchmark --json
        """,
    )
    parser.add_argument("--url", required=True, help="URL to fetch and convert")
    parser.add_argument("--out", metavar="FILE", help="Write MLTP JSON to file")
    parser.add_argument("--benchmark", action="store_true", help="Run 3-trial benchmark")
    parser.add_argument("--trials", type=int, default=3, help="Number of benchmark trials (default: 3)")
    parser.add_argument("--json", action="store_true", help="Output benchmark result as JSON")
    args = parser.parse_args()

    if args.benchmark:
        result = run_benchmark(args.url, trials=args.trials)
        if args.json:
            print(json.dumps(asdict(result), indent=2))
        else:
            print_report(result)
        if args.out:
            # Also write the MLTP payload when --out is combined with --benchmark
            payload, _ = extract(args.url)
            _write_payload(payload, args.out)
    else:
        payload, html_bytes = extract(args.url)
        mltp_json = json.dumps(payload.to_dict(), indent=2, ensure_ascii=False)
        mltp_bytes = len(mltp_json.encode("utf-8"))

        if args.out:
            _write_payload(payload, args.out)
            print(f"Written: {args.out} ({mltp_bytes:,} bytes vs {html_bytes:,} HTML bytes — {html_bytes/mltp_bytes:.1f}x smaller)")
        else:
            print(mltp_json)


def _write_payload(payload, path: str):
    mltp_json = json.dumps(payload.to_dict(), indent=2, ensure_ascii=False)
    with open(path, "w", encoding="utf-8") as f:
        f.write(mltp_json)


if __name__ == "__main__":
    main()
