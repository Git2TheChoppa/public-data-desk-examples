# SAM.gov Contracts, Federal Grants and Awards: free sample (December 31, 2026)

A free 30-row sample from the Public Data Desk **SAM.gov Scraper: Government Contracts, RFPs & Federal Grants** on Apify Store.

The sample file is [sample-30-federal-contracts-grants-awards-2026-12-31.csv](sample-30-federal-contracts-grants-awards-2026-12-31.csv). It is the default output of one run on December 31, 2026: the 10 newest SAM.gov contract opportunities, the 10 newest posted Grants.gov opportunities, and the 10 newest USAspending.gov contract awards. Each row has the source, record type, notice or award number, title, agency, status, posted date, response deadline or end date, amounts, recipient (for awards), NAICS codes, set-aside, place-of-performance state, and a link to the official record.

## Get fresh data on demand

The full Actor returns current records whenever it runs, with filters for keywords, NAICS codes, agency, contract set-aside, posting date, place-of-performance state, funding amount, grant status, and award type. Results export to CSV, Excel, or JSON, and scheduled runs can feed bid alerts.

- Actor page: https://apify.com/alaska-offgrid/sam-gov-contracts-grants-scraper
- Price: $1.20 per 1,000 records returned, plus a small Actor start fee ($0.00005). The default run of 30 records costs about $0.036.
- Payment: through your Apify account (card billing on Apify). No crypto wallet is needed.

Example input for a small IT contractor:

```json
{
  "sources": ["sam_gov", "usaspending"],
  "keywords": ["software", "information technology"],
  "naicsCode": "541511, 541512",
  "agency": "Department of Defense",
  "setAside": ["SBA", "SDVOSBC"],
  "postedWithinDays": 7,
  "maxResultsPerSource": 50
}
```

## Sources and limits

Records come from official US government sources: the public SAM.gov daily Contract Opportunities extract, the Grants.gov API, and the USAspending.gov API. The same records are free to search on those sites. The Actor sells the combined, filtered, consistently formatted output and scheduled delivery, not exclusive access to the data.

This sample is a snapshot from December 31, 2026. Notices change, and deadlines can be amended, so confirm details on the linked official page before bidding or applying.

For a free local search of the same sources, see the [Public Data Desk MCP server](../public-data-mcp/). For a free spreadsheet sample of grant opportunities only, see [federal grant opportunities](../federal-grant-opportunities-2027/).
