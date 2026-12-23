// Audio Transcription: Video, MP3 & Podcast to Text: quickstart for the Apify Actor alaska-offgrid/podcast-audio-transcriber.
// Built by Public Data Desk. Install: npm install apify-client
// Set APIFY_TOKEN in your environment, then: node quickstart.mjs
import { ApifyClient } from 'apify-client';

const client = new ApifyClient({ token: process.env.APIFY_TOKEN });

const input = {
    "urls": [
        "https://hackerpublicradio.org/hpr_mp3_rss.php"
    ],
    "maxEpisodesPerFeed": 1,
    "quality": "fast",
    "language": "en",
    "includeSegments": true,
    "includeSrt": true
};

const run = await client.actor('alaska-offgrid/podcast-audio-transcriber').call(input);
const { items } = await client.dataset(run.defaultDatasetId).listItems();
for (const item of items) {
    console.log(item.title, '|', item.language, '|', item.durationSeconds, 's |', item.wordCount, 'words');
    console.log((item.text || '').slice(0, 300));
}
