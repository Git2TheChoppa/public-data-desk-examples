"""Live data layer: DeFi protocol fees & revenue, DEX volume leaders, fee-efficiency screen (DefiLlama public APIs).

Sources (public, unauthenticated):
  Fees:           https://api.llama.fi/overview/fees?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true
  Revenue:        same + &dataType=dailyRevenue
  DEX volume:     https://api.llama.fi/overview/dexs?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true
  Protocols/TVL:  https://api.llama.fi/protocols   (tvl, mcap, parentProtocol)
  Chain variants: https://api.llama.fi/overview/{fees|dexs}/{chain}?...

Upstream payloads are slimmed to the fields used (per-protocol token breakdowns are dropped, except the DEX
24h chain breakdown which is aggregated into per-chain totals) and cached in memory for TTL seconds (default 120).
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from urllib.parse import quote

import httpx

TTL = 120.0
UA = {"User-Agent": "defi-fees-dex-intel/1.0 (+x402)", "Accept": "application/json"}

EXCL = "excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true"
FEES_URL = "https://api.llama.fi/overview/fees?" + EXCL
REVENUE_URL = FEES_URL + "&dataType=dailyRevenue"
DEXS_URL = "https://api.llama.fi/overview/dexs?" + EXCL
PROTOCOLS_URL = "https://api.llama.fi/protocols"
PARENTS_URL = "https://api.llama.fi/lite/protocols2"   # parentProtocols[].mcap (parent-level token market cap)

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


def _ratio(a: float | None, b: float | None, n: int = 4) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return round(a / b, n)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=45, headers=UA, follow_redirects=True)


async def _get_json(c: httpx.AsyncClient, url: str) -> Any:
    r = await c.get(url)
    if r.status_code in (400, 404):
        raise LookupError(f"not found upstream: {url}")
    r.raise_for_status()
    ct = r.headers.get("content-type", "")
    if "json" not in ct and not r.text.lstrip().startswith(("{", "[")):
        raise ValueError(f"non-JSON response from {url} ({ct})")
    return r.json()


_PKEEP = ("defillamaId", "name", "displayName", "slug", "category", "chains", "protocolType", "parentProtocol",
          "total24h", "total7d", "total30d", "total1y", "total14dto7d", "total60dto30d",
          "change_1d", "change_7d", "change_1m", "change_7dover7d", "change_30dover30d")
_TKEEP = ("chain", "allChains", "total24h", "total7d", "total30d", "total1y", "change_1d", "change_7d", "change_1m",
          "change_7dover7d", "change_30dover30d")
_KKEEP = ("id", "name", "slug", "category", "tvl", "mcap", "symbol", "parentProtocol", "chains", "gecko_id",
          "change_1d", "change_7d")


def _norm_chain(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


_CHAIN_KEY_NAMES = {"hyperliquid": "Hyperliquid L1", "off_chain": "Off-chain", "robinhood": "Robinhood Chain",
                   "xdai": "Gnosis", "avax": "Avalanche", "era": "zkSync Era", "optimism": "OP Mainnet"}
_CHAIN_ALIASES = {"eth": "Ethereum", "mainnet": "Ethereum", "bnb": "BSC", "binance": "BSC", "arb": "Arbitrum",
                  "op": "OP Mainnet", "optimism": "OP Mainnet", "avax": "Avalanche", "matic": "Polygon",
                  "hyperliquid": "Hyperliquid L1", "sol": "Solana"}


def _resolve_chain(chain: str | None, all_chains: list[str]) -> str | None:
    if not chain:
        return None
    want = _norm_chain(chain)
    idx = {_norm_chain(c): c for c in all_chains}
    if want in idx:
        return idx[want]
    alias = _CHAIN_ALIASES.get(chain.strip().lower())
    if alias and _norm_chain(alias) in idx:
        return idx[_norm_chain(alias)]
    raise LookupError(f"unknown chain '{chain}'. Examples: {', '.join(all_chains[:25])}")


def _slim_overview(d: dict[str, Any], chain_totals: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {k: d.get(k) for k in _TKEEP}
    protos = []
    ct: dict[str, float] = {}
    for p in d.get("protocols") or []:
        q = {k: p.get(k) for k in _PKEEP}
        if chain_totals:
            bd = p.get("breakdown24h") or {}
            if isinstance(bd, dict):
                pc: dict[str, float] = {}
                for ch, versions in bd.items():
                    v = sum(_f(x) or 0 for x in versions.values()) if isinstance(versions, dict) else (_f(versions) or 0)
                    if v:
                        pc[ch] = v
                if pc:
                    q["_chains24h"] = pc
        protos.append(q)
    out["protocols"] = protos
    return out


async def _load_overview(kind: str, chain: str | None = None) -> dict[str, Any]:
    base = {"fees": FEES_URL, "revenue": REVENUE_URL, "dexs": DEXS_URL}[kind]
    url = base
    if chain:
        seg = "fees" if kind in ("fees", "revenue") else "dexs"
        url = f"https://api.llama.fi/overview/{seg}/{quote(chain)}?{EXCL}" + ("&dataType=dailyRevenue" if kind == "revenue" else "")
    async with _client() as c:
        d = await _get_json(c, url)
    if not isinstance(d, dict) or "protocols" not in d:
        raise LookupError(f"unknown chain '{chain}'" if chain else "unexpected upstream payload")
    slim = _slim_overview(d, chain_totals=(kind == "dexs" and not chain))
    slim["_url"] = url
    return slim


async def overview(kind: str, chain: str | None = None) -> tuple[dict[str, Any], bool]:
    key = f"{kind}:{chain or ''}"
    return await cached(key, lambda: _load_overview(kind, chain))


async def global_chains(kind: str) -> list[str]:
    d, _ = await overview(kind)
    return list(d.get("allChains") or [])


async def parent_mcaps() -> tuple[dict[str, dict[str, Any]], bool]:
    """parent id -> {name, mcap, symbol}. Optional: on failure returns {} (falls back to child mcaps)."""
    async def load() -> dict[str, dict[str, Any]]:
        try:
            async with _client() as c:
                d = await _get_json(c, PARENTS_URL)
            return {str(p.get("id")): {"name": p.get("name"), "mcap": _f(p.get("mcap")), "symbol": p.get("symbol")}
                    for p in (d.get("parentProtocols") or []) if p.get("id")}
        except Exception:  # noqa: BLE001
            return {}
    return await cached("parents", load)


async def protocols_tvl() -> tuple[list[dict[str, Any]], bool]:
    async def load() -> list[dict[str, Any]]:
        async with _client() as c:
            d = await _get_json(c, PROTOCOLS_URL)
        return [{k: p.get(k) for k in _KKEEP} for p in d]
    return await cached("protocols", load)


# ------------------------------------------------------------------ helpers
def _momentum(p: dict[str, Any]) -> dict[str, Any]:
    v24, v7, v30 = _f(p.get("total24h")), _f(p.get("total7d")), _f(p.get("total30d"))
    d7 = v7 / 7 if v7 else None
    d30 = v30 / 30 if v30 else None
    r1 = v24 / d7 if v24 is not None and d7 else None
    r7 = d7 / d30 if d7 and d30 else None
    if r1 is None and r7 is None:
        label = "unknown"
    else:
        score = ((r1 or 1) - 1) + ((r7 or 1) - 1)
        label = "accelerating" if score > 0.15 else "decelerating" if score < -0.15 else "steady"
    return {"v24h_vs_7d_daily_avg": _rnd(r1, 3), "daily_avg_7d_vs_30d": _rnd(r7, 3), "label": label}


def _name(p: dict[str, Any]) -> str:
    return p.get("displayName") or p.get("name") or ""


def _index(d: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(p.get("defillamaId")): p for p in d.get("protocols") or []}


def _totals(d: dict[str, Any]) -> dict[str, Any]:
    return {
        "total_24h_usd": _rnd(_f(d.get("total24h"))),
        "total_7d_usd": _rnd(_f(d.get("total7d"))),
        "total_30d_usd": _rnd(_f(d.get("total30d"))),
        "total_1y_usd": _rnd(_f(d.get("total1y"))),
        "change_1d_pct": _rnd(_f(d.get("change_1d"))),
        "change_7d_pct": _rnd(_f(d.get("change_7d"))),
        "change_1m_pct": _rnd(_f(d.get("change_1m"))),
    }


def _match_category(cat: str | None, want: str | None) -> bool:
    if not want:
        return True
    return _norm_chain(cat or "") == _norm_chain(want)


# ================================================================ protocol revenue
async def protocol_revenue(chain: str | None = None, category: str | None = None, limit: int = 30) -> dict[str, Any]:
    resolved = _resolve_chain(chain, await global_chains("fees")) if chain else None
    (fees, hf), (rev, hr) = await asyncio.gather(overview("fees", resolved), overview("revenue", resolved))
    ridx = _index(rev)
    rows = []
    cats: dict[str, float] = {}
    for p in fees.get("protocols") or []:
        if not _match_category(p.get("category"), category):
            continue
        rp = ridx.get(str(p.get("defillamaId"))) or {}
        f24, f7, f30 = _f(p.get("total24h")), _f(p.get("total7d")), _f(p.get("total30d"))
        r24, r7, r30 = _f(rp.get("total24h")), _f(rp.get("total7d")), _f(rp.get("total30d"))
        if not any(v for v in (f24, f7, f30, r24, r7, r30)):
            continue
        cats[p.get("category") or "Unknown"] = cats.get(p.get("category") or "Unknown", 0) + (f24 or 0)
        rows.append({
            "name": _name(p),
            "slug": p.get("slug"),
            "defillama_id": p.get("defillamaId"),
            "parent": (p.get("parentProtocol") or "").replace("parent#", "") or None,
            "category": p.get("category"),
            "protocol_type": p.get("protocolType"),
            "chains": p.get("chains") or [],
            "fees_usd": {"24h": _rnd(f24), "7d": _rnd(f7), "30d": _rnd(f30), "1y": _rnd(_f(p.get("total1y")))},
            "revenue_usd": {"24h": _rnd(r24), "7d": _rnd(r7), "30d": _rnd(r30), "1y": _rnd(_f(rp.get("total1y")))},
            "revenue_to_fee_take_rate": {"24h": _ratio(r24, f24), "7d": _ratio(r7, f7), "30d": _ratio(r30, f30)},
            "fees_change_pct": {"1d": _rnd(_f(p.get("change_1d"))), "7d": _rnd(_f(p.get("change_7d"))),
                                "1m": _rnd(_f(p.get("change_1m"))), "7d_vs_prior_7d": _rnd(_f(p.get("change_7dover7d")))},
            "revenue_change_pct": {"1d": _rnd(_f(rp.get("change_1d"))), "7d": _rnd(_f(rp.get("change_7d"))),
                                   "1m": _rnd(_f(rp.get("change_1m"))), "7d_vs_prior_7d": _rnd(_f(rp.get("change_7dover7d")))},
            "momentum_7d": _momentum(rp if rp else p),
            "fees_momentum_7d": _momentum(p),
            "annualized_revenue_30d_usd": _rnd(r30 * 365 / 30) if r30 else None,
            "annualized_fees_30d_usd": _rnd(f30 * 365 / 30) if f30 else None,
        })
    if category and not rows:
        known = sorted({p.get("category") for p in fees.get("protocols") or [] if p.get("category")})
        raise LookupError(f"unknown or empty category '{category}'. Known: {', '.join(known)}")
    rows.sort(key=lambda r: (-(r["revenue_usd"]["24h"] or 0), -(r["fees_usd"]["24h"] or 0)))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    tf, tr = _totals(fees), _totals(rev)
    cat_rows = sorted(({"category": k, "fees_24h_usd": round(v, 2)} for k, v in cats.items()), key=lambda x: -x["fees_24h_usd"])
    tot_cat = sum(x["fees_24h_usd"] for x in cat_rows) or 0
    for x in cat_rows:
        x["share_pct"] = round(x["fees_24h_usd"] / tot_cat * 100, 2) if tot_cat else None
    return {
        "generated_at": _now_iso(),
        "filters": {"chain": resolved, "category": category, "limit": limit},
        "summary": {
            "protocols_matched": len(rows),
            "fees": tf,
            "revenue": tr,
            "revenue_to_fee_take_rate": {"24h": _ratio(tr["total_24h_usd"], tf["total_24h_usd"]),
                                         "7d": _ratio(tr["total_7d_usd"], tf["total_7d_usd"]),
                                         "30d": _ratio(tr["total_30d_usd"], tf["total_30d_usd"])},
            "top_categories_by_fees_24h": cat_rows[:10],
            "top_by_fees_24h": [{"name": r["name"], "fees_24h_usd": r["fees_usd"]["24h"]}
                                for r in sorted(rows, key=lambda r: -(r["fees_usd"]["24h"] or 0))[:10]],
        },
        "protocols": rows[:limit],
        "ranking": "protocols sorted by 24h protocol revenue (desc), tie-break 24h fees",
        "methodology": {
            "fees": "DefiLlama 'fees': total value paid by users (incl. amounts passed to LPs/suppliers).",
            "revenue": "DefiLlama 'revenue' (dataType=dailyRevenue): portion kept by the protocol and/or token holders.",
            "revenue_to_fee_take_rate": "revenue / fees for the same window (null when fees are 0 or revenue unreported).",
            "momentum_7d": "v24h_vs_7d_daily_avg = 24h / (7d/7); daily_avg_7d_vs_30d = (7d/7)/(30d/30); label accelerating/steady/decelerating when the sum of deviations exceeds +/-0.15. momentum_7d uses revenue, fees_momentum_7d uses fees.",
            "annualized": "30d value * 365/30.",
            "chain_filter": "when chain is set, figures are that chain's share from DefiLlama's per-chain overview.",
        },
        "source": {"fees": fees.get("_url"), "revenue": rev.get("_url")},
        "cache_hit": hf and hr,
    }


# ================================================================ dex volume leaders
async def dex_volume_leaders(chain: str | None = None, limit: int = 30) -> dict[str, Any]:
    resolved = _resolve_chain(chain, await global_chains("dexs")) if chain else None
    (d, hit), (parents, _) = await asyncio.gather(overview("dexs", resolved), parent_mcaps())
    protos = d.get("protocols") or []
    total24 = _f(d.get("total24h")) or 0
    total7 = _f(d.get("total7d")) or 0
    rows = []
    for p in protos:
        v24, v7, v30 = _f(p.get("total24h")), _f(p.get("total7d")), _f(p.get("total30d"))
        if not any(v for v in (v24, v7, v30)):
            continue
        rows.append({
            "name": _name(p),
            "slug": p.get("slug"),
            "defillama_id": p.get("defillamaId"),
            "parent": ((parents.get(p.get("parentProtocol")) or {}).get("name") or (p.get("parentProtocol") or "").replace("parent#", "")) or None,
            "category": p.get("category"),
            "chains": p.get("chains") or [],
            "volume_usd": {"24h": _rnd(v24), "7d": _rnd(v7), "30d": _rnd(v30), "1y": _rnd(_f(p.get("total1y")))},
            "market_share_pct": {"24h": round(v24 / total24 * 100, 3) if v24 and total24 else None,
                                 "7d": round(v7 / total7 * 100, 3) if v7 and total7 else None},
            "change_pct": {"1d": _rnd(_f(p.get("change_1d"))), "7d": _rnd(_f(p.get("change_7d"))),
                           "1m": _rnd(_f(p.get("change_1m"))), "7d_vs_prior_7d": _rnd(_f(p.get("change_7dover7d")))},
            "momentum": _momentum(p),
        })
    rows.sort(key=lambda r: (-(r["volume_usd"]["24h"] or 0), -(r["volume_usd"]["7d"] or 0)))
    for i, r in enumerate(rows, 1):
        r["rank"] = i

    # top chains by 24h DEX volume (aggregated from per-protocol 24h chain breakdowns)
    top_chains: list[dict[str, Any]] = []
    if not resolved:
        ct: dict[str, float] = {}
        for p in protos:
            for ch, v in (p.get("_chains24h") or {}).items():
                ct[ch] = ct.get(ch, 0) + v
        names = {_norm_chain(c): c for c in d.get("allChains") or []}
        s = sum(ct.values()) or 0
        for ch, v in sorted(ct.items(), key=lambda x: -x[1])[:15]:
            label = names.get(_norm_chain(ch)) or _CHAIN_KEY_NAMES.get(ch.lower()) or (ch if ch[:1].isupper() else ch.replace("_", " ").title())
            top_chains.append({"chain": label, "volume_24h_usd": round(v, 2),
                               "share_pct": round(v / s * 100, 2) if s else None})
        for i, x in enumerate(top_chains, 1):
            x["rank"] = i

    # parent-level aggregation (Uniswap V2+V3+V4 -> uniswap)
    groups: dict[str, dict[str, Any]] = {}
    for r in rows:
        g = r["parent"] or r["name"]
        e = groups.setdefault(g, {"name": g, "volume_24h_usd": 0.0, "volume_7d_usd": 0.0, "volume_30d_usd": 0.0, "versions": []})
        e["volume_24h_usd"] += r["volume_usd"]["24h"] or 0
        e["volume_7d_usd"] += r["volume_usd"]["7d"] or 0
        e["volume_30d_usd"] += r["volume_usd"]["30d"] or 0
        e["versions"].append(r["name"])
    grp = sorted(groups.values(), key=lambda x: -x["volume_24h_usd"])[:limit]
    for i, x in enumerate(grp, 1):
        x["rank"] = i
        for k in ("volume_24h_usd", "volume_7d_usd", "volume_30d_usd"):
            x[k] = round(x[k], 2)
        x["market_share_24h_pct"] = round(x["volume_24h_usd"] / total24 * 100, 3) if total24 else None

    gainers = sorted((r for r in rows if (r["volume_usd"]["24h"] or 0) >= 1_000_000 and r["change_pct"]["1d"] is not None),
                     key=lambda r: -r["change_pct"]["1d"])[:5]
    return {
        "generated_at": _now_iso(),
        "filters": {"chain": resolved, "limit": limit},
        "summary": {**_totals(d), "dexs_tracked": len(protos), "dexs_with_volume": len(rows)},
        "dexs": rows[:limit],
        "by_parent_protocol": grp,
        "top_chains_by_volume_24h": top_chains,
        "top_gainers_1d_min_1m_volume": [{"name": r["name"], "volume_24h_usd": r["volume_usd"]["24h"], "change_1d_pct": r["change_pct"]["1d"]} for r in gainers],
        "ranking": "DEX versions sorted by 24h spot volume (desc); by_parent_protocol aggregates versions under the same parent.",
        "methodology": {
            "market_share_pct": "protocol volume / DefiLlama total DEX volume for the same window and chain scope.",
            "change_pct": "DefiLlama change_1d (24h vs prior 24h), change_7d (24h vs 7 days ago), change_1m, change_7dover7d.",
            "top_chains_by_volume_24h": "sum of per-protocol 24h chain breakdowns; only on the global (no chain filter) view.",
            "note": "DefiLlama's DEX overview also lists some prediction markets / launchpads that report spot-like volume.",
        },
        "source": {"dex_volume": d.get("_url")},
        "cache_hit": hit,
    }


# ================================================================ fee efficiency screen
async def fee_efficiency_screen(min_tvl_usd: float = 10_000_000, limit: int = 30) -> dict[str, Any]:
    (fees, h1), (rev, h2), (dexs, h3), (prots, h4), (parents, h5) = await asyncio.gather(
        overview("fees"), overview("revenue"), overview("dexs"), protocols_tvl(), parent_mcaps())
    fidx, ridx, didx = _index(fees), _index(rev), _index(dexs)
    pidx = {str(p.get("id")): p for p in prots}

    # parent-level token mcap: DefiLlama attaches a parent's mcap to one of its children.
    parent_mcap: dict[str, float] = {}
    parent_tvl: dict[str, float] = {}
    for p in prots:
        par = p.get("parentProtocol")
        m = _f(p.get("mcap"))
        if par and m and m > 0:
            parent_mcap[par] = max(parent_mcap.get(par, 0), m)
    for par, info in parents.items():
        if info.get("mcap") and info["mcap"] > 0:
            parent_mcap[par] = info["mcap"]
        if par:
            t = _f(p.get("tvl"))
            if t and t > 0 and p.get("category") not in ("CEX",):
                parent_tvl[par] = parent_tvl.get(par, 0) + t

    rows = []
    for pid, fp in fidx.items():
        kp = pidx.get(pid)
        if not kp:
            continue
        tvl = _f(kp.get("tvl"))
        if tvl is None or tvl < min_tvl_usd:
            continue
        rp, dp = ridx.get(pid) or {}, didx.get(pid) or {}
        f24, f7, f30 = _f(fp.get("total24h")), _f(fp.get("total7d")), _f(fp.get("total30d"))
        r30 = _f(rp.get("total30d"))
        r24 = _f(rp.get("total24h"))
        if not f30 and not f24:
            continue
        ann_f = f30 * 365 / 30 if f30 else (f24 or 0) * 365
        ann_r = r30 * 365 / 30 if r30 else ((r24 or 0) * 365 if r24 else None)
        par = kp.get("parentProtocol") or fp.get("parentProtocol")
        mcap = _f(kp.get("mcap"))
        mcap_scope = "protocol" if mcap else None
        if not mcap and par and par in parent_mcap:
            mcap, mcap_scope = parent_mcap[par], "parent"
        # parent-level annualized fees for parent-scoped mcap (avoid comparing parent mcap to one child)
        pf = ps = None
        if mcap:
            if mcap_scope == "parent":
                sib_f = sum((_f(x.get("total30d")) or 0) for x in fees["protocols"] if x.get("parentProtocol") == par)
                sib_r = sum((_f(x.get("total30d")) or 0) for x in rev["protocols"] if x.get("parentProtocol") == par)
                pf = _ratio(mcap, sib_f * 365 / 30, 2)
                ps = _ratio(mcap, sib_r * 365 / 30, 2)
            else:
                pf = _ratio(mcap, ann_f, 2)
                ps = _ratio(mcap, ann_r, 2)
        dvol30 = _f(dp.get("total30d"))
        rows.append({
            "name": _name(fp) or kp.get("name"),
            "slug": fp.get("slug") or kp.get("slug"),
            "defillama_id": pid,
            "parent": ((parents.get(par) or {}).get("name") if par else None) or ((par or "").replace("parent#", "") or None),
            "category": fp.get("category") or kp.get("category"),
            "token_symbol": (kp.get("symbol") if kp.get("symbol") not in (None, "-") else None) or ((parents.get(par) or {}).get("symbol") if par else None),
            "chains": fp.get("chains") or kp.get("chains") or [],
            "tvl_usd": _rnd(tvl),
            "tvl_change_pct": {"1d": _rnd(_f(kp.get("change_1d"))), "7d": _rnd(_f(kp.get("change_7d")))},
            "fees_usd": {"24h": _rnd(f24), "7d": _rnd(f7), "30d": _rnd(f30)},
            "revenue_usd": {"24h": _rnd(r24), "7d": _rnd(_f(rp.get("total7d"))), "30d": _rnd(r30)},
            "annualized_fees_usd": _rnd(ann_f),
            "annualized_revenue_usd": _rnd(ann_r),
            "fees_to_tvl_yield_pct": _rnd(ann_f / tvl * 100, 3) if tvl > 0 else None,
            "revenue_to_tvl_yield_pct": _rnd(ann_r / tvl * 100, 3) if ann_r is not None and tvl > 0 else None,
            "revenue_to_fee_take_rate_30d": _ratio(r30, f30),
            "mcap_usd": _rnd(mcap),
            "mcap_scope": mcap_scope,
            "pf_ratio": pf,
            "ps_ratio": ps,
            "dex_volume_usd": {"24h": _rnd(_f(dp.get("total24h"))), "30d": _rnd(dvol30)} if dp else None,
            "fees_change_pct": {"1d": _rnd(_f(fp.get("change_1d"))), "7d": _rnd(_f(fp.get("change_7d"))),
                                "7d_vs_prior_7d": _rnd(_f(fp.get("change_7dover7d")))},
            "momentum_7d": _momentum(fp),
        })
    rows.sort(key=lambda r: -(r["fees_to_tvl_yield_pct"] or 0))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    by_rev_yield = sorted((r for r in rows if r["revenue_to_tvl_yield_pct"] is not None), key=lambda r: -r["revenue_to_tvl_yield_pct"])
    cheapest_pf = sorted((r for r in rows if r["pf_ratio"] is not None and r["pf_ratio"] > 0), key=lambda r: r["pf_ratio"])
    cheapest_ps = sorted((r for r in rows if r["ps_ratio"] is not None and r["ps_ratio"] > 0), key=lambda r: r["ps_ratio"])
    accel = [r for r in rows if r["momentum_7d"]["label"] == "accelerating"]

    def brief(r: dict[str, Any], *keys: str) -> dict[str, Any]:
        return {"name": r["name"], "category": r["category"], **{k: r[k] for k in keys}}

    return {
        "generated_at": _now_iso(),
        "filters": {"min_tvl_usd": min_tvl_usd, "limit": limit},
        "summary": {
            "protocols_screened": len(rows),
            "with_mcap": sum(1 for r in rows if r["mcap_usd"]),
            "median_fees_to_tvl_yield_pct": (sorted(r["fees_to_tvl_yield_pct"] for r in rows if r["fees_to_tvl_yield_pct"] is not None)[len(rows) // 2] if rows else None),
            "accelerating_count": len(accel),
            "total_fees_24h_usd": _rnd(_f(fees.get("total24h"))),
            "total_revenue_24h_usd": _rnd(_f(rev.get("total24h"))),
            "total_dex_volume_24h_usd": _rnd(_f(dexs.get("total24h"))),
        },
        "by_fees_to_tvl_yield": rows[:limit],
        "by_revenue_to_tvl_yield": [brief(r, "tvl_usd", "annualized_revenue_usd", "revenue_to_tvl_yield_pct", "ps_ratio") for r in by_rev_yield[:limit]],
        "lowest_pf": [brief(r, "mcap_usd", "mcap_scope", "annualized_fees_usd", "pf_ratio", "fees_to_tvl_yield_pct") for r in cheapest_pf[:limit]],
        "lowest_ps": [brief(r, "mcap_usd", "mcap_scope", "annualized_revenue_usd", "ps_ratio", "revenue_to_tvl_yield_pct") for r in cheapest_ps[:limit]],
        "ranking": "by_fees_to_tvl_yield sorted by annualized fees / TVL (desc).",
        "methodology": {
            "annualized": "30d fees (revenue) * 365/30; falls back to 24h*365 when 30d missing.",
            "fees_to_tvl_yield_pct": "annualized fees / current TVL * 100 (capital efficiency).",
            "pf_ratio": "token market cap / annualized fees. When the mcap is only published on a parent protocol (mcap_scope=parent), parent mcap is divided by the parent's combined annualized fees across its children.",
            "ps_ratio": "token market cap / annualized revenue (same parent handling).",
            "universe": "protocols present in both DefiLlama fees overview and /protocols with TVL >= min_tvl_usd and non-zero fees.",
            "disclaimer": "Screening heuristics from public data; not financial advice.",
        },
        "source": {"fees": fees.get("_url"), "revenue": rev.get("_url"), "dex_volume": dexs.get("_url"), "protocols_tvl": PROTOCOLS_URL, "parent_mcaps": PARENTS_URL},
        "cache_hit": h1 and h2 and h3 and h4 and h5,
    }
