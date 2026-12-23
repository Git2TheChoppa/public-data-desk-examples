# SEC EDGAR Filings & Insider Trading (Form 4, 10-K, 8-K, XBRL): API examples (Python, Node.js, n8n, MCP)

Ready-to-run examples for the **SEC EDGAR Filings & Insider Trading (Form 4, 10-K, 8-K, XBRL)** Actor on Apify: [alaska-offgrid/sec-edgar-filings-monitor](https://apify.com/alaska-offgrid/sec-edgar-filings-monitor). It returns SEC EDGAR filings and parsed Form 4 insider trades as clean JSON, CSV or Excel.

Built by **Public Data Desk**. These examples call a paid Apify Actor from our own portfolio; you pay Apify per result. Pay per filing extracted (see the Store page for the current price).

## Files

| File | What it is |
| --- | --- |
| [`python/quickstart.py`](python/quickstart.py) | Python quickstart using `apify-client` |
| [`node/quickstart.mjs`](node/quickstart.mjs) | Node.js 18+ quickstart using `apify-client` |
| [`n8n/workflow.json`](n8n/workflow.json) | Importable n8n workflow (manual + daily schedule) that returns one item per row |
| [`mcp/mcp-config.json`](mcp/mcp-config.json) | MCP config that exposes this Actor as a tool to Claude, Cursor and other MCP clients |

## Input used in these examples

```json
{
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
}
```

Full input reference: [Actor input schema](https://apify.com/alaska-offgrid/sec-edgar-filings-monitor/input-schema).

## Output

One row per filing. Form 4 rows include `reportingOwnerName`, `officerTitle`, `transactions[]` (date, code P/S/A/M/F, shares, price, value), open-market buy/sell totals and `is10b5_1Plan`. 8-K rows include decoded `itemDescriptions`. Every row carries key XBRL financials (`revenueUsd`, `netIncomeUsd`, `epsDiluted`, `totalAssetsUsd`, `cashAndEquivalentsUsd`).

Example (trimmed):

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

## curl (no SDK)

```bash
curl -X POST "https://api.apify.com/v2/acts/alaska-offgrid~sec-edgar-filings-monitor/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"tickers":["AAPL","NVDA"],"formTypes":["4","8-K","10-K","10-Q"],"maxFilingsPerCompany":10,"parseForm4Transactions":true,"includeKeyFinancials":true}'
```

Synchronous runs are limited to about 5 minutes by Apify. For longer jobs, start the run with `POST /v2/acts/alaska-offgrid~sec-edgar-filings-monitor/runs` and poll it.

## Use from an AI agent (MCP)

Point your MCP client at `https://mcp.apify.com?tools=alaska-offgrid/sec-edgar-filings-monitor` with your Apify token (see [`mcp/mcp-config.json`](mcp/mcp-config.json)). The agent can then call the Actor as a tool. Agents without an Apify account can use Apify's prepaid agent tokens; see the [Apify MCP docs](https://docs.apify.com/platform/integrations/mcp).

## Keywords

sec edgar api, form 4 insider trading, insider buying tracker, 8-k filings, 10-k, xbrl financials, apify, n8n, mcp, ai agents.
