"""Live data layer: stablecoin peg risk, bridge flows, and chain capital rotation (DefiLlama public APIs).

Sources (public, unauthenticated):
  Stablecoins:        https://stablecoins.llama.fi/stablecoins?includePrices=true
  Stablecoin chains:  https://stablecoins.llama.fi/stablecoinchains
  Chain TVL:          https://api.llama.fi/v2/chains
  Bridges:            https://bridges.llama.fi/bridges?includeChains=true  (DefiLlama retired the legacy
                      bridges.llama.fi host in Nov 2026 -> HTTP 503/410). Automatic fallback to the
                      replacement free dimensions endpoint https://api.llama.fi/overview/bridges
                      (+ dataType=dailyIncomingVolume / dailyOutgoingVolume for directional flows).
  FX reference rates: https://api.frankfurter.app/latest?from=USD (fallback https://open.er-api.com/v6/latest/USD)
                      used to price non-USD pegs (EUR, GBP, JPY, ...) in USD.

All upstream responses are cached in memory for TTL seconds (default 120).
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

TTL = 120.0
UA = {"User-Agent": "stablecoin-chain-flow-intel/1.0 (+x402)", "Accept": "application/json"}

STABLES_URL = "https://stablecoins.llama.fi/stablecoins?includePrices=true"
STABLE_CHAINS_URL = "https://stablecoins.llama.fi/stablecoinchains"
CHAINS_TVL_URL = "https://api.llama.fi/v2/chains"
BRIDGES_LEGACY_URL = "https://bridges.llama.fi/bridges?includeChains=true"
BRIDGES_OVERVIEW_URL = "https://api.llama.fi/overview/bridges"
FX_URLS = ("https://api.frankfurter.app/latest?from=USD", "https://open.er-api.com/v6/latest/USD")

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}


async def cached(key: str, loader: Callable[[], Awaitable[Any]], ttl: float = TTL) -> tuple[Any, bool]:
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
        if x is None or x == "" or isinstance(x, bool):
            return None
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _rnd(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def _pct(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev is None or prev == 0:
        return None
    return round((cur - prev) / abs(prev) * 100, 3)


def _chg(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev is None:
        return None
    return round((cur - prev) / abs(prev) * 100, 2) if prev else None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers=UA, follow_redirects=True)


async def _get_json(c: httpx.AsyncClient, url: str) -> Any:
    r = await c.get(url)
    r.raise_for_status()
    ct = r.headers.get("content-type", "")
    if "json" not in ct and not r.text.lstrip().startswith(("{", "[")):
        raise ValueError(f"non-JSON response from {url} ({ct})")
    return r.json()


# ================================================================ stablecoins
_PEG_CCY = {
    "peggedUSD": "USD", "peggedEUR": "EUR", "peggedGBP": "GBP", "peggedJPY": "JPY", "peggedCHF": "CHF",
    "peggedCAD": "CAD", "peggedAUD": "AUD", "peggedMXN": "MXN", "peggedCOP": "COP", "peggedZAR": "ZAR",
    "peggedARS": "ARS", "peggedCNY": "CNY", "peggedRUB": "RUB", "peggedPHP": "PHP", "peggedTRY": "TRY",
    "peggedNGN": "NGN", "peggedCLP": "CLP", "peggedPEN": "PEN", "peggedMYR": "MYR", "peggedKRW": "KRW",
    "peggedIDR": "IDR", "peggedUAH": "UAH", "peggedSGD": "SGD", "peggedKES": "KES", "peggedXOF": "XOF",
    "peggedGHS": "GHS", "peggedHKD": "HKD", "peggedBOB": "BOB", "peggedAED": "AED", "peggedREAL": "BRL",
    "peggedBRL": "BRL",
}


async def _load_stables() -> Any:
    async with _client() as c:
        return await _get_json(c, STABLES_URL)


async def _load_fx() -> dict[str, Any]:
    async with _client() as c:
        for url in FX_URLS:
            try:
                d = await _get_json(c, url)
                rates = d.get("rates") or {}
                if rates:
                    return {"source": url, "rates_per_usd": rates, "as_of": d.get("date") or d.get("time_last_update_utc")}
            except Exception:  # noqa: BLE001
                continue
    return {"source": None, "rates_per_usd": {}, "as_of": None}


def _peg_units(d: Any, peg_type: str) -> float | None:
    if not isinstance(d, dict):
        return None
    v = _f(d.get(peg_type))
    if v is None and len(d) == 1:
        v = _f(next(iter(d.values())))
    return v


def _risk_level(score: float) -> str:
    if score >= 70:
        return "critical"
    if score >= 45:
        return "high"
    if score >= 20:
        return "medium"
    if score >= 8:
        return "low"
    return "minimal"


def _peg_status(dev_bps: float | None) -> str:
    if dev_bps is None:
        return "unknown"
    a = abs(dev_bps)
    if a < 25:
        return "on_peg"
    if a < 100:
        return "minor_deviation"
    if a < 300:
        return "depeg_watch"
    if a < 1000:
        return "depeg"
    return "severe_depeg"


def _stable_rows(stables: dict[str, Any], fx: dict[str, Any]) -> list[dict[str, Any]]:
    rates = fx.get("rates_per_usd") or {}
    rows = []
    for s in stables.get("peggedAssets", []):
        peg_type = s.get("pegType") or ""
        ccy = _PEG_CCY.get(peg_type)
        circ = _peg_units(s.get("circulating"), peg_type)
        if circ is None:
            continue
        price = _f(s.get("price"))
        ref_usd = None
        if ccy == "USD":
            ref_usd = 1.0
        elif ccy and _f(rates.get(ccy)):
            ref_usd = 1.0 / float(rates[ccy])
        mcap_usd = circ * (ref_usd if ref_usd is not None else (price or 0))
        prev = {k: _peg_units(s.get(src), peg_type) for k, src in
                (("1d", "circulatingPrevDay"), ("7d", "circulatingPrevWeek"), ("30d", "circulatingPrevMonth"))}
        dev_bps = (price / ref_usd - 1) * 1e4 if price is not None and ref_usd else None
        supply_chg = {k: _pct(circ, v) for k, v in prev.items()}

        # chain distribution
        chains = []
        for ch, v in (s.get("chainCirculating") or {}).items():
            u = _peg_units((v or {}).get("current"), peg_type)
            if u and u > 0:
                chains.append((ch, u))
        chains.sort(key=lambda t: -t[1])
        top_chains = [{"chain": ch, "share_pct": round(u / circ * 100, 2)} for ch, u in chains[:3]] if circ > 0 else []

        # transparent risk score 0-100
        score = 0.0
        reasons: list[str] = []
        if dev_bps is None:
            score += 10
            reasons.append("no live price (peg unverifiable)")
        else:
            a = abs(dev_bps)
            score += min(60.0, a / 10.0)
            if a >= 25:
                reasons.append(f"price {dev_bps:+.1f} bps vs {ccy or peg_type} peg")
        mech = (s.get("pegMechanism") or "").replace("crytpo", "crypto")
        c7 = supply_chg["7d"]
        c1 = supply_chg["1d"]
        if c7 is not None and c7 < 0:
            score += min(20.0, -c7)
            if c7 <= -5:
                reasons.append(f"supply down {c7:.1f}% over 7d (redemptions)")
        if c1 is not None and c1 <= -3:
            score += min(10.0, -c1)
            reasons.append(f"supply down {c1:.1f}% over 1d")
        if mech == "algorithmic":
            score += 8
            reasons.append("algorithmic peg mechanism")
        if top_chains and top_chains[0]["share_pct"] >= 95 and len(chains) > 0:
            score += 3
        score = round(min(100.0, score), 1)
        rows.append({
            "id": s.get("id"),
            "name": s.get("name"),
            "symbol": s.get("symbol"),
            "peg_type": peg_type,
            "peg_currency": ccy,
            "peg_mechanism": mech or None,
            "price_usd": price,
            "peg_reference_usd": _rnd(ref_usd, 8),
            "peg_deviation_bps": _rnd(dev_bps, 2),
            "abs_peg_deviation_bps": _rnd(abs(dev_bps), 2) if dev_bps is not None else None,
            "peg_status": _peg_status(dev_bps),
            "circulating_peg_units": _rnd(circ, 2),
            "circulating_mcap_usd": _rnd(mcap_usd, 2),
            "supply_change_pct": supply_chg,
            "supply_change_usd_7d": _rnd((circ - prev["7d"]) * (ref_usd or price or 0), 2) if prev["7d"] is not None else None,
            "chains_count": len(s.get("chains") or []),
            "top_chains": top_chains,
            "risk_score": score,
            "risk_level": _risk_level(score),
            "risk_reasons": reasons,
        })
    return rows


async def stablecoin_peg_risk(min_mcap_usd: float = 10_000_000, limit: int = 30) -> dict[str, Any]:
    (stables, hit_s), (fx, _) = await asyncio.gather(cached("stables", _load_stables), cached("fx", _load_fx))
    rows = [r for r in _stable_rows(stables, fx) if (r["circulating_mcap_usd"] or 0) >= min_mcap_usd]
    rows.sort(key=lambda r: -(r["circulating_mcap_usd"] or 0))
    by_mcap = []
    for i, r in enumerate(rows[:limit], 1):
        by_mcap.append({"rank": i, **r})

    alerts = sorted(rows, key=lambda r: (-r["risk_score"], -(r["circulating_mcap_usd"] or 0)))
    alerts = [a for a in alerts if a["risk_score"] >= 8][:limit]
    alert_rows = [{
        "rank": i, "symbol": a["symbol"], "name": a["name"], "risk_score": a["risk_score"], "risk_level": a["risk_level"],
        "peg_status": a["peg_status"], "peg_deviation_bps": a["peg_deviation_bps"], "circulating_mcap_usd": a["circulating_mcap_usd"],
        "supply_change_pct_7d": a["supply_change_pct"]["7d"], "peg_mechanism": a["peg_mechanism"], "reasons": a["risk_reasons"],
    } for i, a in enumerate(alerts, 1)]

    usd = [r for r in rows if r["peg_currency"] == "USD"]
    priced = [r for r in usd if r["peg_deviation_bps"] is not None]
    wsum = sum(r["circulating_mcap_usd"] or 0 for r in priced)
    wavg = sum(r["peg_deviation_bps"] * (r["circulating_mcap_usd"] or 0) for r in priced) / wsum if wsum else None
    total = sum(r["circulating_mcap_usd"] or 0 for r in rows)
    off = [r for r in priced if abs(r["peg_deviation_bps"]) >= 100]
    summary = {
        "stablecoins_above_min_mcap": len(rows),
        "total_circulating_mcap_usd": _rnd(total, 2),
        "usd_pegged_count": len(usd),
        "usd_pegged_mcap_weighted_deviation_bps": _rnd(wavg, 2),
        "usd_pegged_off_peg_100bps_count": len(off),
        "usd_pegged_off_peg_100bps_mcap_usd": _rnd(sum(r["circulating_mcap_usd"] or 0 for r in off), 2),
        "supply_change_usd_7d_total": _rnd(sum(r["supply_change_usd_7d"] or 0 for r in rows), 2),
        "risk_level_counts": {lvl: sum(1 for r in rows if r["risk_level"] == lvl) for lvl in ("critical", "high", "medium", "low", "minimal")},
    }
    return {
        "as_of": _now_iso(),
        "source": {"stablecoins": STABLES_URL, "fx_reference": fx.get("source"), "fx_as_of": fx.get("as_of")},
        "cache_hit": hit_s,
        "params": {"min_mcap_usd": min_mcap_usd, "limit": limit},
        "methodology": {
            "peg_deviation_bps": "(price_usd / peg_reference_usd - 1) * 10000; peg_reference_usd = 1 for USD pegs, 1/FX for other fiat pegs; null for variable pegs or missing price",
            "supply_change_pct": "change in circulating supply in peg units vs 1d / 7d / 30d ago",
            "risk_score": "0-100 heuristic: min(60, |deviation_bps|/10) + min(20, 7d supply contraction %) + min(10, 1d contraction % if >=3%) + 8 if algorithmic + 10 if no price; not financial advice",
        },
        "summary": summary,
        "depeg_risk_alerts": alert_rows,
        "stablecoins": by_mcap,
    }


# ================================================================ bridges
def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


_SLUG_ALIASES = {"avax": "Avalanche", "xdai": "Gnosis", "era": "ZKsync Era", "optimism": "OP Mainnet",
                 "bsc": "BSC", "hyperliquid": "Hyperliquid L1", "polygon_zkevm": "Polygon zkEVM"}


async def _load_bridges() -> dict[str, Any]:
    """Returns {'mode': 'legacy'|'overview', 'legacy': ..., 'agg':..., 'in':..., 'out':..., 'legacy_error': ...}"""
    legacy_err = None
    async with _client() as c:
        try:
            r = await c.get(BRIDGES_LEGACY_URL)
            if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
                d = r.json()
                if isinstance(d, dict) and d.get("bridges"):
                    return {"mode": "legacy", "legacy": d, "legacy_error": None}
            legacy_err = f"HTTP {r.status_code}"
        except Exception as exc:  # noqa: BLE001
            legacy_err = type(exc).__name__
        q = "?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true"
        agg, inn, out = await asyncio.gather(
            _get_json(c, BRIDGES_OVERVIEW_URL + q),
            _get_json(c, BRIDGES_OVERVIEW_URL + q + "&dataType=dailyIncomingVolume"),
            _get_json(c, BRIDGES_OVERVIEW_URL + q + "&dataType=dailyOutgoingVolume"),
        )
    return {"mode": "overview", "agg": agg, "in": inn, "out": out, "legacy_error": legacy_err}


def _chain_name_map(all_chains: list[str]) -> dict[str, str]:
    m = {_slug(n): n for n in all_chains}
    for k, v in _SLUG_ALIASES.items():
        m.setdefault(_slug(k), v)
    return m


def _chain_breakdown(d: dict[str, Any], period: str) -> dict[str, float]:
    agg: dict[str, float] = {}
    for p in d.get("protocols", []) or []:
        for ch, mm in (p.get(period) or {}).items():
            if isinstance(mm, dict):
                agg[ch] = agg.get(ch, 0.0) + sum(_f(v) or 0 for v in mm.values())
    return agg


def _momentum(v24: float | None, v7: float | None, v30: float | None) -> dict[str, Any]:
    d7 = v7 / 7 if v7 else None
    d30 = v30 / 30 if v30 else None
    r1 = v24 / d7 if v24 is not None and d7 else None
    r7 = d7 / d30 if d7 and d30 else None
    if r1 is None and r7 is None:
        label = "unknown"
    else:
        score = ((r1 or 1) - 1) + ((r7 or 1) - 1)
        label = "accelerating" if score > 0.15 else "decelerating" if score < -0.15 else "steady"
    return {
        "volume_24h_vs_7d_daily_avg": _rnd(r1, 3),
        "daily_avg_7d_vs_30d": _rnd(r7, 3),
        "label": label,
    }


def _bridge_sources(b: dict[str, Any]) -> dict[str, Any]:
    if b["mode"] == "legacy":
        return {"primary": BRIDGES_LEGACY_URL, "mode": "legacy"}
    return {
        "primary": BRIDGES_LEGACY_URL,
        "primary_status": f"unavailable ({b.get('legacy_error')}); DefiLlama retired bridges.llama.fi in Nov 2026",
        "fallback": BRIDGES_OVERVIEW_URL + " (DefiLlama bridges dimension; + dataType=dailyIncomingVolume/dailyOutgoingVolume)",
        "mode": "overview_fallback",
    }


def _legacy_bridge_rows(d: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for x in d.get("bridges", []) or []:
        rows.append({
            "id": x.get("id"), "name": x.get("displayName") or x.get("name"),
            "volume_24h_usd": _rnd(_f(x.get("lastDailyVolume")), 2),
            "volume_7d_usd": _rnd(_f(x.get("weeklyVolume")), 2),
            "volume_30d_usd": _rnd(_f(x.get("monthlyVolume")), 2),
            "chains": x.get("chains") or [],
        })
    return rows


def _overview_bridge_rows(d: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for p in d.get("protocols", []) or []:
        v24, v7, v30 = _f(p.get("total24h")), _f(p.get("total7d")), _f(p.get("total30d"))
        chains_bd = []
        for ch, mm in (p.get("breakdown24h") or {}).items():
            v = sum(_f(x) or 0 for x in mm.values()) if isinstance(mm, dict) else 0
            if v > 0:
                chains_bd.append((ch, v))
        chains_bd.sort(key=lambda t: -t[1])
        tot = sum(v for _, v in chains_bd)
        rows.append({
            "id": p.get("id"), "name": p.get("displayName") or p.get("name"), "slug": p.get("slug"),
            "category": p.get("category"),
            "volume_24h_usd": _rnd(v24, 2), "volume_7d_usd": _rnd(v7, 2), "volume_30d_usd": _rnd(v30, 2),
            "volume_change_pct": {"1d": _f(p.get("change_1d")), "7d_over_7d": _f(p.get("change_7dover7d")),
                                  "30d_over_30d": _f(p.get("change_30dover30d"))},
            "momentum": _momentum(v24, v7, v30),
            "chains": p.get("chains") or [],
            "top_chains_24h": [{"chain_key": ch, "volume_usd": _rnd(v, 2), "share_pct": _rnd(v / tot * 100, 2) if tot else None}
                               for ch, v in chains_bd[:3]],
        })
    return rows


def _bridge_chain_rows(b: dict[str, Any]) -> list[dict[str, Any]]:
    """Per-chain bridge volume + directional net flow (incoming - outgoing)."""
    if b["mode"] == "legacy":
        return []
    agg, inn, out = b["agg"], b["in"], b["out"]
    names = _chain_name_map(agg.get("allChains") or [])
    a24, a30 = _chain_breakdown(agg, "breakdown24h"), _chain_breakdown(agg, "breakdown30d")
    i24, i30 = _chain_breakdown(inn, "breakdown24h"), _chain_breakdown(inn, "breakdown30d")
    o24, o30 = _chain_breakdown(out, "breakdown24h"), _chain_breakdown(out, "breakdown30d")
    keys = set(a24) | set(a30) | set(i24) | set(o24)
    rows = []
    for k in keys:
        vol24 = a24.get(k, 0.0)
        vol30 = a30.get(k, 0.0)
        if vol24 <= 0 and vol30 <= 0:
            continue
        net24 = i24.get(k, 0.0) - o24.get(k, 0.0)
        net30 = i30.get(k, 0.0) - o30.get(k, 0.0)
        rows.append({
            "chain": names.get(_slug(k), k),
            "chain_key": k,
            "bridge_volume_24h_usd": _rnd(vol24, 2),
            "bridge_volume_30d_usd": _rnd(vol30, 2),
            "bridge_volume_24h_vs_30d_daily_avg": _rnd(vol24 / (vol30 / 30), 3) if vol30 else None,
            "incoming_24h_usd": _rnd(i24.get(k, 0.0), 2),
            "outgoing_24h_usd": _rnd(o24.get(k, 0.0), 2),
            "net_flow_24h_usd": _rnd(net24, 2),
            "net_flow_30d_usd": _rnd(net30, 2),
            "net_flow_ratio_24h": _rnd(net24 / vol24, 4) if vol24 else None,
            "flow_direction_24h": "inflow" if net24 > 0 else "outflow" if net24 < 0 else "flat",
        })
    rows.sort(key=lambda r: -(r["bridge_volume_24h_usd"] or 0))
    return rows


async def bridge_flows(limit: int = 25) -> dict[str, Any]:
    b, hit = await cached("bridges", _load_bridges)
    if b["mode"] == "legacy":
        rows = _legacy_bridge_rows(b["legacy"])
        rows.sort(key=lambda r: -(r["volume_24h_usd"] or 0))
        chain_rows: list[dict[str, Any]] = []
        totals = {
            "volume_24h_usd": _rnd(sum(r["volume_24h_usd"] or 0 for r in rows), 2),
            "volume_7d_usd": _rnd(sum(r["volume_7d_usd"] or 0 for r in rows), 2),
            "volume_30d_usd": _rnd(sum(r["volume_30d_usd"] or 0 for r in rows), 2),
        }
        totals["momentum"] = _momentum(totals["volume_24h_usd"], totals["volume_7d_usd"], totals["volume_30d_usd"])
        bridges_tracked = len(rows)
    else:
        agg = b["agg"]
        rows = _overview_bridge_rows(agg)
        rows.sort(key=lambda r: (-(r["volume_24h_usd"] or 0), -(r["volume_7d_usd"] or 0)))
        chain_rows = _bridge_chain_rows(b)
        totals = {
            "volume_24h_usd": _rnd(_f(agg.get("total24h")), 2),
            "volume_7d_usd": _rnd(_f(agg.get("total7d")), 2),
            "volume_30d_usd": _rnd(_f(agg.get("total30d")), 2),
            "volume_change_pct": {"1d": _f(agg.get("change_1d")), "7d": _f(agg.get("change_7d")),
                                  "7d_over_7d": _f(agg.get("change_7dover7d")), "30d_over_30d": _f(agg.get("change_30dover30d"))},
            "incoming_24h_usd": _rnd(_f(b["in"].get("total24h")), 2),
            "outgoing_24h_usd": _rnd(_f(b["out"].get("total24h")), 2),
        }
        totals["momentum"] = _momentum(totals["volume_24h_usd"], totals["volume_7d_usd"], totals["volume_30d_usd"])
        bridges_tracked = len(rows)
    top = [{"rank": i, **r} for i, r in enumerate(rows[:limit], 1)]
    inflows = sorted([c for c in chain_rows if (c["net_flow_24h_usd"] or 0) > 0], key=lambda c: -(c["net_flow_24h_usd"] or 0))
    outflows = sorted([c for c in chain_rows if (c["net_flow_24h_usd"] or 0) < 0], key=lambda c: (c["net_flow_24h_usd"] or 0))
    return {
        "as_of": _now_iso(),
        "source": _bridge_sources(b),
        "cache_hit": hit,
        "params": {"limit": limit},
        "methodology": {
            "bridge_volume": "DefiLlama bridge volume in USD (incoming + outgoing counted per chain for chain breakdown)",
            "net_flow": "incoming (value withdrawn from bridges on the chain, i.e. arriving) - outgoing (value deposited into bridges on the chain, i.e. leaving); 24h and 30d",
            "momentum": "volume_24h / (volume_7d/7) and (volume_7d/7) / (volume_30d/30); accelerating if combined excess > 0.15, decelerating if < -0.15",
            "chain_breakdown_note": "per-chain 24h/30d from per-bridge chain breakdowns; DefiLlama does not publish a per-chain 7d breakdown on this endpoint, per-chain 7d is available via /overview/bridges/{chain} (not fetched to keep latency low)",
        },
        "bridges_tracked": bridges_tracked,
        "totals": totals,
        "bridges": top,
        "chain_breakdown": [{"rank": i, **c} for i, c in enumerate(chain_rows[:limit], 1)],
        "net_flow_momentum": {
            "top_inflows_24h": inflows[: min(limit, 10)],
            "top_outflows_24h": outflows[: min(limit, 10)],
        },
    }


# ================================================================ chain capital rotation
async def _load_chain_tvl() -> Any:
    async with _client() as c:
        return await _get_json(c, CHAINS_TVL_URL)


async def _load_stable_chains() -> Any:
    async with _client() as c:
        return await _get_json(c, STABLE_CHAINS_URL)


def _stable_chain_supply_changes(stables: dict[str, Any]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for s in stables.get("peggedAssets", []) or []:
        for ch, v in (s.get("chainCirculating") or {}).items():
            v = v or {}
            rec = out.setdefault(ch, {"cur": 0.0, "1d": 0.0, "7d": 0.0, "30d": 0.0})
            rec["cur"] += sum(_f(x) or 0 for x in (v.get("current") or {}).values())
            rec["1d"] += sum(_f(x) or 0 for x in (v.get("circulatingPrevDay") or {}).values())
            rec["7d"] += sum(_f(x) or 0 for x in (v.get("circulatingPrevWeek") or {}).values())
            rec["30d"] += sum(_f(x) or 0 for x in (v.get("circulatingPrevMonth") or {}).values())
    return out


def _rotation_label(score: float | None) -> str:
    if score is None:
        return "unknown"
    if score >= 40:
        return "strong_inflow"
    if score >= 12:
        return "inflow"
    if score > -12:
        return "neutral"
    if score > -40:
        return "outflow"
    return "strong_outflow"


async def chain_capital_rotation(limit: int = 25) -> dict[str, Any]:
    (tvl, h1), (sc, h2), (st, h3), (b, h4) = await asyncio.gather(
        cached("chain_tvl", _load_chain_tvl),
        cached("stable_chains", _load_stable_chains),
        cached("stables", _load_stables),
        cached("bridges", _load_bridges),
    )
    tvl_map = {x["name"]: _f(x.get("tvl")) for x in tvl if isinstance(x, dict) and x.get("name")}
    stable_map = {x["name"]: sum(_f(v) or 0 for v in (x.get("totalCirculatingUSD") or {}).values())
                  for x in sc if isinstance(x, dict) and x.get("name")}
    stable_usd_map = {x["name"]: _f((x.get("totalCirculatingUSD") or {}).get("peggedUSD")) or 0.0
                      for x in sc if isinstance(x, dict) and x.get("name")}
    supply = _stable_chain_supply_changes(st)
    bridge_rows = {r["chain"]: r for r in _bridge_chain_rows(b)}

    names = set(tvl_map) | set(stable_map) | set(bridge_rows)
    rows = []
    for n in names:
        t = tvl_map.get(n)
        stc = stable_map.get(n)
        if (t or 0) < 1_000_000 and (stc or 0) < 1_000_000:
            continue
        sup = supply.get(n) or {}
        s7 = _pct(sup.get("cur"), sup.get("7d")) if sup else None
        s1 = _pct(sup.get("cur"), sup.get("1d")) if sup else None
        s30 = _pct(sup.get("cur"), sup.get("30d")) if sup else None
        br = bridge_rows.get(n) or {}
        net24 = br.get("net_flow_24h_usd")
        net30 = br.get("net_flow_30d_usd")
        base = stc if stc else t
        bridge_net_pct = (net24 / base * 100) if net24 is not None and base else None
        bridge_net30_daily_pct = (net30 / 30 / base * 100) if net30 is not None and base else None
        stable_tvl_ratio = (stc / t) if stc is not None and t else None

        # rotation score: stablecoin supply momentum (7d) weighted with bridge net flow intensity
        parts = []
        if s7 is not None:
            parts.append((0.6, max(-100.0, min(100.0, s7 * 5))))  # +-20% 7d supply => +-100
        if bridge_net_pct is not None:
            parts.append((0.4, max(-100.0, min(100.0, bridge_net_pct * 20))))  # +-5% of stable supply => +-100
        score = sum(w * v for w, v in parts) / sum(w for w, _ in parts) if parts else None
        rows.append({
            "chain": n,
            "tvl_usd": _rnd(t, 2),
            "stablecoin_mcap_usd": _rnd(stc, 2),
            "stablecoin_usd_pegged_mcap_usd": _rnd(stable_usd_map.get(n), 2) if n in stable_usd_map else None,
            "stablecoin_to_tvl_ratio": _rnd(stable_tvl_ratio, 4),
            "stablecoin_supply_change_pct": {"1d": s1, "7d": s7, "30d": s30},
            "stablecoin_supply_change_usd_7d": _rnd(sup["cur"] - sup["7d"], 2) if sup and sup.get("7d") is not None else None,
            "bridge_volume_24h_usd": br.get("bridge_volume_24h_usd"),
            "bridge_net_flow_24h_usd": net24,
            "bridge_net_flow_30d_usd": net30,
            "bridge_net_flow_24h_pct_of_stablecoins": _rnd(bridge_net_pct, 4),
            "bridge_net_flow_30d_daily_pct_of_stablecoins": _rnd(bridge_net30_daily_pct, 4),
            "rotation_score": _rnd(score, 2),
            "rotation_label": _rotation_label(score),
        })
    rows.sort(key=lambda r: -((r["tvl_usd"] or 0) + (r["stablecoin_mcap_usd"] or 0)))
    ranked = [{"rank": i, **r} for i, r in enumerate(rows[:limit], 1)]
    scored = [r for r in rows[: max(limit, 25)] if r["rotation_score"] is not None]
    inflows = sorted(scored, key=lambda r: -r["rotation_score"])[: min(limit, 10)]
    outflows = sorted(scored, key=lambda r: r["rotation_score"])[: min(limit, 10)]
    watch = ["Base", "Ethereum", "Arbitrum", "Solana", "OP Mainnet"]
    spotlight = {r["chain"]: r for r in rows if r["chain"] in watch}

    def slim(r: dict[str, Any]) -> dict[str, Any]:
        return {k: r[k] for k in ("chain", "rotation_score", "rotation_label", "tvl_usd", "stablecoin_mcap_usd",
                                  "stablecoin_supply_change_usd_7d", "bridge_net_flow_24h_usd")}

    total_tvl = sum(v or 0 for v in tvl_map.values())
    total_st = sum(stable_map.values())
    return {
        "as_of": _now_iso(),
        "source": {"chain_tvl": CHAINS_TVL_URL, "stablecoin_chains": STABLE_CHAINS_URL, "stablecoins": STABLES_URL,
                   "bridges": _bridge_sources(b)},
        "cache_hit": {"chain_tvl": h1, "stablecoin_chains": h2, "stablecoins": h3, "bridges": h4},
        "params": {"limit": limit},
        "methodology": {
            "rotation_score": "-100..100 heuristic: 60% * clamp(stablecoin supply 7d % change * 5) + 40% * clamp(bridge net flow 24h / chain stablecoin mcap % * 20); weights renormalized if a component is missing; not financial advice",
            "labels": "strong_inflow >= 40, inflow >= 12, neutral, outflow <= -12, strong_outflow <= -40",
            "ranking": "chains ranked by TVL + stablecoin mcap; chains under $1M on both are dropped",
            "bridge_net_flow": "incoming - outgoing bridge volume on the chain (USD)",
        },
        "summary": {
            "chains_ranked": len(rows),
            "total_chain_tvl_usd": _rnd(total_tvl, 2),
            "total_stablecoin_mcap_usd": _rnd(total_st, 2),
            "label_counts": {lb: sum(1 for r in rows for _ in [0] if r["rotation_label"] == lb)
                             for lb in ("strong_inflow", "inflow", "neutral", "outflow", "strong_outflow", "unknown")},
        },
        "chains": ranked,
        "top_inflows": [slim(r) for r in inflows if r["rotation_score"] > 0],
        "top_outflows": [slim(r) for r in outflows if r["rotation_score"] < 0],
        "spotlight": {k: spotlight.get(k) for k in watch},
    }
