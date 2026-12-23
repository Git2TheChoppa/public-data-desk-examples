# Greenhouse, Lever & Ashby Jobs Scraper and New-Job Monitor: API examples (Python, Node.js, n8n, MCP)

Ready-to-run examples for the **Greenhouse, Lever & Ashby Jobs Scraper and New-Job Monitor** Actor on Apify: [alaska-offgrid/career-site-jobs-monitor](https://apify.com/alaska-offgrid/career-site-jobs-monitor). It returns open jobs from company career sites (Greenhouse, Lever, Ashby, Workable and more) as clean JSON, CSV or Excel.

Built by **Public Data Desk**. These examples call a paid Apify Actor from our own portfolio; you pay Apify per result. $0.0015 per job ($1.50 per 1,000).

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
}
```

Full input reference: [Actor input schema](https://apify.com/alaska-offgrid/career-site-jobs-monitor/input-schema).

## Output

One row per job: `title`, `company`, `ats`, `location`, `isRemote`, `department`, salary fields (`salaryMin`, `salaryMax`, `salaryText`), `postedAt`, `jobUrl`, `applyUrl`, and `isNew` when monitor mode (`onlyNewJobs`) is on.

Example (trimmed):

```json
{
  "title": "Manager, Sales Strategy & Operations - North America",
  "company": "Spotify",
  "ats": "lever",
  "location": "New York, NY",
  "workplaceType": "hybrid",
  "department": "Advertising",
  "salaryText": "$119,981 - $171,402",
  "postedAt": "2026-11-24T20:59:22.910Z",
  "isNew": true,
  "jobUrl": "https://jobs.lever.co/spotify/4e375351-b130-4f51-b9f1-e0fffee023d2"
}
```

## curl (no SDK)

```bash
curl -X POST "https://api.apify.com/v2/acts/alaska-offgrid~career-site-jobs-monitor/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"companies":["stripe","https://jobs.lever.co/spotify","ramp.com","workable:huggingface"],"keywords":["engineer"],"remoteOnly":false,"maxItemsPerCompany":15,"includeDescription":false}'
```

Synchronous runs are limited to about 5 minutes by Apify. For longer jobs, start the run with `POST /v2/acts/alaska-offgrid~career-site-jobs-monitor/runs` and poll it.

## Use from an AI agent (MCP)

Point your MCP client at `https://mcp.apify.com?tools=alaska-offgrid/career-site-jobs-monitor` with your Apify token (see [`mcp/mcp-config.json`](mcp/mcp-config.json)). The agent can then call the Actor as a tool. Agents without an Apify account can use Apify's prepaid agent tokens; see the [Apify MCP docs](https://docs.apify.com/platform/integrations/mcp).

## Keywords

greenhouse jobs api, lever jobs scraper, ashby jobs, ats job scraper, hiring signal monitor, apify, n8n, mcp, ai agents.
