"""Local smoke test: free routes 200, paid routes 402 with x402 v2 PAYMENT-REQUIRED + bazaar."""
import base64, json, sys
import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8406"
EXPECT = "https://defi-funding-yield-intel.onrender.com"
PAY_TO = "0xe079a87621f74467a4b3b8411cee3a1c536245da"
ok = True
with httpx.Client(timeout=60) as c:
    for p in ["/", "/health", "/.well-known/x402", "/openapi.json"]:
        r = c.get(BASE + p)
        print(f"GET {p} -> {r.status_code}")
        ok &= r.status_code == 200
    wk = c.get(BASE + "/.well-known/x402").json()
    print("  catalog resources:", [x["resource"] for x in wk["resources"]])
    for p, amt in [("/v1/funding-arb", "10000"), ("/v1/defi-yields", "10000"), ("/v1/yield-arb-snapshot", "20000")]:
        r = c.get(BASE + p)
        h = r.headers.get("payment-required")
        d = json.loads(base64.b64decode(h)) if h else (r.json() if r.headers.get("content-type", "").startswith("application/json") else {})
        a = (d.get("accepts") or [{}])[0]
        ext = d.get("extensions") or {}
        res = (d.get("resource") or {}).get("url")
        good = (r.status_code == 402 and d.get("x402Version") == 2 and a.get("amount") == amt
                and (a.get("payTo") or "").lower() == PAY_TO and a.get("network") == "eip155:8453"
                and "bazaar" in ext and res == EXPECT + p)
        ok &= good
        print(f"GET {p} -> {r.status_code} v{d.get('x402Version')} amount={a.get('amount')} asset={a.get('asset')} "
              f"payTo={a.get('payTo')} net={a.get('network')} bazaar={'bazaar' in ext} "
              f"bazaar_keys={list((ext.get('bazaar') or {}).keys())} resource={res} {'OK' if good else 'FAIL'}")
print("ALL OK" if ok else "SOME FAILED")
