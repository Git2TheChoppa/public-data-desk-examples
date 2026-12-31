import csv
import json
import time
import urllib.error
import urllib.parse
import urllib.request

STATES = ["AK", "WA"]
SPECIALTIES = ["Dentist", "Family Medicine"]
PROVIDER_TYPE = "NPI-1"  # NPI-1: individuals; NPI-2: organizations; "": both
# Optional: narrow each state to specific cities, for example
# CITIES = {"AK": ["Anchorage"], "WA": ["Seattle", "Spokane"]}
CITIES = {}
API = "https://npiregistry.cms.hhs.gov/api/"


def get_json(params):
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "npi-provider-export/1.0"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                data = json.load(response)
            if data.get("Errors"):
                raise RuntimeError(f"NPI Registry error: {data['Errors']}")
            return data
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
        time.sleep(2 ** (attempt + 1))
    raise RuntimeError("NPI Registry request failed")


def search(state, specialty, city=None):
    params = {
        "version": "2.1",
        "state": state,
        "taxonomy_description": specialty,
        "address_purpose": "LOCATION",
        "limit": 200,
    }
    if PROVIDER_TYPE:
        params["enumeration_type"] = PROVIDER_TYPE
    if city:
        params["city"] = city

    for skip in range(0, 1001, 200):
        data = get_json({**params, "skip": skip})
        results = data.get("results") or []
        yield from results
        time.sleep(0.25)
        if len(results) < 200:
            return
    print(f"Warning: reached the 1,200-result limit for {state}, {specialty}, "
          f"{city or 'all cities'}. Split this search by city or ZIP code.")


def safe(value):
    text = "" if value is None else str(value).strip()
    if text == "--":
        return ""
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def flatten(p, state, city=None):
    addresses = p.get("addresses") or []
    locations = [a for a in addresses if a.get("address_purpose") == "LOCATION"]
    locations += p.get("practiceLocations") or []
    matching = [a for a in locations if a.get("state") == state]
    if city:
        in_city = [a for a in matching
                   if (a.get("city") or "").casefold() == city.casefold()]
        matching = in_city or matching
    address = matching[0] if matching else {}
    basic = p.get("basic") or {}
    taxonomies = p.get("taxonomies") or []
    primary = next((t for t in taxonomies if t.get("primary")), {})
    individual = p.get("enumeration_type") == "NPI-1"
    name = (" ".join(filter(None, [basic.get("first_name"), basic.get("middle_name"),
                                   basic.get("last_name")]))
            if individual else basic.get("organization_name"))
    npi = str(p["number"])
    return {
        "npi": npi,
        "searched_state": state,
        "provider_type": p.get("enumeration_type"),
        "name": name,
        "credential": basic.get("credential"),
        "primary_specialty": primary.get("desc"),
        "primary_taxonomy_code": primary.get("code"),
        "all_specialties": "; ".join(t.get("desc") or "" for t in taxonomies),
        "license_number": primary.get("license"),
        "license_state": primary.get("state"),
        "practice_address": " ".join(filter(None, [address.get("address_1"),
                                                   address.get("address_2")])),
        "city": address.get("city"),
        "practice_state": address.get("state"),
        "postal_code": address.get("postal_code"),
        "phone": address.get("telephone_number"),
        "last_updated": basic.get("last_updated"),
        "official_url": "https://npiregistry.cms.hhs.gov/provider-view/" + npi,
    }


def main():
    rows = {}
    for state in STATES:
        for specialty in SPECIALTIES:
            for city in CITIES.get(state, [None]):
                for p in search(state, specialty, city):
                    if (p.get("basic") or {}).get("status") != "A":
                        continue
                    key = (state, str(p["number"]))
                    if key not in rows:
                        rows[key] = {k: safe(v) for k, v in flatten(p, state, city).items()}
                print(state, specialty, city or "all cities",
                      "unique state-provider rows so far:", len(rows))
    fields = ["npi", "searched_state", "provider_type", "name", "credential",
              "primary_specialty", "primary_taxonomy_code", "all_specialties",
              "license_number", "license_state", "practice_address", "city",
              "practice_state", "postal_code", "phone", "last_updated", "official_url"]
    with open("npi-providers.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(sorted(rows.values(),
                               key=lambda r: (r["searched_state"], r["city"], r["name"])))
    print(f"Wrote {len(rows)} rows to npi-providers.csv")


if __name__ == "__main__":
    main()
