# How to download CMS Open Payments records by state, specialty, or company

*By Public Data Desk. Disclosure: we make the paid Apify Actor described near the end of this guide. The CMS data is free, and the Python method below works without our product. This guide was prepared with AI assistance.*

The Centers for Medicare & Medicaid Services (CMS) publishes Open Payments, the federal database of payments and other transfers of value from drug, medical device, and medical supply companies to physicians and teaching hospitals. It is often called the Sunshine Act database. Each record names the recipient, the paying company, the amount, the date, the nature of the payment, and often the related drug or device.

You can use these records to review industry payments to clinicians, compare companies or products, or join payment history to provider lists by NPI.

## Choose a method

| Method | Best for | Cost |
| --- | --- | --- |
| [Open Payments website](https://openpaymentsdata.cms.gov/) | Looking up one physician, hospital, or company | Free |
| Open Payments datastore API | Filtered lists by state, specialty, company, product, or NPI | Free, no API key |
| Open Payments downloadable CSV files | Complete program years | Free |
| Hosted Actor on Apify | Filtered exports without maintaining code | Paid per result |

## 1. Know the three payment types

CMS publishes three detailed datasets for each program year:

- **General payments:** meals, consulting fees, speaker compensation, travel, gifts, royalties, and similar transfers of value.
- **Research payments:** payments associated with research studies, including the study name and sometimes a ClinicalTrials.gov identifier.
- **Ownership interests:** ownership or investment interests held by physicians or their immediate family members.

Program years 2019 through 2025 are available. The latest publication is dated June 30, 2026.

## 2. Query the datastore API

Each dataset has an identifier. You can list them from the CMS metastore:

```bash
curl -s -A 'curl/8.0' 'https://openpaymentsdata.cms.gov/api/1/metastore/schemas/dataset/items'
```

Look for titles such as `2025 General Payment Data`. For the June 30, 2026 publication, the 2025 general payment dataset identifier is `fb0b1734-1410-429d-92f6-3f4b35218e5e`. CMS can replace identifiers when it republishes data, so read them from the metastore if a query returns an error.

This request returns general payments to recipients in Alaska whose primary specialty contains "Cardiology":

```bash
curl -s -A 'curl/8.0' -H 'Content-Type: application/json' \
  -X POST 'https://openpaymentsdata.cms.gov/api/1/datastore/query/fb0b1734-1410-429d-92f6-3f4b35218e5e/0' \
  -d '{
    "conditions": [
      {"property": "recipient_state", "value": "AK", "operator": "="},
      {"property": "covered_recipient_specialty_1", "value": "%Cardiology%", "operator": "like"}
    ],
    "limit": 25,
    "offset": 0,
    "results": true
  }'
```

Useful fields for filters:

- `recipient_state` and `recipient_city`: the recipient's business address.
- `covered_recipient_npi`: the recipient's 10-digit NPI. Ownership records use `physician_npi`.
- `covered_recipient_last_name` and `covered_recipient_first_name`: exact name match, not case sensitive.
- `covered_recipient_specialty_1`: specialty text such as `Allopathic & Osteopathic Physicians|Internal Medicine|Cardiovascular Disease`. Use `like` with `%` on both sides to match part of it.
- `applicable_manufacturer_or_applicable_gpo_making_payment_name`: the paying company.
- `nature_of_payment_or_transfer_of_value`: for example `Consulting Fee` or `Food and Beverage`.
- `name_of_drug_or_biological_or_device_or_medical_supply_1` through `_5`: related products.

The API returns at most 500 rows per request. Increase `offset` by the number of rows returned to get the next page.

Two practical notes:

- Send queries with POST and a JSON body. Some clients that send the query in the URL do not apply the filters.
- Avoid `sorts` and `count` on broad text searches. Sorting or counting a large text match can take minutes or time out, while the same filter without them returns in a few seconds.

Amount filters are best applied after download. In testing, a numeric comparison on `total_amount_of_payment_usdollars` did not reliably limit the results.

## 3. Download a CSV with free Python

Download [open_payments.py](open_payments.py). It uses only the Python standard library. Edit the settings at the top of the file and run it:

```python
PROGRAM_YEAR = "2025"
PAYMENT_TYPE = "general"  # general, research, or ownership
STATES = ["AK"]
SPECIALTIES = ["Cardiology"]
COMPANY_NAMES = []
MAX_RECORDS = 200
```

```bash
python3 open_payments.py
```

The script looks up the dataset identifier, applies the filters, pages through the results, removes duplicate record IDs, and writes `open-payments.csv`. With the default settings it writes the 121 matching Alaska cardiology payment records for 2025.

To search one company instead, clear the specialty and set `COMPANY_NAMES = ["Pfizer"]`. To pull payments for specific physicians, add a condition on `covered_recipient_npi` in the script.

## 4. Use the bulk files for a complete year

For a full program year, download the CSV from the dataset page on [openpaymentsdata.cms.gov](https://openpaymentsdata.cms.gov/). A single general payment year contains millions of rows, so filter it with Python, a database, or DuckDB before opening it in a spreadsheet.

## 5. Open the CSV in Excel or Google Sheets

In Excel, use **Data**, then **From Text/CSV**, and choose UTF-8. In Google Sheets, use **File**, then **Import**. Import NPIs, record IDs, and ZIP codes as text.

Before relying on the data:

- A payment does not by itself show an improper relationship. Many records are meals or educational items reported under the Sunshine Act.
- Recipients can dispute records, and CMS marks disputed records. Check the dispute field when it matters.
- Names and specialties are reported by the paying companies and may differ from the NPI Registry.
- Follow CMS terms and applicable laws if you use the data for outreach or publication.

## No-code option

Our [CMS Open Payments Scraper](https://apify.com/alaska-offgrid/cms-open-payments-scraper) queries the same CMS API and returns a flat table with normalized dates, amounts, and product fields. You can inspect a [free 25-row sample](../cms-open-payments/README.md) first.

1. Open the Actor and sign in to Apify.
2. Enter program years, payment types, and any filters. The input editor also accepts JSON:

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

3. Start the run and download the output dataset as CSV, Excel, or JSON.

The Actor removes duplicate records within a run and can filter by minimum and maximum amount after download. It returns up to 10,000 records per run.

As of December 31, 2026, the price is $1.20 per 1,000 payment records plus a $0.00005 start fee. A 25-record run costs about $0.03. Check the Actor page for current pricing. For a one-time lookup or a complete program year, the free CMS options may be all you need.

Public Data Desk is not affiliated with or endorsed by CMS.
