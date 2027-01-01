# CMS Open Payments: free sample (December 31, 2026)

A free 25-row sample from the Public Data Desk **CMS Open Payments Scraper: Physician & Pharma Payment Records** on Apify Store.

The sample files are [sample-25-alaska-cardiology-payments-2026-12-31.csv](sample-25-alaska-cardiology-payments-2026-12-31.csv) and [sample-25-alaska-cardiology-payments-2026-12-31.json](sample-25-alaska-cardiology-payments-2026-12-31.json). They are the default output of one run on December 31, 2026: up to 25 general payment records for program year 2025 whose recipient is in Alaska and whose specialty contains Cardiology. The 25 records total $5,247.59. Each row has the CMS record ID, program year, payment type, recipient name and NPI, specialty, city, state, ZIP code, paying company, amount, payment date, nature and form of payment, related product, and a link to the recipient's NPPES profile. The JSON file keeps the full field set, including all related products, company identifiers, and publication details.

## Get fresh data on demand

The full Actor queries the official CMS Open Payments datastore API whenever it runs. Filter by program year (2019 to 2025), payment type (general, research, or ownership), state, city, specialty, recipient NPI or name, paying company, drug or device, nature of payment, teaching hospital, and amount. Results export to CSV, Excel, or JSON.

- Actor page: https://apify.com/alaska-offgrid/cms-open-payments-scraper
- How-to guide: [How to download CMS Open Payments records by state, specialty, or company](../guides/cms-open-payments-by-state-specialty-or-company.md)
- Price: $1.20 per 1,000 payment records returned, plus a small Actor start fee ($0.00005). The default run of 25 records costs about $0.03.
- Payment: through your Apify account (card billing on Apify). No crypto wallet is needed.

Example input for Pfizer consulting fees in Texas:

```json
{
  "programYears": ["2025"],
  "paymentTypes": ["general"],
  "states": ["TX"],
  "companyNames": ["Pfizer"],
  "naturesOfPayment": ["Consulting Fee"],
  "maxResults": 100
}
```

## Sources and limits

Records come from the official CMS Open Payments database, which is free to search at https://openpaymentsdata.cms.gov/. The Actor sells filtered, consistently formatted output, not exclusive access to the data. The default state and specialty are Alaska and Cardiology; clear them to search other recipients.

A reported payment does not by itself show an improper relationship. Recipients can dispute records. This sample is a snapshot from December 31, 2026.

Follow CMS terms and applicable laws when using this data. Public Data Desk is not affiliated with or endorsed by CMS.
