# More Public Data Desk Actors: jobs, app reviews, research and website monitoring

These 16 hosted Actors complement the [main examples catalog](../README.md#hosted-apify-actors-instant-run-pay-per-event). Open any Actor on Apify to run it in your browser and export JSON, CSV or Excel. The inputs below are the current examples published on each Actor.

## Run an example

From the repository root, with Python 3.9 or newer:

```bash
python3 guides/run_catalog_example.py --list
python3 guides/run_catalog_example.py workday-jobs-scraper --dry-run

export APIFY_TOKEN="YOUR_APIFY_TOKEN"
python3 guides/run_catalog_example.py workday-jobs-scraper --limit 5 --max-charge 0.10
```

A dry run only prints the planned request. A live run starts a paid Actor on your Apify account and prints its results as JSON. The runner uses a default maximum charge of $0.10 and prints up to 10 results. Both limits can be changed with the options above.

Prices below were taken from the Apify Store on January 1, 2027. The billing unit is shown for each Actor. A separate Actor start fee applies. Check the linked Actor page for current pricing and all available inputs.

## Jobs and app research

### workday-jobs-scraper

[**Workday Jobs Scraper: myworkdayjobs.com Careers & Monitor** on Apify](https://apify.com/alaska-offgrid/workday-jobs-scraper)

Public example task: [NVIDIA and Salesforce software jobs](https://apify.com/alaska-offgrid/workday-jobs-scraper/examples/nvidia-and-salesforce-software-jobs)

Scrape open jobs from any Fortune 500 Workday careers site (myworkdayjobs.com), bypassing Workday's 2,000-result cap via facet partitioning. Extracts descriptions, locations, remote flags, salaries, seniority, and posted dates, plus monitor mode.

**Price per 1,000:** $1.50 (Job scraped)

```json
{
  "careerSites": [
    "https://salesforce.wd12.myworkdayjobs.com/External_Career_Site",
    "https://mastercard.wd1.myworkdayjobs.com/CorporateCareers",
    "https://pfizer.wd1.myworkdayjobs.com/PfizerCareers"
  ],
  "maxItems": 30,
  "maxItemsPerCompany": 10
}
```

```bash
python3 guides/run_catalog_example.py workday-jobs-scraper --dry-run
```

### remote-jobs-aggregator

[**Remote Jobs Scraper: RemoteOK, WWR, Jobicy & HN (Deduped)** on Apify](https://apify.com/alaska-offgrid/remote-jobs-aggregator)

Public example task: [Remote Python jobs from the last 30 days](https://apify.com/alaska-offgrid/remote-jobs-aggregator/examples/remote-python-jobs-last-30-days)

Scrape & deduplicate remote jobs from Remote OK, We Work Remotely, Jobicy & Hacker News Who Is Hiring. Returns structured JSON with parsed salary, seniority, tech skills, regions & apply links. Monitor mode for new jobs only.

**Price per 1,000:** $5.00 (Job scraped)

```json
{
  "postedWithinDays": 14,
  "maxItems": 50
}
```

```bash
python3 guides/run_catalog_example.py remote-jobs-aggregator --dry-run
```

### enterprise-ats-jobs-scraper

[**Enterprise ATS Jobs Scraper: Oracle, Taleo, iCIMS & BambooHR** on Apify](https://apify.com/alaska-offgrid/enterprise-ats-jobs-scraper)

Public example task: [Zendesk and Oatly open jobs](https://apify.com/alaska-offgrid/enterprise-ats-jobs-scraper/examples/zendesk-and-oatly-open-jobs)

Scrape open jobs from Oracle Recruiting Cloud, Taleo, iCIMS, BambooHR, Teamtailor, and Rippling career pages in one unified schema. Extracts title, location, department, parsed salary, full description, and apply URL with new-job monitor mode.

**Price per 1,000:** $2.00 (Job)

```json
{
  "companies": [
    "Zendesk | https://zendesk.bamboohr.com/careers",
    "https://oatly.teamtailor.com/jobs"
  ],
  "maxItems": 4,
  "maxItemsPerCompany": 2
}
```

```bash
python3 guides/run_catalog_example.py enterprise-ats-jobs-scraper --dry-run
```

### apple-app-store-reviews-monitor

[**App Store & Google Play Reviews Scraper: Sentiment & Monitor** on Apify](https://apify.com/alaska-offgrid/apple-app-store-reviews-monitor)

Public example task: [Recent Duolingo App Store reviews](https://apify.com/alaska-offgrid/apple-app-store-reviews-monitor/examples/recent-duolingo-app-store-reviews)

Extract Apple App Store and Google Play reviews and app metadata in one run. Includes ratings, review text, sentiment, 13 topic tags, bug and feature-request flags, per-version stats, rating-drop alerts, and new-review monitor mode.

**Price per 1,000:** $0.15 (Review or app record)

```json
{
  "apps": [
    "com.duolingo",
    "ios:570060128"
  ],
  "stores": [
    "google_play",
    "app_store"
  ],
  "countries": [
    "us"
  ],
  "reviewsPerApp": 50
}
```

```bash
python3 guides/run_catalog_example.py apple-app-store-reviews-monitor --dry-run
```

### app-store-keyword-rank-tracker

[**App Store Keyword Rank Tracker: iOS ASO Rankings by Country** on Apify](https://apify.com/alaska-offgrid/app-store-keyword-rank-tracker)

Public example task: [Duolingo rank for learn Spanish](https://apify.com/alaska-offgrid/app-store-keyword-rank-tracker/examples/duolingo-rank-for-learn-spanish)

Track iOS App Store keyword rankings across any country storefront. Returns one row per app, keyword, and country with current rank, rank change since last run, top competitors, rating counts, and keyword competitiveness score.

**Price per 1,000:** $1.50 (Ranking checked)

```json
{
  "apps": [
    "https://apps.apple.com/us/app/duolingo-language-lessons/id570060128"
  ],
  "keywords": [
    "learn spanish",
    "language learning"
  ],
  "countries": [
    "us",
    "gb"
  ]
}
```

```bash
python3 guides/run_catalog_example.py app-store-keyword-rank-tracker --dry-run
```

## Research, news and newsletters

### academic-paper-search

[**Academic Paper Search: arXiv, PubMed, Crossref & PDFs** on Apify](https://apify.com/alaska-offgrid/academic-paper-search)

Public example task: [Open-access papers on retrieval augmented generation](https://apify.com/alaska-offgrid/academic-paper-search/examples/open-access-papers-on-retrieval-augmented-generation)

Search scholarly papers across Crossref, arXiv, Europe PMC (PubMed), and optional OpenAlex in one run. Returns DOI-deduplicated records with abstracts, citation counts, open-access PDF links (Unpaywall), BibTeX, and new-paper monitor mode.

**Price per 1,000:** $4.00 (Paper returned)

```json
{
  "queries": [
    "retrieval augmented generation"
  ],
  "maxResultsPerQuery": 20,
  "yearFrom": 2024
}
```

```bash
python3 guides/run_catalog_example.py academic-paper-search --dry-run
```

### hacker-news-monitor

[**Hacker News Scraper: Stories, Comments & Brand Mentions** on Apify](https://apify.com/alaska-offgrid/hacker-news-monitor)

Public example task: [Recent Show HN launches](https://apify.com/alaska-offgrid/hacker-news-monitor/examples/recent-show-hn-launches)

Monitor brand, product, competitor, and domain mentions across Hacker News stories and comments via the official Algolia HN API. Filter Show HN, Ask HN, Launch HN, points, and comment threads as Markdown with new-mention monitor mode.

**Price per 1,000:** $3.00 (Story or comment returned)

```json
{
  "queries": [
    "apify",
    "site:github.com"
  ],
  "searchIn": "both",
  "daysBack": 30,
  "maxResultsPerQuery": 20
}
```

```bash
python3 guides/run_catalog_example.py hacker-news-monitor --dry-run
```

### rss-feed-monitor

[**RSS, Atom & JSON Feed Scraper: Auto-Discover & Full Text** on Apify](https://apify.com/alaska-offgrid/rss-feed-monitor)

Public example task: [Latest Cloudflare and Simon Willison posts](https://apify.com/alaska-offgrid/rss-feed-monitor/examples/latest-cloudflare-and-simon-willison-posts)

Auto-discover and scrape RSS, Atom, and JSON feeds from any website or feed URL into one unified schema with title, date, author, Markdown content, optional full article text, cross-feed deduping, and new-item monitor mode.

**Price per 1,000:** $4.00 (Feed item returned)

```json
{
  "urls": [
    "https://blog.cloudflare.com",
    "https://simonwillison.net"
  ],
  "maxItemsPerFeed": 10
}
```

```bash
python3 guides/run_catalog_example.py rss-feed-monitor --dry-run
```

### substack-scraper

[**Substack Newsletter Scraper: Posts, Full Markdown & Monitor** on Apify](https://apify.com/alaska-offgrid/substack-scraper)

Public example task: [Recent Lenny's Newsletter posts](https://apify.com/alaska-offgrid/substack-scraper/examples/recent-lenny-newsletter-posts)

Scrape public archives of any Substack newsletter, including custom domains. Returns structured rows with title, publish date, authors, tags, likes, comments, restacks, and full Markdown text, plus new-post monitor mode.

**Price per 1,000:** $1.80 (Post scraped)

```json
{
  "publications": [
    "astralcodexten",
    "https://www.lennysnewsletter.com",
    "https://newsletter.pragmaticengineer.com"
  ],
  "maxPostsPerPublication": 10,
  "maxItems": 30
}
```

```bash
python3 guides/run_catalog_example.py substack-scraper --dry-run
```

## Websites and monitoring

### website-change-monitor

[**Website Change Detection Monitor: Page Diff & Keyword Alerts** on Apify](https://apify.com/alaska-offgrid/website-change-monitor)

Public example task: [Check Python downloads page for changes](https://apify.com/alaska-offgrid/website-change-monitor/examples/check-python-downloads-page-for-changes)

Monitor any list of web pages for competitor pricing, policy, or content changes. Compares main text or CSS-selected sections against the previous run and outputs added/removed lines, change %, keyword hits, and Markdown diffs.

**Price per 1,000:** $4.00 (Page checked)

```json
{
  "urls": [
    "https://www.python.org/downloads/",
    "https://example.com"
  ],
  "keywords": [
    "release"
  ]
}
```

```bash
python3 guides/run_catalog_example.py website-change-monitor --dry-run
```

### wayback-machine-page-history

[**Wayback Machine Scraper: Page History, Markdown & Diffs** on Apify](https://apify.com/alaska-offgrid/wayback-machine-page-history)

Public example task: [Wikipedia homepage archive history](https://apify.com/alaska-offgrid/wayback-machine-page-history/examples/wikipedia-homepage-archive-history)

Query Internet Archive Wayback Machine captures via the official CDX API for any URL or domain. Collapse to unique content digests or daily/monthly/yearly snapshots, optionally extract clean Markdown and line-by-line diffs between versions.

**Price per 1,000:** $4.00 (Snapshot returned)

```json
{
  "urls": [
    "apify.com/pricing"
  ],
  "collapse": "year",
  "maxSnapshotsPerUrl": 5,
  "fetchContent": true
}
```

```bash
python3 guides/run_catalog_example.py wayback-machine-page-history --dry-run
```

### seo-site-audit-broken-link-checker

[**Technical SEO Audit & Broken Link Checker: Website Crawler** on Apify](https://apify.com/alaska-offgrid/seo-site-audit-broken-link-checker)

Public example task: [Broken links on Books to Scrape](https://apify.com/alaska-offgrid/seo-site-audit-broken-link-checker/examples/broken-links-on-books-to-scrape)

Crawl any website for technical SEO issues and broken links. Audits titles, meta descriptions, H1s, canonicals, noindex/robots, image alt text, hreflang, JSON-LD, redirect chains, and broken internal/external links with severity-ranked issues and 0-100 scores.

**Price per 1,000:** $6.00 (Page audited)

```json
{
  "startUrls": [
    "https://books.toscrape.com"
  ],
  "maxPagesPerSite": 25
}
```

```bash
python3 guides/run_catalog_example.py seo-site-audit-broken-link-checker --dry-run
```

### website-tech-stack-detector

[**Website Tech Stack Detector: Wappalyzer & BuiltWith Alt** on Apify](https://apify.com/alaska-offgrid/website-tech-stack-detector)

Public example task: [Tech stack of Vercel and WordPress](https://apify.com/alaska-offgrid/website-tech-stack-detector/examples/tech-stack-of-vercel-and-wordpress)

Bulk website technology checker & B2B lead enrichment tool. Detect CMS, ecommerce (Shopify, WooCommerce), analytics, frameworks, payments, CDN & hosting from public homepages with confidence scores, versions & change tracking.

**Price per 1,000:** $4.00 (Site)

```json
{
  "urls": [
    "wordpress.org",
    "vercel.com"
  ],
  "maxItems": 2
}
```

```bash
python3 guides/run_catalog_example.py website-tech-stack-detector --dry-run
```

### open-source-package-monitor

[**Open-Source Package Monitor: Releases, CVEs & Scorecards** on Apify](https://apify.com/alaska-offgrid/open-source-package-monitor)

Public example task: [Known vulnerabilities in lodash and Log4j](https://apify.com/alaska-offgrid/open-source-package-monitor/examples/known-vulnerabilities-in-lodash-and-log4j)

Audit npm, PyPI, Go, Cargo, Maven, and NuGet dependencies or pasted package.json / requirements.txt files. Returns latest releases, versions behind, OSV/CVE advisories with severity & fix versions, licenses, GitHub stars, and OpenSSF Scorecards.

**Price per 1,000:** $5.00 (Package checked)

```json
{
  "packages": [
    "npm:lodash@4.17.20",
    "pypi:requests==2.25.0",
    "go:github.com/gin-gonic/gin@v1.9.0"
  ]
}
```

```bash
python3 guides/run_catalog_example.py open-source-package-monitor --dry-run
```

## Documents and OCR

### pdf-text-table-extractor

[**PDF to Text, Tables & RAG Chunks Extractor from URLs** on Apify](https://apify.com/alaska-offgrid/pdf-text-table-extractor)

Public example task: [Extract text from IRS 1099-MISC](https://apify.com/alaska-offgrid/pdf-text-table-extractor/examples/extract-text-from-irs-1099-misc)

Extract clean full text, page-by-page text, structured tables as rows, document metadata, and ready-to-embed RAG chunks from text-based PDF URLs. Flags scanned PDFs and supports change-detection monitor mode.

**Price per 1,000:** $5.00 (Document)

```json
{
  "urls": [
    "https://www.irs.gov/pub/irs-pdf/f1099msc.pdf"
  ],
  "pageRange": "1-2",
  "maxItems": 1
}
```

```bash
python3 guides/run_catalog_example.py pdf-text-table-extractor --dry-run
```

### image-pdf-ocr-text-extractor

[**Image & Scanned PDF OCR: Extract Text in 38 Languages** on Apify](https://apify.com/alaska-offgrid/image-pdf-ocr-text-extractor)

Public example task: [OCR a sample image and IRS W-9](https://apify.com/alaska-offgrid/image-pdf-ocr-text-extractor/examples/ocr-sample-image-and-irs-w9)

Extract clean text, per-line confidence scores, and optional pixel bounding boxes from image URLs and multi-page scanned PDFs using Tesseract OCR across 38 languages. Supports PNG, JPG, WebP, TIFF, BMP, GIF, and PDFs.

**Price per 1,000:** $2.00 (Page read)

```json
{
  "urls": [
    "https://tesseract.projectnaptha.com/img/eng_bw.png",
    "https://www.irs.gov/pub/irs-pdf/fw9.pdf"
  ],
  "languages": [
    "eng"
  ],
  "maxPdfPages": 2
}
```

```bash
python3 guides/run_catalog_example.py image-pdf-ocr-text-extractor --dry-run
```
