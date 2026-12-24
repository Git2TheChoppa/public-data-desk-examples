"""Deribit public-API analytics for crypto-options-vol-intel (no API key needed)."""

from __future__ import annotations

import asyncio
import math
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

TTL = 60.0
BASE = "https://www.deribit.com/api/v2/public"
UA = {"User-Agent": "crypto-options-vol-intel/1.0 (+x402)", "Accept": "application/json"}
SUPPORTED = ("BTC", "ETH")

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


def norm_currency(currency: str | None) -> str:
    c = (currency or "BTC").strip().upper()
    if c not in SUPPORTED:
        raise LookupError(f"unsupported currency '{currency}'; supported: BTC, ETH")
    return c


def _f(x: Any) -> float | None:
    try:
        if x is None or x == "" or isinstance(x, bool):
            return None
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _rnd(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def _ratio(a: float | None, b: float | None, n: int = 4) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return round(a / b, n)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _iso(ms: float | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="seconds")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers=UA, follow_redirects=True)


async def _get(c: httpx.AsyncClient, method: str, **params: Any) -> Any:
    r = await c.get(f"{BASE}/{method}", params=params)
    r.raise_for_status()
    d = r.json()
    if "error" in d:
        raise RuntimeError(f"deribit {method} error: {d['error']}")
    return d["result"]


# ---------------------------------------------------------------- market data

async def _load_market(cur: str) -> dict[str, Any]:
    now = _now_ms()
    async with _client() as c:
        idx, dvol, opts, opt_instr, futs, fut_instr = await asyncio.gather(
            _get(c, "get_index_price", index_name=f"{cur.lower()}_usd"),
            _get(c, "get_volatility_index_data", currency=cur, start_timestamp=now - 8 * 86400_000,
                 end_timestamp=now, resolution=3600),
            _get(c, "get_book_summary_by_currency", currency=cur, kind="option"),
            _get(c, "get_instruments", currency=cur, kind="option"),
            _get(c, "get_book_summary_by_currency", currency=cur, kind="future"),
            _get(c, "get_instruments", currency=cur, kind="future"),
        )
    return {"currency": cur, "fetched_at": _now_iso(), "index": idx, "dvol": dvol.get("data") or [],
            "options": opts, "option_instruments": opt_instr, "futures": futs, "future_instruments": fut_instr}


async def market(cur: str) -> tuple[dict[str, Any], bool]:
    return await cached(f"market:{cur}", lambda: _load_market(cur))


# ---------------------------------------------------------------- helpers

def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_delta(forward: float, strike: float, iv_pct: float, t_years: float, is_call: bool) -> float | None:
    """Black (forward) delta, undiscounted. Calls in (0,1), puts in (-1,0)."""
    if forward <= 0 or strike <= 0 or iv_pct <= 0 or t_years <= 0:
        return None
    sig = iv_pct / 100.0
    d1 = (math.log(forward / strike) + 0.5 * sig * sig * t_years) / (sig * math.sqrt(t_years))
    return _ncdf(d1) if is_call else _ncdf(d1) - 1.0


def _interp_iv_at_delta(points: list[tuple[float, float]], target: float) -> float | None:
    """points: (delta, iv). Linear interpolation in delta; nearest point if target is outside range."""
    pts = sorted(points)
    if not pts:
        return None
    for (d0, v0), (d1, v1) in zip(pts, pts[1:]):
        if d0 <= target <= d1:
            if d1 == d0:
                return v0
            w = (target - d0) / (d1 - d0)
            return v0 + w * (v1 - v0)
    return min(pts, key=lambda p: abs(p[0] - target))[1]


def _dvol_summary(rows: list[list[float]]) -> dict[str, Any]:
    rows = sorted((r for r in rows if len(r) >= 5), key=lambda r: r[0])
    if not rows:
        return {"available": False}
    last_ts, _, _, _, last = rows[-1]

    def close_at(ms_ago: float) -> float | None:
        tgt = last_ts - ms_ago
        cands = [r for r in rows if r[0] <= tgt]
        return cands[-1][4] if cands else None

    c24, c7d = close_at(86400_000), close_at(7 * 86400_000)
    win = [r for r in rows if r[0] >= last_ts - 86400_000]
    win7 = rows
    chg24 = (last - c24) if c24 is not None else None
    return {
        "available": True,
        "dvol": _rnd(last),
        "as_of": _iso(last_ts),
        "change_24h_points": _rnd(chg24),
        "change_24h_pct": _rnd(chg24 / c24 * 100) if (chg24 is not None and c24) else None,
        "change_7d_points": _rnd(last - c7d) if c7d is not None else None,
        "high_24h": _rnd(max(r[2] for r in win)),
        "low_24h": _rnd(min(r[3] for r in win)),
        "high_7d": _rnd(max(r[2] for r in win7)),
        "low_7d": _rnd(min(r[3] for r in win7)),
        "hourly_points": len(rows),
    }


def _parse_options(m: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """Group live option book summaries by expiry timestamp."""
    meta = {i["instrument_name"]: i for i in m["option_instruments"]}
    by_exp: dict[int, dict[str, Any]] = {}
    for b in m["options"]:
        name = b.get("instrument_name", "")
        info = meta.get(name)
        parts = name.split("-")
        if len(parts) != 4:
            continue
        if info is None:
            continue
        exp = int(info["expiration_timestamp"])
        strike = float(info["strike"])
        is_call = info["option_type"] == "call"
        g = by_exp.setdefault(exp, {"expiry_code": parts[1], "settlement_period": info.get("settlement_period"),
                                    "calls": [], "puts": [], "underlying_price": None})
        row = {"instrument": name, "strike": strike, "mark_iv": _f(b.get("mark_iv")),
               "open_interest": _f(b.get("open_interest")) or 0.0, "volume": _f(b.get("volume")) or 0.0,
               "volume_usd": _f(b.get("volume_usd")) or 0.0, "bid_iv": None, "ask_iv": None,
               "mark_price": _f(b.get("mark_price"))}
        (g["calls"] if is_call else g["puts"]).append(row)
        if b.get("underlying_price"):
            g["underlying_price"] = float(b["underlying_price"])
    return by_exp


def _expiry_surface(exp: int, g: dict[str, Any], now: int, index: float) -> dict[str, Any] | None:
    t_days = (exp - now) / 86400_000
    if t_days <= 0:
        return None
    t_years = t_days / 365.0
    fwd = g["underlying_price"] or index
    calls = sorted(g["calls"], key=lambda r: r["strike"])
    puts = sorted(g["puts"], key=lambda r: r["strike"])
    strikes = sorted({r["strike"] for r in calls + puts})
    if not strikes:
        return None
    atm_k = min(strikes, key=lambda k: abs(k - fwd))
    atm_ivs = [r["mark_iv"] for r in calls + puts if r["strike"] == atm_k and r["mark_iv"]]
    atm_iv = sum(atm_ivs) / len(atm_ivs) if atm_ivs else None

    call_pts = []
    for r in calls:
        if r["mark_iv"] and r["strike"] >= atm_k * 0.98:
            d = bs_delta(fwd, r["strike"], r["mark_iv"], t_years, True)
            if d is not None and 0.02 < d < 0.98:
                call_pts.append((d, r["mark_iv"]))
    put_pts = []
    for r in puts:
        if r["mark_iv"] and r["strike"] <= atm_k * 1.02:
            d = bs_delta(fwd, r["strike"], r["mark_iv"], t_years, False)
            if d is not None and -0.98 < d < -0.02:
                put_pts.append((d, r["mark_iv"]))
    c25 = _interp_iv_at_delta(call_pts, 0.25)
    p25 = _interp_iv_at_delta(put_pts, -0.25)

    def nearest_strike_iv(rows: list[dict[str, Any]], target: float) -> dict[str, Any] | None:
        cands = [r for r in rows if r["mark_iv"]]
        if not cands:
            return None
        r = min(cands, key=lambda x: abs(x["strike"] - target))
        return {"strike": r["strike"], "moneyness_pct": _rnd((r["strike"] / fwd - 1) * 100), "mark_iv": r["mark_iv"]}

    otm_put = nearest_strike_iv(puts, fwd * 0.90)
    otm_call = nearest_strike_iv(calls, fwd * 1.10)

    call_oi = sum(r["open_interest"] for r in calls)
    put_oi = sum(r["open_interest"] for r in puts)
    return {
        "expiry": g["expiry_code"],
        "expiry_utc": _iso(exp),
        "settlement_period": g["settlement_period"],
        "days_to_expiry": round(t_days, 3),
        "forward_price": _rnd(fwd),
        "atm_strike": atm_k,
        "atm_iv": _rnd(atm_iv),
        "call_25d_iv": _rnd(c25),
        "put_25d_iv": _rnd(p25),
        "skew_25d_put_minus_call": _rnd(p25 - c25) if (p25 is not None and c25 is not None) else None,
        "risk_reversal_25d_call_minus_put": _rnd(c25 - p25) if (p25 is not None and c25 is not None) else None,
        "butterfly_25d": _rnd((c25 + p25) / 2 - atm_iv) if (p25 is not None and c25 is not None and atm_iv) else None,
        "otm_10pct_put": otm_put,
        "otm_10pct_call": otm_call,
        "otm_skew_10pct_put_minus_call": _rnd(otm_put["mark_iv"] - otm_call["mark_iv"]) if (otm_put and otm_call) else None,
        "open_interest": {"calls": round(call_oi, 2), "puts": round(put_oi, 2), "put_call_ratio": _ratio(put_oi, call_oi)},
        "volume_24h": {"calls": round(sum(r["volume"] for r in calls), 2), "puts": round(sum(r["volume"] for r in puts), 2)},
        "strikes_listed": len(strikes),
    }


def _surface(m: dict[str, Any]) -> list[dict[str, Any]]:
    now = _now_ms()
    index = float(m["index"]["index_price"])
    out = []
    for exp, g in _parse_options(m).items():
        s = _expiry_surface(exp, g, now, index)
        if s:
            out.append(s)
    out.sort(key=lambda s: s["days_to_expiry"])
    return out


def _term_structure(surface: list[dict[str, Any]], dvol: float | None) -> dict[str, Any]:
    pts = [s for s in surface if s["atm_iv"]]
    if len(pts) < 2:
        return {"shape": "insufficient_data"}
    front = pts[0]
    # ~30d reference: expiry closest to 30 days (min 7d to avoid expiry noise)
    ref_pool = [s for s in pts if s["days_to_expiry"] >= 7] or pts
    m30 = min(ref_pool, key=lambda s: abs(s["days_to_expiry"] - 30))
    back = pts[-1]
    slope = back["atm_iv"] - front["atm_iv"]
    if front["days_to_expiry"] < 3 and len(pts) > 2:
        slope_stable = back["atm_iv"] - pts[1]["atm_iv"]
    else:
        slope_stable = slope
    shape = "contango (upward-sloping)" if slope_stable > 1.5 else "backwardation (inverted)" if slope_stable < -1.5 else "flat"
    return {
        "shape": shape,
        "front_expiry": {"expiry": front["expiry"], "days_to_expiry": front["days_to_expiry"], "atm_iv": front["atm_iv"]},
        "approx_30d_expiry": {"expiry": m30["expiry"], "days_to_expiry": m30["days_to_expiry"], "atm_iv": m30["atm_iv"]},
        "back_expiry": {"expiry": back["expiry"], "days_to_expiry": back["days_to_expiry"], "atm_iv": back["atm_iv"]},
        "back_minus_front_atm_iv": _rnd(slope),
        "dvol_minus_30d_atm_iv": _rnd(dvol - m30["atm_iv"]) if (dvol is not None and m30["atm_iv"]) else None,
    }


def _futures(m: dict[str, Any]) -> dict[str, Any]:
    now = _now_ms()
    index = float(m["index"]["index_price"])
    meta = {i["instrument_name"]: i for i in m["future_instruments"]}
    perp = None
    dated = []
    for b in m["futures"]:
        name = b["instrument_name"]
        info = meta.get(name, {})
        mark = _f(b.get("mark_price"))
        oi_usd = _f(b.get("open_interest"))
        if name.endswith("-PERPETUAL"):
            basis = (mark / index - 1) * 100 if mark else None
            f8 = _f(b.get("funding_8h"))
            perp = {
                "instrument": name,
                "mark_price": _rnd(mark),
                "basis_pct": _rnd(basis, 4),
                "current_funding": _f(b.get("current_funding")),
                "funding_8h": f8,
                "funding_8h_pct": _rnd(f8 * 100, 5) if f8 is not None else None,
                "funding_annualized_pct": _rnd(f8 * 3 * 365 * 100) if f8 is not None else None,
                "open_interest_usd": _rnd(oi_usd, 0),
                "volume_24h_usd": _rnd(_f(b.get("volume_usd")), 0),
            }
            continue
        exp = info.get("expiration_timestamp")
        if not exp or mark is None:
            continue
        days = (exp - now) / 86400_000
        if days <= 0:
            continue
        basis = (mark / index - 1) * 100
        dated.append({
            "instrument": name,
            "expiry_utc": _iso(exp),
            "settlement_period": info.get("settlement_period"),
            "days_to_expiry": round(days, 4),
            "mark_price": _rnd(mark),
            "bid": _rnd(_f(b.get("bid_price"))),
            "ask": _rnd(_f(b.get("ask_price"))),
            "basis_abs": _rnd(mark - index),
            "basis_pct": round(basis, 4),
            "annualized_basis_apr_pct": round(basis * 365.0 / days, 3),
            "open_interest_usd": _rnd(oi_usd, 0),
            "volume_24h_usd": _rnd(_f(b.get("volume_usd")), 0),
        })
    dated.sort(key=lambda x: x["days_to_expiry"])

    stable = [d for d in dated if d["days_to_expiry"] >= 2] or dated
    front = stable[0] if stable else None
    back = dated[-1] if dated else None
    # calendar spreads between consecutive dated contracts (front->back)
    cal = []
    for a, b2 in zip(dated, dated[1:]):
        if a["mark_price"] and b2["mark_price"]:
            spread = (b2["mark_price"] / a["mark_price"] - 1) * 100
            dd = b2["days_to_expiry"] - a["days_to_expiry"]
            cal.append({"from": a["instrument"], "to": b2["instrument"], "spread_pct": round(spread, 4),
                        "annualized_spread_pct": round(spread * 365.0 / dd, 3) if dd > 0 else None})
    if dated:
        pos = sum(1 for d in dated if d["basis_pct"] > 0.02)
        neg = sum(1 for d in dated if d["basis_pct"] < -0.02)
        if pos and not neg:
            shape = "contango"
        elif neg and not pos:
            shape = "backwardation"
        elif not pos and not neg:
            shape = "flat"
        else:
            shape = "mixed"
        if front and back and front is not back:
            slope = back["annualized_basis_apr_pct"] - front["annualized_basis_apr_pct"]
            slope_label = "steepening" if slope > 1 else "flattening/inverting" if slope < -1 else "flat slope"
        else:
            slope, slope_label = None, None
    else:
        shape, slope, slope_label = "no_dated_futures", None, None
    front_month = next((d for d in dated if d["settlement_period"] == "month"), front)
    return {
        "index_price": _rnd(index),
        "perpetual": perp,
        "dated_futures": dated,
        "front_month": front_month,
        "curve": {
            "shape": shape,
            "contracts_in_contango": sum(1 for d in dated if d["basis_pct"] > 0.02),
            "contracts_in_backwardation": sum(1 for d in dated if d["basis_pct"] < -0.02),
            "front_reference": front["instrument"] if front else None,
            "front_annualized_basis_apr_pct": front["annualized_basis_apr_pct"] if front else None,
            "back_reference": back["instrument"] if back else None,
            "back_annualized_basis_apr_pct": back["annualized_basis_apr_pct"] if back else None,
            "back_minus_front_annualized_apr_pct": _rnd(slope, 3),
            "slope": slope_label,
            "calendar_spreads": cal,
        },
    }


def _flow(m: dict[str, Any]) -> dict[str, Any]:
    now = _now_ms()
    index = float(m["index"]["index_price"])
    by_exp = _parse_options(m)
    tot = {"call_oi": 0.0, "put_oi": 0.0, "call_vol": 0.0, "put_vol": 0.0, "call_vol_usd": 0.0, "put_vol_usd": 0.0}
    per_exp = []
    strike_oi: dict[float, dict[str, float]] = {}
    for exp in sorted(by_exp):
        g = by_exp[exp]
        if (exp - now) <= 0:
            continue
        c_oi = sum(r["open_interest"] for r in g["calls"])
        p_oi = sum(r["open_interest"] for r in g["puts"])
        c_v = sum(r["volume"] for r in g["calls"])
        p_v = sum(r["volume"] for r in g["puts"])
        tot["call_oi"] += c_oi; tot["put_oi"] += p_oi; tot["call_vol"] += c_v; tot["put_vol"] += p_v
        tot["call_vol_usd"] += sum(r["volume_usd"] for r in g["calls"])
        tot["put_vol_usd"] += sum(r["volume_usd"] for r in g["puts"])
        for r in g["calls"]:
            strike_oi.setdefault(r["strike"], {"call": 0.0, "put": 0.0})["call"] += r["open_interest"]
        for r in g["puts"]:
            strike_oi.setdefault(r["strike"], {"call": 0.0, "put": 0.0})["put"] += r["open_interest"]
        per_exp.append({
            "expiry": g["expiry_code"], "expiry_utc": _iso(exp), "days_to_expiry": round((exp - now) / 86400_000, 3),
            "call_open_interest": round(c_oi, 2), "put_open_interest": round(p_oi, 2),
            "put_call_oi_ratio": _ratio(p_oi, c_oi),
            "call_volume_24h": round(c_v, 2), "put_volume_24h": round(p_v, 2),
            "put_call_volume_ratio": _ratio(p_v, c_v),
            "max_pain_strike": _max_pain(g),
        })
    top = sorted(strike_oi.items(), key=lambda kv: -(kv[1]["call"] + kv[1]["put"]))[:10]
    top_strikes = [{"strike": k, "distance_from_index_pct": _rnd((k / index - 1) * 100),
                    "call_open_interest": round(v["call"], 2), "put_open_interest": round(v["put"], 2),
                    "total_open_interest": round(v["call"] + v["put"], 2)} for k, v in top]
    # largest OI expiry -> headline max pain
    big = max(per_exp, key=lambda e: e["call_open_interest"] + e["put_open_interest"]) if per_exp else None
    pcr_oi = _ratio(tot["put_oi"], tot["call_oi"])
    if pcr_oi is None:
        sentiment = "unknown"
    elif pcr_oi < 0.6:
        sentiment = "call-heavy (bullish positioning)"
    elif pcr_oi > 1.0:
        sentiment = "put-heavy (defensive/bearish positioning)"
    else:
        sentiment = "balanced"
    return {
        "totals": {
            "call_open_interest": round(tot["call_oi"], 2),
            "put_open_interest": round(tot["put_oi"], 2),
            "total_open_interest": round(tot["call_oi"] + tot["put_oi"], 2),
            "total_open_interest_usd": round((tot["call_oi"] + tot["put_oi"]) * index, 0),
            "put_call_oi_ratio": pcr_oi,
            "call_volume_24h": round(tot["call_vol"], 2),
            "put_volume_24h": round(tot["put_vol"], 2),
            "total_volume_24h": round(tot["call_vol"] + tot["put_vol"], 2),
            "call_volume_24h_usd": round(tot["call_vol_usd"], 0),
            "put_volume_24h_usd": round(tot["put_vol_usd"], 0),
            "put_call_volume_ratio": _ratio(tot["put_vol"], tot["call_vol"]),
            "positioning": sentiment,
            "oi_unit": f"{m['currency']} (1 contract = 1 {m['currency']})",
        },
        "by_expiry": per_exp,
        "top_oi_strikes_all_expiries": top_strikes,
        "largest_oi_expiry_max_pain": {"expiry": big["expiry"], "max_pain_strike": big["max_pain_strike"]} if big else None,
    }


def _max_pain(g: dict[str, Any]) -> float | None:
    strikes = sorted({r["strike"] for r in g["calls"] + g["puts"]})
    if not strikes:
        return None
    best, best_pain = None, None
    for k in strikes:
        pain = sum(max(0.0, k - r["strike"]) * r["open_interest"] for r in g["calls"])
        pain += sum(max(0.0, r["strike"] - k) * r["open_interest"] for r in g["puts"])
        if best_pain is None or pain < best_pain:
            best, best_pain = k, pain
    return best


def _source(cur: str) -> dict[str, Any]:
    return {
        "provider": "Deribit public API (unauthenticated)",
        "endpoints": [
            f"{BASE}/get_volatility_index_data?currency={cur}",
            f"{BASE}/get_index_price?index_name={cur.lower()}_usd",
            f"{BASE}/get_book_summary_by_currency?currency={cur}&kind=option",
            f"{BASE}/get_book_summary_by_currency?currency={cur}&kind=future",
            f"{BASE}/get_instruments?currency={cur}&kind=option|future",
        ],
        "cache_ttl_seconds": int(TTL),
    }


METHODOLOGY = {
    "atm_iv": "mark IV averaged over the call and put at the strike nearest the expiry's forward (underlying_price).",
    "delta": "Black forward delta computed from mark IV, forward and time to expiry (Deribit book summaries carry no greeks).",
    "skew_25d": "IV interpolated at +0.25 call delta and -0.25 put delta; skew = put_25d_iv - call_25d_iv (positive = puts richer = downside hedging demand).",
    "basis": "basis_pct = (future mark / index - 1) * 100; annualized_basis_apr_pct = basis_pct * 365 / days_to_expiry.",
    "max_pain": "strike minimizing total intrinsic value paid to option holders at expiry, weighted by open interest.",
    "disclaimer": "Informational market data only; not financial advice.",
}


# ---------------------------------------------------------------- public handlers

async def iv_surface(currency: str | None = "BTC") -> dict[str, Any]:
    cur = norm_currency(currency)
    m, hit = await market(cur)
    surface = _surface(m)
    if not surface:
        raise RuntimeError("no live option expiries returned by Deribit")
    dv = _dvol_summary(m["dvol"])
    return {
        "currency": cur,
        "generated_at": _now_iso(),
        "data_fetched_at": m["fetched_at"],
        "cache_hit": hit,
        "index_price": _rnd(float(m["index"]["index_price"])),
        "dvol": dv,
        "iv_term_structure": _term_structure(surface, dv.get("dvol")),
        "expiries": surface,
        "methodology": METHODOLOGY,
        "source": _source(cur),
    }


async def futures_basis(currency: str | None = "BTC") -> dict[str, Any]:
    cur = norm_currency(currency)
    m, hit = await market(cur)
    f = _futures(m)
    if not f["dated_futures"] and not f["perpetual"]:
        raise RuntimeError("no futures returned by Deribit")
    return {
        "currency": cur,
        "generated_at": _now_iso(),
        "data_fetched_at": m["fetched_at"],
        "cache_hit": hit,
        **f,
        "methodology": METHODOLOGY,
        "source": _source(cur),
    }


def _headline(cur: str, m: dict[str, Any]) -> dict[str, Any]:
    flow = _flow(m)
    dv = _dvol_summary(m["dvol"])
    f = _futures(m)
    surf = _surface(m)
    ts = _term_structure(surf, dv.get("dvol"))
    fm = f.get("front_month")
    return {
        "currency": cur,
        "index_price": _rnd(float(m["index"]["index_price"])),
        "dvol": dv,
        **flow,
        "iv_term_structure_shape": ts.get("shape"),
        "approx_30d_atm_iv": (ts.get("approx_30d_expiry") or {}).get("atm_iv"),
        "front_month_futures_basis": None if not fm else {
            "instrument": fm["instrument"], "days_to_expiry": fm["days_to_expiry"], "basis_pct": fm["basis_pct"],
            "annualized_basis_apr_pct": fm["annualized_basis_apr_pct"], "open_interest_usd": fm["open_interest_usd"]},
        "futures_curve_shape": f["curve"]["shape"],
        "perpetual": f["perpetual"],
    }


async def options_flow_summary(currency: str | None = "BTC") -> dict[str, Any]:
    cur = norm_currency(currency)
    (m, hit), (mb, _), (me, _) = await asyncio.gather(market(cur), market("BTC"), market("ETH"))
    primary = _headline(cur, m)
    btc, eth = _headline("BTC", mb), _headline("ETH", me)
    combined = {
        "btc_eth_total_open_interest_usd": round((btc["totals"]["total_open_interest_usd"] or 0) + (eth["totals"]["total_open_interest_usd"] or 0), 0),
        "btc_eth_total_volume_24h_usd": round(
            btc["totals"]["call_volume_24h_usd"] + btc["totals"]["put_volume_24h_usd"]
            + eth["totals"]["call_volume_24h_usd"] + eth["totals"]["put_volume_24h_usd"], 0),
        "btc_share_of_oi_usd_pct": None,
    }
    if combined["btc_eth_total_open_interest_usd"]:
        combined["btc_share_of_oi_usd_pct"] = round(btc["totals"]["total_open_interest_usd"] / combined["btc_eth_total_open_interest_usd"] * 100, 2)
    return {
        "currency": cur,
        "generated_at": _now_iso(),
        "data_fetched_at": m["fetched_at"],
        "cache_hit": hit,
        **primary,
        "combined_btc_eth": combined,
        "by_currency": {
            c: {"index_price": h["index_price"], "dvol": h["dvol"].get("dvol"), "totals": h["totals"],
                "largest_oi_expiry_max_pain": h["largest_oi_expiry_max_pain"],
                "front_month_futures_basis": h["front_month_futures_basis"], "futures_curve_shape": h["futures_curve_shape"],
                "top_oi_strikes_all_expiries": h["top_oi_strikes_all_expiries"][:5]}
            for c, h in (("BTC", btc), ("ETH", eth))
        },
        "methodology": METHODOLOGY,
        "source": _source(cur),
    }
