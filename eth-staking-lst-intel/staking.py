"""Ethereum liquid staking token pegs, yields, staking share & beacon analytics for eth-staking-lst-intel.

All upstream sources are public, unauthenticated endpoints (zero paid keys):
- DefiLlama coins: https://coins.llama.fi/prices/current/... (ETH + LST USD prices)
- Ethereum mainnet JSON-RPC eth_call: https://ethereum-rpc.publicnode.com (fallback https://cloudflare-eth.com)
  canonical redemption rates: wstETH.stEthPerToken(), rETH.getExchangeRate(), cbETH.exchangeRate(), weETH.getRate(),
  mETH staking.mETHToETH(1e18), sfrxETH.pricePerShare()
- DefiLlama yields: https://yields.llama.fi/pools (staking APYs)
- DefiLlama protocols: https://api.llama.fi/protocols + https://api.llama.fi/protocol/{slug} (TVL, 7d/30d history)
- Beacon chain: https://beaconcha.in/api/v1/epoch/latest (needs a key -> 401), fallback standard Beacon API
  https://ethereum-beacon-api.publicnode.com (fallback https://lodestar-mainnet.chainsafe.io)
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "eth-staking-lst-intel/1.0 (+x402)", "Accept": "application/json"}

TTL = 90.0
TTL_HIST = 1800.0
TIMEOUT = 12.0

ETH_ADDR = {
    "stETH": "0xae7ab96520DE3A18E5e111B5EaAb095312D7fE84",
    "wstETH": "0x7f39C581F595B53c5cb19bD0b3f8dA6c935E2Ca0",
    "rETH": "0xae78736Cd615f374D3085123A210448E74Fc6393",
    "cbETH": "0xBe9895146f7AF43049ca1c1AE358B0541Ea49704",
    "weETH": "0xCd5fE23C85820F7B72D0926FC9b05b43E359b7ee",
    "mETH": "0xd5F7838F5C461fefF7FE49ea5ebaF7728bB0ADfa",
    "sfrxETH": "0xac3E018457B222d93114458476f3E3416Abbe38F",
}
PRICE_KEYS = {s: "ethereum:" + a.lower() for s, a in ETH_ADDR.items()}
PRICES_URL = "https://coins.llama.fi/prices/current/" + ",".join(list(PRICE_KEYS.values()) + ["coingecko:ethereum"])
CB_PRICE_URL = "https://api.coinbase.com/v2/prices/ETH-USD/spot"
YIELDS_URL = "https://yields.llama.fi/pools"
PROTOCOLS_URL = "https://api.llama.fi/protocols"
PROTO_HIST_URL = "https://api.llama.fi/protocol/"
BEACONCHA_URL = "https://beaconcha.in/api/v1/epoch/latest"
BEACON_APIS = [("beacon_api_publicnode", "https://ethereum-beacon-api.publicnode.com"),
               ("beacon_api_chainsafe_lodestar", "https://lodestar-mainnet.chainsafe.io")]
RPCS = [("eth_rpc_publicnode", "https://ethereum-rpc.publicnode.com"),
        ("eth_rpc_cloudflare", "https://cloudflare-eth.com")]

WAD = 10**18
# symbol -> (target contract, calldata, method name, issuer, kind)
RATES: dict[str, tuple[str, str, str, str, str]] = {
    "wstETH": ("0x7f39C581F595B53c5cb19bD0b3f8dA6c935E2Ca0", "0x035faf82", "stEthPerToken()", "Lido", "accruing"),
    "rETH": ("0xae78736Cd615f374D3085123A210448E74Fc6393", "0xe6aa216c", "getExchangeRate()", "Rocket Pool", "accruing"),
    "cbETH": ("0xBe9895146f7AF43049ca1c1AE358B0541Ea49704", "0x3ba0b9a9", "exchangeRate()", "Coinbase", "accruing"),
    "weETH": ("0xCd5fE23C85820F7B72D0926FC9b05b43E359b7ee", "0x679aefce", "getRate()", "ether.fi", "accruing"),
    "mETH": ("0xe3cBd06D7dadB3F4e6557bAb7EdD924CD1489E8f", "0x5890c11c" + hex(WAD)[2:].rjust(64, "0"),
             "mETHToETH(uint256) on Mantle staking contract", "Mantle", "accruing"),
    "sfrxETH": ("0xac3E018457B222d93114458476f3E3416Abbe38F", "0x99530b06", "pricePerShare()", "Frax", "accruing"),
}
ISSUERS = {"stETH": "Lido", "wstETH": "Lido", "rETH": "Rocket Pool", "cbETH": "Coinbase", "weETH": "ether.fi",
           "mETH": "Mantle", "sfrxETH": "Frax"}
# symbol -> (yields project, yields symbol)
YIELD_MAP = {
    "stETH": ("lido", "STETH"), "wstETH": ("lido", "STETH"), "rETH": ("rocket-pool", "RETH"),
    "cbETH": ("coinbase-wrapped-staked-eth", "CBETH"), "weETH": ("ether.fi-stake", "WEETH"),
    "mETH": ("meth-protocol", "METH"), "sfrxETH": ("frax-ether", "SFRXETH"),
}
# slug -> (display name, category)
PROTOCOLS = {
    "lido-liquid-staking": ("Lido", "liquid_staking"),
    "binance-staked-eth": ("Binance Staked ETH", "liquid_staking"),
    "ether.fi-stake": ("ether.fi", "liquid_restaking"),
    "rocket-pool": ("Rocket Pool", "liquid_staking"),
    "stakewise-v3": ("StakeWise V3", "liquid_staking"),
    "kelp": ("Kelp", "liquid_restaking"),
    "liquid-collective": ("Liquid Collective", "liquid_staking"),
    "meth-protocol": ("Mantle Staked ETH", "liquid_staking"),
    "coinbase-wrapped-staked-eth": ("Coinbase Wrapped Staked ETH", "liquid_staking"),
    "frax-ether": ("Frax Ether", "liquid_staking"),
    "stader": ("Stader", "liquid_staking"),
    "stake.link-liquid": ("stake.link", "liquid_staking"),
    "swell-liquid-staking": ("Swell", "liquid_staking"),
}

ARB_WATCH_BPS = 15.0
LIDO_THRESHOLD_PCT = 33.3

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
    out: dict[str, Any] = {"tokens": {}, "ts": {}}
    for sym, key in PRICE_KEYS.items():
        c = coins.get(key) or coins.get("ethereum:" + ETH_ADDR[sym])
        if c and _num(c.get("price")):
            out["tokens"][sym] = float(c["price"])
            out["ts"][sym] = c.get("timestamp")
            out.setdefault("symbols", {})[sym] = c.get("symbol")
    eth = coins.get("coingecko:ethereum")
    if eth and _num(eth.get("price")):
        out["eth_usd"] = float(eth["price"])
        out["eth_source"] = "defillama_coins"
    if not out["tokens"]:
        raise RuntimeError("no LST prices returned")
    return out


async def _load_cb_eth() -> float:
    d = await _get_json(CB_PRICE_URL)
    return float(d["data"]["amount"])


async def _rate_one(sym: str) -> tuple[str, float | None, str | None, list[str]]:
    to, data, *_ = RATES[sym]
    errs: list[str] = []
    for name, url in RPCS:
        try:
            res = await _rpc_call(url, "eth_call", [{"to": to, "data": data}, "latest"])
            v = int(res[:66], 16) / WAD
            if not (0.5 < v < 5.0):
                raise RuntimeError(f"implausible rate {v}")
            return sym, v, name, errs
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{name}.{sym}: {type(exc).__name__}: {str(exc)[:100]}")
    return sym, None, None, errs


async def _load_rates() -> dict[str, Any]:
    res = await asyncio.gather(*[_rate_one(s) for s in RATES])
    rates = {s: v for s, v, _, _ in res if v is not None}
    rpcs = sorted({n for _, v, n, _ in res if v is not None})
    errs = [e for _, v, _, es in res for e in es]
    if not rates:
        raise RuntimeError("; ".join(errs)[:240] or "all eth_call failed")
    return {"rates": rates, "rpcs": rpcs, "errors": errs}


async def _load_yields() -> dict[str, Any]:
    d = await _get_json(YIELDS_URL)
    pools = (d or {}).get("data") or []
    out: dict[str, Any] = {}
    want: dict[tuple[str, str], list[str]] = {}
    for sym, k in YIELD_MAP.items():
        want.setdefault(k, []).append(sym)
    for x in pools:
        if x.get("chain") != "Ethereum":
            continue
        k = (x.get("project"), str(x.get("symbol", "")).upper())
        if k in want and x.get("poolMeta") in (None, ""):
            for sym in want[k]:
                out[sym] = {"project": x.get("project"), "symbol": x.get("symbol"), "pool_id": x.get("pool"),
                              "apy_pct": _num(x.get("apy")), "apy_base_pct": _num(x.get("apyBase")),
                              "apy_reward_pct": _num(x.get("apyReward")), "apy_mean_30d_pct": _num(x.get("apyMean30d")),
                              "tvl_usd": _num(x.get("tvlUsd"))}
    if not out:
        raise RuntimeError("no matching LST pools in yields.llama.fi")
    return out


async def _load_protocols() -> dict[str, Any]:
    d = await _get_json(PROTOCOLS_URL)
    if not isinstance(d, list):
        raise RuntimeError("unexpected protocols payload")
    out: dict[str, Any] = {}
    universe = 0.0
    for x in d:
        eth_tvl = _num((x.get("chainTvls") or {}).get("Ethereum")) or 0.0
        if x.get("category") in ("Liquid Staking", "Liquid Restaking") and eth_tvl > 0:
            universe += eth_tvl
        slug = x.get("slug")
        if slug in PROTOCOLS:
            out[slug] = {"name": x.get("name"), "category": x.get("category"), "tvl_usd_eth_chain": eth_tvl or None,
                         "tvl_usd_all_chains": _num(x.get("tvl")), "change_1d_pct": _num(x.get("change_1d")),
                         "change_7d_pct": _num(x.get("change_7d"))}
    if not out:
        raise RuntimeError("no tracked protocols found")
    return {"protocols": out, "eth_lst_lrt_universe_tvl_usd": universe}


async def _hist_one(slug: str) -> tuple[str, dict[str, Any] | None]:
    try:
        d = await _get_json(PROTO_HIST_URL + slug)
        ct = (d.get("chainTvls") or {}).get("Ethereum") or {}
        series = ct.get("tvl") or []
        toks = ct.get("tokens") or []
        if not series:
            return slug, None
        last_t = series[-1]["date"]

        def at(days: int, arr: list[dict[str, Any]]) -> dict[str, Any] | None:
            target = last_t - days * 86400
            best = None
            for p in arr:
                if p.get("date") is not None and p["date"] <= target + 43200:
                    best = p
                elif p.get("date", 0) > target + 43200:
                    break
            return best

        def eth_units(p: dict[str, Any] | None) -> float | None:
            if not p:
                return None
            t = p.get("tokens") or {}
            vals = [_num(t.get(k)) for k in ("WETH", "ETH", "STETH")]
            vals = [v for v in vals if v is not None]
            return sum(vals) if vals else None

        out: dict[str, Any] = {"last_date": last_t, "tvl_usd_latest": _num(series[-1].get("totalLiquidityUSD")),
                               "eth_staked_latest": eth_units(toks[-1] if toks else None)}
        for days in (7, 30):
            p = at(days, series)
            out[f"tvl_usd_{days}d_ago"] = _num(p.get("totalLiquidityUSD")) if p else None
            tp = at(days, toks) if toks else None
            out[f"eth_staked_{days}d_ago"] = eth_units(tp)
        return slug, out
    except Exception:  # noqa: BLE001
        return slug, None


async def _load_history() -> dict[str, Any]:
    res = await asyncio.gather(*[_hist_one(s) for s in PROTOCOLS])
    out = {s: v for s, v in res if v}
    if not out:
        raise RuntimeError("protocol history unavailable")
    return out


async def _load_beacon() -> dict[str, Any]:
    errs: list[str] = []
    try:
        d = await _get_json(BEACONCHA_URL)
        data = (d or {}).get("data") or {}
        if data.get("epoch") is not None:
            return {"source": "beaconcha.in", "epoch": int(data["epoch"]), "fallback_errors": errs,
                    "validators_count": data.get("validatorscount"), "eligible_ether_gwei": data.get("eligibleether"),
                    "finalized": data.get("finalized")}
        raise RuntimeError("no epoch in beaconcha.in response")
    except Exception as exc:  # noqa: BLE001
        errs.append(f"beaconcha.in: {type(exc).__name__}: {" ".join(str(exc).split())[:100]}")
    for name, base in BEACON_APIS:
        try:
            head, fin = await asyncio.gather(
                _get_json(base + "/eth/v1/beacon/headers/head"),
                _get_json(base + "/eth/v1/beacon/states/head/finality_checkpoints"))
            slot = int(head["data"]["header"]["message"]["slot"])
            f = fin["data"]
            return {"source": name, "slot": slot, "epoch": slot // 32, "slot_in_epoch": slot % 32,
                    "epoch_progress_pct": round((slot % 32 + 1) / 32 * 100, 2),
                    "finalized_epoch": int(f["finalized"]["epoch"]),
                    "current_justified_epoch": int(f["current_justified"]["epoch"]),
                    "finalized": slot // 32 - int(f["finalized"]["epoch"]) <= 2,
                    "fallback_errors": errs}
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{name}: {type(exc).__name__}: {str(exc)[:100]}")
    raise RuntimeError("; ".join(errs))


# ---------------------------------------------------------------- snapshot

PEG_KEYS = ["prices", "onchain_rates", "yields"]
SHARE_KEYS = ["protocols", "protocol_history", "beacon", "prices", "coinbase_eth"]


async def _gather(keys: list[str]) -> dict[str, Any]:
    loaders: dict[str, tuple[Callable[[], Awaitable[Any]], float]] = {
        "prices": (_load_prices, TTL), "coinbase_eth": (_load_cb_eth, TTL), "onchain_rates": (_load_rates, TTL),
        "yields": (_load_yields, TTL), "protocols": (_load_protocols, TTL), "protocol_history": (_load_history, TTL_HIST),
        "beacon": (_load_beacon, TTL),
    }
    res = await asyncio.gather(*[_src(k, loaders[k][0], loaders[k][1]) for k in keys])
    snap: dict[str, Any] = {"data": {}, "sources_ok": [], "upstream_errors": [], "stale_sources": []}
    for key, val, stale, err in res:
        if val is not None:
            snap["data"][key] = val
            snap["sources_ok"].append(key)
            if stale:
                snap["stale_sources"].append(key)
        if err:
            snap["upstream_errors"].append(err)
    # surface per-call fallback notes
    rates = snap["data"].get("onchain_rates")
    if rates:
        snap["upstream_errors"].extend(rates.get("errors") or [])
        if len(rates["rates"]) < len(RATES):
            snap["upstream_errors"].append("onchain_rates: missing " + ",".join(s for s in RATES if s not in rates["rates"]))
    beacon = snap["data"].get("beacon")
    if beacon:
        snap["upstream_errors"].extend("beacon fallback: " + e for e in beacon.get("fallback_errors") or [])
    return snap


def _eth_usd(snap: dict[str, Any]) -> tuple[float | None, str | None]:
    p = snap["data"].get("prices") or {}
    if p.get("eth_usd"):
        return p["eth_usd"], "defillama_coins"
    cb = snap["data"].get("coinbase_eth")
    if cb:
        return cb, "coinbase"
    st = (p.get("tokens") or {}).get("stETH")
    if st:
        return st, "steth_proxy"
    return None, None


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": _now(), "sources_ok": sorted(snap["sources_ok"]), "upstream_errors": snap["upstream_errors"],
            "stale_cache": bool(snap["stale_sources"]), "stale_sources": sorted(snap["stale_sources"])}


# ---------------------------------------------------------------- pegs & yields

def _pegs_block(snap: dict[str, Any]) -> dict[str, Any]:
    prices = snap["data"].get("prices") or {}
    toks = prices.get("tokens") or {}
    rates = (snap["data"].get("onchain_rates") or {}).get("rates") or {}
    yields = snap["data"].get("yields") or {}
    eth, eth_src = _eth_usd(snap)
    rows = []
    for sym in ETH_ADDR:
        px = toks.get(sym)
        kind = "rebasing" if sym == "stETH" else "accruing"
        canon = 1.0 if sym == "stETH" else rates.get(sym)
        mkt = (px / eth) if (px and eth) else None
        disc = ((mkt / canon) - 1) * 10000 if (mkt and canon) else None
        peg_vs_eth = (mkt - 1) * 10000 if mkt else None
        y = yields.get(sym) or {}
        if disc is None:
            basis = None
        elif kind == "rebasing":
            basis = "market price vs 1.0 ETH (rebasing token)"
        else:
            basis = "market ratio vs canonical on-chain redemption rate"
        if disc is None:
            flag = "unknown"
        elif disc <= -ARB_WATCH_BPS:
            flag = "discount_arb_watch"
        elif disc >= ARB_WATCH_BPS:
            flag = "premium_watch"
        else:
            flag = "near_peg"
        rows.append({
            "token": sym, "issuer": ISSUERS[sym], "address": ETH_ADDR[sym], "type": kind,
            "price_usd": _r(px, 4),
            "market_ratio_vs_eth": _r(mkt, 6),
            "market_premium_vs_1_eth_bps": _r(peg_vs_eth, 2),
            "canonical_redemption_rate_eth": _r(canon, 6),
            "canonical_rate_method": ("1.0 by design (rebasing)" if sym == "stETH" else
                                      (RATES[sym][2] if canon else "unavailable (eth_call failed)")),
            "discount_premium_vs_redemption_bps": _r(disc, 2),
            "peg_basis": basis,
            "flag": flag,
            "apy_pct": _r(y.get("apy_pct"), 3),
            "apy_mean_30d_pct": _r(y.get("apy_mean_30d_pct"), 3),
            "apy_source_pool": ({"project": y.get("project"), "symbol": y.get("symbol")} if y else None),
        })
    apys = {r["token"]: r["apy_pct"] for r in rows if r["apy_pct"] is not None}
    leader = max(apys, key=apys.get) if apys else None
    lag = min(apys, key=apys.get) if apys else None
    with_disc = [r for r in rows if r["discount_premium_vs_redemption_bps"] is not None]
    worst = min(with_disc, key=lambda r: r["discount_premium_vs_redemption_bps"]) if with_disc else None
    return {
        "eth_price_usd": _r(eth, 4), "eth_price_source": eth_src,
        "onchain_rate_rpcs": (snap["data"].get("onchain_rates") or {}).get("rpcs"),
        "tokens": rows,
        "yield_summary": {"leader": leader, "leader_apy_pct": apys.get(leader) if leader else None,
                          "lowest": lag, "lowest_apy_pct": apys.get(lag) if lag else None,
                          "spread_bps": _r((apys[leader] - apys[lag]) * 100, 1) if leader and lag else None},
        "largest_discount": ({"token": worst["token"], "bps": worst["discount_premium_vs_redemption_bps"]} if worst else None),
        "arb_watch_threshold_bps": ARB_WATCH_BPS,
        "notes": [
            "stETH is rebasing and targets 1 stETH = 1 ETH; other tokens are exchange-rate accruing, so their market ratio vs ETH is "
            "normally above 1.0 and the meaningful peg measure is market ratio / canonical on-chain redemption rate.",
            "discount_premium_vs_redemption_bps < 0 means the secondary market trades below the protocol redemption rate.",
            "Prices are DefiLlama aggregated prices (not executable quotes); small deviations can reflect oracle/aggregation lag.",
        ],
    }


def _pegs_summary(b: dict[str, Any]) -> str:
    parts = []
    for r in b["tokens"]:
        d = r["discount_premium_vs_redemption_bps"]
        if d is not None:
            parts.append(f"{r['token']} {d:+.1f} bps")
    ys = b["yield_summary"]
    s = "LST peg vs redemption: " + (", ".join(parts) if parts else "unavailable") + "."
    if ys["leader"]:
        s += f" Yield leader {ys['leader']} at {ys['leader_apy_pct']}%, spread {ys['spread_bps']} bps vs {ys['lowest']}."
    w = [r["token"] for r in b["tokens"] if r["flag"] in ("discount_arb_watch", "premium_watch")]
    s += f" Arb watch (>±{ARB_WATCH_BPS:.0f} bps): {', '.join(w)}." if w else f" No LST deviates more than ±{ARB_WATCH_BPS:.0f} bps."
    return s


async def lst_pegs_yields() -> dict[str, Any]:
    snap = await _gather(PEG_KEYS + ["coinbase_eth"])
    if "prices" not in snap["data"]:
        raise RuntimeError("LST prices unavailable: " + "; ".join(snap["upstream_errors"]))
    b = _pegs_block(snap)
    return {**_meta(snap), **b, "summary": _pegs_summary(b)}


# ---------------------------------------------------------------- share & flows

def _pct_change(now: float | None, then: float | None) -> float | None:
    if now is None or not then:
        return None
    return (now / then - 1) * 100


def _share_block(snap: dict[str, Any]) -> dict[str, Any]:
    prot = snap["data"].get("protocols") or {}
    plist = prot.get("protocols") or {}
    hist = snap["data"].get("protocol_history") or {}
    eth, eth_src = _eth_usd(snap)
    rows = []
    for slug, (name, cat) in PROTOCOLS.items():
        p = plist.get(slug)
        h = hist.get(slug) or {}
        if not p and not h:
            continue
        tvl = (p or {}).get("tvl_usd_eth_chain") or h.get("tvl_usd_latest")
        eth_staked = h.get("eth_staked_latest")
        est_src = "defillama Ethereum token breakdown (ETH + WETH + STETH)" if eth_staked else None
        if eth_staked is None and tvl and eth:
            eth_staked, est_src = tvl / eth, "tvl_usd / eth_usd"
        c7_eth = _pct_change(h.get("eth_staked_latest"), h.get("eth_staked_7d_ago"))
        c30_eth = _pct_change(h.get("eth_staked_latest"), h.get("eth_staked_30d_ago"))
        rows.append({
            "protocol": name, "slug": slug, "category": cat,
            "tvl_usd": _r(tvl, 0),
            "eth_staked_estimate": _r(eth_staked, 1), "eth_staked_source": est_src,
            "tvl_usd_change_1d_pct": _r((p or {}).get("change_1d_pct"), 2),
            "tvl_usd_change_7d_pct": _r(_pct_change(h.get("tvl_usd_latest"), h.get("tvl_usd_7d_ago"))
                                        if h else (p or {}).get("change_7d_pct"), 2),
            "tvl_usd_change_30d_pct": _r(_pct_change(h.get("tvl_usd_latest"), h.get("tvl_usd_30d_ago")), 2),
            "eth_staked_change_7d_pct": _r(c7_eth, 2),
            "eth_staked_change_30d_pct": _r(c30_eth, 2),
        })
    rows.sort(key=lambda r: r["tvl_usd"] or 0, reverse=True)
    tracked_total = sum(r["tvl_usd"] or 0 for r in rows)
    for r in rows:
        r["market_share_pct"] = _r((r["tvl_usd"] or 0) / tracked_total * 100, 2) if tracked_total else None
    hhi = sum((r["market_share_pct"] or 0) ** 2 for r in rows) if tracked_total else None
    lido = next((r for r in rows if r["slug"] == "lido-liquid-staking"), None)
    lido_share = lido["market_share_pct"] if lido else None
    universe = prot.get("eth_lst_lrt_universe_tvl_usd")
    lido_univ = (lido["tvl_usd"] / universe * 100) if (lido and lido["tvl_usd"] and universe) else None
    eth_total = sum(r["eth_staked_estimate"] or 0 for r in rows)
    if hhi is None:
        conc = "unknown"
    elif hhi >= 2500:
        conc = "highly_concentrated"
    elif hhi >= 1500:
        conc = "moderately_concentrated"
    else:
        conc = "competitive"
    # flows: biggest ETH-denominated 7d movers
    movers = [r for r in rows if r["eth_staked_change_7d_pct"] is not None]
    inflow = max(movers, key=lambda r: r["eth_staked_change_7d_pct"]) if movers else None
    outflow = min(movers, key=lambda r: r["eth_staked_change_7d_pct"]) if movers else None
    beacon = snap["data"].get("beacon")
    return {
        "eth_price_usd": _r(eth, 4), "eth_price_source": eth_src,
        "protocols": rows,
        "totals": {"tracked_protocols": len(rows), "tracked_tvl_usd": _r(tracked_total, 0),
                   "tracked_eth_staked_estimate": _r(eth_total, 1) if eth_total else None,
                   "eth_lst_lrt_universe_tvl_usd": _r(universe, 0)},
        "concentration": {
            "hhi": _r(hhi, 0), "hhi_scale": "0-10000 over tracked protocol market shares (sum of squared share %)",
            "hhi_label": conc,
            "top3_share_pct": _r(sum(r["market_share_pct"] or 0 for r in rows[:3]), 2) if rows else None,
            "lido_share_pct": lido_share,
            "lido_share_of_universe_pct": _r(lido_univ, 2),
            "consensus_threshold_pct": LIDO_THRESHOLD_PCT,
            "lido_vs_threshold": (None if lido_share is None else
                                  ("above" if lido_share > LIDO_THRESHOLD_PCT else "below")),
            "lido_distance_to_threshold_pp": _r(lido_share - LIDO_THRESHOLD_PCT, 2) if lido_share is not None else None,
        },
        "flows_7d": {
            "largest_eth_inflow": ({"protocol": inflow["protocol"], "eth_staked_change_7d_pct": inflow["eth_staked_change_7d_pct"]}
                                   if inflow else None),
            "largest_eth_outflow": ({"protocol": outflow["protocol"], "eth_staked_change_7d_pct": outflow["eth_staked_change_7d_pct"]}
                                    if outflow else None),
            "note": "eth_staked_change removes ETH price moves; tvl_usd_change includes ETH/USD price change.",
        },
        "beacon_chain": ({k: v for k, v in beacon.items() if k != "fallback_errors"} | {"available": True}) if beacon
                        else {"available": False},
        "notes": [
            "TVL is DefiLlama Ethereum-chain TVL per protocol; market shares are over the tracked protocols listed here.",
            "Lido share is also shown against all Ethereum Liquid Staking + Liquid Restaking TVL tracked by DefiLlama (universe).",
            "beaconcha.in requires an API key (HTTP 401), so beacon stats fall back to the public Ethereum Beacon API.",
        ],
    }


def _share_summary(b: dict[str, Any]) -> str:
    c = b["concentration"]
    top = b["protocols"][:3]
    s = "Top ETH staking protocols by TVL: " + ", ".join(f"{r['protocol']} {r['market_share_pct']}%" for r in top) + ". "
    if c["hhi"] is not None:
        s += f"HHI {c['hhi']:.0f} ({c['hhi_label']}). "
    if c["lido_share_pct"] is not None:
        s += (f"Lido share {c['lido_share_pct']}% is {c['lido_vs_threshold']} the {LIDO_THRESHOLD_PCT}% consensus threshold "
              f"({c['lido_distance_to_threshold_pp']:+} pp).")
    return s.strip()


async def staking_share_flows() -> dict[str, Any]:
    snap = await _gather(SHARE_KEYS)
    if "protocols" not in snap["data"] and "protocol_history" not in snap["data"]:
        raise RuntimeError("protocol TVL unavailable: " + "; ".join(snap["upstream_errors"]))
    b = _share_block(snap)
    return {**_meta(snap), **b, "summary": _share_summary(b)}


# ---------------------------------------------------------------- brief

async def eth_staking_brief() -> dict[str, Any]:
    snap = await _gather(sorted(set(PEG_KEYS + SHARE_KEYS)))
    have_p = "prices" in snap["data"]
    have_s = "protocols" in snap["data"] or "protocol_history" in snap["data"]
    if not have_p and not have_s:
        raise RuntimeError("no staking data available: " + "; ".join(snap["upstream_errors"]))
    pegs = _pegs_block(snap) if have_p else None
    share = _share_block(snap) if have_s else None

    watch = []
    if pegs:
        for r in pegs["tokens"]:
            if r["flag"] in ("discount_arb_watch", "premium_watch"):
                watch.append({"token": r["token"], "discount_premium_vs_redemption_bps": r["discount_premium_vs_redemption_bps"],
                              "flag": r["flag"],
                              "idea": ("secondary-market discount vs redemption rate: buy on market / redeem or hold to repeg"
                                       if r["flag"] == "discount_arb_watch" else
                                       "secondary-market premium vs redemption rate: mint via protocol / sell on market")})
        watch.sort(key=lambda x: abs(x["discount_premium_vs_redemption_bps"]), reverse=True)
    ys = pegs["yield_summary"] if pegs else {}
    conc = share["concentration"] if share else {}

    # regime classification
    n_disc = sum(1 for w in watch if w["flag"] == "discount_arb_watch")
    if n_disc >= 2:
        regime = "lst_discount_stress"
    elif watch:
        regime = "peg_dislocation"
    else:
        regime = "peg_stable"
    if conc.get("lido_vs_threshold") == "above":
        concentration_risk = "elevated"
    elif conc.get("lido_share_pct") is not None and conc["lido_share_pct"] > LIDO_THRESHOLD_PCT - 3:
        concentration_risk = "moderate"
    elif conc.get("lido_share_pct") is not None:
        concentration_risk = "low"
    else:
        concentration_risk = "unknown"

    parts = []
    if pegs:
        ld = pegs["largest_discount"]
        if ld:
            parts.append(f"Largest LST deviation vs redemption is {ld['token']} at {ld['bps']:+.1f} bps.")
        parts.append(f"{len(watch)} LST(s) exceed the ±{ARB_WATCH_BPS:.0f} bps arb-watch band" +
                     (": " + ", ".join(f"{w['token']} ({w['discount_premium_vs_redemption_bps']:+.1f} bps)" for w in watch) if watch else "") + ".")
        if ys.get("leader"):
            parts.append(f"Yield leader is {ys['leader']} at {ys['leader_apy_pct']}% APY vs {ys['lowest']} at {ys['lowest_apy_pct']}% "
                         f"(spread {ys['spread_bps']} bps).")
    if share and conc.get("lido_share_pct") is not None:
        parts.append(f"Lido holds {conc['lido_share_pct']}% of tracked ETH liquid staking/restaking TVL, {conc['lido_vs_threshold']} "
                     f"the {LIDO_THRESHOLD_PCT}% threshold; HHI {conc['hhi']:.0f} ({conc['hhi_label']}), concentration risk {concentration_risk}.")
        f7 = share["flows_7d"]
        if f7.get("largest_eth_inflow"):
            parts.append(f"Over 7d (ETH terms) strongest inflow: {f7['largest_eth_inflow']['protocol']} "
                         f"{f7['largest_eth_inflow']['eth_staked_change_7d_pct']:+}%, weakest: {f7['largest_eth_outflow']['protocol']} "
                         f"{f7['largest_eth_outflow']['eth_staked_change_7d_pct']:+}%.")
    parts.append("Informational only; not financial advice.")
    return {
        **_meta(snap),
        "regime": regime,
        "concentration_risk": concentration_risk,
        "peg_dislocations": watch,
        "arb_watch_threshold_bps": ARB_WATCH_BPS,
        "yields": ys or None,
        "yield_table": ([{"token": r["token"], "apy_pct": r["apy_pct"], "apy_mean_30d_pct": r["apy_mean_30d_pct"]}
                         for r in sorted(pegs["tokens"], key=lambda r: r["apy_pct"] or 0, reverse=True)] if pegs else None),
        "concentration": conc or None,
        "flows_7d": share["flows_7d"] if share else None,
        "beacon_chain": share["beacon_chain"] if share else None,
        "lst_pegs": pegs["tokens"] if pegs else None,
        "protocol_shares": ([{"protocol": r["protocol"], "market_share_pct": r["market_share_pct"], "tvl_usd": r["tvl_usd"],
                              "eth_staked_change_7d_pct": r["eth_staked_change_7d_pct"]} for r in share["protocols"]]
                            if share else None),
        "eth_price_usd": (pegs or share or {}).get("eth_price_usd"),
        "agent_brief": " ".join(parts),
    }
