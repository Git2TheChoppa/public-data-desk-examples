# Public Data Desk MCP: Federal Contracts, Grants, Healthcare and Public Data

<!-- mcp-name: io.github.Git2TheChoppa/public-data-desk -->

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-git2thechoppa-public-data-desk-examples-36361e59/badge.svg)](https://www.tensorblock.co/mcp/servers/github-git2thechoppa-public-data-desk-examples-36361e59)


Public Data Desk is a local MCP server for AI assistants and developers. It runs on your computer and needs no dependencies. Its free tools connect directly to official public data sources.

- **Free, no account:** search SAM.gov contract opportunities, Grants.gov grants, and USAspending awards.
- **Free, no account:** search the CMS NPI Registry for US healthcare providers and clinics.
- **Optional paid tools:** run any of Public Data Desk's 29 existing public Apify tools, including company jobs, SEC filings, app reviews, email verification, website contacts, and PDF extraction. These use your own Apify account and are billed by Apify per result.

## Install

### Claude Desktop

Download [public-data-desk-mcp.mcpb](https://github.com/Git2TheChoppa/public-data-desk-examples/releases/download/public-data-mcp-v1.0.0/public-data-desk-mcp.mcpb) and open it with Claude Desktop. Leave the Apify token empty to use only the free tools.

### Cursor, Claude Code, and other MCP clients

Requires Node.js 18 or newer.

```bash
git clone https://github.com/Git2TheChoppa/public-data-desk-examples.git
```

Add this to your MCP client configuration, replacing the path with the absolute path on your computer:

```json
{
  "mcpServers": {
    "public-data-desk": {
      "command": "node",
      "args": ["/absolute/path/to/public-data-desk-examples/public-data-mcp/server/index.mjs"]
    }
  }
}
```

Claude Code:

```bash
claude mcp add public-data-desk -- node /absolute/path/to/public-data-desk-examples/public-data-mcp/server/index.mjs
```

For paid tools, add an "env" object containing your own "APIFY_TOKEN". Get the token from Apify Console under Settings, API & Integrations.

## Tools

| Tool | Cost | Description |
| --- | --- | --- |
| search_federal_contracts_grants | Free | Search federal contracts, grants, and awards by keyword, agency, NAICS code, state, or small-business set-aside. |
| search_healthcare_providers | Free | Search healthcare providers by state, city, ZIP code, specialty, name, or NPI. |
| list_paid_data_tools | Free | List hosted tools, prices, and required inputs. |
| run_paid_data_tool | Pay per result | Run a hosted tool after the user approves the charge. Defaults to 20 results and a $0.10 spending cap. |
| get_data_run | Free | Retrieve results from an existing hosted run. |

All data tools return JSON or CSV.

## Examples

Ask your assistant:

- "Find small-business construction contracts in Texas posted in the last 30 days."
- "Show open federal grants about education."
- "Find dentists in Austin, Texas."

From the command line, in this directory:

```bash
node server/index.mjs --call search_healthcare_providers '{"states":["TX"],"cities":["Austin"],"taxonomies":["Dentist"],"maxResults":3}'

node server/index.mjs --call search_federal_contracts_grants '{"sources":["sam_gov","grants_gov","usaspending"],"keywords":["education"],"maxResultsPerSource":3}'

node server/index.mjs --call list_paid_data_tools '{"query":"jobs"}'
```

SAM.gov searches stream the official public daily extract and can take longer than the other sources. To limit a search, set sources. An optional SAM_API_KEY environment variable switches SAM.gov searches to the official SAM.gov API.

## Privacy and data

The free tools send queries directly to the official US government sources. Paid tools send requests to Apify using your own token. This server has no telemetry and stores no credentials. Returned data comes from public sources; follow the applicable terms and privacy laws when using contact information. Public Data Desk is not affiliated with the US government.

MIT licensed. Built by **Public Data Desk**.
