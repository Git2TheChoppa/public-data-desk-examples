#!/usr/bin/env python3
# Run one of the additional Public Data Desk Actors using its saved input.
import argparse
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))

def main():
    with open(os.path.join(BASE, "actor-catalog-inputs.json"), encoding="utf-8") as f:
        inputs = json.load(f)
    parser = argparse.ArgumentParser(description='Run an additional Public Data Desk Actor using its saved input.')
    parser.add_argument("actor", nargs="?", choices=sorted(inputs))
    parser.add_argument("--list", action="store_true", help="List available Actors")
    parser.add_argument("--dry-run", action="store_true", help="Show the request without starting a run")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--max-charge", default="0.10")
    args = parser.parse_args()
    if args.list:
        print(chr(10).join(sorted(inputs)))
        return 0
    if not args.actor:
        parser.error("choose an Actor or use --list")
    cmd = [sys.executable, os.path.join(BASE, "..", "examples", "apify_quickstart.py"),
           "--actor", args.actor, "--input", json.dumps(inputs[args.actor]),
           "--limit", str(args.limit), "--max-charge", args.max_charge]
    if args.dry_run:
        cmd.append("--dry-run")
    return subprocess.call(cmd)

if __name__ == "__main__":
    sys.exit(main())
