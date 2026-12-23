// SEC EDGAR Filings & Insider Trading (Form 4, 10-K, 8-K, XBRL): quickstart for the Apify Actor alaska-offgrid/sec-edgar-filings-monitor.
// Built by Public Data Desk. Install: npm install apify-client
// Set APIFY_TOKEN in your environment, then: node quickstart.mjs
import { ApifyClient } from 'apify-client';

const client = new ApifyClient({ token: process.env.APIFY_TOKEN });

const input = {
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
    "parseForm4Transactions": true,
    "includeKeyFinancials": true
};

const run = await client.actor('alaska-offgrid/sec-edgar-filings-monitor').call(input);
const { items } = await client.dataset(run.defaultDatasetId).listItems();
for (const item of items) {
    if (item.isForm4) {
        console.log(item.ticker, item.filingDate, item.reportingOwnerName, item.officerTitle, 'bought $' + item.openMarketValueBoughtUsd, 'sold $' + item.openMarketValueSoldUsd);
    } else {
        console.log(item.ticker, item.form, item.filingDate, item.itemDescriptions, item.filingUrl);
    }
}
