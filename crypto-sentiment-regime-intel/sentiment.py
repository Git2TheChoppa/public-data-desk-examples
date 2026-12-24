"""Crypto fear, dominance & market sentiment regime analytics for crypto-sentiment-regime-intel.

All upstream sources are public, unauthenticated JSON endpoints (zero paid keys):
- Alternative.me Fear & Greed Index: https://api.alternative.me/fng/?limit=31
- CoinGecko: /api/v3/global, /api/v3/coins/categories, /api/v3/coins/markets (24h + 7d changes)
- CoinPaprika: /v1/global, /v1/tickers (fallback for global stats and sector baskets)
- DeFiLlama: https://stablecoins.llama.fi/stablecoins?includePrices=true, https://api.llama.fi/v2/historicalChainTvl
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "crypto-sentiment-regime-intel/1.0 (+x402)", "Accept": "application/json"}

TTL = 90.0
TIMEOUT = 6.0

FNG_URL = "https://api.alternative.me/fng/?limit=31"
CG_GLOBAL_URL = "https://api.coingecko.com/api/v3/global"
CG_CATEGORIES_URL = "https://api.coingecko.com/api/v3/coins/categories"
PAPRIKA_GLOBAL_URL = "https://api.coinpaprika.com/v1/global"
PAPRIKA_TICKERS_URL = "https://api.coinpaprika.com/v1/tickers"
STABLES_URL = "https://stablecoins.llama.fi/stablecoins?includePrices=true"
TVL_URL = "https://api.llama.fi/v2/historicalChainTvl"

# sector -> [(coingecko id, coinpaprika id, symbol)] curated liquid bellwethers
BASKETS: dict[str, list[tuple[str, str, str]]] = {
    "L1": [("bitcoin", "btc-bitcoin", "BTC"), ("ethereum", "eth-ethereum", "ETH"), ("solana", "sol-solana", "SOL"),
           ("binancecoin", "bnb-binance-coin", "BNB"), ("tron", "trx-tron", "TRX"), ("cardano", "ada-cardano", "ADA"),
           ("avalanche-2", "avax-avalanche", "AVAX"), ("sui", "sui-sui", "SUI"), ("near", "near-near-protocol", "NEAR")],
    "L2": [("arbitrum", "arb-arbitrum", "ARB"), ("optimism", "op-optimism", "OP"),
           ("polygon-ecosystem-token", "pol-polygon-ecosystem-token", "POL"), ("starknet", "strk-starknet", "STRK"),
           ("mantle", "mnt-mantle", "MNT"), ("immutable-x", "imx-immutable-x", "IMX")],
    "DeFi": [("uniswap", "uni-uniswap", "UNI"), ("aave", "aave-new", "AAVE"), ("lido-dao", "ldo-lido-dao", "LDO"),
             ("sky", "sky-sky", "SKY"), ("curve-dao-token", "crv-curve-dao-token", "CRV"), ("pendle", "pendle-pendle", "PENDLE"),
             ("jupiter-exchange-solana", "jup-jupiter-exchange-token", "JUP"), ("ethena", "ena-ethena", "ENA")],
    "AI": [("bittensor", "tao-bittensor", "TAO"), ("render-token", "rndr-render-token", "RENDER"),
           ("fetch-ai", "fetch-ai", "FET"), ("virtual-protocol", "virtual-virtual-protocol", "VIRTUAL"),
           ("internet-computer", "icp-internet-computer", "ICP"), ("near", "near-near-protocol", "NEAR")],
    "Meme": [("dogecoin", "doge-dogecoin", "DOGE"), ("shiba-inu", "shib-shiba-inu", "SHIB"), ("pepe", "pepe-pepe", "PEPE"),
             ("bonk", "bonk-bonk", "BONK"), ("dogwifcoin", "wif-dogwifcoin", "WIF"), ("floki", "floki-floki-inu", "FLOKI")],
    "RWA": [("ondo-finance", "ondo-ondo", "ONDO"), ("chainlink", "link-chainlink", "LINK"), ("plume", "plume-plume", "PLUME"),
            ("polymesh", "polyx-polymesh", "POLYX")],
}
CG_CATEGORY_IDS = {"L1": "layer-1", "L2": "layer-2", "DeFi": "decentralized-finance-defi", "AI": "artificial-intelligence",
                   "Meme": "meme-token", "RWA": "real-world-assets-rwa", "Stablecoins": "stablecoins"}
SECTORS = ["L1", "L2", "DeFi", "AI", "Meme", "RWA", "Stablecoins"]

_CG_IDS = sorted({cg for rows in BASKETS.values() for cg, _, _ in rows})
CG_MARKETS_URL = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&per_page=100&price_change_percentage=24h,7d&ids="
                  + ",".join(_CG_IDS))

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT, connect=4.0), headers=UA, follow_redirects=True)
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


def _pos(x: Any) -> float | None:
    v = _num(x)
    return v if v is not None and v > 0 else None


def _r(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def _pct(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return (a / b - 1.0) * 100.0


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


async def _get_json(url: str) -> Any:
    r = await _http().get(url)
    r.raise_for_status()
    return r.json()


async def _src(key: str, url: str) -> tuple[str, Any, bool, str | None]:
    try:
        val, stale = await cached(key, lambda: _get_json(url))
        return key, val, stale, None
    except Exception as exc:  # noqa: BLE001
        return key, None, False, f"{key}: {type(exc).__name__}: {str(exc)[:120]}"


# ---------------------------------------------------------------- normalisation
def _norm_fng(d: Any) -> dict[str, Any]:
    rows = (d or {}).get("data") or []
    vals = [int(r["value"]) for r in rows if _num(r.get("value")) is not None]
    if not vals:
        raise ValueError("empty fear & greed series")
    cur = vals[0]
    cls = rows[0].get("value_classification")

    def at(i: int) -> int | None:
        return vals[i] if len(vals) > i else None

    def avg(seq: list[int]) -> float | None:
        return sum(seq) / len(seq) if seq else None

    v7, v30 = at(7), at(30)
    d7 = None if v7 is None else cur - v7
    d30 = None if v30 is None else cur - v30

    def trend(delta: float | None) -> str | None:
        if delta is None:
            return None
        return "improving" if delta >= 5 else "deteriorating" if delta <= -5 else "stable"

    ts = _num(rows[0].get("timestamp"))
    return {
        "value": cur,
        "classification": cls,
        "value_7d_ago": v7,
        "delta_7d": d7,
        "trend_7d": trend(d7),
        "avg_7d": _r(avg(vals[:7]), 1),
        "value_30d_ago": v30,
        "delta_30d": d30,
        "trend_30d": trend(d30),
        "avg_30d": _r(avg(vals[:30]), 1),
        "min_30d": min(vals[:31]),
        "max_30d": max(vals[:31]),
        "history_7d": vals[:8],
        "as_of": datetime.fromtimestamp(ts, timezone.utc).date().isoformat() if ts else None,
        "source": "alternative.me",
    }


def _norm_cg_global(d: Any) -> dict[str, Any]:
    g = (d or {}).get("data") or {}
    pct = g.get("market_cap_percentage") or {}
    return {
        "total_market_cap_usd": _pos((g.get("total_market_cap") or {}).get("usd")),
        "total_volume_24h_usd": _pos((g.get("total_volume") or {}).get("usd")),
        "market_cap_change_24h_pct": _num(g.get("market_cap_change_percentage_24h_usd")),
        "btc_dominance_pct": _num(pct.get("btc")),
        "eth_dominance_pct": _num(pct.get("eth")),
        "source": "coingecko",
    }


def _norm_paprika_global(d: Any) -> dict[str, Any]:
    g = d or {}
    return {
        "total_market_cap_usd": _pos(g.get("market_cap_usd")),
        "total_volume_24h_usd": _pos(g.get("volume_24h_usd")),
        "market_cap_change_24h_pct": _num(g.get("market_cap_change_24h")),
        "volume_change_24h_pct": _num(g.get("volume_24h_change_24h")),
        "btc_dominance_pct": _num(g.get("bitcoin_dominance_percentage")),
        "cryptocurrencies": g.get("cryptocurrencies_number"),
        "source": "coinpaprika",
    }


def _norm_stables(d: Any) -> dict[str, Any]:
    assets = (d or {}).get("peggedAssets") or []

    def tot(k: str) -> float:
        return sum(_num((a.get(k) or {}).get("peggedUSD")) or 0.0 for a in assets if a.get("pegType") == "peggedUSD")

    cur, prev_d, prev_w, prev_m = tot("circulating"), tot("circulatingPrevDay"), tot("circulatingPrevWeek"), tot("circulatingPrevMonth")
    if cur <= 0:
        raise ValueError("no stablecoin supply")
    top = sorted((a for a in assets if a.get("pegType") == "peggedUSD"),
                 key=lambda a: _num((a.get("circulating") or {}).get("peggedUSD")) or 0, reverse=True)[:5]
    return {
        "total_usd_pegged_supply_usd": cur,
        "supply_change_24h_pct": _pct(cur, prev_d),
        "supply_change_7d_pct": _pct(cur, prev_w),
        "supply_change_30d_pct": _pct(cur, prev_m),
        "supply_change_7d_usd": cur - prev_w if prev_w else None,
        "top_stablecoins": [{"symbol": a.get("symbol"), "supply_usd": _r(_num((a.get("circulating") or {}).get("peggedUSD")), 0),
                             "change_7d_pct": _r(_pct(_num((a.get("circulating") or {}).get("peggedUSD")),
                                                      _num((a.get("circulatingPrevWeek") or {}).get("peggedUSD"))))} for a in top],
        "source": "defillama",
    }


def _norm_tvl(d: Any) -> dict[str, Any]:
    rows = [r for r in (d or []) if _pos(r.get("tvl"))]
    if len(rows) < 31:
        raise ValueError("short tvl history")
    rows.sort(key=lambda r: r["date"])
    cur = rows[-1]["tvl"]
    return {
        "total_defi_tvl_usd": cur,
        "tvl_change_24h_pct": _pct(cur, rows[-2]["tvl"]),
        "tvl_change_7d_pct": _pct(cur, rows[-8]["tvl"]),
        "tvl_change_30d_pct": _pct(cur, rows[-31]["tvl"]),
        "as_of": datetime.fromtimestamp(rows[-1]["date"], timezone.utc).date().isoformat(),
        "source": "defillama",
    }


def _norm_cg_markets(d: Any) -> dict[str, dict[str, Any]]:
    out = {}
    for x in d or []:
        mc = _pos(x.get("market_cap"))
        if not mc:
            continue
        out[x["id"]] = {"price": _num(x.get("current_price")), "market_cap": mc,
                        "chg_24h": _num(x.get("price_change_percentage_24h_in_currency")),
                        "chg_7d": _num(x.get("price_change_percentage_7d_in_currency"))}
    if len(out) < 10:
        raise ValueError("too few coingecko markets")
    return out


def _norm_paprika_tickers(d: Any) -> dict[str, dict[str, Any]]:
    out = {}
    for x in d or []:
        q = (x.get("quotes") or {}).get("USD") or {}
        mc = _pos(q.get("market_cap"))
        if not mc:
            continue
        out[x["id"]] = {"price": _num(q.get("price")), "market_cap": mc,
                        "chg_24h": _num(q.get("percent_change_24h")), "chg_7d": _num(q.get("percent_change_7d"))}
    if len(out) < 100:
        raise ValueError("too few coinpaprika tickers")
    return out


def _norm_cg_categories(d: Any) -> dict[str, dict[str, Any]]:
    by_id = {c.get("id"): c for c in d or []}
    out = {}
    for sec, cid in CG_CATEGORY_IDS.items():
        c = by_id.get(cid)
        if c:
            out[sec] = {"category_id": cid, "market_cap_usd": _r(_num(c.get("market_cap")), 0),
                        "market_cap_change_24h_pct": _r(_num(c.get("market_cap_change_24h"))),
                        "volume_24h_usd": _r(_num(c.get("volume_24h")), 0)}
    return out


# ---------------------------------------------------------------- snapshot
async def snapshot() -> dict[str, Any]:
    val, stale = await cached("snapshot", _load_snapshot, ttl=TTL)
    return {**val, "stale_cache": stale or bool(val.get("stale_sources"))}


async def _load_snapshot() -> dict[str, Any]:
    jobs = [("fear_greed", FNG_URL), ("coingecko_global", CG_GLOBAL_URL), ("coinpaprika_global", PAPRIKA_GLOBAL_URL),
            ("defillama_stablecoins", STABLES_URL), ("defillama_tvl", TVL_URL), ("coingecko_markets", CG_MARKETS_URL),
            ("coingecko_categories", CG_CATEGORIES_URL), ("coinpaprika_tickers", PAPRIKA_TICKERS_URL)]
    res = await asyncio.gather(*(_src(k, u) for k, u in jobs))
    raw = {k: v for k, v, _, _ in res}
    errors = [e for _, _, _, e in res if e]
    stale_sources = [k for k, _, s, _ in res if s]
    norm: dict[str, Any] = {}
    for key, fn in [("fear_greed", _norm_fng), ("coingecko_global", _norm_cg_global), ("coinpaprika_global", _norm_paprika_global),
                    ("defillama_stablecoins", _norm_stables), ("defillama_tvl", _norm_tvl), ("coingecko_markets", _norm_cg_markets),
                    ("coingecko_categories", _norm_cg_categories), ("coinpaprika_tickers", _norm_paprika_tickers)]:
        if raw.get(key) is None:
            continue
        try:
            norm[key] = fn(raw[key])
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{key}: parse {type(exc).__name__}: {str(exc)[:100]}")
    if not norm:
        raise RuntimeError("all upstream sources failed: " + "; ".join(errors))
    return {"as_of": _now(), "norm": norm, "sources_ok": sorted(norm), "upstream_errors": errors, "stale_sources": stale_sources}


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": snap["as_of"], "sources_ok": snap["sources_ok"], "upstream_errors": snap["upstream_errors"],
            "stale_cache": snap["stale_cache"], **({"stale_sources": snap["stale_sources"]} if snap["stale_sources"] else {})}


def _round_floats(d: dict[str, Any] | None) -> dict[str, Any] | None:
    if d is None:
        return None
    return {k: (_r(v, 2) if isinstance(v, float) else v) for k, v in d.items()}


# ---------------------------------------------------------------- sentiment / dominance
def _sentiment_block(snap: dict[str, Any]) -> dict[str, Any]:
    n = snap["norm"]
    cg, pk = n.get("coingecko_global"), n.get("coinpaprika_global")
    st, tvl = n.get("defillama_stablecoins"), n.get("defillama_tvl")

    def pick(k: str) -> Any:
        v = (cg or {}).get(k)
        return v if v is not None else (pk or {}).get(k)

    total = pick("total_market_cap_usd")
    btc_dom = pick("btc_dominance_pct")
    eth_dom = (cg or {}).get("eth_dominance_pct")
    stable_dom = (st["total_usd_pegged_supply_usd"] / total * 100.0) if st and total else None
    dom_state = None
    if btc_dom is not None:
        dom_state = "btc_dominant" if btc_dom >= 55 else "alt_friendly" if btc_dom < 45 else "balanced"
    stables = None
    if st:
        stables = {**st, **{k: _r(st[k], 3) for k in ("supply_change_24h_pct", "supply_change_7d_pct", "supply_change_30d_pct")},
                   "total_usd_pegged_supply_usd": _r(st["total_usd_pegged_supply_usd"], 0),
                   "supply_change_7d_usd": _r(st["supply_change_7d_usd"], 0)}
    tvl_b = None
    if tvl:
        tvl_b = {**tvl, **{k: _r(tvl[k]) for k in ("tvl_change_24h_pct", "tvl_change_7d_pct", "tvl_change_30d_pct")},
                 "total_defi_tvl_usd": _r(tvl["total_defi_tvl_usd"], 0)}
    return {
        "fear_greed": n.get("fear_greed"),
        "dominance": {
            "btc_dominance_pct": _r(btc_dom),
            "eth_dominance_pct": _r(eth_dom),
            "stablecoin_dominance_pct": _r(stable_dom),
            "btc_dominance_state": dom_state,
            "sources": {"btc": "coingecko" if (cg or {}).get("btc_dominance_pct") is not None else "coinpaprika" if pk else None,
                        "eth": "coingecko" if eth_dom is not None else None,
                        "stablecoins": "defillama_supply/total_market_cap" if stable_dom is not None else None},
        },
        "market": {
            "total_market_cap_usd": _r(total, 0),
            "market_cap_change_24h_pct": _r(pick("market_cap_change_24h_pct")),
            "total_volume_24h_usd": _r(pick("total_volume_24h_usd"), 0),
            "primary_source": "coingecko" if cg else "coinpaprika" if pk else None,
            "coingecko": _round_floats(cg),
            "coinpaprika": _round_floats(pk),
        },
        "stablecoins": stables,
        "defi_tvl": tvl_b,
    }


def _sentiment_summary(b: dict[str, Any]) -> str:
    f = b.get("fear_greed") or {}
    d = b["dominance"]
    m = b["market"]
    parts = []
    if f:
        s = f"Fear & Greed {f['value']} ({f['classification']})"
        if f.get("delta_7d") is not None:
            s += f", {f['delta_7d']:+d} vs 7d ago ({f['trend_7d']})"
        if f.get("delta_30d") is not None:
            s += f", {f['delta_30d']:+d} vs 30d ago ({f['trend_30d']})"
        parts.append(s)
    if d.get("btc_dominance_pct") is not None:
        s = f"BTC dominance {d['btc_dominance_pct']:.2f}%"
        if d.get("eth_dominance_pct") is not None:
            s += f", ETH {d['eth_dominance_pct']:.2f}%"
        if d.get("stablecoin_dominance_pct") is not None:
            s += f", stablecoins {d['stablecoin_dominance_pct']:.2f}%"
        parts.append(s + f" ({d['btc_dominance_state']})")
    if m.get("total_market_cap_usd"):
        s = "total market cap $" + format(m["total_market_cap_usd"] / 1e12, ".3f") + "T"
        if m.get("market_cap_change_24h_pct") is not None:
            s += f", {m['market_cap_change_24h_pct']:+.2f}% 24h"
        parts.append(s)
    s2 = b.get("stablecoins")
    if s2 and s2.get("supply_change_7d_pct") is not None:
        parts.append(f"stablecoin supply {s2['supply_change_7d_pct']:+.2f}% 7d")
    t = b.get("defi_tvl")
    if t and t.get("tvl_change_7d_pct") is not None:
        parts.append(f"DeFi TVL {t['tvl_change_7d_pct']:+.2f}% 7d")
    return ". ".join(parts) + "."


async def sentiment_dominance() -> dict[str, Any]:
    snap = await snapshot()
    b = _sentiment_block(snap)
    if not b.get("fear_greed") and b["market"].get("total_market_cap_usd") is None:
        raise RuntimeError("fear & greed and global market sources unavailable")
    return {**_meta(snap), **b, "summary": _sentiment_summary(b),
            "methodology": "Fear & Greed from Alternative.me (daily; deltas vs the value 7 and 30 days earlier; trend improving/deteriorating "
                           "if |delta| >= 5). Dominance: CoinGecko /global (CoinPaprika /global fallback for BTC). Stablecoin dominance = "
                           "DeFiLlama USD-pegged circulating supply / total market cap. DeFi TVL momentum from DeFiLlama historicalChainTvl. "
                           "Informational only, not trading advice."}


# ---------------------------------------------------------------- sector rotation
def _wavg(pairs: list[tuple[float, float]]) -> float | None:
    w = sum(p[0] for p in pairs)
    return sum(p[0] * p[1] for p in pairs) / w if w > 0 else None


def _empty_sector_block() -> dict[str, Any]:
    return {"sectors": [], "ranking_24h": [], "ranking_7d": [], "leader_24h": None, "laggard_24h": None, "leader_7d": None,
            "laggard_7d": None, "top_bottom_spread_24h_pct": None, "top_bottom_spread_7d_pct": None,
            "benchmarks": {"btc_change_24h_pct": None, "btc_change_7d_pct": None, "alt_sectors_avg_change_24h_pct": None,
                           "alt_sectors_avg_change_7d_pct": None, "alts_minus_btc_7d_pct": None, "alts_minus_btc_24h_pct": None},
            "stablecoin_flow": None, "rotation": "unavailable"}


def _sector_block(snap: dict[str, Any]) -> dict[str, Any]:
    n = snap["norm"]
    cg, pk = n.get("coingecko_markets"), n.get("coinpaprika_tickers")
    cats, st = n.get("coingecko_categories") or {}, n.get("defillama_stablecoins")
    rows: list[dict[str, Any]] = []
    for sec, basket in BASKETS.items():
        members: list[dict[str, Any]] = []
        c24: list[tuple[float, float]] = []
        c7: list[tuple[float, float]] = []
        src_counts = {"coingecko": 0, "coinpaprika": 0}
        for cg_id, pk_id, sym in basket:
            m, src = (cg or {}).get(cg_id), "coingecko"
            if not m or m.get("chg_24h") is None:
                m, src = (pk or {}).get(pk_id), "coinpaprika"
            if not m:
                continue
            src_counts[src] += 1
            members.append({"symbol": sym, "price_usd": m.get("price"), "market_cap_usd": _r(m["market_cap"], 0),
                            "change_24h_pct": _r(m.get("chg_24h")), "change_7d_pct": _r(m.get("chg_7d")), "source": src})
            if m.get("chg_24h") is not None:
                c24.append((m["market_cap"], m["chg_24h"]))
            if m.get("chg_7d") is not None:
                c7.append((m["market_cap"], m["chg_7d"]))
        if not members:
            continue
        k7 = lambda x: x["change_7d_pct"] if x["change_7d_pct"] is not None else 0.0  # noqa: E731
        best, worst = max(members, key=k7), min(members, key=k7)
        rows.append({
            "sector": sec,
            "basket_market_cap_usd": _r(sum(x["market_cap_usd"] for x in members), 0),
            "change_24h_pct": _r(_wavg(c24)),
            "change_7d_pct": _r(_wavg(c7)),
            "constituents": len(members),
            "breadth_24h_positive": sum(1 for x in members if (x["change_24h_pct"] or 0) > 0),
            "breadth_7d_positive": sum(1 for x in members if (x["change_7d_pct"] or 0) > 0),
            "best_7d": {"symbol": best["symbol"], "change_7d_pct": best["change_7d_pct"]},
            "worst_7d": {"symbol": worst["symbol"], "change_7d_pct": worst["change_7d_pct"]},
            "category": cats.get(sec) or None,
            "sources": {k: v for k, v in src_counts.items() if v},
            "members": members,
        })
    if st:
        rows.append({
            "sector": "Stablecoins",
            "basket_market_cap_usd": _r(st["total_usd_pegged_supply_usd"], 0),
            "change_24h_pct": _r(st.get("supply_change_24h_pct"), 3),
            "change_7d_pct": _r(st.get("supply_change_7d_pct"), 3),
            "metric": "USD-pegged stablecoin circulating supply change (DeFiLlama)",
            "category": cats.get("Stablecoins") or None,
            "sources": {"defillama": 1},
        })
    if not any(r["sector"] != "Stablecoins" for r in rows):
        raise RuntimeError("no sector data: coingecko markets and coinpaprika tickers unavailable")

    risk = [r for r in rows if r["sector"] != "Stablecoins" and r.get("change_7d_pct") is not None]
    rank24 = sorted([r for r in rows if r.get("change_24h_pct") is not None], key=lambda r: r["change_24h_pct"], reverse=True)
    rank7 = sorted([r for r in rows if r.get("change_7d_pct") is not None], key=lambda r: r["change_7d_pct"], reverse=True)
    for i, r in enumerate(rank24, 1):
        r["rank_24h"] = i
    for i, r in enumerate(rank7, 1):
        r["rank_7d"] = i
    rows.sort(key=lambda r: r.get("rank_7d", 99))

    btc = (cg or {}).get("bitcoin") or (pk or {}).get("btc-bitcoin") or {}
    alts = [r for r in risk if r["sector"] != "L1"]
    alt7 = sum(r["change_7d_pct"] for r in alts) / len(alts) if alts else None
    a24 = [r["change_24h_pct"] for r in alts if r.get("change_24h_pct") is not None]
    alt24 = sum(a24) / len(a24) if a24 else None
    risk7 = sorted(risk, key=lambda r: r["change_7d_pct"], reverse=True)
    risk24 = sorted([r for r in risk if r.get("change_24h_pct") is not None], key=lambda r: r["change_24h_pct"], reverse=True)
    return {
        "sectors": rows,
        "ranking_24h": [r["sector"] for r in rank24],
        "ranking_7d": [r["sector"] for r in rank7],
        "leader_24h": risk24[0]["sector"] if risk24 else None,
        "laggard_24h": risk24[-1]["sector"] if risk24 else None,
        "leader_7d": risk7[0]["sector"] if risk7 else None,
        "laggard_7d": risk7[-1]["sector"] if risk7 else None,
        "top_bottom_spread_24h_pct": _r(rank24[0]["change_24h_pct"] - rank24[-1]["change_24h_pct"]) if len(rank24) >= 2 else None,
        "top_bottom_spread_7d_pct": _r(rank7[0]["change_7d_pct"] - rank7[-1]["change_7d_pct"]) if len(rank7) >= 2 else None,
        "benchmarks": {
            "btc_change_24h_pct": _r(btc.get("chg_24h")), "btc_change_7d_pct": _r(btc.get("chg_7d")),
            "alt_sectors_avg_change_24h_pct": _r(alt24), "alt_sectors_avg_change_7d_pct": _r(alt7),
            "alts_minus_btc_7d_pct": _r(alt7 - btc["chg_7d"]) if alt7 is not None and btc.get("chg_7d") is not None else None,
            "alts_minus_btc_24h_pct": _r(alt24 - btc["chg_24h"]) if alt24 is not None and btc.get("chg_24h") is not None else None,
        },
        "stablecoin_flow": ({"supply_change_24h_pct": _r(st.get("supply_change_24h_pct"), 3), "supply_change_7d_pct": _r(st.get("supply_change_7d_pct"), 3),
                             "supply_change_7d_usd": _r(st.get("supply_change_7d_usd"), 0)} if st else None),
    }


def _rotation_label(b: dict[str, Any]) -> str:
    rel = b["benchmarks"].get("alts_minus_btc_7d_pct")
    lead = b.get("leader_7d")
    if rel is None:
        return "unknown"
    if rel >= 2.0:
        return f"alt_rotation_into_{lead.lower()}" if lead else "alt_rotation"
    if rel <= -2.0:
        return "btc_led"
    return "broad_market" if (b["top_bottom_spread_7d_pct"] or 0) < 5 else "mixed_rotation"


def _sector_summary(b: dict[str, Any]) -> str:
    by = {r["sector"]: r for r in b["sectors"]}

    def fmt(s: str, k: str) -> str:
        v = by.get(s, {}).get(k)
        return f"{s} {v:+.2f}%" if v is not None else s

    parts = ["7d ranking: " + " > ".join(fmt(s, "change_7d_pct") for s in b["ranking_7d"]),
             "24h ranking: " + " > ".join(fmt(s, "change_24h_pct") for s in b["ranking_24h"])]
    if b.get("leader_7d") and b.get("top_bottom_spread_7d_pct") is not None:
        parts.append(f"7d rotation leader {b['leader_7d']}, laggard {b['laggard_7d']}; top-bottom spread "
                     f"{b['top_bottom_spread_7d_pct']:.2f} pct pts (7d), {b['top_bottom_spread_24h_pct'] or 0:.2f} pct pts (24h)")
    rel = b["benchmarks"].get("alts_minus_btc_7d_pct")
    if not b["sectors"]:
        return "Sector rotation unavailable (sector price sources down)."
    if rel is not None:
        parts.append(f"alt sectors vs BTC 7d: {rel:+.2f} pct pts -> {b['rotation']}")
    return ". ".join(parts) + "."


async def sector_rotation() -> dict[str, Any]:
    snap = await snapshot()
    b = _sector_block(snap)
    b["rotation"] = _rotation_label(b)
    return {**_meta(snap), **b, "summary": _sector_summary(b),
            "methodology": "Sector performance = market-cap-weighted 24h/7d price change of curated liquid bellwether baskets "
                           "(CoinGecko /coins/markets, CoinPaprika /tickers fallback per coin). CoinGecko category market caps and 24h "
                           "category change are attached as context. Stablecoins sector = DeFiLlama USD-pegged supply change. "
                           "Leader/laggard are chosen among risk sectors (Stablecoins excluded from leader/laggard). "
                           "Informational only, not trading advice."}


# ---------------------------------------------------------------- regime brief
def _regime(sent: dict[str, Any], sec: dict[str, Any], sources_ok: list[str]) -> dict[str, Any]:
    f = sent.get("fear_greed") or {}
    dom = sent["dominance"]
    mkt = sent["market"]
    st = sent.get("stablecoins") or {}
    tvl = sent.get("defi_tvl") or {}
    bm = sec["benchmarks"]
    comps: dict[str, float] = {}
    signals: list[dict[str, Any]] = []

    def sig(name: str, value: Any, reading: str | None) -> None:
        signals.append({"signal": name, "value": value, "reading": reading})

    fv = f.get("value")
    if fv is not None:
        comps["fear_greed"] = _clamp((fv - 50) * 0.8, -40, 40)
        sig("fear_greed", fv, "extreme_fear" if fv <= 25 else "fear" if fv < 45 else "neutral" if fv <= 55 else "greed" if fv < 75 else "extreme_greed")
    mc = mkt.get("market_cap_change_24h_pct")
    if mc is not None:
        comps["market_cap_24h"] = _clamp(mc * 4, -15, 15)
        sig("total_market_cap_24h_pct", mc, "up" if mc > 0.5 else "down" if mc < -0.5 else "flat")
    btc7 = bm.get("btc_change_7d_pct")
    if btc7 is not None:
        comps["btc_7d"] = _clamp(btc7 * 1.5, -15, 15)
        sig("btc_7d_pct", btc7, "up" if btc7 > 1 else "down" if btc7 < -1 else "flat")
    t7 = tvl.get("tvl_change_7d_pct")
    if t7 is not None:
        comps["defi_tvl_7d"] = _clamp(t7 * 1.5, -10, 10)
        sig("defi_tvl_7d_pct", t7, "inflows" if t7 > 1 else "outflows" if t7 < -1 else "flat")
    s7 = st.get("supply_change_7d_pct")
    if s7 is not None:
        comps["stablecoin_supply_7d"] = _clamp(s7 * 10, -10, 10)
        sig("stablecoin_supply_7d_pct", s7, "minting_liquidity_in" if s7 > 0.3 else "redemptions_liquidity_out" if s7 < -0.3 else "flat")
    rel = bm.get("alts_minus_btc_7d_pct")
    if rel is not None:
        comps["alt_vs_btc_7d"] = _clamp(rel * 1.5, -10, 10)
        sig("alt_sectors_minus_btc_7d_pct", rel, "alts_outperforming" if rel > 2 else "btc_outperforming" if rel < -2 else "in_line")
    score = round(sum(comps.values()), 1)
    bd = dom.get("btc_dominance_pct")
    if bd is not None:
        sig("btc_dominance_pct", bd, dom.get("btc_dominance_state"))

    if rel is not None and rel >= 3.0 and (fv is None or fv >= 20) and score > -35:
        regime = "alt-rotation"
    elif bd is not None and rel is not None and bd >= 55 and rel <= -1.5:
        regime = "btc-dominance-squeeze"
    elif score <= -20 or (fv is not None and fv <= 25 and score < 0 and (mc is None or mc < 1.0)):
        regime = "risk-off"
    elif score >= 20 and (fv is None or fv >= 50):
        regime = "risk-on"
    else:
        regime = "neutral-chop"

    direction = {"risk-on": 1, "alt-rotation": 1, "risk-off": -1, "btc-dominance-squeeze": -1}.get(regime, 0)
    vals = [v for v in comps.values() if abs(v) > 0.5]
    if direction and vals:
        agree = sum(1 for v in vals if (v > 0) == (direction > 0)) / len(vals)
        conf = 0.45 + 0.4 * agree + 0.15 * min(abs(score) / 40, 1)
    else:
        conf = 0.5 + 0.1 * (1 - min(abs(score) / 20, 1))
    coverage = len(sources_ok) / 8
    conf = round(_clamp(conf * (0.8 + 0.2 * coverage), 0.05, 0.95), 2)

    lead, lag = sec.get("leader_7d"), sec.get("laggard_7d")
    pos: list[str] = []
    if regime == "risk-off":
        pos.append("Defensive stance: favour stablecoins / reduced gross exposure; avoid leverage and thin alt liquidity.")
        if fv is not None and fv <= 20 and f.get("trend_7d") == "improving":
            pos.append("Extreme fear with improving 7d trend: watch for capitulation-reversal setups; scale in gradually.")
        elif fv is not None and fv <= 20:
            pos.append("Extreme fear without improvement: contrarian accumulation only with tight risk limits.")
    elif regime == "risk-on":
        pos.append("Risk-on: broad beta acceptable; overweight leading sectors with trailing risk controls.")
    elif regime == "alt-rotation":
        pos.append(f"Alt rotation: alts outperforming BTC by {rel:+.2f} pct pts over 7d; favour leading alt sectors" + (f" ({lead})" if lead else "") + ".")
    elif regime == "btc-dominance-squeeze":
        pos.append("BTC dominance squeeze: prefer BTC over alts; alts underperforming BTC on 7d.")
    else:
        pos.append("Neutral / chop: keep balanced exposure, smaller position sizes, wait for regime confirmation.")
    if lead and lag and lead != lag:
        pos.append(f"Sector tilt (7d): overweight {lead}, underweight {lag}.")
    if s7 is not None:
        pos.append("Stablecoin supply expanding (fresh liquidity entering)." if s7 > 0.3 else
                   "Stablecoin supply contracting (liquidity leaving the system)." if s7 < -0.3 else
                   "Stablecoin supply roughly flat (no major liquidity impulse).")
    return {"regime": regime, "regime_score": score, "score_range": "-100 (max risk-off) .. +100 (max risk-on)",
            "confidence": conf, "score_components": {k: round(v, 2) for k, v in comps.items()},
            "signals": signals, "positioning_signals": pos}


async def market_regime_brief() -> dict[str, Any]:
    snap = await snapshot()
    sent = _sentiment_block(snap)
    try:
        sec = _sector_block(snap)
        sec["rotation"] = _rotation_label(sec)
        sector_available = True
    except RuntimeError:
        sec = _empty_sector_block()
        sector_available = False
    reg = _regime(sent, sec, snap["sources_ok"])
    if not sector_available:
        reg["positioning_signals"] = [x for x in reg["positioning_signals"] if not x.startswith("Sector tilt")]
    headline = (f"{reg['regime'].upper()} regime (score {reg['regime_score']:+.1f}, confidence {reg['confidence']:.2f}). "
                + _sentiment_summary(sent) + " " + _sector_summary(sec))
    compact = [{k: r.get(k) for k in ("sector", "change_24h_pct", "change_7d_pct", "rank_24h", "rank_7d")} for r in sec["sectors"]]
    stb = sent.get("stablecoins")
    return {
        **_meta(snap),
        **reg,
        "agent_brief": headline + " Positioning: " + " ".join(reg["positioning_signals"]),
        "sentiment": {"fear_greed": sent.get("fear_greed"), "dominance": sent["dominance"],
                      "total_market_cap_usd": sent["market"].get("total_market_cap_usd"),
                      "market_cap_change_24h_pct": sent["market"].get("market_cap_change_24h_pct")},
        "sector_rotation": {"available": sector_available, "rotation": sec["rotation"], "leader_7d": sec.get("leader_7d"), "laggard_7d": sec.get("laggard_7d"),
                            "leader_24h": sec.get("leader_24h"), "laggard_24h": sec.get("laggard_24h"),
                            "top_bottom_spread_7d_pct": sec.get("top_bottom_spread_7d_pct"),
                            "ranking_7d": sec["ranking_7d"], "ranking_24h": sec["ranking_24h"],
                            "benchmarks": sec["benchmarks"], "sectors": compact},
        "liquidity": {"stablecoins": ({k: stb.get(k) for k in ("total_usd_pegged_supply_usd", "supply_change_24h_pct",
                                                              "supply_change_7d_pct", "supply_change_30d_pct")} if stb else None),
                      "defi_tvl": sent.get("defi_tvl")},
        "regime_definitions": {
            "risk-on": "positive composite score with greed-side sentiment",
            "risk-off": "composite score <= -20, or extreme fear (<=25) with negative score and no strong 24h rebound",
            "btc-dominance-squeeze": "BTC dominance >= 55% while alt sectors lag BTC by >= 1.5 pct pts over 7d",
            "alt-rotation": "alt sectors (L2, DeFi, AI, Meme, RWA) beat BTC by >= 3 pct pts over 7d",
            "neutral-chop": "none of the above",
        },
        "disclaimer": "Informational market analytics only; not financial or trading advice.",
    }
