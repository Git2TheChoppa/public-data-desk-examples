"""Crypto spot CEX vs DEX spread & arbitrage analytics for cex-dex-spread-intel.

All upstream sources are public, unauthenticated JSON endpoints (zero paid keys):
- CEX spot tickers: Coinbase Exchange, Kraken, OKX, Bitstamp (all-tickers), Gemini (per symbol)
  (Bybit is deliberately not used: it returns HTTP 403 geo-blocks for US IPs)
- DEX spot prices: DexScreener tokens/v1 per chain (top-liquidity pair per token), DeFiLlama coins API fallback
- Stablecoin normalization: OKX USDT pairs converted with Coinbase/Kraken USDT-USD
"""

from __future__ import annotations

import asyncio
import statistics
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "cex-dex-spread-intel/1.0 (+x402)", "Accept": "application/json"}

TTL = 25.0
TIMEOUT = 7.0

# symbol -> metadata. dex = (dexscreener chain, token address); llama = coins.llama.fi key
TOKENS: dict[str, dict[str, Any]] = {
    "ETH":    {"name": "Ether (WETH)",     "cb": "ETH-USD",   "kr": "XETHZUSD", "okx": "ETH",   "bs": "ETH/USD",   "gm": "ethusd",   "dex": ("ethereum", "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2")},
    "BTC":    {"name": "Bitcoin (WBTC)",    "cb": "BTC-USD",   "kr": "XXBTZUSD", "okx": "BTC",   "bs": "BTC/USD",   "gm": "btcusd",   "dex": ("ethereum", "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599")},
    "SOL":    {"name": "Solana",            "cb": "SOL-USD",   "kr": "SOLUSD",   "okx": "SOL",   "bs": "SOL/USD",   "gm": "solusd",   "dex": ("solana", "So11111111111111111111111111111111111111112")},
    "LINK":   {"name": "Chainlink",          "cb": "LINK-USD",  "kr": "LINKUSD",  "okx": "LINK",  "bs": "LINK/USD",  "gm": "linkusd",  "dex": ("ethereum", "0x514910771AF9Ca656af840dff83E8264EcF986CA")},
    "UNI":    {"name": "Uniswap",            "cb": "UNI-USD",   "kr": "UNIUSD",   "okx": "UNI",   "bs": "UNI/USD",   "gm": "uniusd",   "dex": ("ethereum", "0x1f9840a85d5aF5bf1D1762F925BDADdC4201F984")},
    "AAVE":   {"name": "Aave",               "cb": "AAVE-USD",  "kr": "AAVEUSD",  "okx": "AAVE",  "bs": "AAVE/USD",  "gm": "aaveusd",  "dex": ("ethereum", "0x7Fc66500c84A76Ad7e9c93437bFc5Ac33E2DDaE9")},
    "ARB":    {"name": "Arbitrum",           "cb": "ARB-USD",   "kr": "ARBUSD",   "okx": "ARB",   "bs": "ARB/USD",   "gm": "arbusd",   "dex": ("arbitrum", "0x912CE59144191C1204E64559FE8253a0e49E6548")},
    "OP":     {"name": "Optimism",           "cb": "OP-USD",    "kr": "OPUSD",    "okx": "OP",    "bs": "OP/USD",    "gm": "opusd",    "dex": ("optimism", "0x4200000000000000000000000000000000000042")},
    "LDO":    {"name": "Lido DAO",           "cb": "LDO-USD",   "kr": "LDOUSD",   "okx": "LDO",   "bs": "LDO/USD",   "gm": None,      "dex": ("ethereum", "0x5A98FcBEA516Cf06857215779Fd812CA3beF1B32")},
    "CRV":    {"name": "Curve DAO",          "cb": "CRV-USD",   "kr": "CRVUSD",   "okx": "CRV",   "bs": "CRV/USD",   "gm": "crvusd",   "dex": ("ethereum", "0xD533a949740bb3306d119CC777fa900bA034cd52")},
    "SKY":    {"name": "Sky (ex-Maker)",     "cb": "SKY-USD",   "kr": "SKYUSD",   "okx": "SKY",   "bs": "SKY/USD",   "gm": "skyusd",   "dex": ("ethereum", "0x56072C95FAA701256059aa122697B133aDEd9279")},
    "PENDLE": {"name": "Pendle",             "cb": "PENDLE-USD","kr": "PENDLEUSD","okx": "PENDLE","bs": None,        "gm": None,      "dex": ("ethereum", "0x808507121B80c02388fAd14726482e061B8da827")},
    "AERO":   {"name": "Aerodrome (Base)",   "cb": "AERO-USD",  "kr": "AEROUSD",  "okx": "AERO",  "bs": "AERO/USD",  "gm": None,      "dex": ("base", "0x940181a94A35A4569E4529A3CDfB74e38FD98631")},
    "SUI":    {"name": "Sui",                "cb": "SUI-USD",   "kr": "SUIUSD",   "okx": "SUI",   "bs": "SUI/USD",   "gm": "suiusd",   "dex": ("sui", "0x2::sui::SUI")},
    "AVAX":   {"name": "Avalanche (WAVAX)",  "cb": "AVAX-USD",  "kr": "AVAXUSD",  "okx": "AVAX",  "bs": "AVAX/USD",  "gm": "avaxusd",  "dex": ("avalanche", "0xB31f66AA3C1e785363F0875A1B74E27b85FD66c7")},
}
ALIASES = {"WETH": "ETH", "WBTC": "BTC", "XBT": "BTC", "BTCB": "BTC", "CBBTC": "BTC", "WAVAX": "AVAX", "WSOL": "SOL",
           "MKR": "SKY", "MAKER": "SKY", "AERODROME": "AERO", "OPTIMISM": "OP", "ARBITRUM": "ARB", "ETHEREUM": "ETH", "BITCOIN": "BTC"}

# Assumed taker fees (bps) for net-of-fee signals; retail base tiers, indicative only.
CEX_FEE_BPS = {"coinbase": 60.0, "kraken": 40.0, "okx": 10.0, "bitstamp": 30.0, "gemini": 40.0}
DEX_FEE_BPS = 30.0  # typical 0.30% pool fee; gas / price impact not included
MIN_DEX_LIQ_USD = 50_000.0
MAX_VENUE_SPREAD_BPS = 100.0  # venue quotes wider than this are treated as illiquid / stale and dropped
MAX_MID_DEV_BPS = 150.0       # venue mids this far from the cross-venue median are dropped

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


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 and v == v else None


def _r(x: float | None, n: int = 8) -> float | None:
    return None if x is None else float(f"{x:.{n}g}")


def _bps(x: float | None) -> float | None:
    return None if x is None else round(x, 2)


async def _get_json(url: str) -> Any:
    r = await _http().get(url)
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------- CEX loaders
async def _load_coinbase() -> dict[str, dict[str, float]]:
    syms = [s for s in TOKENS if TOKENS[s]["cb"]]
    urls = {s: f"https://api.exchange.coinbase.com/products/{TOKENS[s]['cb']}/ticker" for s in syms}
    urls["_USDT"] = "https://api.exchange.coinbase.com/products/USDT-USD/ticker"
    res = await asyncio.gather(*(_get_json(u) for u in urls.values()), return_exceptions=True)
    out: dict[str, dict[str, float]] = {}
    for s, d in zip(urls, res):
        if isinstance(d, Exception) or not isinstance(d, dict):
            continue
        bid, ask = _f(d.get("bid")), _f(d.get("ask"))
        if bid and ask:
            out[s] = {"bid": bid, "ask": ask, "last": _f(d.get("price")) or (bid + ask) / 2}
    if not any(s in out for s in TOKENS):
        raise RuntimeError("coinbase: no tickers")
    return out


async def _load_kraken() -> dict[str, dict[str, float]]:
    pairs = [TOKENS[s]["kr"] for s in TOKENS] + ["USDTUSD"]
    d = await _get_json("https://api.kraken.com/0/public/Ticker?pair=" + ",".join(pairs))
    if d.get("error"):
        raise RuntimeError(f"kraken: {d['error']}")
    res = d.get("result") or {}
    out: dict[str, dict[str, float]] = {}
    for s in list(TOKENS) + ["_USDT"]:
        key = "USDTUSD" if s == "_USDT" else TOKENS[s]["kr"]
        t = res.get(key)
        if t is None:  # Kraken sometimes renames keys; fall back to altname match
            alt = key.replace("XETHZUSD", "ETHUSD").replace("XXBTZUSD", "XBTUSD")
            t = res.get(alt)
        if not t:
            continue
        bid, ask = _f(t["b"][0]), _f(t["a"][0])
        if bid and ask:
            out[s] = {"bid": bid, "ask": ask, "last": _f(t["c"][0]) or (bid + ask) / 2}
    if not any(s in out for s in TOKENS):
        raise RuntimeError("kraken: no tickers")
    return out


async def _load_okx() -> dict[str, dict[str, float]]:
    d = await _get_json("https://www.okx.com/api/v5/market/tickers?instType=SPOT")
    rows = {t["instId"]: t for t in d.get("data") or []}
    out: dict[str, dict[str, float]] = {}
    for s in TOKENS:
        base = TOKENS[s]["okx"]
        for quote in ("USDT", "USDC"):
            t = rows.get(f"{base}-{quote}")
            if not t:
                continue
            bid, ask = _f(t.get("bidPx")), _f(t.get("askPx"))
            if bid and ask:
                out[s] = {"bid": bid, "ask": ask, "last": _f(t.get("last")) or (bid + ask) / 2, "quote": quote}
                break
    if not out:
        raise RuntimeError("okx: no tickers")
    return out


async def _load_bitstamp() -> dict[str, dict[str, float]]:
    d = await _get_json("https://www.bitstamp.net/api/v2/ticker/")
    rows = {t.get("pair"): t for t in d if isinstance(t, dict)}
    out: dict[str, dict[str, float]] = {}
    for s in TOKENS:
        t = rows.get(TOKENS[s]["bs"] or "")
        if not t:
            continue
        bid, ask = _f(t.get("bid")), _f(t.get("ask"))
        if bid and ask:
            out[s] = {"bid": bid, "ask": ask, "last": _f(t.get("last")) or (bid + ask) / 2}
    if not out:
        raise RuntimeError("bitstamp: no tickers")
    return out


async def _load_gemini() -> dict[str, dict[str, float]]:
    syms = [s for s in TOKENS if TOKENS[s]["gm"]]
    res = await asyncio.gather(*(_get_json(f"https://api.gemini.com/v1/pubticker/{TOKENS[s]['gm']}") for s in syms),
                               return_exceptions=True)
    out: dict[str, dict[str, float]] = {}
    for s, d in zip(syms, res):
        if isinstance(d, Exception) or not isinstance(d, dict):
            continue
        bid, ask = _f(d.get("bid")), _f(d.get("ask"))
        if bid and ask:
            out[s] = {"bid": bid, "ask": ask, "last": _f(d.get("last")) or (bid + ask) / 2}
    if not out:
        raise RuntimeError("gemini: no tickers")
    return out


CEX_LOADERS = {"coinbase": _load_coinbase, "kraken": _load_kraken, "okx": _load_okx,
               "bitstamp": _load_bitstamp, "gemini": _load_gemini}


# ---------------------------------------------------------------- DEX loaders
async def _load_dexscreener() -> dict[str, dict[str, Any]]:
    by_chain: dict[str, list[str]] = {}
    for s, t in TOKENS.items():
        by_chain.setdefault(t["dex"][0], []).append(s)
    chains = list(by_chain)
    res = await asyncio.gather(*(cached_fetch(f"ds:{ch}", f"https://api.dexscreener.com/tokens/v1/{ch}/" + ",".join(TOKENS[s]['dex'][1] for s in by_chain[ch]))
                                 for ch in chains), return_exceptions=True)
    out: dict[str, dict[str, Any]] = {}
    for ch, d in zip(chains, res):
        if isinstance(d, Exception) or not isinstance(d, list):
            continue
        for s in by_chain[ch]:
            addr = TOKENS[s]["dex"][1].lower()
            cands = []
            for p in d:
                if not isinstance(p, dict) or p.get("chainId") != ch:
                    continue
                if ((p.get("baseToken") or {}).get("address") or "").lower() != addr:
                    continue
                px, liq = _f(p.get("priceUsd")), _f((p.get("liquidity") or {}).get("usd")) or 0.0
                if px:
                    cands.append((liq, px, p))
            if not cands:
                continue
            liq, px, p = max(cands, key=lambda c: c[0])
            out[s] = {"price_usd": px, "source": "dexscreener", "chain": ch, "dex": p.get("dexId"),
                      "pair": f"{p['baseToken'].get('symbol')}/{p['quoteToken'].get('symbol')}",
                      "pair_address": p.get("pairAddress"), "liquidity_usd": round(liq, 2),
                      "volume_24h_usd": round(_f((p.get("volume") or {}).get("h24")) or 0.0, 2),
                      "price_change_24h_pct": (p.get("priceChange") or {}).get("h24"), "url": p.get("url"),
                      "low_liquidity": liq < MIN_DEX_LIQ_USD}
    if not out:
        raise RuntimeError("dexscreener: no pairs")
    return out


async def cached_fetch(key: str, url: str) -> Any:
    """Per-chain DexScreener fetch with its own short cache (so one chain failing keeps its last value)."""
    val, _ = await cached(key, lambda: _get_json(url))
    return val


async def _load_llama() -> dict[str, dict[str, Any]]:
    keys = {s: f"{t['dex'][0]}:{t['dex'][1]}" for s, t in TOKENS.items()}
    d = await _get_json("https://coins.llama.fi/prices/current/" + ",".join(keys.values()))
    coins = d.get("coins") or {}
    out = {}
    for s, k in keys.items():
        c = coins.get(k) or next((v for kk, v in coins.items() if kk.lower() == k.lower()), None)
        px = _f((c or {}).get("price"))
        if px:
            out[s] = {"price_usd": px, "source": "defillama", "chain": TOKENS[s]["dex"][0], "dex": None, "pair": None,
                      "pair_address": None, "liquidity_usd": None, "volume_24h_usd": None, "price_change_24h_pct": None,
                      "url": None, "low_liquidity": None, "confidence": c.get("confidence")}
    if not out:
        raise RuntimeError("defillama: no prices")
    return out


# ---------------------------------------------------------------- snapshot
async def snapshot() -> dict[str, Any]:
    val, stale = await cached("snapshot", _load_snapshot)
    return {**val, "stale_cache": stale}


async def _load_snapshot() -> dict[str, Any]:
    names = list(CEX_LOADERS)
    res = await asyncio.gather(*(cached(f"cex:{n}", CEX_LOADERS[n]) for n in names),
                               cached(f"dex:ds", _load_dexscreener), cached("dex:llama", _load_llama),
                               return_exceptions=True)
    errors: list[str] = []
    venues: dict[str, dict[str, dict[str, float]]] = {}
    for n, r in zip(names, res[:len(names)]):
        if isinstance(r, Exception):
            errors.append(f"{n}: {type(r).__name__}: {str(r)[:120]}")
        else:
            venues[n] = r[0]
            if r[1]:
                errors.append(f"{n}: stale cache")
    ds, ll = res[len(names)], res[len(names) + 1]
    ds_map = ds[0] if not isinstance(ds, Exception) else {}
    ll_map = ll[0] if not isinstance(ll, Exception) else {}
    if isinstance(ds, Exception):
        errors.append(f"dexscreener: {type(ds).__name__}: {str(ds)[:120]}")
    if isinstance(ll, Exception):
        errors.append(f"defillama: {type(ll).__name__}: {str(ll)[:120]}")
    if not venues:
        raise RuntimeError("all CEX venues unavailable: " + "; ".join(errors))

    # USDT -> USD conversion for OKX USDT-quoted pairs
    usdt = None
    for n in ("coinbase", "kraken"):
        t = (venues.get(n) or {}).get("_USDT")
        if t:
            usdt = (t["bid"] + t["ask"]) / 2
            break
    usdt = usdt or 1.0

    cex: dict[str, dict[str, dict[str, Any]]] = {}
    excluded: list[str] = []
    for s in TOKENS:
        row = {}
        for n, m in venues.items():
            t = m.get(s)
            if not t:
                continue
            mult = usdt if t.get("quote") == "USDT" else 1.0
            bid, ask = t["bid"] * mult, t["ask"] * mult
            if ask < bid:
                continue
            if (ask - bid) / ((ask + bid) / 2) * 1e4 > MAX_VENUE_SPREAD_BPS:
                excluded.append(f"{n} {s}: bid-ask {((ask - bid) / ((ask + bid) / 2) * 1e4):.0f} bps too wide")
                continue
            row[n] = {"bid": bid, "ask": ask, "mid": (bid + ask) / 2, "quote": t.get("quote", "USD"),
                      "spread_bps": (ask - bid) / ((ask + bid) / 2) * 1e4}
        if len(row) >= 3:  # drop venues whose mid is far from the cross-venue median (stale / bad books)
            med0 = statistics.median([v["mid"] for v in row.values()])
            for n in [n for n, v in row.items() if abs(v["mid"] / med0 - 1) * 1e4 > MAX_MID_DEV_BPS]:
                excluded.append(f"{n} {s}: mid {abs(row[n]['mid'] / med0 - 1) * 1e4:.0f} bps off median")
                del row[n]
        cex[s] = row

    dex: dict[str, dict[str, Any]] = {}
    for s in TOKENS:
        d = ds_map.get(s)
        ref = statistics.median([v["mid"] for v in cex[s].values()]) if cex[s] else None
        if d and ref and abs(d["price_usd"] / ref - 1) > 0.25:
            errors.append(f"dexscreener {s}: price {d['price_usd']} >25% off CEX median {ref:.6g}; ignored")
            d = None
        if not d and ll_map.get(s):
            d = ll_map[s]
        if d:
            dex[s] = d
    if not dex:
        raise RuntimeError("no DEX prices available: " + "; ".join(errors))
    return {"as_of": _now(), "cex": cex, "dex": dex, "venues_ok": sorted(venues), "usdt_usd": usdt, "errors": errors, "excluded_quotes": excluded,
            "dex_source_counts": {"dexscreener": sum(1 for d in dex.values() if d["source"] == "dexscreener"),
                                  "defillama": sum(1 for d in dex.values() if d["source"] == "defillama")}}


# ---------------------------------------------------------------- helpers
def parse_symbol(symbol: str | None) -> str | None:
    if symbol is None or not str(symbol).strip():
        return None
    s = str(symbol).strip().upper().replace("-", "/").split("/")[0]
    s = ALIASES.get(s, s)
    if s not in TOKENS:
        raise LookupError(f"unknown symbol {symbol!r}; supported: {', '.join(TOKENS)}")
    return s


def parse_limit(limit: int | None, default: int = 20) -> int:
    if limit is None:
        return default
    try:
        n = int(limit)
    except (TypeError, ValueError):
        raise LookupError("limit must be an integer") from None
    if n < 1 or n > 100:
        raise LookupError("limit must be between 1 and 100")
    return n


def parse_min_bps(x: float | None) -> float:
    if x is None:
        return 0.0
    try:
        return max(0.0, float(x))
    except (TypeError, ValueError):
        raise LookupError("min_spread_bps must be a number") from None


def _cex_summary(row: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if not row:
        return None
    bb = max(row.items(), key=lambda kv: kv[1]["bid"])
    ba = min(row.items(), key=lambda kv: kv[1]["ask"])
    return {
        "venues": len(row),
        "median_mid": statistics.median([v["mid"] for v in row.values()]),
        "best_bid": bb[1]["bid"], "best_bid_venue": bb[0],
        "best_ask": ba[1]["ask"], "best_ask_venue": ba[0],
        "per_venue": {n: {"bid": _r(v["bid"]), "ask": _r(v["ask"]), "mid": _r(v["mid"]), "quote": v["quote"],
                          "spread_bps": _bps(v["spread_bps"])} for n, v in sorted(row.items())},
    }


def _dex_view(d: dict[str, Any]) -> dict[str, Any]:
    return {k: d.get(k) for k in ("price_usd", "source", "chain", "dex", "pair", "pair_address", "liquidity_usd",
                                  "volume_24h_usd", "price_change_24h_pct", "low_liquidity", "url") if k in d} | {"price_usd": _r(d["price_usd"])}


def _cd_row(s: str, snap: dict[str, Any]) -> dict[str, Any] | None:
    c = _cex_summary(snap["cex"].get(s) or {})
    d = snap["dex"].get(s)
    if not c or not d:
        return None
    dp, med = d["price_usd"], c["median_mid"]
    dis = (dp / med - 1) * 1e4
    direction = "dex_premium" if dis > 0 else "cex_premium" if dis < 0 else "flat"
    # executable legs, net of assumed taker fees
    if dis >= 0:  # buy on CEX at best ask, sell into DEX
        buy_fee = CEX_FEE_BPS.get(c["best_ask_venue"], 40.0)
        gross = (dp / c["best_ask"] - 1) * 1e4
        net = gross - buy_fee - DEX_FEE_BPS
        leg = {"buy_venue": f"cex:{c['best_ask_venue']}", "buy_price": _r(c["best_ask"]), "sell_venue": f"dex:{d.get('dex') or d['source']}",
               "sell_price": _r(dp), "buy_fee_bps": buy_fee, "sell_fee_bps": DEX_FEE_BPS}
    else:  # buy on DEX, sell on CEX at best bid
        sell_fee = CEX_FEE_BPS.get(c["best_bid_venue"], 40.0)
        gross = (c["best_bid"] / dp - 1) * 1e4
        net = gross - sell_fee - DEX_FEE_BPS
        leg = {"buy_venue": f"dex:{d.get('dex') or d['source']}", "buy_price": _r(dp), "sell_venue": f"cex:{c['best_bid_venue']}",
               "sell_price": _r(c["best_bid"]), "buy_fee_bps": DEX_FEE_BPS, "sell_fee_bps": sell_fee}
    low_liq = bool(d.get("low_liquidity"))
    signal = "actionable" if net > 0 and not low_liq and c["venues"] >= 2 else "watch" if net > -10 else "none"
    return {
        "symbol": s, "name": TOKENS[s]["name"],
        "cex_median_mid": _r(med), "cex_best_bid": _r(c["best_bid"]), "cex_best_bid_venue": c["best_bid_venue"],
        "cex_best_ask": _r(c["best_ask"]), "cex_best_ask_venue": c["best_ask_venue"], "cex_venues": c["venues"],
        "cex_per_venue": c["per_venue"],
        "dex": _dex_view(d),
        "dislocation_bps": _bps(dis), "abs_dislocation_bps": _bps(abs(dis)), "direction": direction,
        "dex_vs_best_bid_bps": _bps((dp / c["best_bid"] - 1) * 1e4),
        "dex_vs_best_ask_bps": _bps((dp / c["best_ask"] - 1) * 1e4),
        "arb": {**leg, "gross_executable_bps": _bps(gross), "net_of_fees_bps": _bps(net), "signal": signal},
    }


def _xc_row(s: str, snap: dict[str, Any]) -> dict[str, Any] | None:
    row = snap["cex"].get(s) or {}
    if len(row) < 2:
        return None
    c = _cex_summary(row)
    mids = {n: v["mid"] for n, v in row.items()}
    hi, lo = max(mids, key=mids.get), min(mids, key=mids.get)
    gross_mid = (mids[hi] / mids[lo] - 1) * 1e4
    buy_v, sell_v = c["best_ask_venue"], c["best_bid_venue"]
    execu = (c["best_bid"] / c["best_ask"] - 1) * 1e4 if buy_v != sell_v else min(0.0, (c["best_bid"] / c["best_ask"] - 1) * 1e4)
    if buy_v == sell_v:
        # best bid and best ask on same venue: find best cross-venue pair
        best = None
        for b in row:
            for a in row:
                if a != b:
                    e = (row[b]["bid"] / row[a]["ask"] - 1) * 1e4
                    if best is None or e > best[0]:
                        best = (e, a, b)
        execu, buy_v, sell_v = best
    net = execu - CEX_FEE_BPS.get(buy_v, 40.0) - CEX_FEE_BPS.get(sell_v, 40.0)
    return {
        "symbol": s, "name": TOKENS[s]["name"], "venues": len(row),
        "highest_mid_venue": hi, "highest_mid": _r(mids[hi]), "lowest_mid_venue": lo, "lowest_mid": _r(mids[lo]),
        "gross_mid_spread_bps": _bps(gross_mid),
        "buy_low_venue": buy_v, "buy_ask": _r(row[buy_v]["ask"]),
        "sell_high_venue": sell_v, "sell_bid": _r(row[sell_v]["bid"]),
        "executable_spread_bps": _bps(execu), "net_of_fees_bps": _bps(net),
        "signal": "actionable" if net > 0 else "watch" if execu > 0 else "none",
        "per_venue": c["per_venue"],
    }


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": snap["as_of"], "cex_venues_ok": snap["venues_ok"], "dex_sources": snap["dex_source_counts"],
            "usdt_usd": _r(snap["usdt_usd"], 6), "stale_cache": snap["stale_cache"], "upstream_errors": snap["errors"], "excluded_venue_quotes": snap["excluded_quotes"],
            "tokens_tracked": list(TOKENS)}


FEES_NOTE = ("Net-of-fee figures subtract assumed retail taker fees (bps): " +
             ", ".join(f"{k} {v:g}" for k, v in CEX_FEE_BPS.items()) +
             f", DEX pool {DEX_FEE_BPS:g}; DEX gas, price impact, withdrawal/transfer costs and latency are not included. "
             "Cross-venue arbs also require pre-funded inventory on both venues.")


# ---------------------------------------------------------------- routes
async def cex_dex_spreads(symbol: str | None = None, min_spread_bps: float | None = None, limit: int | None = None) -> dict[str, Any]:
    sym, mn, lim = parse_symbol(symbol), parse_min_bps(min_spread_bps), parse_limit(limit)
    snap = await snapshot()
    syms = [sym] if sym else list(TOKENS)
    rows = [r for r in (_cd_row(s, snap) for s in syms) if r]
    missing = [s for s in syms if not any(r["symbol"] == s for r in rows)]
    if sym and not rows:
        raise RuntimeError(f"no CEX or DEX price available for {sym}")
    rows = [r for r in rows if r["abs_dislocation_bps"] >= mn]
    rows.sort(key=lambda r: -r["abs_dislocation_bps"])
    total = len(rows)
    rows = rows[:lim]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    act = [r for r in rows if r["arb"]["signal"] == "actionable"]
    top = rows[0] if rows else None
    summary = (f"{total} token(s) with CEX-vs-DEX data" + (f" and |dislocation| >= {mn:g} bps" if mn else "") +
               (f"; largest dislocation {top['symbol']} {top['dislocation_bps']:+g} bps ({top['direction']}), net-of-fee {top['arb']['net_of_fees_bps']:+g} bps" if top else "") +
               f"; {len(act)} actionable after assumed fees.")
    return {**_meta(snap), "filters": {"symbol": sym, "min_spread_bps": mn, "limit": lim},
            "count": len(rows), "matched": total, "missing": missing,
            "actionable_count": len(act), "spreads": rows, "summary": summary, "fee_assumptions": FEES_NOTE,
            "methodology": "dislocation_bps = (DEX top-liquidity pool price / median CEX mid - 1) * 1e4; direction dex_premium = DEX above CEX. "
                           "Executable arb uses the CEX best ask (buy on CEX, sell on DEX) or best bid (buy on DEX, sell on CEX). "
                           "DEX price = DexScreener tokens/v1 top-liquidity pair for the canonical token on its home chain; DeFiLlama coins fallback."}


async def cross_cex_arb(symbol: str | None = None, min_spread_bps: float | None = None, limit: int | None = None) -> dict[str, Any]:
    sym, mn, lim = parse_symbol(symbol), parse_min_bps(min_spread_bps), parse_limit(limit)
    snap = await snapshot()
    syms = [sym] if sym else list(TOKENS)
    rows = [r for r in (_xc_row(s, snap) for s in syms) if r]
    missing = [s for s in syms if not any(r["symbol"] == s for r in rows)]
    if sym and not rows:
        raise RuntimeError(f"fewer than two CEX venues available for {sym}")
    rows = [r for r in rows if r["gross_mid_spread_bps"] >= mn]
    rows.sort(key=lambda r: (-r["executable_spread_bps"], -r["gross_mid_spread_bps"]))
    total = len(rows)
    rows = rows[:lim]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    act = [r for r in rows if r["signal"] == "actionable"]
    pos = [r for r in rows if r["executable_spread_bps"] > 0]
    top = rows[0] if rows else None
    summary = (f"{total} token(s) quoted on 2+ CEXs" + (f" with gross spread >= {mn:g} bps" if mn else "") +
               (f"; best executable cross-CEX spread {top['symbol']} buy {top['buy_low_venue']} @ {top['buy_ask']} / sell {top['sell_high_venue']} @ {top['sell_bid']} = {top['executable_spread_bps']:+g} bps (net {top['net_of_fees_bps']:+g})" if top else "") +
               f"; {len(pos)} with positive executable spread, {len(act)} actionable after assumed fees.")
    return {**_meta(snap), "filters": {"symbol": sym, "min_spread_bps": mn, "limit": lim},
            "count": len(rows), "matched": total, "missing": missing,
            "positive_executable_count": len(pos), "actionable_count": len(act), "opportunities": rows,
            "summary": summary, "fee_assumptions": FEES_NOTE,
            "methodology": "gross_mid_spread_bps = highest venue mid / lowest venue mid - 1. executable_spread_bps = highest bid on one venue / lowest ask on a different venue - 1 "
                           "(what a taker could actually capture before fees). OKX USDT pairs are converted to USD with USDT-USD."}


async def execution_venue_brief(symbol: str | None = None) -> dict[str, Any]:
    sym = parse_symbol(symbol)
    snap = await snapshot()
    syms = [sym] if sym else list(TOKENS)
    per = []
    for s in syms:
        c = _cex_summary(snap["cex"].get(s) or {})
        d = snap["dex"].get(s)
        if not c:
            continue
        row = snap["cex"][s]
        bb_v, bb_q = min(row.items(), key=lambda kv: kv[1]["ask"])
        bs_v, bs_q = max(row.items(), key=lambda kv: kv[1]["bid"])
        bb, bb_px = f"cex:{bb_v}", bb_q["ask"]
        bs, bs_px = f"cex:{bs_v}", bs_q["bid"]
        dex_ok = bool(d) and not d.get("low_liquidity")
        if dex_ok and d["price_usd"] < bb_px:
            bb, bb_px = f"dex:{d.get('dex') or d['source']}", d["price_usd"]
        if dex_ok and d["price_usd"] > bs_px:
            bs, bs_px = f"dex:{d.get('dex') or d['source']}", d["price_usd"]
        # fee-adjusted view (assumed retail taker fees)
        buys = {f"cex:{n}": v["ask"] * (1 + CEX_FEE_BPS.get(n, 40.0) / 1e4) for n, v in row.items()}
        sells = {f"cex:{n}": v["bid"] * (1 - CEX_FEE_BPS.get(n, 40.0) / 1e4) for n, v in row.items()}
        if dex_ok:
            buys[f"dex:{d.get('dex') or d['source']}"] = d["price_usd"] * (1 + DEX_FEE_BPS / 1e4)
            sells[f"dex:{d.get('dex') or d['source']}"] = d["price_usd"] * (1 - DEX_FEE_BPS / 1e4)
        fb, fs = min(buys, key=buys.get), max(sells, key=sells.get)
        cd = _cd_row(s, snap)
        xc = _xc_row(s, snap)
        per.append({
            "symbol": s, "name": TOKENS[s]["name"],
            "best_buy": {"venue": bb, "price": _r(bb_px), "venue_type": bb.split(":")[0]},
            "best_sell": {"venue": bs, "price": _r(bs_px), "venue_type": bs.split(":")[0]},
            "best_buy_fee_adjusted": {"venue": fb, "effective_price_incl_fee": _r(buys[fb]),
                         "savings_vs_next_bps": _bps((sorted(buys.values())[1] / buys[fb] - 1) * 1e4) if len(buys) > 1 else None},
            "best_sell_fee_adjusted": {"venue": fs, "effective_price_incl_fee": _r(sells[fs]),
                          "gain_vs_next_bps": _bps((sells[fs] / sorted(sells.values(), reverse=True)[1] - 1) * 1e4) if len(sells) > 1 else None},
            "cex_median_mid": _r(c["median_mid"]), "cex_venues": c["venues"],
            "dex": _dex_view(d) if d else None,
            "cex_dex_dislocation_bps": cd["dislocation_bps"] if cd else None,
            "cex_dex_direction": cd["direction"] if cd else None,
            "cex_dex_arb": cd["arb"] if cd else None,
            "cross_cex": {k: xc[k] for k in ("buy_low_venue", "buy_ask", "sell_high_venue", "sell_bid", "gross_mid_spread_bps",
                                             "executable_spread_bps", "net_of_fees_bps", "signal")} if xc else None,
        })
    if not per:
        raise RuntimeError("no CEX prices available")
    disl = sorted([p for p in per if p["cex_dex_dislocation_bps"] is not None], key=lambda p: -abs(p["cex_dex_dislocation_bps"]))
    actionable = [p["symbol"] for p in per if (p["cex_dex_arb"] or {}).get("signal") == "actionable" or (p["cross_cex"] or {}).get("signal") == "actionable"]
    dex_buy = sum(1 for p in per if p["best_buy"]["venue"].startswith("dex:"))
    dex_sell = sum(1 for p in per if p["best_sell"]["venue"].startswith("dex:"))
    scope = f"{sym}" if sym else f"{len(per)} tracked tokens"
    lines = [f"Execution venue brief for {scope} ({len(snap['venues_ok'])} CEX venues live: {', '.join(snap['venues_ok'])})."]
    if sym:
        p = per[0]
        lines.append(f"Best place to buy {sym} (lowest ask / DEX price): {p['best_buy']['venue']} @ {_r(p['best_buy']['price'])} USD; fee-adjusted: {p['best_buy_fee_adjusted']['venue']}. "
                     f"Best place to sell (highest bid / DEX price): {p['best_sell']['venue']} @ {_r(p['best_sell']['price'])} USD; fee-adjusted: {p['best_sell_fee_adjusted']['venue']}.")
        if p["cex_dex_dislocation_bps"] is not None:
            lines.append(f"CEX-vs-DEX dislocation {p['cex_dex_dislocation_bps']:+g} bps ({p['cex_dex_direction']}); arb signal {p['cex_dex_arb']['signal']} (net {p['cex_dex_arb']['net_of_fees_bps']:+g} bps).")
        if p["cross_cex"]:
            x = p["cross_cex"]
            lines.append(f"Cross-CEX: buy {x['buy_low_venue']} / sell {x['sell_high_venue']} executable {x['executable_spread_bps']:+g} bps (net {x['net_of_fees_bps']:+g}).")
    else:
        lines.append(f"DEX beats every CEX ask as the cheapest buy venue for {dex_buy} token(s) and beats every CEX bid as the best sell venue for {dex_sell} token(s); "
                     "CEX venues win the rest (before fees).")
        if disl:
            lines.append("Largest CEX-vs-DEX dislocations: " + "; ".join(
                f"{p['symbol']} {p['cex_dex_dislocation_bps']:+g} bps ({p['cex_dex_direction']}, net {p['cex_dex_arb']['net_of_fees_bps']:+g})" for p in disl[:3]) + ".")
        xc = sorted([p for p in per if p["cross_cex"]], key=lambda p: -p["cross_cex"]["executable_spread_bps"])
        if xc:
            lines.append("Best cross-CEX executable spreads: " + "; ".join(
                f"{p['symbol']} buy {p['cross_cex']['buy_low_venue']} / sell {p['cross_cex']['sell_high_venue']} {p['cross_cex']['executable_spread_bps']:+g} bps" for p in xc[:3]) + ".")
        lines.append(f"Actionable after assumed fees: {', '.join(actionable) if actionable else 'none'}.")
    return {**_meta(snap), "scope": sym or "market-wide", "tokens": per,
            "largest_cex_dex_dislocations": [{"symbol": p["symbol"], "dislocation_bps": p["cex_dex_dislocation_bps"],
                                              "direction": p["cex_dex_direction"], "net_of_fees_bps": p["cex_dex_arb"]["net_of_fees_bps"],
                                              "signal": p["cex_dex_arb"]["signal"]} for p in disl[:5]],
            "actionable_symbols": actionable,
            "venue_preference": {"dex_best_buy_count": dex_buy, "dex_best_sell_count": dex_sell, "tokens": len(per)},
            "agent_brief": " ".join(lines), "fee_assumptions": FEES_NOTE,
            "methodology": "Best buy/sell venue = lowest ask (buy) / highest bid (sell) across CEXs compared with the DEX pool price; fee-adjusted variants add assumed taker / pool fees. "
                           "Low-liquidity DEX pools (< $50k) are excluded from venue recommendations. Informational only, not trading advice."}
