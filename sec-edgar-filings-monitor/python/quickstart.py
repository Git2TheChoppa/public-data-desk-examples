"""SEC EDGAR Filings & Insider Trading (Form 4, 10-K, 8-K, XBRL): quickstart for the Apify Actor alaska-offgrid/sec-edgar-filings-monitor.

Built by Public Data Desk. Install: pip install apify-client
Set APIFY_TOKEN in your environment (Apify Console > Settings > API & Integrations).
"""
import os
from apify_client import ApifyClient

client = ApifyClient(os.environ["APIFY_TOKEN"])

run_input = {
    "tickers": [
        "AAPL",
        "NVDA"
    ],
    "formTypes": [
        "4",
        "8-K",
        "10-K",
        "10-Q"
    ],
    "maxFilingsPerCompany": 10,
    "parseForm4Transactions": True,
    "includeKeyFinancials": True
}

run = client.actor("alaska-offgrid/sec-edgar-filings-monitor").call(run_input=run_input)
dataset_id = run["defaultDatasetId"] if isinstance(run, dict) else run.default_dataset_id

for item in client.dataset(dataset_id).iterate_items():
    if item.get("isForm4"):
        print(item["ticker"], item["filingDate"], item.get("reportingOwnerName"), item.get("officerTitle"),
              "bought $", item.get("openMarketValueBoughtUsd"), "sold $", item.get("openMarketValueSoldUsd"))
    else:
        print(item["ticker"], item["form"], item["filingDate"], item.get("itemDescriptions"), item.get("filingUrl"))
