import csv
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

# Edit these filters before running.
CONTRACT_NAICS = "541511"       # Custom computer programming services
GRANT_KEYWORD = "education"
DAYS = 30
MAX_PER_SOURCE = 100           # Maximum collected from each source
SAM_EXTRACT = "https://s3.amazonaws.com/falextracts/Contract%20Opportunities/datagov/ContractOpportunitiesFullCSV.csv"
UA = {"User-Agent": "federal-opportunities-export/1.0"}
today = dt.datetime.now(dt.timezone.utc).date()
since = today - dt.timedelta(days=DAYS)


def request_json(url, body=None):
    headers = dict(UA)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        # Do not print the request URL, which can contain the SAM.gov API key.
        raise SystemExit(f"HTTP {exc.code} from {urllib.parse.urlsplit(url).netloc}. "
                         "Check your API key, filters, and rate limits.") from None


def decode_field(value):
    # The extract is mostly UTF-8, with some Windows-1252 fields.
    raw = (value or "").encode("latin-1")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def parse_day(value):
    value = (value or "").strip()
    for fmt, text in (("%Y-%m-%d", value[:10]), ("%m/%d/%Y", value[:10])):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def sam_from_api(key):
    page = 0
    count = 0
    limit = 100
    while count < MAX_PER_SOURCE:
        params = {
            "api_key": key,
            "postedFrom": since.strftime("%m/%d/%Y"),
            "postedTo": today.strftime("%m/%d/%Y"),
            "ncode": CONTRACT_NAICS,
            "limit": limit,
            "offset": page,  # SAM.gov uses a zero-based page index.
        }
        data = request_json("https://api.sam.gov/opportunities/v2/search?"
                            + urllib.parse.urlencode(params))
        items = data.get("opportunitiesData") or []
        for item in items:
            yield {
                "id": item.get("noticeId"),
                "number": item.get("solicitationNumber"),
                "title": item.get("title"),
                "agency": item.get("fullParentPathName"),
                "type": item.get("type"),
                "posted": item.get("postedDate"),
                "deadline": item.get("responseDeadLine"),
                "naics": str(item.get("naicsCode") or ""),
                "set_aside": item.get("typeOfSetAsideDescription"),
                "active": item.get("active"),
            }
            count += 1
            if count >= MAX_PER_SOURCE:
                return
        page += 1
        if not items or page * limit >= int(data.get("totalRecords") or 0):
            break


def sam_from_extract(path="ContractOpportunitiesFullCSV.csv"):
    # Download the large public extract first, or pass an existing local copy.
    csv.field_size_limit(100_000_000)
    count = 0
    with open(path, encoding="latin-1", newline="") as f:
        for raw in csv.DictReader(f):
            naics = decode_field(raw.get("NaicsCode"))
            if not any(n.strip().startswith(CONTRACT_NAICS)
                       for n in naics.replace(";", ",").split(",")):
                continue
            row = {k: decode_field(v) for k, v in raw.items() if k is not None}
            posted = parse_day(row.get("PostedDate"))
            deadline = parse_day(row.get("ResponseDeadLine"))
            if not posted or posted < since:
                continue
            if row.get("Active", "").lower() != "yes" or row.get("Type") == "Award Notice":
                continue
            if deadline and deadline < today:
                continue
            yield {
                "id": row.get("NoticeId"),
                "number": row.get("Sol#"),
                "title": row.get("Title"),
                "agency": row.get("Department/Ind.Agency"),
                "type": row.get("Type"),
                "posted": row.get("PostedDate"),
                "deadline": row.get("ResponseDeadLine"),
                "naics": naics,
                "set_aside": row.get("SetASide"),
                "active": row.get("Active"),
            }
            count += 1
            if count >= MAX_PER_SOURCE:
                break


def grants():
    start = 0
    while start < MAX_PER_SOURCE:
        rows = min(100, MAX_PER_SOURCE - start)
        data = request_json("https://api.grants.gov/v1/api/search2", {
            "keyword": GRANT_KEYWORD,
            "oppStatuses": "forecasted|posted",
            "rows": rows,
            "startRecordNum": start,
        })
        if data.get("errorcode"):
            raise SystemExit(f"Grants.gov error: {data.get('msg')}")
        result = data["data"]
        hits = result.get("oppHits") or []
        yield from hits
        start += len(hits)
        if not hits or start >= int(result.get("hitCount") or 0):
            break


def safe(value):
    text = "" if value is None else str(value).strip()
    # Prevent downloaded text from being interpreted as a spreadsheet formula.
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def main():
    output = []
    seen = set()
    retrieved = today.isoformat()

    def add(row):
        key = (row["source"], row["id"])
        if key not in seen:
            seen.add(key)
            output.append({k: safe(v) for k, v in row.items()})

    key = os.environ.get("SAM_API_KEY")
    if key:
        contracts = sam_from_api(key)
    else:
        path = sys.argv[1] if len(sys.argv) > 1 else "ContractOpportunitiesFullCSV.csv"
        if not os.path.isfile(path):
            raise SystemExit("Set SAM_API_KEY, or download the public extract from:\n" + SAM_EXTRACT)
        contracts = sam_from_extract(path)

    for c in contracts:
        if not c["id"] or c["type"] == "Award Notice":
            continue
        if str(c.get("active") or "").lower() == "no":
            continue
        posted = parse_day(c["posted"])
        deadline = parse_day(c["deadline"])
        if deadline and deadline < today:
            continue
        add({
            "source": "SAM.gov",
            "id": c["id"],
            "opportunity_number": c["number"],
            "title": c["title"],
            "agency": c["agency"],
            "type_or_status": c["type"],
            "posted_or_open_date": posted.isoformat() if posted else "",
            "deadline": c["deadline"],
            "classification": c["naics"],
            "set_aside": c["set_aside"],
            "official_url": "https://sam.gov/opp/" + urllib.parse.quote(str(c["id"]), safe="") + "/view",
            "retrieved_utc": retrieved,
        })

    for g in grants():
        posted = parse_day(g.get("openDate"))
        deadline = parse_day(g.get("closeDate"))
        add({
            "source": "Grants.gov",
            "id": g["id"],
            "opportunity_number": g.get("number"),
            "title": g.get("title"),
            "agency": g.get("agency") or g.get("agencyName"),
            "type_or_status": g.get("oppStatus"),
            "posted_or_open_date": posted.isoformat() if posted else "",
            "deadline": deadline.isoformat() if deadline else "",
            "classification": "; ".join(g.get("cfdaList") or g.get("alnist") or []),
            "set_aside": "",
            "official_url": "https://www.grants.gov/search-results-detail/" + str(g["id"]),
            "retrieved_utc": retrieved,
        })

    fields = ["source", "id", "opportunity_number", "title", "agency", "type_or_status",
              "posted_or_open_date", "deadline", "classification", "set_aside",
              "official_url", "retrieved_utc"]
    output.sort(key=lambda r: (not parse_day(r["deadline"]),
                               str(parse_day(r["deadline"]) or ""), r["title"]))
    with open("federal-opportunities.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(output)
    for source in ("SAM.gov", "Grants.gov"):
        print(source, sum(r["source"] == source for r in output), "rows")
    print("Wrote federal-opportunities.csv")


if __name__ == "__main__":
    main()
