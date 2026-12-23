// Email Verifier & List Cleaner: quickstart for the Apify Actor alaska-offgrid/email-list-cleaner.
// Built by Public Data Desk. Install: npm install apify-client
// Set APIFY_TOKEN in your environment, then: node quickstart.mjs
import { ApifyClient } from 'apify-client';

const client = new ApifyClient({ token: process.env.APIFY_TOKEN });

const input = {
    "emails": [
        "jane.doe@gmial.com",
        "info@stripe.com",
        "john.smith@gmail.com",
        "test@mailinator.com"
    ],
    "checkMx": true,
    "removeDuplicates": true,
    "onlyDeliverable": false
};

const run = await client.actor('alaska-offgrid/email-list-cleaner').call(input);
const { items } = await client.dataset(run.defaultDatasetId).listItems();
for (const item of items) {
    console.log(item.email, '->', item.verdict, item.score, item.reasons);
}
