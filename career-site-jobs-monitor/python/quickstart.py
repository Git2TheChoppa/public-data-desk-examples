"""Greenhouse, Lever & Ashby Jobs Scraper and New-Job Monitor: quickstart for the Apify Actor alaska-offgrid/career-site-jobs-monitor.

Built by Public Data Desk. Install: pip install apify-client
Set APIFY_TOKEN in your environment (Apify Console > Settings > API & Integrations).
"""
import os
from apify_client import ApifyClient

client = ApifyClient(os.environ["APIFY_TOKEN"])

run_input = {
    "companies": [
        "stripe",
        "https://jobs.lever.co/spotify",
        "ramp.com",
        "workable:huggingface"
    ],
    "keywords": [
        "engineer"
    ],
    "remoteOnly": False,
    "maxItemsPerCompany": 15,
    "includeDescription": False
}

run = client.actor("alaska-offgrid/career-site-jobs-monitor").call(run_input=run_input)
dataset_id = run["defaultDatasetId"] if isinstance(run, dict) else run.default_dataset_id

for item in client.dataset(dataset_id).iterate_items():
    print(item.get("company"), "|", item.get("title"), "|", item.get("location"), "|", item.get("salaryText"), "|", item.get("jobUrl"))
