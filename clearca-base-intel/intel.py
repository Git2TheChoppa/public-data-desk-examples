"""Live Base on-chain intelligence: token check, wallet profile, gas & pools.

Public data only (Base RPC, DexScreener, Sourcify, GoPlus, honeypot.is). Heuristics, not an audit.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx

CHAIN_ID = 8453
RPCS = [
    os.getenv("BASE_RPC_URL", "https://mainnet.base.org"),
    "https://base-rpc.publicnode.com",
]
USDC = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"
WETH = "0x4200000000000000000000000000000000000006"
ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")

SEL = {
    "name": "0x06fdde03",
    "symbol": "0x95d89b41",
    "decimals": "0x313ce567",
    "totalSupply": "0x18160ddd",
    "owner": "0x8da5cb5b",
    "getReserves": "0x0902f1ac",
    "slot0": "0x3850c7bd",
    "token0": "0x0dfe1681",
    "token1": "0xd21220a7",
}

_cache: dict[str, tuple[float, Any]] = {}


def normalize_address(a: str | None) -> str | None:
    if not a:
        return None
    a = a.strip()
    return a.lower() if ADDR_RE.match(a) else None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def cached(key: str, ttl: float, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = await fn()
    _cache[key] = (time.time(), val)
    return val


class Rpc:
    def __init__(self, client: httpx.AsyncClient):
        self.c = client
        self._id = 0

    async def call(self, method: str, params: list[Any]) -> Any:
        last = None
        for url in RPCS:
            self._id += 1
            try:
                r = await self.c.post(url, json={"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}, timeout=10)
                j = r.json()
                if "result" in j:
                    return j["result"]
                last = j.get("error")
            except Exception as e:  # noqa: BLE001
                last = repr(e)
        raise RuntimeError(f"rpc {method} failed: {last}")

    async def eth_call(self, to: str, data: str) -> str | None:
        try:
            res = await self.call("eth_call", [{"to": to, "data": data}, "latest"])
            return res if res and res != "0x" else None
        except Exception:  # noqa: BLE001
            return None


def _decode_string(hexdata: str | None) -> str | None:
    if not hexdata:
        return None
    try:
        b = bytes.fromhex(hexdata[2:])
        if len(b) >= 64:
            ln = int.from_bytes(b[32:64], "big")
            s = b[64 : 64 + ln]
        else:
            s = b.rstrip(b"\x00")
        return s.decode("utf-8", errors="replace").strip("\x00") or None
    except Exception:  # noqa: BLE001
        return None


def _decode_uint(hexdata: str | None) -> int | None:
    if not hexdata:
        return None
    try:
        return int(hexdata[:66], 16)
    except Exception:  # noqa: BLE001
        return None


def _decode_addr(hexdata: str | None) -> str | None:
    if not hexdata or len(hexdata) < 66:
        return None
    a = "0x" + hexdata[-40:]
    return None if int(a, 16) == 0 else a.lower()


async def _get_json(c: httpx.AsyncClient, url: str, timeout: float = 10) -> tuple[int | None, Any]:
    try:
        r = await c.get(url, timeout=timeout, headers={"accept": "application/json", "user-agent": "clearca-base-intel/1.0"})
        try:
            return r.status_code, r.json()
        except Exception:  # noqa: BLE001
            return r.status_code, None
    except Exception:  # noqa: BLE001
        return None, None


def _f(x: Any) -> float | None:
    try:
        return float(x)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- token check
EIP1967_IMPL = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"


async def token_check(address: str) -> dict[str, Any]:
    async with httpx.AsyncClient() as c:
        rpc = Rpc(c)
        code_t = rpc.call("eth_getCode", [address, "latest"])
        ds_t = _get_json(c, f"https://api.dexscreener.com/token-pairs/v1/base/{address}")
        src_t = _get_json(c, f"https://sourcify.dev/server/v2/contract/{CHAIN_ID}/{address}")
        gp_t = _get_json(c, f"https://api.gopluslabs.io/api/v1/token_security/{CHAIN_ID}?contract_addresses={address}", 15)
        hp_t = _get_json(c, f"https://api.honeypot.is/v2/IsHoneypot?address={address}&chainID={CHAIN_ID}", 15)
        slot_t = rpc.call("eth_getStorageAt", [address, EIP1967_IMPL, "latest"])
        meta_t = asyncio.gather(
            rpc.eth_call(address, SEL["name"]),
            rpc.eth_call(address, SEL["symbol"]),
            rpc.eth_call(address, SEL["decimals"]),
            rpc.eth_call(address, SEL["totalSupply"]),
            rpc.eth_call(address, SEL["owner"]),
        )
        code, ds, src, gp, hp, slot, meta = await asyncio.gather(
            code_t, ds_t, src_t, gp_t, hp_t, slot_t, meta_t, return_exceptions=True
        )

    def ok(x, default=None):
        return default if isinstance(x, Exception) else x

    code = ok(code, "0x") or "0x"
    is_contract = code != "0x"
    name_h, sym_h, dec_h, sup_h, own_h = ok(meta, (None,) * 5)
    decimals = _decode_uint(dec_h)
    supply = _decode_uint(sup_h)
    impl = None
    slot = ok(slot)
    if slot and int(slot, 16) != 0:
        impl = "0x" + slot[-40:]

    # DexScreener
    pairs = []
    ds_status, ds_json = ok(ds, (None, None))
    if isinstance(ds_json, list):
        pairs = [p for p in ds_json if p.get("chainId") == "base"]
    elif isinstance(ds_json, dict):
        pairs = [p for p in (ds_json.get("pairs") or []) if p.get("chainId") == "base"]
    pairs.sort(key=lambda p: _f((p.get("liquidity") or {}).get("usd")) or 0, reverse=True)
    total_liq = sum(_f((p.get("liquidity") or {}).get("usd")) or 0 for p in pairs)
    vol24 = sum(_f((p.get("volume") or {}).get("h24")) or 0 for p in pairs)
    created = [p.get("pairCreatedAt") for p in pairs if p.get("pairCreatedAt")]
    oldest = min(created) if created else None
    top = pairs[0] if pairs else None
    top_pair = None
    if top:
        top_pair = {
            "dex": top.get("dexId"),
            "pair_address": top.get("pairAddress"),
            "labels": top.get("labels"),
            "quote_symbol": (top.get("quoteToken") or {}).get("symbol"),
            "price_usd": top.get("priceUsd"),
            "liquidity_usd": (top.get("liquidity") or {}).get("usd"),
            "volume_h24_usd": (top.get("volume") or {}).get("h24"),
            "txns_h24": (top.get("txns") or {}).get("h24"),
            "price_change_h24_pct": (top.get("priceChange") or {}).get("h24"),
            "fdv": top.get("fdv"),
            "market_cap": top.get("marketCap"),
            "pair_created_at": datetime.fromtimestamp(top["pairCreatedAt"] / 1000, timezone.utc).isoformat()
            if top.get("pairCreatedAt")
            else None,
            "url": top.get("url"),
        }
    ds_token = None
    for p in pairs:
        for side in ("baseToken", "quoteToken"):
            t = p.get(side) or {}
            if (t.get("address") or "").lower() == address:
                ds_token = t
                break
        if ds_token:
            break

    # Sourcify
    src_status, src_json = ok(src, (None, None))
    verification = {
        "verified": bool(isinstance(src_json, dict) and src_json.get("match")),
        "match": (src_json or {}).get("match") if isinstance(src_json, dict) else None,
        "verified_at": (src_json or {}).get("verifiedAt") if isinstance(src_json, dict) else None,
        "source": "sourcify",
    }

    # GoPlus
    gp_status, gp_json = ok(gp, (None, None))
    g = {}
    if isinstance(gp_json, dict):
        g = ((gp_json.get("result") or {}).get(address)) or {}
    goplus = {k: g.get(k) for k in (
        "is_honeypot", "buy_tax", "sell_tax", "is_open_source", "is_proxy", "is_mintable",
        "owner_address", "can_take_back_ownership", "hidden_owner", "transfer_pausable",
        "is_blacklisted", "slippage_modifiable", "cannot_sell_all", "trading_cooldown",
        "is_anti_whale", "holder_count", "lp_holder_count", "creator_address", "creator_percent",
        "owner_percent", "is_in_dex", "trust_list",
    ) if k in g} if g else None

    # honeypot.is
    hp_status, hp_json = ok(hp, (None, None))
    honeypot = None
    if isinstance(hp_json, dict) and ("honeypotResult" in hp_json or "simulationResult" in hp_json):
        sim = hp_json.get("simulationResult") or {}
        honeypot = {
            "is_honeypot": (hp_json.get("honeypotResult") or {}).get("isHoneypot"),
            "buy_tax": sim.get("buyTax"),
            "sell_tax": sim.get("sellTax"),
            "transfer_tax": sim.get("transferTax"),
            "risk": (hp_json.get("summary") or {}).get("risk"),
            "risk_level": (hp_json.get("summary") or {}).get("riskLevel"),
            "flags": [f.get("flag") for f in ((hp_json.get("summary") or {}).get("flags") or []) if isinstance(f, dict)],
        }

    # Heuristic flags
    flags: list[str] = []
    score = 0  # higher = riskier
    if not is_contract:
        flags.append("no_bytecode: address is not a contract on Base")
        score += 100
    if is_contract and not verification["verified"]:
        flags.append("source_not_verified_on_sourcify")
        score += 15
    if impl:
        flags.append(f"eip1967_proxy: implementation {impl}")
        score += 5
    if goplus:
        if goplus.get("is_honeypot") == "1":
            flags.append("goplus_honeypot")
            score += 100
        for k, w in (("hidden_owner", 25), ("can_take_back_ownership", 25), ("transfer_pausable", 15),
                     ("is_blacklisted", 10), ("slippage_modifiable", 20), ("cannot_sell_all", 30), ("is_mintable", 10)):
            if goplus.get(k) == "1":
                flags.append(f"goplus_{k}")
                score += w
        st = _f(goplus.get("sell_tax"))
        bt = _f(goplus.get("buy_tax"))
        if st is not None and st >= 0.10:
            flags.append(f"high_sell_tax:{st}")
            score += 30
        if bt is not None and bt >= 0.10:
            flags.append(f"high_buy_tax:{bt}")
            score += 20
    if honeypot and honeypot.get("is_honeypot"):
        flags.append("honeypot_is_simulation_honeypot")
        score += 100
    if is_contract and not pairs:
        flags.append("no_base_dex_pairs_found")
        score += 15
    elif total_liq < 5000 and pairs:
        flags.append(f"low_liquidity_usd:{round(total_liq, 2)}")
        score += 15
    if oldest:
        age_days = (time.time() * 1000 - oldest) / 86400000
        if age_days < 2:
            flags.append(f"very_new_pair_days:{round(age_days, 2)}")
            score += 10

    risk = "critical" if score >= 100 else "high" if score >= 45 else "medium" if score >= 20 else "low"

    return {
        "chain": "base",
        "chain_id": CHAIN_ID,
        "address": address,
        "generated_at": _now_iso(),
        "is_contract": is_contract,
        "bytecode_size": max(0, (len(code) - 2) // 2),
        "proxy_implementation": impl,
        "token": {
            "name": _decode_string(name_h) or (ds_token or {}).get("name"),
            "symbol": _decode_string(sym_h) or (ds_token or {}).get("symbol"),
            "decimals": decimals,
            "total_supply_raw": str(supply) if supply is not None else None,
            "total_supply": (supply / 10 ** decimals) if (supply is not None and decimals is not None) else None,
            "owner": _decode_addr(own_h),
        },
        "verification": verification,
        "market": {
            "pair_count": len(pairs),
            "total_liquidity_usd": round(total_liq, 2),
            "total_volume_h24_usd": round(vol24, 2),
            "oldest_pair_created_at": datetime.fromtimestamp(oldest / 1000, timezone.utc).isoformat() if oldest else None,
            "top_pair": top_pair,
            "source": "dexscreener",
        },
        "security": {"goplus": goplus, "honeypot_is": honeypot},
        "risk": {"level": risk, "score": min(score, 100), "flags": flags},
        "sources_ok": {
            "dexscreener": ds_status == 200,
            "sourcify": src_status in (200, 404),
            "goplus": bool(goplus),
            "honeypot_is": honeypot is not None,
        },
        "disclaimer": "Heuristic public-data signals only. Not an audit or financial advice.",
    }


# ---------------------------------------------------------------- wallet profile
async def _basename(c: httpx.AsyncClient, address: str) -> str | None:
    # web3.bio aggregates ENS/Basenames; best-effort.
    status, j = await _get_json(c, f"https://api.web3.bio/profile/{address}", 8)
    if status == 200 and isinstance(j, list):
        for p in j:
            if isinstance(p, dict) and p.get("platform") in ("basenames", "ens") and p.get("identity"):
                return p["identity"]
    return None


async def _erc20_balance(rpc: Rpc, token: str, holder: str) -> int | None:
    data = "0x70a08231" + holder[2:].rjust(64, "0")
    return _decode_uint(await rpc.eth_call(token, data))


async def wallet_profile(address: str) -> dict[str, Any]:
    async with httpx.AsyncClient() as c:
        rpc = Rpc(c)
        res = await asyncio.gather(
            rpc.call("eth_getBalance", [address, "latest"]),
            rpc.call("eth_getTransactionCount", [address, "latest"]),
            rpc.call("eth_getCode", [address, "latest"]),
            _erc20_balance(rpc, USDC, address),
            _erc20_balance(rpc, WETH, address),
            rpc.call("eth_blockNumber", []),
            _basename(c, address),
            return_exceptions=True,
        )
    eth, nonce, code, usdc, weth, block, bname = [None if isinstance(x, Exception) else x for x in res]
    eth_wei = int(eth, 16) if eth else 0
    code = code or "0x"
    is_contract = code != "0x"
    delegated = is_contract and code.startswith("0xef0100")
    return {
        "chain": "base",
        "chain_id": CHAIN_ID,
        "address": address,
        "generated_at": _now_iso(),
        "block_number": int(block, 16) if block else None,
        "account_type": "eip7702_delegated_eoa" if delegated else ("contract" if is_contract else "eoa"),
        "bytecode_size": max(0, (len(code) - 2) // 2),
        "tx_count_nonce": int(nonce, 16) if nonce else 0,
        "balances": {
            "ETH": {"wei": str(eth_wei), "formatted": eth_wei / 1e18},
            "USDC": {"raw": str(usdc) if usdc is not None else None, "formatted": usdc / 1e6 if usdc is not None else None, "token": USDC},
            "WETH": {"raw": str(weth) if weth is not None else None, "formatted": weth / 1e18 if weth is not None else None, "token": WETH},
        },
        "name": bname,
        "disclaimer": "Live public Base RPC snapshot. Not financial advice.",
    }


# ---------------------------------------------------------------- gas & pools
async def gas_and_pools() -> dict[str, Any]:
    async def build():
        async with httpx.AsyncClient() as c:
            rpc = Rpc(c)
            blk, gp, prio, ds = await asyncio.gather(
                rpc.call("eth_getBlockByNumber", ["latest", False]),
                rpc.call("eth_gasPrice", []),
                rpc.call("eth_maxPriorityFeePerGas", []),
                _get_json(c, f"https://api.dexscreener.com/token-pairs/v1/base/{WETH}"),
                return_exceptions=True,
            )
        blk = None if isinstance(blk, Exception) else blk
        gp = None if isinstance(gp, Exception) else gp
        prio = None if isinstance(prio, Exception) else prio
        ds_status, ds_json = (None, None) if isinstance(ds, Exception) else ds
        pairs = ds_json if isinstance(ds_json, list) else []
        stables = {USDC, "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca", "0x50c5725949a6f0c72e6c4a641f24049a917db0cb"}
        rows = []
        for p in pairs:
            b = (p.get("baseToken") or {}).get("address", "").lower()
            q = (p.get("quoteToken") or {}).get("address", "").lower()
            if {b, q} & stables and {b, q} & {WETH}:
                rows.append(p)
        rows.sort(key=lambda p: _f((p.get("liquidity") or {}).get("usd")) or 0, reverse=True)
        pools = []
        prices = []
        for p in rows[:12]:
            price = _f(p.get("priceUsd"))
            base_is_weth = (p.get("baseToken") or {}).get("address", "").lower() == WETH
            # priceUsd is the base token's USD price; want WETH USD price
            weth_usd = price if base_is_weth else None
            if not base_is_weth:
                pn = _f(p.get("priceNative"))
                weth_usd = (price / pn) if (price and pn) else None
            if weth_usd:
                prices.append(weth_usd)
            pools.append({
                "dex": p.get("dexId"),
                "pair_address": p.get("pairAddress"),
                "labels": p.get("labels"),
                "base": (p.get("baseToken") or {}).get("symbol"),
                "quote": (p.get("quoteToken") or {}).get("symbol"),
                "weth_price_usd": round(weth_usd, 4) if weth_usd else None,
                "liquidity_usd": (p.get("liquidity") or {}).get("usd"),
                "volume_h24_usd": (p.get("volume") or {}).get("h24"),
            })
        spread = None
        if len(prices) >= 2:
            lo, hi = min(prices), max(prices)
            spread = {"min": round(lo, 4), "max": round(hi, 4), "spread_bps": round((hi - lo) / lo * 10000, 2)}
        base_fee = int(blk["baseFeePerGas"], 16) if blk and blk.get("baseFeePerGas") else None
        return {
            "chain": "base",
            "chain_id": CHAIN_ID,
            "generated_at": _now_iso(),
            "block_number": int(blk["number"], 16) if blk else None,
            "block_timestamp": datetime.fromtimestamp(int(blk["timestamp"], 16), timezone.utc).isoformat() if blk else None,
            "gas": {
                "gas_price_wei": str(int(gp, 16)) if gp else None,
                "gas_price_gwei": int(gp, 16) / 1e9 if gp else None,
                "base_fee_wei": str(base_fee) if base_fee is not None else None,
                "base_fee_gwei": base_fee / 1e9 if base_fee is not None else None,
                "priority_fee_wei": str(int(prio, 16)) if prio else None,
                "priority_fee_gwei": int(prio, 16) / 1e9 if prio else None,
                "est_eth_transfer_cost_eth": (21000 * int(gp, 16)) / 1e18 if gp else None,
            },
            "weth_stable_pools": pools,
            "weth_usd_spread": spread,
            "sources": {"rpc": "base public RPC", "pools": "dexscreener"},
            "disclaimer": "Informational snapshot; quoted prices are not executable quotes.",
        }

    return await cached("gas", 10, build)
