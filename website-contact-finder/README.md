# Contact Details Scraper & Email Extractor: API examples (Python, Node.js, n8n, MCP)

Ready-to-run examples for the **Contact Details Scraper & Email Extractor** Actor on Apify: [alaska-offgrid/website-contact-finder](https://apify.com/alaska-offgrid/website-contact-finder). It returns public business emails, phones and socials from company websites as clean JSON, CSV or Excel.

Built by **Public Data Desk**. These examples call a paid Apify Actor from our own portfolio; you pay Apify per result. Pay per website processed (see the Store page).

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
  "urls": [
    "basecamp.com",
    "gymshark.com",
    "allbirds.com"
  ],
  "maxPagesPerSite": 5,
  "checkMx": true
}
```

Full input reference: [Actor input schema](https://apify.com/alaska-offgrid/website-contact-finder/input-schema).

## Output

One row per website: `domain`, `companyName`, `emails[]`, `emailDetails[]` (role vs named, `mxValid`, where it was found), `phones[]`, social profile links, `contactPageUrl`. Only contact details the site itself publishes are returned; nothing is guessed.

Example (trimmed):

```json
{
  "domain": "allbirds.com",
  "status": "ok",
  "companyName": "Allbirds",
  "emails": ["help@allbirds.com"],
  "emailDetails": [{"email": "help@allbirds.com", "type": "role", "sameDomain": true, "mxValid": true}],
  "phones": ["+1 424-363-8064"],
  "instagram": "https://instagram.com/allbirds",
  "pagesCrawled": 2
}
```

## curl (no SDK)

```bash
curl -X POST "https://api.apify.com/v2/acts/alaska-offgrid~website-contact-finder/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"urls":["basecamp.com","gymshark.com","allbirds.com"],"maxPagesPerSite":5,"checkMx":true}'
```

Synchronous runs are limited to about 5 minutes by Apify. For longer jobs, start the run with `POST /v2/acts/alaska-offgrid~website-contact-finder/runs` and poll it.

## Use from an AI agent (MCP)

Point your MCP client at `https://mcp.apify.com?tools=alaska-offgrid/website-contact-finder` with your Apify token (see [`mcp/mcp-config.json`](mcp/mcp-config.json)). The agent can then call the Actor as a tool. Agents without an Apify account can use Apify's prepaid agent tokens; see the [Apify MCP docs](https://docs.apify.com/platform/integrations/mcp).

## Keywords

email extractor, contact scraper, find email from website, lead enrichment, apify, n8n, mcp, ai agents.
