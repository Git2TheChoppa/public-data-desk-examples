# Free n8n Workflows & MCP Pack for Financial and B2B Intelligence

Production-ready **n8n v1+ workflow JSONs**, **Claude Desktop / Cursor MCP configs**, and a **Python CLI** built by **Public Data Desk**.

Import directly into n8n (`Workflows -> Import from File`) to automate SEC insider-trading alerts and competitor hiring intelligence in under 5 minutes.

## Turnkey Apify Cloud Workflows (Zero Render Dependency)

Three ready-to-import workflows that call **Public Data Desk** Actors directly on **Apify Cloud**, which is available 24/7. They use the Apify API endpoint `https://api.apify.com/v2/acts/<ACTOR_ID>/run-sync-get-dataset-items` with the opaque Actor ID, so they do not depend on any self-hosted or Render service.

### Import in 3 steps

1. **Download** one of the workflow JSON files below.
2. In n8n, open **Workflows -> Add Workflow -> Import from File** and select the JSON.
3. **Set credentials:** create an n8n **Header Auth** credential with Name `Authorization` and Value `Bearer <YOUR_APIFY_TOKEN>`, then attach it to the **Run Apify Actor** node. Then attach your Slack credentials, set your destination webhook URL (the templates use `https://example.com/webhook/...` placeholders), or attach Google Sheets credentials and set your spreadsheet ID. Click **Test Workflow**, then activate it.

| Workflow | File | Trigger schedule | Apify Actor (ID) | What it outputs |
| --- | --- | --- | --- | --- |
| **SEC Form 4 Insider Alerts** | [`sec-form4-insider-alerts.json`](sec-form4-insider-alerts.json) | Every 30 minutes | SEC EDGAR Filings Monitor (`XoqoUdGNkqdToz7Kq`) | New Form 4 filings only (deduplicated in workflow static data): ticker, company, insider, role, buy/sell direction, shares and USD value bought/sold, 10b5-1 flag and filing URL, sent to Slack and a webhook. |
| **Shopify Price Drop & Restock Monitor** | [`shopify-price-drop-monitor.json`](shopify-price-drop-monitor.json) | Every 6 hours | Shopify Product & Price Monitor (`rW2UFJybfLcSafdLJ`) | Price drops, restocks and newly discounted products, compared with the previous run via `$getWorkflowStaticData('global')` (price, compare-at price, availability), sent to Slack and a webhook. The first run only saves a baseline. |
| **ATS Hiring Lead Pipeline** | [`ats-hiring-lead-pipeline.json`](ats-hiring-lead-pipeline.json) | Daily at 7 AM | Greenhouse, Lever & Ashby Jobs Monitor (`uqMMxAqY7aR5Ltcnx`) | New job postings normalized to company, role, department, location and apply URL, appended one row per role to Google Sheets, plus one webhook POST grouping roles by hiring company. Jobs already delivered are skipped on later runs. |

Each workflow also has a **Run Manually (Test)** trigger. n8n saves workflow static data only for executions of an **active** workflow, so deduplication and price diffs apply to scheduled runs; manual tests can repeat alerts.

Actor input fields you can edit in the **Run Apify Actor** node: `tickers`, `formTypes`, `maxFilingsPerCompany` (SEC); `stores`, `maxProductsPerStore`, `maxItems` (Shopify); `companies`, `maxItemsPerCompany`, `maxItems` (jobs).

---

## Included Free in This Repo (2 Turnkey Workflows + MCP + CLI)

| Workflow | File | What It Automates |
| --- | --- | --- |
| **01. SEC Form 4 Insider Cluster-Buy & C-Suite Alerts** | [`01-sec-form4-insider-alerts.json`](01-sec-form4-insider-alerts.json) | Polls SEC Form 4 filings every 30 min (supports free SEC EDGAR or parsed Apify `sec-edgar-filings-monitor`), detects C-suite buys & multi-insider cluster buys, deduplicates via n8n static data, alerts Slack + Discord, and logs to Google Sheets. |
| **05. Competitor Hiring Signal Tracker** | [`05-competitor-hiring-signal-tracker.json`](05-competitor-hiring-signal-tracker.json) | Monitors competitor Greenhouse, Lever, Ashby & Workable career pages daily, diffs brand-new roles, classifies strategic signals (`EXEC_LEADERSHIP`, `AI_ML_INVESTMENT`, `SALES_EXPANSION`, `SECURITY_COMPLIANCE`), and pushes alerts to Slack, Google Sheets & Postgres. |

Also included free:
- [`mcp/claude_desktop_config.json`](mcp/claude_desktop_config.json) & [`mcp/cursor_mcp.json`](mcp/cursor_mcp.json) — One-paste MCP server configs for Claude Desktop & Cursor wired to all 5 Public Data Desk Apify Actors.
- [`cli/pdd_intel.py`](cli/pdd_intel.py) — Standalone Python CLI with JSON & CSV export.
- [`schema.sql`](schema.sql) — Ready-to-run Postgres schema.
- [`.env.example`](.env.example) — Environment variable template.

---

## Upgrade to the Full 5-Workflow Pro Pack ($39 One-Time)

Want the complete end-to-end **Public Data Desk Financial & B2B Intelligence Pro Pack**? The Pro Pack adds **3 additional production AI & CRM workflows**:

- **02. SEC 8-K Material Events AI Executive Brief** — Monitors 8-K filings (M&A, CEO/CFO departures, cyber incidents, earnings), decodes official SEC item numbers, generates a structured LLM executive brief (`materiality_score`, `sentiment`, `key_numbers`), and writes to Slack + Google Sheets + Postgres.
- **03. B2B Company Enrichment & Email Verification Pipeline** — Webhook-triggered (`POST /pdd-enrich-domains`) pipeline that extracts public website contacts, verifies every email (MX, disposable, typo, role checks), scores leads 0–100, and upserts qualified leads to Google Sheets & Postgres CRM.
- **04. Podcast-to-Newsletter & Social AI Pipeline** — Monitors podcast RSS feeds daily, transcribes new episodes with Whisper timestamps, extracts quotes & top takeaways, drafts a newsletter + 5-post social thread, logs to Google Sheets, and emails the draft to your editor.

**Pro Pack — $39 USDC on Solana.** To purchase, email `hello@publicdatadesk.com` and we will send payment and download instructions. The free workflows in this folder run directly on Apify Cloud and do not depend on any other hosted service. Questions or custom n8n/MCP workflows? Email `hello@publicdatadesk.com`.

---

## Powered by Public Data Desk Apify Actors

These workflows call pay-per-result Actors from our portfolio on Apify Store:
- [SEC EDGAR Filings & Insider Trading Scraper](https://apify.com/alaska-offgrid/sec-edgar-filings-monitor)
- [Greenhouse, Lever & Ashby Jobs Scraper](https://apify.com/alaska-offgrid/career-site-jobs-monitor)
- [Contact Details Scraper & Email Extractor](https://apify.com/alaska-offgrid/website-contact-finder)
- [Email Verifier & List Cleaner](https://apify.com/alaska-offgrid/email-list-cleaner)
- [Audio Transcription: Video/MP3/Podcast to Text](https://apify.com/alaska-offgrid/podcast-audio-transcriber)

## Quick Start (n8n)
1. Download `01-sec-form4-insider-alerts.json` or `05-competitor-hiring-signal-tracker.json`.
2. In n8n, open **Workflows -> Add Workflow -> Import from File**.
3. Open the **Set Config** node and enter your `APIFY_TOKEN` (or set `APIFY_TOKEN` in n8n environment variables).
4. Attach your Slack / Google Sheets / Postgres credentials and click **Test Workflow**.
