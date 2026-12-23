// Greenhouse, Lever & Ashby Jobs Scraper and New-Job Monitor: quickstart for the Apify Actor alaska-offgrid/career-site-jobs-monitor.
// Built by Public Data Desk. Install: npm install apify-client
// Set APIFY_TOKEN in your environment, then: node quickstart.mjs
import { ApifyClient } from 'apify-client';

const client = new ApifyClient({ token: process.env.APIFY_TOKEN });

const input = {
    "companies": [
        "stripe",
        "https://jobs.lever.co/spotify",
        "ramp.com",
        "workable:huggingface"
    ],
    "keywords": [
        "engineer"
    ],
    "remoteOnly": false,
    "maxItemsPerCompany": 15,
    "includeDescription": false
};

const run = await client.actor('alaska-offgrid/career-site-jobs-monitor').call(input);
const { items } = await client.dataset(run.defaultDatasetId).listItems();
for (const item of items) {
    console.log(item.company, '|', item.title, '|', item.location, '|', item.salaryText, '|', item.jobUrl);
}
