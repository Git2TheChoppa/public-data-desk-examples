# NPI cardiovascular disease providers: 11 states

Free dataset extracted from the official CMS NPPES NPI Registry on January 1, 2027 (retrieved 2027-01-02 04:47 UTC).

This is a snapshot of individual providers (NPI-1) returned by the NPPES API for taxonomy description `Cardiovascular Disease` in these states: Alaska, Wyoming, Vermont, North Dakota, South Dakota, Delaware, Montana, Hawaii, Rhode Island, District of Columbia, and New Hampshire.

The combined file has 1,390 unique NPIs. Per-state files keep every record returned for that state query:

| State query | Records |
| --- | ---: |
| AK | 56 |
| WY | 42 |
| VT | 69 |
| ND | 79 |
| SD | 105 |
| DE | 134 |
| MT | 140 |
| HI | 116 |
| RI | 206 |
| DC | 225 |
| NH | 258 |

40 NPIs matched more than one state query, usually because a mailing address and a practice location are in different states. The combined file lists those query states in `matchedQueryStates`. A state query can also return a provider whose displayed practice address is in another state.

The taxonomy search is not limited to providers whose primary specialty is exactly "Internal Medicine, Cardiovascular Disease". Some returned providers have a related primary specialty, such as interventional cardiology or clinical cardiac electrophysiology, and also list cardiovascular disease.

## Files

- `npi1-cardiovascular-disease-11-states.csv` and `.json`: unique NPIs across the 11 state queries.
- `npi1-cardiovascular-disease-<state>.csv` and `.json`: one file pair per state query.

Columns: NPI, enumeration type, entity type, status, name, credential, primary specialty and taxonomy code, primary license number and state, all listed specialties, practice address, mailing address, phone, fax, enumeration date, last updated date, and the official NPPES profile URL. Direct-messaging endpoints and email addresses are not included. The registry itself does not publish a general email list.

Where NPPES lists secondary practice locations, the practice address is the secondary location in the queried state when one exists. Otherwise it is the primary practice location.

## License and source

The provider records are public CMS NPPES data. This compilation and its documentation are released under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). See [LICENSE](LICENSE).

Source: https://npiregistry.cms.hhs.gov/api/?version=2.1

CMS NPPES terms: https://npiregistry.cms.hhs.gov/

The information is self-reported by providers to CMS and may be out of date. An NPI does not by itself confirm a current license. Follow CMS NPPES terms and applicable privacy and marketing laws when using this data. Public Data Desk is not affiliated with or endorsed by CMS.

## Optional paid tool

The same public registry can be queried on demand with the Public Data Desk NPI Registry Scraper: https://apify.com/alaska-offgrid/npi-registry-healthcare-provider-scraper

A free guide to downloading NPI records yourself is here: https://git2thechoppa.github.io/public-data-desk-examples/guides/download-npi-registry-providers-by-state-and-specialty.html
