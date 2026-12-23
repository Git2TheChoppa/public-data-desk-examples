// Contact Details Scraper & Email Extractor: quickstart for the Apify Actor alaska-offgrid/website-contact-finder.
// Built by Public Data Desk. Install: npm install apify-client
// Set APIFY_TOKEN in your environment, then: node quickstart.mjs
import { ApifyClient } from 'apify-client';

const client = new ApifyClient({ token: process.env.APIFY_TOKEN });

const input = {
    "urls": [
        "basecamp.com",
        "gymshark.com",
        "allbirds.com"
    ],
    "maxPagesPerSite": 5,
    "checkMx": true
};

const run = await client.actor('alaska-offgrid/website-contact-finder').call(input);
const { items } = await client.dataset(run.defaultDatasetId).listItems();
for (const item of items) {
    console.log(item.domain, '|', (item.emails || []).join(', '), '|', (item.phones || []).join(', '));
}
