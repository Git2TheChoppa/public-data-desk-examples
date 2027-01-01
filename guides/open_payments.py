import csv
import json
import time
import urllib.error
import urllib.request

# Program year and payment type. Years 2019 to 2025 are available.
PROGRAM_YEAR = "2025"
PAYMENT_TYPE = "general"  # general, research, or ownership

# Filters. Leave a list empty to skip that filter.
STATES = ["AK"]
SPECIALTIES = ["Cardiology"]  # matched as "contains"
COMPANY_NAMES = []  # paying company, matched as "contains", for example ["Pfizer"]
MAX_RECORDS = 200

API = "https://openpaymentsdata.cms.gov/api/1"
# CMS rejects some user agents as automated traffic. The plain curl agent is accepted.
HEADERS = {"User-Agent": "curl/8.0", "Accept": "application/json", "Content-Type": "application/json"}
PAGE_SIZE = 500


def request(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=HEADERS, method="POST" if body else "GET")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
        time.sleep(2 ** (attempt + 1))
    raise RuntimeError("CMS Open Payments request failed")


def dataset_id():
    title = f"{PROGRAM_YEAR} {PAYMENT_TYPE.capitalize()} Payment Data"
    for item in request(f"{API}/metastore/schemas/dataset/items"):
        if item.get("title") == title:
            return item["identifier"]
    raise SystemExit(f"Dataset not found: {title}")


def conditions():
    own = PAYMENT_TYPE == "ownership"
    conds = []
    if len(STATES) == 1:
        conds.append({"property": "recipient_state", "value": STATES[0].upper(), "operator": "="})
    elif STATES:
        conds.append({"property": "recipient_state", "value": [s.upper() for s in STATES], "operator": "in"})
    prop = "physician_specialty" if own else "covered_recipient_specialty_1"
    if SPECIALTIES:
        conds.append({"groupOperator": "or", "conditions": [
            {"property": prop, "value": f"%{s}%", "operator": "like"} for s in SPECIALTIES]})
    if COMPANY_NAMES:
        conds.append({"groupOperator": "or", "conditions": [
            {"property": "applicable_manufacturer_or_applicable_gpo_making_payment_name", "value": f"%{c}%", "operator": "like"}
            for c in COMPANY_NAMES]})
    return conds


def normalize(raw):
    own = PAYMENT_TYPE == "ownership"
    first = raw.get("physician_first_name" if own else "covered_recipient_first_name", "")
    last = raw.get("physician_last_name" if own else "covered_recipient_last_name", "")
    name = " ".join(p for p in [first, last] if p) or raw.get("teaching_hospital_name", "") \
        or raw.get("noncovered_recipient_entity_name", "")
    specialty = raw.get("physician_specialty" if own else "covered_recipient_specialty_1", "")
    amount = raw.get("value_of_interest" if own else "total_amount_of_payment_usdollars", "")
    date = raw.get("date_of_payment", "")
    if len(date) == 10 and date[2] == "/":
        date = f"{date[6:]}-{date[:2]}-{date[3:5]}"
    return {
        "record_id": raw.get("record_id", ""),
        "program_year": raw.get("program_year", PROGRAM_YEAR),
        "payment_type": PAYMENT_TYPE,
        "recipient_name": name,
        "recipient_npi": raw.get("physician_npi" if own else "covered_recipient_npi", ""),
        "specialty": specialty.split("|")[-1] if specialty else "",
        "city": raw.get("recipient_city", ""),
        "state": raw.get("recipient_state", ""),
        "paying_company": raw.get("applicable_manufacturer_or_applicable_gpo_making_payment_name", ""),
        "amount_usd": amount,
        "payment_date": date,
        "nature_of_payment": raw.get("nature_of_payment_or_transfer_of_value", ""),
        "product": raw.get("name_of_drug_or_biological_or_device_or_medical_supply_1", ""),
    }


def main():
    ds = dataset_id()
    conds = conditions()
    rows, seen, offset = [], set(), 0
    while len(rows) < MAX_RECORDS:
        body = {"conditions": conds, "limit": PAGE_SIZE, "offset": offset, "count": False, "results": True}
        page = request(f"{API}/datastore/query/{ds}/0", body).get("results", [])
        for raw in page:
            rec = normalize(raw)
            if rec["record_id"] in seen:
                continue
            seen.add(rec["record_id"])
            rows.append(rec)
            if len(rows) >= MAX_RECORDS:
                break
        if len(page) < PAGE_SIZE:
            break
        offset += len(page)
    with open("open-payments.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(normalize({}).keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to open-payments.csv")


if __name__ == "__main__":
    main()
