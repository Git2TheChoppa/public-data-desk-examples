"""Tokenized RWA, on-chain T-Bill yield & gold peg analytics for rwa-treasuries-intel.

All upstream sources are public, unauthenticated endpoints (zero paid keys):
- DefiLlama RWA dashboard: https://defillama.com/rwa (public page; __NEXT_DATA__ carries per-asset active AUM, 1d/7d/1m
  priors, chain breakdown, platform, category) - platform-level tokenized RWA AUM leaders
- DefiLlama protocols: https://api.llama.fi/protocols (category == "RWA"; DeFi-side RWA protocol TVL, 1d/7d change, chains)
- DefiLlama coins: https://coins.llama.fi/prices/current/... (PAXG, XAUT, USDY, OUSG on Ethereum)
- DefiLlama yields: https://yields.llama.fi/pools (tokenized T-Bill / RWA yields, DeFi stablecoin yields)
- US Treasury benchmark: https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS3MO / DGS10 (3M, 10Y constant maturity),
  fallback U.S. Treasury daily par yield curve CSV (home.treasury.gov)
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "rwa-treasuries-intel/1.0 (+x402)", "Accept": "application/json, text/html;q=0.9, */*;q=0.8"}

TTL = 90.0
TTL_HEAVY = 120.0
TIMEOUT = 15.0

TOKENS = {
    "PAXG": ("0x45804880De22913dAFE09f4980848ECE6EcbAf78", "Paxos Gold", "Paxos"),
    "XAUT": ("0x68749665FF8D2d112Fa859AA293F07A622782F38", "Tether Gold", "Tether"),
    "USDY": ("0x96F6eF951840721AdBF46Ac996b59E0235CB985C", "Ondo US Dollar Yield", "Ondo Finance"),
    "OUSG": ("0x1B19C19393e2d034D8Ff31ff34c81252FcBbee92", "Ondo Short-Term US Government Bond Fund", "Ondo Finance"),
}
PRICE_KEYS = {s: "ethereum:" + v[0].lower() for s, v in TOKENS.items()}
PRICES_URL = "https://coins.llama.fi/prices/current/" + ",".join(PRICE_KEYS.values())
YIELDS_URL = "https://yields.llama.fi/pools"
PROTOCOLS_URL = "https://api.llama.fi/protocols"
RWA_PAGE_URL = "https://defillama.com/rwa"
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
TREASURY_CSV = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                "{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")

GOLD_ARB_WATCH_BPS = 25.0
TOP_N = 20

# label, issuer/platform, yields project, symbol (upper, exact, spaces ignored) or None, poolMeta substring or None, bucket
# bucket: tbill (tokenized T-bills / treasury MMFs), credit (private credit / carry), defi_stable (DeFi stablecoin savings)
YIELD_PRODUCTS: list[tuple[str, str, str, str | None, str | None, str]] = [
    ("Ondo USDY", "Ondo Finance", "ondo-yield-assets", "USDY", None, "tbill"),
    ("Ondo OUSG", "Ondo Finance", "ondo-yield-assets", "OUSG", None, "tbill"),
    ("BlackRock BUIDL", "Securitize / BlackRock", "blackrock-buidl", "BUIDL", None, "tbill"),
    ("Superstate USTB", "Superstate / Invesco", "invesco-ustb", "USTB", None, "tbill"),
    ("Circle USYC (Hashnote)", "Circle / Hashnote", "circle-usyc", "USYC", None, "tbill"),
    ("Spiko USTBL", "Spiko", "spiko", "USTBL", None, "tbill"),
    ("OpenEden TBILL", "OpenEden", "openeden-tbill", None, None, "tbill"),
    ("MatrixDock STBT", "MatrixDock", "matrixdock-stbt", "STBT", None, "tbill"),
    ("Usual BUSD0 (USD0 bond)", "Usual", "usual-usd0", "BUSD0", None, "credit"),
    ("Maple syrupUSDC", "Maple Finance", "maple", "USDC", "syrup usdc", "credit"),
    ("Superstate USCC", "Superstate", "bitwise-uscc", "USCC", None, "credit"),
    ("Sky sUSDS", "Sky (Maker)", "sky-lending", "SUSDS", None, "defi_stable"),
    ("Ethena sUSDe", "Ethena", "ethena-usde", "SUSDE", None, "defi_stable"),
    ("Frax sfrxUSD", "Frax", "frax", "SFRXUSD", None, "defi_stable"),
]

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT, connect=5.0), headers=UA, follow_redirects=True)
    return _client


async def cached(key: str, loader: Callable[[], Awaitable[Any]], ttl: float = TTL) -> tuple[Any, bool]:
    """Returns (value, stale). On loader failure a stale cached value is served if present."""
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1], False
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1], False
        try:
            val = await loader()
        except Exception:
            if hit:
                return hit[1], True
            raise
        _cache[key] = (time.monotonic(), val)
        return val, False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def _r(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def _pct(now: float | None, then: float | None) -> float | None:
    if now is None or not then:
        return None
    return (now / then - 1.0) * 100.0


def _usd_change(now: float, pct: float | None) -> int | None:
    if pct is None or pct <= -100:
        return None
    return round(now - now / (1 + pct / 100.0))


# ---------------------------------------------------------------- transport

async def _get(url: str) -> httpx.Response:
    r = await _http().get(url)
    r.raise_for_status()
    return r


async def _get_json(url: str) -> Any:
    return (await _get(url)).json()


async def _get_text(url: str) -> str:
    return (await _get(url)).text


async def _src(key: str, loader: Callable[[], Awaitable[Any]], ttl: float = TTL) -> tuple[str, Any, bool, str | None]:
    try:
        val, stale = await cached(key, loader, ttl)
        return key, val, stale, None
    except Exception as exc:  # noqa: BLE001
        msg = " ".join(str(exc).split())[:200] if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {str(exc)[:160]}"
        return key, None, False, f"{key}: {msg}"


# ---------------------------------------------------------------- loaders

async def _load_prices() -> dict[str, Any]:
    d = await _get_json(PRICES_URL)
    coins = (d or {}).get("coins") or {}
    out: dict[str, Any] = {}
    for sym, key in PRICE_KEYS.items():
        c = coins.get(key) or coins.get("ethereum:" + TOKENS[sym][0])
        if c and _num(c.get("price")):
            out[sym] = {"price_usd": float(c["price"]), "timestamp": c.get("timestamp"), "confidence": c.get("confidence")}
    if not out:
        raise RuntimeError("no RWA token prices returned")
    return out


def _aum(x: Any) -> float:
    return float(_num((x or {}).get("total")) or 0.0) if isinstance(x, dict) else 0.0


FEATURED_TICKERS = ("BUIDL", "BENJI", "USTB", "USYC", "USDY", "OUSG", "PAXG", "XAUT")


def _parse_rwa_page(html: str) -> dict[str, Any]:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)<\/script>', html, re.S)
    if not m:
        raise RuntimeError("DefiLlama RWA page: __NEXT_DATA__ not found")
    pp = json.loads(m.group(1))["props"]["pageProps"]
    assets = pp.get("assets") or []
    if not assets:
        raise RuntimeError("DefiLlama RWA page: no assets")
    plats: dict[str, dict[str, Any]] = {}
    cats: dict[str, float] = {}
    chains: dict[str, float] = {}
    featured: dict[str, Any] = {}
    tot = t1 = t7 = t30 = 0.0
    n_live = 0
    for a in assets:
        aum = _aum(a.get("activeAum"))
        if aum <= 0:
            continue
        n_live += 1
        pr = a.get("priors") or {}
        p1 = _num((pr.get("1d") or {}).get("activeAum"))
        p7 = _num((pr.get("7d") or {}).get("activeAum"))
        p30 = _num((pr.get("1m") or {}).get("activeAum"))
        tot += aum
        t1 += p1 if p1 else aum
        t7 += p7 if p7 else aum
        t30 += p30 if p30 else aum
        name = a.get("parentPlatform") or "Unknown"
        g = plats.setdefault(name, {"aum": 0.0, "p1": 0.0, "p7": 0.0, "p30": 0.0, "assets": 0, "chains": {},
                                    "categories": {}, "top": []})
        g["aum"] += aum
        g["p1"] += p1 if p1 else aum
        g["p7"] += p7 if p7 else aum
        g["p30"] += p30 if p30 else aum
        g["assets"] += 1
        for c, v in ((a.get("activeAum") or {}).get("breakdown") or []):
            vv = _num(v) or 0.0
            if vv > 0:
                g["chains"][c] = g["chains"].get(c, 0.0) + vv
                chains[c] = chains.get(c, 0.0) + vv
        for c in a.get("category") or ["Other"]:
            g["categories"][c] = g["categories"].get(c, 0.0) + aum
            cats[c] = cats.get(c, 0.0) + aum
        g["top"].append((aum, a.get("ticker"), a.get("assetName")))
        tk = a.get("ticker")
        if tk in FEATURED_TICKERS and (tk not in featured or aum > featured[tk]["active_aum_usd"]):
            featured[tk] = {"ticker": tk, "asset": a.get("assetName"), "platform": name, "issuer": a.get("issuer"),
                            "active_aum_usd": round(aum), "change_1d_pct": _r(_pct(aum, p1)),
                            "change_7d_pct": _r(_pct(aum, p7)), "price_usd": _r(_num(a.get("price")), 6),
                            "chains": {c: round(_num(v) or 0) for c, v in ((a.get("activeAum") or {}).get("breakdown") or [])
                                       if (_num(v) or 0) > 0}}
    out_plats = []
    for name, g in plats.items():
        top = sorted(g["top"], key=lambda t: -t[0])[:3]
        out_plats.append({
            "platform": name, "active_aum_usd": round(g["aum"]), "assets_count": g["assets"],
            "change_1d_pct": _r(_pct(g["aum"], g["p1"])), "change_7d_pct": _r(_pct(g["aum"], g["p7"])),
            "change_30d_pct": _r(_pct(g["aum"], g["p30"])),
            "market_share_pct": _r(g["aum"] / tot * 100.0) if tot else None,
            "chains": {c: round(v) for c, v in sorted(g["chains"].items(), key=lambda kv: -kv[1])},
            "categories": sorted(g["categories"], key=lambda c: -g["categories"][c]),
            "top_assets": [{"ticker": t[1], "asset": t[2], "active_aum_usd": round(t[0])} for t in top],
        })
    out_plats.sort(key=lambda r: -r["active_aum_usd"])
    return {
        "platforms": out_plats,
        "total_active_aum_usd": round(tot),
        "total_change_1d_pct": _r(_pct(tot, t1)), "total_change_7d_pct": _r(_pct(tot, t7)),
        "total_change_30d_pct": _r(_pct(tot, t30)),
        "assets_with_aum": n_live, "assets_listed": len(assets),
        "categories": [{"category": c, "active_aum_usd": round(v), "share_pct": _r(v / tot * 100.0) if tot else None}
                       for c, v in sorted(cats.items(), key=lambda kv: -kv[1])],
        "chains": [{"chain": c, "active_aum_usd": round(v), "share_pct": _r(v / tot * 100.0) if tot else None}
                   for c, v in sorted(chains.items(), key=lambda kv: -kv[1])][:15],
        "featured_assets": featured,
    }


async def _load_rwa_dashboard() -> dict[str, Any]:
    html = await _get_text(RWA_PAGE_URL)
    return await asyncio.to_thread(_parse_rwa_page, html)


_NON_CHAIN = {"staking", "pool2", "borrowed", "treasury", "offers", "doublecounted"}


async def _load_protocols() -> dict[str, Any]:
    d = await _get_json(PROTOCOLS_URL)
    if not isinstance(d, list):
        raise RuntimeError("unexpected protocols payload")
    rows = []
    untracked = 0
    for x in d:
        if x.get("category") != "RWA":
            continue
        tvl = _num(x.get("tvl"))
        if not tvl or tvl <= 0:
            untracked += 1
            continue
        ct = {c: round(v) for c, v in (x.get("chainTvls") or {}).items()
              if _num(v) and "-" not in c and c not in _NON_CHAIN and v > 0}
        rows.append({"protocol": x.get("name"), "slug": x.get("slug"), "tvl_usd": round(tvl),
                     "change_1d_pct": _r(_num(x.get("change_1d"))), "change_7d_pct": _r(_num(x.get("change_7d"))),
                     "chains": dict(sorted(ct.items(), key=lambda kv: -kv[1])), "tags": x.get("tags") or [],
                     "parent": (x.get("parentProtocol") or "").replace("parent#", "") or None})
    if not rows:
        raise RuntimeError("no RWA protocols with TVL found")
    rows.sort(key=lambda r: -r["tvl_usd"])
    total = sum(r["tvl_usd"] for r in rows)
    for r in rows:
        r["category_share_pct"] = _r(r["tvl_usd"] / total * 100.0) if total else None
    return {"protocols": rows, "total_tvl_usd": total, "count": len(rows), "rwa_category_entries_without_tvl": untracked}


async def _load_yields() -> dict[str, Any]:
    d = await _get_json(YIELDS_URL)
    pools = (d or {}).get("data") if isinstance(d, dict) else None
    if not pools:
        raise RuntimeError("unexpected yields payload")
    out: dict[str, Any] = {}
    for label, issuer, proj, sym, meta, bucket in YIELD_PRODUCTS:
        ps = [p for p in pools if p.get("project") == proj and (sym is None or (p.get("symbol") or "").upper().replace(" ", "") == sym)
              and (meta is None or meta in (p.get("poolMeta") or "").lower())
              and _num(p.get("apy")) is not None]
        if not ps:
            continue
        ps.sort(key=lambda p: -(_num(p.get("tvlUsd")) or 0))
        tvl = sum(_num(p.get("tvlUsd")) or 0 for p in ps)
        wy = [p for p in ps if (_num(p.get("tvlUsd")) or 0) > 0]
        wsum = sum(_num(p.get("tvlUsd")) or 0 for p in wy)
        apy = (sum((_num(p.get("apy")) or 0) * (_num(p.get("tvlUsd")) or 0) for p in wy) / wsum) if wsum else _num(ps[0].get("apy"))
        m30 = [(_num(p.get("apyMean30d")), _num(p.get("tvlUsd")) or 0) for p in wy if _num(p.get("apyMean30d")) is not None]
        m30sum = sum(w for _, w in m30)
        out[label] = {"product": label, "issuer": issuer, "bucket": bucket, "project": proj,
                      "apy_pct": _r(apy, 3),
                      "apy_mean_30d_pct": (_r(sum(v * w for v, w in m30) / m30sum, 3) if m30sum
                                           else _r(_num(ps[0].get("apyMean30d")), 3)),
                      "tvl_usd": round(tvl), "chains": sorted({p.get("chain") for p in ps if p.get("chain")}),
                      "pools": len(ps), "top_pool_symbol": ps[0].get("symbol"), "top_pool_meta": ps[0].get("poolMeta")}
    if not out:
        raise RuntimeError("no RWA yield pools matched")
    return out


def _parse_fred(text: str) -> tuple[float, str]:
    rows = [r for r in csv.reader(io.StringIO(text)) if len(r) >= 2]
    for r in reversed(rows[1:]):
        v = _num(r[1])
        if v is not None:
            return v, r[0]
    raise RuntimeError("FRED csv: no numeric observations")


def _parse_treasury(text: str) -> dict[str, tuple[float, str]]:
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise RuntimeError("Treasury csv: empty")
    rows.sort(key=lambda r: datetime.strptime(r["Date"], "%m/%d/%Y"), reverse=True)
    out: dict[str, tuple[float, str]] = {}
    for col, key in (("3 Mo", "ust_3m"), ("10 Yr", "ust_10y")):
        for r in rows:
            v = _num(r.get(col))
            if v is not None:
                out[key] = (v, datetime.strptime(r["Date"], "%m/%d/%Y").strftime("%Y-%m-%d"))
                break
    if not out:
        raise RuntimeError("Treasury csv: no 3 Mo / 10 Yr values")
    return out


async def _fred_one(series: str) -> tuple[float, str]:
    return _parse_fred(await _get_text(FRED_URL + series))


async def _load_treasury() -> dict[str, Any]:
    res = await asyncio.gather(_fred_one("DGS3MO"), _fred_one("DGS10"), return_exceptions=True)
    out: dict[str, Any] = {"errors": []}
    for key, series, r in (("ust_3m", "DGS3MO", res[0]), ("ust_10y", "DGS10", res[1])):
        if isinstance(r, BaseException):
            out["errors"].append(f"fred {series}: {type(r).__name__}: {str(r)[:100]}")
        else:
            out[key] = {"yield_pct": r[0], "date": r[1], "source": f"fred:{series}"}
    if "ust_3m" not in out or "ust_10y" not in out:
        year = datetime.now(timezone.utc).year
        try:
            t = _parse_treasury(await _get_text(TREASURY_CSV.format(year=year)))
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"treasury.gov fallback: {type(exc).__name__}: {str(exc)[:100]}")
            t = {}
        for key in ("ust_3m", "ust_10y"):
            if key not in out and key in t:
                out[key] = {"yield_pct": t[key][0], "date": t[key][1], "source": "treasury.gov:daily_treasury_yield_curve"}
    if "ust_3m" not in out and "ust_10y" not in out:
        raise RuntimeError("no US Treasury benchmark available: " + "; ".join(out["errors"]))
    return out


# ---------------------------------------------------------------- snapshot

LEADERS_KEYS = ["rwa_dashboard", "protocols"]
GOLD_KEYS = ["prices", "yields", "treasury"]
ALL_KEYS = ["rwa_dashboard", "protocols", "prices", "yields", "treasury"]


async def _gather(keys: list[str]) -> dict[str, Any]:
    loaders: dict[str, tuple[Callable[[], Awaitable[Any]], float]] = {
        "rwa_dashboard": (_load_rwa_dashboard, TTL_HEAVY), "protocols": (_load_protocols, TTL_HEAVY),
        "prices": (_load_prices, TTL), "yields": (_load_yields, TTL_HEAVY), "treasury": (_load_treasury, TTL_HEAVY),
    }
    res = await asyncio.gather(*[_src(k, loaders[k][0], loaders[k][1]) for k in keys])
    snap: dict[str, Any] = {"data": {}, "sources_ok": [], "upstream_errors": [], "stale_sources": []}
    for key, val, stale, err in res:
        if val is not None:
            snap["data"][key] = val
            snap["sources_ok"].append(key)
            if stale:
                snap["stale_sources"].append(key)
        if err:
            snap["upstream_errors"].append(err)
    tr = snap["data"].get("treasury")
    if tr:
        snap["upstream_errors"].extend("treasury fallback: " + e for e in tr.get("errors") or [])
    return snap


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": _now(), "sources_ok": sorted(snap["sources_ok"]), "upstream_errors": snap["upstream_errors"],
            "stale_cache": bool(snap["stale_sources"]), "stale_sources": sorted(snap["stale_sources"])}


# ---------------------------------------------------------------- leaders

def _leaders_block(snap: dict[str, Any]) -> dict[str, Any]:
    dash = snap["data"].get("rwa_dashboard")
    prot = snap["data"].get("protocols")
    if not dash and not prot:
        raise RuntimeError("RWA TVL unavailable: DefiLlama RWA dashboard and /protocols both failed")
    out: dict[str, Any] = {}
    if dash:
        plats = dash["platforms"]
        movers = [p for p in plats[:40] if p["change_7d_pct"] is not None and p["active_aum_usd"] >= 100_000_000
                  and p["change_7d_pct"] > -100]
        mv = [{"platform": p["platform"], "change_7d_pct": p["change_7d_pct"],
               "change_7d_usd": _usd_change(p["active_aum_usd"], p["change_7d_pct"])} for p in movers]
        out["tokenized_rwa_platforms"] = {
            "source": "defillama.com/rwa (DefiLlama RWA dashboard, active AUM)",
            "total_active_aum_usd": dash["total_active_aum_usd"],
            "total_change_1d_pct": dash["total_change_1d_pct"], "total_change_7d_pct": dash["total_change_7d_pct"],
            "total_change_30d_pct": dash["total_change_30d_pct"],
            "platforms_count": len(plats), "assets_with_aum": dash["assets_with_aum"],
            "leaders": plats[:TOP_N],
            "category_breakdown": dash["categories"],
            "chain_breakdown": dash["chains"],
            "featured_assets": dash["featured_assets"],
            "top_7d_inflows": sorted(mv, key=lambda m: -(m["change_7d_usd"] or 0))[:5],
            "top_7d_outflows": sorted(mv, key=lambda m: (m["change_7d_usd"] or 0))[:5],
        }
    else:
        out["tokenized_rwa_platforms"] = None
    if prot:
        out["defi_rwa_protocols"] = {
            "source": "api.llama.fi/protocols category=RWA (DeFi-side TVL)",
            "total_tvl_usd": prot["total_tvl_usd"], "protocols_count": prot["count"],
            "rwa_category_entries_without_tvl": prot["rwa_category_entries_without_tvl"],
            "note": ("DefiLlama lists many tokenized funds/issuers (Ondo Yield Assets, BlackRock BUIDL, Paxos Gold, Tether Gold, "
                     "Centrifuge, Maple RWA, ...) under category RWA without TVL in /protocols; their AUM is covered by "
                     "tokenized_rwa_platforms."),
            "leaders": prot["protocols"][:TOP_N],
        }
    else:
        out["defi_rwa_protocols"] = None
    return out


def _b(x: float | None) -> str:
    return "n/a" if x is None else f"{x / 1e9:.2f}B"


def _leaders_summary(b: dict[str, Any]) -> str:
    parts = []
    t = b.get("tokenized_rwa_platforms")
    if t and t["leaders"]:
        parts.append(f"Tokenized RWA active AUM ${_b(t['total_active_aum_usd'])} across {t['platforms_count']} platforms "
                     f"(1d {t['total_change_1d_pct']}%, 7d {t['total_change_7d_pct']}%); leaders: "
                     + ", ".join(f"{p['platform']} ${_b(p['active_aum_usd'])} ({p['market_share_pct']}%)" for p in t["leaders"][:3])
                     + ".")
    d = b.get("defi_rwa_protocols")
    if d and d["leaders"]:
        parts.append(f"DeFi-side RWA protocol TVL ${_b(d['total_tvl_usd'])} across {d['protocols_count']} protocols; top: "
                     + ", ".join(f"{p['protocol']} ${p['tvl_usd'] / 1e6:.0f}M" for p in d["leaders"][:3]) + ".")
    return " ".join(parts)


async def rwa_tvl_leaders() -> dict[str, Any]:
    snap = await _gather(LEADERS_KEYS)
    b = _leaders_block(snap)
    return {**_meta(snap), **b, "summary": _leaders_summary(b)}


# ---------------------------------------------------------------- gold & tbills

def _gold_block(snap: dict[str, Any]) -> dict[str, Any]:
    px = snap["data"].get("prices") or {}
    toks = {}
    for sym, (addr, name, issuer) in TOKENS.items():
        p = px.get(sym)
        toks[sym] = {"token": sym, "name": name, "issuer": issuer, "address": addr, "chain": "ethereum",
                     "price_usd": _r(p["price_usd"], 6) if p else None,
                     "price_timestamp": (datetime.fromtimestamp(p["timestamp"], timezone.utc).isoformat(timespec="seconds")
                                         if p and p.get("timestamp") else None)}
    paxg, xaut = toks["PAXG"]["price_usd"], toks["XAUT"]["price_usd"]
    gold: dict[str, Any] = {"paxg": toks["PAXG"], "xaut": toks["XAUT"]}
    if paxg and xaut:
        spread = paxg - xaut
        bps = (paxg / xaut - 1.0) * 10000.0
        gold.update({
            "spread_usd_paxg_minus_xaut": _r(spread, 4), "spread_bps_paxg_vs_xaut": _r(bps),
            "abs_spread_bps": _r(abs(bps)), "arb_watch_threshold_bps": GOLD_ARB_WATCH_BPS,
            "arb_watch": abs(bps) > GOLD_ARB_WATCH_BPS,
            "premium_token": "PAXG" if spread > 0 else ("XAUT" if spread < 0 else None),
            "discount_token": "XAUT" if spread > 0 else ("PAXG" if spread < 0 else None),
            "mid_price_usd": _r((paxg + xaut) / 2.0, 4),
        })
    else:
        gold.update({"spread_usd_paxg_minus_xaut": None, "spread_bps_paxg_vs_xaut": None, "arb_watch": None})
    return {"gold": gold, "tbill_tokens": {"usdy": toks["USDY"], "ousg": toks["OUSG"]}}


def _wavg(rows: list[dict[str, Any]]) -> float | None:
    if not rows:
        return None
    w = sum(r["tvl_usd"] for r in rows)
    return sum(r["apy_pct"] * r["tvl_usd"] for r in rows) / w if w else sum(r["apy_pct"] for r in rows) / len(rows)


def _yields_block(snap: dict[str, Any]) -> dict[str, Any]:
    y = snap["data"].get("yields") or {}
    tr = snap["data"].get("treasury") or {}
    b3 = tr.get("ust_3m")
    b10 = tr.get("ust_10y")
    rows = []
    for label, *_rest in YIELD_PRODUCTS:
        r = y.get(label)
        if not r:
            continue
        row = dict(r)
        row["spread_vs_ust_3m_bps"] = _r((r["apy_pct"] - b3["yield_pct"]) * 100.0, 1) if b3 and r["apy_pct"] is not None else None
        row["spread_vs_ust_10y_bps"] = _r((r["apy_pct"] - b10["yield_pct"]) * 100.0, 1) if b10 and r["apy_pct"] is not None else None
        rows.append(row)
    tb = [r for r in rows if r["bucket"] == "tbill" and r["apy_pct"] is not None]
    ds = [r for r in rows if r["bucket"] == "defi_stable" and r["apy_pct"] is not None]
    tb_avg, ds_avg = _wavg(tb), _wavg(ds)
    comp = {
        "tokenized_tbill_tvl_weighted_apy_pct": _r(tb_avg, 3),
        "tokenized_tbill_products": len(tb),
        "tokenized_tbill_vs_ust_3m_bps": _r((tb_avg - b3["yield_pct"]) * 100.0, 1) if tb_avg is not None and b3 else None,
        "tokenized_tbill_vs_ust_10y_bps": _r((tb_avg - b10["yield_pct"]) * 100.0, 1) if tb_avg is not None and b10 else None,
        "defi_stablecoin_tvl_weighted_apy_pct": _r(ds_avg, 3),
        "defi_stablecoin_vs_tokenized_tbill_bps": _r((ds_avg - tb_avg) * 100.0, 1) if ds_avg is not None and tb_avg is not None else None,
        "defi_stablecoin_vs_ust_3m_bps": _r((ds_avg - b3["yield_pct"]) * 100.0, 1) if ds_avg is not None and b3 else None,
        "best_tbill_yield": max(tb, key=lambda r: r["apy_pct"])["product"] if tb else None,
        "best_tbill_yield_pct": max(r["apy_pct"] for r in tb) if tb else None,
    }
    return {
        "treasury_benchmark": {
            "ust_3m": b3, "ust_10y": b10,
            "spread_10y_minus_3m_bps": _r((b10["yield_pct"] - b3["yield_pct"]) * 100.0, 1) if b3 and b10 else None,
        },
        "rwa_yields": rows,
        "yield_comparison": comp,
    }


def _gold_summary(g: dict[str, Any], yb: dict[str, Any]) -> str:
    parts = []
    gold = g["gold"]
    if gold.get("spread_bps_paxg_vs_xaut") is not None:
        parts.append(f"PAXG ${gold['paxg']['price_usd']:.2f} vs XAUT ${gold['xaut']['price_usd']:.2f}: spread "
                     f"{gold['spread_bps_paxg_vs_xaut']:+} bps"
                     + (" (arb watch, > 25 bps)." if gold["arb_watch"] else " (within 25 bps, no arb watch)."))
    c = yb["yield_comparison"]
    b3 = yb["treasury_benchmark"]["ust_3m"]
    if c["tokenized_tbill_tvl_weighted_apy_pct"] is not None:
        parts.append(f"Tokenized T-bill TVL-weighted APY {c['tokenized_tbill_tvl_weighted_apy_pct']}%"
                     + (f" vs 3M UST {b3['yield_pct']}% ({c['tokenized_tbill_vs_ust_3m_bps']:+} bps)." if b3 else "."))
    return " ".join(parts)


async def tokenized_gold_tbills() -> dict[str, Any]:
    snap = await _gather(GOLD_KEYS)
    if "prices" not in snap["data"] and "yields" not in snap["data"]:
        raise RuntimeError("gold/T-bill data unavailable: DefiLlama coins prices and yields both failed")
    g = _gold_block(snap)
    yb = _yields_block(snap)
    return {**_meta(snap), **g, **yb, "summary": _gold_summary(g, yb)}


# ---------------------------------------------------------------- brief

def _sp(x: float | None) -> str:
    return "n/a" if x is None else f"{x:+}"


async def rwa_allocation_brief() -> dict[str, Any]:
    snap = await _gather(ALL_KEYS)
    if not snap["data"]:
        raise RuntimeError("all upstream sources failed and no cached data")
    try:
        leaders = _leaders_block(snap)
    except RuntimeError:
        leaders = None
    g = _gold_block(snap)
    yb = _yields_block(snap)
    gold = g["gold"]
    comp = yb["yield_comparison"]
    b3 = yb["treasury_benchmark"]["ust_3m"]
    t = (leaders or {}).get("tokenized_rwa_platforms")
    d = (leaders or {}).get("defi_rwa_protocols")

    parts: list[str] = []
    flow = None
    if t:
        c7 = t["total_change_7d_pct"]
        flow = "inflows" if c7 is not None and c7 > 0.5 else ("outflows" if c7 is not None and c7 < -0.5 else "flat")
        parts.append(f"Tokenized RWA active AUM is ${_b(t['total_active_aum_usd'])} ({_sp(t['total_change_1d_pct'])}% 1d, "
                     f"{_sp(c7)}% 7d, {_sp(t['total_change_30d_pct'])}% 30d); 7d trend: {flow}. Leaders: "
                     + ", ".join(f"{p['platform']} ({p['market_share_pct']}%)" for p in t["leaders"][:3]) + ".")
        if t["top_7d_inflows"]:
            i = t["top_7d_inflows"][0]
            o = t["top_7d_outflows"][0] if t["top_7d_outflows"] else None
            parts.append(f"Largest 7d platform inflow: {i['platform']} ${(i['change_7d_usd'] or 0) / 1e6:+.0f}M "
                         f"({_sp(i['change_7d_pct'])}%)"
                         + (f"; largest outflow: {o['platform']} ${(o['change_7d_usd'] or 0) / 1e6:+.0f}M "
                            f"({_sp(o['change_7d_pct'])}%)." if o else "."))
    elif d:
        parts.append(f"DeFi-side RWA protocol TVL ${_b(d['total_tvl_usd'])}; top {d['leaders'][0]['protocol']}.")

    tb_spread = comp["tokenized_tbill_vs_ust_3m_bps"]
    if comp["tokenized_tbill_tvl_weighted_apy_pct"] is not None and b3:
        rel = "below" if tb_spread < 0 else "above"
        parts.append(f"Tokenized T-bills yield {comp['tokenized_tbill_tvl_weighted_apy_pct']}% TVL-weighted vs 3M UST "
                     f"{b3['yield_pct']}% ({_sp(tb_spread)} bps, {rel} the bill rate); best tokenized T-bill yield: "
                     f"{comp['best_tbill_yield']} {comp['best_tbill_yield_pct']}%.")
    ds_spread = comp["defi_stablecoin_vs_tokenized_tbill_bps"]
    if ds_spread is not None:
        parts.append(f"DeFi stablecoin savings (sUSDS/sUSDe/sfrxUSD) TVL-weighted {comp['defi_stablecoin_tvl_weighted_apy_pct']}% "
                     f"vs tokenized T-bills ({_sp(ds_spread)} bps)"
                     + ("; DeFi stables pay a premium over T-bills for added smart-contract/basis risk." if ds_spread > 0
                        else "; tokenized T-bills currently match or beat DeFi stable yields."))
    gs = gold.get("spread_bps_paxg_vs_xaut")
    if gs is not None:
        if gold["arb_watch"]:
            parts.append(f"Gold-peg arb watch: PAXG ${gold['paxg']['price_usd']:.2f} vs XAUT ${gold['xaut']['price_usd']:.2f}, "
                         f"spread {_sp(gs)} bps exceeds {GOLD_ARB_WATCH_BPS:.0f} bps ({gold['discount_token']} trades cheaper).")
        else:
            parts.append(f"Gold tokens aligned: PAXG ${gold['paxg']['price_usd']:.2f} vs XAUT ${gold['xaut']['price_usd']:.2f} "
                         f"({_sp(gs)} bps, within {GOLD_ARB_WATCH_BPS:.0f} bps).")
    parts.append("Informational only; not financial advice.")

    if gold.get("arb_watch"):
        signal = "gold_peg_arb_watch"
    elif ds_spread is not None and ds_spread > 100:
        signal = "defi_stable_yield_premium"
    elif tb_spread is not None and tb_spread > 25:
        signal = "tokenized_tbill_premium"
    else:
        signal = "neutral"

    return {
        **_meta(snap),
        "allocation_signal": signal,
        "rwa_flow_trend_7d": flow,
        "rwa_totals": ({k: t[k] for k in ("total_active_aum_usd", "total_change_1d_pct", "total_change_7d_pct",
                                          "total_change_30d_pct", "platforms_count")} if t else None),
        "rwa_leaders": ([{"platform": p["platform"], "active_aum_usd": p["active_aum_usd"], "market_share_pct": p["market_share_pct"],
                          "change_1d_pct": p["change_1d_pct"], "change_7d_pct": p["change_7d_pct"]} for p in t["leaders"][:10]]
                        if t else None),
        "top_7d_inflows": t["top_7d_inflows"] if t else None,
        "top_7d_outflows": t["top_7d_outflows"] if t else None,
        "category_breakdown": t["category_breakdown"] if t else None,
        "defi_rwa_protocol_leaders": ([{"protocol": p["protocol"], "tvl_usd": p["tvl_usd"], "change_7d_pct": p["change_7d_pct"],
                                        "category_share_pct": p["category_share_pct"]} for p in d["leaders"][:10]] if d else None),
        "treasury_benchmark": yb["treasury_benchmark"],
        "yield_comparison": comp,
        "rwa_yields": yb["rwa_yields"],
        "gold_peg": gold,
        "tbill_tokens": g["tbill_tokens"],
        "agent_brief": " ".join(parts),
    }
