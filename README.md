# Public Data Desk examples: SEC EDGAR, jobs, contacts, email verification, transcription

## Hosted MCP servers for AI agents (no install)

Two hosted **Streamable HTTP** MCP servers by **Public Data Desk**. Both answer `initialize` and offer a free tool with no key, so you can try them before paying. Paid tools cost $0.01–$0.05 per call via **x402** (Solana USDC) or a prepaid API key.

| Server | What it does | Live site | MCP endpoint | Free tool |
| --- | --- | --- | --- | --- |
| **FilingPulse** | SEC EDGAR Form 4 insider trades, cluster-buy conviction scores, 8-K material events, SC 13D/13G activist stakes | https://filingpulse-api-0s4g.onrender.com | `https://filingpulse-api-0s4g.onrender.com/mcp` | `get_free_sample` |
| **PolyEdge** | Live Polymarket arbitrage & mispricing baskets from real order books, 24h movers, volume spikes, per-market edge | https://polyedge-4m8z.onrender.com | `https://polyedge-4m8z.onrender.com/mcp` | `get_free_polymarket_snapshot` |

**Cursor / VS Code / Claude Code (`mcp.json`), remote URL:**

```json
{
  "mcpServers": {
    "filingpulse": { "url": "https://filingpulse-api-0s4g.onrender.com/mcp" },
    "polyedge": { "url": "https://polyedge-4m8z.onrender.com/mcp" }
  }
}
```

**Claude Desktop** (stdio-only clients via `mcp-remote`):

```json
{
  "mcpServers": {
    "filingpulse": { "command": "npx", "args": ["-y", "mcp-remote", "https://filingpulse-api-0s4g.onrender.com/mcp"] },
    "polyedge": { "command": "npx", "args": ["-y", "mcp-remote", "https://polyedge-4m8z.onrender.com/mcp"] }
  }
}
```

**Claude Code CLI:**

```bash
claude mcp add --transport http filingpulse https://filingpulse-api-0s4g.onrender.com/mcp
claude mcp add --transport http polyedge https://polyedge-4m8z.onrender.com/mcp
```

**Try the free tools from a terminal:**

```bash
curl -X POST https://filingpulse-api-0s4g.onrender.com/mcp -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_free_sample","arguments":{}}}'

curl -X POST https://polyedge-4m8z.onrender.com/mcp -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_free_polymarket_snapshot","arguments":{}}}'
```

To use paid tools with a key, add `"headers": { "X-API-Key": "<your key>" }` to the server entry.

- **FilingPulse pricing:** $0.01–$0.05 per call (x402), or monthly keys: Starter $29, Pro $79, Quant $199 ([pricing JSON](https://filingpulse-api-0s4g.onrender.com/v1/pricing)). Also: [$39 n8n Pro Pack](https://filingpulse-api-0s4g.onrender.com/packs/n8n-pro). Docs: [filingpulse/](filingpulse/).
- **PolyEdge pricing:** $0.01–$0.02 per call (x402), or PolyEdge Pro: $19 USDC / 30 days, $49 USDC / 90 days ([Get Pro](https://polyedge-4m8z.onrender.com/#pro)). Docs: [polyedge/](polyedge/).
- Source for both servers is in this repo: [filingpulse/src/](filingpulse/src/) (HTTP + stdio MCP) and [polyedge/src/](polyedge/src/).

### Glama listings

Both servers are listed on Glama, where you can browse their tools, see the quality score and test them online with the MCP Inspector:

- [FilingPulse Live MCP (Public Data Desk) on Glama](https://glama.ai/mcp/connectors/com.onrender.filingpulse-api-0s4g/filing-pulse-live-mcp-public-data-desk)
- [PolyEdge Live MCP (Public Data Desk) on Glama](https://glama.ai/mcp/connectors/com.onrender.polyedge-4m8z/poly-edge-live-mcp-public-data-desk)

Informational and research use only; nothing returned is financial or investment advice.

---

## Apify Actor examples

Ready-to-run **Python, Node.js, n8n workflow and MCP config** examples for five Apify Actors built by **Public Data Desk**. Each folder has copy-paste code that runs an Actor through the Apify API and prints structured results, so you can plug public data into scripts, automations and AI agents in a few minutes.

These examples call paid Actors from our own portfolio on Apify Store (pay per result). All Actors: [apify.com/alaska-offgrid](https://apify.com/alaska-offgrid).

| Actor | What it returns | Examples |
| --- | --- | --- |
| [SEC EDGAR Filings & Insider Trading Scraper](https://apify.com/alaska-offgrid/sec-edgar-filings-monitor) | Form 4 insider trades parsed from ownership XML, 10-K/10-Q/8-K filings, decoded 8-K items, key XBRL financials | [sec-edgar-filings-monitor/](sec-edgar-filings-monitor/) |
| [Greenhouse, Lever & Ashby Jobs Scraper](https://apify.com/alaska-offgrid/career-site-jobs-monitor) | Open jobs from company career sites (7 ATS platforms), salaries, new-job monitor mode | [career-site-jobs-monitor/](career-site-jobs-monitor/) |
| [Contact Details Scraper & Email Extractor](https://apify.com/alaska-offgrid/website-contact-finder) | Public business emails, phones and socials from company websites, MX-checked | [website-contact-finder/](website-contact-finder/) |
| [Email Verifier & List Cleaner](https://apify.com/alaska-offgrid/email-list-cleaner) | Verdict, score and reasons per email: syntax, MX, disposable, role, typos, duplicates | [email-list-cleaner/](email-list-cleaner/) |
| [Audio Transcription: Video/MP3/Podcast to Text](https://apify.com/alaska-offgrid/podcast-audio-transcriber) | Whisper transcripts with timestamps, SRT/VTT, podcast RSS monitoring | [podcast-audio-transcriber/](podcast-audio-transcriber/) |

## Quick start

1. Create a free Apify account and copy your API token from **Apify Console > Settings > API & Integrations**.
2. `export APIFY_TOKEN=...`
3. Python: `pip install apify-client && python sec-edgar-filings-monitor/python/quickstart.py`
4. Node.js: `npm install apify-client && node sec-edgar-filings-monitor/node/quickstart.mjs`
5. n8n: **Workflows > Import from File**, pick a `n8n/workflow.json`, then attach an n8n **Header Auth** credential (name `Authorization`, value `Bearer <YOUR_APIFY_TOKEN>`) to the **Run Apify Actor** node.

## AI agents and MCP

Expose all five Actors as tools through the hosted Apify MCP server: [`mcp/all-actors-mcp-config.json`](mcp/all-actors-mcp-config.json).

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

Then ask your agent things like "Show me the latest Form 4 insider sales at NVDA" or "Which engineering jobs did Stripe post this week?".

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

## Notes

- Synchronous API calls are capped at about 5 minutes by Apify; use async runs for long transcription or large lists.
- Respect the terms of the data sources and applicable privacy laws (for example when emailing business contacts).
- Issues and feature requests: open an issue in this repo.

MIT licensed. Built by Public Data Desk.

## x402 Base USDC & Solana USDC Pay-Per-Call Endpoints

All three hosted Public Data Desk services support **x402 v2** (`PAYMENT-REQUIRED` / `PAYMENT-SIGNATURE` / `PAYMENT-RESPONSE`) with **Base Mainnet USDC (`eip155:8453`)** and **Solana Mainnet USDC** plus `extensions.bazaar` discovery and `/.well-known/x402`:

- **FilingPulse**: `https://filingpulse-api-0s4g.onrender.com/.well-known/x402`
- **PolyEdge**: `https://polyedge-4m8z.onrender.com/.well-known/x402`
- **SwarmDesk**: `https://swarmdesk.onrender.com/.well-known/x402`
