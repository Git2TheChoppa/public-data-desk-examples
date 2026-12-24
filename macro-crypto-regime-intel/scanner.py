"""Macro (US Treasury) + crypto spot/perp breadth analytics for macro-crypto-regime-intel.

All upstream sources are public and unauthenticated:
- US Treasury daily par yield curve + real (TIPS) yield curve CSV (home.treasury.gov)
- US Treasury Fiscal Data: avg_interest_rates (monthly avg rates on bills/notes/bonds/TIPS/FRNs), debt_to_penny
- Kraken public Ticker (spot), Coinbase Exchange product stats (spot, fallback), Hyperliquid metaAndAssetCtxs (perps)
"""

from __future__ import annotations

import asyncio
import csv
import io
import math
import statistics
import time
from datetime import date, datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

TTL = 50.0
TREASURY_TTL = 900.0  # Treasury data changes at most daily
UA = {"User-Agent": "macro-crypto-regime-intel/1.0 (+x402)", "Accept": "*/*"}

CURVE_CSV = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all"
FISCAL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od"
KRAKEN_TICKER = "https://api.kraken.com/0/public/Ticker"
COINBASE_STATS = "https://api.exchange.coinbase.com/products/{pair}/stats"
HL_INFO = "https://api.hyperliquid.xyz/info"

ASSETS = ["BTC", "ETH", "SOL", "XRP", "DOGE", "LINK", "AAVE", "SUI", "AVAX", "BNB",
          "ADA", "LTC", "DOT", "HYPE", "TRX", "UNI", "NEAR", "APT", "BCH"]
KRAKEN_REQ = {"BTC": "XBTUSD", "ETH": "ETHUSD", "XRP": "XRPUSD", "DOGE": "DOGEUSD", "LTC": "LTCUSD"}
KRAKEN_RES = {"XXBTZUSD": "BTC", "XETHZUSD": "ETH", "XXRPZUSD": "XRP", "XDGUSD": "DOGE", "XLTCZUSD": "LTC"}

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
        if isinstance(x, str) and x.strip().lower() in ("null", "n/a", "na"):
            return None
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _rnd(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=8.0), headers=UA, follow_redirects=True)


async def _req(c: httpx.AsyncClient, method: str, url: str, *, params: dict[str, Any] | None = None,
               json_body: Any = None, retries: int = 1) -> httpx.Response:
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = await c.request(method, url, params=params, json=json_body)
            if r.status_code == 429 or r.status_code >= 500:
                last = RuntimeError(f"HTTP {r.status_code} from {url}")
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            r.raise_for_status()
            return r
        except (httpx.TransportError, ValueError) as exc:
            last = exc
            await asyncio.sleep(0.5 * (attempt + 1))
    raise RuntimeError(str(last) if last else f"request failed: {url}")


async def _get_json(c: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None) -> Any:
    return (await _req(c, "GET", url, params=params)).json()


async def _safe(coro: Awaitable[Any]) -> tuple[Any, str | None]:
    try:
        return await coro, None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {str(exc)[:160]}"


# ---------------------------------------------------------------- US Treasury

TENORS = [("1 Mo", "1m", 1 / 12), ("3 Mo", "3m", 0.25), ("6 Mo", "6m", 0.5), ("1 Yr", "1y", 1), ("2 Yr", "2y", 2),
          ("3 Yr", "3y", 3), ("5 Yr", "5y", 5), ("7 Yr", "7y", 7), ("10 Yr", "10y", 10), ("20 Yr", "20y", 20),
          ("30 Yr", "30y", 30)]
REAL_TENORS = [("5 YR", "5y"), ("7 YR", "7y"), ("10 YR", "10y"), ("20 YR", "20y"), ("30 YR", "30y")]


def _parse_curve_csv(text: str) -> list[dict[str, Any]]:
    rows = list(csv.DictReader(io.StringIO(text)))
    out = []
    for r in rows:
        try:
            d = datetime.strptime(r["Date"].strip(), "%m/%d/%Y").date()
        except Exception:  # noqa: BLE001
            continue
        out.append({"date": d, **{k.strip(): v for k, v in r.items() if k and k != "Date"}})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


async def _curve_rows(c: httpx.AsyncClient, kind: str) -> list[dict[str, Any]]:
    year = datetime.now(timezone.utc).year
    rows: list[dict[str, Any]] = []
    for y in (year, year - 1):
        r = await _req(c, "GET", CURVE_CSV.format(year=y),
                       params={"type": kind, "field_tdr_date_value": str(y), "page": "", "_format": "csv"})
        rows += _parse_curve_csv(r.text)
        # enough history for ~1y lookback (≈ 252 trading days) once we have > 260 rows
        if len(rows) > 265:
            break
    rows.sort(key=lambda x: x["date"], reverse=True)
    if not rows:
        raise RuntimeError(f"no rows in Treasury {kind} CSV")
    return rows


async def _avg_rates(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    d = await _get_json(c, f"{FISCAL}/avg_interest_rates", {"sort": "-record_date", "page[size]": "250"})
    return d.get("data") or []


async def _debt(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    d = await _get_json(c, f"{FISCAL}/debt_to_penny", {"sort": "-record_date", "page[size]": "30"})
    return d.get("data") or []


def _at_or_before(rows: list[dict[str, Any]], target: date) -> dict[str, Any] | None:
    for r in rows:  # rows sorted newest first
        if r["date"] <= target:
            return r
    return None


def _shift_days(d: date, days: int) -> date:
    return date.fromordinal(d.toordinal() - days)


def _bp(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else round((a - b) * 100, 1)


def _curve_block(rows: list[dict[str, Any]]) -> dict[str, Any]:
    latest = rows[0]
    d0 = latest["date"]
    prev = rows[1] if len(rows) > 1 else None
    wk = _at_or_before(rows[1:], _shift_days(d0, 7))
    mo = _at_or_before(rows[1:], _shift_days(d0, 30))
    yr = _at_or_before(rows[1:], _shift_days(d0, 365))
    curve: dict[str, Any] = {}
    for col, key, _ in TENORS:
        v = _f(latest.get(col))
        curve[key] = {
            "yield_pct": v,
            "change_bp": {
                "1d": _bp(v, _f(prev.get(col)) if prev else None),
                "1w": _bp(v, _f(wk.get(col)) if wk else None),
                "1m": _bp(v, _f(mo.get(col)) if mo else None),
                "1y": _bp(v, _f(yr.get(col)) if yr else None),
            },
        }
    y = {k: curve[k]["yield_pct"] for k in curve}

    def spread(a: str, b: str) -> float | None:
        return None if y.get(a) is None or y.get(b) is None else round((y[a] - y[b]) * 100, 1)

    s_10_2, s_10_3m, s_30_5, s_5_2 = spread("10y", "2y"), spread("10y", "3m"), spread("30y", "5y"), spread("5y", "2y")

    def slope_then(row: dict[str, Any] | None, a: str, b: str) -> float | None:
        if not row:
            return None
        ca = next(c for c, k, _ in TENORS if k == a)
        cb = next(c for c, k, _ in TENORS if k == b)
        return _bp(_f(row.get(ca)), _f(row.get(cb)))

    belly = None
    if None not in (y.get("2y"), y.get("5y"), y.get("10y")):
        belly = round((2 * y["5y"] - y["2y"] - y["10y"]) * 100, 1)
    shape = "unknown"
    if s_10_2 is not None and s_10_3m is not None:
        if s_10_2 < 0 and s_10_3m < 0:
            shape = "inverted"
        elif s_10_2 < 0 or s_10_3m < 0:
            shape = "partially_inverted"
        elif s_10_2 < 25:
            shape = "flat"
        else:
            shape = "normal_upward"
    hist_10y = [_f(r.get("10 Yr")) for r in rows[:252]]
    hist_10y = [h for h in hist_10y if h is not None]
    pct_rank = None
    if hist_10y and y.get("10y") is not None:
        pct_rank = round(100 * sum(1 for h in hist_10y if h <= y["10y"]) / len(hist_10y), 1)
    return {
        "record_date": d0.isoformat(),
        "previous_record_date": prev["date"].isoformat() if prev else None,
        "comparison_dates": {"1w": wk["date"].isoformat() if wk else None, "1m": mo["date"].isoformat() if mo else None,
                             "1y": yr["date"].isoformat() if yr else None},
        "par_yield_curve_pct": curve,
        "slopes_bp": {
            "10y_minus_2y": s_10_2, "10y_minus_3m": s_10_3m, "30y_minus_5y": s_30_5, "5y_minus_2y": s_5_2,
            "10y_minus_2y_1m_ago": slope_then(mo, "10y", "2y"), "10y_minus_3m_1m_ago": slope_then(mo, "10y", "3m"),
            "butterfly_2s5s10s": belly,
        },
        "inversion": {"10y_2y_inverted": None if s_10_2 is None else s_10_2 < 0,
                      "10y_3m_inverted": None if s_10_3m is None else s_10_3m < 0, "curve_shape": shape},
        "ten_year": {"yield_pct": y.get("10y"), "percentile_in_trailing_year": pct_rank,
                     "trailing_year_low": min(hist_10y) if hist_10y else None,
                     "trailing_year_high": max(hist_10y) if hist_10y else None},
    }


def _real_block(rows: list[dict[str, Any]], nominal: dict[str, Any]) -> dict[str, Any]:
    latest = rows[0]
    mo = _at_or_before(rows[1:], _shift_days(latest["date"], 30))
    real = {}
    for col, key in REAL_TENORS:
        v = _f(latest.get(col))
        real[key] = {"real_yield_pct": v, "change_bp_1m": _bp(v, _f(mo.get(col)) if mo else None)}
    be = {}
    nom = nominal.get("par_yield_curve_pct") or {}
    for _, key in REAL_TENORS:
        n = (nom.get(key) or {}).get("yield_pct")
        r = real[key]["real_yield_pct"]
        be[key] = None if n is None or r is None else round(n - r, 2)
    return {"record_date": latest["date"].isoformat(), "tips_real_yields": real,
            "breakeven_inflation_pct": be,
            "note": "Breakeven = nominal par yield minus TIPS real yield at the same tenor."}


AVG_KEYS = {
    "Treasury Bills": "bills", "Treasury Notes": "notes", "Treasury Bonds": "bonds",
    "Treasury Inflation-Protected Securities (TIPS)": "tips", "Treasury Floating Rate Notes (FRN)": "frn",
    "Total Marketable": "total_marketable", "Total Interest-bearing Debt": "total_interest_bearing",
}


def _avg_block(data: list[dict[str, Any]]) -> dict[str, Any]:
    by_date: dict[str, dict[str, float | None]] = {}
    for x in data:
        k = AVG_KEYS.get(x.get("security_desc"))
        if k:
            by_date.setdefault(x["record_date"], {})[k] = _f(x.get("avg_interest_rate_amt"))
    dates = sorted(by_date, reverse=True)
    if not dates:
        raise RuntimeError("no avg_interest_rates rows")
    latest = dates[0]
    prev = dates[1] if len(dates) > 1 else None
    yago = next((d for d in dates if d <= _shift_days(date.fromisoformat(latest), 360).isoformat()), None)
    out = {}
    for k in AVG_KEYS.values():
        v = by_date[latest].get(k)
        out[k] = {"avg_rate_pct": v,
                  "change_bp_mom": _bp(v, by_date[prev].get(k)) if prev else None,
                  "change_bp_yoy": _bp(v, by_date[yago].get(k)) if yago else None}
    return {"record_date": latest, "previous_record_date": prev, "year_ago_record_date": yago,
            "average_interest_rates_on_treasury_securities": out,
            "note": "Monthly Fiscal Data series: average interest rate paid on outstanding Treasury securities (not market yields)."}


def _debt_block(data: list[dict[str, Any]]) -> dict[str, Any]:
    rows = sorted(data, key=lambda x: x["record_date"], reverse=True)
    if not rows:
        raise RuntimeError("no debt_to_penny rows")
    latest = rows[0]
    tot = _f(latest.get("tot_pub_debt_out_amt"))
    mo = next((r for r in rows[1:] if r["record_date"] <= _shift_days(date.fromisoformat(latest["record_date"]), 30).isoformat()), None)
    prev_tot = _f(mo.get("tot_pub_debt_out_amt")) if mo else None
    return {"record_date": latest["record_date"], "total_public_debt_usd": tot,
            "debt_held_by_public_usd": _f(latest.get("debt_held_public_amt")),
            "intragovernmental_usd": _f(latest.get("intragov_hold_amt")),
            "change_30d_usd": None if tot is None or prev_tot is None else round(tot - prev_tot, 2)}


async def _load_treasury() -> dict[str, Any]:
    async with _client() as c:
        (curve, e_curve), (real, e_real), (avg, e_avg), (debt, e_debt) = await asyncio.gather(
            _safe(_curve_rows(c, "daily_treasury_yield_curve")),
            _safe(_curve_rows(c, "daily_treasury_real_yield_curve")),
            _safe(_avg_rates(c)),
            _safe(_debt(c)),
        )
    errors = {k: v for k, v in {"par_yield_curve": e_curve, "real_yield_curve": e_real,
                                "avg_interest_rates": e_avg, "debt_to_penny": e_debt}.items() if v}
    out: dict[str, Any] = {"sources": {
        "par_yield_curve": CURVE_CSV.format(year="YYYY") + "?type=daily_treasury_yield_curve",
        "real_yield_curve": CURVE_CSV.format(year="YYYY") + "?type=daily_treasury_real_yield_curve",
        "avg_interest_rates": f"{FISCAL}/avg_interest_rates",
        "debt_to_penny": f"{FISCAL}/debt_to_penny",
    }}
    if curve:
        out.update(_curve_block(curve))
    if real:
        try:
            out["real_yields_tips"] = _real_block(real, out)
        except Exception as exc:  # noqa: BLE001
            errors["real_yield_curve"] = str(exc)[:160]
    if avg:
        try:
            out["fiscal_data_average_rates"] = _avg_block(avg)
        except Exception as exc:  # noqa: BLE001
            errors["avg_interest_rates"] = str(exc)[:160]
    if debt:
        try:
            out["total_public_debt"] = _debt_block(debt)
        except Exception as exc:  # noqa: BLE001
            errors["debt_to_penny"] = str(exc)[:160]
    if not curve and not avg:
        raise RuntimeError(f"all Treasury sources failed: {errors}")
    out["upstream_errors"] = errors
    return out


def _yield_pressure(t: dict[str, Any]) -> dict[str, Any]:
    """0-100: higher = tighter financial conditions from the Treasury side (high/rising long yields, high real yields)."""
    score = 50.0
    drivers: list[str] = []
    ten = t.get("ten_year") or {}
    y10 = ten.get("yield_pct")
    pr = ten.get("percentile_in_trailing_year")
    if pr is not None:
        score += (pr - 50) * 0.4
        drivers.append(f"10Y yield {y10}% is at the {pr}th percentile of its trailing year")
    c1m = (((t.get("par_yield_curve_pct") or {}).get("10y") or {}).get("change_bp") or {}).get("1m")
    if c1m is not None:
        score += max(-20, min(20, c1m * 0.4))
        drivers.append(f"10Y yield {'rose' if c1m > 0 else 'fell' if c1m < 0 else 'was unchanged'} {abs(c1m)} bp over 1 month")
    real10 = (((t.get("real_yields_tips") or {}).get("tips_real_yields") or {}).get("10y") or {}).get("real_yield_pct")
    if real10 is not None:
        score += max(-10, min(15, (real10 - 1.5) * 10))
        drivers.append(f"10Y TIPS real yield {real10}%")
    inv = t.get("inversion") or {}
    if inv.get("10y_3m_inverted"):
        score += 5
        drivers.append("3M-10Y curve inverted")
    score = round(max(0, min(100, score)), 1)
    level = "low" if score < 35 else "moderate" if score < 65 else "high"
    return {"yield_pressure_score": score, "level": level, "drivers": drivers}


async def treasury_data() -> tuple[dict[str, Any], bool]:
    return await cached("treasury", _load_treasury, TREASURY_TTL)


async def treasury_yield_curve() -> dict[str, Any]:
    t, hit = await treasury_data()
    yp = _yield_pressure(t)
    c = t.get("par_yield_curve_pct") or {}
    s = t.get("slopes_bp") or {}
    summary = None
    if c:
        summary = (f"US Treasury par curve {t.get('record_date')}: 3M {c['3m']['yield_pct']}%, 2Y {c['2y']['yield_pct']}%, "
                   f"10Y {c['10y']['yield_pct']}%, 30Y {c['30y']['yield_pct']}%; 10Y-2Y {s.get('10y_minus_2y')} bp, "
                   f"10Y-3M {s.get('10y_minus_3m')} bp ({(t.get('inversion') or {}).get('curve_shape')}). "
                   f"Yield pressure {yp['yield_pressure_score']}/100 ({yp['level']}).")
    return {"as_of": _now_iso(), "cached": hit, **t, "yield_pressure": yp, "summary": summary,
            "disclaimer": "Informational only; not financial advice."}


# ---------------------------------------------------------------- crypto breadth

async def _kraken(c: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
    pairs = [KRAKEN_REQ.get(a, f"{a}USD") for a in ASSETS]
    d = await _get_json(c, KRAKEN_TICKER, {"pair": ",".join(pairs)})
    if d.get("error"):
        raise RuntimeError(f"kraken error {d['error']}")
    out = {}
    for k, v in (d.get("result") or {}).items():
        sym = KRAKEN_RES.get(k, k[:-3] if k.endswith("USD") else k)
        last, o = _f(v["c"][0]), _f(v.get("o"))
        vol24 = _f(v["v"][1])
        out[sym] = {"price_usd": last, "open_today_utc": o,
                    "change_pct_since_utc_open": None if not o or last is None else round((last / o - 1) * 100, 3),
                    "high_24h": _f(v["h"][1]), "low_24h": _f(v["l"][1]),
                    "volume_24h_usd": None if vol24 is None or last is None else round(vol24 * last, 2),
                    "trades_24h": v["t"][1]}
    return out


async def _coinbase_one(c: httpx.AsyncClient, a: str) -> tuple[str, dict[str, Any] | None]:
    try:
        v = await _get_json(c, COINBASE_STATS.format(pair=f"{a}-USD"))
        last, o = _f(v.get("last")), _f(v.get("open"))
        vol = _f(v.get("volume"))
        return a, {"price_usd": last, "open_24h": o,
                   "change_pct_24h": None if not o or last is None else round((last / o - 1) * 100, 3),
                   "high_24h": _f(v.get("high")), "low_24h": _f(v.get("low")),
                   "volume_24h_usd": None if vol is None or last is None else round(vol * last, 2)}
    except Exception:  # noqa: BLE001
        return a, None


async def _coinbase(c: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
    res = await asyncio.gather(*[_coinbase_one(c, a) for a in ASSETS])
    return {a: v for a, v in res if v}


async def _hyperliquid(c: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
    d = (await _req(c, "POST", HL_INFO, json_body={"type": "metaAndAssetCtxs"})).json()
    uni, ctxs = d[0]["universe"], d[1]
    out = {}
    for u, x in zip(uni, ctxs):
        if u.get("isDelisted"):
            continue
        mark, prev = _f(x.get("markPx")), _f(x.get("prevDayPx"))
        oi = _f(x.get("openInterest"))
        f = _f(x.get("funding"))
        out[u["name"]] = {
            "mark_px": mark, "prev_day_px": prev,
            "change_pct_24h": None if not prev or mark is None else round((mark / prev - 1) * 100, 3),
            "funding_hourly": f, "funding_annualized_pct": None if f is None else round(f * 24 * 365 * 100, 2),
            "open_interest_usd": None if oi is None or mark is None else round(oi * mark, 2),
            "day_notional_volume_usd": _rnd(_f(x.get("dayNtlVlm"))),
            "premium": _f(x.get("premium")),
        }
    return out


async def _load_crypto() -> dict[str, Any]:
    async with _client() as c:
        (kr, e_kr), (cb, e_cb), (hl, e_hl) = await asyncio.gather(
            _safe(_kraken(c)), _safe(_coinbase(c)), _safe(_hyperliquid(c)))
    kr, cb, hl = kr or {}, cb or {}, hl or {}
    errors = {k: v for k, v in {"kraken": e_kr, "coinbase": e_cb, "hyperliquid": e_hl}.items() if v}
    assets = []
    for a in ASSETS:
        k, b, h = kr.get(a), cb.get(a), hl.get(a)
        chg, src = None, None
        if b and b.get("change_pct_24h") is not None:
            chg, src = b["change_pct_24h"], "coinbase_24h"
        elif h and h.get("change_pct_24h") is not None:
            chg, src = h["change_pct_24h"], "hyperliquid_perp_24h"
        elif k and k.get("change_pct_since_utc_open") is not None:
            chg, src = k["change_pct_since_utc_open"], "kraken_since_utc_open"
        price = (k or {}).get("price_usd") or (b or {}).get("price_usd") or (h or {}).get("mark_px")
        if chg is None and price is None:
            continue
        assets.append({
            "symbol": a, "price_usd": price, "change_pct_24h": chg, "change_source": src,
            "spot_volume_24h_usd": (k or {}).get("volume_24h_usd") or (b or {}).get("volume_24h_usd"),
            "kraken": k, "coinbase": b,
            "hyperliquid_perp": None if not h else {kk: h[kk] for kk in (
                "mark_px", "change_pct_24h", "funding_hourly", "funding_annualized_pct", "open_interest_usd",
                "day_notional_volume_usd", "premium")},
        })
    if len(assets) < 3:
        raise RuntimeError(f"insufficient crypto data: {errors}")
    return {"assets": assets, "hyperliquid_all": hl, "upstream_errors": errors,
            "sources_ok": {"kraken": bool(kr), "coinbase": bool(cb), "hyperliquid": bool(hl)}}


async def crypto_data() -> tuple[dict[str, Any], bool]:
    return await cached("crypto", _load_crypto, TTL)


def _breadth(cd: dict[str, Any]) -> dict[str, Any]:
    assets = cd["assets"]
    rets = {a["symbol"]: a["change_pct_24h"] for a in assets if a["change_pct_24h"] is not None}
    vals = list(rets.values())
    adv = [s for s, v in rets.items() if v > 0.05]
    dec = [s for s, v in rets.items() if v < -0.05]
    flat = [s for s in rets if s not in adv and s not in dec]
    n = len(vals)
    btc = rets.get("BTC")
    alts = [v for s, v in rets.items() if s != "BTC"]
    alt_median = statistics.median(alts) if alts else None
    disp = statistics.pstdev(vals) if n > 1 else None
    alt_disp = statistics.pstdev(alts) if len(alts) > 1 else None
    outperform = [s for s, v in rets.items() if s != "BTC" and btc is not None and v > btc]
    vol_sorted = sorted([a for a in assets if a["spot_volume_24h_usd"]], key=lambda a: -a["spot_volume_24h_usd"])
    hl_vol = sorted([a for a in assets if (a["hyperliquid_perp"] or {}).get("day_notional_volume_usd")],
                    key=lambda a: -a["hyperliquid_perp"]["day_notional_volume_usd"])
    ranked = sorted(rets.items(), key=lambda kv: -kv[1])
    adv_pct = round(100 * len(adv) / n, 1) if n else None
    mean = statistics.fmean(vals) if vals else None
    median = statistics.median(vals) if vals else None
    # breadth score 0-100
    score = 50.0
    if adv_pct is not None:
        score += (adv_pct - 50) * 0.6
    if median is not None:
        score += max(-20, min(20, median * 4))
    score = round(max(0, min(100, score)), 1)
    label = ("strong_advance" if score >= 70 else "advancing" if score >= 57 else "mixed" if score > 43
             else "declining" if score > 30 else "broad_decline")
    return {
        "assets_covered": n,
        "advancing": len(adv), "declining": len(dec), "unchanged": len(flat),
        "advancing_pct": adv_pct, "declining_pct": round(100 * len(dec) / n, 1) if n else None,
        "advance_decline_ratio": None if not dec else round(len(adv) / len(dec), 2),
        "mean_return_pct_24h": _rnd(mean, 3), "median_return_pct_24h": _rnd(median, 3),
        "dispersion_stdev_pct": _rnd(disp, 3),
        "btc_vs_alts": {
            "btc_return_pct_24h": btc, "alt_median_return_pct_24h": _rnd(alt_median, 3),
            "btc_minus_alt_median_pct": None if btc is None or alt_median is None else round(btc - alt_median, 3),
            "alt_dispersion_stdev_pct": _rnd(alt_disp, 3),
            "alts_outperforming_btc": len(outperform), "alts_counted": len(alts),
            "leadership": None if btc is None or alt_median is None else (
                "alts_leading" if alt_median - btc > 0.5 else "btc_leading" if btc - alt_median > 0.5 else "in_line"),
        },
        "top_gainers": [{"symbol": s, "change_pct_24h": v} for s, v in ranked[:3]],
        "top_losers": [{"symbol": s, "change_pct_24h": v} for s, v in ranked[-3:][::-1]],
        "spot_volume_leaders": [{"symbol": a["symbol"], "spot_volume_24h_usd": a["spot_volume_24h_usd"]} for a in vol_sorted[:5]],
        "perp_volume_leaders": [{"symbol": a["symbol"], "hyperliquid_day_notional_volume_usd": a["hyperliquid_perp"]["day_notional_volume_usd"]} for a in hl_vol[:5]],
        "breadth_score": score, "breadth_label": label,
    }


def _hl_posture(cd: dict[str, Any]) -> dict[str, Any]:
    hl = cd.get("hyperliquid_all") or {}
    majors = [a for a in ASSETS if a in hl]
    fund = {a: hl[a]["funding_annualized_pct"] for a in majors if hl[a].get("funding_annualized_pct") is not None}
    allf = [v["funding_annualized_pct"] for v in hl.values() if v.get("funding_annualized_pct") is not None]
    oi = {a: hl[a]["open_interest_usd"] for a in majors if hl[a].get("open_interest_usd") is not None}
    med = statistics.median(list(fund.values())) if fund else None
    pos = sum(1 for v in allf if v > 0)
    posture = "unknown"
    if med is not None:
        posture = ("crowded_long" if med > 30 else "long_bias" if med > 12 else "neutral" if med >= -5
                   else "short_bias" if med >= -20 else "crowded_short")
    return {
        "available": bool(hl),
        "btc": None if "BTC" not in hl else {k: hl["BTC"][k] for k in ("funding_annualized_pct", "open_interest_usd", "premium", "change_pct_24h")},
        "eth": None if "ETH" not in hl else {k: hl["ETH"][k] for k in ("funding_annualized_pct", "open_interest_usd", "premium", "change_pct_24h")},
        "major_funding_annualized_pct": fund,
        "median_major_funding_annualized_pct": _rnd(med, 2),
        "share_of_all_perps_positive_funding_pct": round(100 * pos / len(allf), 1) if allf else None,
        "perps_counted": len(allf),
        "major_open_interest_usd": oi,
        "major_open_interest_total_usd": round(sum(oi.values()), 2) if oi else None,
        "positioning_posture": posture,
        "note": "Hyperliquid funding is hourly; annualized = hourly * 24 * 365 * 100. Baseline ~10.95%/yr (0.00125%/h).",
    }


async def crypto_spot_breadth() -> dict[str, Any]:
    cd, hit = await crypto_data()
    b = _breadth(cd)
    summary = (f"{b['advancing']}/{b['assets_covered']} majors advancing over 24h ({b['advancing_pct']}%), median "
               f"{b['median_return_pct_24h']}%, BTC {b['btc_vs_alts']['btc_return_pct_24h']}% vs alt median "
               f"{b['btc_vs_alts']['alt_median_return_pct_24h']}% ({b['btc_vs_alts']['leadership']}); breadth score "
               f"{b['breadth_score']}/100 ({b['breadth_label']}).")
    return {
        "as_of": _now_iso(), "cached": hit,
        "sources": {"kraken": KRAKEN_TICKER, "coinbase": COINBASE_STATS.format(pair="{ASSET}-USD"), "hyperliquid": HL_INFO + " (metaAndAssetCtxs)"},
        "sources_ok": cd["sources_ok"], "upstream_errors": cd["upstream_errors"],
        "breadth": b,
        "assets": [{k: a[k] for k in ("symbol", "price_usd", "change_pct_24h", "change_source", "spot_volume_24h_usd", "hyperliquid_perp")}
                   for a in cd["assets"]],
        "hyperliquid_posture": _hl_posture(cd),
        "methodology": "24h change from Coinbase Exchange stats (rolling 24h open vs last); fallback Hyperliquid perp mark vs prevDayPx, then Kraken last vs UTC-day open. Spot volume from Kraken 24h volume (USD), fallback Coinbase.",
        "summary": summary,
        "disclaimer": "Informational only; not financial advice.",
    }


# ---------------------------------------------------------------- regime snapshot

async def macro_regime_snapshot() -> dict[str, Any]:
    (t_res, c_res) = await asyncio.gather(_safe(treasury_data()), _safe(crypto_data()))
    (t_pair, t_err), (c_pair, c_err) = t_res, c_res
    t = t_pair[0] if t_pair else None
    cd = c_pair[0] if c_pair else None
    if t is None and cd is None:
        raise RuntimeError(f"treasury and crypto sources failed: {t_err}; {c_err}")
    yp = _yield_pressure(t) if t else None
    b = _breadth(cd) if cd else None
    hp = _hl_posture(cd) if cd else None

    comp: dict[str, float] = {}
    drivers: list[str] = []
    if b:
        comp["crypto_breadth"] = b["breadth_score"]
        drivers.append(f"Crypto breadth {b['breadth_score']}/100: {b['advancing']}/{b['assets_covered']} majors up, median 24h {b['median_return_pct_24h']}%")
    if yp:
        comp["rates_support"] = round(100 - yp["yield_pressure_score"], 1)
        drivers.append(f"Yield pressure {yp['yield_pressure_score']}/100 ({yp['level']}): " + "; ".join(yp["drivers"]))
    funding_score = None
    if hp and hp.get("median_major_funding_annualized_pct") is not None:
        m = hp["median_major_funding_annualized_pct"]
        # moderate positive funding = healthy demand; extreme positive = crowded; negative = bearish hedging
        if m > 40:
            funding_score = 40.0
        elif m >= 0:
            funding_score = 55 + min(m, 25) * 0.6
        else:
            funding_score = max(15.0, 55 + m * 1.2)
        funding_score = round(funding_score, 1)
        comp["perp_positioning"] = funding_score
        drivers.append(f"Hyperliquid median major funding {m}%/yr ({hp['positioning_posture']})")
    weights = {"crypto_breadth": 0.5, "rates_support": 0.3, "perp_positioning": 0.2}
    wsum = sum(weights[k] for k in comp)
    regime_score = round(sum(comp[k] * weights[k] for k in comp) / wsum, 1) if wsum else None
    regime = "unknown" if regime_score is None else (
        "risk_on" if regime_score >= 60 else "risk_off" if regime_score <= 40 else "neutral")
    conf = "partial" if len(comp) < 3 else "full"
    if regime_score is not None:
        dist = min(abs(regime_score - 60), abs(regime_score - 40)) if regime == "neutral" else abs(regime_score - 50) - 10
        confidence = "high" if dist >= 10 and conf == "full" else "medium" if dist >= 4 else "low"
    else:
        confidence = "none"
    curve_shape = ((t or {}).get("inversion") or {}).get("curve_shape")
    summary = (f"Macro-crypto regime: {regime.replace('_', '-')} (score {regime_score}/100, confidence {confidence}). "
               + " ".join(d + "." for d in drivers))
    return {
        "as_of": _now_iso(),
        "regime": {
            "classification": regime, "regime_score": regime_score, "confidence": confidence, "components_available": conf,
            "component_scores": comp,
            "weights": {k: weights[k] for k in comp},
            "scale": "0-100; >= 60 risk_on, <= 40 risk_off, otherwise neutral",
        },
        "key_drivers": drivers,
        "treasury": None if not t else {
            "record_date": t.get("record_date"),
            "yields_pct": {k: v["yield_pct"] for k, v in (t.get("par_yield_curve_pct") or {}).items() if k in ("3m", "2y", "10y", "30y")},
            "change_bp_1m": {k: v["change_bp"]["1m"] for k, v in (t.get("par_yield_curve_pct") or {}).items() if k in ("2y", "10y", "30y")},
            "slopes_bp": t.get("slopes_bp"), "curve_shape": curve_shape,
            "ten_year_percentile_trailing_year": (t.get("ten_year") or {}).get("percentile_in_trailing_year"),
            "tips_10y_real_yield_pct": (((t.get("real_yields_tips") or {}).get("tips_real_yields") or {}).get("10y") or {}).get("real_yield_pct"),
            "breakeven_10y_pct": ((t.get("real_yields_tips") or {}).get("breakeven_inflation_pct") or {}).get("10y"),
            "yield_pressure": yp,
            "upstream_errors": t.get("upstream_errors"),
        },
        "crypto_breadth": b,
        "hyperliquid_posture": hp,
        "crypto_sources_ok": None if not cd else cd["sources_ok"],
        "upstream_errors": {k: v for k, v in {"treasury": t_err, "crypto": c_err}.items() if v},
        "agent_summary": summary,
        "disclaimer": "Heuristic classification for informational purposes only; not financial advice.",
    }
