"""Live data layer: cross-venue open interest + L2 orderbook imbalance + funding, with TTL caches.

Venues (public, unauthenticated, reachable from US IPs):
  OI:        Hyperliquid, dYdX v4, Gate USDT futures, Bitget USDT-M futures, KuCoin futures
  Orderbook: Hyperliquid, Gate, Bitget, KuCoin

OI conventions (USD notional, one-sided open interest):
  Hyperliquid: openInterest (base) * markPx
  dYdX v4:     openInterest (base) * oraclePrice
  Gate:        position_size (contracts) * quanto_multiplier * mark_price
  Bitget:      holdingAmount (base) * markPrice
  KuCoin:      openInterest (lots) * |multiplier| * markPrice
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

OI_TTL = 60.0
OB_TTL = 30.0
UA = {"User-Agent": "crypto-oi-orderbook-intel/1.0 (+x402)", "Accept": "application/json"}
HOURS_PER_YEAR = 24 * 365
BANDS = (0.1, 0.5, 1.0)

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
        # bound cache size (per-symbol orderbooks)
        if len(_cache) > 500:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:250]:
                _cache.pop(k, None)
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


def _rnd(x: float | None, n: int = 4) -> float | None:
    return None if x is None else round(x, n)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_ALIASES = {"XBT": "BTC", "WBTC": "BTC", "WETH": "ETH"}


def norm_symbol(raw: str) -> str:
    s = (raw or "").upper().strip()
    if raw and raw.startswith("k") and len(raw) > 1 and raw[1:].isupper():
        s = "1000" + raw[1:].upper()
    for suf in ("-USD", "_USDT", "USDTM"):
        if s.endswith(suf) and len(s) > len(suf):
            s = s[: -len(suf)]
            break
    return _ALIASES.get(s, s)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=20, headers=UA, follow_redirects=True)


# ================================================================ OI / market stats
def _oi_row(venue: str, market: str, base: str, oi_base: float | None, mark: float | None, index: float | None,
            vol_usd: float | None, funding: float | None, interval_h: float, oi_usd: float | None = None) -> dict[str, Any]:
    if oi_usd is None and oi_base is not None and mark is not None:
        oi_usd = oi_base * mark
    basis_bps = (mark - index) / index * 1e4 if mark is not None and index not in (None, 0) else None
    fr8 = funding / interval_h * 8 if funding is not None and interval_h > 0 else None
    return {
        "venue": venue,
        "market": market,
        "symbol": norm_symbol(base),
        "open_interest_base": oi_base,
        "open_interest_usd": oi_usd,
        "volume_24h_usd": vol_usd,
        "oi_to_volume_ratio": (oi_usd / vol_usd) if oi_usd is not None and vol_usd else None,
        "mark_price": mark,
        "index_price": index,
        "mark_index_basis_bps": basis_bps,
        "funding_rate_interval": funding,
        "funding_interval_hours": interval_h,
        "funding_rate_8h": fr8,
        "funding_apr_pct": fr8 / 8 * HOURS_PER_YEAR * 100 if fr8 is not None else None,
    }


async def _hl_oi(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    r = await c.post("https://api.hyperliquid.xyz/info", json={"type": "metaAndAssetCtxs"})
    r.raise_for_status()
    meta, ctxs = r.json()
    out = []
    for u, x in zip(meta.get("universe", []), ctxs):
        if u.get("isDelisted"):
            continue
        out.append(_oi_row("hyperliquid", u["name"], u["name"], _f(x.get("openInterest")), _f(x.get("markPx")),
                           _f(x.get("oraclePx")), _f(x.get("dayNtlVlm")), _f(x.get("funding")), 1.0))
    return out


async def _dydx_oi(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    r = await c.get("https://indexer.dydx.trade/v4/perpetualMarkets")
    r.raise_for_status()
    out = []
    for t, m in r.json().get("markets", {}).items():
        if m.get("status") != "ACTIVE":
            continue
        out.append(_oi_row("dydx", t, t.split("-")[0], _f(m.get("openInterest")), _f(m.get("oraclePrice")),
                           _f(m.get("oraclePrice")), _f(m.get("volume24H")), _f(m.get("nextFundingRate")), 1.0))
    return out


async def _gate_oi(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    rc, rt = await asyncio.gather(
        c.get("https://api.gateio.ws/api/v4/futures/usdt/contracts"),
        c.get("https://api.gateio.ws/api/v4/futures/usdt/tickers"),
    )
    rc.raise_for_status()
    rt.raise_for_status()
    vols = {t["contract"]: _f(t.get("volume_24h_quote")) or _f(t.get("volume_24h_settle")) for t in rt.json()}
    out = []
    for m in rc.json():
        name = m.get("name", "")
        if not name.endswith("_USDT") or m.get("in_delisting"):
            continue
        mult = _f(m.get("quanto_multiplier")) or 1.0
        pos = _f(m.get("position_size"))
        mark = _f(m.get("mark_price"))
        iv = (_f(m.get("funding_interval")) or 28800) / 3600
        out.append(_oi_row("gate", name, name[:-5], pos * mult if pos is not None else None, mark,
                           _f(m.get("index_price")), vols.get(name), _f(m.get("funding_rate")), iv))
    return out


async def _bitget_oi(c: httpx.AsyncClient) -> list[dict[str, Any]]:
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
        out.append(_oi_row("bitget", sym, cfg.get("baseCoin") or sym[:-4], _f(x.get("holdingAmount")),
                           _f(x.get("markPrice")), _f(x.get("indexPrice")), _f(x.get("usdtVolume")),
                           _f(x.get("fundingRate")), iv))
    return out


async def _kucoin_oi(c: httpx.AsyncClient) -> list[dict[str, Any]]:
    r = await c.get("https://api-futures.kucoin.com/api/v1/contracts/active")
    r.raise_for_status()
    out = []
    for m in r.json().get("data", []):
        if m.get("status") != "Open" or m.get("isInverse") or m.get("quoteCurrency") != "USDT":
            continue
        mult = abs(_f(m.get("multiplier")) or 1.0)
        oi = _f(m.get("openInterest"))
        iv = (_f(m.get("fundingRateGranularity")) or 28800000) / 3_600_000
        out.append(_oi_row("kucoin", m["symbol"], m.get("baseCurrency", ""), oi * mult if oi is not None else None,
                           _f(m.get("markPrice")), _f(m.get("indexPrice")), _f(m.get("turnoverOf24h")),
                           _f(m.get("fundingFeeRate")), iv))
    return out


OI_VENUES: dict[str, Callable[[httpx.AsyncClient], Awaitable[list[dict[str, Any]]]]] = {
    "hyperliquid": _hl_oi, "dydx": _dydx_oi, "gate": _gate_oi, "bitget": _bitget_oi, "kucoin": _kucoin_oi,
}


async def _load_oi() -> dict[str, Any]:
    async with _client() as c:
        results = await asyncio.gather(*(fn(c) for fn in OI_VENUES.values()), return_exceptions=True)
    venues: dict[str, list[dict[str, Any]]] = {}
    status: dict[str, Any] = {}
    for name, res in zip(OI_VENUES, results):
        if isinstance(res, BaseException):
            status[name] = {"ok": False, "error": f"{type(res).__name__}: {res}"[:200]}
        else:
            venues[name] = res
            status[name] = {"ok": True, "markets": len(res)}
    if not venues:
        raise RuntimeError("all OI venues failed")
    return {"fetched_at": _now_iso(), "venues": venues, "venue_status": status}


def _best_per_venue(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    best: dict[str, dict[str, Any]] = {}
    for r in rows:
        cur = best.get(r["venue"])
        if cur is None or (r.get("volume_24h_usd") or 0) > (cur.get("volume_24h_usd") or 0):
            best[r["venue"]] = r
    return best


def _slim_oi(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "market": r["market"],
        "open_interest_usd": _rnd(r["open_interest_usd"], 2),
        "open_interest_base": _rnd(r["open_interest_base"], 6),
        "volume_24h_usd": _rnd(r["volume_24h_usd"], 2),
        "oi_to_volume_ratio": _rnd(r["oi_to_volume_ratio"], 4),
        "mark_price": r["mark_price"],
        "index_price": r["index_price"],
        "mark_index_basis_bps": _rnd(r["mark_index_basis_bps"], 3),
        "funding_rate_8h": _rnd(r["funding_rate_8h"], 8),
        "funding_apr_pct": _rnd(r["funding_apr_pct"], 4),
    }


async def oi_leaderboard(symbols: str | None = None, limit: int = 25) -> dict[str, Any]:
    data, hit = await cached("oi", _load_oi, OI_TTL)
    want = {norm_symbol(s) for s in symbols.split(",") if s.strip()} if symbols else None
    by_symbol: dict[str, list[dict[str, Any]]] = {}
    for rows in data["venues"].values():
        for r in rows:
            if want and r["symbol"] not in want:
                continue
            by_symbol.setdefault(r["symbol"], []).append(r)

    board = []
    for sym, rows in by_symbol.items():
        pv = _best_per_venue(rows)
        total_oi = sum(r["open_interest_usd"] or 0 for r in pv.values())
        total_vol = sum(r["volume_24h_usd"] or 0 for r in pv.values())
        basis = [r["mark_index_basis_bps"] for r in pv.values() if r["mark_index_basis_bps"] is not None]
        fr = [(r["funding_rate_8h"], r["open_interest_usd"] or 0) for r in pv.values() if r["funding_rate_8h"] is not None]
        wsum = sum(w for _, w in fr)
        board.append({
            "symbol": sym,
            "venues_listed": sorted(pv),
            "total_open_interest_usd": round(total_oi, 2),
            "total_volume_24h_usd": round(total_vol, 2),
            "oi_to_volume_ratio": round(total_oi / total_vol, 4) if total_vol else None,
            "avg_mark_index_basis_bps": round(sum(basis) / len(basis), 3) if basis else None,
            "oi_weighted_funding_rate_8h": round(sum(f * w for f, w in fr) / wsum, 8) if wsum else (
                round(sum(f for f, _ in fr) / len(fr), 8) if fr else None),
            "venue_oi_share_pct": {v: round((r["open_interest_usd"] or 0) / total_oi * 100, 2) for v, r in sorted(pv.items())} if total_oi else {},
            "per_venue": {v: _slim_oi(r) for v, r in sorted(pv.items())},
        })
    board.sort(key=lambda b: b["total_open_interest_usd"], reverse=True)
    board = board[:limit]
    for i, b in enumerate(board, 1):
        b["rank"] = i

    venue_totals = {}
    for v, rows in data["venues"].items():
        venue_totals[v] = {
            "markets": len(rows),
            "total_open_interest_usd": round(sum(r["open_interest_usd"] or 0 for r in rows), 2),
            "total_volume_24h_usd": round(sum(r["volume_24h_usd"] or 0 for r in rows), 2),
        }
    return {
        "generated_at": _now_iso(),
        "upstream_fetched_at": data["fetched_at"],
        "cache_hit": hit,
        "filters": {"symbols": symbols, "limit": limit},
        "venues": data["venue_status"],
        "venue_totals": venue_totals,
        "leaderboard": board,
        "notes": {
            "open_interest_usd": "One-sided open interest in USD notional per venue.",
            "oi_to_volume_ratio": "open_interest_usd / volume_24h_usd; higher = positions held longer relative to turnover (more crowded/sticky positioning).",
            "mark_index_basis_bps": "(mark - index) / index * 10000; positive = perp trading rich vs index.",
            "dydx_index": "dYdX oraclePrice is used as both mark and index, so its basis is 0 by construction.",
        },
    }


# ================================================================ orderbooks
# A level is (price, size_base, half_width): half_width > 0 marks an aggregated bucket.
# Bucket conventions verified against fine books: bid bucket at P covers [P, P+step),
# ask bucket at P covers (P-step, P]. We place bucket liquidity at the bucket midpoint.
Level = tuple[float, float, float]
TARGET_REACH_PCT = 1.3  # want each side to reach >= 1.3% from mid so the 1% band is fully covered


def _bucket_step(levels: list[tuple[float, float]]) -> float | None:
    ps = sorted({p for p, _ in levels})
    diffs = [round(b - a, 12) for a, b in zip(ps, ps[1:]) if b - a > 0]
    return min(diffs) if diffs else None


def _fine(levels: list[tuple[float, float]]) -> list[Level]:
    return [(p, s, 0.0) for p, s in levels]


def _reach(bids: list[Level], asks: list[Level]) -> float:
    if not bids or not asks:
        return 0.0
    mid = (max(p for p, _, _ in bids) + min(p for p, _, _ in asks)) / 2
    rb = (mid - min(p - h for p, _, h in bids)) / mid * 100
    ra = (max(p + h for p, _, h in asks) - mid) / mid * 100
    return min(rb, ra)


def _extend(base_b: list[Level], base_a: list[Level], cb: list[tuple[float, float]], ca: list[tuple[float, float]],
            step: float | None) -> tuple[list[Level], list[Level]]:
    """Append coarse buckets that lie entirely beyond the base book's reach (no double counting)."""
    if not step or not base_b or not base_a:
        return base_b, base_a
    lo = min(p - h for p, _, h in base_b)   # deepest bid price covered by base
    hi = max(p + h for p, _, h in base_a)   # deepest ask price covered by base
    bids = base_b + [(p + step / 2, s, step / 2) for p, s in cb if p + step <= lo + 1e-12]
    asks = base_a + [(p - step / 2, s, step / 2) for p, s in ca if p - step >= hi - 1e-12]
    return bids, asks


def _bucketize(b: list[tuple[float, float]], a: list[tuple[float, float]]) -> tuple[list[Level], list[Level], float | None]:
    sb, sa = _bucket_step(b), _bucket_step(a)
    steps = [s for s in (sb, sa) if s]
    step = min(steps) if steps else None
    if not step:
        return _fine(b), _fine(a), None
    return ([(p + step / 2, s, step / 2) for p, s in b], [(p - step / 2, s, step / 2) for p, s in a], step)


def _hl_levels(d: Any) -> tuple[list[tuple[float, float]], list[tuple[float, float]]] | None:
    if not d or not d.get("levels") or not d["levels"][0] or not d["levels"][1]:
        return None
    return ([(float(l["px"]), float(l["sz"])) for l in d["levels"][0]],
            [(float(l["px"]), float(l["sz"])) for l in d["levels"][1]])


async def _hl_book(c: httpx.AsyncClient, sym: str) -> tuple[str, list[Level], list[Level], dict[str, Any]]:
    candidates = [sym] + (["k" + sym[4:]] if sym.startswith("1000") else [])
    last_err: Exception | None = None
    for coin in candidates:
        try:
            res = await asyncio.gather(*(
                c.post("https://api.hyperliquid.xyz/info", json={"type": "l2Book", "coin": coin, **extra})
                for extra in ({}, {"nSigFigs": 4}, {"nSigFigs": 3})), return_exceptions=True)
            books = []
            for r in res:
                if isinstance(r, BaseException):
                    books.append(None)
                    continue
                r.raise_for_status()
                books.append(_hl_levels(r.json()))
            if not books[0]:
                raise ValueError(f"no book for {coin}")
            bids, asks = _fine(books[0][0]), _fine(books[0][1])
            used = ["full"]
            for label, bk in (("nSigFigs=4", books[1]), ("nSigFigs=3", books[2])):
                if _reach(bids, asks) >= TARGET_REACH_PCT or not bk:
                    break
                cbk, cak, step = _bucketize(*bk)
                if step:
                    bids, asks = _extend(bids, asks, bk[0], bk[1], step)
                    used.append(label)
            return coin, bids, asks, {"resolution": "fine top-of-book" + (" + aggregated " + ",".join(used[1:]) + " beyond fine reach" if len(used) > 1 else "")}
        except Exception as e:  # noqa: BLE001
            last_err = e
    raise last_err or ValueError("hyperliquid book unavailable")


async def _gate_book(c: httpx.AsyncClient, sym: str) -> tuple[str, list[Level], list[Level], dict[str, Any]]:
    contract = f"{sym}_USDT"
    url = "https://api.gateio.ws/api/v4/futures/usdt/order_book"
    rb, rc = await asyncio.gather(
        c.get(url, params={"contract": contract, "limit": 300}),
        c.get(f"https://api.gateio.ws/api/v4/futures/usdt/contracts/{contract}"),
    )
    rb.raise_for_status()
    rc.raise_for_status()
    cfg = rc.json()
    mult = _f(cfg.get("quanto_multiplier")) or 1.0
    tick = _f(cfg.get("order_price_round")) or 0.0
    d = rb.json()
    if not d.get("bids") or not d.get("asks"):
        raise ValueError(f"gate: no book for {contract}")
    fb = [(float(l["p"]), float(l["s"]) * mult) for l in d["bids"]]
    fa = [(float(l["p"]), float(l["s"]) * mult) for l in d["asks"]]
    bids, asks = _fine(fb), _fine(fa)
    meta: dict[str, Any] = {"contract_multiplier": mult, "resolution": "fine (limit 300)"}
    if _reach(bids, asks) < TARGET_REACH_PCT and tick > 0:
        mid = (fb[0][0] + fa[0][0]) / 2
        # bucket ~0.02% of price (100 buckets reach ~2%), snapped to a multiple of the tick
        target = max(tick, mid * 0.0002)
        # Gate only accepts intervals of the form 1*10^k or 5*10^k
        allowed = [m * 10.0 ** k for k in range(-12, 7) for m in (1, 5)]
        interval = next((x for x in allowed if x >= target * (1 - 1e-9)), allowed[-1])
        iv_str = f"{interval:.12f}".rstrip("0").rstrip(".")
        try:
            rg = await c.get(url, params={"contract": contract, "limit": 100, "interval": iv_str})
            rg.raise_for_status()
            g = rg.json()
            cb = [(float(l["p"]), float(l["s"]) * mult) for l in g.get("bids", [])]
            ca = [(float(l["p"]), float(l["s"]) * mult) for l in g.get("asks", [])]
            bids, asks = _extend(bids, asks, cb, ca, interval)
            meta["resolution"] = f"fine (limit 300) + aggregated interval={iv_str} beyond fine reach"
        except Exception as e:  # noqa: BLE001
            meta["coarse_error"] = f"{type(e).__name__}: {e}"[:120]
    return contract, bids, asks, meta


async def _bitget_book(c: httpx.AsyncClient, sym: str) -> tuple[str, list[Level], list[Level], dict[str, Any]]:
    market = f"{sym}USDT"
    r = await c.get("https://api.bitget.com/api/v2/mix/market/orderbook",
                    params={"productType": "USDT-FUTURES", "symbol": market, "limit": "100"})
    r.raise_for_status()
    j = r.json()
    d = j.get("data") or {}
    if not d.get("bids") or not d.get("asks"):
        raise ValueError(f"bitget: no book for {market} ({j.get('msg')})")
    fb = [(float(p), float(s)) for p, s in d["bids"]]
    fa = [(float(p), float(s)) for p, s in d["asks"]]
    bids, asks = _fine(fb), _fine(fa)
    meta: dict[str, Any] = {"resolution": "fine (orderbook limit 100)"}
    for scale in ("scale1", "scale2", "scale3"):
        if _reach(bids, asks) >= TARGET_REACH_PCT:
            break
        try:
            rm = await c.get("https://api.bitget.com/api/v2/mix/market/merge-depth",
                             params={"productType": "USDT-FUTURES", "symbol": market, "precision": scale, "limit": "max"})
            rm.raise_for_status()
            md = (rm.json() or {}).get("data") or {}
            cb = [(float(p), float(s)) for p, s in md.get("bids", [])]
            ca = [(float(p), float(s)) for p, s in md.get("asks", [])]
            if not cb or not ca:
                continue
            _, _, step = _bucketize(cb, ca)
            if not step:
                continue
            bids, asks = _extend(bids, asks, cb, ca, step)
            meta["resolution"] += f" + merge-depth {scale} (bucket {step:g}) beyond reach"
        except Exception as e:  # noqa: BLE001
            meta["coarse_error"] = f"{type(e).__name__}: {e}"[:120]
    return market, bids, asks, meta


async def _kucoin_book(c: httpx.AsyncClient, sym: str) -> tuple[str, list[Level], list[Level], dict[str, Any]]:
    market = f"{'XBT' if sym == 'BTC' else sym}USDTM"
    rb, rc = await asyncio.gather(
        c.get("https://api-futures.kucoin.com/api/v1/level2/snapshot", params={"symbol": market}),
        c.get(f"https://api-futures.kucoin.com/api/v1/contracts/{market}"),
    )
    rb.raise_for_status()
    d = (rb.json() or {}).get("data") or {}
    if not d.get("bids") or not d.get("asks"):
        raise ValueError(f"kucoin: no book for {market}")
    mult = 1.0
    if rc.status_code == 200:
        mult = abs(_f((rc.json() or {}).get("data", {}).get("multiplier")) or 1.0)
    bids = _fine([(float(p), float(s) * mult) for p, s in d["bids"]])
    asks = _fine([(float(p), float(s) * mult) for p, s in d["asks"]])
    return market, bids, asks, {"contract_multiplier": mult, "resolution": "fine (full snapshot, up to 1000 levels/side)"}


BOOK_VENUES: dict[str, Callable[..., Awaitable[tuple[str, list[Level], list[Level], dict[str, Any]]]]] = {
    "hyperliquid": _hl_book, "gate": _gate_book, "bitget": _bitget_book, "kucoin": _kucoin_book,
}


def _depth(bids: list[Level], asks: list[Level], mid: float, band_pct: float) -> tuple[float, float]:
    lo, hi = mid * (1 - band_pct / 100), mid * (1 + band_pct / 100)
    b = sum(p * s for p, s, _ in bids if p >= lo)
    a = sum(p * s for p, s, _ in asks if p <= hi)
    return b, a


def _book_metrics(bids: list[Level], asks: list[Level]) -> dict[str, Any]:
    bids = sorted([x for x in bids if x[0] > 0 and x[1] > 0], key=lambda x: -x[0])
    asks = sorted([x for x in asks if x[0] > 0 and x[1] > 0], key=lambda x: x[0])
    if not bids or not asks:
        raise ValueError("empty book")
    bb, ba = bids[0][0] - bids[0][2], asks[0][0] + asks[0][2]
    mid = (bb + ba) / 2
    reach_b = (mid - min(p - h for p, _, h in bids)) / mid * 100
    reach_a = (max(p + h for p, _, h in asks) - mid) / mid * 100
    out: dict[str, Any] = {
        "best_bid": round(bb, 10), "best_ask": round(ba, 10), "mid_price": round(mid, 10),
        "spread_bps": round((ba - bb) / mid * 1e4, 4),
        "levels": {"bids": len(bids), "asks": len(asks)},
        "book_reach_pct": {"bids": round(reach_b, 4), "asks": round(reach_a, 4)},
        "depth": {},
    }
    for band in BANDS:
        b, a = _depth(bids, asks, mid, band)
        out["depth"][f"{band}%"] = {
            "bid_depth_usd": round(b, 2),
            "ask_depth_usd": round(a, 2),
            "imbalance": round((b - a) / (b + a), 4) if (b + a) else None,
            "book_covers_band": reach_b >= band and reach_a >= band,
        }
    return out


async def _load_books(sym: str) -> dict[str, Any]:
    async with _client() as c:
        results = await asyncio.gather(*(fn(c, sym) for fn in BOOK_VENUES.values()), return_exceptions=True)
    per: dict[str, Any] = {}
    status: dict[str, Any] = {}
    for name, res in zip(BOOK_VENUES, results):
        if isinstance(res, BaseException):
            status[name] = {"ok": False, "error": f"{type(res).__name__}: {res}"[:200]}
            continue
        market, bids, asks, extra = res
        try:
            m = _book_metrics(bids, asks)
        except Exception as e:  # noqa: BLE001
            status[name] = {"ok": False, "error": str(e)[:200]}
            continue
        m["market"] = market
        m.update(extra)
        per[name] = m
        status[name] = {"ok": True}
    if not per:
        raise LookupError(f"no orderbook available for {sym} on any venue")
    return {"fetched_at": _now_iso(), "per_venue": per, "venue_status": status}


def _aggregate_books(per: dict[str, Any]) -> dict[str, Any]:
    agg: dict[str, Any] = {}
    for band in BANDS:
        key = f"{band}%"
        b = sum(v["depth"][key]["bid_depth_usd"] for v in per.values())
        a = sum(v["depth"][key]["ask_depth_usd"] for v in per.values())
        agg[key] = {
            "bid_depth_usd": round(b, 2),
            "ask_depth_usd": round(a, 2),
            "total_depth_usd": round(a + b, 2),
            "imbalance": round((b - a) / (b + a), 4) if (a + b) else None,
        }
    mids = {v: d["mid_price"] for v, d in per.items()}
    med = sorted(mids.values())[len(mids) // 2] if len(mids) % 2 else (
        sum(sorted(mids.values())[len(mids) // 2 - 1: len(mids) // 2 + 1]) / 2)
    hi_v = max(mids, key=lambda v: mids[v])
    lo_v = min(mids, key=lambda v: mids[v])
    spreads = [d["spread_bps"] for d in per.values()]
    return {
        "depth": agg,
        "avg_spread_bps": round(sum(spreads) / len(spreads), 4) if spreads else None,
        "mid_price_divergence": {
            "median_mid": med,
            "highest": {"venue": hi_v, "mid": mids[hi_v]},
            "lowest": {"venue": lo_v, "mid": mids[lo_v]},
            "max_divergence_bps": round((mids[hi_v] - mids[lo_v]) / med * 1e4, 4) if med else None,
            "per_venue_vs_median_bps": {v: round((m - med) / med * 1e4, 4) for v, m in sorted(mids.items())} if med else {},
        },
    }


async def _books(sym: str) -> tuple[dict[str, Any], bool]:
    return await cached(f"ob:{sym}", lambda: _load_books(sym), OB_TTL)


async def orderbook_imbalance(symbol: str = "BTC") -> dict[str, Any]:
    sym = norm_symbol(symbol or "BTC")
    data, hit = await _books(sym)
    per = data["per_venue"]
    return {
        "generated_at": _now_iso(),
        "upstream_fetched_at": data["fetched_at"],
        "cache_hit": hit,
        "symbol": sym,
        "venues": data["venue_status"],
        "aggregate": _aggregate_books(per),
        "per_venue": per,
        "notes": {
            "imbalance": "(bid_depth_usd - ask_depth_usd) / (bid_depth_usd + ask_depth_usd); +1 = all bids, -1 = all asks.",
            "bands": "Depth within 0.1%, 0.5% and 1.0% of each venue's own mid-price.",
            "book_covers_band": "False if the returned book does not reach that far from mid, so depth is a lower bound.",
            "resolution": "Top-of-book/spread come from each venue's fine book. Where the fine book does not reach 1.3% from mid "
                          "(common for BTC), aggregated deeper books (Hyperliquid nSigFigs 4/3, Gate interval grouping, Bitget merge-depth) "
                          "are appended only beyond the fine book's reach, with bucket liquidity placed at the bucket midpoint.",
            "units": "Contract sizes converted to base units (Gate quanto_multiplier, KuCoin multiplier) and valued in USD at level price.",
        },
    }


# ================================================================ microstructure
def _signal(oi_rows: dict[str, dict[str, Any]], agg: dict[str, Any] | None) -> dict[str, Any]:
    total_oi = sum(r["open_interest_usd"] or 0 for r in oi_rows.values())
    total_vol = sum(r["volume_24h_usd"] or 0 for r in oi_rows.values())
    oi_vol = total_oi / total_vol if total_vol else None
    fr = [(r["funding_rate_8h"], r["open_interest_usd"] or 0) for r in oi_rows.values() if r["funding_rate_8h"] is not None]
    w = sum(x for _, x in fr)
    fr8 = (sum(f * x for f, x in fr) / w) if w else (sum(f for f, _ in fr) / len(fr) if fr else None)
    fr_apr = fr8 / 8 * HOURS_PER_YEAR * 100 if fr8 is not None else None
    basis = [r["mark_index_basis_bps"] for r in oi_rows.values() if r["mark_index_basis_bps"] is not None and r["venue"] != "dydx"]
    basis_avg = sum(basis) / len(basis) if basis else None
    imb1 = agg["depth"]["1.0%"]["imbalance"] if agg else None
    imb01 = agg["depth"]["0.1%"]["imbalance"] if agg else None
    depth1 = agg["depth"]["1.0%"]["total_depth_usd"] if agg else None

    score = 0.0
    reasons: list[str] = []
    if fr_apr is not None:
        if fr_apr > 30:
            score += 1; reasons.append(f"funding elevated positive ({fr_apr:.1f}% APR): longs paying shorts, long-crowded")
        elif fr_apr > 15:
            score += 0.5; reasons.append(f"funding moderately positive ({fr_apr:.1f}% APR)")
        elif fr_apr < -15:
            score -= 1; reasons.append(f"funding negative ({fr_apr:.1f}% APR): shorts paying longs, short-crowded")
        elif fr_apr < -5:
            score -= 0.5; reasons.append(f"funding moderately negative ({fr_apr:.1f}% APR)")
        else:
            reasons.append(f"funding near neutral ({fr_apr:.1f}% APR)")
    if basis_avg is not None:
        if basis_avg > 5:
            score += 0.5; reasons.append(f"perp rich vs index ({basis_avg:.1f} bps)")
        elif basis_avg < -5:
            score -= 0.5; reasons.append(f"perp cheap vs index ({basis_avg:.1f} bps)")
    if imb1 is not None:
        if imb1 > 0.2:
            score += 0.5; reasons.append(f"bid-heavy book within 1% (imbalance {imb1:+.2f})")
        elif imb1 < -0.2:
            score -= 0.5; reasons.append(f"ask-heavy book within 1% (imbalance {imb1:+.2f})")
        else:
            reasons.append(f"book roughly balanced within 1% (imbalance {imb1:+.2f})")
    if oi_vol is not None and oi_vol > 1.0:
        reasons.append(f"OI exceeds 24h volume (OI/Vol {oi_vol:.2f}): sticky positioning, squeeze risk if crowded")

    if score >= 1.0:
        label = "crowded_long"
    elif score <= -1.0:
        label = "crowded_short"
    elif score > 0.25:
        label = "leaning_long"
    elif score < -0.25:
        label = "leaning_short"
    else:
        label = "balanced"

    if depth1 is None:
        liq = "unknown"
    elif total_oi and depth1 / total_oi < 0.002:
        liq = "thin"
    elif total_oi and depth1 / total_oi < 0.01:
        liq = "moderate"
    else:
        liq = "deep"

    return {
        "crowding_label": label,
        "crowding_score": round(score, 2),
        "crowding_reasons": reasons,
        "liquidity_label": liq,
        "total_open_interest_usd": round(total_oi, 2),
        "total_volume_24h_usd": round(total_vol, 2),
        "oi_to_volume_ratio": _rnd(oi_vol, 4),
        "oi_weighted_funding_rate_8h": _rnd(fr8, 8),
        "oi_weighted_funding_apr_pct": _rnd(fr_apr, 4),
        "avg_mark_index_basis_bps": _rnd(basis_avg, 3),
        "book_imbalance_0_1pct": imb01,
        "book_imbalance_1pct": imb1,
        "book_depth_1pct_usd": depth1,
        "depth_1pct_to_oi_ratio": round(depth1 / total_oi, 6) if depth1 is not None and total_oi else None,
        "method": "Score: funding APR (>30 +1, >15 +0.5, <-5 -0.5, <-15 -1) + basis (>5bps +0.5, <-5bps -0.5) + 1% book imbalance (>0.2 +0.5, <-0.2 -0.5). "
                  "Liquidity: 1% cross-venue depth / total OI (<0.2% thin, <1% moderate, else deep). Heuristic, not financial advice.",
    }


async def market_microstructure(symbol: str = "BTC") -> dict[str, Any]:
    sym = norm_symbol(symbol or "BTC")
    (oi_data, oi_hit), (book_data, ob_hit) = await asyncio.gather(cached("oi", _load_oi, OI_TTL), _books(sym))
    oi_rows: dict[str, dict[str, Any]] = {}
    for venue, rows in oi_data["venues"].items():
        m = [r for r in rows if r["symbol"] == sym]
        if m:
            oi_rows[venue] = max(m, key=lambda r: r.get("volume_24h_usd") or 0)
    per = book_data["per_venue"]
    agg = _aggregate_books(per)
    if not oi_rows and not per:
        raise LookupError(f"no data for {sym}")
    return {
        "generated_at": _now_iso(),
        "symbol": sym,
        "cache_hit": {"open_interest": oi_hit, "orderbook": ob_hit},
        "signal": _signal(oi_rows, agg),
        "open_interest": {
            "upstream_fetched_at": oi_data["fetched_at"],
            "venues": oi_data["venue_status"],
            "per_venue": {v: _slim_oi(r) for v, r in sorted(oi_rows.items())},
        },
        "orderbook": {
            "upstream_fetched_at": book_data["fetched_at"],
            "venues": book_data["venue_status"],
            "aggregate": agg,
            "per_venue": per,
        },
        "funding": {
            v: {"market": r["market"], "funding_rate_interval": r["funding_rate_interval"],
                "interval_hours": r["funding_interval_hours"], "funding_rate_8h": _rnd(r["funding_rate_8h"], 8),
                "funding_apr_pct": _rnd(r["funding_apr_pct"], 4)}
            for v, r in sorted(oi_rows.items())
        },
        "notes": "Funding normalized to 8h (hourly * 8) using each venue's funding interval. Not financial advice.",
    }
