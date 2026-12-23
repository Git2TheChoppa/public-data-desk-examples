#!/usr/bin/env python3
"""Public Data Desk — Financial & B2B Intelligence CLI (pdd_intel.py).

Turnkey command-line interface for running all 5 Public Data Desk intelligence pipelines:
  - sec-form4:          SEC Form 4 insider trading & cluster-buy scanner
  - sec-8k:             SEC 8-K material events monitor
  - enrich-b2b:         Company contact extraction + email verification
  - podcast-transcribe: Podcast RSS & audio transcription (Whisper)
  - track-hiring:       Competitor Greenhouse/Lever/Ashby hiring signal tracker

Install: pip install apify-client
Usage:   export APIFY_TOKEN="your_token"
         python pdd_intel.py sec-form4 --tickers AAPL,NVDA --out form4.json
"""

import argparse
import csv
import json
import os
import sys
from typing import Any, Dict, List

try:
    from apify_client import ApifyClient
except ImportError:
    sys.exit("Missing dependency: run 'pip install apify-client'")


def get_client() -> ApifyClient:
    token = os.environ.get("APIFY_TOKEN")
    if not token:
        sys.exit("Error: set APIFY_TOKEN environment variable first.")
    return ApifyClient(token)


def run_actor(client: ApifyClient, actor_id: str, run_input: Dict[str, Any]) -> List[Dict[str, Any]]:
    run = client.actor(actor_id).call(run_input=run_input)
    dataset_id = run["defaultDatasetId"] if isinstance(run, dict) else run.default_dataset_id
    return list(client.dataset(dataset_id).iterate_items())


def write_output(rows: List[Dict[str, Any]], out_path: str | None) -> None:
    if not out_path:
        print(json.dumps(rows, indent=2, default=str))
        return
    if out_path.endswith(".csv"):
        if not rows:
            print("No rows returned; CSV not written.", file=sys.stderr)
            return
        keys = sorted({k for r in rows for k in r.keys()})
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            for r in rows:
                writer.writerow({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in r.items()})
    else:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2, default=str)
    print(f"Wrote {len(rows)} records to {out_path}", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description="Public Data Desk — Financial & B2B Intelligence CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("sec-form4", help="Fetch parsed SEC Form 4 insider transactions")
    p1.add_argument("--tickers", required=True, help="Comma-separated tickers, e.g. AAPL,NVDA")
    p1.add_argument("--max-per-company", type=int, default=10)
    p1.add_argument("--out", help="Output file (.json or .csv)")

    p2 = sub.add_parser("sec-8k", help="Fetch SEC 8-K material event filings")
    p2.add_argument("--tickers", required=True, help="Comma-separated tickers")
    p2.add_argument("--max-per-company", type=int, default=5)
    p2.add_argument("--out", help="Output file (.json or .csv)")

    p3 = sub.add_parser("enrich-b2b", help="Extract website contacts and verify emails")
    p3.add_argument("--domains", required=True, help="Comma-separated domains, e.g. basecamp.com,ramp.com")
    p3.add_argument("--max-pages", type=int, default=5)
    p3.add_argument("--out", help="Output file (.json or .csv)")

    p4 = sub.add_parser("podcast-transcribe", help="Transcribe podcast RSS feed or audio URLs")
    p4.add_argument("--urls", required=True, help="Comma-separated RSS feed or audio URLs")
    p4.add_argument("--max-episodes", type=int, default=1)
    p4.add_argument("--quality", default="fast", choices=["fast", "balanced", "accurate"])
    p4.add_argument("--out", help="Output file (.json or .csv)")

    p5 = sub.add_parser("track-hiring", help="Track competitor Greenhouse/Lever/Ashby career pages")
    p5.add_argument("--companies", required=True, help="Comma-separated company slugs or career URLs")
    p5.add_argument("--keywords", default="", help="Optional comma-separated keywords")
    p5.add_argument("--max-per-company", type=int, default=25)
    p5.add_argument("--out", help="Output file (.json or .csv)")

    args = parser.parse_args()
    client = get_client()

    if args.cmd == "sec-form4":
        rows = run_actor(client, "alaska-offgrid/sec-edgar-filings-monitor", {
            "tickers": [t.strip().upper() for t in args.tickers.split(",") if t.strip()],
            "formTypes": ["4"],
            "maxFilingsPerCompany": args.max_per_company,
            "parseForm4Transactions": True,
            "includeKeyFinancials": False,
        })
    elif args.cmd == "sec-8k":
        rows = run_actor(client, "alaska-offgrid/sec-edgar-filings-monitor", {
            "tickers": [t.strip().upper() for t in args.tickers.split(",") if t.strip()],
            "formTypes": ["8-K"],
            "maxFilingsPerCompany": args.max_per_company,
            "parseForm4Transactions": False,
            "includeKeyFinancials": True,
        })
    elif args.cmd == "enrich-b2b":
        domains = [d.strip() for d in args.domains.split(",") if d.strip()]
        contacts = run_actor(client, "alaska-offgrid/website-contact-finder", {
            "urls": domains,
            "maxPagesPerSite": args.max_pages,
            "checkMx": True,
        })
        all_emails = sorted({e.lower() for c in contacts for e in (c.get("emails") or [])})
        verified = {}
        if all_emails:
            ver_rows = run_actor(client, "alaska-offgrid/email-list-cleaner", {
                "emails": all_emails,
                "checkMx": True,
                "removeDuplicates": True,
                "onlyDeliverable": False,
            })
            verified = {str(v.get("email", "")).lower(): v for v in ver_rows}
        rows = []
        for c in contacts:
            clean_emails = [
                e for e in (c.get("emails") or [])
                if verified.get(e.lower(), {}).get("verdict") in ("deliverable", "valid")
            ]
            rows.append({
                "domain": c.get("domain") or c.get("url"),
                "verified_emails": clean_emails,
                "all_emails": c.get("emails") or [],
                "phones": c.get("phones") or [],
                "socials": c.get("socials") or {},
            })
    elif args.cmd == "podcast-transcribe":
        rows = run_actor(client, "alaska-offgrid/podcast-audio-transcriber", {
            "urls": [u.strip() for u in args.urls.split(",") if u.strip()],
            "maxEpisodesPerFeed": args.max_episodes,
            "quality": args.quality,
            "language": "en",
            "includeSegments": True,
            "includeSrt": True,
        })
    elif args.cmd == "track-hiring":
        kws = [k.strip() for k in args.keywords.split(",") if k.strip()]
        rows = run_actor(client, "alaska-offgrid/career-site-jobs-monitor", {
            "companies": [c.strip() for c in args.companies.split(",") if c.strip()],
            "keywords": kws,
            "remoteOnly": False,
            "maxItemsPerCompany": args.max_per_company,
            "includeDescription": False,
        })
    else:
        rows = []

    write_output(rows, args.out)


if __name__ == "__main__":
    main()
