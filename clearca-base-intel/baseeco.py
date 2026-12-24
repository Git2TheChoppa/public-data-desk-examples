"""Base ecosystem TVL / protocols, stablecoin supply, yield pools, Base gas and PayAI x402 Bazaar stats
for base-ecosystem-intel.

All upstream sources are public, unauthenticated endpoints (zero paid keys, zero CoinGecko dependency):
- DefiLlama chains: https://api.llama.fi/v2/chains (Base TVL, global rank, share of all-chain TVL)
- DefiLlama protocols: https://api.llama.fi/protocols (chainTvls.Base, category, 1d/7d change)
- DefiLlama stablecoins: https://stablecoins.llama.fi/stablecoins?includePrices=true (per-asset Base circulating supply)
- DefiLlama yields: https://yields.llama.fi/pools (Base pools)
- Base mainnet JSON-RPC: https://mainnet.base.org (fallback https://base-rpc.publicnode.com) - block height, gas price
- ETH/USD: DefiLlama coins https://coins.llama.fi/prices/current/coingecko:ethereum (fallback Coinbase spot)
- PayAI Bazaar: https://facilitator.payai.network/discovery/resources?limit=1 (pagination.total = indexed x402 resources)
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "base-ecosystem-intel/1.0 (+x402)", "Accept": "application/json"}

TTL = 90.0
TTL_BAZAAR = 120.0
TIMEOUT = 12.0

CHAINS_URL = "https://api.llama.fi/v2/chains"
PROTOCOLS_URL = "https://api.llama.fi/protocols"
STABLES_URL = "https://stablecoins.llama.fi/stablecoins?includePrices=true"
YIELDS_URL = "https://yields.llama.fi/pools"
ETH_PRICE_URL = "https://coins.llama.fi/prices/current/coingecko:ethereum"
CB_PRICE_URL = "https://api.coinbase.com/v2/prices/ETH-USD/spot"
BAZAAR_URL = "https://facilitator.payai.network/discovery/resources?limit=1"
RPCS = [("base_rpc_mainnet_base_org", "https://mainnet.base.org"),
        ("base_rpc_publicnode", "https://base-rpc.publicnode.com")]

CHAIN = "Base"
MIN_POOL_TVL = 1_000_000.0
ERC20_TRANSFER_GAS = 65_000  # typical ERC-20 transfer incl. Base L2 execution gas (L1 data fee excluded)
TOP_N_PROTOCOLS = 15
TOP_N_POOLS = 15
TOP_N_STABLES = 15

# Not DeFi protocols: exchange wallets and bridges are listed for context but excluded from DeFi ranking/concentration.
NON_DEFI_CATEGORIES = {"CEX", "Bridge", "Canonical Bridge", "Chain"}
# Vault curators / capital allocators deposit into underlying lending markets (e.g. Morpho), so they overlap.
OVERLAP_CATEGORIES = {"Risk Curators", "Onchain Capital Allocator"}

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


def _pct_change(cur: float | None, prev: float | None) -> float | None:
    if cur is None or not prev:
        return None
    return (cur / prev - 1.0) * 100.0


def _usd(x: float | None) -> str:
    if x is None:
        return "n/a"
    a = abs(x)
    if a >= 1e9:
        return f"${x / 1e9:.2f}B"
    if a >= 1e6:
        return f"${x / 1e6:.1f}M"
    if a >= 1e3:
        return f"${x / 1e3:.1f}k"
    return f"${x:.4g}" if a < 1 else f"${x:.2f}"


def _spct(x: float | None, n: int = 2) -> str:
    return "n/a" if x is None else f"{x:+.{n}f}%"


# ---------------------------------------------------------------- transport

async def _get_json(url: str) -> Any:
    r = await _http().get(url)
    r.raise_for_status()
    return r.json()


async def _rpc(url: str, batch: list[dict[str, Any]]) -> dict[int, Any]:
    r = await _http().post(url, content=json.dumps(batch), headers={"Content-Type": "application/json"})
    r.raise_for_status()
    d = r.json()
    if isinstance(d, dict):
        d = [d]
    out: dict[int, Any] = {}
    for item in d if isinstance(d, list) else []:
        if isinstance(item, dict) and item.get("result") not in (None, "0x"):
            out[int(item.get("id", 0))] = item["result"]
    return out


# ---------------------------------------------------------------- loaders (slim parsed results are cached)

async def _load_chains() -> dict[str, Any]:
    rows = await _get_json(CHAINS_URL)
    rows = [c for c in rows if isinstance(c, dict) and _num(c.get("tvl")) is not None]
    rows.sort(key=lambda c: -float(c["tvl"]))
    total = sum(float(c["tvl"]) for c in rows if float(c["tvl"]) > 0)
    for i, c in enumerate(rows):
        if c.get("name") == CHAIN:
            tvl = float(c["tvl"])
            return {"base_tvl_usd": tvl, "rank": i + 1, "chains_ranked": len(rows), "all_chains_tvl_usd": total,
                    "share_of_all_defi_tvl_pct": tvl / total * 100 if total else None,
                    "chains_above": [{"chain": x["name"], "tvl_usd": float(x["tvl"])} for x in rows[max(0, i - 2):i]],
                    "chains_below": [{"chain": x["name"], "tvl_usd": float(x["tvl"])} for x in rows[i + 1:i + 3]],
                    "top5_chains": [{"rank": j + 1, "chain": x["name"], "tvl_usd": round(float(x["tvl"]), 2)}
                                    for j, x in enumerate(rows[:5])]}
    raise RuntimeError("Base not found in DefiLlama chains")


async def _load_protocols() -> dict[str, Any]:
    rows = await _get_json(PROTOCOLS_URL)
    out = []
    for p in rows if isinstance(rows, list) else []:
        if not isinstance(p, dict):
            continue
        tvl = _num((p.get("chainTvls") or {}).get(CHAIN))
        if tvl is None or tvl <= 0:
            continue
        out.append({"protocol": p.get("name"), "slug": p.get("slug"), "category": p.get("category"),
                    "parent_protocol": p.get("parentProtocol"), "base_tvl_usd": tvl,
                    "tvl_change_1d_pct": _num(p.get("change_1d")), "tvl_change_7d_pct": _num(p.get("change_7d"))})
    if not out:
        raise RuntimeError("no Base protocols in DefiLlama protocols")
    out.sort(key=lambda x: -x["base_tvl_usd"])
    return {"protocols": out}


def _stable_val(obj: Any, peg: str, price: float | None) -> float | None:
    if not isinstance(obj, dict):
        return None
    v = _num(obj.get(peg))
    if v is None:
        v = _num(obj.get("peggedUSD"))
    if v is None:
        return None
    if peg != "peggedUSD":
        return v * price if price else None
    return v


async def _load_stables() -> dict[str, Any]:
    d = await _get_json(STABLES_URL)
    assets = d.get("peggedAssets") if isinstance(d, dict) else None
    if not isinstance(assets, list):
        raise RuntimeError("unexpected stablecoins payload")
    rows = []
    for a in assets:
        bc = (a.get("chainCirculating") or {}).get(CHAIN)
        if not isinstance(bc, dict):
            continue
        peg = a.get("pegType") or "peggedUSD"
        price = _num(a.get("price"))
        cur = _stable_val(bc.get("current"), peg, price)
        if cur is None or cur <= 0:
            continue
        rows.append({"symbol": a.get("symbol"), "name": a.get("name"), "peg_type": peg, "price_usd": price,
                     "supply_usd": cur, "supply_prev_day_usd": _stable_val(bc.get("circulatingPrevDay"), peg, price),
                     "supply_prev_week_usd": _stable_val(bc.get("circulatingPrevWeek"), peg, price),
                     "supply_prev_month_usd": _stable_val(bc.get("circulatingPrevMonth"), peg, price)})
    if not rows:
        raise RuntimeError("no Base stablecoin supply in DefiLlama stablecoins")
    rows.sort(key=lambda x: -x["supply_usd"])
    return {"stablecoins": rows}


async def _load_yields() -> dict[str, Any]:
    d = await _get_json(YIELDS_URL)
    pools = d.get("data") if isinstance(d, dict) else None
    if not isinstance(pools, list):
        raise RuntimeError("unexpected yields payload")
    out = []
    for q in pools:
        if not isinstance(q, dict) or q.get("chain") != CHAIN:
            continue
        tvl = _num(q.get("tvlUsd"))
        if tvl is None or tvl < MIN_POOL_TVL:
            continue
        out.append({"project": q.get("project"), "symbol": q.get("symbol"), "pool": q.get("pool"),
                    "tvl_usd": tvl, "apy_pct": _num(q.get("apy")), "apy_base_pct": _num(q.get("apyBase")),
                    "apy_reward_pct": _num(q.get("apyReward")), "apy_mean_30d_pct": _num(q.get("apyMean30d")),
                    "stablecoin": bool(q.get("stablecoin")), "il_risk": q.get("ilRisk"),
                    "pool_meta": q.get("poolMeta")})
    if not out:
        raise RuntimeError("no Base yield pools >= $1M")
    return {"pools": out, "base_pools_total": sum(1 for q in pools if isinstance(q, dict) and q.get("chain") == CHAIN)}


async def _load_gas() -> dict[str, Any]:
    errs: list[str] = []
    batch = [{"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []},
             {"jsonrpc": "2.0", "id": 2, "method": "eth_gasPrice", "params": []}]
    for name, url in RPCS:
        try:
            res = await _rpc(url, batch)
            if 1 not in res or 2 not in res:
                raise RuntimeError("missing blockNumber/gasPrice result")
            return {"block_number": int(res[1], 16), "gas_price_wei": int(res[2], 16), "rpc": name, "errors": errs}
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{name}: {type(exc).__name__}: {str(exc)[:100]}")
    raise RuntimeError("; ".join(errs))


async def _load_eth_price() -> dict[str, Any]:
    errs: list[str] = []
    try:
        d = await _get_json(ETH_PRICE_URL)
        v = _num(((d.get("coins") or {}).get("coingecko:ethereum") or {}).get("price"))
        if v:
            return {"eth_usd": v, "source": "defillama_coins", "errors": errs}
        raise RuntimeError("no ETH price")
    except Exception as exc:  # noqa: BLE001
        errs.append(f"eth_price_defillama_coins: {type(exc).__name__}: {str(exc)[:80]}")
    try:
        d = await _get_json(CB_PRICE_URL)
        v = _num((d.get("data") or {}).get("amount"))
        if v:
            return {"eth_usd": v, "source": "coinbase", "errors": errs}
        raise RuntimeError("no ETH price")
    except Exception as exc:  # noqa: BLE001
        errs.append(f"eth_price_coinbase: {type(exc).__name__}: {str(exc)[:80]}")
    raise RuntimeError("; ".join(errs))


async def _load_bazaar() -> dict[str, Any]:
    d = await _get_json(BAZAAR_URL)
    pag = (d or {}).get("pagination") or {}
    total = pag.get("total")
    if not isinstance(total, int):
        raise RuntimeError("PayAI discovery pagination.total missing")
    return {"indexed_x402_resources": total, "x402_version": d.get("x402Version")}


async def _src(key: str, loader: Callable[[], Awaitable[Any]], ttl: float = TTL) -> tuple[str, Any, bool, str | None]:
    try:
        val, stale = await cached(key, loader, ttl)
        return key, val, stale, None
    except Exception as exc:  # noqa: BLE001
        msg = " ".join(str(exc).split())[:200] if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {str(exc)[:160]}"
        return key, None, False, f"{key}: {msg}"


LOADERS: dict[str, tuple[Callable[[], Awaitable[Any]], float]] = {
    "chains": (_load_chains, TTL), "protocols": (_load_protocols, TTL), "base_gas": (_load_gas, 30.0),
    "eth_price": (_load_eth_price, TTL), "stablecoins": (_load_stables, TTL), "yields": (_load_yields, TTL),
    "payai_bazaar": (_load_bazaar, TTL_BAZAAR),
}


async def _gather(keys: list[str]) -> dict[str, Any]:
    res = await asyncio.gather(*[_src(k, *LOADERS[k]) for k in keys])
    snap: dict[str, Any] = {"data": {}, "sources_ok": [], "upstream_errors": [], "stale_sources": []}
    for key, val, stale, err in res:
        if val is not None:
            snap["data"][key] = val
            snap["sources_ok"].append(key)
            if stale:
                snap["stale_sources"].append(key)
        if err:
            snap["upstream_errors"].append(err)
    for k in ("base_gas", "eth_price"):
        v = snap["data"].get(k)
        if v:
            snap["upstream_errors"].extend(v.get("errors") or [])
    return snap


def _meta(snap: dict[str, Any]) -> dict[str, Any]:
    return {"as_of": _now(), "sources_ok": sorted(snap["sources_ok"]), "upstream_errors": snap["upstream_errors"],
            "stale_cache": bool(snap["stale_sources"]), "stale_sources": sorted(snap["stale_sources"])}


# ---------------------------------------------------------------- blocks

def _hhi_label(h: float | None) -> str | None:
    if h is None:
        return None
    return "unconcentrated" if h < 1500 else ("moderate" if h <= 2500 else "highly_concentrated")


def _gas_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    g = snap["data"].get("base_gas")
    if not g:
        return None
    ep = snap["data"].get("eth_price") or {}
    eth = ep.get("eth_usd")
    gwei = g["gas_price_wei"] / 1e9
    cost_eth = g["gas_price_wei"] * ERC20_TRANSFER_GAS / 1e18
    return {"block_number": g["block_number"], "gas_price_wei": g["gas_price_wei"], "gas_price_gwei": round(gwei, 6),
            "erc20_transfer_gas_units": ERC20_TRANSFER_GAS,
            "erc20_transfer_cost_eth": float(f"{cost_eth:.12g}"),
            "erc20_transfer_cost_usd": None if eth is None else round(cost_eth * eth, 6),
            "eth_price_usd": eth, "eth_price_source": ep.get("source"), "rpc": g["rpc"],
            "note": "L2 execution cost only; Base L1 data fee is extra and usually small."}


def _protocols_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    pr = snap["data"].get("protocols")
    if not pr:
        return None
    allp = pr["protocols"]
    defi = [p for p in allp if p["category"] not in NON_DEFI_CATEGORIES]
    nondefi = [p for p in allp if p["category"] in NON_DEFI_CATEGORIES]
    total = sum(p["base_tvl_usd"] for p in defi)
    rows = []
    for i, p in enumerate(defi[:TOP_N_PROTOCOLS]):
        rows.append({"rank": i + 1, "protocol": p["protocol"], "slug": p["slug"], "category": p["category"],
                     "parent_protocol": p["parent_protocol"], "base_tvl_usd": round(p["base_tvl_usd"], 2),
                     "share_of_base_defi_pct": _r(p["base_tvl_usd"] / total * 100 if total else None),
                     "tvl_change_1d_pct": _r(p["tvl_change_1d_pct"]), "tvl_change_7d_pct": _r(p["tvl_change_7d_pct"]),
                     "overlaps_underlying": p["category"] in OVERLAP_CATEGORIES})
    shares = [p["base_tvl_usd"] / total * 100 for p in defi] if total else []
    hhi = sum(s * s for s in shares) if shares else None
    top3 = sum(shares[:3]) if shares else None

    def wavg(field: str) -> float | None:
        num = den = 0.0
        for p in defi[:50]:
            v = p[field]
            if v is not None:
                num += v * p["base_tvl_usd"]
                den += p["base_tvl_usd"]
        return num / den if den else None

    cats: dict[str, float] = {}
    for p in defi:
        cats[p["category"] or "Unknown"] = cats.get(p["category"] or "Unknown", 0.0) + p["base_tvl_usd"]
    cat_rows = sorted(cats.items(), key=lambda kv: -kv[1])[:10]
    return {
        "base_defi_protocols_count": len(defi),
        "sum_base_defi_protocol_tvl_usd": round(total, 2),
        "top_protocols": rows,
        "concentration": {"hhi": _r(hhi, 1), "hhi_label": _hhi_label(hhi), "top3_share_pct": _r(top3),
                          "leader": defi[0]["protocol"] if defi else None,
                          "leader_share_pct": _r(shares[0]) if shares else None,
                          "basis": "share of summed Base TVL across DeFi protocols (excludes CEX/Bridge categories)"},
        "tvl_weighted_change_1d_pct": _r(wavg("tvl_change_1d_pct")),
        "tvl_weighted_change_7d_pct": _r(wavg("tvl_change_7d_pct")),
        "change_note": "DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a momentum proxy.",
        "category_breakdown": [{"category": c, "base_tvl_usd": round(v, 2), "share_pct": _r(v / total * 100 if total else None)}
                               for c, v in cat_rows],
        "non_defi_context": [{"protocol": p["protocol"], "category": p["category"], "base_tvl_usd": round(p["base_tvl_usd"], 2)}
                             for p in nondefi[:5]],
    }


def _chain_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    c = snap["data"].get("chains")
    if not c:
        return None
    return {"base_tvl_usd": round(c["base_tvl_usd"], 2), "global_tvl_rank": c["rank"], "chains_ranked": c["chains_ranked"],
            "all_chains_tvl_usd": round(c["all_chains_tvl_usd"], 2),
            "share_of_all_defi_tvl_pct": _r(c["share_of_all_defi_tvl_pct"], 3),
            "chains_ranked_above": [{"chain": x["chain"], "tvl_usd": round(x["tvl_usd"], 2)} for x in c["chains_above"]],
            "chains_ranked_below": [{"chain": x["chain"], "tvl_usd": round(x["tvl_usd"], 2)} for x in c["chains_below"]],
            "top5_chains": c["top5_chains"]}


def _stables_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    s = snap["data"].get("stablecoins")
    if not s:
        return None
    rows = s["stablecoins"]
    total = sum(x["supply_usd"] for x in rows)
    prev_d = sum(x["supply_prev_day_usd"] or 0 for x in rows)
    prev_w = sum(x["supply_prev_week_usd"] or 0 for x in rows)
    prev_m = sum(x["supply_prev_month_usd"] or 0 for x in rows)
    usd_total = sum(x["supply_usd"] for x in rows if x["peg_type"] == "peggedUSD")

    def row(x: dict[str, Any]) -> dict[str, Any]:
        return {"symbol": x["symbol"], "name": x["name"], "peg_type": x["peg_type"], "price_usd": x["price_usd"],
                "supply_usd": round(x["supply_usd"], 2), "share_pct": _r(x["supply_usd"] / total * 100 if total else None),
                "change_1d_pct": _r(_pct_change(x["supply_usd"], x["supply_prev_day_usd"])),
                "change_7d_pct": _r(_pct_change(x["supply_usd"], x["supply_prev_week_usd"])),
                "change_30d_pct": _r(_pct_change(x["supply_usd"], x["supply_prev_month_usd"]))}

    by_sym: dict[str, dict[str, Any]] = {}
    for x in rows:
        by_sym.setdefault((x["symbol"] or "").upper(), x)
    featured = {}
    for sym in ("USDC", "USDBC", "DAI", "EURC", "USDT", "USDE"):
        x = by_sym.get(sym)
        featured[sym] = row(x) if x else {"symbol": sym, "supply_usd": 0.0, "note": "not tracked on Base by DefiLlama"}
    usdc_usd = ((by_sym.get("USDC") or {}).get("supply_usd") or 0.0) + ((by_sym.get("USDBC") or {}).get("supply_usd") or 0.0)
    return {
        "total_base_stablecoin_supply_usd": round(total, 2),
        "total_change_1d_pct": _r(_pct_change(total, prev_d)),
        "total_change_7d_pct": _r(_pct_change(total, prev_w)),
        "total_change_30d_pct": _r(_pct_change(total, prev_m)),
        "net_flow_1d_usd": round(total - prev_d, 2) if prev_d else None,
        "net_flow_7d_usd": round(total - prev_w, 2) if prev_w else None,
        "usd_pegged_supply_usd": round(usd_total, 2),
        "stablecoins_tracked": len(rows),
        "usdc_dominance_pct": _r(usdc_usd / total * 100 if total else None),
        "featured": featured,
        "top_stablecoins": [row(x) for x in rows[:TOP_N_STABLES]],
        "valuation_note": "Non-USD pegs converted to USD with DefiLlama stablecoin prices.",
    }


def _yields_block(snap: dict[str, Any]) -> dict[str, Any] | None:
    y = snap["data"].get("yields")
    if not y:
        return None
    pools = y["pools"]

    def row(q: dict[str, Any]) -> dict[str, Any]:
        return {"project": q["project"], "symbol": q["symbol"], "pool_meta": q["pool_meta"], "pool_id": q["pool"],
                "tvl_usd": round(q["tvl_usd"], 2), "apy_pct": _r(q["apy_pct"], 3), "apy_base_pct": _r(q["apy_base_pct"], 3),
                "apy_reward_pct": _r(q["apy_reward_pct"], 3), "apy_mean_30d_pct": _r(q["apy_mean_30d_pct"], 3),
                "stablecoin": q["stablecoin"], "il_risk": q["il_risk"]}

    by_tvl = sorted(pools, key=lambda q: -q["tvl_usd"])
    stable = [q for q in pools if q["stablecoin"] and q["apy_pct"] is not None and 0 < q["apy_pct"] < 100]
    stable_by_apy = sorted(stable, key=lambda q: -q["apy_pct"])
    projects: dict[str, dict[str, Any]] = {}
    for q in pools:
        pr = projects.setdefault(q["project"], {"project": q["project"], "pools": 0, "tvl_usd": 0.0, "best_stable_apy_pct": None})
        pr["pools"] += 1
        pr["tvl_usd"] += q["tvl_usd"]
        if q["stablecoin"] and q["apy_pct"] is not None and 0 < q["apy_pct"] < 100:
            pr["best_stable_apy_pct"] = max(pr["best_stable_apy_pct"] or 0.0, q["apy_pct"])
    proj_rows = sorted(projects.values(), key=lambda p: -p["tvl_usd"])[:10]
    w_num = sum(q["apy_pct"] * q["tvl_usd"] for q in stable)
    w_den = sum(q["tvl_usd"] for q in stable)
    return {
        "min_pool_tvl_usd": MIN_POOL_TVL,
        "base_pools_total": y["base_pools_total"],
        "base_pools_above_min_tvl": len(pools),
        "top_pools_by_tvl": [row(q) for q in by_tvl[:TOP_N_POOLS]],
        "top_stablecoin_pools_by_apy": [row(q) for q in stable_by_apy[:10]],
        "tvl_weighted_stablecoin_apy_pct": _r(w_num / w_den, 3) if w_den else None,
        "best_stablecoin_pool": row(stable_by_apy[0]) if stable_by_apy else None,
        "projects": [{"project": p["project"], "pools_above_min_tvl": p["pools"], "tvl_usd": round(p["tvl_usd"], 2),
                      "best_stable_apy_pct": _r(p["best_stable_apy_pct"], 3)} for p in proj_rows],
    }


# ---------------------------------------------------------------- handlers

async def base_tvl_protocols() -> dict[str, Any]:
    snap = await _gather(["chains", "protocols", "base_gas", "eth_price"])
    chain = _chain_block(snap)
    protos = _protocols_block(snap)
    if chain is None and protos is None:
        raise RuntimeError("Base chain TVL and protocol data unavailable: " + "; ".join(snap["upstream_errors"]))
    out = _meta(snap)
    out["base_chain"] = chain
    out["base_defi"] = protos
    out["base_network"] = _gas_block(snap)
    parts = []
    if chain:
        parts.append(f"Base chain TVL is {_usd(chain['base_tvl_usd'])}, rank #{chain['global_tvl_rank']} of "
                     f"{chain['chains_ranked']} chains ({chain['share_of_all_defi_tvl_pct']}% of all-chain DeFi TVL).")
    if protos and protos["top_protocols"]:
        t = protos["top_protocols"]
        c = protos["concentration"]
        parts.append("Top Base DeFi protocols: " + ", ".join(f"{p['protocol']} {_usd(p['base_tvl_usd'])}" for p in t[:3])
                     + f". Top-3 share {c['top3_share_pct']}%, HHI {c['hhi']} ({c['hhi_label']}); TVL-weighted protocol "
                     f"change {_spct(protos['tvl_weighted_change_1d_pct'])} 1d / {_spct(protos['tvl_weighted_change_7d_pct'])} 7d.")
    g = out["base_network"]
    if g:
        cost = "n/a" if g["erc20_transfer_cost_usd"] is None else f"${g['erc20_transfer_cost_usd']}"
        parts.append(f"Base block {g['block_number']}, gas {g['gas_price_gwei']} gwei, ERC-20 transfer ~{cost}.")
    out["summary"] = " ".join(parts)
    return out


async def base_yields_stablecoins() -> dict[str, Any]:
    snap = await _gather(["stablecoins", "yields"])
    st = _stables_block(snap)
    yl = _yields_block(snap)
    if st is None and yl is None:
        raise RuntimeError("Base stablecoin and yield data unavailable: " + "; ".join(snap["upstream_errors"]))
    out = _meta(snap)
    out["base_stablecoins"] = st
    out["base_yields"] = yl
    parts = []
    if st:
        f = st["featured"]
        parts.append(f"Base stablecoin supply {_usd(st['total_base_stablecoin_supply_usd'])} "
                     f"({_spct(st['total_change_1d_pct'])} 1d, {_spct(st['total_change_7d_pct'])} 7d); USDC dominance "
                     f"{st['usdc_dominance_pct']}%.")
        parts.append("Featured: " + ", ".join(
            f"{k} {_usd(v.get('supply_usd'))}" for k, v in f.items() if k in ("USDC", "USDBC", "DAI", "EURC", "USDT")) + ".")
    if yl:
        b = yl["best_stablecoin_pool"]
        parts.append(f"{yl['base_pools_above_min_tvl']} Base pools with TVL >= $1M; TVL-weighted stablecoin APY "
                     f"{yl['tvl_weighted_stablecoin_apy_pct']}%"
                     + (f"; best stablecoin pool {b['project']} {b['symbol']} at {b['apy_pct']}% APY ({_usd(b['tvl_usd'])})." if b else "."))
    out["summary"] = " ".join(parts)
    return out


def _inflow_label(d1: float | None, d7: float | None) -> str:
    v = d7 if d7 is not None else d1
    if v is None:
        return "unknown"
    return "inflows" if v > 1.0 else ("outflows" if v < -1.0 else "flat")


async def base_ecosystem_brief() -> dict[str, Any]:
    snap = await _gather(["chains", "protocols", "base_gas", "eth_price", "stablecoins", "yields", "payai_bazaar"])
    chain = _chain_block(snap)
    protos = _protocols_block(snap)
    gas = _gas_block(snap)
    st = _stables_block(snap)
    yl = _yields_block(snap)
    bz = snap["data"].get("payai_bazaar")
    if not any((chain, protos, st, yl, bz)):
        raise RuntimeError("all Base ecosystem sources unavailable: " + "; ".join(snap["upstream_errors"]))
    out = _meta(snap)

    inflow = _inflow_label(st["total_change_1d_pct"] if st else None, st["total_change_7d_pct"] if st else None)
    out["capital_flows"] = None if not st else {
        "signal": inflow, "stablecoin_supply_usd": st["total_base_stablecoin_supply_usd"],
        "stablecoin_change_1d_pct": st["total_change_1d_pct"], "stablecoin_change_7d_pct": st["total_change_7d_pct"],
        "net_flow_7d_usd": st["net_flow_7d_usd"],
        "protocol_tvl_weighted_change_7d_pct": protos["tvl_weighted_change_7d_pct"] if protos else None,
        "rule": "inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else flat"}
    out["base_chain"] = chain
    out["top_protocols"] = None if not protos else {
        "leader": protos["concentration"]["leader"], "leader_share_pct": protos["concentration"]["leader_share_pct"],
        "top3_share_pct": protos["concentration"]["top3_share_pct"], "hhi": protos["concentration"]["hhi"],
        "hhi_label": protos["concentration"]["hhi_label"],
        "top5": [{k: p[k] for k in ("protocol", "category", "base_tvl_usd", "share_of_base_defi_pct", "tvl_change_7d_pct")}
                 for p in protos["top_protocols"][:5]]}
    out["stablecoins"] = None if not st else {k: st[k] for k in (
        "total_base_stablecoin_supply_usd", "total_change_1d_pct", "total_change_7d_pct", "usdc_dominance_pct")}
    if st:
        out["stablecoins"]["featured"] = {k: v.get("supply_usd") for k, v in st["featured"].items()}
    out["top_yields"] = None if not yl else {
        "tvl_weighted_stablecoin_apy_pct": yl["tvl_weighted_stablecoin_apy_pct"],
        "best_stablecoin_pool": yl["best_stablecoin_pool"],
        "top_stablecoin_pools_by_apy": yl["top_stablecoin_pools_by_apy"][:5],
        "top_pools_by_tvl": yl["top_pools_by_tvl"][:5]}
    out["base_network"] = gas
    out["x402_agent_economy"] = None if not bz else {
        "source": BAZAAR_URL, "payai_bazaar_indexed_resources": bz["indexed_x402_resources"],
        "x402_version": bz["x402_version"], "note": "pagination.total across the PayAI Bazaar discovery index (all networks)."}

    s: list[str] = []
    if chain:
        s.append(f"Base holds {_usd(chain['base_tvl_usd'])} TVL, #{chain['global_tvl_rank']} among {chain['chains_ranked']} "
                 f"chains ({chain['share_of_all_defi_tvl_pct']}% of all DeFi TVL).")
    if st:
        s.append(f"Base stablecoin supply is {_usd(st['total_base_stablecoin_supply_usd'])} "
                 f"({_spct(st['total_change_1d_pct'])} 1d, {_spct(st['total_change_7d_pct'])} 7d), signalling {inflow}; "
                 f"USDC dominance {st['usdc_dominance_pct']}%.")
    if protos and protos["top_protocols"]:
        c = protos["concentration"]
        s.append(f"{c['leader']} leads Base DeFi with {c['leader_share_pct']}% share (top-3 {c['top3_share_pct']}%, "
                 f"HHI {c['hhi']}, {c['hhi_label']}).")
    if yl:
        b = yl["best_stablecoin_pool"]
        s.append(f"TVL-weighted Base stablecoin APY is {yl['tvl_weighted_stablecoin_apy_pct']}%"
                 + (f", with {b['project']} {b['symbol']} best at {b['apy_pct']}% ({_usd(b['tvl_usd'])} TVL)." if b else "."))
    if gas:
        s.append(f"Base gas is {gas['gas_price_gwei']} gwei at block {gas['block_number']}"
                 + (f" (~${gas['erc20_transfer_cost_usd']} per ERC-20 transfer)." if gas["erc20_transfer_cost_usd"] is not None else "."))
    if bz:
        s.append(f"The PayAI x402 Bazaar indexes {bz['indexed_x402_resources']:,} paid resources, showing the scale of the "
                 f"agent payment economy.")
    s.append("Informational only; not financial advice.")
    out["agent_brief"] = " ".join(s)
    return out
