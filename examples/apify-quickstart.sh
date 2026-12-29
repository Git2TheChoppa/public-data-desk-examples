#!/usr/bin/env bash
# Run a Public Data Desk Apify Actor with curl and print the dataset.
# Built by Public Data Desk <hello@publicdatadesk.com>.
set -euo pipefail

ACTOR="https://api.apify.com/v2/acts/alaska-offgrid~sec-edgar-filings-monitor"
URL="$ACTOR/run-sync-get-dataset-items?maxItems=2&maxTotalChargeUsd=0.10&clean=true"
INPUT='{"tickers":["AAPL"],"formTypes":["4"],"maxFilingsPerCompany":2,"parseForm4Transactions":true,"includeKeyFinancials":false}'

if [[ "${1:-}" == "--dry-run" ]]; then
  printf 'POST %s\n%s\n' "$URL" "$INPUT"
  exit 0
elif [[ $# -gt 0 ]]; then
  echo "Usage: $0 [--dry-run]" >&2
  exit 2
fi

: "${APIFY_TOKEN:?Set APIFY_TOKEN first (Apify Console > Settings > API & Integrations).}"

curl --fail-with-body --silent --show-error --max-time 310 -X POST "$URL" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -H "User-Agent: Public Data Desk <hello@publicdatadesk.com>" \
  --data "$INPUT"
