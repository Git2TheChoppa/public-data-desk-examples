"""Token unlocks, emissions & vesting analytics for token-unlocks-emissions-intel.

All upstream sources are public and unauthenticated:
- DeFiLlama emissions dataset: https://defillama-datasets.llama.fi/emissionsProtocolsList
                               https://defillama-datasets.llama.fi/emissions/{slug}
  (the api.llama.fi/emissions endpoints are DefiLlama Pro-only and answer HTTP 402, so the public
   defillama-datasets host that powers defillama.com/unlocks is used instead.)
- CoinGecko markets:  https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&ids=...
- CoinPaprika tickers (fallback): https://api.coinpaprika.com/v1/tickers

Each emissions file is parsed and immediately reduced to a compact record (cumulative unlocked supply at
now + 0..90 days and +365 days, future cliff events within 90 days, supply metrics), so the ~470 MB of raw
schedule JSON is never held in memory.
"""

from __future__ import annotations

import asyncio
import bisect
import math
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "token-unlocks-emissions-intel/1.0 (+x402)", "Accept": "application/json"}

LLAMA_LIST = "https://defillama-datasets.llama.fi/emissionsProtocolsList"
LLAMA_EMISSION = "https://defillama-datasets.llama.fi/emissions/{slug}"
CG_MARKETS = "https://api.coingecko.com/api/v3/coins/markets"
PAPRIKA_TICKERS = "https://api.coinpaprika.com/v1/tickers"

EMISSIONS_TTL = 6 * 3600.0
MARKET_TTL = 300.0
RESULT_TTL = 300.0
HORIZON_DAYS = 90
LLAMA_CONCURRENCY = 6
DAY = 86400.0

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


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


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


# ------------------------------------------------------------------ emissions compaction

def _compact(slug: str, d: dict[str, Any], now: float) -> dict[str, Any]:
    series = []
    for s in ((d.get("documentedData") or {}).get("data") or []):
        pts = sorted(((p.get("timestamp"), p.get("unlocked") or 0) for p in (s.get("data") or []) if p.get("timestamp") is not None),
                     key=lambda x: x[0])
        if pts:
            series.append(([p[0] for p in pts], [float(p[1] or 0) for p in pts]))

    def unlocked_at(t: float) -> float:
        tot = 0.0
        for ts, vs in series:
            i = bisect.bisect_right(ts, t) - 1
            if i >= 0:
                tot += vs[i]
        return tot

    # cumulative net unlocked supply sampled daily: index k = now + k days (k = 0..90), plus +365d
    cum = [unlocked_at(now + k * DAY) for k in range(HORIZON_DAYS + 1)]
    cum365 = unlocked_at(now + 365 * DAY)
    final = unlocked_at(1e11)

    meta = d.get("metadata") or {}
    cliffs = []
    for e in meta.get("unlockEvents") or []:
        ts = _f(e.get("timestamp"))
        if ts is None or not (now < ts <= now + HORIZON_DAYS * DAY):
            continue
        allocs = [a for a in (e.get("cliffAllocations") or []) if (_f(a.get("amount")) or 0) > 0]
        amt = sum(_f(a.get("amount")) or 0 for a in allocs)
        if amt <= 0:
            continue
        cliffs.append({
            "ts": ts,
            "amount": amt,
            "allocations": [{"recipient": a.get("recipient"), "category": a.get("category"), "amount": _rnd(_f(a.get("amount")), 2)} for a in allocs],
        })
    cliffs.sort(key=lambda c: c["ts"])
    sm = d.get("supplyMetrics") or {}
    alloc = ((d.get("documentedData") or {}).get("tokenAllocation") or {}).get("current")
    return {
        "slug": slug,
        "name": d.get("name") or slug,
        "gecko_id": d.get("gecko_id") or None,
        "token": meta.get("token"),
        "category": d.get("protocolCategory"),
        "cum": cum,
        "cum365": cum365,
        "final_unlocked": final,
        "cliffs": cliffs,
        "max_supply_llama": _f(sm.get("maxSupply")),
        "allocation_pct": alloc if isinstance(alloc, dict) else None,
        "has_schedule": bool(series),
    }


async def _load_emissions() -> dict[str, Any]:
    now = time.time()
    async with _client() as c:
        slugs = (await _get(c, LLAMA_LIST)).json()
        if not isinstance(slugs, list) or not slugs:
            raise RuntimeError("DeFiLlama emissions protocol list empty")
        sem = asyncio.Semaphore(LLAMA_CONCURRENCY)
        out: dict[str, dict[str, Any]] = {}
        failed: list[str] = []

        async def one(slug: str) -> None:
            async with sem:
                try:
                    r = await _get(c, LLAMA_EMISSION.format(slug=slug), retries=1)
                    d = r.json()
                    del r
                    out[slug] = _compact(slug, d, now)
                    del d
                except Exception:  # noqa: BLE001
                    failed.append(slug)

        await asyncio.gather(*(one(s) for s in slugs))
    if len(out) < max(10, 0.3 * len(slugs)):
        raise RuntimeError(f"DeFiLlama emissions: only {len(out)}/{len(slugs)} protocol schedules loaded")
    return {"as_of": now, "protocols": out, "listed": len(slugs), "failed": failed}


async def emissions() -> tuple[dict[str, Any], bool, bool]:
    return await cached("emissions", _load_emissions, EMISSIONS_TTL)


# ------------------------------------------------------------------ market data

async def _load_coingecko(ids: list[str]) -> dict[str, dict[str, Any]]:
    res: dict[str, dict[str, Any]] = {}
    chunks = [ids[i:i + 180] for i in range(0, len(ids), 180)] or [[]]
    async with _client() as c:
        for ch in chunks:
            params = {"vs_currency": "usd", "per_page": 250, "page": 1}
            if ch:
                params["ids"] = ",".join(ch)
            data = (await _get(c, CG_MARKETS, params)).json()
            for t in data if isinstance(data, list) else []:
                price = _f(t.get("current_price"))
                if not t.get("id") or price is None:
                    continue
                res[t["id"]] = {
                    "source": "coingecko", "id": t["id"], "symbol": (t.get("symbol") or "").upper(), "name": t.get("name"),
                    "price": price, "market_cap": _f(t.get("market_cap")), "fdv": _f(t.get("fully_diluted_valuation")),
                    "circulating_supply": _f(t.get("circulating_supply")), "total_supply": _f(t.get("total_supply")),
                    "max_supply": _f(t.get("max_supply")), "volume_24h": _f(t.get("total_volume")),
                    "change_24h_pct": _f(t.get("price_change_percentage_24h")), "rank": t.get("market_cap_rank"),
                }
    if not res:
        raise RuntimeError("CoinGecko returned no market data")
    return res


async def _load_paprika() -> dict[str, list[dict[str, Any]]]:
    async with _client() as c:
        data = (await _get(c, PAPRIKA_TICKERS)).json()
    by_symbol: dict[str, list[dict[str, Any]]] = {}
    for t in data if isinstance(data, list) else []:
        q = (t.get("quotes") or {}).get("USD") or {}
        price = _f(q.get("price"))
        if price is None or price <= 0:
            continue
        mc = _f(q.get("market_cap"))
        row = {
            "source": "coinpaprika", "id": t.get("id"), "symbol": (t.get("symbol") or "").upper(), "name": t.get("name"),
            "price": price, "market_cap": mc, "fdv": None,
            "circulating_supply": (mc / price) if mc else None,  # paprika tickers omit circulating supply
            "total_supply": _f(t.get("total_supply")), "max_supply": _f(t.get("max_supply")),
            "volume_24h": _f(q.get("volume_24h")), "change_24h_pct": _f(q.get("percent_change_24h")), "rank": t.get("rank"),
        }
        by_symbol.setdefault(row["symbol"], []).append(row)
    if not by_symbol:
        raise RuntimeError("CoinPaprika returned no tickers")
    return by_symbol


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


async def market_data() -> dict[str, Any]:
    """Join emissions schedules with live market data. Returns tokens keyed by slug."""
    async def loader() -> dict[str, Any]:
        errors: list[str] = []
        em, _, em_stale = await emissions()
        if em_stale:
            errors.append("defillama emissions: refresh failed, serving stale cache")
        protos = em["protocols"]
        ids = sorted({p["gecko_id"] for p in protos.values() if p["gecko_id"]})
        cg: dict[str, dict[str, Any]] = {}
        pap: dict[str, list[dict[str, Any]]] = {}
        cg_res, pap_res = await asyncio.gather(_load_coingecko(ids), _load_paprika(), return_exceptions=True)
        if isinstance(cg_res, Exception):
            errors.append(f"coingecko: {cg_res}")
        else:
            cg = cg_res
        if isinstance(pap_res, Exception):
            errors.append(f"coinpaprika: {pap_res}")
        else:
            pap = pap_res
        if not cg and not pap:
            raise RuntimeError("no market data source available: " + "; ".join(errors))

        tokens: dict[str, dict[str, Any]] = {}
        excluded: dict[str, str] = {}
        for slug, p in protos.items():
            m = cg.get(p["gecko_id"] or "")
            if m is None and pap:
                # fallback: paprika ticker with the same name (preferred) or symbol, highest ranked
                nn = _norm(p["name"])
                cands = [r for rows in pap.values() for r in rows if _norm(r["name"]) == nn]
                if not cands and p["gecko_id"]:
                    cands = [r for rows in pap.values() for r in rows if _norm(r["name"]) == _norm(p["gecko_id"])]
                if cands:
                    m = sorted(cands, key=lambda r: r["rank"] or 10**9)[0]
            reason = _exclude_reason(p, m)
            if reason:
                excluded[slug] = reason
                continue
            tokens[slug] = {**p, "mkt": m}
        return {"tokens": tokens, "excluded": excluded, "errors": errors, "emissions_protocols": len(protos), "emissions_listed": em["listed"],
                "emissions_failed": len(em["failed"]), "emissions_as_of": em["as_of"],
                "sources": {"coingecko": bool(cg), "coinpaprika": bool(pap)}}

    val, from_cache, stale = await cached("market", loader, MARKET_TTL)
    if stale:
        val = {**val, "errors": val["errors"] + ["market data refresh failed, serving stale cache"]}
    return val


# ------------------------------------------------------------------ metrics

def _emission(tok: dict[str, Any], days: int) -> float:
    cum = tok["cum"]
    k = max(0, min(HORIZON_DAYS, int(days)))
    return max(0.0, cum[k] - cum[0])


def _exclude_reason(p: dict[str, Any], m: dict[str, Any] | None) -> str | None:
    """Drop tokenized stocks (share-count schedules vs token supply) and tokens without usable market data."""
    gid = (p.get("gecko_id") or "").lower()
    if "tokenized-stock" in gid or "xstock" in gid or "bstocks" in gid:
        return "tokenized_stock"
    if not m:
        return None
    if not m.get("circulating_supply") or not m.get("market_cap"):
        return "no_circulating_supply_or_market_cap"
    ref = max(m.get("total_supply") or 0, m.get("circulating_supply") or 0, m.get("max_supply") or 0)
    fin = p.get("final_unlocked") or 0
    if ref > 0 and fin > 0 and fin / ref > 10:
        return "schedule_supply_units_mismatch"
    return None


def _metrics(tok: dict[str, Any]) -> dict[str, Any]:
    m = tok.get("mkt") or {}
    price = m.get("price")
    circ = m.get("circulating_supply")
    mcap = m.get("market_cap") or ((price * circ) if price and circ else None)
    max_s = m.get("max_supply") or tok.get("max_supply_llama")
    total_s = m.get("total_supply")
    # fully diluted supply: max supply if known, else total supply, else final scheduled emissions
    fd_supply = max_s or total_s or (tok.get("final_unlocked") or None)
    fdv = m.get("fdv")
    if price and fd_supply:
        fdv_calc = price * fd_supply
        fdv = max(fdv or 0, fdv_calc) if fdv else fdv_calc
    overhang = (fdv / mcap) if fdv and mcap else None
    uncirc_pct = None
    if circ and fd_supply and fd_supply > 0:
        uncirc_pct = max(0.0, min(100.0, (1 - circ / fd_supply) * 100))
    e30 = _emission(tok, 30)
    e365 = max(0.0, tok["cum365"] - tok["cum"][0])
    infl = (e365 / circ * 100) if circ else None
    return {
        "price": price, "circulating_supply": circ, "market_cap": mcap, "fdv": fdv, "fd_supply": fd_supply,
        "max_supply": max_s, "total_supply": total_s, "volume_24h": m.get("volume_24h"),
        "fdv_to_mcap": overhang, "uncirculated_pct": uncirc_pct,
        "emission_30d_tokens": e30, "emission_365d_tokens": e365, "annual_inflation_pct_of_circulating": infl,
    }


def _identity(tok: dict[str, Any]) -> dict[str, Any]:
    m = tok.get("mkt") or {}
    return {"slug": tok["slug"], "name": tok["name"], "symbol": m.get("symbol") or None, "coingecko_id": tok.get("gecko_id"),
            "category": tok.get("category")}


def _supply(unlocked_tokens: float, mt: dict[str, Any]) -> dict[str, Any]:
    price = mt["price"]
    circ = mt["circulating_supply"]
    return {
        "token_amount": _rnd(unlocked_tokens, 2),
        "usd_value": _rnd(unlocked_tokens * price, 2) if price else None,
        "pct_of_circulating_supply": _rnd(unlocked_tokens / circ * 100, 4) if circ else None,
    }


def _cliff_groups(tok: dict[str, Any], now: float, days: int) -> list[dict[str, Any]]:
    """Cliff events inside the window, grouped per UTC day (merge cliffs within 10 minutes)."""
    end = now + days * DAY
    groups: list[dict[str, Any]] = []
    for c in tok["cliffs"]:
        if not (now < c["ts"] <= end):
            continue
        if groups and c["ts"] - groups[-1]["ts"] <= 600:
            groups[-1]["amount"] += c["amount"]
            groups[-1]["allocations"] += c["allocations"]
        else:
            groups.append({"ts": c["ts"], "amount": c["amount"], "allocations": list(c["allocations"])})
    return groups


def _token_events(tok: dict[str, Any], now: float, days: int) -> list[dict[str, Any]]:
    mt = _metrics(tok)
    groups = _cliff_groups(tok, now, days)
    total = _emission(tok, days)
    events = []
    cliff_sum = sum(g["amount"] for g in groups)
    if len(groups) > 4:
        # frequent (e.g. daily) cliffs: aggregate into one row
        first = groups[0]
        events.append({"unlock_type": "recurring_cliffs", "ts": first["ts"], "amount": cliff_sum, "events_in_window": len(groups),
                       "allocations": _agg_allocs([a for g in groups for a in g["allocations"]])})
    else:
        for g in groups:
            events.append({"unlock_type": "cliff", "ts": g["ts"], "amount": g["amount"], "events_in_window": 1,
                           "allocations": g["allocations"]})
    linear = total - cliff_sum
    if linear > 0 and (total <= 0 or linear / total >= 0.02) and linear > 1e-9:
        events.append({"unlock_type": "linear_emissions", "ts": None, "amount": linear, "events_in_window": None, "allocations": []})
    out = []
    for e in events:
        row = {**_identity(tok), "unlock_type": e["unlock_type"],
               "unlock_date": _iso(e["ts"]) if e["ts"] else None,
               "days_to_unlock": _rnd((e["ts"] - now) / DAY, 2) if e["ts"] else None,
               "window_days": days if e["ts"] is None else None,
               **_supply(e["amount"], mt),
               "allocations": e["allocations"][:8],
               "price_usd": mt["price"], "circulating_supply": _rnd(mt["circulating_supply"], 2),
               "volume_24h_usd": _rnd(mt["volume_24h"], 2), "market_data_source": (tok.get("mkt") or {}).get("source")}
        if e["events_in_window"] and e["events_in_window"] > 1:
            row["cliff_events_in_window"] = e["events_in_window"]
        if e["ts"] is None:
            row["note"] = f"continuous linear vesting/emissions released over the next {days} days (no single cliff date)"
        out.append(row)
    return out


def _agg_allocs(allocs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    agg: dict[tuple, dict[str, Any]] = {}
    for a in allocs:
        k = (a.get("recipient"), a.get("category"))
        if k not in agg:
            agg[k] = {"recipient": a.get("recipient"), "category": a.get("category"), "amount": 0.0}
        agg[k]["amount"] += a.get("amount") or 0
    rows = sorted(agg.values(), key=lambda r: -r["amount"])
    for r in rows:
        r["amount"] = _rnd(r["amount"], 2)
    return rows


def _rank_key_usd(r: dict[str, Any]) -> float:
    return r.get("usd_value") or 0.0


# ------------------------------------------------------------------ routes

async def upcoming_unlocks(days: int = 30, limit: int = 25) -> dict[str, Any]:
    days = int(days)
    if days < 1 or days > HORIZON_DAYS:
        raise LookupError(f"days must be between 1 and {HORIZON_DAYS}")
    limit = max(1, min(100, int(limit)))

    async def loader():
        return await market_data()
    md = await market_data()
    now = time.time()
    events: list[dict[str, Any]] = []
    per_token: list[dict[str, Any]] = []
    for tok in md["tokens"].values():
        if not tok.get("mkt"):
            continue
        ev = _token_events(tok, md["emissions_as_of"], days)
        events += ev
        mt = _metrics(tok)
        tot = _emission(tok, days)
        if tot > 0:
            groups = _cliff_groups(tok, md["emissions_as_of"], days)
            per_token.append({**_identity(tok), **_supply(tot, mt),
                              "next_cliff_date": _iso(groups[0]["ts"]) if groups else None,
                              "next_cliff_days": _rnd((groups[0]["ts"] - md["emissions_as_of"]) / DAY, 2) if groups else None,
                              "cliff_events_in_window": len(groups),
                              "volume_24h_usd": _rnd(mt["volume_24h"], 2),
                              "unlock_usd_to_24h_volume": _rnd((tot * mt["price"]) / mt["volume_24h"], 3) if mt["price"] and mt["volume_24h"] else None})
    by_usd = sorted(events, key=_rank_key_usd, reverse=True)
    by_pct = sorted(events, key=lambda r: r.get("pct_of_circulating_supply") or 0, reverse=True)
    for i, r in enumerate(by_usd, 1):
        r["rank_by_usd_value"] = i
    pct_rank = {id(r): i for i, r in enumerate(by_pct, 1)}
    for r in by_usd:
        r["rank_by_pct_of_circulating"] = pct_rank[id(r)]
    tokens_by_usd = sorted(per_token, key=_rank_key_usd, reverse=True)
    total_usd = sum(_rank_key_usd(r) for r in per_token)
    top = by_usd[0] if by_usd else None
    summary = (f"{len(per_token)} tokens have scheduled unlocks/emissions in the next {days} days, totalling {_usd(total_usd)} "
               f"across {len(events)} unlock events/streams.")
    if top:
        summary += (f" Largest single unlock by USD value: {top['symbol'] or top['name']} {top['unlock_type']} "
                    f"{_usd(top['usd_value'])} ({top['pct_of_circulating_supply']}% of circulating supply)"
                    + (f" on {top['unlock_date'][:10]}." if top["unlock_date"] else f" over the next {days} days."))
    return {
        "as_of": _now_iso(),
        "filters": {"days": days, "limit": limit},
        "coverage": {"emissions_protocols_listed": md["emissions_listed"], "emissions_schedules_loaded": md["emissions_protocols"],
                     "tokens_with_market_data": sum(1 for t in md["tokens"].values() if t.get("mkt")),
                     "tokens_with_unlocks_in_window": len(per_token), "unlock_events": len(events),
                     "excluded": md["excluded"]},
        "totals": {"unlock_usd_in_window": _rnd(total_usd, 2)},
        "unlocks_ranked_by_usd_value": by_usd[:limit],
        "unlocks_ranked_by_pct_of_circulating_supply": by_pct[:limit],
        "tokens_ranked_by_total_unlock_usd": tokens_by_usd[:limit],
        "summary": summary,
        "methodology": "Unlock amounts come from DeFiLlama emission schedules: discrete cliff events (metadata.unlockEvents) "
                       "plus net change in cumulative unlocked supply over the window (linear vesting, staking/farming emissions). "
                       "USD values use live CoinGecko prices (CoinPaprika fallback). Frequent (>4) cliffs per token in the window are aggregated.",
        "upstream_errors": md["errors"],
    }


def _pressure(infl: float | None) -> str:
    if infl is None:
        return "unknown"
    if infl >= 50:
        return "very_high"
    if infl >= 20:
        return "high"
    if infl >= 7:
        return "moderate"
    return "low"


async def fdv_overhang_screener(min_mcap_usd: float = 0.0, limit: int = 25) -> dict[str, Any]:
    min_mcap_usd = max(0.0, float(min_mcap_usd or 0))
    limit = max(1, min(100, int(limit)))
    md = await market_data()
    rows = []
    for tok in md["tokens"].values():
        if not tok.get("mkt"):
            continue
        mt = _metrics(tok)
        if not mt["market_cap"] or mt["fdv_to_mcap"] is None:
            continue
        if mt["market_cap"] < min_mcap_usd:
            continue
        e30 = mt["emission_30d_tokens"]
        rows.append({
            **_identity(tok),
            "price_usd": mt["price"],
            "market_cap_usd": _rnd(mt["market_cap"], 2),
            "fdv_usd": _rnd(mt["fdv"], 2),
            "fdv_to_mcap_ratio": _rnd(mt["fdv_to_mcap"], 3),
            "circulating_supply": _rnd(mt["circulating_supply"], 2),
            "fully_diluted_supply": _rnd(mt["fd_supply"], 2),
            "circulating_pct_of_supply": _rnd(100 - mt["uncirculated_pct"], 2) if mt["uncirculated_pct"] is not None else None,
            "locked_uncirculated_pct_of_supply": _rnd(mt["uncirculated_pct"], 2),
            "scheduled_emission_30d_tokens": _rnd(e30, 2),
            "scheduled_emission_30d_usd": _rnd(e30 * mt["price"], 2) if mt["price"] else None,
            "scheduled_emission_30d_pct_of_circulating": _rnd(e30 / mt["circulating_supply"] * 100, 3) if mt["circulating_supply"] else None,
            "scheduled_emission_365d_tokens": _rnd(mt["emission_365d_tokens"], 2),
            "annual_inflation_pct_of_circulating": _rnd(mt["annual_inflation_pct_of_circulating"], 2),
            "emission_pressure": _pressure(mt["annual_inflation_pct_of_circulating"]),
            "volume_24h_usd": _rnd(mt["volume_24h"], 2),
            "market_cap_rank": (tok.get("mkt") or {}).get("rank"),
            "market_data_source": (tok.get("mkt") or {}).get("source"),
            "allocation_pct_current": tok.get("allocation_pct"),
        })
    rows.sort(key=lambda r: -(r["fdv_to_mcap_ratio"] or 0))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    by_infl = sorted([r for r in rows if r["annual_inflation_pct_of_circulating"] is not None],
                     key=lambda r: -r["annual_inflation_pct_of_circulating"])
    top = rows[0] if rows else None
    summary = f"{len(rows)} tokens screened (market cap >= {_usd(min_mcap_usd)})."
    if top:
        summary += (f" Highest FDV overhang: {top['symbol'] or top['name']} at {top['fdv_to_mcap_ratio']}x FDV/mcap, "
                    f"{top['locked_uncirculated_pct_of_supply']}% of supply not circulating.")
    if by_infl:
        b = by_infl[0]
        summary += f" Highest scheduled emission inflation: {b['symbol'] or b['name']} ~{b['annual_inflation_pct_of_circulating']}% of circulating supply over the next 365 days."
    return {
        "as_of": _now_iso(),
        "filters": {"min_mcap_usd": min_mcap_usd, "limit": limit},
        "coverage": {"emissions_schedules_loaded": md["emissions_protocols"],
                     "tokens_with_market_data": sum(1 for t in md["tokens"].values() if t.get("mkt")), "tokens_screened": len(rows),
                     "excluded": md["excluded"]},
        "tokens_ranked_by_fdv_overhang": rows[:limit],
        "tokens_ranked_by_emission_inflation": [{k: r[k] for k in ("slug", "name", "symbol", "market_cap_usd", "fdv_to_mcap_ratio",
                                                                  "annual_inflation_pct_of_circulating", "emission_pressure",
                                                                  "scheduled_emission_30d_pct_of_circulating")} for r in by_infl[:limit]],
        "summary": summary,
        "methodology": "FDV = max(CoinGecko FDV, price x fully diluted supply), where fully diluted supply = max supply, else total supply, "
                       "else final scheduled emissions. Overhang = FDV / circulating market cap. Locked/uncirculated % = 1 - circulating / fully diluted supply. "
                       "Emission inflation = scheduled net unlocks over the next 365 days / circulating supply (very_high >= 50%, high >= 20%, moderate >= 7%).",
        "upstream_errors": md["errors"],
    }


def _shock_score(days_of_volume: float | None, unlock_pct_circ: float | None, overhang: float | None) -> tuple[float, str]:
    # absorption: 0 days -> 0, 1 day -> ~30, 3 days -> ~45, >= 10 days -> 50
    a = 0.0 if not days_of_volume else min(50.0, 30.0 * math.log10(1 + 3 * days_of_volume) / math.log10(4))
    s = 0.0 if not unlock_pct_circ else min(25.0, 25.0 * unlock_pct_circ / 10.0)
    o = 0.0 if not overhang else min(25.0, max(0.0, (overhang - 1.0) / 3.0 * 25.0))
    score = round(min(100.0, a + s + o), 1)
    level = "severe" if score >= 70 else "high" if score >= 50 else "moderate" if score >= 30 else "low"
    return score, level


def _token_shock(tok: dict[str, Any], days: int) -> dict[str, Any]:
    mt = _metrics(tok)
    now_em = md_now = tok  # noqa: F841
    groups = _cliff_groups(tok, tok["_as_of"], days)
    tot = _emission(tok, days)
    usd = tot * mt["price"] if mt["price"] else None
    dov = (usd / mt["volume_24h"]) if usd is not None and mt["volume_24h"] else None
    pct = (tot / mt["circulating_supply"] * 100) if mt["circulating_supply"] else None
    score, level = _shock_score(dov, pct, mt["fdv_to_mcap"])
    biggest = max(groups, key=lambda g: g["amount"]) if groups else None
    return {
        **_identity(tok),
        "window_days": days,
        "unlock_tokens_in_window": _rnd(tot, 2),
        "unlock_usd_in_window": _rnd(usd, 2),
        "unlock_pct_of_circulating_supply": _rnd(pct, 3),
        "volume_24h_usd": _rnd(mt["volume_24h"], 2),
        "days_of_volume_to_absorb": _rnd(dov, 3),
        "cliff_events_in_window": len(groups),
        "next_cliff": ({"date": _iso(groups[0]["ts"]), "days_to_unlock": _rnd((groups[0]["ts"] - tok["_as_of"]) / DAY, 2),
                        **_supply(groups[0]["amount"], mt), "allocations": groups[0]["allocations"][:8]} if groups else None),
        "largest_cliff": ({"date": _iso(biggest["ts"]), "days_to_unlock": _rnd((biggest["ts"] - tok["_as_of"]) / DAY, 2),
                           **_supply(biggest["amount"], mt), "allocations": biggest["allocations"][:8]} if biggest else None),
        "price_usd": mt["price"],
        "market_cap_usd": _rnd(mt["market_cap"], 2),
        "fdv_usd": _rnd(mt["fdv"], 2),
        "fdv_to_mcap_ratio": _rnd(mt["fdv_to_mcap"], 3),
        "locked_uncirculated_pct_of_supply": _rnd(mt["uncirculated_pct"], 2),
        "annual_inflation_pct_of_circulating": _rnd(mt["annual_inflation_pct_of_circulating"], 2),
        "emission_pressure": _pressure(mt["annual_inflation_pct_of_circulating"]),
        "shock_score": score,
        "shock_level": level,
        "market_data_source": (tok.get("mkt") or {}).get("source"),
    }


def _find_token(tokens: dict[str, dict[str, Any]], q: str) -> dict[str, Any] | None:
    ql = q.strip().lower()
    qn = _norm(q)
    cands = list(tokens.values())
    for f in (lambda t: t["slug"].lower() == ql,
              lambda t: (t.get("gecko_id") or "").lower() == ql,
              lambda t: ((t.get("mkt") or {}).get("symbol") or "").lower() == ql,
              lambda t: (t["name"] or "").lower() == ql,
              lambda t: _norm(t["name"]) == qn or _norm(t["slug"]) == qn):
        hits = [t for t in cands if f(t)]
        if hits:
            hits.sort(key=lambda t: (t.get("mkt") is None, -(((t.get("mkt") or {}).get("market_cap")) or 0)))
            return hits[0]
    hits = [t for t in cands if qn and (qn in _norm(t["name"]) or qn in _norm(t["slug"]))]
    if hits:
        hits.sort(key=lambda t: (t.get("mkt") is None, -(((t.get("mkt") or {}).get("market_cap")) or 0)))
        return hits[0]
    return None


_SCORE_DOC = ("shock_score 0-100 = absorption (up to 50: unlock USD in window / 24h volume, log-scaled) + supply dilution "
              "(up to 25: unlock as % of circulating supply, 10% = max) + FDV overhang (up to 25: FDV/mcap 4x = max). "
              "Levels: low < 30, moderate < 50, high < 70, severe >= 70.")


async def unlock_shock_brief(token: str | None = None, symbol: str | None = None, days: int = 30) -> dict[str, Any]:
    days = int(days)
    if days < 1 or days > HORIZON_DAYS:
        raise LookupError(f"days must be between 1 and {HORIZON_DAYS}")
    md = await market_data()
    toks = {s: {**t, "_as_of": md["emissions_as_of"]} for s, t in md["tokens"].items()}
    q = (token or symbol or "").strip() or None

    if q:
        tok = _find_token(toks, q)
        if tok is None:
            raise LookupError(f"unknown token '{q}': not in the DeFiLlama emissions dataset")
        if not tok.get("mkt"):
            raise LookupError(f"no live market data for '{q}' ({tok['name']})")
        s = _token_shock(tok, days)
        windows = {}
        for w in (7, 30, 90):
            x = _token_shock(tok, w)
            windows[f"{w}d"] = {k: x[k] for k in ("unlock_tokens_in_window", "unlock_usd_in_window", "unlock_pct_of_circulating_supply",
                                                  "days_of_volume_to_absorb", "cliff_events_in_window", "shock_score", "shock_level")}
        upcoming = []
        for g in _cliff_groups(tok, tok["_as_of"], HORIZON_DAYS)[:10]:
            upcoming.append({"date": _iso(g["ts"]), "days_to_unlock": _rnd((g["ts"] - tok["_as_of"]) / DAY, 2),
                             **_supply(g["amount"], _metrics(tok)), "allocations": g["allocations"][:8]})
        name = s["symbol"] or s["name"]
        parts = [f"Unlock supply-shock brief for {s['name']} ({name}), next {days} days: scheduled unlocks/emissions "
                 f"{_fmt_tokens(s['unlock_tokens_in_window'])} tokens (~{_usd(s['unlock_usd_in_window'])}), "
                 f"{s['unlock_pct_of_circulating_supply']}% of circulating supply."]
        if s["days_of_volume_to_absorb"] is not None:
            parts.append(f"That equals {s['days_of_volume_to_absorb']} days of 24h trading volume ({_usd(s['volume_24h_usd'])}) to absorb.")
        if s["next_cliff"]:
            parts.append(f"Next cliff: {s['next_cliff']['date'][:10]} ({s['next_cliff']['days_to_unlock']} days), "
                         f"{_fmt_tokens(s['next_cliff']['token_amount'])} tokens (~{_usd(s['next_cliff']['usd_value'])}).")
        else:
            parts.append("No discrete cliff events scheduled in the window; unlocks are continuous/linear.")
        parts.append(f"FDV overhang {s['fdv_to_mcap_ratio']}x (FDV {_usd(s['fdv_usd'])} vs mcap {_usd(s['market_cap_usd'])}), "
                     f"{s['locked_uncirculated_pct_of_supply']}% of supply not circulating; scheduled 365d emission inflation "
                     f"{s['annual_inflation_pct_of_circulating']}% of circulating ({s['emission_pressure']}).")
        parts.append(f"Supply-shock score {s['shock_score']}/100 ({s['shock_level']}).")
        return {
            "as_of": _now_iso(),
            "scope": {"token": q, "matched": {"slug": tok["slug"], "name": tok["name"], "symbol": s["symbol"]}, "days": days},
            "shock": s,
            "windows": windows,
            "upcoming_cliffs_90d": upcoming,
            "allocation_pct_current": tok.get("allocation_pct"),
            "risk_flags": _flags(s),
            "agent_brief": " ".join(parts),
            "methodology": _SCORE_DOC,
            "upstream_errors": md["errors"],
        }

    rows = [_token_shock(t, days) for t in toks.values() if t.get("mkt")]
    active = [r for r in rows if (r["unlock_tokens_in_window"] or 0) > 0]
    ranked = sorted(active, key=lambda r: (-r["shock_score"], -(r["unlock_usd_in_window"] or 0)))
    by_usd = sorted(active, key=lambda r: -(r["unlock_usd_in_window"] or 0))
    by_dov = sorted([r for r in active if r["days_of_volume_to_absorb"] is not None and (r["market_cap_usd"] or 0) >= 10_000_000
                     and (r["volume_24h_usd"] or 0) >= 100_000],
                    key=lambda r: -r["days_of_volume_to_absorb"])
    levels: dict[str, int] = {}
    for r in active:
        levels[r["shock_level"]] = levels.get(r["shock_level"], 0) + 1
    total_usd = sum(r["unlock_usd_in_window"] or 0 for r in active)
    slim = ("slug", "name", "symbol", "unlock_usd_in_window", "unlock_pct_of_circulating_supply", "days_of_volume_to_absorb",
            "fdv_to_mcap_ratio", "shock_score", "shock_level")
    parts = [f"Market-wide unlock supply-shock brief, next {days} days: {len(active)} tokens with scheduled unlocks/emissions "
             f"totalling {_usd(total_usd)}."]
    if ranked:
        t = ranked[0]
        parts.append(f"Highest shock score: {t['symbol'] or t['name']} {t['shock_score']}/100 ({t['shock_level']}), "
                     f"{_usd(t['unlock_usd_in_window'])} unlock = {t['days_of_volume_to_absorb']} days of volume, FDV overhang {t['fdv_to_mcap_ratio']}x.")
    if by_usd:
        t = by_usd[0]
        parts.append(f"Largest unlock by USD: {t['symbol'] or t['name']} {_usd(t['unlock_usd_in_window'])} ({t['unlock_pct_of_circulating_supply']}% of circulating).")
    if by_dov:
        t = by_dov[0]
        parts.append(f"Hardest to absorb vs liquidity (mcap >= $10M): {t['symbol'] or t['name']} at {t['days_of_volume_to_absorb']} days of 24h volume.")
    parts.append("Shock levels: " + ", ".join(f"{k} {v}" for k, v in sorted(levels.items())) + ".")
    parts.append("Pass ?token= or ?symbol= (e.g. arb, sui, aptos) for a single-token brief.")
    return {
        "as_of": _now_iso(),
        "scope": {"token": None, "label": "market-wide", "days": days},
        "coverage": {"emissions_schedules_loaded": md["emissions_protocols"], "tokens_with_market_data": len(rows),
                     "tokens_with_unlocks_in_window": len(active),
                     "excluded": md["excluded"]},
        "totals": {"unlock_usd_in_window": _rnd(total_usd, 2), "shock_levels": levels},
        "top_supply_shocks": ranked[:15],
        "largest_unlocks_by_usd": [{k: r[k] for k in slim} for r in by_usd[:10]],
        "hardest_to_absorb_vs_volume": [{k: r[k] for k in slim} for r in by_dov[:10]],
        "agent_brief": " ".join(parts),
        "methodology": _SCORE_DOC,
        "upstream_errors": md["errors"],
    }


def _fmt_tokens(x: float | None) -> str:
    if x is None:
        return "n/a"
    a = abs(x)
    if a >= 1e9:
        return f"{x / 1e9:.2f}B"
    if a >= 1e6:
        return f"{x / 1e6:.2f}M"
    if a >= 1e3:
        return f"{x / 1e3:.1f}K"
    return f"{x:.2f}"


def _flags(s: dict[str, Any]) -> list[str]:
    f = []
    dov = s.get("days_of_volume_to_absorb")
    if dov is not None and dov >= 1:
        f.append(f"unlock_exceeds_daily_volume ({dov} days of volume)")
    pct = s.get("unlock_pct_of_circulating_supply")
    if pct is not None and pct >= 5:
        f.append(f"large_dilution ({pct}% of circulating supply in window)")
    oh = s.get("fdv_to_mcap_ratio")
    if oh is not None and oh >= 2:
        f.append(f"high_fdv_overhang ({oh}x)")
    lc = s.get("largest_cliff")
    if lc and lc.get("pct_of_circulating_supply") is not None and lc["pct_of_circulating_supply"] >= 2:
        f.append(f"large_cliff_ahead ({lc['pct_of_circulating_supply']}% of circulating on {lc['date'][:10]})")
    if s.get("emission_pressure") in ("high", "very_high"):
        f.append(f"{s['emission_pressure']}_emission_inflation")
    return f
