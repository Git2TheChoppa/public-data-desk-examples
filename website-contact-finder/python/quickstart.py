"""Contact Details Scraper & Email Extractor: quickstart for the Apify Actor alaska-offgrid/website-contact-finder.

Built by Public Data Desk. Install: pip install apify-client
Set APIFY_TOKEN in your environment (Apify Console > Settings > API & Integrations).
"""
import os
from apify_client import ApifyClient

client = ApifyClient(os.environ["APIFY_TOKEN"])

run_input = {
    "urls": [
        "basecamp.com",
        "gymshark.com",
        "allbirds.com"
    ],
    "maxPagesPerSite": 5,
    "checkMx": true
}

run = client.actor("alaska-offgrid/website-contact-finder").call(run_input=run_input)
dataset_id = run["defaultDatasetId"] if isinstance(run, dict) else run.default_dataset_id

for item in client.dataset(dataset_id).iterate_items():
    print(item.get("domain"), "|", ", ".join(item.get("emails") or []), "|", ", ".join(item.get("phones") or []))
