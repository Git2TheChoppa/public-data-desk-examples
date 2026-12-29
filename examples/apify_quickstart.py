#!/usr/bin/env python3
"""Run a Public Data Desk Apify Actor and print its dataset as JSON.

Built by Public Data Desk <hello@publicdatadesk.com>.
Requires Python 3.9+ and uses only the standard library.

    export APIFY_TOKEN=...
    python3 examples/apify_quickstart.py --dry-run
    python3 examples/apify_quickstart.py
    python3 examples/apify_quickstart.py --actor web-page-to-markdown \
        --input '{"urls": ["https://example.com"]}'
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.apify.com/v2"
DEFAULT_ACTOR = "sec-edgar-filings-monitor"
DEFAULT_INPUT = {
    "tickers": ["AAPL"],
    "formTypes": ["4"],
    "maxFilingsPerCompany": 2,
    "parseForm4Transactions": True,
    "includeKeyFinancials": False,
}
TERMINAL = {"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"}


def request(method, path, token, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "Public Data Desk <hello@publicdatadesk.com>",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Apify API returned HTTP {error.code} for {method} {path}") from None


def main():
    parser = argparse.ArgumentParser(description="Run a Public Data Desk Apify Actor.")
    parser.add_argument("--actor", default=DEFAULT_ACTOR, help="Actor name, for example web-page-to-markdown")
    parser.add_argument("--input", help="Actor input as a JSON object; see the Actor page for its input schema")
    parser.add_argument("--limit", type=int, default=100, help="Maximum dataset items to print (1-1000)")
    parser.add_argument("--max-charge", default="0.10", help="Maximum charge for this run in USD (default: 0.10)")
    parser.add_argument("--timeout", type=int, default=600, help="Actor run timeout in seconds")
    parser.add_argument("--dry-run", action="store_true", help="Print the planned request without running the Actor")
    args = parser.parse_args()

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.actor):
        parser.error("--actor must be an Actor name such as sec-edgar-filings-monitor")
    if args.input is None and args.actor != DEFAULT_ACTOR:
        parser.error("--input is required when running another Actor")
    try:
        run_input = json.loads(args.input) if args.input is not None else DEFAULT_INPUT
        max_charge = float(args.max_charge)
    except ValueError:
        parser.error("--input must be valid JSON and --max-charge must be a number")
    if not isinstance(run_input, dict):
        parser.error("--input must be a JSON object")
    if not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    if not 0 < max_charge < float("inf"):
        parser.error("--max-charge must be a positive number")
    if args.timeout < 1:
        parser.error("--timeout must be positive")

    params = urllib.parse.urlencode({"maxItems": args.limit, "maxTotalChargeUsd": args.max_charge, "timeout": args.timeout})
    path = f"/acts/alaska-offgrid~{args.actor}/runs?{params}"
    if args.dry_run:
        print(json.dumps({"method": "POST", "url": API + path, "input": run_input}, indent=2))
        return 0

    token = os.environ.get("APIFY_TOKEN")
    if not token:
        raise RuntimeError("Set APIFY_TOKEN first (Apify Console > Settings > API & Integrations).")

    # Do not retry the start request: a retry could start a second paid run.
    run = request("POST", path, token, run_input)["data"]
    print(f"Started Apify run {run['id']}", file=sys.stderr)
    while run["status"] not in TERMINAL:
        run = request("GET", f"/actor-runs/{run['id']}?waitForFinish=30", token)["data"]
        if run["status"] not in TERMINAL:
            time.sleep(1)
    if run["status"] != "SUCCEEDED":
        raise RuntimeError(f"Apify run {run['id']} finished with status {run['status']}")

    items = request("GET", f"/datasets/{run['defaultDatasetId']}/items?clean=true&format=json&limit={args.limit}", token)
    print(json.dumps(items, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, urllib.error.URLError, TimeoutError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
