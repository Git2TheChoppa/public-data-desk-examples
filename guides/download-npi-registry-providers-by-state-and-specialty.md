# How to download NPI registry provider lists by state and specialty

*By Public Data Desk. Disclosure: we make the paid Apify Actor described near the end of this guide. The CMS data is free, and the Python method below works without our product. This guide was prepared with AI assistance.*

The Centers for Medicare & Medicaid Services (CMS) publishes National Provider Identifier records through the National Plan and Provider Enumeration System (NPPES). You can use these records to build a list of clinicians, clinics, or hospitals by state and specialty.

An NPI is a 10-digit identifier. **NPI-1** records are individual providers, and **NPI-2** records are organizations. The registry contains practice addresses, phone numbers, and specialty classifications. It does not provide a general email list.

## Choose a method

| Method | Best for | Cost |
| --- | --- | --- |
| [NPPES NPI Registry website](https://npiregistry.cms.hhs.gov/) | Looking up a few providers | Free |
| NPPES API | Filtered lists of up to 1,200 results per search | Free, no API key |
| NPPES downloadable data files | Complete statewide or national datasets | Free |
| Hosted Actor on Apify | Filtered exports without maintaining code | Paid per result |

## 1. Choose the right search filters

The [official NPPES API documentation](https://npiregistry.cms.hhs.gov/api-page) describes version 2.1. Include \`version=2.1\` in every request, because earlier versions are retired.

This request searches for individual dentists with a practice location in Juneau, Alaska:

\`\`\`bash
curl -G 'https://npiregistry.cms.hhs.gov/api/' \
  --data-urlencode 'version=2.1' \
  --data-urlencode 'state=AK' \
  --data-urlencode 'city=Juneau' \
  --data-urlencode 'taxonomy_description=Dentist' \
  --data-urlencode 'enumeration_type=NPI-1' \
  --data-urlencode 'address_purpose=LOCATION' \
  --data-urlencode 'limit=200' \
  --data-urlencode 'pretty=true'
\`\`\`

Common parameters:

- \`state\`: a two-letter state abbreviation such as \`AK\` or \`TX\`.
- \`taxonomy_description\`: a specialty name such as \`Dentist\`, \`Family Medicine\`, or \`Cardiovascular Disease\`.
- \`enumeration_type\`: \`NPI-1\` or \`NPI-2\`. Leave it out to include both.
- \`address_purpose=LOCATION\`: search practice locations. If you omit this, CMS can also match mailing addresses. Use \`PRIMARY\` for primary practice locations only.
- \`city\` or \`postal_code\`: narrow a large search. Postal codes also accept trailing wildcards, such as \`995*\`.

A state alone is not enough. Add a specialty, city, ZIP code, or name. Adding only a provider type does not satisfy this requirement.

Specialty searches use healthcare provider taxonomy descriptions. You can look up exact names in the [NUCC provider taxonomy code set](https://www.nucc.org/index.php/code-sets-mainmenu-41/provider-taxonomy-mainmenu-40/csv-mainmenu-57). A provider can have several taxonomies, and a search can match a secondary specialty. If you need only providers whose main specialty matches, filter the exported results on the primary taxonomy.

## 2. Download a CSV with free Python

Download [npi_providers.py](npi_providers.py). It uses only the Python standard library. Edit the settings at the top of the file and run it:

\`\`\`python
STATES = ["AK", "WA"]
SPECIALTIES = ["Dentist", "Family Medicine"]
PROVIDER_TYPE = "NPI-1"  # NPI-1: individuals; NPI-2: organizations; "": both
CITIES = {}
\`\`\`

\`\`\`bash
python3 npi_providers.py
\`\`\`

The default settings cover states and specialties that may exceed the API limit. Start with a city to test the output:

\`\`\`python
STATES = ["AK"]
CITIES = {"AK": ["Juneau"]}
\`\`\`

The script writes \`npi-providers.csv\`. Each row contains the NPI, name, credential, primary and other specialties, reported license, practice address, phone, last update date, and a link to the official profile. Only active records are kept.

Choose addresses by their \`address_purpose\` field rather than assuming a fixed position in the response array. The \`addresses\` array contains the primary practice and mailing addresses, while \`practiceLocations\` contains additional practice locations. A provider can have a primary practice in one city and a secondary location in the city you searched. The script selects an address matching the state and, when possible, the city.

The script keeps one row per provider per searched state. A provider practicing in two of your searched states can therefore appear twice, once for each state. Deduplicate on \`npi\` if you want one row per provider overall.

## 3. Handle the API result limit

The API returns at most 200 results per request. The default is only 10. Use \`skip\` values of 0, 200, 400, 600, 800, and 1000 to retrieve up to 1,200 results for a single search.

The script prints a warning when it reaches that limit. When that happens, split the search into cities or ZIP code prefixes. For example, you can change the script's \`city\` parameter to \`postal_code\` and run separate searches for \`995*\`, \`996*\`, \`997*\`, \`998*\`, and \`999*\` in Alaska. Add a city as well only if you need an even narrower search.

Check that your smaller searches cover the whole area you care about. Splitting by a handful of major cities will miss rural providers. If any smaller search also reaches 1,200 results, split it again.

## 4. Use the bulk files for a complete dataset

For an entire state, the free [NPPES downloadable data files](https://download.cms.gov/nppes/NPI_Files.html) are usually a better choice. CMS provides a monthly full file and smaller weekly and daily updates.

1. Download the latest full monthly ZIP file and its accompanying documentation.
2. Extract the main NPPES data CSV.
3. Filter by the practice location state and the healthcare provider taxonomy codes you need. Taxonomy codes are stored in several columns, one for each specialty the provider lists, so check all of them.
4. Apply later update files if you need more recent data, matching records by NPI.

The full file is large. Use Python, a database, or a tool such as DuckDB to filter it before opening the result in Excel. Do not load the entire national file directly into a worksheet.

## 5. Open the CSV in Excel or Google Sheets

In Excel, use **Data**, then **From Text/CSV**, and choose UTF-8. In Google Sheets, use **File**, then **Import**. Import NPIs, ZIP codes, license numbers, and phone numbers as text. ZIP codes in many northeastern states begin with zero, and automatic number conversion removes that zero.

Before relying on the list:

- Check the \`last_updated\` date. Providers report their own information, and some records have not changed in years.
- Verify licenses with the relevant state licensing board. CMS states that issuing an NPI does not confirm that a provider is licensed or credentialed.
- Confirm directly with the office whether the provider is accepting new patients or participates in a particular insurance plan. The registry does not establish either fact.
- Follow CMS terms and applicable privacy and marketing laws if you use the data for outreach.

## No-code option

Our [NPI Registry Healthcare Providers Actor](https://apify.com/alaska-offgrid/npi-registry-healthcare-provider-scraper) queries the same CMS API and returns a flat table. You can inspect a [free 20-row sample](../npi-healthcare-providers/README.md) first.

1. Open the Actor and sign in to Apify.
2. Enter states, specialties, and any other filters. The input editor also accepts JSON:

\`\`\`json
{
  "states": ["TX"],
  "taxonomies": ["Family Medicine"],
  "enumerationType": "NPI-1",
  "maxResults": 50
}
\`\`\`

3. Start the run and download the output dataset as CSV, Excel, or JSON.

Use \`NPI-2\` as \`enumerationType\` for organizations. The Actor removes duplicate NPIs within a run. It still depends on the CMS API, so split large searches into cities or ZIP codes when you need more complete coverage.

As of December 31, 2026, the price is $0.80 per 1,000 provider records plus a $0.00005 start fee. A 20-record run costs about $0.016. Check the Actor page for current pricing. For a one-time lookup or a complete national analysis, the free CMS options may be all you need.

Public Data Desk is not affiliated with or endorsed by CMS.
