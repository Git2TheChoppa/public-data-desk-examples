"""DeFi lending rates, utilization & liquidation-risk analytics for defi-lending-liq-intel.

All upstream sources are public and unauthenticated:
- Primary: DeFiLlama yields borrow dataset  https://yields.llama.fi/poolsBorrow
  (free/public; supply + borrow APYs, total supplied/borrowed USD, LTV for ~2,000 lending pools)
- Fallback: Morpho Blue public GraphQL API  https://blue-api.morpho.org/graphql  (Morpho markets only)
- Fallback: https://yields.llama.fi/pools (supply-side only; borrow metrics reported as unavailable)
"""

from __future__ import annotations

import asyncio
import math
import statistics
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "defi-lending-liq-intel/1.0 (+x402)", "Accept": "application/json"}

LLAMA_BORROW = "https://yields.llama.fi/poolsBorrow"
MORPHO_GQL_URL = "https://blue-api.morpho.org/graphql"
LLAMA_POOLS = "https://yields.llama.fi/pools"

DATA_TTL = 300.0
ELEVATED_UTIL = 80.0
KINK_UTIL = 90.0
CRITICAL_UTIL = 95.0

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}


async def cached(key: str, loader: Callable[[], Awaitable[Any]], ttl: float) -> tuple[Any, bool, bool]:
    """Returns (value, from_cache, stale). On loader failure a stale cached value is served if present."""
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1], True, False
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1], True, False
        try:
            val = await loader()
        except Exception:
            if hit:
                return hit[1], True, True
            raise
        _cache[key] = (time.monotonic(), val)
        return val, False, False


def _f(x: Any) -> float | None:
    try:
        if x is None or x == "" or isinstance(x, bool):
            return None
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _rnd(x: float | None, n: int = 4) -> float | None:
    return None if x is None else round(x, n)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _usd(x: float | None) -> str:
    if x is None:
        return "n/a"
    a = abs(x)
    if a >= 1e9:
        return f"${x / 1e9:.2f}B"
    if a >= 1e6:
        return f"${x / 1e6:.2f}M"
    if a >= 1e3:
        return f"${x / 1e3:.1f}K"
    return f"${x:.2f}"


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2f}%"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=8.0), headers=UA, follow_redirects=True)


async def _get(c: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None, retries: int = 2) -> httpx.Response:
    last: Exception | None = None
    for i in range(retries + 1):
        try:
            r = await c.get(url, params=params)
            if r.status_code == 429 or r.status_code >= 500:
                last = RuntimeError(f"HTTP {r.status_code} from {url}")
                await asyncio.sleep(min(5.0, 0.8 * (2 ** i)))
                continue
            r.raise_for_status()
            return r
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            last = exc
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                break
            await asyncio.sleep(min(5.0, 0.8 * (2 ** i)))
    raise RuntimeError(str(last) if last else f"request failed: {url}")


# ------------------------------------------------------------------ normalization

def _norm(x: str | None) -> str:
    return (x or "").strip().lower().replace("_", "-").replace(" ", "-")


CHAIN_ALIASES = {
    "eth": "ethereum", "mainnet": "ethereum", "arb": "arbitrum", "arbitrum-one": "arbitrum",
    "op": "op-mainnet", "optimism": "op-mainnet", "bnb": "bsc", "binance": "bsc", "matic": "polygon",
    "avax": "avalanche", "sol": "solana", "hyperliquid": "hyperliquid-l1",
}
PROTOCOL_ALIASES = {
    "aave": "aave-v3", "compound": "compound-v3", "morpho": "morpho-blue", "kamino": "kamino-lend",
    "euler": "euler-v2", "fluid": "fluid-lending", "venus": "venus-core-pool", "spark": "sparklend",
}


def _chain_match(pool_chain: str, want: str | None) -> bool:
    if not want:
        return True
    w = _norm(want)
    w = CHAIN_ALIASES.get(w, w)
    return _norm(pool_chain) == w


def _proto_match(pool_proto: str, want: str | None) -> bool:
    if not want:
        return True
    w = _norm(want)
    p = _norm(pool_proto)
    if p == w or p == PROTOCOL_ALIASES.get(w):
        return True
    return len(w) >= 3 and p.startswith(w + "-")


def _symbol_match(pool_symbol: str, want: str | None) -> bool:
    if not want:
        return True
    return _norm(pool_symbol) == _norm(want)


def _util_zone(u: float | None) -> str | None:
    if u is None:
        return None
    if u >= CRITICAL_UTIL:
        return "critical"
    if u >= KINK_UTIL:
        return "kink"
    if u >= ELEVATED_UTIL:
        return "elevated"
    if u >= 50:
        return "normal"
    return "low"


def _compact_llama(p: dict[str, Any], borrow_source: bool) -> dict[str, Any] | None:
    if borrow_source and not p.get("borrowable"):
        return None
    sup = _f(p.get("totalSupplyUsd"))
    bor = _f(p.get("totalBorrowUsd")) if borrow_source else None
    tvl = _f(p.get("tvlUsd"))
    util = None
    if sup and sup > 0 and bor is not None:
        util = 100.0 * bor / sup
    supply_apy = _f(p.get("apy"))
    supply_base = _f(p.get("apyBase"))
    supply_rew = _f(p.get("apyReward"))
    borrow_base = _f(p.get("apyBaseBorrow")) if borrow_source else None
    borrow_rew = _f(p.get("apyRewardBorrow")) if borrow_source else None
    borrow_net = None if borrow_base is None else borrow_base - (borrow_rew or 0.0)
    spread = None if borrow_net is None or supply_apy is None else borrow_net - supply_apy
    avail = None
    if sup is not None and bor is not None:
        avail = max(0.0, sup - bor)
    elif tvl is not None:
        avail = tvl
    size = sup if sup and sup > 0 else (tvl or 0.0)
    return {
        "pool_id": p.get("pool"),
        "protocol": p.get("project"),
        "chain": p.get("chain"),
        "symbol": p.get("symbol"),
        "pool_meta": p.get("poolMeta"),
        "stablecoin": bool(p.get("stablecoin")),
        "size_usd": size,
        "tvl_usd": tvl,
        "total_supplied_usd": sup,
        "total_borrowed_usd": bor,
        "available_liquidity_usd": avail,
        "utilization_pct": util,
        "supply_apy": supply_apy,
        "supply_apy_base": supply_base,
        "supply_apy_reward": supply_rew,
        "borrow_apy": borrow_base,
        "borrow_apy_reward": borrow_rew,
        "borrow_apy_net": borrow_net,
        "net_spread_apy": spread,
        "ltv": _f(p.get("ltv")) if borrow_source else None,
        "supply_apy_change_1d": _f(p.get("apyPct1D")),
        "supply_apy_change_7d": _f(p.get("apyPct7D")),
        "outlier": bool(p.get("outlier")),
    }


async def _load_llama_borrow() -> list[dict[str, Any]]:
    async with _client() as c:
        d = (await _get(c, LLAMA_BORROW)).json()
    rows = d.get("data") if isinstance(d, dict) else None
    if not rows:
        raise RuntimeError("poolsBorrow returned no data")
    out = [r for r in (_compact_llama(p, True) for p in rows) if r]
    if not out:
        raise RuntimeError("poolsBorrow returned no borrowable pools")
    return out


MORPHO_GQL = """query($first:Int!, $skip:Int!) { markets(first:$first, skip:$skip, orderBy: SupplyAssetsUsd, orderDirection: Desc) {
  items { marketId lltv loanAsset { symbol } collateralAsset { symbol } morphoBlue { chain { network } }
          state { supplyApy borrowApy netSupplyApy netBorrowApy utilization supplyAssetsUsd borrowAssetsUsd } } } }"""


async def _load_morpho() -> list[dict[str, Any]]:
    """Fallback: Morpho Blue public GraphQL API (Morpho markets only)."""
    out: list[dict[str, Any]] = []
    async with _client() as c:
        skip = 0
        for _ in range(10):
            resp = await c.post("https://blue-api.morpho.org/graphql",
                                json={"query": MORPHO_GQL, "variables": {"first": 1000, "skip": skip}})
            resp.raise_for_status()
            items = (((resp.json().get("data") or {}).get("markets") or {}).get("items")) or []
            for m in items:
                s = m.get("state") or {}
                sup, bor = _f(s.get("supplyAssetsUsd")), _f(s.get("borrowAssetsUsd"))
                sa = _f(s.get("netSupplyApy"))
                sa = _f(s.get("supplyApy")) if sa is None else sa
                ba = _f(s.get("netBorrowApy"))
                ba = _f(s.get("borrowApy")) if ba is None else ba
                sa = None if sa is None else sa * 100
                ba = None if ba is None else ba * 100
                util = 100.0 * bor / sup if sup and bor is not None else None
                lltv = _f(m.get("lltv"))
                loan = (m.get("loanAsset") or {}).get("symbol")
                coll = (m.get("collateralAsset") or {}).get("symbol")
                chain = ((m.get("morphoBlue") or {}).get("chain") or {}).get("network")
                out.append({
                    "pool_id": m.get("marketId"), "protocol": "morpho-blue", "chain": chain,
                    "symbol": loan, "pool_meta": f"collateral {coll}" if coll else None, "stablecoin": False,
                    "size_usd": sup or 0.0, "tvl_usd": sup, "total_supplied_usd": sup, "total_borrowed_usd": bor,
                    "available_liquidity_usd": None if sup is None or bor is None else max(0.0, sup - bor),
                    "utilization_pct": util, "supply_apy": sa, "supply_apy_base": sa, "supply_apy_reward": None,
                    "borrow_apy": ba, "borrow_apy_reward": None, "borrow_apy_net": ba,
                    "net_spread_apy": None if sa is None or ba is None else ba - sa,
                    "ltv": None if lltv is None else lltv / 1e18, "supply_apy_change_1d": None, "supply_apy_change_7d": None,
                    "outlier": False,
                })
            if len(items) < 1000:
                break
            skip += len(items)
    if not out:
        raise RuntimeError("Morpho API returned no markets")
    return out


_LENDING_HINTS = ("lend", "aave", "compound", "morpho", "spark", "venus", "euler", "fluid", "kamino", "exactly",
                  "frax", "dolomite", "benqi", "save", "navi", "suilend", "justlend", "radiant", "silo", "curvance")


def _is_lending_project(project: str | None) -> bool:
    p = (project or "").lower()
    return any(h in p for h in _LENDING_HINTS)


async def _load_llama_pools() -> list[dict[str, Any]]:
    async with _client() as c:
        d = (await _get(c, LLAMA_POOLS)).json()
    rows = d.get("data") if isinstance(d, dict) else None
    if not rows:
        raise RuntimeError("pools returned no data")
    out = []
    for p in rows:
        tvl = _f(p.get("tvlUsd"))
        if tvl is None or tvl < 100_000 or p.get("exposure") != "single" or not _is_lending_project(p.get("project")):
            continue
        r = _compact_llama(p, False)
        if r:
            out.append(r)
    return out


async def _load_all() -> dict[str, Any]:
    errors: list[str] = []
    try:
        return {"pools": await _load_llama_borrow(), "source": "defillama:yields.llama.fi/poolsBorrow",
                "borrow_metrics": True, "errors": errors}
    except Exception as exc:  # noqa: BLE001
        errors.append(f"poolsBorrow: {exc}"[:300])
    try:
        return {"pools": await _load_morpho(), "source": "morpho:blue-api.morpho.org/graphql (fallback, Morpho Blue only)",
                "borrow_metrics": True, "errors": errors}
    except Exception as exc:  # noqa: BLE001
        errors.append(f"morpho: {exc}"[:300])
    try:
        return {"pools": await _load_llama_pools(), "source": "defillama:yields.llama.fi/pools (fallback, supply-side only)",
                "borrow_metrics": False, "errors": errors}
    except Exception as exc:  # noqa: BLE001
        errors.append(f"pools: {exc}"[:300])
    raise RuntimeError("all lending data sources failed: " + "; ".join(errors))


async def _data() -> tuple[dict[str, Any], bool]:
    val, _, stale = await cached("lending", _load_all, DATA_TTL)
    return val, stale


# ------------------------------------------------------------------ helpers

def _row(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "protocol": p["protocol"], "chain": p["chain"], "symbol": p["symbol"], "pool_meta": p["pool_meta"],
        "stablecoin": p["stablecoin"],
        "supply_apy": _rnd(p["supply_apy"], 3), "supply_apy_base": _rnd(p["supply_apy_base"], 3),
        "supply_apy_reward": _rnd(p["supply_apy_reward"], 3),
        "borrow_apy": _rnd(p["borrow_apy"], 3), "borrow_apy_reward": _rnd(p["borrow_apy_reward"], 3),
        "borrow_apy_net": _rnd(p["borrow_apy_net"], 3), "net_spread_apy": _rnd(p["net_spread_apy"], 3),
        "tvl_usd": _rnd(p["tvl_usd"], 2), "total_supplied_usd": _rnd(p["total_supplied_usd"], 2),
        "total_borrowed_usd": _rnd(p["total_borrowed_usd"], 2),
        "available_liquidity_usd": _rnd(p["available_liquidity_usd"], 2),
        "utilization_pct": _rnd(p["utilization_pct"], 2), "utilization_zone": _util_zone(p["utilization_pct"]),
        "ltv": _rnd(p["ltv"], 4),
        "supply_apy_change_1d": _rnd(p["supply_apy_change_1d"], 3),
        "supply_apy_change_7d": _rnd(p["supply_apy_change_7d"], 3),
        "pool_id": p["pool_id"],
    }


def _clean(pools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop obvious data errors: borrowed > 1.2x supplied, or APYs outside [-5, 1000]%."""
    out = []
    for p in pools:
        u = p["utilization_pct"]
        if u is not None and u > 120:
            continue
        if any(v is not None and (v > 1000 or v < -5) for v in (p["supply_apy"], p["borrow_apy"])):
            continue
        if p["size_usd"] <= 0:
            continue
        out.append(p)
    return out


def _scope(pools: list[dict[str, Any]], chain: str | None, protocol: str | None, symbol: str | None = None) -> list[dict[str, Any]]:
    sel = [p for p in pools if _chain_match(p["chain"], chain) and _proto_match(p["protocol"], protocol)
           and _symbol_match(p["symbol"], symbol)]
    if not sel and (chain or protocol or symbol):
        raise LookupError(f"no lending pools match chain={chain!r} protocol={protocol!r} symbol={symbol!r}")
    return sel


def _wavg(pairs: list[tuple[float | None, float]]) -> float | None:
    num = den = 0.0
    for v, w in pairs:
        if v is None or w <= 0:
            continue
        num += v * w
        den += w
    return num / den if den > 0 else None


def _meta(d: dict[str, Any], stale: bool) -> dict[str, Any]:
    errs = list(d["errors"])
    if stale:
        errs.append("serving stale cache: upstream refresh failed")
    return {"source": d["source"], "borrow_metrics_available": d["borrow_metrics"], "upstream_errors": errs}


def _clamp_limit(limit: int) -> int:
    return max(1, min(100, int(limit)))


def _median_borrow(base: list[dict[str, Any]]) -> float | None:
    st = [p["borrow_apy_net"] for p in base if p["borrow_apy_net"] is not None and p["stablecoin"]]
    if st:
        return statistics.median(st)
    al = [p["borrow_apy_net"] for p in base if p["borrow_apy_net"] is not None]
    return statistics.median(al) if al else None


# ------------------------------------------------------------------ routes

async def lending_rates_top(chain: str | None = None, protocol: str | None = None, symbol: str | None = None,
                            min_tvl_usd: float = 1_000_000, limit: int = 25) -> dict[str, Any]:
    d, stale = await _data()
    limit = _clamp_limit(limit)
    pools = _scope(_clean(d["pools"]), chain, protocol, symbol)
    sel = [p for p in pools if p["size_usd"] >= max(0.0, float(min_tvl_usd))]
    with_sup = [p for p in sel if p["supply_apy"] is not None]
    with_bor = [p for p in sel if p["borrow_apy_net"] is not None]
    with_spread = [p for p in sel if p["net_spread_apy"] is not None]
    stables = [p for p in with_bor if p["stablecoin"]]

    def ranked(rows: list[dict[str, Any]], key: Callable[[dict[str, Any]], float], reverse: bool = True) -> list[dict[str, Any]]:
        out = []
        for i, p in enumerate(sorted(rows, key=key, reverse=reverse)[:limit], 1):
            r = _row(p)
            r["rank"] = i
            out.append(r)
        return out

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for p in sel:
        groups.setdefault((p["protocol"], p["chain"]), []).append(p)
    by_pc = []
    for (pr, ch), rows in groups.items():
        s = sum(p["total_supplied_usd"] or 0 for p in rows)
        b = sum(p["total_borrowed_usd"] or 0 for p in rows)
        by_pc.append({
            "protocol": pr, "chain": ch, "pools": len(rows),
            "total_supplied_usd": _rnd(s, 2), "total_borrowed_usd": _rnd(b, 2),
            "utilization_pct": _rnd(100 * b / s, 2) if s > 0 else None,
            "supply_weighted_supply_apy": _rnd(_wavg([(p["supply_apy"], p["total_supplied_usd"] or p["size_usd"]) for p in rows]), 3),
            "borrow_weighted_borrow_apy": _rnd(_wavg([(p["borrow_apy_net"], p["total_borrowed_usd"] or 0) for p in rows]), 3),
        })
    by_pc.sort(key=lambda x: -(x["total_supplied_usd"] or 0))

    tot_sup = sum(p["total_supplied_usd"] or 0 for p in sel)
    tot_bor = sum(p["total_borrowed_usd"] or 0 for p in sel)
    return {
        "as_of": _now_iso(),
        "filters": {"chain": chain, "protocol": protocol, "symbol": symbol, "min_tvl_usd": min_tvl_usd, "limit": limit},
        "coverage": {"pools_in_dataset": len(d["pools"]), "pools_matching_filters": len(pools), "pools_above_min_tvl": len(sel),
                     "pools_with_borrow_rate": len(with_bor), **_meta(d, stale)},
        "market_summary": {
            "total_supplied_usd": _rnd(tot_sup, 2), "total_borrowed_usd": _rnd(tot_bor, 2),
            "aggregate_utilization_pct": _rnd(100 * tot_bor / tot_sup, 2) if tot_sup > 0 else None,
            "supply_weighted_supply_apy": _rnd(_wavg([(p["supply_apy"], p["total_supplied_usd"] or p["size_usd"]) for p in sel]), 3),
            "borrow_weighted_borrow_apy": _rnd(_wavg([(p["borrow_apy_net"], p["total_borrowed_usd"] or 0) for p in sel]), 3),
            "median_stablecoin_borrow_apy": _rnd(statistics.median([p["borrow_apy_net"] for p in stables]), 3) if stables else None,
        },
        "top_supply_apy": ranked(with_sup, lambda p: p["supply_apy"]),
        "top_borrow_apy": ranked(with_bor, lambda p: p["borrow_apy_net"]),
        "cheapest_borrow_apy": ranked([p for p in with_bor if (p["total_borrowed_usd"] or 0) > 0], lambda p: p["borrow_apy_net"], False),
        "top_net_spread": ranked(with_spread, lambda p: p["net_spread_apy"]),
        "largest_by_supplied": ranked(sel, lambda p: p["size_usd"]),
        "by_protocol_chain": by_pc[:limit],
        "summary": (
            f"{len(sel)} lending pools (size >= {_usd(min_tvl_usd)}) across {len(groups)} protocol/chain pairs: "
            f"{_usd(tot_sup)} supplied, {_usd(tot_bor)} borrowed"
            + (f", aggregate utilization {100 * tot_bor / tot_sup:.1f}%" if tot_sup > 0 else "") + "."
        ),
        "methodology": (
            "Pool size for min_tvl_usd = total supplied USD (falls back to DeFiLlama tvlUsd when supplied is missing). "
            "supply_apy = DeFiLlama apy (base + rewards); borrow_apy_net = apyBaseBorrow - borrow rewards; "
            "net_spread_apy = borrow_apy_net - supply_apy; utilization_pct = total borrowed / total supplied. "
            "Pools with borrowed > 1.2x supplied or APYs outside [-5, 1000]% are dropped as data errors."
        ),
    }


def _stress_score(p: dict[str, Any], med_borrow: float | None) -> float:
    u = p["utilization_pct"] or 0.0
    s = min(60.0, max(0.0, (u - 50.0) / 50.0 * 60.0))
    b = p["borrow_apy_net"]
    if b is not None and med_borrow and med_borrow > 0:
        s += min(25.0, max(0.0, (b / med_borrow - 1.0) * 12.5))
    elif b is not None:
        s += min(25.0, max(0.0, b))
    ch = p["supply_apy_change_1d"]
    if ch is not None and p["supply_apy"] is not None and ch > 0:
        s += min(15.0, ch / max(0.5, abs(p["supply_apy"])) * 15.0)
    if u >= 99:
        s += 5
    return round(min(100.0, s), 1)


def _stress_level(s: float) -> str:
    return "low" if s < 30 else "moderate" if s < 50 else "high" if s < 70 else "severe"


async def utilization_spikes(min_utilization_pct: float = 80, min_tvl_usd: float = 500_000, limit: int = 25,
                             chain: str | None = None, protocol: str | None = None) -> dict[str, Any]:
    d, stale = await _data()
    limit = _clamp_limit(limit)
    pools = _scope(_clean(d["pools"]), chain, protocol)
    base = [p for p in pools if p["size_usd"] >= max(0.0, float(min_tvl_usd)) and p["utilization_pct"] is not None]
    med = _median_borrow(base)
    thr = float(min_utilization_pct)
    hi = [p for p in base if p["utilization_pct"] >= thr]
    scored = []
    for p in hi:
        r = _row(p)
        r["borrow_stress_score"] = _stress_score(p, med)
        r["borrow_stress_level"] = _stress_level(r["borrow_stress_score"])
        r["borrow_apy_vs_median"] = _rnd(p["borrow_apy_net"] / med, 2) if med and p["borrow_apy_net"] is not None else None
        r["withdrawable_before_100pct_usd"] = _rnd(p["available_liquidity_usd"], 2)
        scored.append(r)
    by_util = sorted(scored, key=lambda r: (-(r["utilization_pct"] or 0), -(r["borrow_stress_score"] or 0)))[:limit]
    by_stress = sorted(scored, key=lambda r: (-(r["borrow_stress_score"] or 0), -(r["total_borrowed_usd"] or 0)))[:limit]
    for i, r in enumerate(by_util, 1):
        r["rank"] = i
    zones = {z: [p for p in base if _util_zone(p["utilization_pct"]) == z] for z in ("elevated", "kink", "critical")}
    return {
        "as_of": _now_iso(),
        "filters": {"min_utilization_pct": min_utilization_pct, "min_tvl_usd": min_tvl_usd, "limit": limit,
                    "chain": chain, "protocol": protocol},
        "coverage": {"pools_in_dataset": len(d["pools"]), "pools_with_utilization_above_min_tvl": len(base),
                     "pools_at_or_above_threshold": len(hi), **_meta(d, stale)},
        "utilization_zones": {
            z: {"pools": len(rows), "total_supplied_usd": _rnd(sum(p["total_supplied_usd"] or 0 for p in rows), 2),
                "total_borrowed_usd": _rnd(sum(p["total_borrowed_usd"] or 0 for p in rows), 2),
                "available_liquidity_usd": _rnd(sum(p["available_liquidity_usd"] or 0 for p in rows), 2)}
            for z, rows in zones.items()
        },
        "median_borrow_apy_reference": _rnd(med, 3),
        "ranked_by_utilization": by_util,
        "ranked_by_borrow_stress": by_stress,
        "summary": (
            f"{len(hi)} of {len(base)} lending pools (size >= {_usd(min_tvl_usd)}) are at or above {thr:.0f}% utilization; "
            f"{len(zones['kink']) + len(zones['critical'])} pools are in the kink zone (>= {KINK_UTIL:.0f}%), of which "
            f"{len(zones['critical'])} are critical (>= {CRITICAL_UTIL:.0f}%)."
        ),
        "methodology": (
            "Utilization zones: elevated 80-90%, kink 90-95%, critical >= 95% (typical lending IRM kinks sit at 80-92%). "
            "borrow_stress_score 0-100 = utilization (up to 60, linear from 50% to 100%) + borrow APY vs median stablecoin "
            "borrow APY (up to 25) + 1d supply APY rise (up to 15) + 5 if utilization >= 99%. "
            "withdrawable_before_100pct_usd = available liquidity (supplied - borrowed)."
        ),
    }


def _carry_signal(p: dict[str, Any]) -> dict[str, Any]:
    r = _row(p)
    return {k: r[k] for k in ("protocol", "chain", "symbol", "pool_meta", "stablecoin", "supply_apy", "borrow_apy_net",
                              "net_spread_apy", "utilization_pct", "total_supplied_usd", "total_borrowed_usd")}


async def borrow_stress_brief(chain: str | None = None, protocol: str | None = None) -> dict[str, Any]:
    d, stale = await _data()
    allp = _clean(d["pools"])
    pools = _scope(allp, chain, protocol)
    big = [p for p in pools if p["size_usd"] >= 500_000]
    if not big:
        raise LookupError(f"no lending pools >= $500K in scope chain={chain!r} protocol={protocol!r}")
    util_pools = [p for p in big if p["utilization_pct"] is not None]
    tot_sup = sum(p["total_supplied_usd"] or 0 for p in big)
    tot_bor = sum(p["total_borrowed_usd"] or 0 for p in big)
    agg_util = 100 * tot_bor / tot_sup if tot_sup > 0 else None
    stables = [p for p in big if p["stablecoin"] and p["borrow_apy_net"] is not None]
    med_st = _median_borrow(big)
    w_borrow = _wavg([(p["borrow_apy_net"], p["total_borrowed_usd"] or 0) for p in big])
    st_w_borrow = _wavg([(p["borrow_apy_net"], p["total_borrowed_usd"] or 0) for p in stables])

    kink = [p for p in util_pools if p["utilization_pct"] >= KINK_UTIL]
    crit = [p for p in util_pools if p["utilization_pct"] >= CRITICAL_UTIL]
    elevated = [p for p in util_pools if ELEVATED_UTIL <= p["utilization_pct"] < KINK_UTIL]
    kink_bor = sum(p["total_borrowed_usd"] or 0 for p in kink)
    kink_share = kink_bor / tot_bor if tot_bor > 0 else 0.0

    def is_spike(p: dict[str, Any]) -> bool:
        b = p["borrow_apy_net"]
        return b is not None and med_st is not None and b >= max(2 * med_st, med_st + 5)

    spikes = [p for p in big if is_spike(p)]
    rising = [p for p in big if p["supply_apy_change_1d"] is not None and p["supply_apy"] is not None
              and p["supply_apy_change_1d"] > 0 and p["supply_apy_change_1d"] >= 0.25 * max(0.5, abs(p["supply_apy"]))]

    c_util = min(35.0, max(0.0, ((agg_util or 0) - 40.0) / 50.0 * 35.0))
    c_kink = min(30.0, kink_share * 100.0)
    c_cost = min(20.0, max(0.0, (st_w_borrow - 3.0) / 12.0 * 20.0)) if st_w_borrow is not None else 0.0
    c_spike = min(15.0, 60.0 * len(spikes) / max(1, len(big)))
    score = round(min(100.0, c_util + c_kink + c_cost + c_spike), 1)
    level = _stress_level(score)

    def with_score(p: dict[str, Any]) -> dict[str, Any]:
        r = _row(p)
        r["borrow_stress_score"] = _stress_score(p, med_st)
        r["borrow_stress_level"] = _stress_level(r["borrow_stress_score"])
        return r

    stressed = sorted((with_score(p) for p in kink + elevated), key=lambda r: -(r["borrow_stress_score"] or 0))[:10]
    spikes_sorted = sorted((with_score(p) for p in spikes),
                           key=lambda p: -((p["borrow_apy_net"] or 0) * math.log10(max(10.0, p["total_borrowed_usd"] or 10))))[:10]
    rising_sorted = sorted(rising, key=lambda p: -(p["supply_apy_change_1d"] or 0))[:10]

    carry = [p for p in big if p["supply_apy"] is not None and (p["utilization_pct"] is None or p["utilization_pct"] < KINK_UTIL)
             and not p["outlier"]]
    carry_stable = sorted([p for p in carry if p["stablecoin"]], key=lambda p: -p["supply_apy"])[:8]
    carry_spread = sorted([p for p in big if p["net_spread_apy"] is not None and p["net_spread_apy"] < 0
                           and (p["supply_apy_reward"] or 0) > 0], key=lambda p: p["net_spread_apy"])[:5]
    derisk = sorted([p for p in crit if (p["available_liquidity_usd"] or 0) < 0.05 * (p["total_supplied_usd"] or 1)
                     or (med_st is not None and (p["borrow_apy_net"] or 0) >= 2 * med_st)],
                    key=lambda p: -(p["total_supplied_usd"] or 0))[:8]

    groups: dict[str, list[dict[str, Any]]] = {}
    for p in big:
        groups.setdefault(p["protocol"], []).append(p)
    by_proto = []
    for pr, rows in groups.items():
        s = sum(x["total_supplied_usd"] or 0 for x in rows)
        b = sum(x["total_borrowed_usd"] or 0 for x in rows)
        by_proto.append({"protocol": pr, "pools": len(rows), "total_supplied_usd": _rnd(s, 2), "total_borrowed_usd": _rnd(b, 2),
                         "utilization_pct": _rnd(100 * b / s, 2) if s > 0 else None,
                         "kink_zone_pools": sum(1 for x in rows if (x["utilization_pct"] or 0) >= KINK_UTIL),
                         "borrow_weighted_borrow_apy": _rnd(_wavg([(x["borrow_apy_net"], x["total_borrowed_usd"] or 0) for x in rows]), 3)})
    by_proto.sort(key=lambda x: -(x["total_borrowed_usd"] or 0))

    label = " / ".join(x for x in (protocol, chain) if x) or "market-wide"
    brief = (
        f"DeFi lending stress brief ({label}): stress score {score}/100 ({level}). "
        f"{len(big)} pools with size >= $500K hold {_usd(tot_sup)} supplied and {_usd(tot_bor)} borrowed"
        + (f" (aggregate utilization {agg_util:.1f}%)" if agg_util is not None else "") + ". "
        f"{len(kink)} pools are in the kink zone (utilization >= {KINK_UTIL:.0f}%), holding {_usd(kink_bor)} of borrows "
        f"({kink_share * 100:.1f}% of borrowed USD); {len(crit)} are critical (>= {CRITICAL_UTIL:.0f}%). "
        + (f"Median stablecoin borrow APY {_pct(med_st)}; borrow-weighted stablecoin borrow APY {_pct(st_w_borrow)}. "
           if med_st is not None and stables else "")
        + f"{len(spikes)} pools show borrow-cost spikes (>= 2x median borrow APY and >= median + 5pp); "
        f"{len(rising)} pools saw supply APY jump >= 25% in 1d. "
        + (f"Top stressed pool: {stressed[0]['protocol']} {stressed[0]['symbol']} on {stressed[0]['chain']} at "
           f"{_pct(stressed[0]['utilization_pct'])} utilization, borrow APY {_pct(stressed[0]['borrow_apy_net'])}. " if stressed else "")
        + (f"Top stablecoin carry: {carry_stable[0]['protocol']} {carry_stable[0]['symbol']} on {carry_stable[0]['chain']} "
           f"supply APY {_pct(carry_stable[0]['supply_apy'])} at {_pct(carry_stable[0]['utilization_pct'])} utilization. " if carry_stable else "")
        + (f"{len(derisk)} large pools flagged to de-risk (critical utilization with thin withdrawable liquidity or elevated borrow cost)."
           if derisk else "No large pools flagged to de-risk.")
    )
    return {
        "as_of": _now_iso(),
        "scope": {"chain": chain, "protocol": protocol, "label": label},
        "coverage": {"pools_in_dataset": len(allp), "pools_in_scope": len(pools), "pools_in_scope_above_500k": len(big), **_meta(d, stale)},
        "stress": {
            "stress_score": score, "stress_level": level,
            "components": {"aggregate_utilization": round(c_util, 1), "kink_zone_borrow_share": round(c_kink, 1),
                           "stablecoin_borrow_cost": round(c_cost, 1), "borrow_cost_spikes": round(c_spike, 1)},
        },
        "totals": {
            "total_supplied_usd": _rnd(tot_sup, 2), "total_borrowed_usd": _rnd(tot_bor, 2),
            "aggregate_utilization_pct": _rnd(agg_util, 2),
            "borrow_weighted_borrow_apy": _rnd(w_borrow, 3),
            "median_stablecoin_borrow_apy": _rnd(statistics.median([p["borrow_apy_net"] for p in stables]), 3) if stables else None,
            "stablecoin_borrow_weighted_borrow_apy": _rnd(st_w_borrow, 3),
            "elevated_utilization_pools": len(elevated),
            "kink_zone_pools": len(kink), "kink_zone_borrowed_usd": _rnd(kink_bor, 2),
            "kink_zone_supplied_usd": _rnd(sum(p["total_supplied_usd"] or 0 for p in kink), 2),
            "kink_zone_borrow_share_pct": _rnd(kink_share * 100, 2),
            "critical_utilization_pools": len(crit),
            "borrow_cost_spike_pools": len(spikes), "supply_apy_1d_jump_pools": len(rising),
        },
        "top_stressed_pools": stressed,
        "borrow_cost_spikes": spikes_sorted,
        "supply_apy_1d_jumps": [_row(p) for p in rising_sorted],
        "carry_signals": {"top_stablecoin_supply_apy": [_carry_signal(p) for p in carry_stable],
                          "negative_spread_reward_subsidized": [_carry_signal(p) for p in carry_spread]},
        "de_risk_signals": [with_score(p) for p in derisk],
        "by_protocol": by_proto[:15],
        "agent_brief": brief,
        "methodology": (
            "Scope pools with size (total supplied USD) >= $500K. stress_score 0-100 = aggregate utilization (up to 35, "
            "linear 40%->90%) + share of borrowed USD in kink-zone pools (up to 30, 30% share = max) + stablecoin "
            "borrow-weighted borrow APY (up to 20, 3%->15%) + share of pools with borrow-cost spikes (up to 15, 25% of pools = max). "
            "Levels: low < 30, moderate < 50, high < 70, severe >= 70. Kink zone = utilization >= 90%, critical >= 95%. "
            "De-risk = critical utilization with < 5% available liquidity or borrow APY >= 2x median stablecoin borrow APY. "
            "Informational only; not financial advice."
        ),
    }
