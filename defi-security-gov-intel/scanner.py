"""DeFi security (DefiLlama hacks) + DAO governance (Snapshot) analytics for defi-security-gov-intel.

All upstream sources are public and unauthenticated:
- DefiLlama hacks: https://api.llama.fi/hacks
- Snapshot GraphQL: https://hub.snapshot.org/graphql
"""

from __future__ import annotations

import asyncio
import math
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

HACKS_TTL = 600.0
SNAP_TTL = 120.0
UA = {"User-Agent": "defi-security-gov-intel/1.0 (+x402)", "Accept": "application/json"}

HACKS_URL = "https://api.llama.fi/hacks"
SNAPSHOT_URL = "https://hub.snapshot.org/graphql"

# Verified live Snapshot space IDs (2026-12-23): aave.eth does NOT exist; Aave DAO is aavedao.eth.
DAOS: dict[str, dict[str, Any]] = {
    "aave": {"name": "Aave", "space": "aavedao.eth", "aliases": ["aavedao", "aave dao", "aavedao.eth", "aave.eth"],
             "hack_terms": ["aave"], "chains": []},
    "arbitrum": {"name": "Arbitrum", "space": "arbitrumfoundation.eth",
                 "aliases": ["arbitrumfoundation", "arbitrum dao", "arbitrumfoundation.eth", "arb"],
                 "hack_terms": ["arbitrum"], "chains": ["arbitrum"]},
    "uniswap": {"name": "Uniswap", "space": "uniswapgovernance.eth",
                "aliases": ["uniswapgovernance", "uniswap governance", "uniswapgovernance.eth", "uni"],
                "hack_terms": ["uniswap"], "chains": []},
    "lido": {"name": "Lido", "space": "lido-snapshot.eth", "aliases": ["lido-snapshot", "lido dao", "lido-snapshot.eth"],
             "hack_terms": ["lido"], "chains": []},
    "ens": {"name": "ENS", "space": "ens.eth", "aliases": ["ens dao", "ens.eth", "ethereum name service"],
            "hack_terms": ["ens "], "chains": []},
    "optimism": {"name": "Optimism", "space": "opcollective.eth",
                 "aliases": ["opcollective", "optimism collective", "op collective", "opcollective.eth", "op"],
                 "hack_terms": ["optimism", "op mainnet"], "chains": ["optimism"]},
}
SPACE_TO_DAO = {v["space"]: k for k, v in DAOS.items()}
ALL_SPACES = [v["space"] for v in DAOS.values()]

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}


async def cached(key: str, loader: Callable[[], Awaitable[Any]], ttl: float) -> tuple[Any, bool]:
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
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _rnd(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def _now() -> float:
    return time.time()


def _iso(ts: float | int | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat(timespec="seconds")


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
        return f"${x / 1e3:.1f}k"
    return f"${x:.0f}"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=8.0), headers=UA, follow_redirects=True)


async def _req(c: httpx.AsyncClient, method: str, url: str, *, json_body: Any = None, retries: int = 1) -> httpx.Response:
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = await c.request(method, url, json=json_body)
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


async def _safe(coro: Awaitable[Any]) -> tuple[Any, str | None]:
    try:
        return await coro, None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {str(exc)[:160]}"


# ---------------------------------------------------------------- upstream loaders

async def _load_hacks() -> list[dict[str, Any]]:
    async with _client() as c:
        d = (await _req(c, "GET", HACKS_URL)).json()
    if isinstance(d, dict):
        d = d.get("hacks") or d.get("data") or []
    if not isinstance(d, list) or not d:
        raise RuntimeError("DefiLlama hacks returned no rows")
    return d


async def hacks() -> tuple[list[dict[str, Any]], bool]:
    return await cached("hacks", _load_hacks, HACKS_TTL)


PROPOSAL_FIELDS = ("id title body state start end created votes quorum choices scores scores_total scores_state type "
                   "author discussion snapshot link space { id name }")


async def _gql(c: httpx.AsyncClient, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    r = await _req(c, "POST", SNAPSHOT_URL, json_body={"query": query, "variables": variables})
    d = r.json()
    if d.get("errors"):
        raise RuntimeError(f"Snapshot GraphQL error: {str(d['errors'])[:200]}")
    return d.get("data") or {}


async def _load_space_proposals(space: str) -> dict[str, Any]:
    q = ("query($s: String!) { space(id: $s) { id name followersCount proposalsCount } "
         "proposals(first: 60, where: { space: $s }, orderBy: \"created\", orderDirection: desc) { " + PROPOSAL_FIELDS + " } }")
    async with _client() as c:
        d = await _gql(c, q, {"s": space})
    return {"space": d.get("space"), "proposals": d.get("proposals") or []}


async def space_proposals(space: str) -> tuple[dict[str, Any], bool]:
    return await cached(f"snap:{space}", lambda: _load_space_proposals(space), SNAP_TTL)


async def load_spaces(spaces: list[str]) -> tuple[dict[str, dict[str, Any]], dict[str, str], bool]:
    res = await asyncio.gather(*[_safe(space_proposals(s)) for s in spaces])
    out: dict[str, dict[str, Any]] = {}
    errs: dict[str, str] = {}
    all_cached = True
    for s, (val, err) in zip(spaces, res):
        if err:
            errs[s] = err
        else:
            data, hit = val
            out[s] = data
            all_cached &= hit
    return out, errs, all_cached


# ---------------------------------------------------------------- helpers

def resolve_dao(x: str | None) -> str | None:
    """Map a DAO name / alias / Snapshot space id to our DAO key; None if unknown."""
    if not x:
        return None
    s = x.strip().lower()
    if s in DAOS:
        return s
    for k, v in DAOS.items():
        if s == v["space"] or s in v["aliases"]:
            return k
    return None


def _state_of(p: dict[str, Any], now: float) -> str:
    st = p.get("state")
    if st in ("active", "pending", "closed"):
        return st
    start, end = _f(p.get("start")) or 0, _f(p.get("end")) or 0
    return "pending" if now < start else ("active" if now <= end else "closed")


def _human_dur(sec: float) -> str:
    sec = max(0, int(sec))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


def _proposal_view(p: dict[str, Any], now: float, body_chars: int = 0) -> dict[str, Any]:
    st = _state_of(p, now)
    start, end = _f(p.get("start")), _f(p.get("end"))
    sp = p.get("space") or {}
    choices = p.get("choices") or []
    scores = [_f(s) or 0.0 for s in (p.get("scores") or [])]
    total = _f(p.get("scores_total"))
    if total is None:
        total = sum(scores)
    res = []
    for i, ch in enumerate(choices):
        sc = scores[i] if i < len(scores) else 0.0
        res.append({"choice": ch, "score": _rnd(sc, 2), "share_pct": _rnd(100 * sc / total, 2) if total else None})
    leader = max(res, key=lambda r: r["score"] or 0)["choice"] if res and total else None
    quorum = _f(p.get("quorum"))
    link = p.get("link") or (f"https://snapshot.box/#/s:{sp.get('id')}/proposal/{p.get('id')}" if sp.get("id") else None)
    out: dict[str, Any] = {
        "dao": DAOS.get(SPACE_TO_DAO.get(sp.get("id"), ""), {}).get("name") or sp.get("name"),
        "space": sp.get("id"),
        "space_name": sp.get("name"),
        "id": p.get("id"),
        "title": p.get("title"),
        "state": st,
        "type": p.get("type"),
        "start": _iso(start),
        "end": _iso(end),
        "time_remaining": _human_dur(end - now) if st == "active" and end else None,
        "time_remaining_hours": _rnd((end - now) / 3600, 2) if st == "active" and end else None,
        "starts_in": _human_dur(start - now) if st == "pending" and start else None,
        "ended_ago": _human_dur(now - end) if st == "closed" and end else None,
        "votes": p.get("votes"),
        "quorum": quorum,
        "quorum_reached": (total >= quorum) if quorum else None,
        "scores_state": p.get("scores_state"),
        "scores_total": _rnd(total, 2),
        "results": res,
        "leading_choice": leader,
        "author": p.get("author"),
        "discussion": p.get("discussion") or None,
        "link": link,
    }
    if body_chars:
        body = re.sub(r"\s+", " ", re.sub(r"[#*_>\`|]+", " ", p.get("body") or "")).strip()
        out["body_excerpt"] = (body[:body_chars] + ("..." if len(body) > body_chars else "")) or None
    return out


def _hack_view(h: dict[str, Any]) -> dict[str, Any]:
    amt = _f(h.get("amount"))
    ret = _f(h.get("returnedFunds"))
    desc = re.sub(r"\s+", " ", h.get("description") or "").strip()
    return {
        "date": datetime.fromtimestamp(int(h["date"]), tz=timezone.utc).strftime("%Y-%m-%d") if h.get("date") else None,
        "name": h.get("name"),
        "amount_lost_usd": amt,
        "chains": h.get("chain") or [],
        "classification": h.get("classification"),
        "technique": h.get("technique"),
        "target_type": h.get("targetType"),
        "bridge_hack": bool(h.get("bridgeHack")),
        "returned_funds_usd": ret,
        "funds_returned": bool(ret) if ret is not None else False,
        "language": h.get("language"),
        "defillama_id": h.get("defillamaId"),
        "source": h.get("source") or None,
        "description": (desc[:400] + ("..." if len(desc) > 400 else "")) or None,
    }


def _breakdown(rows: list[dict[str, Any]], keyf: Callable[[dict[str, Any]], list[str]], top: int = 12) -> list[dict[str, Any]]:
    agg: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0, "amount": 0.0})
    for h in rows:
        for k in keyf(h):
            agg[k]["count"] += 1
            agg[k]["amount"] += _f(h.get("amount")) or 0.0
    out = [{"name": k, "count": int(v["count"]), "amount_lost_usd": _rnd(v["amount"])} for k, v in agg.items()]
    out.sort(key=lambda x: (-x["amount_lost_usd"], -x["count"]))
    return out[:top]


def _clamp_int(x: Any, default: int, lo: int, hi: int, name: str) -> int:
    if x is None:
        return default
    try:
        v = int(x)
    except (TypeError, ValueError):
        raise LookupError(f"{name} must be an integer")
    return max(lo, min(hi, v))


# ---------------------------------------------------------------- route 1: recent hacks

async def recent_hacks(days: int | None = None, chain: str | None = None, technique: str | None = None,
                       limit: int | None = None) -> dict[str, Any]:
    days = _clamp_int(days, 90, 1, 3650, "days")
    limit = _clamp_int(limit, 25, 1, 200, "limit")
    rows, hit = await hacks()
    now = _now()
    cutoff = now - days * 86400
    win = [h for h in rows if (_f(h.get("date")) or 0) >= cutoff]
    if chain:
        cl = chain.strip().lower()
        win = [h for h in win if any(cl == str(c).lower() for c in (h.get("chain") or []))]
    if technique:
        tl = technique.strip().lower()
        win = [h for h in win if tl in str(h.get("technique") or "").lower()
               or tl in str(h.get("classification") or "").lower()]
    win.sort(key=lambda h: (-(h.get("date") or 0), -(_f(h.get("amount")) or 0)))
    total = sum(_f(h.get("amount")) or 0 for h in win)
    returned = sum(_f(h.get("returnedFunds")) or 0 for h in win)
    by_amt = sorted(win, key=lambda h: -(_f(h.get("amount")) or 0))
    biggest = _hack_view(by_amt[0]) if by_amt else None
    bridge = [h for h in win if h.get("bridgeHack")]
    last7 = [h for h in win if (_f(h.get("date")) or 0) >= now - 7 * 86400]
    stats = {
        "incidents": len(win),
        "total_lost_usd": _rnd(total),
        "total_returned_usd": _rnd(returned),
        "incidents_with_unknown_amount": sum(1 for h in win if _f(h.get("amount")) is None),
        "median_loss_usd": None,
        "bridge_hacks": {"count": len(bridge), "amount_lost_usd": _rnd(sum(_f(h.get("amount")) or 0 for h in bridge))},
        "last_7_days": {"count": len(last7), "amount_lost_usd": _rnd(sum(_f(h.get("amount")) or 0 for h in last7))},
        "largest_incident": {k: biggest[k] for k in ("date", "name", "amount_lost_usd", "chains", "technique")} if biggest else None,
    }
    amts = sorted(_f(h.get("amount")) for h in win if _f(h.get("amount")) is not None)
    if amts:
        stats["median_loss_usd"] = _rnd(amts[len(amts) // 2])
    by_tech = _breakdown(win, lambda h: [h.get("technique") or "Unknown"])
    by_class = _breakdown(win, lambda h: [h.get("classification") or "Unknown"])
    by_chain = _breakdown(win, lambda h: [str(c) for c in (h.get("chain") or [])] or ["Unknown"])
    by_target = _breakdown(win, lambda h: [h.get("targetType") or "Unknown"], top=8)
    filt = "".join([f", chain={chain}" if chain else "", f", technique~{technique}" if technique else ""])
    summary = (f"{len(win)} hacks/exploits in the last {days} days{filt} with {_usd(total)} lost"
               + (f"; largest: {biggest['name']} ({biggest['date']}, {_usd(biggest['amount_lost_usd'])})" if biggest else "")
               + (f"; top technique by loss: {by_tech[0]['name']} ({_usd(by_tech[0]['amount_lost_usd'])})" if by_tech else "")
               + (f"; most-hit chain by loss: {by_chain[0]['name']} ({_usd(by_chain[0]['amount_lost_usd'])})" if by_chain else "")
               + f"; last 7 days: {len(last7)} incidents, {_usd(stats['last_7_days']['amount_lost_usd'])}.")
    return {
        "as_of": _now_iso(),
        "cached": hit,
        "source": HACKS_URL,
        "window": {"days": days, "from": _iso(cutoff), "to": _iso(now)},
        "filters": {"chain": chain, "technique": technique, "limit": limit},
        "stats": stats,
        "breakdown_by_technique": by_tech,
        "breakdown_by_classification": by_class,
        "breakdown_by_chain": by_chain,
        "breakdown_by_target_type": by_target,
        "returned": min(limit, len(win)),
        "hacks": [_hack_view(h) for h in win[:limit]],
        "summary": summary,
        "upstream_errors": [],
        "disclaimer": "Informational only; DefiLlama hack records may be revised. Not security or financial advice.",
    }


# ---------------------------------------------------------------- route 2: active DAO votes

VALID_STATES = ("active", "pending", "closed", "all")


async def active_dao_votes(space: str | None = None, dao: str | None = None, state: str | None = None,
                           limit: int | None = None) -> dict[str, Any]:
    limit = _clamp_int(limit, 25, 1, 100, "limit")
    st = (state or "active").strip().lower()
    if st not in VALID_STATES:
        raise LookupError(f"state must be one of {', '.join(VALID_STATES)}")
    sel = space or dao
    spaces = list(ALL_SPACES)
    unknown_space = None
    if sel:
        k = resolve_dao(sel)
        if k:
            spaces = [DAOS[k]["space"]]
        elif sel.strip().lower().endswith(".eth"):
            spaces = [sel.strip().lower()]
            unknown_space = spaces[0]
        else:
            raise LookupError(f"unknown dao/space '{sel}'; use one of {', '.join(DAOS)} or a Snapshot space id ending in .eth")
    data, errs, hit = await load_spaces(spaces)
    if not data:
        raise RuntimeError(f"Snapshot unavailable for all spaces: {errs}")
    now = _now()
    allp: list[dict[str, Any]] = []
    per_space: dict[str, Any] = {}
    for s in spaces:
        d = data.get(s)
        if d is None:
            per_space[s] = {"error": errs.get(s)}
            continue
        props = d["proposals"]
        counts = defaultdict(int)
        for p in props:
            counts[_state_of(p, now)] += 1
            allp.append(p)
        info = d.get("space") or {}
        per_space[s] = {"dao": DAOS.get(SPACE_TO_DAO.get(s, ""), {}).get("name") or info.get("name"),
                        "space_name": info.get("name"), "followers": info.get("followersCount"),
                        "proposals_total": info.get("proposalsCount"),
                        "active": counts["active"], "pending": counts["pending"],
                        "recent_closed_loaded": counts["closed"], "space_found": bool(info)}
    if unknown_space and not (data.get(unknown_space) or {}).get("space"):
        raise LookupError(f"Snapshot space '{unknown_space}' not found")

    def stt(p: dict[str, Any]) -> str:
        return _state_of(p, now)

    active = sorted([p for p in allp if stt(p) == "active"], key=lambda p: p.get("end") or 0)
    pending = sorted([p for p in allp if stt(p) == "pending"], key=lambda p: p.get("start") or 0)
    closed = sorted([p for p in allp if stt(p) == "closed"], key=lambda p: -(p.get("end") or 0))
    if st == "active":
        chosen = active
    elif st == "pending":
        chosen = pending
    elif st == "closed":
        chosen = closed
    else:
        chosen = active + pending + closed
    out = [_proposal_view(p, now, body_chars=280) for p in chosen[:limit]]
    fallback = None
    if st in ("active", "pending") and len(out) < min(limit, 5):
        fallback = [_proposal_view(p, now, body_chars=280) for p in closed[: max(0, min(limit, 10) - len(out))]]
    names = ", ".join(DAOS[SPACE_TO_DAO[s]]["name"] if s in SPACE_TO_DAO else s for s in spaces)
    if st == "active":
        summary = f"{len(active)} active Snapshot proposal(s) across {names}"
        if active:
            nxt = active[0]
            summary += (f"; next to close: \"{(nxt.get('title') or '')[:90]}\" ({(nxt.get('space') or {}).get('id')}, "
                        f"{_human_dur((nxt.get('end') or now) - now)} left, {nxt.get('votes')} votes)")
        if pending:
            summary += f"; {len(pending)} pending"
        if fallback:
            summary += f". Showing {len(fallback)} most recently closed proposal(s) for context"
        summary += "."
    else:
        summary = f"{len(chosen)} {st} Snapshot proposal(s) across {names}; {len(active)} currently active."
    return {
        "as_of": _now_iso(),
        "cached": hit,
        "source": SNAPSHOT_URL,
        "filters": {"space": space, "dao": dao, "state": st, "limit": limit},
        "spaces": per_space,
        "counts": {"active": len(active), "pending": len(pending), "recent_closed_loaded": len(closed)},
        "returned": len(out),
        "proposals": out,
        "recent_closed_fallback": fallback,
        "summary": summary,
        "upstream_errors": [{"source": f"snapshot:{s}", "error": e} for s, e in errs.items()],
        "disclaimer": "Informational only; Snapshot off-chain votes are non-binding signalling unless a DAO specifies otherwise.",
    }


# ---------------------------------------------------------------- route 3: protocol risk brief

def _match_protocol_hacks(rows: list[dict[str, Any]], protocol: str, dao_key: str | None) -> tuple[list[dict[str, Any]], str]:
    pl = protocol.strip().lower()
    if dao_key:
        terms = DAOS[dao_key]["hack_terms"]
        chains = DAOS[dao_key]["chains"]
        if chains:
            m = [h for h in rows if any(t in str(h.get("name") or "").lower() for t in terms)
                 or any(str(c).lower() in chains for c in (h.get("chain") or []))]
            return m, f"name contains {terms} or chain in {chains}"
        m = [h for h in rows if any(re.search(r"\b" + re.escape(t.strip()) + r"\b", str(h.get("name") or "").lower())
                                   for t in terms)]
        return m, f"name matches {terms}"
    m = [h for h in rows if pl in str(h.get("name") or "").lower()
         or any(pl == str(c).lower() for c in (h.get("chain") or []))]
    return m, f"name contains '{pl}' or chain == '{pl}'"


async def protocol_risk_brief(protocol: str | None = None) -> dict[str, Any]:
    proto = (protocol or "").strip() or None
    dao_key = resolve_dao(proto) if proto else None
    (hres, herr), (sres) = await asyncio.gather(_safe(hacks()), load_spaces(
        [DAOS[dao_key]["space"]] if dao_key else (list(ALL_SPACES) if not proto else [])))
    sdata, serrs, shit = sres
    errors: list[dict[str, str]] = []
    if herr:
        errors.append({"source": "defillama_hacks", "error": herr})
    for s, e in serrs.items():
        errors.append({"source": f"snapshot:{s}", "error": e})
    if herr and not sdata:
        raise RuntimeError(f"all upstreams failed: {errors}")
    now = _now()
    rows = hres[0] if hres else []
    hcached = hres[1] if hres else False

    # --- hack exposure
    exposure: dict[str, Any] = {}
    matched: list[dict[str, Any]] = []
    if rows:
        if proto:
            matched, rule = _match_protocol_hacks(rows, proto, dao_key)
        else:
            matched, rule = list(rows), "all recorded hacks (market-wide)"
        matched.sort(key=lambda h: -(h.get("date") or 0))
        w90 = [h for h in matched if (h.get("date") or 0) >= now - 90 * 86400]
        w365 = [h for h in matched if (h.get("date") or 0) >= now - 365 * 86400]
        exposure = {
            "match_rule": rule,
            "incidents_all_time": len(matched),
            "amount_lost_all_time_usd": _rnd(sum(_f(h.get("amount")) or 0 for h in matched)),
            "incidents_365d": len(w365),
            "amount_lost_365d_usd": _rnd(sum(_f(h.get("amount")) or 0 for h in w365)),
            "incidents_90d": len(w90),
            "amount_lost_90d_usd": _rnd(sum(_f(h.get("amount")) or 0 for h in w90)),
            "returned_funds_usd": _rnd(sum(_f(h.get("returnedFunds")) or 0 for h in matched)),
            "bridge_incidents": sum(1 for h in matched if h.get("bridgeHack")),
            "last_incident": _hack_view(matched[0]) if matched else None,
            "largest_incident": _hack_view(max(matched, key=lambda h: _f(h.get("amount")) or 0)) if matched else None,
            "techniques": _breakdown(matched, lambda h: [h.get("technique") or "Unknown"], top=6),
            "classifications": _breakdown(matched, lambda h: [h.get("classification") or "Unknown"], top=6),
            "recent_incidents": [_hack_view(h) for h in matched[:8]],
        }
        if not proto:
            exposure["match_rule"] = rule
            exposure["top_targets_365d_by_loss"] = _breakdown(w365, lambda h: [h.get("name") or "?"], top=8)
            exposure["chains_90d"] = _breakdown(w90, lambda h: [str(c) for c in (h.get("chain") or [])] or ["Unknown"], top=8)
            exposure.pop("recent_incidents", None)
            exposure["recent_incidents"] = [_hack_view(h) for h in matched[:8]]

    # market context (always useful)
    market: dict[str, Any] = {}
    if rows:
        m90 = [h for h in rows if (h.get("date") or 0) >= now - 90 * 86400]
        m365 = [h for h in rows if (h.get("date") or 0) >= now - 365 * 86400]
        market = {"defi_incidents_90d": len(m90), "defi_amount_lost_90d_usd": _rnd(sum(_f(h.get("amount")) or 0 for h in m90)),
                  "defi_incidents_365d": len(m365), "defi_amount_lost_365d_usd": _rnd(sum(_f(h.get("amount")) or 0 for h in m365)),
                  "top_techniques_90d": _breakdown(m90, lambda h: [h.get("technique") or "Unknown"], top=5)}

    # --- governance
    gov: dict[str, Any] = {}
    gov_props: list[dict[str, Any]] = []
    if sdata:
        allp = [p for d in sdata.values() for p in d["proposals"]]
        active = sorted([p for p in allp if _state_of(p, now) == "active"], key=lambda p: p.get("end") or 0)
        pending = [p for p in allp if _state_of(p, now) == "pending"]
        closed = sorted([p for p in allp if _state_of(p, now) == "closed"], key=lambda p: -(p.get("end") or 0))
        gov_props = active
        gov = {
            "spaces": {s: {"dao": DAOS.get(SPACE_TO_DAO.get(s, ""), {}).get("name"),
                           "followers": (d.get("space") or {}).get("followersCount"),
                           "proposals_total": (d.get("space") or {}).get("proposalsCount")} for s, d in sdata.items()},
            "active_count": len(active),
            "pending_count": len(pending),
            "closed_last_30d": sum(1 for p in closed if (p.get("end") or 0) >= now - 30 * 86400),
            "active_proposals": [_proposal_view(p, now, body_chars=300) for p in active[:10]],
            "pending_proposals": [_proposal_view(p, now) for p in pending[:5]],
            "recent_closed_proposals": [_proposal_view(p, now, body_chars=200) for p in closed[:6]],
        }
        if closed:
            gov["avg_votes_recent_closed"] = _rnd(sum((p.get("votes") or 0) for p in closed[:20]) / min(20, len(closed)), 1)
    elif proto and not dao_key:
        gov = {"note": f"'{proto}' is not one of the tracked Snapshot DAOs ({', '.join(DAOS)}); governance section covers none.",
               "tracked_daos": {k: v["space"] for k, v in DAOS.items()}}

    # --- risk scoring (heuristic, transparent)
    score = 0.0
    factors: list[str] = []
    if exposure:
        n365, l365 = exposure["incidents_365d"], exposure["amount_lost_365d_usd"] or 0
        n90 = exposure["incidents_90d"]
        if not proto:
            # market-wide: scale by 90d losses and incident rate
            l90 = exposure["amount_lost_90d_usd"] or 0
            score += min(50, 10 * math.log10(1 + l90 / 1e6) * 2) if l90 else 0
            score += min(25, n90 / 4)
            factors.append(f"Market-wide: {n90} incidents / {_usd(l90)} lost in 90d; {n365} / {_usd(l365)} in 365d")
        else:
            if n90:
                score += 45
                factors.append(f"{n90} incident(s) in last 90d ({_usd(exposure['amount_lost_90d_usd'])})")
            elif n365:
                score += 30
                factors.append(f"{n365} incident(s) in last 365d ({_usd(l365)})")
            elif exposure["incidents_all_time"]:
                score += 12
                factors.append(f"{exposure['incidents_all_time']} historical incident(s), none in last 365d")
            else:
                factors.append("No matching DefiLlama hack records")
            if exposure["incidents_all_time"] >= 3:
                score += 10
                factors.append(f"Repeat incidents: {exposure['incidents_all_time']} all-time")
            if l365 >= 10e6:
                score += 10
                factors.append(f"Large 365d losses: {_usd(l365)}")
    if gov and gov.get("active_count"):
        score += min(10, 3 * gov["active_count"])
        factors.append(f"{gov['active_count']} active governance proposal(s) - watch for parameter/risk changes")
    score = round(min(100.0, score), 1)
    level = "low" if score < 25 else ("moderate" if score < 55 else "high")

    label = (DAOS[dao_key]["name"] if dao_key else proto) if proto else "DeFi market-wide"
    parts = [f"{label} risk brief: heuristic risk score {score}/100 ({level})."]
    if exposure:
        parts.append(f"DefiLlama: {exposure['incidents_all_time']} matched incident(s) all-time "
                     f"({_usd(exposure['amount_lost_all_time_usd'])}), {exposure['incidents_365d']} in 365d, "
                     f"{exposure['incidents_90d']} in 90d.")
        li = exposure.get("last_incident")
        if li:
            parts.append(f"Last incident: {li['name']} on {li['date']} ({_usd(li['amount_lost_usd'])}, "
                         f"{li['technique'] or li['classification'] or 'unknown technique'}).")
    if gov and "active_count" in gov:
        parts.append(f"Snapshot governance: {gov['active_count']} active, {gov['pending_count']} pending, "
                     f"{gov['closed_last_30d']} closed in last 30d.")
        for p in gov["active_proposals"][:3]:
            parts.append(f"Active: [{p['dao']}] {p['title']} - {p['time_remaining']} left, {p['votes']} votes, "
                         f"leading: {p['leading_choice']}.")
        if not gov["active_count"] and gov["recent_closed_proposals"]:
            rc = gov["recent_closed_proposals"][0]
            parts.append(f"Latest closed: [{rc['dao']}] {rc['title']} ({rc['ended_ago']} ago, leading: {rc['leading_choice']}).")
    brief = " ".join(parts)
    return {
        "as_of": _now_iso(),
        "cached": bool(hcached and (shit if sdata else True)),
        "protocol": proto,
        "scope": "protocol" if proto else "market_wide",
        "label": label,
        "matched_dao": ({"dao": DAOS[dao_key]["name"], "snapshot_space": DAOS[dao_key]["space"]} if dao_key else None),
        "risk": {"risk_score": score, "level": level, "factors": factors,
                 "method": "Heuristic 0-100 from recency/size/repeat of matched DefiLlama incidents plus active governance load; not an audit."},
        "hack_exposure": exposure or None,
        "market_context": market or None,
        "governance": gov or None,
        "agent_brief": brief,
        "sources": {"hacks": HACKS_URL, "snapshot": SNAPSHOT_URL},
        "upstream_errors": errors,
        "disclaimer": "Informational only; not security, legal or financial advice.",
    }
