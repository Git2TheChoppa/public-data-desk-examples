"""DeFi perp DEX volume / open interest / funding-arbitrage data for perp-dex-intel.

All upstream sources are public, unauthenticated JSON endpoints (zero paid keys, no HTML scraping):
- DefiLlama derivatives volume: https://api.llama.fi/overview/derivatives?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true
  (tried first; as of 2026-12-23 the free host answers HTTP 402 "only available on the DefiLlama Pro API", so the
  CoinGecko fallback below is used and the 402 is reported in upstream_errors)
- CoinGecko derivatives exchanges: https://api.coingecko.com/api/v3/derivatives/exchanges?per_page=250 (24h volume + OI, BTC)
- CoinGecko exchange volume chart: https://api.coingecko.com/api/v3/exchanges/{id}/volume_chart?days=30 (daily volume, BTC)
- DefiLlama open interest: https://api.llama.fi/overview/open-interest?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true
- BTC/USD: Coinbase spot (fallback CoinGecko simple price)
- Hyperliquid: POST https://api.hyperliquid.xyz/info {"type":"metaAndAssetCtxs"}
- dYdX v4 indexer: GET https://indexer.dydx.trade/v4/perpetualMarkets
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "perp-dex-intel/1.0 (+x402)", "Accept": "application/json"}

TTL = 60.0
CHART_TTL = 1800.0
TIMEOUT = 10.0

LLAMA_DERIV_URL = "https://api.llama.fi/overview/derivatives?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true"
LLAMA_OI_URL = "https://api.llama.fi/overview/open-interest?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true"
CG_DERIV_URL = "https://api.coingecko.com/api/v3/derivatives/exchanges?per_page=250"
CG_CHART_URL = "https://api.coingecko.com/api/v3/exchanges/{id}/volume_chart?days=30"
CG_BTC_URL = "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd"
CB_BTC_URL = "https://api.coinbase.com/v2/prices/BTC-USD/spot"
HL_URL = "https://api.hyperliquid.xyz/info"
DYDX_URL = "https://indexer.dydx.trade/v4/perpetualMarkets"

HOURS_PER_YEAR = 24 * 365

# CoinGecko derivatives-exchange ids that are on-chain / decentralised perp venues -> (display name, DefiLlama OI names)
PERP_DEX_IDS: dict[str, tuple[str, list[str]]] = {
    "hyperliquid": ("Hyperliquid", ["Hyperliquid Perps"]),
    "aster": ("Aster", ["Aster Perps"]),
    "lighter": ("Lighter", ["Lighter Perps"]),
    "robinhood-chain-lighter-futures": ("Lighter (Robinhood Chain)", ["Lighter Robinhood Perps"]),
    "variational-omni": ("Variational Omni", ["Variational"]),
    "edgex": ("edgeX", ["edgeX V2", "edgeX"]),
    "evedex": ("EVEDEX", []),
    "grvt_futures": ("GRVT", ["Grvt Perps"]),
    "phoenix": ("Phoenix", ["Phoenix Perp"]),
    "qfex": ("QFEX", ["QFEX"]),
    "antarctic": ("Antarctic", ["Antarctic"]),
    "ondo-perps": ("Ondo Perps", ["Ondo Perps"]),
    "gmx-perpetuals-v2-arbitrum": ("GMX V2 (Arbitrum)", ["GMX EVM"]),
    "gmx-perpetuals-v2-avalanche": ("GMX V2 (Avalanche)", ["GMX EVM"]),
    "gmx-perpetuals-v2-solana": ("GMX V2 (Solana)", ["GMX Solana"]),
    "derive-futures": ("Derive Perps", ["Derive V3 Perps"]),
    "dydx_chain": ("dYdX v4", ["dYdX V4"]),
    "arcus-futures": ("Arcus", ["Arcus Perps"]),
    "sodex-futures": ("SoDEX", ["SoDEX Perps"]),
    "apex-omni": ("ApeX Omni", ["Apex Omni"]),
    "pacifica": ("Pacifica", ["Pacifica Perps"]),
    "risex": ("RISEx", ["RISEx"]),
    "extended": ("Extended", ["Extended Perps"]),
    "nado": ("Nado", ["Nado Perps"]),
    "orderly_network_derivatives_evm": ("Orderly", ["Orderly Network"]),
    "paradex": ("Paradex", ["Paradex Perps"]),
    "aevo": ("Aevo", ["Aevo Perps"]),
    "gate-perp-dex": ("Gate Perp DEX", []),
    "injective_futures": ("Helix (Injective)", []),
    "gtrade-arbitrum": ("gTrade (Arbitrum)", ["Gains Network"]),
    "gtrade-base": ("gTrade (Base)", ["Gains Network"]),
    "gtrade-polygon": ("gTrade (Polygon)", ["Gains Network"]),
    "synthetix-perps": ("Synthetix Perps", []),
    "strike-finance": ("Strike Finance", []),
    "drift_protocol": ("Drift", ["Drift Trade"]),
    "jupiter-perpetual": ("Jupiter Perps", ["Jupiter Perpetual Exchange"]),
    "katana-perps": ("Katana Perps", []),
    "storm-trade": ("Storm Trade", []),
    "synfutures": ("SynFutures", []),
    "bulk": ("BULK", []),
    "decibel": ("Decibel", []),
    "standx": ("StandX", []),
}

MAJOR_SYMBOLS = ["BTC", "ETH", "SOL", "ARB", "OP", "LINK", "AAVE", "UNI", "SUI", "AVAX", "DOGE", "XRP", "BNB",
                 "ADA", "LTC", "HYPE", "NEAR", "TRX", "PAXG"]

MIN_OI_USD = 1_000_000.0
MIN_VOL_USD = 250_000.0
TOP_N = 20

_cache: dict[str, tuple[float, Any]] = {}
_chart_cache: dict[str, tuple[float, Any]] = {}  # survives snapshot refreshes; daily series change slowly
_locks: dict[str, asyncio.Lock] = {}
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT, connect=5.0), headers=UA, follow_redirects=True)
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


def _pct(a: float | None, b: float | None) -> float | None:
    if a is None or not b:
        return None
    return (a / b - 1.0) * 100.0


# ---------------------------------------------------------------- transport

async def _get_json(url: str) -> Any:
    for attempt in range(3):
        r = await _http().get(url)
        if r.status_code == 429 and attempt < 2:
            await asyncio.sleep(1.5 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()
    return r.json()


async def _post_json(url: str, body: dict[str, Any]) -> Any:
    r = await _http().post(url, json=body)
    r.raise_for_status()
    return r.json()


async def _src(key: str, loader: Callable[[], Awaitable[Any]], ttl: float = TTL) -> tuple[str, Any, bool, str | None]:
    try:
        val, stale = await cached(key, loader, ttl)
        return key, val, stale, None
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, httpx.HTTPStatusError):
            msg = f"HTTP {exc.response.status_code}"
            if exc.response.status_code == 402 and "llama.fi" in str(exc.request.url):
                msg += " (DefiLlama Pro-only endpoint on the free API)"
        else:
            msg = f"{type(exc).__name__}: {str(exc)[:140]}"
        return key, None, False, f"{key}: {msg}"


# ---------------------------------------------------------------- loaders

async def _load_llama_deriv() -> dict[str, Any]:
    d = await _get_json(LLAMA_DERIV_URL)
    if not isinstance(d, dict) or not isinstance(d.get("protocols"), list):
        raise RuntimeError("unexpected DefiLlama derivatives payload")
    return d


async def _load_llama_oi() -> dict[str, Any]:
    d = await _get_json(LLAMA_OI_URL)
    out: dict[str, float] = {}
    for p in d.get("protocols") or []:
        v = _num(p.get("total24h"))
        if p.get("name") and v is not None:
            out[p["name"]] = v
    return out


async def _load_cg_derivs() -> list[dict[str, Any]]:
    d = await _get_json(CG_DERIV_URL)
    if not isinstance(d, list) or not d:
        raise RuntimeError("unexpected CoinGecko derivatives payload")
    return d


async def _load_btc() -> dict[str, Any]:
    try:
        d = await _get_json(CB_BTC_URL)
        v = _num(((d or {}).get("data") or {}).get("amount"))
        if v:
            return {"btc_usd": v, "source": "coinbase"}
    except Exception:  # noqa: BLE001
        pass
    d = await _get_json(CG_BTC_URL)
    v = _num((d.get("bitcoin") or {}).get("usd"))
    if not v:
        raise RuntimeError("BTC price unavailable")
    return {"btc_usd": v, "source": "coingecko"}


async def _load_hl() -> dict[str, Any]:
    d = await _post_json(HL_URL, {"type": "metaAndAssetCtxs"})
    if not (isinstance(d, list) and len(d) == 2 and isinstance(d[0], dict)):
        raise RuntimeError("unexpected Hyperliquid payload")
    out: dict[str, Any] = {}
    for u, c in zip(d[0].get("universe") or [], d[1] or []):
        if u.get("isDelisted"):
            continue
        mark = _num(c.get("markPx"))
        f = _num(c.get("funding"))
        oi = _num(c.get("openInterest"))
        if mark is None or f is None:
            continue
        out[u["name"]] = {
            "funding_1h": f,
            "funding_annualized_pct": f * HOURS_PER_YEAR * 100.0,
            "mark_price": mark,
            "oracle_price": _num(c.get("oraclePx")),
            "open_interest_usd": (oi * mark) if oi is not None else None,
            "volume_24h_usd": _num(c.get("dayNtlVlm")),
            "max_leverage": u.get("maxLeverage"),
        }
    if not out:
        raise RuntimeError("Hyperliquid returned no markets")
    return out


async def _load_dydx() -> dict[str, Any]:
    d = await _get_json(DYDX_URL)
    mk = (d or {}).get("markets")
    if not isinstance(mk, dict) or not mk:
        raise RuntimeError("unexpected dYdX payload")
    out: dict[str, Any] = {}
    for t, m in mk.items():
        if m.get("status") != "ACTIVE" or not t.endswith("-USD"):
            continue
        px = _num(m.get("oraclePrice"))
        f = _num(m.get("nextFundingRate"))
        oi = _num(m.get("openInterest"))
        if px is None or f is None:
            continue
        out[t[:-4]] = {
            "funding_1h": f,
            "funding_annualized_pct": f * HOURS_PER_YEAR * 100.0,
            "oracle_price": px,
            "open_interest_usd": (oi * px) if oi is not None else None,
            "volume_24h_usd": _num(m.get("volume24H")),
            "trades_24h": m.get("trades24H"),
        }
    if not out:
        raise RuntimeError("dYdX returned no active markets")
    return out


async def _chart(ex_id: str) -> list[float] | None:
    """Daily volume series (BTC) for one CoinGecko exchange; None on failure. Cached 30 min."""
    async def loader() -> list[float]:
        d = await _get_json(CG_CHART_URL.format(id=ex_id))
        if not isinstance(d, list) or len(d) < 8:
            raise RuntimeError("no chart")
        return [(_num(x[1]) or 0.0) for x in d]
    try:
        key = "chart:" + ex_id
        hit = _chart_cache.get(key)
        if hit and time.monotonic() - hit[0] < CHART_TTL:
            return hit[1]
        try:
            val = await loader()
        except Exception:
            if hit:
                return hit[1]  # stale chart beats no chart
            raise
        _chart_cache[key] = (time.monotonic(), val)
        return val
    except Exception:  # noqa: BLE001
        return None


LOADERS: dict[str, Callable[[], Awaitable[Any]]] = {
    "defillama_derivatives": _load_llama_deriv,
    "defillama_open_interest": _load_llama_oi,
    "coingecko_derivatives": _load_cg_derivs,
    "btc_price": _load_btc,
    "hyperliquid": _load_hl,
    "dydx": _load_dydx,
}


async def _gather(keys: list[str]) -> dict[str, Any]:
    res = await asyncio.gather(*[_src(k, LOADERS[k]) for k in keys])
    snap: dict[str, Any] = {"data": {}, "sources_ok": [], "upstream_errors": [], "stale_sources": [], "notes": []}
    for key, val, stale, err in res:
        if val is not None:
            snap["data"][key] = val
            snap["sources_ok"].append(key)
            if stale:
                snap["stale_sources"].append(key)
        if err:
            if key == "coingecko_derivatives" and "defillama_derivatives" in snap["data"]:
                continue  # fallback not needed when the primary source answered
            snap["upstream_errors"].append(err)
    return snap


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": _now(), "sources_ok": sorted(snap["sources_ok"]), "upstream_errors": snap["upstream_errors"],
            "stale_cache": bool(snap["stale_sources"]), "stale_sources": sorted(snap["stale_sources"])}


def _hhi_label(h: float | None) -> str:
    if h is None:
        return "unknown"
    return "highly_concentrated" if h >= 2500 else ("moderately_concentrated" if h >= 1500 else "unconcentrated")


def _hhi(shares: list[float]) -> float | None:
    return round(sum(s * s for s in shares), 0) if shares else None


# ---------------------------------------------------------------- leaders

def _chart_stats(series: list[float] | None) -> dict[str, float | None]:
    """series: daily BTC volumes, oldest first, last element = current partial UTC day."""
    if not series or len(series) < 3:
        return {"v7": None, "v30": None, "m1d": None, "m7d": None}
    full = series[:-1]  # completed days
    v7 = sum(series[-7:])
    v30 = sum(series[-30:])
    m1d = _pct(full[-1], full[-2]) if len(full) >= 2 else None
    m7d = None
    if len(full) >= 14:
        m7d = _pct(sum(full[-7:]), sum(full[-14:-7]))
    elif len(series) >= 8:
        m7d = _pct(sum(series[-7:]), sum(series[-14:-7]) if len(series) >= 14 else None)
    return {"v7": v7, "v30": v30, "m1d": m1d, "m7d": m7d}


async def _leaders_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    btc = (snap["data"].get("btc_price") or {}).get("btc_usd")
    oi_map: dict[str, float] = snap["data"].get("defillama_open_interest") or {}
    rows: list[dict[str, Any]] = []
    basis = None

    llama = snap["data"].get("defillama_derivatives")
    if llama:
        basis = "defillama_derivatives_volume"
        for p in llama["protocols"]:
            if p.get("category") not in (None, "Derivatives"):
                continue
            v24 = _num(p.get("total24h"))
            if not v24:
                continue
            rows.append({"perp_dex": p.get("displayName") or p.get("name"), "slug": p.get("slug"),
                         "chains": p.get("chains") or [], "volume_24h_usd": v24,
                         "volume_7d_usd": _num(p.get("total7d")), "volume_30d_usd": _num(p.get("total30d")),
                         "momentum_1d_pct": _num(p.get("change_1d")), "momentum_7d_pct": _num(p.get("change_7d")),
                         "open_interest_usd": oi_map.get(p.get("name"))})
    else:
        cg = snap["data"].get("coingecko_derivatives")
        if not cg or not btc:
            return None
        basis = "coingecko_derivatives_exchanges_fallback"
        picked = [e for e in cg if e.get("id") in PERP_DEX_IDS and _num(e.get("trade_volume_24h_btc"))]
        picked.sort(key=lambda e: -(_num(e.get("trade_volume_24h_btc")) or 0))
        chart_ids = [e["id"] for e in picked[:TOP_N]]
        sem = asyncio.Semaphore(4)

        async def _chart_limited(i: str) -> list[float] | None:
            async with sem:
                return await _chart(i)
        charts = dict(zip(chart_ids, await asyncio.gather(*[_chart_limited(i) for i in chart_ids])))
        missing = [i for i in chart_ids if charts.get(i) is None]
        if missing:
            snap["notes"].append("7d/30d volume history unavailable for: " + ", ".join(missing))
            snap["upstream_errors"].append(f"coingecko_volume_chart: no history for {len(missing)} venue(s)")
        else:
            snap["sources_ok"].append("coingecko_volume_chart")
        for e in picked:
            name, oi_names = PERP_DEX_IDS[e["id"]]
            st = _chart_stats(charts.get(e["id"]))
            oi_btc = _num(e.get("open_interest_btc"))
            oi_usd = oi_btc * btc if oi_btc is not None else None
            if oi_usd is None:
                for n in oi_names:
                    if n in oi_map:
                        oi_usd = oi_map[n]
                        break
            rows.append({"perp_dex": name, "coingecko_id": e["id"],
                         "volume_24h_usd": (_num(e.get("trade_volume_24h_btc")) or 0) * btc,
                         "volume_7d_usd": st["v7"] * btc if st["v7"] is not None else None,
                         "volume_30d_usd": st["v30"] * btc if st["v30"] is not None else None,
                         "momentum_1d_pct": st["m1d"], "momentum_7d_pct": st["m7d"],
                         "open_interest_usd": oi_usd,
                         "perp_pairs": e.get("number_of_perpetual_pairs")})
    if not rows:
        return None

    def _rank(key: str) -> list[dict[str, Any]]:
        return sorted([r for r in rows if r.get(key)], key=lambda r: -r[key])

    tot24 = sum(r["volume_24h_usd"] for r in rows)
    tot7 = sum(r["volume_7d_usd"] or 0 for r in rows) or None
    tot30 = sum(r["volume_30d_usd"] or 0 for r in rows) or None
    for r in rows:
        r["market_share_24h_pct"] = r["volume_24h_usd"] / tot24 * 100 if tot24 else None
        r["market_share_7d_pct"] = (r["volume_7d_usd"] / tot7 * 100) if (tot7 and r.get("volume_7d_usd")) else None
        r["market_share_30d_pct"] = (r["volume_30d_usd"] / tot30 * 100) if (tot30 and r.get("volume_30d_usd")) else None

    def _fmt(r: dict[str, Any], rank: int) -> dict[str, Any]:
        o = {"rank": rank, "perp_dex": r["perp_dex"]}
        for k in ("coingecko_id", "slug", "chains"):
            if k in r:
                o[k] = r[k]
        for k in ("volume_24h_usd", "volume_7d_usd", "volume_30d_usd", "open_interest_usd"):
            o[k] = _r(r.get(k), 0)
        for k in ("market_share_24h_pct", "market_share_7d_pct", "market_share_30d_pct", "momentum_1d_pct", "momentum_7d_pct"):
            o[k] = _r(r.get(k), 2)
        if "perp_pairs" in r:
            o["perp_pairs"] = r["perp_pairs"]
        return o

    r24, r7, r30 = _rank("volume_24h_usd"), _rank("volume_7d_usd"), _rank("volume_30d_usd")
    shares = [r["market_share_24h_pct"] for r in r24 if r["market_share_24h_pct"] is not None]
    hhi = _hhi(shares)
    top3 = sum(sorted(shares, reverse=True)[:3]) if shares else None
    oi_tot = sum(r["open_interest_usd"] or 0 for r in rows) or None
    gainers = sorted([r for r in rows if r.get("momentum_1d_pct") is not None and (r.get("volume_7d_usd") or 0) > 0],
                     key=lambda r: -r["momentum_1d_pct"])
    return {
        "volume_basis": basis,
        "btc_usd": btc,
        "btc_usd_source": (snap["data"].get("btc_price") or {}).get("source"),
        "venues_counted": len(rows),
        "totals": {"volume_24h_usd": _r(tot24, 0), "volume_7d_usd": _r(tot7, 0), "volume_30d_usd": _r(tot30, 0),
                   "open_interest_usd": _r(oi_tot, 0)},
        "concentration": {
            "leader": r24[0]["perp_dex"] if r24 else None,
            "leader_share_pct": _r(r24[0]["market_share_24h_pct"], 2) if r24 else None,
            "top3_share_pct": _r(top3, 2),
            "hhi_24h": hhi,
            "hhi_label": _hhi_label(hhi),
        },
        "top_by_volume_24h": [_fmt(r, i + 1) for i, r in enumerate(r24[:TOP_N])],
        "top_by_volume_7d": [{"rank": i + 1, "perp_dex": r["perp_dex"], "volume_7d_usd": _r(r["volume_7d_usd"], 0),
                              "market_share_7d_pct": _r(r["market_share_7d_pct"], 2)} for i, r in enumerate(r7[:10])],
        "top_by_volume_30d": [{"rank": i + 1, "perp_dex": r["perp_dex"], "volume_30d_usd": _r(r["volume_30d_usd"], 0),
                               "market_share_30d_pct": _r(r["market_share_30d_pct"], 2)} for i, r in enumerate(r30[:10])],
        "momentum_1d_gainers": [{"perp_dex": r["perp_dex"], "momentum_1d_pct": _r(r["momentum_1d_pct"], 2)} for r in gainers[:3]],
        "momentum_1d_losers": [{"perp_dex": r["perp_dex"], "momentum_1d_pct": _r(r["momentum_1d_pct"], 2)} for r in gainers[-3:][::-1]],
    }


LEADER_KEYS = ["defillama_derivatives", "coingecko_derivatives", "btc_price", "defillama_open_interest"]
FUND_KEYS = ["hyperliquid", "dydx"]


async def perp_dex_leaders() -> dict[str, Any]:
    snap = await _gather(LEADER_KEYS)
    blk = await _leaders_block(snap)
    if blk is None:
        raise RuntimeError("perp DEX volume sources unavailable: " + "; ".join(snap["upstream_errors"]))
    notes = list(snap["notes"])
    if blk["volume_basis"].startswith("coingecko"):
        notes.append("DefiLlama /overview/derivatives is Pro-only on the free API (HTTP 402); volumes come from CoinGecko "
                     "derivatives exchanges (BTC-denominated, converted at spot BTC/USD) for a curated list of on-chain perp DEXs. "
                     "7d/30d volumes sum CoinGecko daily volume_chart points (BTC) at current BTC/USD; 1d momentum compares the last "
                     "two completed UTC days, 7d momentum compares the last 7 completed days with the prior 7.")
    notes.append("HHI = sum of squared 24h market-share percentages (0-10000): <1500 unconcentrated, 1500-2500 moderate, >2500 highly concentrated.")
    notes.append("Informational only; not financial advice.")
    return {**_meta(snap), **blk, "notes": notes}


# ---------------------------------------------------------------- funding arb

def _hl_key(sym: str, hl: dict[str, Any]) -> str | None:
    if sym in hl:
        return sym
    if "k" + sym in hl:
        return "k" + sym
    return None


def _liquid(m: dict[str, Any]) -> bool:
    return (m.get("open_interest_usd") or 0) >= MIN_OI_USD and (m.get("volume_24h_usd") or 0) >= MIN_VOL_USD


def _funding_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    hl: dict[str, Any] | None = snap["data"].get("hyperliquid")
    dy: dict[str, Any] | None = snap["data"].get("dydx")
    if not hl and not dy:
        return None
    pairs: list[dict[str, Any]] = []
    if hl and dy:
        syms = set(MAJOR_SYMBOLS) | {s for s in dy}
        for sym in syms:
            hk = _hl_key(sym, hl)
            if not hk or sym not in dy:
                continue
            h, d = hl[hk], dy[sym]
            spread_pct = h["funding_annualized_pct"] - d["funding_annualized_pct"]
            long_v, short_v = ("dYdX v4", "Hyperliquid") if spread_pct > 0 else ("Hyperliquid", "dYdX v4")
            hp, dp = h["mark_price"], d["oracle_price"]
            # k-prefixed HL coins are quoted per 1000 units
            if hk.startswith("k") and hk != sym:
                hp = hp / 1000.0
            pairs.append({
                "symbol": sym,
                "hyperliquid_market": hk,
                "hyperliquid_funding_1h_pct": _r(h["funding_1h"] * 100, 6),
                "hyperliquid_funding_annualized_pct": _r(h["funding_annualized_pct"], 3),
                "dydx_funding_1h_pct": _r(d["funding_1h"] * 100, 6),
                "dydx_funding_annualized_pct": _r(d["funding_annualized_pct"], 3),
                "spread_annualized_pct": _r(spread_pct, 3),
                "spread_annualized_bps": _r(spread_pct * 100, 1),
                "abs_spread_annualized_pct": _r(abs(spread_pct), 3),
                "long_venue": long_v,
                "short_venue": short_v,
                "hyperliquid_mark_price": hp,
                "dydx_oracle_price": dp,
                "mark_price_diff_bps": _r((hp / dp - 1) * 10000, 1) if hp and dp else None,
                "hyperliquid_open_interest_usd": _r(h["open_interest_usd"], 0),
                "dydx_open_interest_usd": _r(d["open_interest_usd"], 0),
                "hyperliquid_volume_24h_usd": _r(h["volume_24h_usd"], 0),
                "dydx_volume_24h_usd": _r(d["volume_24h_usd"], 0),
                "liquid": _liquid(h) and _liquid(d),
            })
        pairs.sort(key=lambda p: -(p["abs_spread_annualized_pct"] or 0))
    cross = [p for p in pairs if p["liquid"]]

    carry: list[dict[str, Any]] = []
    for venue, mk in (("Hyperliquid", hl or {}), ("dYdX v4", dy or {})):
        for sym, m in mk.items():
            if not _liquid(m):
                continue
            ann = m["funding_annualized_pct"]
            carry.append({
                "venue": venue, "symbol": sym,
                "funding_annualized_pct": _r(ann, 3),
                "funding_1h_pct": _r(m["funding_1h"] * 100, 6),
                "strategy": "short_perp_long_spot" if ann > 0 else "long_perp_short_spot",
                "carry_apr_pct": _r(abs(ann), 3),
                "open_interest_usd": _r(m["open_interest_usd"], 0),
                "volume_24h_usd": _r(m["volume_24h_usd"], 0),
            })
    carry.sort(key=lambda c: -c["carry_apr_pct"])

    def _venue_summary(mk: dict[str, Any] | None, px_key: str) -> dict[str, Any] | None:
        if not mk:
            return None
        anns = sorted(m["funding_annualized_pct"] for m in mk.values())
        btc = mk.get("BTC")
        return {
            "markets": len(mk),
            "liquid_markets": sum(1 for m in mk.values() if _liquid(m)),
            "total_open_interest_usd": _r(sum(m["open_interest_usd"] or 0 for m in mk.values()), 0),
            "total_volume_24h_usd": _r(sum(m["volume_24h_usd"] or 0 for m in mk.values()), 0),
            "median_funding_annualized_pct": _r(anns[len(anns) // 2], 3),
            "btc": {"funding_annualized_pct": _r(btc["funding_annualized_pct"], 3), "price": btc.get(px_key),
                    "open_interest_usd": _r(btc["open_interest_usd"], 0)} if btc else None,
            "eth": {"funding_annualized_pct": _r(mk["ETH"]["funding_annualized_pct"], 3), "price": mk["ETH"].get(px_key),
                    "open_interest_usd": _r(mk["ETH"]["open_interest_usd"], 0)} if "ETH" in mk else None,
        }

    return {
        "funding_interval": "1h on both venues; annualized = hourly rate x 24 x 365",
        "venues": {"hyperliquid": _venue_summary(hl, "mark_price"), "dydx_v4": _venue_summary(dy, "oracle_price")},
        "liquidity_filter": {"min_open_interest_usd": MIN_OI_USD, "min_volume_24h_usd": MIN_VOL_USD,
                             "rule": "both legs must pass on cross-DEX arbs"},
        "matched_symbols": len(pairs),
        "liquid_matched_symbols": len(cross),
        "cross_dex_funding_arb": cross[:10],
        "all_matched_pairs": pairs,
        "cash_and_carry": carry[:10],
        "positive_carry_count": sum(1 for c in carry if c["strategy"] == "short_perp_long_spot"),
        "negative_carry_count": sum(1 for c in carry if c["strategy"] == "long_perp_short_spot"),
    }


async def hl_dydx_funding_arb() -> dict[str, Any]:
    snap = await _gather(FUND_KEYS)
    blk = _funding_block(snap)
    if blk is None:
        raise RuntimeError("Hyperliquid and dYdX unavailable: " + "; ".join(snap["upstream_errors"]))
    notes = []
    if "dydx" not in snap["data"]:
        notes.append("dYdX v4 unavailable: cross-DEX spreads omitted; Hyperliquid cash-and-carry still reported.")
    if "hyperliquid" not in snap["data"]:
        notes.append("Hyperliquid unavailable: cross-DEX spreads omitted; dYdX cash-and-carry still reported.")
    notes.append("Cross-DEX arb: long the venue with the lower funding rate and short the venue with the higher funding rate; "
                 "net APR = absolute annualized funding spread, before fees, slippage and borrow costs.")
    notes.append("Cash-and-carry: positive funding -> short perp / long spot collects funding; negative funding -> long perp / short spot.")
    notes.append("Informational only; not financial advice.")
    return {**_meta(snap), **blk, "notes": notes}


# ---------------------------------------------------------------- brief

def _fmt_usd(x: float | None) -> str:
    if x is None:
        return "n/a"
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(x) >= div:
            return f"${x / div:.2f}{suf}"
    return f"${x:.0f}"


async def perp_dex_brief() -> dict[str, Any]:
    snap = await _gather(LEADER_KEYS + FUND_KEYS)
    leaders = await _leaders_block(snap)
    fund = _funding_block(snap)
    if leaders is None and fund is None:
        raise RuntimeError("all upstream sources unavailable: " + "; ".join(snap["upstream_errors"]))

    conc = leaders["concentration"] if leaders else None
    cross = fund["cross_dex_funding_arb"][:5] if fund else []
    carry = fund["cash_and_carry"][:5] if fund else []
    parts: list[str] = []
    if leaders:
        t = leaders["totals"]
        parts.append(
            f"On-chain perp DEX 24h volume totals {_fmt_usd(t['volume_24h_usd'])} across {leaders['venues_counted']} venues; "
            f"{conc['leader']} leads with {conc['leader_share_pct']}% share, top-3 share {conc['top3_share_pct']}%, "
            f"HHI {int(conc['hhi_24h']) if conc['hhi_24h'] is not None else 'n/a'} ({conc['hhi_label']}).")
    else:
        parts.append("Perp DEX volume leaderboard unavailable from upstream sources.")
    if fund and cross:
        b = cross[0]
        parts.append(
            f"Top cross-DEX funding arb: {b['symbol']} long {b['long_venue']} / short {b['short_venue']} for "
            f"{b['abs_spread_annualized_pct']}% annualized spread ({len(cross)} liquid matched pairs).")
    elif fund:
        parts.append("No liquid Hyperliquid vs dYdX matched pairs available for cross-DEX funding arb.")
    else:
        parts.append("Funding data unavailable from Hyperliquid and dYdX.")
    if carry:
        c = carry[0]
        parts.append(f"Top single-venue cash-and-carry: {c['symbol']} on {c['venue']} ({c['strategy']}) at "
                     f"{c['carry_apr_pct']}% annualized funding.")
    parts.append("Informational only; not financial advice.")

    regime = "unknown"
    if conc and conc["hhi_24h"] is not None:
        regime = "perp_liquidity_concentrated" if conc["hhi_24h"] >= 2500 else "perp_liquidity_competitive"
        if cross and (cross[0]["abs_spread_annualized_pct"] or 0) >= 10:
            regime += "_with_funding_dislocation"

    return {
        **_meta(snap),
        "regime": regime,
        "volume_leaders": ({"volume_basis": leaders["volume_basis"], "totals": leaders["totals"],
                            "concentration": conc, "top_by_volume_24h": leaders["top_by_volume_24h"][:8],
                            "top_by_volume_7d": leaders["top_by_volume_7d"][:5]} if leaders else None),
        "top_cross_dex_funding_arbs": [
            {k: p[k] for k in ("symbol", "long_venue", "short_venue", "abs_spread_annualized_pct", "spread_annualized_bps",
                               "hyperliquid_funding_annualized_pct", "dydx_funding_annualized_pct",
                               "hyperliquid_open_interest_usd", "dydx_open_interest_usd")} for p in cross],
        "top_cash_and_carry": carry,
        "venue_funding_summary": fund["venues"] if fund else None,
        "liquidity_filter": fund["liquidity_filter"] if fund else None,
        "notes": snap["notes"] + ["Net APR is gross of fees, slippage, borrow and venue risk.", "Informational only; not financial advice."],
        "agent_brief": " ".join(parts),
    }
