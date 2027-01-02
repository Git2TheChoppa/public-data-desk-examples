# NPI Registry Healthcare Providers: free sample (December 31, 2026)

A free 20-row sample from the Public Data Desk **NPI Registry Scraper: CMS Doctor List & Healthcare Providers** on Apify Store.

The sample files are [sample-20-alaska-cardiologists-2026-12-31.csv](sample-20-alaska-cardiologists-2026-12-31.csv) and [sample-20-alaska-cardiologists-2026-12-31.json](sample-20-alaska-cardiologists-2026-12-31.json). They are the default output of one run on December 31, 2026: up to 20 active individual providers (NPI-1) in Alaska whose specialty is Cardiovascular Disease. Each row has the NPI, provider name, credential, primary specialty and taxonomy code, license number and state, all listed specialties, practice and mailing addresses, phone and fax, enumeration and last-updated dates, and a link to the official NPPES profile. The JSON file keeps the full field set, including secondary taxonomies.

## Get fresh data on demand

The full Actor queries the official CMS NPPES NPI Registry API whenever it runs. Filter by state, city, ZIP code, specialty (taxonomy), provider or organization name, provider type (individual clinicians or organizations), and exact NPI numbers. Results export to CSV, Excel, or JSON.

- Actor page: https://apify.com/alaska-offgrid/npi-registry-healthcare-provider-scraper
- Price: $0.80 per 1,000 provider records returned, plus a small Actor start fee ($0.00005). The default run of 20 records costs about $0.016.
- Payment: through your Apify account (card billing on Apify). No crypto wallet is needed.

Example input for family medicine doctors in Texas:

```json
{
  "states": ["TX"],
  "taxonomies": ["Family Medicine"],
  "enumerationType": "NPI-1",
  "maxResults": 50
}
```

## Sources and limits

Records come from the official CMS NPPES NPI Registry, which is free to search at https://npiregistry.cms.hhs.gov/. The Actor sells filtered, consistently formatted output, not exclusive access to the data. CMS requires at least one search criterion besides a state on its own, so combine a state with a specialty, city, ZIP code, or name.

The registry does not include email addresses. The information is self-reported by providers to CMS and may be out of date; an NPI does not by itself confirm a current license. This sample is a snapshot from December 31, 2026.

Follow CMS NPPES terms and applicable privacy and marketing laws when using this data. Public Data Desk is not affiliated with or endorsed by CMS.

A larger free CC0 dataset of individual providers returned for the cardiovascular disease taxonomy in 11 states is in [datasets/npi-cardiovascular-disease-11-states](../datasets/npi-cardiovascular-disease-11-states/).
