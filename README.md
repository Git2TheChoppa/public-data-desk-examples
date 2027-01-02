# Public Data Desk Examples: Government Data, SEC EDGAR, Jobs, Web Scraping and MCP

Ready-to-run examples for **Public Data Desk** public-data APIs. Start with one of two paths:

- [**Hosted Apify Actors**](#hosted-apify-actors-instant-run-pay-per-event): available 24/7, no installation needed, with copy-paste `curl`, Node.js and Python examples.
- [**Local stdio MCP server**](#local-stdio-mcp-server): connect Cursor, Claude Desktop or Claude Code to SEC filings, prediction markets, crypto and DeFi data.

The catalog includes [16 additional Actors](#more-actors-jobs-app-reviews-research-and-website-monitoring) for Workday jobs, remote jobs, app reviews, academic papers and website monitoring.

---

## How-to guides: federal contracts, grants, healthcare providers, and Open Payments

- [How to pull SAM.gov contract opportunities and Grants.gov grants into a spreadsheet](guides/sam-gov-contracts-and-grants-gov-to-spreadsheet.md)
- [How to download NPI registry provider lists by state and specialty](guides/download-npi-registry-providers-by-state-and-specialty.md)
- [How to download CMS Open Payments records by state, specialty, or company](guides/cms-open-payments-by-state-specialty-or-company.md)

## New: free federal contracts, grants, and healthcare provider search

[Public Data Desk MCP](public-data-mcp/) searches SAM.gov, Grants.gov, USAspending, and the CMS NPI Registry for free, with no account required. It also gives AI assistants access to our hosted pay-per-result data tools. [Download the installable extension](https://github.com/Git2TheChoppa/public-data-desk-examples/releases/download/public-data-mcp-v1.0.0/public-data-desk-mcp.mcpb).

## Free sample: US federal grant opportunities (December 31, 2026 snapshot)

A free 25-row sample of open federal grant opportunities, cleaned into a spreadsheet with close dates, days left, award ranges, funding categories and eligibility. [See the sample](federal-grant-opportunities-2027/).

## Free sample: SAM.gov contract opportunities, federal grants, and contract awards

A free 30-row sample combining the newest SAM.gov contract opportunities, Grants.gov grant opportunities, and USAspending.gov contract awards, with deadlines, agencies, NAICS codes and official links. For fresh, filtered data on demand, run the [SAM.gov Scraper: Government Contracts, RFPs & Federal Grants](https://apify.com/alaska-offgrid/sam-gov-contracts-grants-scraper) on Apify ($1.20 per 1,000 records). [See the sample](sam-gov-contracts-grants/). Public example tasks: [SAM.gov small-business set-aside contracts](https://apify.com/alaska-offgrid/sam-gov-contracts-grants-scraper/examples/sam-gov-small-business-contracts), [open federal grants from the last 30 days](https://apify.com/alaska-offgrid/sam-gov-contracts-grants-scraper/examples/grants-gov-open-federal-grants-last-30-days), and [recent federal IT contract awards](https://apify.com/alaska-offgrid/sam-gov-contracts-grants-scraper/examples/usaspending-recent-it-contract-awards).

## Free sample: NPI Registry healthcare providers (December 31, 2026 snapshot)

A free 20-row sample of active Alaska cardiologists from the official CMS NPPES NPI Registry, with NPIs, specialties, licenses, practice addresses, phone numbers, and official profile links. For fresh, filtered data on demand, run the [NPI Registry Scraper: CMS Doctor List & Healthcare Providers](https://apify.com/alaska-offgrid/npi-registry-healthcare-provider-scraper) on Apify ($0.80 per 1,000 records). [See the sample](npi-healthcare-providers/). Public example tasks: [cardiologists in Texas](https://apify.com/alaska-offgrid/npi-registry-healthcare-provider-scraper/examples/npi-cardiologists-in-texas), [dentists in California](https://apify.com/alaska-offgrid/npi-registry-healthcare-provider-scraper/examples/npi-dentists-in-california), and [family medicine practices in Florida](https://apify.com/alaska-offgrid/npi-registry-healthcare-provider-scraper/examples/npi-family-medicine-practices-florida).

A larger free dataset, released under CC0, covers 1,390 unique individual providers returned for the cardiovascular disease taxonomy in 11 states: [NPI cardiovascular disease providers in 11 states](datasets/npi-cardiovascular-disease-11-states/).

A free 25-row sample of 2025 CMS Open Payments records for cardiology recipients in Alaska, with recipient NPIs, specialties, paying companies, amounts, payment dates, nature of payment, and related products. For fresh, filtered data on demand, run the [CMS Open Payments Scraper: Physician & Pharma Payment Records](https://apify.com/alaska-offgrid/cms-open-payments-scraper) on Apify ($1.20 per 1,000 records). [See the sample](cms-open-payments/). Public example task: [industry payments to Texas cardiologists](https://apify.com/alaska-offgrid/cms-open-payments-scraper/examples/find-industry-payments-to-texas-cardiologists).

## Hosted Apify Actors (Instant Run, Pay-Per-Event)

Run any Actor in your browser on Apify or call it through the Apify API. Export results as JSON, CSV or Excel. Billing is per event through your Apify account, with credit-card payment and no crypto wallet required.

| Actor | What you get | Price per 1,000 results | Examples |
| --- | --- | --- | --- |
| [SEC EDGAR Filings Monitor](https://apify.com/alaska-offgrid/sec-edgar-filings-monitor) | Form 4 insider buys/sells, decoded 8-K events, 10-K/10-Q filings and key XBRL financials | $5 | [sec-edgar-filings-monitor/](sec-edgar-filings-monitor/) · [Recent Apple and NVIDIA SEC filings](https://apify.com/alaska-offgrid/sec-edgar-filings-monitor/examples/recent-apple-and-nvidia-sec-filings) |
| [SEC 13F Hedge Fund Holdings](https://apify.com/alaska-offgrid/sec-13f-holdings-tracker) | Institutional buys, sells and quarter-over-quarter position changes | $3 | [Track Berkshire Hathaway top stock holdings](https://apify.com/alaska-offgrid/sec-13f-holdings-tracker/examples/track-berkshire-hathaway-top-stock-holdings) |
| [SEC XBRL Financials API](https://apify.com/alaska-offgrid/sec-xbrl-company-fundamentals) | Income statements, balance sheets and cash flow statements | $5 | [Compare Apple, Microsoft, and NVIDIA annual financials](https://apify.com/alaska-offgrid/sec-xbrl-company-fundamentals/examples/compare-apple-microsoft-nvidia-annual-financials) |
| [SEC Form D Startup Funding Leads](https://apify.com/alaska-offgrid/sec-form-d-funding-monitor) | Startup funding rounds, amounts raised and officer names | $15 | [Find recently funded California startups](https://apify.com/alaska-offgrid/sec-form-d-funding-monitor/examples/find-recently-funded-california-startups) |
| [Shopify Product & Price Monitor](https://apify.com/alaska-offgrid/shopify-products-price-monitor) | Product variants, prices and stock availability | $1.50 | [Allbirds products currently on sale](https://apify.com/alaska-offgrid/shopify-products-price-monitor/examples/allbirds-products-currently-on-sale) |
| [Website Email & Contact Scraper](https://apify.com/alaska-offgrid/website-contact-finder) | Public business emails checked against domain MX records, phones and social profiles | $3 | [website-contact-finder/](website-contact-finder/) · [Public contact details for Allbirds](https://apify.com/alaska-offgrid/website-contact-finder/examples/public-contact-details-for-allbirds) |
| [Greenhouse, Lever & Ashby 7-ATS Job Monitor](https://apify.com/alaska-offgrid/career-site-jobs-monitor) | Open jobs, salaries and new-job monitoring across seven applicant tracking systems | $1.50 | [career-site-jobs-monitor/](career-site-jobs-monitor/) · [Stripe and Ramp engineering jobs](https://apify.com/alaska-offgrid/career-site-jobs-monitor/examples/stripe-and-ramp-engineering-jobs) |
| [Website to Markdown for AI & RAG](https://apify.com/alaska-offgrid/web-page-to-markdown) | Clean Markdown and text chunks for AI and RAG pipelines | $1 | [Wikipedia web scraping page as Markdown](https://apify.com/alaska-offgrid/web-page-to-markdown/examples/wikipedia-web-scraping-page-as-markdown) |
| [Email Verifier & List Cleaner](https://apify.com/alaska-offgrid/email-list-cleaner) | Verdict, score and reasons per email: syntax, MX, disposable, role, typos, duplicates | $0.80 | [email-list-cleaner/](email-list-cleaner/) · [Check sample email addresses](https://apify.com/alaska-offgrid/email-list-cleaner/examples/check-sample-email-addresses) |
| [Audio Transcription: Video/MP3/Podcast to Text](https://apify.com/alaska-offgrid/podcast-audio-transcriber) | Whisper transcripts with timestamps, SRT/VTT and podcast RSS monitoring | See Actor page | [podcast-audio-transcriber/](podcast-audio-transcriber/) · [Transcribe the JFK sample audio](https://apify.com/alaska-offgrid/podcast-audio-transcriber/examples/transcribe-jfk-sample-audio) |

### More Actors: jobs, app reviews, research and website monitoring

| Actor | What you get | Price per 1,000 billed units | Example |
| --- | --- | --- | --- |
| [Workday Jobs Scraper: myworkdayjobs.com Careers & Monitor](https://apify.com/alaska-offgrid/workday-jobs-scraper) | Open jobs, salaries, locations and descriptions from Workday career sites | $1.50 (Job scraped) | [Input and command](guides/more-apify-actors.md#workday-jobs-scraper) · [NVIDIA and Salesforce software jobs](https://apify.com/alaska-offgrid/workday-jobs-scraper/examples/nvidia-and-salesforce-software-jobs) |
| [Remote Jobs Scraper: RemoteOK, WWR, Jobicy & HN (Deduped)](https://apify.com/alaska-offgrid/remote-jobs-aggregator) | Deduplicated remote jobs from Remote OK, We Work Remotely, Jobicy and Hacker News | $5.00 (Job scraped) | [Input and command](guides/more-apify-actors.md#remote-jobs-aggregator) · [Remote Python jobs from the last 30 days](https://apify.com/alaska-offgrid/remote-jobs-aggregator/examples/remote-python-jobs-last-30-days) |
| [Enterprise ATS Jobs Scraper: Oracle, Taleo, iCIMS & BambooHR](https://apify.com/alaska-offgrid/enterprise-ats-jobs-scraper) | Jobs from Oracle, Taleo, iCIMS, BambooHR, Teamtailor and Rippling career pages | $2.00 (Job) | [Input and command](guides/more-apify-actors.md#enterprise-ats-jobs-scraper) · [Zendesk and Oatly open jobs](https://apify.com/alaska-offgrid/enterprise-ats-jobs-scraper/examples/zendesk-and-oatly-open-jobs) |
| [App Store & Google Play Reviews Scraper: Sentiment & Monitor](https://apify.com/alaska-offgrid/apple-app-store-reviews-monitor) | Apple App Store and Google Play reviews, ratings, sentiment and recurring topics | $0.15 (Review or app record) | [Input and command](guides/more-apify-actors.md#apple-app-store-reviews-monitor) · [Recent Duolingo App Store reviews](https://apify.com/alaska-offgrid/apple-app-store-reviews-monitor/examples/recent-duolingo-app-store-reviews) |
| [App Store Keyword Rank Tracker: iOS ASO Rankings by Country](https://apify.com/alaska-offgrid/app-store-keyword-rank-tracker) | iOS App Store keyword rankings, changes and competitors by country | $1.50 (Ranking checked) | [Input and command](guides/more-apify-actors.md#app-store-keyword-rank-tracker) · [Duolingo rank for learn Spanish](https://apify.com/alaska-offgrid/app-store-keyword-rank-tracker/examples/duolingo-rank-for-learn-spanish) |
| [Academic Paper Search: arXiv, PubMed, Crossref & PDFs](https://apify.com/alaska-offgrid/academic-paper-search) | Scholarly papers from Crossref, arXiv and Europe PMC, with abstracts, PDFs and BibTeX | $4.00 (Paper returned) | [Input and command](guides/more-apify-actors.md#academic-paper-search) · [Open-access papers on retrieval augmented generation](https://apify.com/alaska-offgrid/academic-paper-search/examples/open-access-papers-on-retrieval-augmented-generation) |
| [Hacker News Scraper: Stories, Comments & Brand Mentions](https://apify.com/alaska-offgrid/hacker-news-monitor) | Hacker News stories and comments mentioning brands, products or domains | $3.00 (Story or comment returned) | [Input and command](guides/more-apify-actors.md#hacker-news-monitor) · [Recent Show HN launches](https://apify.com/alaska-offgrid/hacker-news-monitor/examples/recent-show-hn-launches) |
| [RSS, Atom & JSON Feed Scraper: Auto-Discover & Full Text](https://apify.com/alaska-offgrid/rss-feed-monitor) | RSS, Atom and JSON feed entries, with feed discovery and optional full article text | $4.00 (Feed item returned) | [Input and command](guides/more-apify-actors.md#rss-feed-monitor) · [Latest Cloudflare and Simon Willison posts](https://apify.com/alaska-offgrid/rss-feed-monitor/examples/latest-cloudflare-and-simon-willison-posts) |
| [Substack Newsletter Scraper: Posts, Full Markdown & Monitor](https://apify.com/alaska-offgrid/substack-scraper) | Public Substack newsletter posts as Markdown, with publication and engagement data | $1.80 (Post scraped) | [Input and command](guides/more-apify-actors.md#substack-scraper) · [Recent Lenny's Newsletter posts](https://apify.com/alaska-offgrid/substack-scraper/examples/recent-lenny-newsletter-posts) |
| [Website Change Detection Monitor: Page Diff & Keyword Alerts](https://apify.com/alaska-offgrid/website-change-monitor) | Changes to web pages, added and removed lines, and keyword matches | $4.00 (Page checked) | [Input and command](guides/more-apify-actors.md#website-change-monitor) · [Check Python downloads page for changes](https://apify.com/alaska-offgrid/website-change-monitor/examples/check-python-downloads-page-for-changes) |
| [Wayback Machine Scraper: Page History, Markdown & Diffs](https://apify.com/alaska-offgrid/wayback-machine-page-history) | Internet Archive snapshots of a URL or domain, with optional content and diffs | $4.00 (Snapshot returned) | [Input and command](guides/more-apify-actors.md#wayback-machine-page-history) · [Wikipedia homepage archive history](https://apify.com/alaska-offgrid/wayback-machine-page-history/examples/wikipedia-homepage-archive-history) |
| [Technical SEO Audit & Broken Link Checker: Website Crawler](https://apify.com/alaska-offgrid/seo-site-audit-broken-link-checker) | Technical SEO issues, broken links, redirects and page scores | $6.00 (Page audited) | [Input and command](guides/more-apify-actors.md#seo-site-audit-broken-link-checker) · [Broken links on Books to Scrape](https://apify.com/alaska-offgrid/seo-site-audit-broken-link-checker/examples/broken-links-on-books-to-scrape) |
| [Website Tech Stack Detector: Wappalyzer & BuiltWith Alt](https://apify.com/alaska-offgrid/website-tech-stack-detector) | Website CMS, ecommerce, analytics, frameworks, CDN and hosting technologies | $4.00 (Site) | [Input and command](guides/more-apify-actors.md#website-tech-stack-detector) · [Tech stack of Vercel and WordPress](https://apify.com/alaska-offgrid/website-tech-stack-detector/examples/tech-stack-of-vercel-and-wordpress) |
| [Open-Source Package Monitor: Releases, CVEs & Scorecards](https://apify.com/alaska-offgrid/open-source-package-monitor) | Software package releases, known advisories, licenses and OpenSSF Scorecards | $5.00 (Package checked) | [Input and command](guides/more-apify-actors.md#open-source-package-monitor) · [Known vulnerabilities in lodash and Log4j](https://apify.com/alaska-offgrid/open-source-package-monitor/examples/known-vulnerabilities-in-lodash-and-log4j) |
| [PDF to Text, Tables & RAG Chunks Extractor from URLs](https://apify.com/alaska-offgrid/pdf-text-table-extractor) | Text, tables and metadata from text-based PDF URLs | $5.00 (Document) | [Input and command](guides/more-apify-actors.md#pdf-text-table-extractor) · [Extract text from IRS 1099-MISC](https://apify.com/alaska-offgrid/pdf-text-table-extractor/examples/extract-text-from-irs-1099-misc) |
| [Image & Scanned PDF OCR: Extract Text in 38 Languages](https://apify.com/alaska-offgrid/image-pdf-ocr-text-extractor) | Text extracted from images and scanned PDFs, with confidence scores | $2.00 (Page read) | [Input and command](guides/more-apify-actors.md#image-pdf-ocr-text-extractor) · [OCR a sample image and IRS W-9](https://apify.com/alaska-offgrid/image-pdf-ocr-text-extractor/examples/ocr-sample-image-and-irs-w9) |

Prices are for returned results; a small Actor start fee also applies to most Actors. Check each Actor's page for current pricing and its input schema. [Browse all Public Data Desk Actors](https://apify.com/alaska-offgrid).

### Quick start

1. Create a free Apify account and copy your API token from **Apify Console > Settings > API & Integrations**.
2. Set it in your terminal:

```bash
export APIFY_TOKEN="YOUR_APIFY_TOKEN"
```

3. Choose one of the examples below. Each one returns the two most recent Apple (AAPL) Form 4 filings. The ready-to-run files are in [`examples/`](examples/) and need no third-party packages.

#### curl

```bash
curl --fail-with-body --silent --show-error -X POST \
  "https://api.apify.com/v2/acts/alaska-offgrid~sec-edgar-filings-monitor/run-sync-get-dataset-items?maxItems=2&maxTotalChargeUsd=0.10&clean=true" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  --data '{"tickers":["AAPL"],"formTypes":["4"],"maxFilingsPerCompany":2,"parseForm4Transactions":true,"includeKeyFinancials":false}'
```

Or run `bash examples/apify-quickstart.sh`.

#### Node.js (18+)

```bash
node examples/apify-quickstart.mjs --dry-run   # show the request without running the Actor
node examples/apify-quickstart.mjs             # run the Actor and print JSON results
```

#### Python (3.9+)

```bash
python3 examples/apify_quickstart.py --dry-run
python3 examples/apify_quickstart.py
```

The Node.js and Python scripts start an asynchronous run, wait for it to finish and print the dataset. To run another Actor, pass its name and an input matching its input schema:

```bash
python3 examples/apify_quickstart.py --actor email-list-cleaner \
  --input '{"emails":["hello@example.com"]}' --limit 10

node examples/apify-quickstart.mjs --actor email-list-cleaner \
  --input '{"emails":["hello@example.com"]}' --limit 10
```

Both scripts default to a maximum charge of $0.10 per run; change it with `--max-charge`.

### Apify SDK, n8n and automation examples

The five Actor folders linked above also contain Python and Node.js examples built with the official Apify SDKs, n8n workflows and MCP configs:

- Python: `pip install apify-client && python sec-edgar-filings-monitor/python/quickstart.py`
- Node.js: `npm install apify-client && node sec-edgar-filings-monitor/node/quickstart.mjs`
- n8n: **Workflows > Import from File**, pick an Actor folder's `n8n/workflow.json`, then attach an n8n **Header Auth** credential (name `Authorization`, value `Bearer <YOUR_APIFY_TOKEN>`) to the **Run Apify Actor** node.
- More workflows and a Python CLI with JSON and CSV export: [n8n-workflows/](n8n-workflows/).

### Use Apify Actors from AI agents

To give an AI agent the hosted Actors as tools, use the Apify MCP server ([`mcp/all-actors-mcp-config.json`](mcp/all-actors-mcp-config.json)):

```json
{
  "mcpServers": {
    "apify-public-data-desk": {
      "url": "https://mcp.apify.com?tools=alaska-offgrid/sec-edgar-filings-monitor,alaska-offgrid/career-site-jobs-monitor,alaska-offgrid/website-contact-finder,alaska-offgrid/email-list-cleaner,alaska-offgrid/podcast-audio-transcriber",
      "headers": { "Authorization": "Bearer <YOUR_APIFY_TOKEN>" }
    }
  }
}
```

Then ask your agent things like "Show me the latest Form 4 insider sales at NVDA" or "Which engineering jobs did Stripe post this week?". Local stdio MCP configs for the same Actors are in [`n8n-workflows/mcp/`](n8n-workflows/mcp/).

---

## Local stdio MCP server

[`public-data-desk-x402`](https://github.com/Git2TheChoppa/public-data-desk-x402) includes a local stdio MCP server for SEC filings, prediction markets, crypto, DeFi and on-chain intelligence. It starts without any environment variables or API keys. Searching its bundled catalog is free and works offline.

Requirements: [Node.js](https://nodejs.org/) 18 or newer and Git.

```bash
git clone https://github.com/Git2TheChoppa/public-data-desk-x402.git
cd public-data-desk-x402/mcp
npm ci
npm run build
```

**Cursor** (`~/.cursor/mcp.json` or `.cursor/mcp.json`) and **Claude Desktop** (`claude_desktop_config.json`). Replace the path with the absolute path to your clone. The same config is in [`mcp/local-stdio-mcp-config.json`](mcp/local-stdio-mcp-config.json).

```json
{
  "mcpServers": {
    "public-data-desk-x402": {
      "command": "node",
      "args": ["/absolute/path/to/public-data-desk-x402/mcp/dist/src/index.js"]
    }
  }
}
```

**Claude Code CLI:**

```bash
claude mcp add public-data-desk-x402 -- node /absolute/path/to/public-data-desk-x402/mcp/dist/src/index.js
```

| Tool | Purpose |
| --- | --- |
| `search_endpoints` | Free search of the bundled catalog by `query`, `category`, `max_price_usdc` and `limit`. |
| `call_x402_endpoint` | Call an endpoint URL returned by the search. Without `payment_signature`, it returns the payment requirements. With a user-approved x402 payment signature (Base USDC), it retrieves data. |

If a hosted endpoint is unavailable, the local server still starts and searches its catalog. For a paid attempt on a supported endpoint, it automatically returns a simplified snapshot from public upstream APIs without settling the payment. This fallback does not cover every endpoint. For always-on data extraction, use the [hosted Apify Actors](#hosted-apify-actors-instant-run-pay-per-event).

Try the local server from the root of this examples repository (Node.js 18+). This only searches and requests a free payment quote:

```bash
node examples/local-mcp.mjs /absolute/path/to/public-data-desk-x402 "stablecoin"
```

Docker instructions are in the [MCP server documentation](https://github.com/Git2TheChoppa/public-data-desk-x402#copy-paste-setup). FilingPulse also ships its own stdio MCP adapter; see [filingpulse/README.md](filingpulse/README.md).

---

## Example: SEC Form 4 insider trade row

```json
{
  "ticker": "AAPL",
  "companyName": "Apple Inc.",
  "form": "4",
  "filingDate": "2026-12-17",
  "reportingOwnerName": "Borders Ben",
  "officerTitle": "Principal Accounting Officer",
  "transactions": [
    {"date": "2026-12-15", "transactionCode": "M", "shares": 239, "pricePerShare": null},
    {"date": "2026-12-16", "transactionCode": "S", "shares": 114, "pricePerShare": 326.64, "totalValue": 37236.96}
  ],
  "openMarketValueSoldUsd": 37236.96,
  "is10b5_1Plan": true,
  "revenueUsd": 478834000000,
  "netIncomeUsd": 132175000000,
  "financialsPeriodEnd": "2026-09-26"
}
```

## Hosted x402 endpoints (optional, pay per call)

These are separate **hosted x402 endpoints** on Render for users who want to pay per call in USDC. They are not required for the Apify or local MCP quickstarts above. Their availability depends on Render: during free-tier suspensions they return **HTTP 503**. If that happens, use the Apify Actors for data, or the local stdio MCP server for discovery and supported upstream fallbacks.

| Hosted x402 service | What it does | Hosted x402 MCP endpoint | x402 discovery |
| --- | --- | --- | --- |
| **FilingPulse** | SEC EDGAR Form 4 insider trades, cluster-buy conviction scores, 8-K events and SC 13D/13G stakes | `https://filingpulse-api-0s4g.onrender.com/mcp` | [FilingPulse x402](https://filingpulse-api-0s4g.onrender.com/.well-known/x402) |
| **PolyEdge** | Polymarket arbitrage and mispricing baskets, 24h movers and volume spikes | `https://polyedge-4m8z.onrender.com/mcp` | [PolyEdge x402](https://polyedge-4m8z.onrender.com/.well-known/x402) |
| **SwarmDesk** | Marketplace for long-running tasks with USDC bounties | `https://swarmdesk.onrender.com/mcp` | [SwarmDesk x402](https://swarmdesk.onrender.com/.well-known/x402) |

These hosted x402 services support **x402 v2** (`PAYMENT-REQUIRED` / `PAYMENT-SIGNATURE` / `PAYMENT-RESPONSE`) with **Base Mainnet USDC (`eip155:8453`)** and **Solana Mainnet USDC**, plus `extensions.bazaar` discovery.

- **FilingPulse:** $0.01–$0.05 per call, or prepaid API keys. Source: [filingpulse/](filingpulse/).
- **PolyEdge:** $0.01–$0.02 per call, or PolyEdge Pro. Source: [polyedge/](polyedge/).
- **SwarmDesk:** source in [swarmdesk/](swarmdesk/).
- The remaining `*-intel/` directories contain source code for additional hosted x402 data APIs, listed in the [`public-data-desk-x402` catalog](https://github.com/Git2TheChoppa/public-data-desk-x402/blob/main/catalog.json).

## Notes

- Synchronous Apify API calls are capped at about 5 minutes by Apify; use the asynchronous Python or Node.js examples for long transcription or large lists.
- Respect the terms of the data sources and applicable privacy laws (for example when emailing business contacts).
- Informational and research use only; nothing returned is financial or investment advice.
- Issues and feature requests: open an issue in this repo, or contact Public Data Desk at `hello@publicdatadesk.com`.

MIT licensed. Built by **Public Data Desk**.
