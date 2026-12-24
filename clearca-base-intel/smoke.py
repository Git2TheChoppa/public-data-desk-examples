import base64, json, sys, urllib.request, urllib.error
base = sys.argv[1].rstrip("/")
U = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
def get(path):
    req = urllib.request.Request(base + path, headers={"user-agent": "smoke/1.0", "accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
    except Exception as e:
        return None, {}, str(e).encode()
for p in ["/", "/health", "/.well-known/x402", "/openapi.json"]:
    s, h, b = get(p)
    print(f"GET {p} -> {s}")
exp = {"/v1/token-check?address=" + U: "20000", "/v1/wallet-profile?address=" + U: "10000", "/v1/gas-and-pools": "10000"}
for p, amt in exp.items():
    s, h, b = get(p)
    hl = {k.lower(): v for k, v in h.items()}
    pr = hl.get("payment-required")
    print(f"GET {p} -> {s}")
    if pr:
        d = json.loads(base64.b64decode(pr + "=" * (-len(pr) % 4)))
        print("  x402Version:", d.get("x402Version"), "resource:", (d.get("resource") or {}).get("url") if isinstance(d.get("resource"), dict) else d.get("resource"))
        print("  extensions:", list((d.get("extensions") or {}).keys()))
        for a in d["accepts"]:
            ok = (a["payTo"].lower() == "0xe079a87621f74467a4b3b8411cee3a1c536245da" and a["asset"].lower() == U.lower() and a["network"] == "eip155:8453" and a["amount"] == amt)
            print("  ", {k: a.get(k) for k in ("scheme", "network", "amount", "asset", "payTo")}, "MATCH" if ok else "MISMATCH")
    else:
        print("  no PAYMENT-REQUIRED header; body:", b[:300])
s, h, b = get("/v1/token-check?address=notanaddress")
print("GET /v1/token-check?address=notanaddress ->", s)
