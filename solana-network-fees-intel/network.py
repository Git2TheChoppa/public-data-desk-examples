"""Solana priority fee, Jito tip, epoch & TPS analytics for solana-network-fees-intel.

All upstream sources are public, unauthenticated endpoints (zero paid keys):
- Solana mainnet JSON-RPC: https://api.mainnet-beta.solana.com (fallback https://solana-rpc.publicnode.com)
  getRecentPrioritizationFees, getSlot, getBlock (observed ComputeBudget priority fees), getEpochInfo,
  getRecentPerformanceSamples, getInflationRate
- Jito: https://bundles.jito.wtf/api/v1/bundles/tip_floor (graceful fallback if unavailable)
- Coinbase: /v2/prices/SOL-USD/spot (SOL/USD); CoinPaprika /v1/tickers/sol-solana fallback
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "solana-network-fees-intel/1.0 (+x402)", "Accept": "application/json", "Content-Type": "application/json"}

TTL = 40.0
TIMEOUT = 8.0

RPCS = [("solana_rpc_mainnet", "https://api.mainnet-beta.solana.com"),
        ("solana_rpc_publicnode", "https://solana-rpc.publicnode.com")]
JITO_URL = "https://bundles.jito.wtf/api/v1/bundles/tip_floor"
CB_PRICE_URL = "https://api.coinbase.com/v2/prices/SOL-USD/spot"
PAPRIKA_PRICE_URL = "https://api.coinpaprika.com/v1/tickers/sol-solana"

COMPUTE_BUDGET = "ComputeBudget111111111111111111111111111111"
VOTE_PROGRAM = "Vote111111111111111111111111111111111111111"
SWAP_CU = 200_000            # standard swap transaction compute-unit budget
BASE_SIG_FEE_LAMPORTS = 5_000  # per signature
LAMPORTS_PER_SOL = 1_000_000_000
TARGET_SLOT_MS = 400.0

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


def _r(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def _human(sec: float) -> str:
    sec = int(max(0, sec))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d}d {h}h {m}m" if d else f"{h}h {m}m"


_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _b58decode(s: str) -> bytes:
    n = 0
    for ch in s:
        n = n * 58 + _B58.index(ch)
    b = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\x00" * (len(s) - len(s.lstrip("1"))) + b


def _pct(sorted_vals: list[float], q: float) -> float | None:
    if not sorted_vals:
        return None
    idx = min(len(sorted_vals) - 1, max(0, int(math.ceil(q * len(sorted_vals)) - 1)))
    return sorted_vals[idx]


# ---------------------------------------------------------------- transport

async def _get_text(url: str) -> str:
    r = await _http().get(url)
    r.raise_for_status()
    return r.text


async def _rpc_call(url: str, method: str, params: list[Any] | None = None) -> Any:
    r = await _http().post(url, content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}))
    r.raise_for_status()
    d = r.json()
    if not isinstance(d, dict) or "result" not in d or d.get("result") is None:
        raise RuntimeError(f"{method} rpc error: {str((d or {}).get('error') if isinstance(d, dict) else d)[:120]}")
    return d["result"]


async def _rpc_with_fallback(method: str, params: list[Any] | None = None) -> tuple[Any, str, list[str]]:
    errs: list[str] = []
    for name, url in RPCS:
        try:
            return await _rpc_call(url, method, params), name, errs
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{name}.{method}: {type(exc).__name__}: {str(exc)[:100]}")
    raise RuntimeError("; ".join(errs))


async def _src(key: str, loader: Callable[[], Awaitable[Any]]) -> tuple[str, Any, bool, str | None]:
    try:
        val, stale = await cached(key, loader)
        return key, val, stale, None
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)[:240] if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {str(exc)[:120]}"
        return key, None, False, f"{key}: {msg}"


async def _load_prio() -> dict[str, Any]:
    res, rpc, errs = await _rpc_with_fallback("getRecentPrioritizationFees")
    return {"result": res, "rpc": rpc, "fallback_errors": errs}


async def _load_observed() -> dict[str, Any]:
    """Sample a recent confirmed block (~40 slots behind the tip) and decode ComputeBudget priority fees."""
    errs: list[str] = []
    for name, url in RPCS:
        try:
            slot = int(await _rpc_call(url, "getSlot", [{"commitment": "confirmed"}]))
            last_err: Exception | None = None
            for back in (40, 44, 48, 53, 60):
                try:
                    blk = await _rpc_call(url, "getBlock", [slot - back, {"encoding": "jsonParsed", "transactionDetails": "full",
                                                                          "rewards": False, "maxSupportedTransactionVersion": 1}])
                    return {"slot": slot - back, "block": blk, "rpc": name, "fallback_errors": errs}
                except Exception as exc:  # noqa: BLE001  (skipped slot or transient)
                    last_err = exc
            raise last_err or RuntimeError("no block")
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{name}.getBlock: {type(exc).__name__}: {str(exc)[:100]}")
    raise RuntimeError("; ".join(errs))


def _rpc_loader(method: str, params: list[Any] | None = None) -> Callable[[], Awaitable[Any]]:
    async def load() -> dict[str, Any]:
        res, rpc, errs = await _rpc_with_fallback(method, params)
        return {"result": res, "rpc": rpc, "fallback_errors": errs}
    return load


async def _load_json(url: str) -> Any:
    return json.loads(await _get_text(url))


# ---------------------------------------------------------------- normalisation

def _fee_stats(vals: list[float]) -> dict[str, Any]:
    s = sorted(vals)
    n = len(s)
    nz = [v for v in s if v > 0]
    return {
        "sample_size": n,
        "non_zero_count": len(nz),
        "non_zero_share_pct": _r(len(nz) / n * 100, 1) if n else None,
        "p25": _pct(s, 0.25), "p50": _pct(s, 0.50), "p75": _pct(s, 0.75), "p90": _pct(s, 0.90),
        "p99": _pct(s, 0.99), "max": s[-1] if s else None,
        "mean": _r(sum(s) / n, 1) if n else None,
        "non_zero_percentiles": ({"p25": _pct(nz, 0.25), "p50": _pct(nz, 0.50), "p75": _pct(nz, 0.75),
                                  "p90": _pct(nz, 0.90), "p99": _pct(nz, 0.99)} if nz else None),
    }


def _norm_prio(d: dict[str, Any]) -> dict[str, Any]:
    rows = d["result"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty prioritization fee list")
    vals = [v for v in (_num(x.get("prioritizationFee")) for x in rows if isinstance(x, dict)) if v is not None]
    slots = [int(x["slot"]) for x in rows if isinstance(x, dict) and x.get("slot") is not None]
    return {**_fee_stats(vals), "slot_range": [min(slots), max(slots)] if slots else None,
            "unit": "micro-lamports per compute unit", "rpc": d["rpc"],
            "method": "getRecentPrioritizationFees (no account filter: minimum fee to land per recent slot)"}


def _norm_observed(d: dict[str, Any]) -> dict[str, Any]:
    txs = (d["block"] or {}).get("transactions") or []
    prices: list[float] = []
    limits: list[int] = []
    votes = failed = 0
    for tx in txs:
        try:
            msg = tx["transaction"]["message"]
            keys = [k["pubkey"] if isinstance(k, dict) else k for k in msg.get("accountKeys") or []]
            if VOTE_PROGRAM in keys:
                votes += 1
                continue
            meta = tx.get("meta") or {}
            if meta.get("err") is not None:
                failed += 1
            price = 0.0
            lim = None
            for ix in msg.get("instructions") or []:
                if ix.get("programId") != COMPUTE_BUDGET or not ix.get("data"):
                    continue
                raw = _b58decode(ix["data"])
                if raw and raw[0] == 3 and len(raw) >= 9:
                    price = float(int.from_bytes(raw[1:9], "little"))
                elif raw and raw[0] == 2 and len(raw) >= 5:
                    lim = int.from_bytes(raw[1:5], "little")
            prices.append(price)
            if lim:
                limits.append(lim)
        except Exception:  # noqa: BLE001
            continue
    if not prices:
        raise ValueError("no non-vote transactions decoded")
    lim_s = sorted(limits)
    return {**_fee_stats(prices), "block_slot": d["slot"], "block_time": d["block"].get("blockTime"),
            "transactions_in_block": len(txs), "vote_transactions_excluded": votes, "failed_non_vote_transactions": failed,
            "median_requested_cu_limit": lim_s[len(lim_s) // 2] if lim_s else None,
            "unit": "micro-lamports per compute unit", "rpc": d["rpc"],
            "method": "decoded ComputeBudget SetComputeUnitPrice from non-vote transactions in a recent confirmed block "
                      "(0 = no priority fee set)"}


def _norm_jito(d: Any) -> dict[str, Any]:
    row = d[0] if isinstance(d, list) and d else d
    if not isinstance(row, dict):
        raise ValueError("bad jito tip floor")
    out = {}
    for k_out, k_in in (("p25", "landed_tips_25th_percentile"), ("p50", "landed_tips_50th_percentile"),
                        ("p75", "landed_tips_75th_percentile"), ("p95", "landed_tips_95th_percentile"),
                        ("p99", "landed_tips_99th_percentile"), ("ema_p50", "ema_landed_tips_50th_percentile")):
        out[k_out] = _num(row.get(k_in))
    if out["p50"] is None:
        raise ValueError("missing jito p50")
    return {"tips_sol": out, "time": row.get("time"), "source": "bundles.jito.wtf"}


def _norm_cb_price(d: Any) -> dict[str, Any]:
    p = _num(((d or {}).get("data") or {}).get("amount"))
    if not p or p <= 0:
        raise ValueError("bad coinbase price")
    return {"sol_usd": p, "source": "coinbase"}


def _norm_paprika_price(d: Any) -> dict[str, Any]:
    p = _num((((d or {}).get("quotes") or {}).get("USD") or {}).get("price"))
    if not p or p <= 0:
        raise ValueError("bad coinpaprika price")
    return {"sol_usd": p, "source": "coinpaprika"}


def _norm_epoch(d: dict[str, Any]) -> dict[str, Any]:
    e = d["result"]
    idx, total = _num(e.get("slotIndex")), _num(e.get("slotsInEpoch"))
    return {"epoch": e.get("epoch"), "slot_index": e.get("slotIndex"), "slots_in_epoch": e.get("slotsInEpoch"),
            "progress_pct": _r(idx / total * 100, 2) if idx is not None and total else None,
            "slots_remaining": int(total - idx) if idx is not None and total else None,
            "absolute_slot": e.get("absoluteSlot"), "block_height": e.get("blockHeight"),
            "transaction_count": e.get("transactionCount"), "rpc": d["rpc"]}


def _norm_perf(d: dict[str, Any]) -> dict[str, Any]:
    rows = d["result"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty performance samples")
    samples = []
    for x in rows:
        secs, slots = _num(x.get("samplePeriodSecs")), _num(x.get("numSlots"))
        tot, nv = _num(x.get("numTransactions")), _num(x.get("numNonVoteTransactions"))
        if not secs or not slots:
            continue
        samples.append({"slot": x.get("slot"), "sample_period_secs": int(secs), "num_slots": int(slots),
                        "total_tps": _r((tot or 0) / secs, 1), "non_vote_tps": _r((nv or 0) / secs, 1),
                        "vote_share_pct": _r((tot - nv) / tot * 100, 1) if tot and nv is not None else None,
                        "avg_slot_time_ms": _r(secs / slots * 1000, 1)})
    if not samples:
        raise ValueError("no usable performance samples")

    def avg(k: str) -> float | None:
        vs = [s[k] for s in samples if s[k] is not None]
        return _r(sum(vs) / len(vs), 1) if vs else None
    return {"samples": len(samples), "latest": samples[0], "avg_total_tps": avg("total_tps"), "avg_non_vote_tps": avg("non_vote_tps"),
            "avg_vote_share_pct": avg("vote_share_pct"), "avg_slot_time_ms": avg("avg_slot_time_ms"),
            "min_non_vote_tps": min(s["non_vote_tps"] for s in samples), "max_non_vote_tps": max(s["non_vote_tps"] for s in samples),
            "target_slot_time_ms": TARGET_SLOT_MS, "recent_samples": samples, "rpc": d["rpc"],
            "note": "vote_share_pct = (numTransactions - numNonVoteTransactions) / numTransactions as reported by the RPC"}


def _norm_inflation(d: dict[str, Any]) -> dict[str, Any]:
    i = d["result"]
    tot = _num(i.get("total"))
    return {"total": tot, "validator": _num(i.get("validator")), "foundation": _num(i.get("foundation")),
            "epoch": i.get("epoch"), "total_pct": _r(tot * 100, 3) if tot is not None else None, "rpc": d["rpc"]}


# ---------------------------------------------------------------- snapshot

JOBS: list[tuple[str, Callable[[], Awaitable[Any]]]] = [
    ("prio_fees_rpc", _load_prio),
    ("observed_priority_fees_block", _load_observed),
    ("epoch_info", _rpc_loader("getEpochInfo")),
    ("performance_samples", _rpc_loader("getRecentPerformanceSamples", [10])),
    ("inflation_rate", _rpc_loader("getInflationRate")),
    ("jito_tip_floor", lambda: _load_json(JITO_URL)),
    ("price_coinbase", lambda: _load_json(CB_PRICE_URL)),
    ("price_coinpaprika", lambda: _load_json(PAPRIKA_PRICE_URL)),
]


async def snapshot() -> dict[str, Any]:
    val, stale = await cached("snapshot", _load_snapshot, ttl=TTL)
    return {**val, "stale_cache": stale or bool(val.get("stale_sources"))}


async def _load_snapshot() -> dict[str, Any]:
    res = await asyncio.gather(*(_src(k, fn) for k, fn in JOBS))
    raw = {k: v for k, v, _, _ in res}
    errors = [e for _, _, _, e in res if e]
    stale_sources = [k for k, _, s, _ in res if s]
    for k, v, _, _ in res:
        if isinstance(v, dict) and v.get("fallback_errors"):
            errors.extend(v["fallback_errors"])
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

    pick("prio", [("prio_fees_rpc", _norm_prio)])
    pick("observed", [("observed_priority_fees_block", _norm_observed)])
    pick("epoch", [("epoch_info", _norm_epoch)])
    pick("perf", [("performance_samples", _norm_perf)])
    pick("inflation", [("inflation_rate", _norm_inflation)])
    pick("jito", [("jito_tip_floor", _norm_jito)])
    pick("price", [("price_coinbase", _norm_cb_price), ("price_coinpaprika", _norm_paprika_price)])
    if not norm:
        raise RuntimeError("all upstream sources failed: " + "; ".join(errors))
    sources_ok = sorted(k for k, v, _, e in res if v is not None and e is None)
    return {"as_of": _now(), "norm": norm, "sources_ok": sources_ok, "upstream_errors": errors, "stale_sources": stale_sources}


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": snap["as_of"], "sources_ok": snap["sources_ok"], "upstream_errors": snap["upstream_errors"],
            "stale_cache": snap["stale_cache"], **({"stale_sources": snap["stale_sources"]} if snap["stale_sources"] else {})}


# ---------------------------------------------------------------- priority fees / jito

def _price_block(snap: dict[str, Any]) -> dict[str, Any]:
    p = snap["norm"].get("price")
    return {"sol_usd": p["sol_usd"], "source": p["source"]} if p else {"sol_usd": None, "source": None}


def _lamports_usd(lamports: float | None, sol_usd: float | None) -> dict[str, Any]:
    sol = lamports / LAMPORTS_PER_SOL if lamports is not None else None
    return {"lamports": int(lamports) if lamports is not None else None, "sol": round(sol, 9) if sol is not None else None,
            "usd": round(sol * sol_usd, 6) if sol is not None and sol_usd else None}


def _cost_at(cu_price: float | None, sol_usd: float | None) -> dict[str, Any]:
    if cu_price is None:
        return {"priority_fee": None, "total_fee_incl_base": None}
    prio = math.ceil(cu_price * SWAP_CU / 1_000_000)
    return {"priority_fee": _lamports_usd(prio, sol_usd),
            "total_fee_incl_base": _lamports_usd(prio + BASE_SIG_FEE_LAMPORTS, sol_usd)}


LEVELS = ["p25", "p50", "p75", "p90", "p99", "max"]


def _fees_view(stats: dict[str, Any] | None, sol_usd: float | None) -> dict[str, Any] | None:
    if not stats:
        return None
    out = dict(stats)
    out["estimated_cost_standard_swap_200k_cu"] = {
        lvl: {"micro_lamports_per_cu": stats.get(lvl), **_cost_at(stats.get(lvl), sol_usd)} for lvl in LEVELS}
    return out


def _jito_view(snap: dict[str, Any]) -> dict[str, Any]:
    j = snap["norm"].get("jito")
    sol_usd = _price_block(snap)["sol_usd"]
    if not j:
        return {"available": False, "tips": None, "source": None}
    tips = {k: {"sol": v, "lamports": int(round(v * LAMPORTS_PER_SOL)) if v is not None else None,
                "usd": round(v * sol_usd, 6) if v is not None and sol_usd else None} for k, v in j["tips_sol"].items()}
    return {"available": True, "tips": tips, "time": j["time"], "source": j["source"],
            "percentiles": "landed bundle tips: 25th, 50th, 75th, 95th, 99th and EMA of the 50th"}


def _pf_block(snap: dict[str, Any]) -> dict[str, Any]:
    n = snap["norm"]
    sol_usd = _price_block(snap)["sol_usd"]
    return {
        "prioritization_fees_rpc": _fees_view(n.get("prio"), sol_usd),
        "observed_priority_fees_recent_block": _fees_view(n.get("observed"), sol_usd),
        "jito_tip_floor": _jito_view(snap),
        "sol_price": _price_block(snap),
        "cost_model": {"compute_unit_limit": SWAP_CU, "base_signature_fee_lamports": BASE_SIG_FEE_LAMPORTS,
                       "priority_fee_lamports": "ceil(micro_lamports_per_cu * compute_unit_limit / 1e6)",
                       "assumes": "1 signature"},
    }


def _pf_summary(b: dict[str, Any]) -> str:
    bits = []
    o, r = b["observed_priority_fees_recent_block"], b["prioritization_fees_rpc"]
    if o:
        bits.append(f"Observed priority fees in recent block {o['block_slot']}: p50 {o['p50']:.0f}, p75 {o['p75']:.0f}, "
                    f"p90 {o['p90']:.0f}, p99 {o['p99']:.0f} micro-lamports/CU ({o['non_zero_count']}/{o['sample_size']} non-vote txs set a fee).")
    if r:
        bits.append(f"RPC getRecentPrioritizationFees minimum-to-land: p50 {r['p50']:.0f}, p75 {r['p75']:.0f}, p90 {r['p90']:.0f}, "
                    f"max {r['max']:.0f} micro-lamports/CU ({r['non_zero_count']}/{r['sample_size']} slots non-zero).")
    j = b["jito_tip_floor"]
    if j["available"]:
        t = j["tips"]
        bits.append(f"Jito tip floor p50 {t['p50']['sol']} SOL, p75 {t['p75']['sol']} SOL, p95 {t['p95']['sol']} SOL"
                    + (f" (p75 ~${t['p75']['usd']})" if t['p75']['usd'] is not None else "") + ".")
    else:
        bits.append("Jito tip floor unavailable.")
    sp = b["sol_price"]
    if sp["sol_usd"]:
        bits.append(f"SOL ${sp['sol_usd']} ({sp['source']}).")
    return " ".join(bits)


async def priority_fees_jito() -> dict[str, Any]:
    snap = await snapshot()
    b = _pf_block(snap)
    if not (b["prioritization_fees_rpc"] or b["observed_priority_fees_recent_block"] or b["jito_tip_floor"]["available"]):
        raise RuntimeError("priority fee and Jito sources unavailable: " + "; ".join(snap["upstream_errors"]))
    return {**_meta(snap), **b, "summary": _pf_summary(b)}


# ---------------------------------------------------------------- epoch / tps / health

def _health_label(perf: dict[str, Any] | None) -> str:
    if not perf or perf.get("avg_slot_time_ms") is None:
        return "unknown"
    st = perf["avg_slot_time_ms"]
    if st <= 450:
        return "healthy"
    if st <= 550:
        return "slightly_slow"
    if st <= 800:
        return "degraded"
    return "severely_degraded"


def _epoch_block(snap: dict[str, Any]) -> dict[str, Any]:
    n = snap["norm"]
    ep = dict(n["epoch"]) if n.get("epoch") else None
    perf = n.get("perf")
    slot_ms = (perf or {}).get("avg_slot_time_ms") or TARGET_SLOT_MS
    if ep and ep.get("slots_remaining") is not None:
        rem = ep["slots_remaining"] * slot_ms / 1000
        ep["estimated_seconds_remaining"] = int(rem)
        ep["estimated_time_remaining_human"] = _human(rem)
        ep["estimated_epoch_end_at"] = datetime.fromtimestamp(time.time() + rem, tz=timezone.utc).isoformat(timespec="seconds")
        ep["slot_time_ms_used_for_estimate"] = slot_ms
    return {"epoch_info": ep, "performance": perf, "inflation": n.get("inflation"),
            "network_health": _health_label(perf),
            "network_health_definitions": {"healthy": "avg slot time <= 450 ms", "slightly_slow": "<= 550 ms",
                                           "degraded": "<= 800 ms", "severely_degraded": "> 800 ms"}}


def _epoch_summary(b: dict[str, Any]) -> str:
    bits = []
    e, p, i = b["epoch_info"], b["performance"], b["inflation"]
    if e:
        bits.append(f"Epoch {e['epoch']} is {e['progress_pct']}% complete ({e['slots_remaining']} slots left, "
                    f"~{e.get('estimated_time_remaining_human')}); slot {e['absolute_slot']}, block height {e['block_height']}.")
    if p:
        bits.append(f"Recent throughput avg {p['avg_total_tps']} total TPS / {p['avg_non_vote_tps']} non-vote TPS over "
                    f"{p['samples']} samples, avg slot time {p['avg_slot_time_ms']} ms (target {int(TARGET_SLOT_MS)} ms).")
    if i and i["total_pct"] is not None:
        bits.append(f"Inflation {i['total_pct']}% (validator {i['validator']}, foundation {i['foundation']}).")
    bits.append(f"Network health: {b['network_health']}.")
    return " ".join(bits)


async def epoch_tps_health() -> dict[str, Any]:
    snap = await snapshot()
    b = _epoch_block(snap)
    if not (b["epoch_info"] or b["performance"] or b["inflation"]):
        raise RuntimeError("epoch/performance/inflation sources unavailable: " + "; ".join(snap["upstream_errors"]))
    return {**_meta(snap), **b, "summary": _epoch_summary(b)}


# ---------------------------------------------------------------- execution brief

CONGESTION_DEFS = {
    "low": "observed p75 priority fee <= 1,000 micro-lamports/CU",
    "normal": "observed p75 <= 25,000",
    "elevated": "observed p75 <= 150,000",
    "congested": "observed p75 <= 1,000,000",
    "extreme": "observed p75 > 1,000,000",
    "modifier": "one level higher if avg slot time > 600 ms (slow blocks)",
}
LEVELS_ORDER = ["low", "normal", "elevated", "congested", "extreme"]


def _basis_stats(snap: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    n = snap["norm"]
    if n.get("observed"):
        return n["observed"], "observed_priority_fees_recent_block"
    if n.get("prio"):
        return n["prio"], "prioritization_fees_rpc"
    return None, None


def _congestion(stats: dict[str, Any] | None, perf: dict[str, Any] | None) -> str:
    if not stats or stats.get("p75") is None:
        return "unknown"
    p75 = stats["p75"]
    lvl = 0 if p75 <= 1_000 else 1 if p75 <= 25_000 else 2 if p75 <= 150_000 else 3 if p75 <= 1_000_000 else 4
    if perf and (perf.get("avg_slot_time_ms") or 0) > 600:
        lvl = min(4, lvl + 1)
    return LEVELS_ORDER[lvl]


def _round_fee(x: float | None) -> int | None:
    if x is None:
        return None
    if x <= 0:
        return 0
    step = 100 if x < 10_000 else 1_000 if x < 100_000 else 10_000
    return int(math.ceil(x / step) * step)


async def solana_execution_brief() -> dict[str, Any]:
    snap = await snapshot()
    n = snap["norm"]
    pf = _pf_block(snap)
    eb = _epoch_block(snap)
    stats, basis = _basis_stats(snap)
    perf = n.get("perf")
    regime = _congestion(stats, perf)
    sol_usd = pf["sol_price"]["sol_usd"]
    jito = pf["jito_tip_floor"]

    if stats:
        std_fee = _round_fee(stats.get("p75"))
        fast_fee = _round_fee(max(stats.get("p90") or 0, stats.get("p75") or 0))
        # never recommend exactly zero when the upper tail of the market is paying a priority fee
        if std_fee == 0 and (stats.get("p90") or 0) > 0:
            std_fee = _round_fee(min(stats["p90"], 1_000))
    else:
        std_fee = fast_fee = None
    jt = jito["tips"] if jito["available"] else None

    def tip(level: str) -> dict[str, Any] | None:
        if not jt or jt[level]["sol"] is None:
            return None
        return {"percentile": level, "sol": jt[level]["sol"], "lamports": jt[level]["lamports"], "usd": jt[level]["usd"]}

    rec = {
        "standard_landing": {"priority_fee_micro_lamports_per_cu": std_fee, "basis": f"{basis} p75" if basis else None,
                             **_cost_at(std_fee, sol_usd), "jito_tip": tip("p50"),
                             "note": "typical inclusion within a few slots without bundles"},
        "fast_landing": {"priority_fee_micro_lamports_per_cu": fast_fee, "basis": f"{basis} p90" if basis else None,
                         **_cost_at(fast_fee, sol_usd), "jito_tip": tip("p75"),
                         "note": "competitive inclusion / bundle landing; use the p95 tip for urgent or contested trades"},
    }
    if jt:
        rec["urgent_landing"] = {"priority_fee_micro_lamports_per_cu": _round_fee(stats.get("p99")) if stats else None,
                                "basis": f"{basis} p99" if basis else None, "jito_tip": tip("p95"),
                                "note": "urgent / contested execution"}

    bits = []
    o, r = pf["observed_priority_fees_recent_block"], pf["prioritization_fees_rpc"]
    if o:
        bits.append(f"Solana congestion is {regime}: observed priority fees p50 {o['p50']:.0f}, p75 {o['p75']:.0f}, p90 {o['p90']:.0f} "
                    f"micro-lamports/CU across {o['sample_size']} non-vote txs in block {o['block_slot']}.")
    elif r:
        bits.append(f"Solana congestion is {regime} (based on RPC minimum-to-land fees: p75 {r['p75']:.0f}, p90 {r['p90']:.0f} micro-lamports/CU).")
    else:
        bits.append("Priority fee data unavailable.")
    if r and o:
        bits.append(f"RPC getRecentPrioritizationFees minimum-to-land p75 is {r['p75']:.0f}.")
    if jt:
        bits.append(f"Jito landed tip floor p50 {jt['p50']['sol']} SOL, p75 {jt['p75']['sol']} SOL, p95 {jt['p95']['sol']} SOL.")
    if perf:
        bits.append(f"Throughput ~{perf['avg_non_vote_tps']} non-vote TPS, avg slot time {perf['avg_slot_time_ms']} ms ({eb['network_health']}).")
    if std_fee is not None:
        s, f = rec["standard_landing"], rec["fast_landing"]
        bits.append(f"Recommended priority fee: standard {std_fee:,} micro-lamports/CU"
                    + (f" (~{s['priority_fee']['sol']} SOL for a 200k CU swap)" if s['priority_fee'] else "")
                    + f", fast {fast_fee:,} micro-lamports/CU"
                    + (f" (~{f['priority_fee']['sol']} SOL)" if f['priority_fee'] else "") + ".")
    if jt:
        bits.append(f"Recommended Jito tip: standard {jt['p50']['sol']} SOL (p50), fast {jt['p75']['sol']} SOL (p75).")
    if sol_usd:
        bits.append(f"SOL ${sol_usd}.")
    return {
        **_meta(snap),
        "congestion_regime": regime,
        "congestion_basis": basis,
        "network_health": eb["network_health"],
        "recommendations": rec,
        "agent_brief": " ".join(bits),
        "priority_fees": {"prioritization_fees_rpc": pf["prioritization_fees_rpc"],
                          "observed_priority_fees_recent_block": pf["observed_priority_fees_recent_block"],
                          "sol_price": pf["sol_price"], "cost_model": pf["cost_model"]},
        "jito_tip_floor": jito,
        "network": {"epoch_info": eb["epoch_info"],
                    "performance": ({k: v for k, v in perf.items() if k != "recent_samples"} if perf else None),
                    "inflation": eb["inflation"]},
        "congestion_regime_definitions": CONGESTION_DEFS,
        "disclaimer": "Informational execution analytics only; not financial advice and not a landing guarantee.",
    }
