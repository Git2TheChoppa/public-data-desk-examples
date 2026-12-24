"""Bitcoin mempool, fee, difficulty & hashrate analytics for btc-mempool-network-intel.

All upstream sources are public, unauthenticated endpoints (zero paid keys):
- mempool.space: /api/v1/fees/recommended, /api/mempool, /api/v1/difficulty-adjustment,
  /api/v1/mining/hashrate/1m, /api/blocks/tip/height
- blockstream.info (fallback): /api/fee-estimates, /api/mempool, /api/blocks/tip/height
- Coinbase: /v2/prices/BTC-USD/spot (BTC/USD); CoinPaprika /v1/tickers/btc-bitcoin fallback
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "btc-mempool-network-intel/1.0 (+x402)", "Accept": "application/json"}

TTL = 45.0
TIMEOUT = 6.0

FEES_URL = "https://mempool.space/api/v1/fees/recommended"
FEES_FB_URL = "https://blockstream.info/api/fee-estimates"
MEMPOOL_URL = "https://mempool.space/api/mempool"
MEMPOOL_FB_URL = "https://blockstream.info/api/mempool"
DIFF_URL = "https://mempool.space/api/v1/difficulty-adjustment"
HASH_URL = "https://mempool.space/api/v1/mining/hashrate/1m"
TIP_URL = "https://mempool.space/api/blocks/tip/height"
TIP_FB_URL = "https://blockstream.info/api/blocks/tip/height"
CB_PRICE_URL = "https://api.coinbase.com/v2/prices/BTC-USD/spot"
PAPRIKA_PRICE_URL = "https://api.coinpaprika.com/v1/tickers/btc-bitcoin"

SEGWIT_VB = 140  # standard 1-in/2-out native SegWit (P2WPKH) tx
BLOCK_VBYTES = 1_000_000  # ~1 vMB of block space per block (4M weight units)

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


def _iso_ms(ms: Any) -> str | None:
    v = _num(ms)
    if v is None:
        return None
    return datetime.fromtimestamp(v / 1000.0, tz=timezone.utc).isoformat(timespec="seconds")


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def _r(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


async def _get_text(url: str) -> str:
    r = await _http().get(url)
    r.raise_for_status()
    return r.text


async def _src(key: str, url: str, as_json: bool = True) -> tuple[str, Any, bool, str | None]:
    try:
        val, stale = await cached(key, lambda: _get_text(url))
        if as_json:
            val = json.loads(val)
        return key, val, stale, None
    except Exception as exc:  # noqa: BLE001
        return key, None, False, f"{key}: {type(exc).__name__}: {str(exc)[:120]}"


# ---------------------------------------------------------------- normalisation

def _norm_fees_mempool(d: Any) -> dict[str, Any]:
    out = {k: _num(d.get(k)) for k in ("fastestFee", "halfHourFee", "hourFee", "economyFee", "minimumFee")}
    if out["fastestFee"] is None:
        raise ValueError("missing fastestFee")
    return {**out, "source": "mempool.space"}


def _norm_fees_blockstream(d: Any) -> dict[str, Any]:
    """blockstream /api/fee-estimates: {target_blocks: sat/vB}. Map targets 1/3/6/144/1008 to tiers."""
    def t(*keys: str) -> float | None:
        for k in keys:
            v = _num(d.get(k))
            if v is not None:
                return v
        return None
    fastest = t("1", "2")
    if fastest is None:
        raise ValueError("missing target 1")
    half = t("3", "4") or fastest
    hour = t("6", "5") or half
    econ = t("144", "100", "48") or hour
    vals = [v for v in (_num(x) for x in d.values()) if v is not None]
    minimum = t("1008", "504") or (min(vals) if vals else econ)
    return {"fastestFee": fastest, "halfHourFee": half, "hourFee": hour, "economyFee": econ, "minimumFee": minimum,
            "source": "blockstream.info"}


def _norm_mempool(d: Any, source: str) -> dict[str, Any]:
    count, vsize, fee = _num(d.get("count")), _num(d.get("vsize")), _num(d.get("total_fee"))
    if count is None or vsize is None:
        raise ValueError("missing count/vsize")
    return {"count": int(count), "vsize": int(vsize), "total_fee_sat": int(fee) if fee is not None else None,
            "fee_histogram": d.get("fee_histogram") or [], "source": source}


def _norm_cb_price(d: Any) -> dict[str, Any]:
    p = _num(((d or {}).get("data") or {}).get("amount"))
    if not p or p <= 0:
        raise ValueError("bad coinbase price")
    return {"btc_usd": p, "source": "coinbase"}


def _norm_paprika_price(d: Any) -> dict[str, Any]:
    p = _num((((d or {}).get("quotes") or {}).get("USD") or {}).get("price"))
    if not p or p <= 0:
        raise ValueError("bad coinpaprika price")
    return {"btc_usd": p, "source": "coinpaprika"}


def _human(sec: float) -> str:
    sec = int(max(0, sec))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d}d {h}h {m}m" if d else f"{h}h {m}m"


def _norm_diff(d: Any) -> dict[str, Any]:
    rem_ms = _num(d.get("remainingTime"))
    return {
        "progress_pct": _r(_num(d.get("progressPercent"))),
        "estimated_retarget_change_pct": _r(_num(d.get("difficultyChange"))),
        "remaining_blocks": int(d["remainingBlocks"]) if _num(d.get("remainingBlocks")) is not None else None,
        "remaining_time_seconds": int(rem_ms / 1000) if rem_ms is not None else None,
        "remaining_time_human": _human(rem_ms / 1000) if rem_ms is not None else None,
        "estimated_retarget_at": _iso_ms(d.get("estimatedRetargetDate")),
        "previous_retarget_pct": _r(_num(d.get("previousRetarget"))),
        "next_retarget_height": d.get("nextRetargetHeight"),
        "avg_block_time_seconds": _r(_num(d.get("timeAvg")) / 1000, 1) if _num(d.get("timeAvg")) is not None else None,
        "expected_blocks_so_far": _r(_num(d.get("expectedBlocks")), 1),
        "source": "mempool.space",
    }


def _norm_hash(d: Any) -> dict[str, Any]:
    rows = [_num(r.get("avgHashrate")) for r in (d.get("hashrates") or [])]
    daily = [h for h in rows if h and h > 0]
    cur = _num(d.get("currentHashrate"))
    eh = 1e18
    last7 = daily[-7:]
    avg7 = sum(last7) / len(last7) if last7 else None
    avg30 = sum(daily) / len(daily) if daily else None
    # 30d change: mean of last 3 days vs mean of first 3 days of the window (smooths daily variance)
    chg30 = None
    if len(daily) >= 6:
        a = sum(daily[:3]) / 3
        b = sum(daily[-3:]) / 3
        chg30 = (b / a - 1) * 100 if a else None
    elif len(daily) >= 2 and daily[0]:
        chg30 = (daily[-1] / daily[0] - 1) * 100
    curdiff = _num(d.get("currentDifficulty"))
    diffs = []
    for x in d.get("difficulty") or []:
        adj = _num(x.get("adjustment"))
        diffs.append({"height": x.get("height"),
                      "at": datetime.fromtimestamp(x["time"], tz=timezone.utc).isoformat(timespec="seconds") if x.get("time") else None,
                      "difficulty_t": _r((_num(x.get("difficulty")) or 0) / 1e12, 2),
                      "adjustment_pct": _r((adj - 1) * 100, 2) if adj is not None else None})
    return {
        "current_hashrate_eh_s": _r(cur / eh, 2) if cur else None,
        "avg_7d_eh_s": _r(avg7 / eh, 2) if avg7 else None,
        "avg_30d_eh_s": _r(avg30 / eh, 2) if avg30 else None,
        "change_30d_pct": _r(chg30, 2),
        "current_vs_30d_avg_pct": _r((cur / avg30 - 1) * 100, 2) if cur and avg30 else None,
        "current_difficulty": curdiff,
        "current_difficulty_t": _r(curdiff / 1e12, 2) if curdiff else None,
        "days_in_window": len(daily),
        "difficulty_adjustments_in_window": diffs,
        "daily_avg_eh_s_last_7d": [_r(h / eh, 1) for h in last7],
        "source": "mempool.space",
    }


def _norm_tip(v: Any, source: str) -> dict[str, Any]:
    return {"tip_height": int(str(v).strip()), "source": source}


# ---------------------------------------------------------------- snapshot

async def snapshot() -> dict[str, Any]:
    val, stale = await cached("snapshot", _load_snapshot, ttl=TTL)
    return {**val, "stale_cache": stale or bool(val.get("stale_sources"))}


JOBS = [("fees_mempool", FEES_URL), ("fees_blockstream", FEES_FB_URL), ("mempool_mempool", MEMPOOL_URL),
        ("mempool_blockstream", MEMPOOL_FB_URL), ("difficulty", DIFF_URL), ("hashrate", HASH_URL),
        ("tip_mempool", TIP_URL), ("tip_blockstream", TIP_FB_URL), ("price_coinbase", CB_PRICE_URL),
        ("price_coinpaprika", PAPRIKA_PRICE_URL)]
TEXT_KEYS = ("tip_mempool", "tip_blockstream")


async def _load_snapshot() -> dict[str, Any]:
    res = await asyncio.gather(*(_src(k, u, as_json=(k not in TEXT_KEYS)) for k, u in JOBS))
    raw = {k: v for k, v, _, _ in res}
    errors = [e for _, _, _, e in res if e]
    stale_sources = [k for k, _, s, _ in res if s]
    norm: dict[str, Any] = {}

    def pick(name: str, cands: list[tuple[str, Callable[[Any], Any]]]) -> None:
        for key, fn in cands:
            if raw.get(key) is None:
                continue
            try:
                norm[name] = fn(raw[key])
                return
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{key}: parse {type(exc).__name__}: {str(exc)[:100]}")

    pick("fees", [("fees_mempool", _norm_fees_mempool), ("fees_blockstream", _norm_fees_blockstream)])
    pick("mempool", [("mempool_mempool", lambda d: _norm_mempool(d, "mempool.space")),
                     ("mempool_blockstream", lambda d: _norm_mempool(d, "blockstream.info"))])
    pick("price", [("price_coinbase", _norm_cb_price), ("price_coinpaprika", _norm_paprika_price)])
    pick("difficulty", [("difficulty", _norm_diff)])
    pick("hashrate", [("hashrate", _norm_hash)])
    pick("tip", [("tip_mempool", lambda v: _norm_tip(v, "mempool.space")),
                 ("tip_blockstream", lambda v: _norm_tip(v, "blockstream.info"))])
    if not norm:
        raise RuntimeError("all upstream sources failed: " + "; ".join(errors))
    sources_ok = sorted(k for k, v, _, e in res if v is not None and e is None)
    return {"as_of": _now(), "norm": norm, "sources_ok": sources_ok, "upstream_errors": errors, "stale_sources": stale_sources}


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": snap["as_of"], "sources_ok": snap["sources_ok"], "upstream_errors": snap["upstream_errors"],
            "stale_cache": snap["stale_cache"], **({"stale_sources": snap["stale_sources"]} if snap["stale_sources"] else {})}


# ---------------------------------------------------------------- mempool / fees

TIERS = [("fastest", "fastestFee", "~next block"), ("half_hour", "halfHourFee", "~3 blocks / 30 min"),
         ("hour", "hourFee", "~6 blocks / 1 hour"), ("economy", "economyFee", "low priority"),
         ("minimum", "minimumFee", "relay minimum")]

FEE_REGIME_DEFS = {"low": "fastest < 5 sat/vB", "normal": "5-15", "elevated": "15-50 (or < 15 with backlog >= 60 blocks)",
                   "congested": "50-150", "extreme": ">= 150"}


def _fee_regime(fastest: float | None, backlog_blocks: float | None) -> str:
    if fastest is None:
        return "unknown"
    if fastest >= 150:
        reg = "extreme"
    elif fastest >= 50:
        reg = "congested"
    elif fastest >= 15:
        reg = "elevated"
    elif fastest >= 5:
        reg = "normal"
    else:
        reg = "low"
    if backlog_blocks is not None and backlog_blocks >= 60 and reg in ("low", "normal"):
        reg = "elevated"  # deep backlog of low-fee txs: cheap now but limited headroom
    return reg


def _fees_block(snap: dict[str, Any]) -> dict[str, Any]:
    n = snap["norm"]
    fees = n.get("fees")
    mp = n.get("mempool")
    pr = n.get("price")
    btc = pr["btc_usd"] if pr else None
    tiers: dict[str, Any] = {}
    if fees:
        for name, key, target in TIERS:
            f = fees.get(key)
            sats = math.ceil(f * SEGWIT_VB - 1e-9) if f is not None else None
            tiers[name] = {"sat_vb": _r(f, 3) if f is not None else None, "target": target, "tx_fee_sats_140vb": sats,
                           "tx_fee_btc_140vb": (sats / 1e8) if sats is not None else None,
                           "tx_fee_usd_140vb": _r(sats / 1e8 * btc, 4) if sats is not None and btc else None}
    backlog = (mp["vsize"] / BLOCK_VBYTES) if mp else None
    out: dict[str, Any] = {
        "fees_sat_vb": {k: (_r(fees.get(k), 3) if fees else None)
                        for k in ("fastestFee", "halfHourFee", "hourFee", "economyFee", "minimumFee")},
        "fees_source": fees["source"] if fees else None,
        "fee_tiers_standard_segwit": tiers,
        "standard_tx": {"type": "native SegWit P2WPKH, 1 input / 2 outputs", "vsize_vb": SEGWIT_VB},
        "btc_price": {"btc_usd": _r(btc, 2), "source": pr["source"] if pr else None},
    }
    if mp:
        fee_btc = mp["total_fee_sat"] / 1e8 if mp["total_fee_sat"] is not None else None
        out["mempool"] = {
            "tx_count": mp["count"],
            "vsize_vb": mp["vsize"],
            "vsize_vmb": _r(mp["vsize"] / 1e6, 2),
            "total_fee_btc": _r(fee_btc, 8),
            "total_fee_usd": _r(fee_btc * btc, 2) if fee_btc is not None and btc else None,
            "estimated_blocks_to_clear": _r(backlog, 1),
            "estimated_hours_to_clear": _r(backlog / 6, 1) if backlog is not None else None,
            "avg_fee_sat_vb": _r(mp["total_fee_sat"] / mp["vsize"], 3) if mp["total_fee_sat"] is not None and mp["vsize"] else None,
            "fee_histogram_top": [{"sat_vb": _r(_num(x[0]), 2), "vsize_vb": int(x[1])} for x in mp["fee_histogram"][:6]
                                  if isinstance(x, (list, tuple)) and len(x) >= 2],
            "source": mp["source"],
        }
    else:
        out["mempool"] = None
    out["fee_regime"] = _fee_regime(fees.get("fastestFee") if fees else None, backlog)
    return out


def _fees_summary(b: dict[str, Any]) -> str:
    f = b["fees_sat_vb"]
    t = b["fee_tiers_standard_segwit"]
    parts = []
    if f.get("fastestFee") is not None:
        usd = t.get("fastest", {}).get("tx_fee_usd_140vb")
        parts.append(f"BTC fees: fastest {f['fastestFee']} sat/vB, half-hour {f['halfHourFee']}, hour {f['hourFee']}, economy "
                     f"{f['economyFee']}, min {f['minimumFee']} ({b['fees_source']}); a 140-vB SegWit tx costs "
                     f"{t['fastest']['tx_fee_sats_140vb']} sats" + (f" (~${usd})" if usd is not None else "") + " at fastest.")
    m = b.get("mempool")
    if m:
        parts.append(f"Mempool holds {m['tx_count']:,} txs / {m['vsize_vmb']} vMB (~{m['estimated_blocks_to_clear']} blocks to clear), "
                     f"fees {m['total_fee_btc']} BTC.")
    parts.append(f"Fee regime: {b['fee_regime']}.")
    return " ".join(parts)


async def mempool_fees() -> dict[str, Any]:
    snap = await snapshot()
    if "fees" not in snap["norm"] and "mempool" not in snap["norm"]:
        raise RuntimeError("fee and mempool sources unavailable: " + "; ".join(snap["upstream_errors"]))
    b = _fees_block(snap)
    return {**_meta(snap), **b, "summary": _fees_summary(b), "fee_regime_definitions": FEE_REGIME_DEFS,
            "disclaimer": "Informational network analytics only; fee estimates are not guarantees of confirmation time."}


# ---------------------------------------------------------------- difficulty / hashrate

MINER_DEFS = {"easing": "difficulty expected to fall (est. retarget <= -2%) and/or hashrate trending down: miner margin pressure",
              "tightening": "difficulty expected to rise (est. retarget >= +2%) and/or hashrate trending up",
              "neutral": "otherwise"}


def _miner_outlook(diff: dict[str, Any] | None, hr: dict[str, Any] | None) -> tuple[str, str]:
    chg = diff.get("estimated_retarget_change_pct") if diff else None
    h30 = hr.get("change_30d_pct") if hr else None
    if chg is None and h30 is None:
        return "unknown", "no difficulty or hashrate data"
    score = 0.0
    bits = []
    if chg is not None:
        score += -1.0 if chg <= -2 else (1.0 if chg >= 2 else 0.0)
        bits.append(f"estimated retarget {chg:+.2f}%")
    if h30 is not None:
        score += -0.5 if h30 <= -5 else (0.5 if h30 >= 5 else 0.0)
        bits.append(f"30d hashrate {h30:+.2f}%")
    label = "easing" if score <= -0.5 else ("tightening" if score >= 0.5 else "neutral")
    return label, ", ".join(bits)


def _diff_block(snap: dict[str, Any]) -> dict[str, Any]:
    n = snap["norm"]
    diff, hr, tip = n.get("difficulty"), n.get("hashrate"), n.get("tip")
    outlook, basis = _miner_outlook(diff, hr)
    return {"tip_height": tip["tip_height"] if tip else None, "tip_source": tip["source"] if tip else None,
            "difficulty_adjustment": diff, "hashrate_30d": hr,
            "miner_outlook": outlook, "miner_outlook_basis": basis}


def _fmt_pct(x: Any) -> str:
    return "n/a" if x is None else f"{x:+.2f}%"


def _diff_summary(b: dict[str, Any]) -> str:
    parts = []
    if b["tip_height"]:
        parts.append(f"Tip height {b['tip_height']}.")
    d = b.get("difficulty_adjustment")
    if d:
        parts.append(f"Difficulty epoch {d['progress_pct']}% complete; {d['remaining_blocks']} blocks (~{d['remaining_time_human']}) "
                     f"to retarget, estimated change {_fmt_pct(d['estimated_retarget_change_pct'])}; previous retarget "
                     f"{_fmt_pct(d['previous_retarget_pct'])}.")
    h = b.get("hashrate_30d")
    if h:
        parts.append(f"Hashrate {h['current_hashrate_eh_s']} EH/s (7d avg {h['avg_7d_eh_s']}, 30d avg {h['avg_30d_eh_s']}, 30d change "
                     f"{h['change_30d_pct']}%), difficulty {h['current_difficulty_t']}T.")
    parts.append(f"Miner outlook: {b['miner_outlook']}.")
    return " ".join(parts)


async def difficulty_hashrate() -> dict[str, Any]:
    snap = await snapshot()
    if not ({"difficulty", "hashrate"} & set(snap["norm"])):
        raise RuntimeError("difficulty and hashrate sources unavailable: " + "; ".join(snap["upstream_errors"]))
    b = _diff_block(snap)
    return {**_meta(snap), **b, "summary": _diff_summary(b), "miner_outlook_definitions": MINER_DEFS,
            "disclaimer": "Informational network analytics only; retarget estimates change as blocks are found."}


# ---------------------------------------------------------------- network brief

def _strategy(regime: str) -> dict[str, Any]:
    table = {
        "low": ("economy", "Fees are at/near the relay floor: use the economy fee for non-urgent transfers, batch payouts into one "
                           "transaction to save overhead, and consolidating UTXOs is cheap now."),
        "normal": ("hour", "Fees are moderate: use the hour tier for routine transfers, half-hour if time-sensitive; batching is optional."),
        "elevated": ("half_hour", "Fees are elevated: batch non-urgent payments, prefer hour/economy tiers for non-urgent transfers, "
                                  "and enable RBF so fees can be bumped later."),
        "congested": ("hour", "Mempool is congested: defer non-urgent transactions, batch aggressively, enable RBF/CPFP, and pay "
                              "fastest only for urgent settlements."),
        "extreme": ("economy", "Extreme fee spike: postpone all non-critical broadcasts; if unavoidable, use RBF and monitor the mempool."),
    }
    tier, text = table.get(regime, ("half_hour", "Fee data unavailable: default to the half-hour tier and enable RBF."))
    return {"recommended_fee_tier": tier, "strategy": text}


async def btc_network_brief() -> dict[str, Any]:
    snap = await snapshot()
    n = snap["norm"]
    if not ({"fees", "mempool", "difficulty", "hashrate"} & set(n)):
        raise RuntimeError("network sources unavailable: " + "; ".join(snap["upstream_errors"]))
    fb = _fees_block(snap)
    db = _diff_block(snap)
    regime = fb["fee_regime"]
    strat = _strategy(regime)
    m = fb.get("mempool") or {}
    f = fb["fees_sat_vb"]
    tiers = fb["fee_tiers_standard_segwit"]
    d = db.get("difficulty_adjustment") or {}
    h = db.get("hashrate_30d") or {}
    bits = []
    if f.get("fastestFee") is not None:
        usd = tiers.get("fastest", {}).get("tx_fee_usd_140vb")
        bits.append(f"Bitcoin fees are {regime}: fastest {f['fastestFee']} sat/vB, hour {f['hourFee']}, economy {f['economyFee']}"
                    + (f" (140-vB SegWit tx ~${usd})" if usd is not None else "") + ".")
    if m:
        bits.append(f"Mempool backlog is {m['tx_count']:,} txs / {m['vsize_vmb']} vMB, about {m['estimated_blocks_to_clear']} blocks "
                    f"(~{m['estimated_hours_to_clear']}h) to clear.")
    if d:
        bits.append(f"Difficulty is {d['progress_pct']}% through the epoch with an estimated retarget of "
                    f"{_fmt_pct(d['estimated_retarget_change_pct'])}"
                    + (f" in {d['remaining_blocks']} blocks" if d.get("remaining_blocks") is not None else "") + ".")
    if h:
        bits.append(f"Hashrate is {h['current_hashrate_eh_s']} EH/s ({h['change_30d_pct']}% over 30d).")
    bits.append(f"Miner pressure outlook: {db['miner_outlook']} ({db['miner_outlook_basis']}).")
    bits.append("Broadcast strategy: " + strat["strategy"])
    rec = strat["recommended_fee_tier"]
    return {
        **_meta(snap),
        "fee_regime": regime,
        "miner_pressure": db["miner_outlook"],
        "miner_pressure_basis": db["miner_outlook_basis"],
        "recommended_fee_tier": rec,
        "recommended_fee_sat_vb": tiers.get(rec, {}).get("sat_vb"),
        "broadcast_strategy": strat["strategy"],
        "agent_brief": " ".join(bits),
        "fees": {"fees_sat_vb": f, "source": fb["fees_source"], "fee_tiers_standard_segwit": tiers, "btc_price": fb["btc_price"]},
        "mempool": fb.get("mempool"),
        "difficulty_adjustment": db.get("difficulty_adjustment"),
        "hashrate_30d": db.get("hashrate_30d"),
        "tip_height": db.get("tip_height"),
        "fee_regime_definitions": FEE_REGIME_DEFS,
        "miner_pressure_definitions": MINER_DEFS,
        "disclaimer": "Informational network analytics only; not financial advice and not a confirmation-time guarantee.",
    }
