# How to pull SAM.gov contract opportunities and Grants.gov grants into a spreadsheet

*By Public Data Desk. Disclosure: we make the paid Apify Actor described near the end of this guide. The government data itself is free, and you can follow the Python method without using our product. This guide was prepared with AI assistance.*

SAM.gov lists federal contract opportunities, such as solicitations, presolicitations, and sources sought notices. Grants.gov lists federal grants and other financial assistance. The two sites use different fields, but you can combine their results into one spreadsheet and sort everything by deadline.

[USAspending.gov](https://www.usaspending.gov/) is a third source. Use it to research awards that have already been made, including recipients and amounts. It is not a substitute for checking open opportunities.

## Choose a method

| Method | Cost and requirements | Best for |
| --- | --- | --- |
| Browse the official websites | Free | Occasional searches |
| SAM.gov API plus Grants.gov API | Free; SAM.gov needs a public API key | Repeated, automated exports |
| SAM.gov daily CSV extract plus Grants.gov API | Free; no API key | Avoiding API key setup, if you can download a large file |
| Hosted Actor on Apify | Paid per result | Exports and scheduled runs without maintaining code |

## Option 1: use SAM.gov without the API

SAM.gov publishes a daily Contract Opportunities CSV extract. You can find public data files through [SAM.gov Data Services](https://sam.gov/data-services), or [download the full Contract Opportunities CSV](https://s3.amazonaws.com/falextracts/Contract%20Opportunities/datagov/ContractOpportunitiesFullCSV.csv).

The file was about 216 MB when this guide was checked on December 31, 2026. It contains current and historical notices, including award notices, so filtering it before opening it in a spreadsheet is usually easier. It also mixes mostly UTF-8 text with some Windows-1252 characters. The script below handles both.

The extract is a good no-key option. If you only need a small number of records, use the API instead.

## Option 2: use the official APIs

### SAM.gov Get Opportunities API

Sign in to SAM.gov and request a public API key from the Account Details page. See the [SAM.gov Get Opportunities API documentation](https://open.gsa.gov/api/get-opportunities-public-api/) for current daily request limits, which depend on your account role.

\`\`\`bash
curl -G 'https://api.sam.gov/opportunities/v2/search' \
  --data-urlencode "api_key=$SAM_API_KEY" \
  --data-urlencode 'postedFrom=12/01/2026' \
  --data-urlencode 'postedTo=12/30/2026' \
  --data-urlencode 'ncode=541511' \
  --data-urlencode 'limit=100' \
  --data-urlencode 'offset=0'
\`\`\`

Replace the dates with your own search range. \`postedFrom\` and \`postedTo\` are required, use \`MM/DD/YYYY\`, and can span at most one year. \`ncode\` filters by NAICS code. \`541511\` is custom computer programming services.

Each page returns up to 1,000 records. Despite its name, \`offset\` is a zero-based **page index**: use 0, then 1, then 2. Read the records from \`opportunitiesData\`.

Use \`ptype\` to narrow the notice type. For example, \`o\` means solicitation, \`p\` means presolicitation, \`r\` means sources sought, and \`a\` means award notice. A sources sought notice is usually an agency's market research, not an invitation to submit a final proposal.

### Grants.gov search API

The [Grants.gov search2 API](https://www.grants.gov/api/common/search2) does not require an API key.

\`\`\`bash
curl -X POST 'https://api.grants.gov/v1/api/search2' \
  -H 'Content-Type: application/json' \
  -d '{"keyword":"education","oppStatuses":"forecasted|posted","rows":100,"startRecordNum":0}'
\`\`\`

Results are in \`data.oppHits\`, and \`data.hitCount\` is the total number of matches. Increase \`startRecordNum\` by the number of records received to get the next page. Include \`forecasted\` if you want to prepare for upcoming grants, or use only \`posted\` for opportunities that have been announced.

The search results do not include every eligibility rule or funding amount. For a grant on your shortlist, send its numeric \`id\` as \`{"opportunityId": 361169}\` to \`https://api.grants.gov/v1/api/fetchOpportunity\`. The [fetchOpportunity documentation](https://www.grants.gov/api/common/fetchOpportunity) describes this endpoint. For posted opportunities, check the \`synopsis\` object for fields such as \`awardFloor\`, \`awardCeiling\`, \`costSharing\`, and \`applicantEligibilityDesc\`.

## Combine both sources into one CSV

Download [federal_opportunities.py](federal_opportunities.py). It uses only the Python standard library and needs no additional packages. Edit the filters at the top:

\`\`\`python
CONTRACT_NAICS = "541511"       # Custom computer programming services
GRANT_KEYWORD = "education"
DAYS = 30
MAX_PER_SOURCE = 100           # Maximum collected from each source
\`\`\`

Contract and grant filters are separate because Grants.gov does not classify grants by NAICS code. Grants can remain open long after they open, so the script does not apply the 30-day limit to grants.

To use the SAM.gov API on macOS or Linux, set the key for the current terminal session:

\`\`\`bash
export SAM_API_KEY='your key here'
python3 federal_opportunities.py
\`\`\`

Do not save your key in a shared script or repository.

To use the public extract instead, download it and run the script without \`SAM_API_KEY\`:

\`\`\`bash
unset SAM_API_KEY
curl -fL -o ContractOpportunitiesFullCSV.csv \
  'https://s3.amazonaws.com/falextracts/Contract%20Opportunities/datagov/ContractOpportunitiesFullCSV.csv'
python3 federal_opportunities.py ContractOpportunitiesFullCSV.csv
\`\`\`

On Windows PowerShell, set the key with \`$env:SAM_API_KEY = "your key here"\` and remove it with \`Remove-Item Env:SAM_API_KEY\`. You may need to use \`py\` instead of \`python3\`.

The script writes \`federal-opportunities.csv\`. It skips SAM.gov award notices, inactive notices, and contract deadlines before today, and it removes duplicate records using the source and notice ID. The result limit applies to contracts collected before the final filtering step, so you may get fewer rows than \`MAX_PER_SOURCE\`. The extract reader stops after collecting that many matching active contracts. Increase the limit and confirm you are getting all expected records if completeness matters.

## Open and organize the spreadsheet

- **Excel:** Use Data, then From Text/CSV or Get Data, then From File, then From Text/CSV. Choose UTF-8. Set identifier and opportunity-number columns to Text before loading so leading zeros are preserved.
- **Google Sheets:** Use File, then Import, then Upload. If the import dialog offers an option to convert text to numbers, dates, and formulas, turn it off to preserve identifiers. Check the identifier columns after importing.

Useful columns to add for your team are owner, bid or no-bid decision, eligibility notes, and internal review date. Filter by \`source\` when you want to review contracts and grants separately.

Keep these details in mind:

- SAM.gov deadlines can include a time and UTC offset. Check the official notice for the final submission time.
- Two SAM.gov notices can share a solicitation number because an opportunity was amended or republished. Compare them before deleting either one.
- A blank grant deadline may mean the grant is rolling or that the notice uses a different closing description. Some Grants.gov records also use distant dates. Check the funding announcement.
- Each export is a snapshot. Keep the \`official_url\` and \`retrieved_utc\` columns, and compare \`source\` plus \`id\` between runs to find new records.
- For past awards, the [USAspending API](https://api.usaspending.gov/docs/) can show who won similar work.

## No-code option

Our [SAM.gov Contracts, RFPs and Federal Grants Actor](https://apify.com/alaska-offgrid/sam-gov-contracts-grants-scraper) combines SAM.gov, Grants.gov, and USAspending.gov in one hosted run. Its default sources do not require a SAM.gov API key. You can inspect a [free 30-row sample](../sam-gov-contracts-grants/README.md) first.

1. Open the Actor and sign in to Apify.
2. Choose the sources and filters in the input form, or switch the input editor to JSON and paste settings such as:

\`\`\`json
{
  "sources": ["sam_gov"],
  "naicsCode": "541511, 541512",
  "setAside": ["SBA", "SDVOSBC"],
  "postedWithinDays": 7,
  "maxResultsPerSource": 50
}
\`\`\`

3. Start the run, open its output dataset, and download CSV, Excel, or JSON.
4. If you need regular updates, create a schedule and connect the output through [Apify integrations](https://docs.apify.com/integrations), for example to Google Sheets.

For a grants-only run, leave the contract-specific NAICS, set-aside, and state filters empty:

\`\`\`json
{
  "sources": ["grants_gov"],
  "keywords": ["health", "education"],
  "grantsStatuses": ["posted", "forecasted"],
  "postedWithinDays": 0,
  "includeDetails": true,
  "maxResultsPerSource": 50
}
\`\`\`

As of December 31, 2026, the price is $1.20 per 1,000 records plus a $0.00005 start fee. A 30-record run costs about $0.036. Check the Actor page for current pricing. If you are comfortable running Python, the free methods above return the same underlying public data.

Public Data Desk is not affiliated with or endorsed by GSA, SAM.gov, or Grants.gov.
