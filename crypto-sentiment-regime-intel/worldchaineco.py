"""World Chain ecosystem TVL / protocols, stablecoin supply and yield pools for worldchain-ecosystem-intel (#62),
mounted on the crypto-sentiment-regime-intel Render Free service.

All upstream sources are public, unauthenticated endpoints (zero paid keys):
- DefiLlama chains: https://api.llama.fi/v2/chains (World Chain TVL, global rank, share of all-chain TVL)
- DefiLlama protocols: https://api.llama.fi/protocols (chainTvls["World Chain"] = World Chain, category, 1d/7d change)
- DefiLlama stablecoins: https://stablecoins.llama.fi/stablecoins?includePrices=true (per-asset World Chain circulating supply)
- DefiLlama yields: https://yields.llama.fi/pools (World Chain pools)

Features: per-source TTL cache, concurrent upstream fetches, stale-cache fallback on upstream failure,
and sources_ok / upstream_errors / stale_sources reporting in every payload.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "worldchain-ecosystem-intel/1.0 (+x402)", "Accept": "application/json"}

TTL = 90.0
TIMEOUT = 12.0

CHAINS_URL = "https://api.llama.fi/v2/chains"
PROTOCOLS_URL = "https://api.llama.fi/protocols"
STABLES_URL = "https://stablecoins.llama.fi/stablecoins?includePrices=true"
YIELDS_URL = "https://yields.llama.fi/pools"

CHAIN = "World Chain"
# DefiLlama chain key verified live 2026-12-24: "World Chain" on /v2/chains names (chainId 480),
# protocols chainTvls and stablecoins chainCirculating. DefiLlama yields /pools lists World Chain pools (1 pool live 2026-12-24, below $1M TVL); if none are
# listed, that is reported as valid empty data with a data_note, not an upstream error.
# Protocol chainTvls sub-key "World Chain-borrowed" is a
# DefiLlama accounting breakdown and is not summed separately.
# Live 2026-12-24: World Chain chain TVL ~$23.5M. Assets with no DefiLlama price are reported in
# unpriced_stablecoins, excluded from USD totals.
# DefiLlama chain TVL excludes CEX balances and bridges, so protocol-level sums can exceed the chain TVL figure.
# Empty-but-valid upstream data is reported as empty lists / zeros with explicit data notes, NOT as
# an upstream error; upstream_errors is reserved for real fetch/parse failures.
MIN_POOL_TVL = 1_000_000.0
CHAIN_KEY = "World Chain"  # chains / stablecoins / yields
PROTO_CHAIN_KEY = "World Chain"  # protocols chainTvls
TOP_N_PROTOCOLS = 15
TOP_N_POOLS = 15
TOP_N_STABLES = 15

# Not DeFi protocols: exchange wallets and bridges are listed for context but excluded from DeFi ranking/concentration.
NON_DEFI_CATEGORIES = {"CEX", "Bridge", "Canonical Bridge", "Chain"}
# Vault curators / capital allocators deposit into underlying lending markets, so they overlap.
OVERLAP_CATEGORIES = {"Risk Curators", "Onchain Capital Allocator"}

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


def _pct_change(cur: float | None, prev: float | None) -> float | None:
    if cur is None or not prev:
        return None
    return (cur / prev - 1.0) * 100.0


def _usd(x: float | None) -> str:
    if x is None:
        return "n/a"
    a = abs(x)
    if a >= 1e9:
        return f"${x / 1e9:.2f}B"
    if a >= 1e6:
        return f"${x / 1e6:.1f}M"
    if a >= 1e3:
        return f"${x / 1e3:.1f}k"
    return f"${x:.4g}" if a < 1 else f"${x:.2f}"


def _spct(x: float | None, n: int = 2) -> str:
    return "n/a" if x is None else f"{x:+.{n}f}%"


# ---------------------------------------------------------------- transport

async def _get_json(url: str) -> Any:
    r = await _http().get(url)
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------- loaders (slim parsed results are cached)

async def _load_chains() -> dict[str, Any]:
    rows = await _get_json(CHAINS_URL)
    rows = [c for c in rows if isinstance(c, dict) and _num(c.get("tvl")) is not None]
    rows.sort(key=lambda c: -float(c["tvl"]))
    total = sum(float(c["tvl"]) for c in rows if float(c["tvl"]) > 0)
    for i, c in enumerate(rows):
        if c.get("name") == CHAIN_KEY:
            tvl = float(c["tvl"])
            pos = sum(1 for x in rows if float(x["tvl"]) > 0)
            return {"worldchain_tvl_usd": tvl, "rank": i + 1, "chains_ranked": len(rows), "all_chains_tvl_usd": total,
                    "chains_with_positive_tvl": pos,
                    "rank_note": (None if tvl > 0 else f"World Chain TVL is $0 on DefiLlama; rank #{i + 1} is a tie among the "
                                  f"{len(rows) - pos} chains reporting $0 TVL (only {pos} chains report TVL > $0)."),
                    "share_of_all_defi_tvl_pct": tvl / total * 100 if total else None,
                    "chains_above": [{"chain": x["name"], "tvl_usd": float(x["tvl"])} for x in rows[max(0, i - 2):i]],
                    "chains_below": [{"chain": x["name"], "tvl_usd": float(x["tvl"])} for x in rows[i + 1:i + 3]],
                    "top5_chains": [{"rank": j + 1, "chain": x["name"], "tvl_usd": round(float(x["tvl"]), 2)}
                                    for j, x in enumerate(rows[:5])]}
    raise RuntimeError("World Chain not found in DefiLlama chains")


async def _load_protocols() -> dict[str, Any]:
    rows = await _get_json(PROTOCOLS_URL)
    if not isinstance(rows, list):
        raise RuntimeError("unexpected protocols payload")
    out = []
    listed = 0
    for p in rows:
        if not isinstance(p, dict):
            continue
        if PROTO_CHAIN_KEY in (p.get("chainTvls") or {}):
            listed += 1
        tvl = _num((p.get("chainTvls") or {}).get(PROTO_CHAIN_KEY))
        if tvl is None or tvl <= 0:
            continue
        out.append({"protocol": p.get("name"), "slug": p.get("slug"), "category": p.get("category"),
                    "parent_protocol": p.get("parentProtocol"), "worldchain_tvl_usd": tvl,
                    "tvl_change_1d_pct": _num(p.get("change_1d")), "tvl_change_7d_pct": _num(p.get("change_7d"))})
    if not listed and not out:
        raise RuntimeError("no World Chain key in DefiLlama protocols chainTvls")
    out.sort(key=lambda x: -x["worldchain_tvl_usd"])
    return {"protocols": out, "worldchain_protocols_listed": listed}


def _stable_val(obj: Any, peg: str, price: float | None) -> float | None:
    if not isinstance(obj, dict):
        return None
    v = _num(obj.get(peg))
    if v is None:
        v = _num(obj.get("peggedUSD"))
    if v is None:
        return None
    if peg != "peggedUSD":
        return v * price if price else None
    return v


async def _load_stables() -> dict[str, Any]:
    d = await _get_json(STABLES_URL)
    assets = d.get("peggedAssets") if isinstance(d, dict) else None
    if not isinstance(assets, list):
        raise RuntimeError("unexpected stablecoins payload")
    rows = []
    unpriced: list[dict[str, Any]] = []
    listed = 0
    for a in assets:
        bc = (a.get("chainCirculating") or {}).get(CHAIN_KEY)
        if not isinstance(bc, dict):
            continue
        listed += 1
        peg = a.get("pegType") or "peggedUSD"
        price = _num(a.get("price"))
        cur = _stable_val(bc.get("current"), peg, price)
        if cur is None or cur <= 0:
            native = _num((bc.get("current") or {}).get(peg)) if isinstance(bc.get("current"), dict) else None
            if cur is None and native is not None and native > 0:
                # Listed on World Chain but no USD price available (no DefiLlama price): keep as context, exclude from USD totals.
                unpriced.append({"symbol": a.get("symbol"), "name": a.get("name"), "peg_type": peg,
                                 "supply_native": round(native, 2), "native_unit": peg.replace("pegged", "").upper(),
                                 "price_usd": price,
                                 "note": "DefiLlama reports no USD price, so this asset is excluded from USD supply totals."})
            continue
        sym, nm = a.get("symbol"), a.get("name")
        rows.append({"symbol": sym, "name": nm, "peg_type": peg, "price_usd": price,
                     "supply_usd": cur, "supply_prev_day_usd": _stable_val(bc.get("circulatingPrevDay"), peg, price),
                     "supply_prev_week_usd": _stable_val(bc.get("circulatingPrevWeek"), peg, price),
                     "supply_prev_month_usd": _stable_val(bc.get("circulatingPrevMonth"), peg, price)})
    if not listed:
        raise RuntimeError("no World Chain key in DefiLlama stablecoins chainCirculating")
    rows.sort(key=lambda x: -x["supply_usd"])
    return {"stablecoins": rows, "worldchain_stablecoins_listed": listed, "unpriced": unpriced}


async def _load_yields() -> dict[str, Any]:
    d = await _get_json(YIELDS_URL)
    pools = d.get("data") if isinstance(d, dict) else None
    if not isinstance(pools, list):
        raise RuntimeError("unexpected yields payload")
    out = []
    listed = 0
    for q in pools:
        if not isinstance(q, dict) or q.get("chain") != CHAIN_KEY:
            continue
        listed += 1
        tvl = _num(q.get("tvlUsd"))
        if tvl is None or tvl <= 0:
            continue
        out.append({"project": q.get("project"), "symbol": q.get("symbol"), "pool": q.get("pool"),
                    "tvl_usd": tvl, "apy_pct": _num(q.get("apy")), "apy_base_pct": _num(q.get("apyBase")),
                    "apy_reward_pct": _num(q.get("apyReward")), "apy_mean_30d_pct": _num(q.get("apyMean30d")),
                    "stablecoin": bool(q.get("stablecoin")), "il_risk": q.get("ilRisk"),
                    "pool_meta": q.get("poolMeta")})
    # No World Chain pools listed would be valid empty data, not an upstream failure.
    return {"pools": out, "worldchain_pools_total": listed,
            "yields_chains_listed": len({q.get("chain") for q in pools if isinstance(q, dict)})}


async def _src(key: str, loader: Callable[[], Awaitable[Any]], ttl: float = TTL) -> tuple[str, Any, bool, str | None]:
    try:
        val, stale = await cached(key, loader, ttl)
        return key, val, stale, None
    except Exception as exc:  # noqa: BLE001
        msg = " ".join(str(exc).split())[:200] if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {str(exc)[:160]}"
        return key, None, False, f"{key}: {msg}"


LOADERS: dict[str, tuple[Callable[[], Awaitable[Any]], float]] = {
    "chains": (_load_chains, TTL), "protocols": (_load_protocols, TTL),
    "stablecoins": (_load_stables, TTL), "yields": (_load_yields, TTL),
}


async def _gather(keys: list[str]) -> dict[str, Any]:
    res = await asyncio.gather(*[_src(k, *LOADERS[k]) for k in keys])
    snap: dict[str, Any] = {"data": {}, "sources_ok": [], "upstream_errors": [], "stale_sources": []}
    for key, val, stale, err in res:
        if val is not None:
            snap["data"][key] = val
            snap["sources_ok"].append(key)
            if stale:
                snap["stale_sources"].append(key)
        if err:
            snap["upstream_errors"].append(err)
    return snap


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": _now(), "chain": CHAIN, "sources_ok": sorted(snap["sources_ok"]),
            "upstream_errors": snap["upstream_errors"],
            "stale_cache": bool(snap["stale_sources"]), "stale_sources": sorted(snap["stale_sources"])}


# ---------------------------------------------------------------- blocks

def _hhi_label(h: float | None) -> str | None:
    if h is None:
        return None
    return "unconcentrated" if h < 1500 else ("moderate" if h <= 2500 else "highly_concentrated")


def _protocols_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    pr = snap["data"].get("protocols")
    if not pr:
        return None
    allp = pr["protocols"]
    defi = [p for p in allp if p["category"] not in NON_DEFI_CATEGORIES]
    nondefi = [p for p in allp if p["category"] in NON_DEFI_CATEGORIES]
    total = sum(p["worldchain_tvl_usd"] for p in defi)
    rows = []
    for i, p in enumerate(defi[:TOP_N_PROTOCOLS]):
        rows.append({"rank": i + 1, "protocol": p["protocol"], "slug": p["slug"], "category": p["category"],
                     "parent_protocol": p["parent_protocol"], "worldchain_tvl_usd": round(p["worldchain_tvl_usd"], 2),
                     "share_of_worldchain_defi_pct": _r(p["worldchain_tvl_usd"] / total * 100 if total else None),
                     "tvl_change_1d_pct": _r(p["tvl_change_1d_pct"]), "tvl_change_7d_pct": _r(p["tvl_change_7d_pct"]),
                     "overlaps_underlying": p["category"] in OVERLAP_CATEGORIES})
    shares = [p["worldchain_tvl_usd"] / total * 100 for p in defi] if total else []
    hhi = sum(s * s for s in shares) if shares else None
    top3 = sum(shares[:3]) if shares else None

    def wavg(field: str) -> float | None:
        num = den = 0.0
        for p in defi[:50]:
            v = p[field]
            if v is not None:
                num += v * p["worldchain_tvl_usd"]
                den += p["worldchain_tvl_usd"]
        return num / den if den else None

    cats: dict[str, float] = {}
    for p in defi:
        cats[p["category"] or "Unknown"] = cats.get(p["category"] or "Unknown", 0.0) + p["worldchain_tvl_usd"]
    cat_rows = sorted(cats.items(), key=lambda kv: -kv[1])[:10]
    return {
        "worldchain_defi_protocols_count": len(defi),
        "worldchain_protocols_listed_by_defillama": pr.get("worldchain_protocols_listed"),
        "data_note": (None if defi else f"DefiLlama currently reports $0 World Chain TVL for all "
                      f"{pr.get('worldchain_protocols_listed')} protocols that list World Chain, so no World Chain DeFi protocols "
                      f"are ranked and concentration is undefined."),
        "sum_worldchain_defi_protocol_tvl_usd": round(total, 2),
        "top_protocols": rows,
        "concentration": {"hhi": _r(hhi, 1), "hhi_label": _hhi_label(hhi), "top3_share_pct": _r(top3),
                          "leader": defi[0]["protocol"] if defi else None,
                          "leader_share_pct": _r(shares[0]) if shares else None,
                          "basis": "share of summed World Chain TVL across DeFi protocols (excludes CEX/Bridge categories)"},
        "tvl_weighted_change_1d_pct": _r(wavg("tvl_change_1d_pct")),
        "tvl_weighted_change_7d_pct": _r(wavg("tvl_change_7d_pct")),
        "change_note": "DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a momentum proxy.",
        "category_breakdown": [{"category": c, "worldchain_tvl_usd": round(v, 2),
                                "share_pct": _r(v / total * 100 if total else None)} for c, v in cat_rows],
        "non_defi_context": [{"protocol": p["protocol"], "category": p["category"],
                              "worldchain_tvl_usd": round(p["worldchain_tvl_usd"], 2)} for p in nondefi[:5]],
    }


def _chain_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    c = snap["data"].get("chains")
    if not c:
        return None
    return {"worldchain_tvl_usd": round(c["worldchain_tvl_usd"], 2), "global_tvl_rank": c["rank"],
            "chains_ranked": c["chains_ranked"],
            "all_chains_tvl_usd": round(c["all_chains_tvl_usd"], 2),
            "share_of_all_defi_tvl_pct": _r(c["share_of_all_defi_tvl_pct"], 3),
            "chains_ranked_above": [{"chain": x["chain"], "tvl_usd": round(x["tvl_usd"], 2)} for x in c["chains_above"]],
            "chains_ranked_below": [{"chain": x["chain"], "tvl_usd": round(x["tvl_usd"], 2)} for x in c["chains_below"]],
            "top5_chains": c["top5_chains"],
            "chains_with_positive_tvl": c["chains_with_positive_tvl"],
            "rank_note": c["rank_note"],
            "chain_key_note": "DefiLlama chain key \"World Chain\"; verified live on DefiLlama /v2/chains, protocols and stablecoins (and yields /pools lists World Chain pools)."}


def _stables_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    s = snap["data"].get("stablecoins")
    if not s:
        return None
    rows = s["stablecoins"]
    total = sum(x["supply_usd"] for x in rows)
    prev_d = sum(x["supply_prev_day_usd"] or 0 for x in rows)
    prev_w = sum(x["supply_prev_week_usd"] or 0 for x in rows)
    prev_m = sum(x["supply_prev_month_usd"] or 0 for x in rows)
    usd_total = sum(x["supply_usd"] for x in rows if x["peg_type"] == "peggedUSD")

    def row(x: dict[str, Any]) -> dict[str, Any]:
        return {"symbol": x["symbol"], "name": x["name"], "peg_type": x["peg_type"], "price_usd": x["price_usd"],
                "supply_usd": round(x["supply_usd"], 2), "share_pct": _r(x["supply_usd"] / total * 100 if total else None),
                "change_1d_pct": _r(_pct_change(x["supply_usd"], x["supply_prev_day_usd"])),
                "change_7d_pct": _r(_pct_change(x["supply_usd"], x["supply_prev_week_usd"])),
                "change_30d_pct": _r(_pct_change(x["supply_usd"], x["supply_prev_month_usd"]))}

    by_sym: dict[str, dict[str, Any]] = {}
    for x in rows:
        by_sym.setdefault((x["symbol"] or "").upper(), x)
    featured = {}
    for sym in ("USDSC", "USDC", "USDT", "USDT0", "USDG", "USDE", "PYUSD", "GHO", "DAI", "FRAX", "USDC.E", "FRXUSD", "RLUSD"):
        x = by_sym.get(sym)
        if x:
            featured[sym] = row(x)
    usdc_usd = sum((by_sym.get(k) or {}).get("supply_usd") or 0.0 for k in ("USDC", "USDC.E"))
    usdt_usd = sum((by_sym.get(k) or {}).get("supply_usd") or 0.0 for k in ("USDT", "USDT0"))
    usdb_usd = sum((by_sym.get(k) or {}).get("supply_usd") or 0.0 for k in ("USDB",))
    usde_usd = sum((by_sym.get(k) or {}).get("supply_usd") or 0.0 for k in ("USDE",))
    fdusd_usd = sum((by_sym.get(k) or {}).get("supply_usd") or 0.0 for k in ("FDUSD",))
    frxusd_usd = sum((by_sym.get(k) or {}).get("supply_usd") or 0.0 for k in ("FRXUSD",))
    dai_usd = sum((by_sym.get(k) or {}).get("supply_usd") or 0.0 for k in ("DAI",))
    native = {k: sum((by_sym.get(x) or {}).get("supply_usd") or 0.0 for x in v)
              for k, v in (("frax", ("FRAX",)), ("usdg", ("USDG",)), ("pyusd", ("PYUSD",)), ("usdsc", ("USDSC",)))}
    return {
        "total_worldchain_stablecoin_supply_usd": round(total, 2),
        "total_change_1d_pct": _r(_pct_change(total, prev_d)),
        "total_change_7d_pct": _r(_pct_change(total, prev_w)),
        "total_change_30d_pct": _r(_pct_change(total, prev_m)),
        "net_flow_1d_usd": round(total - prev_d, 2) if prev_d else None,
        "net_flow_7d_usd": round(total - prev_w, 2) if prev_w else None,
        "net_flow_30d_usd": round(total - prev_m, 2) if prev_m else None,
        "usd_pegged_supply_usd": round(usd_total, 2),
        "stablecoins_tracked": len(rows),
        "usde_dominance_pct": _r(usde_usd / total * 100 if total else None),
        "usdc_dominance_pct": _r(usdc_usd / total * 100 if total else None),
        "usdt_dominance_pct": _r(usdt_usd / total * 100 if total else None),
        "dai_dominance_pct": _r(dai_usd / total * 100 if total else None),
        **{f"{k}_dominance_pct": _r(v / total * 100 if total else None) for k, v in native.items()},
        "dominance_note": "Shares of total World Chain stablecoin supply (USD value, incl. any non-USD pegs). USDC includes "
                          "USDC.e (bridged) if listed separately; USDT includes USDT0 if listed separately.",
        "worldchain_stablecoins_listed_by_defillama": s.get("worldchain_stablecoins_listed"),
        "featured": featured,
        "unpriced_stablecoins": s.get("unpriced") or [],
        "no_price_stablecoins": [{"symbol": x["symbol"], "supply_usd_at_peg": round(x["supply_usd"], 2),
                                  "share_pct": _r(x["supply_usd"] / total * 100 if total else None)}
                                 for x in rows if x["price_usd"] is None],
        "depegged_stablecoins": [{"symbol": x["symbol"], "price_usd": x["price_usd"], "supply_usd_at_peg": round(x["supply_usd"], 2)}
                                 for x in rows if x["price_usd"] is not None and x["peg_type"] == "peggedUSD" and x["price_usd"] < 0.9],
        "priced_stablecoin_supply_usd": round(sum(x["supply_usd"] for x in rows if x["price_usd"] is not None), 2),
        "data_quality_note": "DefiLlama reports World Chain circulating supply at peg value. Assets with price_usd null (if any) and deeply depegged assets (price < $0.90) are still counted at peg value in "
                             "total_worldchain_stablecoin_supply_usd; priced_stablecoin_supply_usd excludes assets with no price.",
        "top_stablecoins": [row(x) for x in rows[:TOP_N_STABLES]],
        "valuation_note": "Non-USD pegs converted to USD with DefiLlama stablecoin prices.",
    }


def _yields_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    y = snap["data"].get("yields")
    if not y:
        return None
    all_pools = y["pools"]
    pools = [q for q in all_pools if q["tvl_usd"] >= MIN_POOL_TVL]

    def row(q: dict[str, Any]) -> dict[str, Any]:
        return {"project": q["project"], "symbol": q["symbol"], "pool_meta": q["pool_meta"], "pool_id": q["pool"],
                "tvl_usd": round(q["tvl_usd"], 2), "apy_pct": _r(q["apy_pct"], 3), "apy_base_pct": _r(q["apy_base_pct"], 3),
                "apy_reward_pct": _r(q["apy_reward_pct"], 3), "apy_mean_30d_pct": _r(q["apy_mean_30d_pct"], 3),
                "stablecoin": q["stablecoin"], "il_risk": q["il_risk"]}

    by_tvl = sorted(pools, key=lambda q: -q["tvl_usd"])
    stable = [q for q in pools if q["stablecoin"] and q["apy_pct"] is not None and 0 < q["apy_pct"] < 100]
    stable_by_apy = sorted(stable, key=lambda q: -q["apy_pct"])
    projects: dict[str, dict[str, Any]] = {}
    for q in pools:
        pr = projects.setdefault(q["project"], {"project": q["project"], "pools": 0, "tvl_usd": 0.0,
                                                 "best_stable_apy_pct": None})
        pr["pools"] += 1
        pr["tvl_usd"] += q["tvl_usd"]
        if q["stablecoin"] and q["apy_pct"] is not None and 0 < q["apy_pct"] < 100:
            pr["best_stable_apy_pct"] = max(pr["best_stable_apy_pct"] or 0.0, q["apy_pct"])
    proj_rows = sorted(projects.values(), key=lambda p: -p["tvl_usd"])[:10]
    w_num = sum(q["apy_pct"] * q["tvl_usd"] for q in stable)
    w_den = sum(q["tvl_usd"] for q in stable)
    return {
        "min_pool_tvl_usd": MIN_POOL_TVL,
        "worldchain_pools_total": y["worldchain_pools_total"],
        "worldchain_pools_above_min_tvl": len(pools),
        "worldchain_pools_below_min_tvl": len(all_pools) - len(pools),
        "data_note": (None if all_pools else "DefiLlama yields currently lists no World Chain pools (chain 'World Chain' is absent "
                      f"from /pools, which covers {y.get('yields_chains_listed')} chains), so pool rankings and the "
                      "TVL-weighted stablecoin APY are empty."),
        "below_min_tvl_note": ((f"None of the {len(all_pools)} World Chain pools listed by DefiLlama currently has TVL >= $1M, so "
                                "top_pools_by_tvl / top_stablecoin_pools_by_apy / projects are empty; see "
                                "largest_worldchain_pools_any_tvl.") if all_pools and not pools else None),
        "largest_worldchain_pools_any_tvl": [row(q) for q in sorted(all_pools, key=lambda q: -q["tvl_usd"])[:10]],
        "min_tvl_note": "top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= $1M; "
                        "largest_worldchain_pools_any_tvl lists the biggest World Chain pools regardless of size.",
        "top_pools_by_tvl": [row(q) for q in by_tvl[:TOP_N_POOLS]],
        "top_stablecoin_pools_by_apy": [row(q) for q in stable_by_apy[:10]],
        "tvl_weighted_stablecoin_apy_pct": _r(w_num / w_den, 3) if w_den else None,
        "best_stablecoin_pool": row(stable_by_apy[0]) if stable_by_apy else None,
        "projects": [{"project": p["project"], "pools_above_min_tvl": p["pools"], "tvl_usd": round(p["tvl_usd"], 2),
                      "best_stable_apy_pct": _r(p["best_stable_apy_pct"], 3)} for p in proj_rows],
    }


# ---------------------------------------------------------------- handlers

async def worldchain_tvl_protocols() -> dict[str, Any]:
    snap = await _gather(["chains", "protocols"])
    chain = _chain_block(snap)
    protos = _protocols_block(snap)
    if chain is None and protos is None:
        raise RuntimeError("World Chain chain TVL and protocol data unavailable: " + "; ".join(snap["upstream_errors"]))
    out = _meta(snap)
    out["worldchain_chain"] = chain
    out["worldchain_defi"] = protos
    parts = []
    if chain:
        parts.append(f"World Chain chain TVL is {_usd(chain['worldchain_tvl_usd'])}, rank #{chain['global_tvl_rank']} of "
                     f"{chain['chains_ranked']} chains ({chain['share_of_all_defi_tvl_pct']}% of all-chain DeFi TVL).")
    if protos and not protos["top_protocols"] and protos.get("data_note"):
        parts.append(protos["data_note"])
    if protos and protos["top_protocols"]:
        t = protos["top_protocols"]
        c = protos["concentration"]
        parts.append("Top World Chain DeFi protocols: " + ", ".join(f"{p['protocol']} {_usd(p['worldchain_tvl_usd'])}" for p in t[:3])
                     + f". Top-3 share {c['top3_share_pct']}%, HHI {c['hhi']} ({c['hhi_label']}); TVL-weighted protocol "
                     f"change {_spct(protos['tvl_weighted_change_1d_pct'])} 1d / {_spct(protos['tvl_weighted_change_7d_pct'])} 7d.")
    out["summary"] = " ".join(parts)
    return out


async def worldchain_yields_stablecoins() -> dict[str, Any]:
    snap = await _gather(["stablecoins", "yields"])
    st = _stables_block(snap)
    yl = _yields_block(snap)
    if st is None and yl is None:
        raise RuntimeError("World Chain stablecoin and yield data unavailable: " + "; ".join(snap["upstream_errors"]))
    out = _meta(snap)
    out["worldchain_stablecoins"] = st
    out["worldchain_yields"] = yl
    parts = []
    if st:
        f = st["featured"]
        parts.append(f"World Chain stablecoin supply {_usd(st['total_worldchain_stablecoin_supply_usd'])} "
                     f"({_spct(st['total_change_1d_pct'])} 1d, {_spct(st['total_change_7d_pct'])} 7d, "
                     f"{_spct(st['total_change_30d_pct'])} 30d; 7d net flow {_usd(st['net_flow_7d_usd'])}); USDC dominance "
                      f"{st['usdc_dominance_pct']}%, USDT dominance {st['usdt_dominance_pct']}%, DAI dominance "
                      f"{st['dai_dominance_pct']}%, FRAX dominance {st['frax_dominance_pct']}%.")
        parts.append("Featured: " + ", ".join(
            f"{k} {_usd(v.get('supply_usd'))}" for k, v in f.items()) + ".")
    if yl and yl.get("data_note"):
        parts.append(yl["data_note"])
    elif yl:
        b = yl["best_stablecoin_pool"]
        parts.append(f"{yl['worldchain_pools_above_min_tvl']} World Chain pools with TVL >= $1M; TVL-weighted stablecoin APY "
                     + (f"{yl['tvl_weighted_stablecoin_apy_pct']}%" if yl['tvl_weighted_stablecoin_apy_pct'] is not None else "n/a")
                     + (f"; best stablecoin pool {b['project']} {b['symbol']} at {b['apy_pct']}% APY ({_usd(b['tvl_usd'])})." if b else "."))
        if yl.get("below_min_tvl_note"):
            lg = yl["largest_worldchain_pools_any_tvl"]
            parts.append(yl["below_min_tvl_note"] + (f" Largest: {lg[0]['project']} {lg[0]['symbol']} "
                         f"{_usd(lg[0]['tvl_usd'])} TVL, {lg[0]['apy_pct']}% APY." if lg else ""))
    if st and st.get("unpriced_stablecoins"):
        parts.append("Unpriced (excluded from USD totals): " + ", ".join(
            f"{u['symbol']} {u['supply_native']:,.0f} {u['native_unit']}" for u in st["unpriced_stablecoins"]) + ".")
    out["summary"] = " ".join(parts)
    return out


def _inflow_label(d1: float | None, d7: float | None) -> str:
    v = d7 if d7 is not None else d1
    if v is None:
        return "unknown"
    return "inflows" if v > 1.0 else ("outflows" if v < -1.0 else "neutral")


async def worldchain_ecosystem_brief() -> dict[str, Any]:
    snap = await _gather(["chains", "protocols", "stablecoins", "yields"])
    chain = _chain_block(snap)
    protos = _protocols_block(snap)
    st = _stables_block(snap)
    yl = _yields_block(snap)
    if not any((chain, protos, st, yl)):
        raise RuntimeError("all World Chain ecosystem sources unavailable: " + "; ".join(snap["upstream_errors"]))
    out = _meta(snap)

    inflow = _inflow_label(st["total_change_1d_pct"] if st else None, st["total_change_7d_pct"] if st else None)
    out["capital_flows"] = None if not st else {
        "signal": inflow, "stablecoin_supply_usd": st["total_worldchain_stablecoin_supply_usd"],
        "stablecoin_change_1d_pct": st["total_change_1d_pct"], "stablecoin_change_7d_pct": st["total_change_7d_pct"],
        "stablecoin_change_30d_pct": st["total_change_30d_pct"],
        "net_flow_7d_usd": st["net_flow_7d_usd"],
        "protocol_tvl_weighted_change_7d_pct": protos["tvl_weighted_change_7d_pct"] if protos else None,
        "rule": "inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral"}
    out["worldchain_chain"] = chain
    out["top_protocols"] = None if not protos else {
        "leader": protos["concentration"]["leader"], "leader_share_pct": protos["concentration"]["leader_share_pct"],
        "top3_share_pct": protos["concentration"]["top3_share_pct"], "hhi": protos["concentration"]["hhi"],
        "hhi_label": protos["concentration"]["hhi_label"],
        "top5": [{k: p[k] for k in ("protocol", "category", "worldchain_tvl_usd", "share_of_worldchain_defi_pct",
                                    "tvl_change_1d_pct", "tvl_change_7d_pct")}
                 for p in protos["top_protocols"][:5]]}
    out["stablecoins"] = None if not st else {k: st[k] for k in (
        "total_worldchain_stablecoin_supply_usd", "total_change_1d_pct", "total_change_7d_pct", "total_change_30d_pct",
        "net_flow_7d_usd", "usdsc_dominance_pct", "usdc_dominance_pct", "usdt_dominance_pct", "dai_dominance_pct", "frax_dominance_pct")}
    if st:
        out["stablecoins"]["featured"] = {k: v.get("supply_usd") for k, v in st["featured"].items()}
        out["stablecoins"]["unpriced_stablecoins"] = st["unpriced_stablecoins"]
    out["top_yields"] = None if not yl else {
        "tvl_weighted_stablecoin_apy_pct": yl["tvl_weighted_stablecoin_apy_pct"],
        "best_stablecoin_pool": yl["best_stablecoin_pool"],
        "top_stablecoin_pools_by_apy": yl["top_stablecoin_pools_by_apy"][:5],
        "top_pools_by_tvl": yl["top_pools_by_tvl"][:5],
        "largest_worldchain_pools_any_tvl": yl["largest_worldchain_pools_any_tvl"][:5]}

    s: list[str] = []
    if chain:
        s.append(f"World Chain holds {_usd(chain['worldchain_tvl_usd'])} TVL, #{chain['global_tvl_rank']} among "
                 f"{chain['chains_ranked']} chains ({chain['share_of_all_defi_tvl_pct']}% of all DeFi TVL).")
    if st:
        s.append(f"World Chain stablecoin supply is {_usd(st['total_worldchain_stablecoin_supply_usd'])} "
                 f"({_spct(st['total_change_1d_pct'])} 1d, {_spct(st['total_change_7d_pct'])} 7d), signalling {inflow}; "
                  f"USDC dominance "
                  f"{st['usdc_dominance_pct']}%, USDT dominance {st['usdt_dominance_pct']}%.")
    if protos and not protos["top_protocols"] and protos.get("data_note"):
        s.append(protos["data_note"])
    if protos and protos["top_protocols"]:
        c = protos["concentration"]
        s.append(f"{c['leader']} leads World Chain DeFi with {c['leader_share_pct']}% share (top-3 {c['top3_share_pct']}%, "
                 f"HHI {c['hhi']}, {c['hhi_label']}).")
    if yl and yl.get("data_note"):
        s.append(yl["data_note"])
    elif yl:
        b = yl["best_stablecoin_pool"]
        w = yl["tvl_weighted_stablecoin_apy_pct"]
        if w is None:
            s.append("No World Chain stablecoin pools with TVL >= $1M and positive APY are currently listed.")
        else:
            s.append(f"TVL-weighted World Chain stablecoin APY is {w}%"
                     + (f", with {b['project']} {b['symbol']} best at {b['apy_pct']}% ({_usd(b['tvl_usd'])} TVL)." if b else "."))
    s.append("Informational only; not financial advice.")
    out["agent_brief"] = " ".join(s)
    return out
