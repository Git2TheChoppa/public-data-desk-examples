# Email Verifier & List Cleaner: API examples (Python, Node.js, n8n, MCP)

Ready-to-run examples for the **Email Verifier & List Cleaner** Actor on Apify: [alaska-offgrid/email-list-cleaner](https://apify.com/alaska-offgrid/email-list-cleaner). It returns bulk email list cleaning: syntax, MX, disposable, role and typo checks as clean JSON, CSV or Excel.

Built by **Public Data Desk**. These examples call a paid Apify Actor from our own portfolio; you pay Apify per result. $0.0008 per email ($0.80 per 1,000).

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
  "emails": [
    "jane.doe@gmial.com",
    "info@stripe.com",
    "john.smith@gmail.com",
    "test@mailinator.com"
  ],
  "checkMx": true,
  "removeDuplicates": true,
  "onlyDeliverable": false
}
```

Full input reference: [Actor input schema](https://apify.com/alaska-offgrid/email-list-cleaner/input-schema).

## Output

One row per email: `verdict` (`valid`, `risky`, `undeliverable`, `invalid`, `unknown`), `score` 0-100, `reasons[]`, `mxValid`, `isDisposable`, `isRole`, `isFreeProvider`, and typo suggestions. DNS-only: it does not SMTP-probe mailboxes.

Example (trimmed):

```json
[
  {"email": "john.smith@gmail.com", "verdict": "valid", "score": 100, "mxValid": true},
  {"email": "info@stripe.com", "verdict": "risky", "score": 85, "reasons": ["role account (shared mailbox such as info@ or support@)"]},
  {"email": "founder@nonexistent-domain-xyz123.com", "verdict": "undeliverable", "score": 5},
  {"email": "not-an-email", "verdict": "invalid", "score": 0}
]
```

## curl (no SDK)

```bash
curl -X POST "https://api.apify.com/v2/acts/alaska-offgrid~email-list-cleaner/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"emails":["jane.doe@gmial.com","info@stripe.com","john.smith@gmail.com","test@mailinator.com"],"checkMx":true,"removeDuplicates":true,"onlyDeliverable":false}'
```

Synchronous runs are limited to about 5 minutes by Apify. For longer jobs, start the run with `POST /v2/acts/alaska-offgrid~email-list-cleaner/runs` and poll it.

## Use from an AI agent (MCP)

Point your MCP client at `https://mcp.apify.com?tools=alaska-offgrid/email-list-cleaner` with your Apify token (see [`mcp/mcp-config.json`](mcp/mcp-config.json)). The agent can then call the Actor as a tool. Agents without an Apify account can use Apify's prepaid agent tokens; see the [Apify MCP docs](https://docs.apify.com/platform/integrations/mcp).

## Keywords

email verifier, email list cleaner, bulk email checker, disposable email detection, mx check, apify, n8n, mcp, ai agents.
