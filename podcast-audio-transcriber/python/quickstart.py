"""Audio Transcription: Video, MP3 & Podcast to Text: quickstart for the Apify Actor alaska-offgrid/podcast-audio-transcriber.

Built by Public Data Desk. Install: pip install apify-client
Set APIFY_TOKEN in your environment (Apify Console > Settings > API & Integrations).
"""
import os
from apify_client import ApifyClient

client = ApifyClient(os.environ["APIFY_TOKEN"])

run_input = {
    "urls": [
        "https://hackerpublicradio.org/hpr_mp3_rss.php"
    ],
    "maxEpisodesPerFeed": 1,
    "quality": "fast",
    "language": "en",
    "includeSegments": True,
    "includeSrt": True
}

run = client.actor("alaska-offgrid/podcast-audio-transcriber").call(run_input=run_input)
dataset_id = run["defaultDatasetId"] if isinstance(run, dict) else run.default_dataset_id

for item in client.dataset(dataset_id).iterate_items():
    print(item.get("title"), "|", item.get("language"), "|", item.get("durationSeconds"), "s |", item.get("wordCount"), "words")
    print((item.get("text") or "")[:300])
