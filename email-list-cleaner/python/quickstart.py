"""Email Verifier & List Cleaner: quickstart for the Apify Actor alaska-offgrid/email-list-cleaner.

Built by Public Data Desk. Install: pip install apify-client
Set APIFY_TOKEN in your environment (Apify Console > Settings > API & Integrations).
"""
import os
from apify_client import ApifyClient

client = ApifyClient(os.environ["APIFY_TOKEN"])

run_input = {
    "emails": [
        "jane.doe@gmial.com",
        "info@stripe.com",
        "john.smith@gmail.com",
        "test@mailinator.com"
    ],
    "checkMx": true,
    "removeDuplicates": true,
    "onlyDeliverable": false
}

run = client.actor("alaska-offgrid/email-list-cleaner").call(run_input=run_input)
dataset_id = run["defaultDatasetId"] if isinstance(run, dict) else run.default_dataset_id

for item in client.dataset(dataset_id).iterate_items():
    print(item.get("email"), "->", item.get("verdict"), item.get("score"), item.get("reasons"))
