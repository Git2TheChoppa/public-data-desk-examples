"""Live data layer: perp funding rates across venues + DefiLlama yields, with TTL cache."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

TTL_SECONDS = 60.0
UA = {"User-Agent": "defi-funding-yield-intel/1.0 (+x402)", "Accept": "application/json"}
HOURS_PER_YEAR = 24 * 365

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}


async def cached(key: str, loader: Callable[[], Awaitable[Any]], ttl: float = TTL_SECONDS) -> tuple[Any, bool]:
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1], True
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1], True
        val = await loader()
        _cache[key] = (time.monotonic(), val)
        return val, False


def _f(x: Any) -> float | None:
    try:
        if x is None or x == "":
            return None
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- symbol normalisation
_ALIASES = {"XBT": "BTC", "WBTC": "BTC", "WETH": "ETH"}


def norm_symbol(raw: str) -> str:
    s = raw.upper().strip()
    # Hyperliquid uses k-prefixed tickers for 1000x units (kPEPE == 1000PEPE)
    if raw.startswith("k") and len(raw) > 1 and raw[1:].isupper():
        s = "1000" + raw[1:].upper()
    return _ALIASES.get(s, s)


def _row(venue: str, market: str, base: str, rate: float | None, interval_h: float,
         mark: float | None = None, oi_usd: float | None = None, vol_usd: float | None = None) -> dict[str, Any] | None:
    if rate is None or interval_h <= 0:
        return None
    per_hour = rate / interval_h
    return {
        "venue": venue,
        "market": market,
        "symbol": norm_symbol(base),
        "funding_rate_interval": rate,
        "interval_hours": interval_h,
        "funding_rate_1h": per_hour,
        "funding_rate_8h": per_hour * 8,
        "funding_apr_pct": per_hour * HOURS_PER_YEAR * 100,
        "mark_price": mark,
        "open_interest_usd": oi_usd,
        "volume_24h_usd": vol_usd,
    }


# ---------------------------------------------------------------- venue loaders
async def _hyperliquid(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    r = await c.post("https://api.hyperliquid.xyz/info", json={"type": "metaAndAssetCtxs"})
    r.raise_for_status()
    meta, ctxs = r.json()
    out = []
    for u, x in zip(meta.get("universe", []), ctxs):
        if u.get("isDelisted"):
            continue
        mark = _f(x.get("markPx"))
        oi = _f(x.get("openInterest"))
        out.append(_row("hyperliquid", u["name"], u["name"], _f(x.get("funding")), 1.0, mark,
                        oi * mark if oi is not None and mark is not None else None, _f(x.get("dayNtlVlm"))))
    return [o for o in out if o]


async def _dydx(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    r = await c.get("https://indexer.dydx.trade/v4/perpetualMarkets")
    r.raise_for_status()
    out = []
    for t, m in r.json().get("markets", {}).items():
        if m.get("status") != "ACTIVE":
            continue
        px = _f(m.get("oraclePrice"))
        oi = _f(m.get("openInterest"))
        out.append(_row("dydx", t, t.split("-")[0], _f(m.get("nextFundingRate")), 1.0, px,
                        oi * px if oi is not None and px is not None else None, _f(m.get("volume24H"))))
    return [o for o in out if o]


async def _gate(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    r, t = await asyncio.gather(
        c.get("https://api.gateio.ws/api/v4/futures/usdt/contracts"),
        c.get("https://api.gateio.ws/api/v4/futures/usdt/tickers"),
    )
    r.raise_for_status()
    vols = {}
    if t.status_code == 200:
        vols = {x.get("contract"): _f(x.get("volume_24h_quote") or x.get("volume_24h_settle")) for x in t.json()}
    out = []
    for m in r.json():
        if m.get("in_delisting"):
            continue
        name = m.get("name", "")
        if not name.endswith("_USDT"):
            continue
        iv = (_f(m.get("funding_interval")) or 28800) / 3600
        mark = _f(m.get("mark_price"))
        pos = _f(m.get("position_size"))
        mult = _f(m.get("quanto_multiplier")) or 1.0
        out.append(_row("gate", name, name[:-5], _f(m.get("funding_rate")), iv, mark,
                        pos * mult * mark if pos is not None and mark is not None else None,
                        vols.get(name)))
    return [o for o in out if o]


async def _bitget(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    t, k = await asyncio.gather(
        c.get("https://api.bitget.com/api/v2/mix/market/tickers", params={"productType": "USDT-FUTURES"}),
        c.get("https://api.bitget.com/api/v2/mix/market/contracts", params={"productType": "USDT-FUTURES"}),
    )
    t.raise_for_status()
    k.raise_for_status()
    contracts = {x["symbol"]: x for x in k.json().get("data", [])}
    out = []
    for x in t.json().get("data", []):
        sym = x["symbol"]
        cfg = contracts.get(sym, {})
        if cfg and (cfg.get("symbolStatus") not in (None, "normal") or cfg.get("symbolType") not in (None, "perpetual")):
            continue
        if not sym.endswith("USDT"):
            continue
        iv = _f(cfg.get("fundInterval")) or 8.0
        out.append(_row("bitget", sym, cfg.get("baseCoin") or sym[:-4], _f(x.get("fundingRate")), iv,
                        _f(x.get("markPrice")), None, _f(x.get("usdtVolume"))))
    return [o for o in out if o]


async def _kucoin(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    r = await c.get("https://api-futures.kucoin.com/api/v1/contracts/active")
    r.raise_for_status()
    out = []
    for m in r.json().get("data", []):
        if m.get("status") != "Open" or m.get("isInverse") or m.get("quoteCurrency") != "USDT":
            continue
        iv = (_f(m.get("fundingRateGranularity")) or 28800000) / 3_600_000
        out.append(_row("kucoin", m["symbol"], m.get("baseCurrency", ""), _f(m.get("fundingFeeRate")), iv,
                        _f(m.get("markPrice")), None, _f(m.get("turnoverOf24h"))))
    return [o for o in out if o]


VENUES: dict[str, Callable[[httpx.AsyncClient], Awaitable[list[dict[str, Any]]]]] = {
    "hyperliquid": _hyperliquid,
    "dydx": _dydx,
    "gate": _gate,
    "bitget": _bitget,
    "kucoin": _kucoin,
}


async def _load_funding() -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=20, headers=UA, follow_redirects=True) as c:
        results = await asyncio.gather(*(fn(c) for fn in VENUES.values()), return_exceptions=True)
    venues: dict[str, list[dict[str, Any]]] = {}
    status: dict[str, Any] = {}
    for name, res in zip(VENUES, results):
        if isinstance(res, BaseException):
            status[name] = {"ok": False, "error": f"{type(res).__name__}: {res}"[:200]}
        else:
            venues[name] = res
            status[name] = {"ok": True, "markets": len(res)}
    if not venues:
        raise RuntimeError("all funding venues failed")
    return {"fetched_at": _now_iso(), "venues": venues, "venue_status": status}


def _rnd(x: float | None, n: int = 8) -> float | None:
    return None if x is None else round(x, n)


def _liquid(r: dict[str, Any], floor: float) -> bool:
    """Keep rows whose 24h volume is unknown (venue gives none) or >= floor."""
    v = r.get("volume_24h_usd")
    return v is None or v >= floor


async def funding_arb(symbols: str | None = None, min_venues: int = 2, min_volume_usd: float = 1_000_000,
                      limit: int = 20) -> dict[str, Any]:
    data, hit = await cached("funding", _load_funding)
    want = {norm_symbol(s) for s in symbols.split(",") if s.strip()} if symbols else None
    by_symbol: dict[str, list[dict[str, Any]]] = {}
    for venue, rows in data["venues"].items():
        for r in rows:
            if want and r["symbol"] not in want:
                continue
            if min_volume_usd and not _liquid(r, min_volume_usd):
                continue
            by_symbol.setdefault(r["symbol"], []).append(r)

    pairs = []
    for sym, rows in by_symbol.items():
        # one market per venue (keep the highest-volume one)
        best_per_venue: dict[str, dict[str, Any]] = {}
        for r in rows:
            cur = best_per_venue.get(r["venue"])
            if cur is None or (r.get("volume_24h_usd") or 0) > (cur.get("volume_24h_usd") or 0):
                best_per_venue[r["venue"]] = r
        rs = list(best_per_venue.values())
        if len(rs) < max(2, min_venues):
            continue
        hi = max(rs, key=lambda r: r["funding_rate_8h"])
        lo = min(rs, key=lambda r: r["funding_rate_8h"])
        spread_8h = hi["funding_rate_8h"] - lo["funding_rate_8h"]
        pairs.append({
            "symbol": sym,
            "venues_listed": sorted(best_per_venue),
            "short_venue": hi["venue"],
            "short_market": hi["market"],
            "short_funding_8h": _rnd(hi["funding_rate_8h"]),
            "short_funding_apr_pct": _rnd(hi["funding_apr_pct"], 4),
            "long_venue": lo["venue"],
            "long_market": lo["market"],
            "long_funding_8h": _rnd(lo["funding_rate_8h"]),
            "long_funding_apr_pct": _rnd(lo["funding_apr_pct"], 4),
            "spread_8h": _rnd(spread_8h),
            "spread_apr_pct": _rnd(spread_8h / 8 * HOURS_PER_YEAR * 100, 4),
            "strategy": f"Short {sym} perp on {hi['venue']}, long {sym} perp on {lo['venue']} (delta-neutral); "
                        "collect funding on the short leg, pay funding on the long leg.",
            "per_venue": {
                r["venue"]: {
                    "market": r["market"],
                    "funding_rate_8h": _rnd(r["funding_rate_8h"]),
                    "funding_apr_pct": _rnd(r["funding_apr_pct"], 4),
                    "interval_hours": r["interval_hours"],
                    "mark_price": r["mark_price"],
                    "open_interest_usd": _rnd(r["open_interest_usd"], 2),
                    "volume_24h_usd": _rnd(r["volume_24h_usd"], 2),
                } for r in sorted(rs, key=lambda r: r["venue"])
            },
        })
    pairs.sort(key=lambda p: p["spread_apr_pct"], reverse=True)

    all_rows = [r for rows in data["venues"].values() for r in rows
                if (not want or r["symbol"] in want) and (not min_volume_usd or _liquid(r, min_volume_usd))]
    top_positive = sorted(all_rows, key=lambda r: r["funding_apr_pct"], reverse=True)[:limit]
    top_negative = sorted(all_rows, key=lambda r: r["funding_apr_pct"])[:limit]

    def slim(r: dict[str, Any]) -> dict[str, Any]:
        return {"venue": r["venue"], "market": r["market"], "symbol": r["symbol"],
                "funding_rate_interval": r["funding_rate_interval"], "interval_hours": r["interval_hours"],
                "funding_rate_8h": _rnd(r["funding_rate_8h"]), "funding_apr_pct": _rnd(r["funding_apr_pct"], 4),
                "mark_price": r["mark_price"], "volume_24h_usd": _rnd(r["volume_24h_usd"], 2)}

    return {
        "generated_at": _now_iso(),
        "data_fetched_at": data["fetched_at"],
        "cache_hit": hit,
        "cache_ttl_seconds": TTL_SECONDS,
        "methodology": {
            "normalization": "Each venue's funding rate is converted to a per-hour rate using its funding interval "
                             "(Hyperliquid & dYdX: 1h; Gate/Bitget/KuCoin: per-market interval, usually 8h). "
                             "funding_rate_8h = per-hour * 8; funding_apr_pct = per-hour * 8760 * 100 (simple, not compounded).",
            "spread": "spread = highest venue funding_8h - lowest venue funding_8h for the same normalized symbol. "
                      "Positive spread means shorting the high-funding venue and longing the low-funding venue earns the difference.",
            "caveats": "Rates are current/predicted funding, not guaranteed; excludes fees, slippage, borrow, and basis risk.",
        },
        "venues": data["venue_status"],
        "filters": {"symbols": sorted(want) if want else None, "min_venues": min_venues,
                    "min_volume_usd": min_volume_usd, "limit": limit},
        "counts": {"markets": len(all_rows), "symbols_multi_venue": len(pairs)},
        "arb_pairs": pairs[:limit],
        "top_positive_funding": [slim(r) for r in top_positive],
        "top_negative_funding": [slim(r) for r in top_negative],
    }


# ---------------------------------------------------------------- DefiLlama yields
async def _load_llama() -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=40, headers=UA, follow_redirects=True) as c:
        r = await c.get("https://yields.llama.fi/pools")
        r.raise_for_status()
        return r.json().get("data", [])


def _yield_row(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "pool_id": p.get("pool"),
        "project": p.get("project"),
        "chain": p.get("chain"),
        "symbol": p.get("symbol"),
        "pool_meta": p.get("poolMeta"),
        "tvl_usd": p.get("tvlUsd"),
        "apy": p.get("apy"),
        "apy_base": p.get("apyBase"),
        "apy_reward": p.get("apyReward"),
        "apy_mean_30d": p.get("apyMean30d"),
        "apy_pct_7d": p.get("apyPct7D"),
        "stablecoin": p.get("stablecoin"),
        "il_risk": p.get("ilRisk"),
        "exposure": p.get("exposure"),
        "outlier": p.get("outlier"),
        "underlying_tokens": p.get("underlyingTokens"),
        "defillama_url": f"https://defillama.com/yields/pool/{p.get('pool')}",
    }


async def defi_yields(chain: str | None = "Base", min_tvl: float = 1_000_000, stablecoin_only: bool = False,
                      limit: int = 20, project: str | None = None, exclude_outliers: bool = True) -> dict[str, Any]:
    pools, hit = await cached("llama", _load_llama, ttl=300)
    chains_available = None
    ch = chain.strip().lower() if chain else None
    rows = []
    for p in pools:
        if ch and ch not in ("all", "*") and (p.get("chain") or "").lower() != ch:
            continue
        if (p.get("tvlUsd") or 0) < min_tvl:
            continue
        if stablecoin_only and not p.get("stablecoin"):
            continue
        if project and (p.get("project") or "").lower() != project.lower():
            continue
        if exclude_outliers and p.get("outlier"):
            continue
        if p.get("apy") is None:
            continue
        rows.append(p)
    rows.sort(key=lambda p: p.get("apy") or 0, reverse=True)
    by_tvl = sorted(rows, key=lambda p: p.get("tvlUsd") or 0, reverse=True)[: min(limit, 10)]
    return {
        "generated_at": _now_iso(),
        "source": "https://yields.llama.fi/pools (DefiLlama Yields)",
        "cache_hit": hit,
        "filters": {"chain": chain, "min_tvl": min_tvl, "stablecoin_only": stablecoin_only, "limit": limit,
                    "project": project, "exclude_outliers": exclude_outliers},
        "matched_pools": len(rows),
        "top_by_apy": [_yield_row(p) for p in rows[:limit]],
        "largest_by_tvl": [_yield_row(p) for p in by_tvl],
    }


async def yield_arb_snapshot(limit: int = 10, min_tvl: float = 1_000_000) -> dict[str, Any]:
    yields, funding = await asyncio.gather(
        defi_yields(chain="Base", min_tvl=min_tvl, stablecoin_only=True, limit=limit),
        funding_arb(limit=max(limit, 10)),
    )
    top_yield = yields["top_by_apy"][0] if yields["top_by_apy"] else None
    # largest, steadier stablecoin pool (by TVL) as the conservative base leg
    safe_yield = yields["largest_by_tvl"][0] if yields["largest_by_tvl"] else None

    # best positive funding to harvest by shorting perp (cash-and-carry vs spot/stable)
    liquid_funding = await funding_arb(min_volume_usd=5_000_000, limit=max(limit, 10))
    pos = liquid_funding["top_positive_funding"]
    best_short = pos[0] if pos else (funding["top_positive_funding"][0] if funding["top_positive_funding"] else None)
    majors = await funding_arb(symbols="BTC,ETH,SOL", limit=10)
    major_rows = [
        {"symbol": p["symbol"], "venue": v, **d}
        for p in majors["arb_pairs"] for v, d in p["per_venue"].items()
    ]
    major_best = max(major_rows, key=lambda r: r["funding_apr_pct"]) if major_rows else None

    carry = []
    base_apy = (safe_yield or {}).get("apy") or 0
    if best_short:
        carry.append({
            "name": "stablecoin yield + short highest-funding perp",
            "spot_leg": {"project": (safe_yield or {}).get("project"), "symbol": (safe_yield or {}).get("symbol"),
                         "chain": "Base", "apy": base_apy, "tvl_usd": (safe_yield or {}).get("tvl_usd")},
            "perp_leg": {"action": "short", **best_short},
            "estimated_total_apr_pct": round(base_apy + best_short["funding_apr_pct"], 4),
        })
    if major_best:
        carry.append({
            "name": "stablecoin yield + short major perp (BTC/ETH/SOL, lower alt risk)",
            "spot_leg": {"project": (safe_yield or {}).get("project"), "symbol": (safe_yield or {}).get("symbol"),
                         "chain": "Base", "apy": base_apy, "tvl_usd": (safe_yield or {}).get("tvl_usd")},
            "perp_leg": {"action": "short", **major_best},
            "estimated_total_apr_pct": round(base_apy + major_best["funding_apr_pct"], 4),
        })
    best_pair = liquid_funding["arb_pairs"][0] if liquid_funding["arb_pairs"] else (funding["arb_pairs"][0] if funding["arb_pairs"] else None)
    if best_pair:
        carry.append({
            "name": "cross-venue perp funding arb (long one venue, short another)",
            "pair": {k: best_pair[k] for k in ("symbol", "short_venue", "long_venue", "spread_apr_pct")},
            "estimated_total_apr_pct": best_pair["spread_apr_pct"],
        })
    carry.sort(key=lambda c: c["estimated_total_apr_pct"], reverse=True)
    return {
        "generated_at": _now_iso(),
        "base_stablecoin_yields": yields["top_by_apy"],
        "base_stablecoin_largest_by_tvl": yields["largest_by_tvl"][:5],
        "perp_funding_arb_pairs": funding["arb_pairs"][:limit],
        "perp_top_positive_funding": funding["top_positive_funding"][:limit],
        "perp_top_negative_funding": funding["top_negative_funding"][:limit],
        "funding_venues": funding["venues"],
        "delta_neutral_carry": {
            "best": carry[0] if carry else None,
            "candidates": carry,
            "note": "Estimates combine current Base stablecoin APY with current annualized funding; funding flips, "
                    "and fees/slippage/liquidation risk are excluded. Not financial advice.",
        },
        "top_base_stablecoin_yield": top_yield,
    }
