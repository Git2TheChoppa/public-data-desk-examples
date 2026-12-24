"""DeFi restaking TVL / market share, LRT pegs vs canonical redemption rates, and LRT yields for restaking-lrt-intel.

All upstream sources are public, unauthenticated endpoints (zero paid keys):
- DefiLlama protocols: https://api.llama.fi/protocols (TVL, 1d/7d change, chain breakdown) - JSON API only, no HTML scraping
- DefiLlama coins: https://coins.llama.fi/prices/current/... (ETH + LRT USD prices)
- Ethereum mainnet JSON-RPC eth_call: https://ethereum-rpc.publicnode.com (fallback https://cloudflare-eth.com)
  canonical rates: weETH.getRate(), pufETH.convertToAssets(1e18), rswETH.getRate(),
  Kelp LRTOracle.rsETHPrice(), Renzo RestakeManager.calculateTVLs() total TVL / ezETH.totalSupply()
- DefiLlama yields: https://yields.llama.fi/pools (LRT APYs + Lido stETH benchmark)
- Coinbase: https://api.coinbase.com/v2/prices/ETH-USD/spot (ETH/USD fallback)
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "restaking-lrt-intel/1.0 (+x402)", "Accept": "application/json"}

TTL = 90.0
TIMEOUT = 12.0
WAD = 10**18
_WAD_ARG = hex(WAD)[2:].rjust(64, "0")

LRT_ADDR = {
    "weETH": "0xCd5fE23C85820F7B72D0926FC9b05b43E359b7ee",
    "ezETH": "0xbf5495Efe5DB9ce00f80364C8B423567e58d2110",
    "rsETH": "0xA1290d69c65A6Fe4DF752f95823fae25cB99e5A7",
    "pufETH": "0xD9A442856C234a39a81a089C06451EBAa4306a72",
    "rswETH": "0xFAe103DC9cf190eD75350761e95403b7b8aFa6c0",
}
STETH_ADDR = "0xae7ab96520DE3A18E5e111B5EaAb095312D7fE84"
PRICE_KEYS = {s: "ethereum:" + a.lower() for s, a in LRT_ADDR.items()}
PRICES_URL = ("https://coins.llama.fi/prices/current/"
              + ",".join(list(PRICE_KEYS.values()) + ["coingecko:ethereum", "ethereum:" + STETH_ADDR.lower()]))
CB_PRICE_URL = "https://api.coinbase.com/v2/prices/ETH-USD/spot"
YIELDS_URL = "https://yields.llama.fi/pools"
PROTOCOLS_URL = "https://api.llama.fi/protocols"
RPCS = [("eth_rpc_publicnode", "https://ethereum-rpc.publicnode.com"),
        ("eth_rpc_cloudflare", "https://cloudflare-eth.com")]

KELP_ORACLE = "0x349A73444b1a310BAe67ef67973022020d70020d"
RENZO_RESTAKE_MANAGER = "0x74a09653A083691711cF8215a6ab074BB4e99ef5"

ISSUERS = {"weETH": "ether.fi", "ezETH": "Renzo", "rsETH": "Kelp DAO", "pufETH": "Puffer", "rswETH": "Swell"}
RATE_METHODS = {
    "weETH": "weETH.getRate()",
    "ezETH": "Renzo RestakeManager.calculateTVLs() totalTVL / ezETH.totalSupply()",
    "rsETH": "Kelp LRTOracle.rsETHPrice()",
    "pufETH": "pufETH.convertToAssets(1e18)",
    "rswETH": "rswETH.getRate()",
}
YIELD_MAP = {
    "weETH": ("ether.fi-stake", "WEETH"),
    "ezETH": ("renzo", "EZETH"),
    "rsETH": ("kelp", "RSETH"),
    "pufETH": ("puffer-stake", "PUFETH"),
    "rswETH": ("swell-liquid-restaking", "RSWETH"),
}
LIDO_YIELD = ("lido", "STETH")

BASE_PROTOCOLS = {
    "eigencloud": ("EigenLayer (EigenCloud)", "base_restaking"),
    "symbiotic": ("Symbiotic", "base_restaking"),
    "opengdp-shared-security": ("Karak (OpenGDP Shared Security)", "base_restaking"),
}
LRT_PROTOCOLS = {
    "ether.fi-stake": ("Ether.fi", "liquid_restaking"),
    "kelp": ("Kelp DAO", "liquid_restaking"),
    "renzo": ("Renzo", "liquid_restaking"),
    "puffer-stake": ("Puffer", "liquid_restaking"),
    "swell-liquid-restaking": ("Swell", "liquid_restaking"),
    "mellow-restaking": ("Mellow", "liquid_restaking"),
    "bedrock-unieth": ("Bedrock", "liquid_restaking"),
}

DEPEG_BPS = 20.0

_cache: dict[str, tuple[float, Any]] = {}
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


# ---------------------------------------------------------------- transport

async def _get_json(url: str) -> Any:
    r = await _http().get(url)
    r.raise_for_status()
    return r.json()


async def _rpc_call(url: str, method: str, params: list[Any]) -> Any:
    r = await _http().post(url, content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}),
                           headers={"Content-Type": "application/json"})
    r.raise_for_status()
    d = r.json()
    if not isinstance(d, dict) or not d.get("result") or d.get("result") == "0x":
        raise RuntimeError(f"{method} rpc error: {str((d or {}).get('error') if isinstance(d, dict) else d)[:120]}")
    return d["result"]


async def _eth_call_any(to: str, data: str, label: str) -> tuple[str, str, list[str]]:
    errs: list[str] = []
    for name, url in RPCS:
        try:
            return await _rpc_call(url, "eth_call", [{"to": to, "data": data}, "latest"]), name, errs
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{name}.{label}: {type(exc).__name__}: {str(exc)[:100]}")
    raise RuntimeError("; ".join(errs))


async def _src(key: str, loader: Callable[[], Awaitable[Any]], ttl: float = TTL) -> tuple[str, Any, bool, str | None]:
    try:
        val, stale = await cached(key, loader, ttl)
        return key, val, stale, None
    except Exception as exc:  # noqa: BLE001
        msg = " ".join(str(exc).split())[:200] if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {str(exc)[:160]}"
        return key, None, False, f"{key}: {msg}"


# ---------------------------------------------------------------- loaders

async def _load_prices() -> dict[str, Any]:
    d = await _get_json(PRICES_URL)
    coins = (d or {}).get("coins") or {}
    out: dict[str, Any] = {"tokens": {}}
    for sym, key in PRICE_KEYS.items():
        c = coins.get(key) or coins.get("ethereum:" + LRT_ADDR[sym])
        if c and _num(c.get("price")):
            out["tokens"][sym] = float(c["price"])
    st = coins.get("ethereum:" + STETH_ADDR.lower())
    if st and _num(st.get("price")):
        out["steth_usd"] = float(st["price"])
    eth = coins.get("coingecko:ethereum")
    if eth and _num(eth.get("price")):
        out["eth_usd"] = float(eth["price"])
    if not out["tokens"]:
        raise RuntimeError("no LRT prices returned")
    return out


async def _load_cb_eth() -> float:
    d = await _get_json(CB_PRICE_URL)
    return float(d["data"]["amount"])


def _plausible(v: float) -> float:
    if not (0.5 < v < 5.0):
        raise RuntimeError(f"implausible rate {v}")
    return v


async def _rate_simple(sym: str, to: str, data: str) -> tuple[str, float | None, str | None, dict[str, Any], list[str]]:
    try:
        res, rpc, errs = await _eth_call_any(to, data, sym)
        return sym, _plausible(int(res[:66], 16) / WAD), rpc, {}, errs
    except Exception as exc:  # noqa: BLE001
        return sym, None, None, {}, [str(exc)[:240]]


async def _rate_ezeth() -> tuple[str, float | None, str | None, dict[str, Any], list[str]]:
    try:
        (tvl_res, rpc1, e1), (sup_res, rpc2, e2) = await asyncio.gather(
            _eth_call_any(RENZO_RESTAKE_MANAGER, "0xff9969cd", "ezETH.calculateTVLs"),
            _eth_call_any(LRT_ADDR["ezETH"], "0x18160ddd", "ezETH.totalSupply"))
        h = tvl_res[2:]
        words = [int(h[i:i + 64], 16) for i in range(0, len(h) - len(h) % 64, 64)]
        if len(words) < 3:
            raise RuntimeError("calculateTVLs: short return")
        total_tvl = words[2] / WAD
        supply = int(sup_res[:66], 16) / WAD
        if supply <= 0:
            raise RuntimeError("ezETH totalSupply is zero")
        return "ezETH", _plausible(total_tvl / supply), rpc1 if rpc1 == rpc2 else f"{rpc1}+{rpc2}", \
            {"protocol_total_tvl_eth": round(total_tvl, 4), "ezeth_total_supply": round(supply, 4)}, e1 + e2
    except Exception as exc:  # noqa: BLE001
        return "ezETH", None, None, {}, [str(exc)[:240]]


async def _load_rates() -> dict[str, Any]:
    res = await asyncio.gather(
        _rate_simple("weETH", LRT_ADDR["weETH"], "0x679aefce"),
        _rate_ezeth(),
        _rate_simple("rsETH", KELP_ORACLE, "0xb4b46434"),
        _rate_simple("pufETH", LRT_ADDR["pufETH"], "0x07a2d13a" + _WAD_ARG),
        _rate_simple("rswETH", LRT_ADDR["rswETH"], "0x679aefce"),
    )
    rates = {s: v for s, v, _, _, _ in res if v is not None}
    rpcs = sorted({n for _, v, n, _, _ in res if v is not None})
    details = {s: d for s, v, _, d, _ in res if v is not None and d}
    errs = [e for _, v, _, _, es in res for e in es]
    if not rates:
        raise RuntimeError("; ".join(errs)[:240] or "all eth_call failed")
    return {"rates": rates, "rpcs": rpcs, "errors": errs, "details": details}


async def _load_yields() -> dict[str, Any]:
    d = await _get_json(YIELDS_URL)
    pools = (d or {}).get("data") or []
    out: dict[str, Any] = {}
    want: dict[tuple[str, str], list[str]] = {}
    for sym, k in YIELD_MAP.items():
        want.setdefault(k, []).append(sym)
    want[LIDO_YIELD] = ["stETH_benchmark"]
    for x in pools:
        if x.get("chain") != "Ethereum":
            continue
        k = (x.get("project"), str(x.get("symbol", "")).upper())
        if k in want and x.get("poolMeta") in (None, ""):
            for sym in want[k]:
                prev = out.get(sym)
                if prev and (prev.get("tvl_usd") or 0) >= (_num(x.get("tvlUsd")) or 0):
                    continue
                out[sym] = {"project": x.get("project"), "symbol": x.get("symbol"), "pool_id": x.get("pool"),
                            "apy_pct": _num(x.get("apy")), "apy_base_pct": _num(x.get("apyBase")),
                            "apy_reward_pct": _num(x.get("apyReward")), "apy_mean_30d_pct": _num(x.get("apyMean30d")),
                            "tvl_usd": _num(x.get("tvlUsd"))}
    if not out:
        raise RuntimeError("no matching LRT pools in yields.llama.fi")
    return out


def _chains(ct: dict[str, Any] | None) -> dict[str, float]:
    out = {}
    for k, v in (ct or {}).items():
        if "-" in k or k in ("staking", "borrowed", "pool2", "offers", "treasury"):
            continue
        n = _num(v)
        if n and n > 0:
            out[k] = n
    return dict(sorted(out.items(), key=lambda kv: kv[1], reverse=True))


async def _load_protocols() -> dict[str, Any]:
    d = await _get_json(PROTOCOLS_URL)
    if not isinstance(d, list):
        raise RuntimeError("unexpected protocols payload")
    out: dict[str, Any] = {}
    for x in d:
        slug = x.get("slug")
        if slug in BASE_PROTOCOLS or slug in LRT_PROTOCOLS:
            out[slug] = {"name": x.get("name"), "category": x.get("category"), "tvl_usd": _num(x.get("tvl")),
                         "change_1d_pct": _num(x.get("change_1d")), "change_7d_pct": _num(x.get("change_7d")),
                         "chains": _chains(x.get("chainTvls")), "previous_names": x.get("previousNames") or []}
    if not any(s in out for s in BASE_PROTOCOLS) and not any(s in out for s in LRT_PROTOCOLS):
        raise RuntimeError("no tracked restaking protocols found")
    return out


# ---------------------------------------------------------------- snapshot

PEG_KEYS = ["prices", "onchain_rates", "yields", "coinbase_eth"]
TVL_KEYS = ["protocols"]


async def _gather(keys: list[str]) -> dict[str, Any]:
    loaders: dict[str, Callable[[], Awaitable[Any]]] = {
        "prices": _load_prices, "coinbase_eth": _load_cb_eth, "onchain_rates": _load_rates,
        "yields": _load_yields, "protocols": _load_protocols,
    }
    res = await asyncio.gather(*[_src(k, loaders[k]) for k in keys])
    snap: dict[str, Any] = {"data": {}, "sources_ok": [], "upstream_errors": [], "stale_sources": []}
    for key, val, stale, err in res:
        if val is not None:
            snap["data"][key] = val
            snap["sources_ok"].append(key)
            if stale:
                snap["stale_sources"].append(key)
        if err:
            snap["upstream_errors"].append(err)
    rates = snap["data"].get("onchain_rates")
    if rates:
        snap["upstream_errors"].extend(rates.get("errors") or [])
        if len(rates["rates"]) < len(LRT_ADDR):
            snap["upstream_errors"].append("onchain_rates: missing " + ",".join(s for s in LRT_ADDR if s not in rates["rates"]))
    return snap


def _eth_usd(snap: dict[str, Any]) -> tuple[float | None, str | None]:
    p = snap["data"].get("prices") or {}
    if p.get("eth_usd"):
        return p["eth_usd"], "defillama_coins"
    cb = snap["data"].get("coinbase_eth")
    if cb:
        return cb, "coinbase"
    return None, None


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": _now(), "sources_ok": sorted(snap["sources_ok"]), "upstream_errors": snap["upstream_errors"],
            "stale_cache": bool(snap["stale_sources"]), "stale_sources": sorted(snap["stale_sources"])}


def _hhi_label(h: float | None) -> str:
    if h is None:
        return "unknown"
    return "highly_concentrated" if h >= 2500 else ("moderately_concentrated" if h >= 1500 else "unconcentrated")


# ---------------------------------------------------------------- TVL & share

def _layer(plist: dict[str, Any], mapping: dict[str, tuple[str, str]]) -> dict[str, Any]:
    rows = []
    for slug, (name, layer) in mapping.items():
        p = plist.get(slug)
        if not p:
            continue
        chains = p.get("chains") or {}
        total_chain = sum(chains.values())
        rows.append({
            "protocol": name, "slug": slug, "defillama_name": p.get("name"), "defillama_category": p.get("category"),
            "layer": layer,
            "tvl_usd": _r(p.get("tvl_usd"), 0),
            "tvl_change_1d_pct": _r(p.get("change_1d_pct"), 2),
            "tvl_change_7d_pct": _r(p.get("change_7d_pct"), 2),
            "chain_breakdown": [{"chain": c, "tvl_usd": _r(v, 0), "pct": _r(v / total_chain * 100, 2) if total_chain else None}
                                for c, v in list(chains.items())[:8]],
        })
    rows.sort(key=lambda r: r["tvl_usd"] or 0, reverse=True)
    total = sum(r["tvl_usd"] or 0 for r in rows)
    for r in rows:
        r["market_share_pct"] = _r((r["tvl_usd"] or 0) / total * 100, 2) if total else None
    shares = [r["market_share_pct"] or 0 for r in rows]
    hhi = sum(s * s for s in shares) if total else None
    top3 = sum(sorted(shares, reverse=True)[:3]) if total else None

    def wavg(field: str) -> float | None:
        num = sum((r["tvl_usd"] or 0) * r[field] for r in rows if r[field] is not None)
        den = sum((r["tvl_usd"] or 0) for r in rows if r[field] is not None)
        return _r(num / den, 2) if den else None
    return {
        "protocols": rows,
        "total_tvl_usd": _r(total, 0),
        "tvl_weighted_change_1d_pct": wavg("tvl_change_1d_pct"),
        "tvl_weighted_change_7d_pct": wavg("tvl_change_7d_pct"),
        "leader": rows[0]["protocol"] if rows else None,
        "leader_share_pct": rows[0]["market_share_pct"] if rows else None,
        "top3_share_pct": _r(top3, 2),
        "hhi": _r(hhi, 0),
        "hhi_label": _hhi_label(hhi),
        "missing_protocols": [mapping[s][0] for s in mapping if s not in plist],
    }


def _tvl_block(snap: dict[str, Any]) -> dict[str, Any]:
    plist = snap["data"].get("protocols") or {}
    base = _layer(plist, BASE_PROTOCOLS)
    lrt = _layer(plist, LRT_PROTOCOLS)
    return {
        "base_restaking": base,
        "liquid_restaking": lrt,
        "notes": [
            "TVL, 1d/7d change and chain breakdown come from DefiLlama /protocols (USD; changes include ETH/USD price moves).",
            "Market share is within each layer (base restaking vs liquid restaking). LRT deposits are largely restaked into base "
            "layers such as EigenLayer, so the two layers overlap and must not be summed.",
            "EigenLayer is tracked via DefiLlama slug 'eigencloud' (EigenCloud); Karak via 'opengdp-shared-security' "
            "(OpenGDP Shared Security, formerly Karak).",
            "HHI = sum of squared market-share percentages (0-10000): <1500 unconcentrated, 1500-2500 moderate, >2500 highly concentrated.",
        ],
    }


def _tvl_summary(b: dict[str, Any]) -> str:
    base, lrt = b["base_restaking"], b["liquid_restaking"]
    parts = []
    if base["leader"]:
        parts.append(f"Base restaking TVL ${base['total_tvl_usd']:,.0f} (7d {base['tvl_weighted_change_7d_pct']}%); leader "
                     f"{base['leader']} {base['leader_share_pct']}%, HHI {base['hhi']:.0f} ({base['hhi_label']}).")
    if lrt["leader"]:
        parts.append(f"LRT TVL ${lrt['total_tvl_usd']:,.0f} (7d {lrt['tvl_weighted_change_7d_pct']}%); leader {lrt['leader']} "
                     f"{lrt['leader_share_pct']}%, top-3 {lrt['top3_share_pct']}%, HHI {lrt['hhi']:.0f} ({lrt['hhi_label']}).")
    return " ".join(parts) or "Restaking TVL unavailable."


async def restaking_tvl_share() -> dict[str, Any]:
    snap = await _gather(TVL_KEYS)
    if "protocols" not in snap["data"]:
        raise RuntimeError("restaking protocol TVL unavailable: " + "; ".join(snap["upstream_errors"]))
    b = _tvl_block(snap)
    return {**_meta(snap), **b, "summary": _tvl_summary(b)}


# ---------------------------------------------------------------- LRT pegs & yields

def _pegs_block(snap: dict[str, Any]) -> dict[str, Any]:
    prices = snap["data"].get("prices") or {}
    toks = prices.get("tokens") or {}
    rates = (snap["data"].get("onchain_rates") or {}).get("rates") or {}
    yields = snap["data"].get("yields") or {}
    eth, eth_src = _eth_usd(snap)
    lido = yields.get("stETH_benchmark") or {}
    lido_apy = lido.get("apy_pct")
    rows = []
    for sym in LRT_ADDR:
        px = toks.get(sym)
        canon = rates.get(sym)
        mkt = (px / eth) if (px and eth) else None
        disc = ((mkt / canon) - 1) * 10000 if (mkt and canon) else None
        if disc is not None:
            basis = "market ratio vs canonical on-chain redemption rate"
        elif mkt:
            basis = "canonical rate unavailable: market ratio vs 1 ETH only (not a depeg measure for accruing LRTs)"
        else:
            basis = None
        if disc is None:
            flag = "unknown"
        elif disc <= -DEPEG_BPS:
            flag = "discount_depeg_watch"
        elif disc >= DEPEG_BPS:
            flag = "premium_watch"
        else:
            flag = "near_peg"
        y = yields.get(sym) or {}
        apy = y.get("apy_pct")
        rows.append({
            "token": sym, "issuer": ISSUERS[sym], "address": LRT_ADDR[sym],
            "price_usd": _r(px, 4),
            "market_ratio_vs_eth": _r(mkt, 6),
            "market_premium_vs_1_eth_bps": _r((mkt - 1) * 10000, 2) if mkt else None,
            "canonical_redemption_rate_eth": _r(canon, 6),
            "canonical_rate_method": RATE_METHODS[sym] if canon else "unavailable (eth_call failed)",
            "discount_premium_vs_redemption_bps": _r(disc, 2),
            "peg_basis": basis,
            "flag": flag,
            "apy_pct": _r(apy, 3),
            "apy_base_pct": _r(y.get("apy_base_pct"), 3),
            "apy_reward_pct": _r(y.get("apy_reward_pct"), 3),
            "apy_mean_30d_pct": _r(y.get("apy_mean_30d_pct"), 3),
            "apy_spread_vs_lido_steth_bps": _r((apy - lido_apy) * 100, 1) if (apy is not None and lido_apy is not None) else None,
            "apy_source_pool": ({"project": y.get("project"), "symbol": y.get("symbol"), "pool_id": y.get("pool_id")} if y else None),
        })
    apys = {r["token"]: r["apy_pct"] for r in rows if r["apy_pct"] is not None}
    leader = max(apys, key=apys.get) if apys else None
    lag = min(apys, key=apys.get) if apys else None
    with_disc = [r for r in rows if r["discount_premium_vs_redemption_bps"] is not None]
    worst = min(with_disc, key=lambda r: r["discount_premium_vs_redemption_bps"]) if with_disc else None
    biggest = max(with_disc, key=lambda r: abs(r["discount_premium_vs_redemption_bps"])) if with_disc else None
    steth_px = prices.get("steth_usd")
    return {
        "eth_price_usd": _r(eth, 4), "eth_price_source": eth_src,
        "steth_price_usd": _r(steth_px, 4),
        "steth_market_ratio_vs_eth": _r(steth_px / eth, 6) if (steth_px and eth) else None,
        "onchain_rate_rpcs": (snap["data"].get("onchain_rates") or {}).get("rpcs"),
        "onchain_rate_details": (snap["data"].get("onchain_rates") or {}).get("details") or {},
        "tokens": rows,
        "lido_steth_benchmark": ({"apy_pct": _r(lido_apy, 3), "apy_mean_30d_pct": _r(lido.get("apy_mean_30d_pct"), 3),
                                  "pool_id": lido.get("pool_id")} if lido else None),
        "yield_summary": {"leader": leader, "leader_apy_pct": apys.get(leader) if leader else None,
                          "lowest": lag, "lowest_apy_pct": apys.get(lag) if lag else None,
                          "spread_bps": _r((apys[leader] - apys[lag]) * 100, 1) if leader and lag else None,
                          "leader_spread_vs_lido_steth_bps": (_r((apys[leader] - lido_apy) * 100, 1)
                                                              if leader and lido_apy is not None else None)},
        "largest_discount": ({"token": worst["token"], "bps": worst["discount_premium_vs_redemption_bps"]} if worst else None),
        "largest_deviation": ({"token": biggest["token"], "bps": biggest["discount_premium_vs_redemption_bps"]} if biggest else None),
        "depeg_watch_threshold_bps": DEPEG_BPS,
        "notes": [
            "LRTs are exchange-rate accruing: their market ratio vs ETH is normally above 1.0, so the peg measure is "
            "market ratio / canonical on-chain redemption rate, in bps.",
            "discount_premium_vs_redemption_bps < 0 means the secondary market trades below the protocol redemption/exchange rate.",
            "ezETH canonical rate is derived as Renzo RestakeManager total TVL (ETH) / ezETH total supply.",
            "Prices are DefiLlama aggregated prices (not executable quotes); small deviations can reflect aggregation lag.",
            "APY spread vs Lido stETH is in bps of APY (1 percentage point = 100 bps).",
        ],
    }


def _pegs_summary(b: dict[str, Any]) -> str:
    parts = [f"{r['token']} {r['discount_premium_vs_redemption_bps']:+.1f} bps" for r in b["tokens"]
             if r["discount_premium_vs_redemption_bps"] is not None]
    s = "LRT market vs canonical redemption: " + (", ".join(parts) if parts else "unavailable") + "."
    ys = b["yield_summary"]
    if ys["leader"]:
        s += f" Yield leader {ys['leader']} at {ys['leader_apy_pct']}%"
        if ys.get("leader_spread_vs_lido_steth_bps") is not None:
            s += f" ({ys['leader_spread_vs_lido_steth_bps']:+.1f} bps vs Lido stETH)"
        s += "."
    w = [r["token"] for r in b["tokens"] if r["flag"] in ("discount_depeg_watch", "premium_watch")]
    s += (f" Depeg watch (>±{DEPEG_BPS:.0f} bps): {', '.join(w)}." if w
          else f" No LRT deviates more than ±{DEPEG_BPS:.0f} bps from its canonical rate.")
    return s


async def lrt_pegs_yields() -> dict[str, Any]:
    snap = await _gather(PEG_KEYS)
    if "prices" not in snap["data"]:
        raise RuntimeError("LRT prices unavailable: " + "; ".join(snap["upstream_errors"]))
    b = _pegs_block(snap)
    return {**_meta(snap), **b, "summary": _pegs_summary(b)}


# ---------------------------------------------------------------- risk brief

def _conc_risk(layer: dict[str, Any]) -> str:
    h, lead = layer.get("hhi"), layer.get("leader_share_pct")
    if h is None:
        return "unknown"
    if h >= 2500 or (lead is not None and lead >= 60):
        return "elevated"
    if h >= 1500 or (lead is not None and lead >= 45):
        return "moderate"
    return "low"


async def restaking_risk_brief() -> dict[str, Any]:
    snap = await _gather(sorted(set(PEG_KEYS + TVL_KEYS)))
    have_p = "prices" in snap["data"]
    have_t = "protocols" in snap["data"]
    if not have_p and not have_t:
        raise RuntimeError("no restaking data available: " + "; ".join(snap["upstream_errors"]))
    pegs = _pegs_block(snap) if have_p else None
    tvl = _tvl_block(snap) if have_t else None

    watch = []
    if pegs:
        for r in pegs["tokens"]:
            if r["flag"] in ("discount_depeg_watch", "premium_watch"):
                watch.append({"token": r["token"], "issuer": r["issuer"],
                              "discount_premium_vs_redemption_bps": r["discount_premium_vs_redemption_bps"],
                              "market_ratio_vs_eth": r["market_ratio_vs_eth"],
                              "canonical_redemption_rate_eth": r["canonical_redemption_rate_eth"],
                              "flag": r["flag"],
                              "idea": ("secondary-market discount vs canonical rate: buy on DEX/CEX, redeem via protocol or hold "
                                       "to repeg (check withdrawal queues/fees)" if r["flag"] == "discount_depeg_watch" else
                                       "secondary-market premium vs canonical rate: mint via protocol and sell on market")})
        watch.sort(key=lambda x: abs(x["discount_premium_vs_redemption_bps"]), reverse=True)

    spreads = []
    if pegs:
        for r in pegs["tokens"]:
            if r["apy_spread_vs_lido_steth_bps"] is not None:
                spreads.append({"token": r["token"], "apy_pct": r["apy_pct"],
                                "spread_vs_lido_steth_bps": r["apy_spread_vs_lido_steth_bps"]})
        spreads.sort(key=lambda x: x["spread_vs_lido_steth_bps"], reverse=True)

    conc: dict[str, Any] = {}
    if tvl:
        for key in ("base_restaking", "liquid_restaking"):
            L = tvl[key]
            conc[key] = {"leader": L["leader"], "leader_share_pct": L["leader_share_pct"], "top3_share_pct": L["top3_share_pct"],
                         "hhi": L["hhi"], "hhi_label": L["hhi_label"], "risk": _conc_risk(L),
                         "total_tvl_usd": L["total_tvl_usd"], "tvl_weighted_change_7d_pct": L["tvl_weighted_change_7d_pct"]}
    risks = [v["risk"] for v in conc.values()]
    overall = "elevated" if "elevated" in risks else ("moderate" if "moderate" in risks else ("low" if risks else "unknown"))

    n_disc = sum(1 for w in watch if w["flag"] == "discount_depeg_watch")
    if n_disc >= 2:
        regime = "lrt_discount_stress"
    elif watch:
        regime = "lrt_peg_dislocation"
    elif pegs:
        regime = "lrt_pegs_stable"
    else:
        regime = "unknown"

    parts = []
    if pegs:
        ld = pegs["largest_deviation"]
        if ld:
            parts.append(f"Largest LRT deviation vs canonical redemption is {ld['token']} at {ld['bps']:+.1f} bps.")
        parts.append(f"{len(watch)} LRT(s) exceed the ±{DEPEG_BPS:.0f} bps depeg-watch band"
                     + (": " + ", ".join(f"{w['token']} ({w['discount_premium_vs_redemption_bps']:+.1f} bps)" for w in watch) if watch else "")
                     + ".")
        lb = pegs.get("lido_steth_benchmark")
        if spreads and lb:
            parts.append(f"LRT yield spread vs Lido stETH ({lb['apy_pct']}% APY) ranges from {spreads[-1]['token']} "
                         f"{spreads[-1]['spread_vs_lido_steth_bps']:+.1f} bps to {spreads[0]['token']} "
                         f"{spreads[0]['spread_vs_lido_steth_bps']:+.1f} bps.")
    for key, label in (("base_restaking", "Base restaking"), ("liquid_restaking", "Liquid restaking")):
        c = conc.get(key)
        if c and c["leader"]:
            parts.append(f"{label}: {c['leader']} leads with {c['leader_share_pct']}% share, HHI {c['hhi']:.0f} "
                         f"({c['hhi_label']}), concentration risk {c['risk']}.")
    parts.append("Informational only; not financial advice.")
    return {
        **_meta(snap),
        "regime": regime,
        "concentration_risk": overall,
        "depeg_opportunities": watch,
        "depeg_watch_threshold_bps": DEPEG_BPS,
        "yield_spreads_vs_lido_steth": spreads or None,
        "lido_steth_benchmark": pegs.get("lido_steth_benchmark") if pegs else None,
        "yield_summary": pegs["yield_summary"] if pegs else None,
        "concentration": conc or None,
        "lrt_pegs": pegs["tokens"] if pegs else None,
        "base_restaking_shares": ([{"protocol": r["protocol"], "market_share_pct": r["market_share_pct"], "tvl_usd": r["tvl_usd"],
                                    "tvl_change_7d_pct": r["tvl_change_7d_pct"]} for r in tvl["base_restaking"]["protocols"]]
                                  if tvl else None),
        "liquid_restaking_shares": ([{"protocol": r["protocol"], "market_share_pct": r["market_share_pct"], "tvl_usd": r["tvl_usd"],
                                      "tvl_change_7d_pct": r["tvl_change_7d_pct"]} for r in tvl["liquid_restaking"]["protocols"]]
                                    if tvl else None),
        "eth_price_usd": pegs["eth_price_usd"] if pegs else None,
        "agent_brief": " ".join(parts),
    }
