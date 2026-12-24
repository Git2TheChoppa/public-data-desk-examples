"""EVM gas, blob fee & L2 execution-cost analytics for evm-gas-blob-intel.

All upstream sources are public, unauthenticated JSON endpoints (zero paid keys):
- Ethereum L1 RPCs: ethereum-rpc.publicnode.com, rpc.flashbots.net, eth.drpc.org, mainnet.gateway.tenderly.co, cloudflare-eth.com
  (eth_feeHistory, eth_blobBaseFee, eth_gasPrice, latest block)
- Base RPCs: mainnet.base.org, base-rpc.publicnode.com, base.drpc.org, base-mainnet.public.blastapi.io, base.gateway.tenderly.co
- Arbitrum RPCs: arb1.arbitrum.io/rpc, arbitrum-one-rpc.publicnode.com, arbitrum.drpc.org, arbitrum-one.public.blastapi.io
- Optimism RPCs: mainnet.optimism.io, optimism-rpc.publicnode.com, optimism.drpc.org, optimism.gateway.tenderly.co
- Polygon RPCs: polygon-bor-rpc.publicnode.com, polygon.drpc.org, polygon.gateway.tenderly.co, polygon-rpc.com
- ETH / POL USD: Coinbase spot -> CoinPaprika -> CoinGecko
"""

from __future__ import annotations

import asyncio
import statistics
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

UA = {"User-Agent": "evm-gas-blob-intel/1.0 (+x402)", "Accept": "application/json"}

RPCS: dict[str, list[str]] = {
    "ethereum": ["https://ethereum-rpc.publicnode.com", "https://rpc.flashbots.net", "https://eth.drpc.org",
                 "https://mainnet.gateway.tenderly.co", "https://cloudflare-eth.com"],
    "base": ["https://mainnet.base.org", "https://base-rpc.publicnode.com", "https://base.drpc.org",
             "https://base-mainnet.public.blastapi.io", "https://base.gateway.tenderly.co"],
    "arbitrum": ["https://arb1.arbitrum.io/rpc", "https://arbitrum-one-rpc.publicnode.com", "https://arbitrum.drpc.org",
                 "https://arbitrum-one.public.blastapi.io"],
    "optimism": ["https://mainnet.optimism.io", "https://optimism-rpc.publicnode.com", "https://optimism.drpc.org",
                 "https://optimism.gateway.tenderly.co"],
    "polygon": ["https://polygon-bor-rpc.publicnode.com", "https://polygon.drpc.org", "https://polygon-rpc.com",
                "https://polygon.gateway.tenderly.co"],
}
CHAIN_META = {
    "ethereum": {"name": "Ethereum", "chain_id": 1, "native": "ETH", "type": "L1"},
    "base": {"name": "Base", "chain_id": 8453, "native": "ETH", "type": "L2 (OP Stack)"},
    "arbitrum": {"name": "Arbitrum One", "chain_id": 42161, "native": "ETH", "type": "L2 (Nitro)"},
    "optimism": {"name": "OP Mainnet", "chain_id": 10, "native": "ETH", "type": "L2 (OP Stack)"},
    "polygon": {"name": "Polygon PoS", "chain_id": 137, "native": "POL", "type": "sidechain / PoS"},
}
L2_CHAINS = ["base", "arbitrum", "optimism", "polygon"]
CHAIN_ALIASES = {
    "base": "base", "arb": "arbitrum", "arbitrum": "arbitrum", "arbitrum-one": "arbitrum", "arbitrum one": "arbitrum",
    "op": "optimism", "optimism": "optimism", "op mainnet": "optimism",
    "polygon": "polygon", "pol": "polygon", "matic": "polygon", "polygon pos": "polygon", "polygon-pos": "polygon",
}

GAS_UNITS = {"eth_transfer": 21000, "erc20_transfer": 65000, "swap": 150000}
L1_DATA_BYTES = {"eth_transfer": 110, "erc20_transfer": 140, "swap": 260}  # approx calldata bytes posted to L1

OP_ORACLE = "0x420000000000000000000000000000000000000F"
ARB_GAS_INFO = "0x000000000000000000000000000000000000006C"
SEL_L1_BASE_FEE = "0x519b4bd3"     # OP GasPriceOracle.l1BaseFee()
SEL_BASE_FEE_SCALAR = "0xc5985918"  # OP GasPriceOracle.baseFeeScalar()
SEL_BLOB_BASE_FEE = "0xf8206140"   # OP GasPriceOracle.blobBaseFee()
SEL_BLOB_SCALAR = "0x68d5dca6"     # OP GasPriceOracle.blobBaseFeeScalar()
SEL_ARB_PRICES = "0x41b247a8"      # ArbGasInfo.getPricesInWei()

GAS_TTL = 20.0
PRICE_TTL = 60.0
L1_BLOCKS = 120  # ~24 min of L1 history for the timing regime
RPC_TIMEOUT = 6.0

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(RPC_TIMEOUT, connect=4.0), headers=UA, follow_redirects=True)
    return _client


async def cached(key: str, loader: Callable[[], Awaitable[Any]], ttl: float) -> tuple[Any, bool]:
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


def _hx(x: Any) -> int | None:
    try:
        return int(x, 16) if isinstance(x, str) else (int(x) if x is not None and not isinstance(x, bool) else None)
    except Exception:
        return None


def _gwei(wei: float | int | None) -> float | None:
    return None if wei is None else round(wei / 1e9, 6)


def _r(x: float | None, n: int = 6) -> float | None:
    return None if x is None else round(x, n)


def _ord(x: float | None) -> str:
    if x is None:
        return "n/a"
    n = int(round(x))
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def _usd(x: float | None) -> float | None:
    if x is None:
        return None
    return round(x, 8) if x < 0.01 else round(x, 4)


# ---------------------------------------------------------------- RPC plumbing
async def _rpc_batch(url: str, calls: list[tuple[str, list[Any]]]) -> list[Any]:
    """POST JSON-RPC in chunks of <=3 (drpc free plan rejects larger batches)."""
    out: list[Any] = [None] * len(calls)
    chunks = [(i, calls[i:i + 3]) for i in range(0, len(calls), 3)]

    async def one(start: int, chunk: list[tuple[str, list[Any]]]) -> None:
        body = [{"jsonrpc": "2.0", "id": start + j, "method": m, "params": p} for j, (m, p) in enumerate(chunk)]
        resp = await _http().post(url, json=body if len(body) > 1 else body[0])
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise RuntimeError("bad rpc response")
        for item in data:
            if isinstance(item, dict) and "result" in item and isinstance(item.get("id"), int):
                out[item["id"]] = item["result"]

    await asyncio.gather(*(one(s, c) for s, c in chunks))
    return out


def _l1_calls() -> list[tuple[str, list[Any]]]:
    return [
        ("eth_feeHistory", [hex(L1_BLOCKS), "latest", [10, 25, 50, 75, 90]]),
        ("eth_gasPrice", []),
        ("eth_getBlockByNumber", ["latest", False]),
    ]


def _l2_calls(chain: str) -> list[tuple[str, list[Any]]]:
    calls = [
        ("eth_feeHistory", ["0xa", "latest", [10, 25, 50, 75, 90]]),
        ("eth_gasPrice", []),
        ("eth_getBlockByNumber", ["latest", False]),
    ]
    if chain in ("base", "optimism"):
        for sel in (SEL_L1_BASE_FEE, SEL_BASE_FEE_SCALAR, SEL_BLOB_BASE_FEE, SEL_BLOB_SCALAR):
            calls.append(("eth_call", [{"to": OP_ORACLE, "data": sel}, "latest"]))
    elif chain == "arbitrum":
        calls.append(("eth_call", [{"to": ARB_GAS_INFO, "data": SEL_ARB_PRICES}, "latest"]))
    return calls


async def _load_chain(chain: str) -> dict[str, Any]:
    errors: list[str] = []
    calls = _l1_calls() if chain == "ethereum" else _l2_calls(chain)
    for url in RPCS[chain]:
        try:
            try:
                res = await _rpc_batch(url, calls)
            except Exception:
                if chain != "ethereum":
                    raise
                res = [None]
            if chain == "ethereum" and (not isinstance(res[0], dict) or not res[0].get("baseFeePerGas")):
                # some RPCs (e.g. cloudflare-eth.com) cap feeHistory at 10 blocks
                res = await _rpc_batch(url, [("eth_feeHistory", ["0xa", "latest", [10, 25, 50, 75, 90]])] + calls[1:])
            if chain == "ethereum":
                try:
                    res += await _rpc_batch(url, [("eth_blobBaseFee", [])])
                except Exception:  # noqa: BLE001  (feeHistory baseFeePerBlobGas is the fallback)
                    res.append(None)
            if not isinstance(res[0], dict) or not res[0].get("baseFeePerGas"):
                raise RuntimeError("feeHistory unavailable")
            if not isinstance(res[2], dict) or res[2].get("baseFeePerGas") is None:
                raise RuntimeError("latest block unavailable")
            return {"rpc": url, "results": res, "rpc_errors": errors}
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{url}: {type(exc).__name__}: {str(exc)[:80]}")
    raise RuntimeError(f"all {chain} RPCs failed: " + "; ".join(errors))


async def chain_data(chain: str) -> tuple[dict[str, Any], bool]:
    return await cached(f"chain:{chain}", lambda: _load_chain(chain), GAS_TTL)


# ---------------------------------------------------------------- prices
async def _coinbase(sym: str) -> float | None:
    r = await _http().get(f"https://api.coinbase.com/v2/prices/{sym}-USD/spot")
    r.raise_for_status()
    return float(r.json()["data"]["amount"])


async def _coinpaprika(pid: str) -> float | None:
    r = await _http().get(f"https://api.coinpaprika.com/v1/tickers/{pid}", follow_redirects=True)
    r.raise_for_status()
    return float(r.json()["quotes"]["USD"]["price"])


async def _coingecko(cid: str) -> float | None:
    r = await _http().get("https://api.coingecko.com/api/v3/simple/price", params={"ids": cid, "vs_currencies": "usd"})
    r.raise_for_status()
    return float(r.json()[cid]["usd"])


async def _load_price(native: str) -> dict[str, Any]:
    if native == "ETH":
        sources = [("coinbase:ETH-USD", lambda: _coinbase("ETH")), ("coinpaprika:eth-ethereum", lambda: _coinpaprika("eth-ethereum")),
                   ("coingecko:ethereum", lambda: _coingecko("ethereum"))]
    else:
        sources = [("coinbase:POL-USD", lambda: _coinbase("POL")), ("coinbase:MATIC-USD", lambda: _coinbase("MATIC")),
                   ("coinpaprika:pol-polygon-ecosystem-token", lambda: _coinpaprika("pol-polygon-ecosystem-token")),
                   ("coingecko:polygon-ecosystem-token", lambda: _coingecko("polygon-ecosystem-token"))]
    errors = []
    for name, fn in sources:
        try:
            v = await fn()
            if v and v > 0:
                return {"usd": v, "source": name, "errors": errors}
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {type(exc).__name__}")
    raise RuntimeError(f"no {native} price: " + "; ".join(errors))


async def prices() -> tuple[dict[str, Any], list[str]]:
    out: dict[str, Any] = {}
    errs: list[str] = []
    res = await asyncio.gather(*(cached(f"px:{n}", (lambda n=n: _load_price(n)), PRICE_TTL) for n in ("ETH", "POL")),
                               return_exceptions=True)
    for n, r in zip(("ETH", "POL"), res):
        if isinstance(r, BaseException):
            out[n] = {"usd": None, "source": None}
            errs.append(str(r)[:160])
        else:
            val, stale = r
            out[n] = {"usd": val["usd"], "source": val["source"], "stale": stale}
    return out, errs


# ---------------------------------------------------------------- fee parsing
def _pct_rewards(fh: dict[str, Any]) -> dict[str, float | None]:
    rewards = (fh.get("reward") or [])[-10:]
    labels = ["p10", "p25", "p50", "p75", "p90"]
    out: dict[str, float | None] = {}
    for i, lab in enumerate(labels):
        vals = [_hx(rw[i]) for rw in rewards if isinstance(rw, list) and len(rw) > i and _hx(rw[i]) is not None]
        out[lab] = statistics.median(vals) if vals else None
    return out


def _parse_common(chain: str, d: dict[str, Any]) -> dict[str, Any]:
    fh, gas_price, blk = d["results"][0], _hx(d["results"][1]), d["results"][2]
    base_fees = [_hx(b) for b in fh.get("baseFeePerGas") or []]
    next_base = base_fees[-1] if base_fees else _hx(blk.get("baseFeePerGas"))
    latest_base = _hx(blk.get("baseFeePerGas"))
    pr = _pct_rewards(fh)
    p50 = pr["p50"] if pr["p50"] is not None else 0
    if chain == "optimism" and gas_price is not None and latest_base is not None and gas_price > latest_base:
        # OP nodes report eth_gasPrice = base + suggested tip, while feeHistory rewards can be ~0
        p50 = max(p50, gas_price - latest_base)
    ratios = [float(x) for x in fh.get("gasUsedRatio") or [] if x is not None]
    return {
        "chain": chain, **CHAIN_META[chain],
        "block_number": _hx(blk.get("number")),
        "block_timestamp": _hx(blk.get("timestamp")),
        "rpc": d["rpc"],
        "base_fee_wei": next_base,
        "base_fee_gwei": _gwei(next_base),
        "latest_block_base_fee_gwei": _gwei(latest_base),
        "priority_fee_gwei": {k: _gwei(v) for k, v in pr.items()},
        "suggested_priority_fee_gwei": _gwei(p50),
        "gas_price_gwei": _gwei(gas_price),
        "effective_gas_price_gwei": _gwei((next_base or 0) + p50),
        "avg_block_gas_used_ratio_10": _r(statistics.mean(ratios[-10:]), 4) if ratios else None,
        "_fh": fh, "_blk": blk, "_prio_wei": p50, "_base_wei": next_base or 0,
    }


def _costs(gas_price_wei: float, native_usd: float | None, l1_fee_wei: dict[str, float] | None) -> dict[str, Any]:
    out = {}
    for op, units in GAS_UNITS.items():
        exec_native = gas_price_wei * units / 1e18
        l1_native = (l1_fee_wei or {}).get(op, 0.0) / 1e18
        total_native = exec_native + l1_native
        row: dict[str, Any] = {
            "gas_units": units,
            "execution_fee_native": _r(exec_native, 12),
            "execution_fee_usd": _usd(exec_native * native_usd) if native_usd else None,
        }
        if l1_fee_wei is not None:
            row["l1_data_fee_native"] = _r(l1_native, 12)
            row["l1_data_fee_usd"] = _usd(l1_native * native_usd) if native_usd else None
        row["total_native"] = _r(total_native, 12)
        row["total_usd"] = _usd(total_native * native_usd) if native_usd else None
        out[op] = row
    return out


def _l1_data_fees(chain: str, d: dict[str, Any]) -> tuple[dict[str, float] | None, dict[str, Any]]:
    res = d["results"]
    try:
        if chain in ("base", "optimism"):
            l1_base, scalar, blob_base, blob_scalar = (_hx(res[i]) for i in range(3, 7))
            if l1_base is None or scalar is None:
                return None, {"available": False}
            # Ecotone+: fee ~= calldata_gas * (16*scalar*l1BaseFee + blob_scalar*blobBaseFee) / 16e6
            # Fjord linear regression on compressed size: est = max(100, -42.5856 + 0.8365*768*flz_ratio)*16 (wei-units /1e6)
            # Non-zero-heavy calldata compresses to roughly its own length (flz ~ 1/1.07); +~110B envelope for a signed tx.
            def fjord(tx_bytes: float) -> float:
                est = max(100.0, -42.5856 + 0.8365 * tx_bytes / 1.07)
                return (16 * scalar * l1_base + (blob_scalar or 0) * (blob_base or 0)) * est / 1e6
            fees = {op: fjord(b + 110) for op, b in L1_DATA_BYTES.items()}
            return fees, {"available": True, "method": "OP Stack GasPriceOracle (Fjord formula, estimate)",
                          "l1_base_fee_gwei": _gwei(l1_base), "base_fee_scalar": scalar,
                          "l1_blob_base_fee_gwei": _gwei(blob_base), "blob_base_fee_scalar": blob_scalar,
                          "est_swap_l1_data_fee_wei": _r(fees["swap"], 0)}
        if chain == "arbitrum":
            raw = res[3]
            if not isinstance(raw, str) or len(raw) < 2 + 64 * 6:
                return None, {"available": False}
            words = [int(raw[2 + 64 * i: 2 + 64 * (i + 1)], 16) for i in range(6)]
            per_l1_byte = words[1]
            fees = {op: per_l1_byte * b for op, b in L1_DATA_BYTES.items()}
            return fees, {"available": True, "method": "ArbGasInfo.getPricesInWei (per L1 calldata byte, estimate)",
                          "per_l1_calldata_byte_wei": per_l1_byte, "l1_base_fee_estimate_gwei": _gwei(words[5])}
    except Exception:  # noqa: BLE001
        pass
    return None, {"available": False}


# ---------------------------------------------------------------- L1
def _percentile(vals: list[float], x: float) -> float | None:
    if not vals:
        return None
    return round(100.0 * sum(1 for v in vals if v <= x) / len(vals), 1)


def _regime(base_gwei: float, pct: float | None, util: float | None) -> tuple[str, str]:
    if base_gwei >= 30 or (pct is not None and pct >= 90 and base_gwei >= 5) or (util is not None and util >= 0.9 and base_gwei >= 10):
        return "congested", "wait if the transaction is not urgent; prefer an L2"
    if base_gwei < 3 and (pct is None or pct <= 60) and (util is None or util < 0.75):
        return "low", "good time to execute on L1"
    return "normal", "typical L1 fees; execute when convenient, L2s are still much cheaper"


async def l1_snapshot() -> dict[str, Any]:
    (d, stale), (px, px_err) = await asyncio.gather(chain_data("ethereum"), prices())
    c = _parse_common("ethereum", d)
    fh, blk = c["_fh"], c["_blk"]
    blob_hist = [_hx(b) for b in fh.get("baseFeePerBlobGas") or []]
    blob_fee = _hx(d["results"][3])
    if blob_fee is None:
        blob_fee = blob_hist[-1] if blob_hist else None
    blob_ratios = [float(x) for x in fh.get("blobGasUsedRatio") or [] if x is not None]
    base_hist = [_hx(b) / 1e9 for b in fh.get("baseFeePerGas") or [] if _hx(b) is not None]
    base_gwei = c["base_fee_gwei"] or 0.0
    pct = _percentile(base_hist[:-1], base_gwei)
    util = c["avg_block_gas_used_ratio_10"]
    regime, advice = _regime(base_gwei, pct, util)
    eth_usd = px["ETH"]["usd"]
    eff_wei = c["_base_wei"] + c["_prio_wei"]
    trend = "flat"
    if len(blob_hist) >= 11:
        if blob_hist[-1] > blob_hist[-11] * 1.2:
            trend = "rising"
        elif blob_hist[-1] < blob_hist[-11] * 0.8:
            trend = "falling"
    out = {k: v for k, v in c.items() if not k.startswith("_")}
    out.update({
        "priority_fee_window_blocks": 10,
        "base_fee_stats_gwei": {
            "window_blocks": len(base_hist),
            "min": _r(min(base_hist), 6) if base_hist else None,
            "median": _r(statistics.median(base_hist), 6) if base_hist else None,
            "max": _r(max(base_hist), 6) if base_hist else None,
            "current_percentile_in_window": pct,
        },
        "blob_market": {
            "blob_base_fee_wei": blob_fee,
            "blob_base_fee_gwei": _gwei(blob_fee),
            "blob_gas_used_ratio_latest_block": _r(blob_ratios[-1], 4) if blob_ratios else None,
            "blob_gas_used_ratio_avg_10": _r(statistics.mean(blob_ratios[-10:]), 4) if blob_ratios else None,
            "latest_block_blob_gas_used": _hx(blk.get("blobGasUsed")),
            "latest_block_excess_blob_gas": _hx(blk.get("excessBlobGas")),
            "blob_base_fee_trend_10_blocks": trend,
            "est_cost_per_blob_usd": _usd(blob_fee * 131072 / 1e18 * eth_usd) if blob_fee is not None and eth_usd else None,
        },
        "estimated_costs": _costs(eff_wei, eth_usd, None),
        "execution_timing_regime": regime,
        "timing_advice": advice,
        "prices_usd": {"ETH": eth_usd},
        "sources": {"rpc": d["rpc"], "eth_price": px["ETH"]["source"], "stale_cache": stale,
                    "rpc_fallback_errors": d["rpc_errors"], "price_errors": px_err},
    })
    return out


async def l2_snapshot(chain: str, px: dict[str, Any]) -> dict[str, Any]:
    d, stale = await chain_data(chain)
    c = _parse_common(chain, d)
    native = CHAIN_META[chain]["native"]
    native_usd = px[native]["usd"]
    l1_fees, l1_info = _l1_data_fees(chain, d)
    if chain == "polygon":
        l1_fees, l1_info = None, {"available": False, "note": "Polygon PoS has no L1 data fee"}
    eff_wei = c["_base_wei"] + c["_prio_wei"]
    out = {k: v for k, v in c.items() if not k.startswith("_")}
    out.update({
        "native_token_usd": native_usd,
        "l1_data_fee": l1_info,
        "estimated_costs": _costs(eff_wei, native_usd, l1_fees),
        "stale_cache": stale,
        "rpc_fallback_errors": d["rpc_errors"],
    })
    return out


async def all_l2(chains: list[str]) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    px, px_err = await prices()
    res = await asyncio.gather(*(l2_snapshot(c, px) for c in chains), return_exceptions=True)
    ok: list[dict[str, Any]] = []
    errs = list(px_err)
    for c, r in zip(chains, res):
        if isinstance(r, BaseException):
            errs.append(f"{c}: {str(r)[:200]}")
        else:
            ok.append(r)
    return ok, errs, px


def parse_chains(chains: str | None) -> list[str]:
    if not chains or not chains.strip():
        return list(L2_CHAINS)
    out: list[str] = []
    for part in chains.replace(";", ",").split(","):
        p = part.strip().lower()
        if not p:
            continue
        k = CHAIN_ALIASES.get(p)
        if k is None:
            raise LookupError(f"unknown L2 chain '{part.strip()}'; use base, arbitrum, optimism, polygon")
        if k not in out:
            out.append(k)
    return out or list(L2_CHAINS)


OPERATIONS = {
    "swap": "swap", "dex_swap": "swap", "uniswap": "swap", "uniswap_v3_swap": "swap",
    "erc20_transfer": "erc20_transfer", "erc20": "erc20_transfer", "token_transfer": "erc20_transfer", "usdc_transfer": "erc20_transfer",
    "eth_transfer": "eth_transfer", "transfer": "eth_transfer", "native_transfer": "eth_transfer", "send": "eth_transfer",
}


def parse_operation(op: str | None) -> str:
    if not op or not op.strip():
        return "swap"
    k = OPERATIONS.get(op.strip().lower().replace("-", "_").replace(" ", "_"))
    if k is None:
        raise LookupError(f"unknown operation '{op}'; use swap, erc20_transfer or eth_transfer")
    return k


def _rank(rows: list[dict[str, Any]], op: str) -> None:
    def key(r: dict[str, Any]) -> float:
        v = r["estimated_costs"][op]["total_usd"]
        return v if v is not None else float("inf")
    for i, r in enumerate(sorted(rows, key=key), 1):
        r.setdefault("rank_by_operation", {})[op] = i


# ---------------------------------------------------------------- routes
async def l1_gas_blobs() -> dict[str, Any]:
    s = await l1_snapshot()
    ec = s["estimated_costs"]
    bm = s["blob_market"]
    summary = (
        f"Ethereum L1 base fee {s['base_fee_gwei']} gwei, suggested priority fee {s['suggested_priority_fee_gwei']} gwei; "
        f"blob base fee {bm['blob_base_fee_gwei']} gwei ({bm['blob_base_fee_trend_10_blocks']}). "
        f"Est. cost: ETH transfer ${ec['eth_transfer']['total_usd']}, ERC-20 transfer ${ec['erc20_transfer']['total_usd']}, "
        f"Uniswap v3 swap ${ec['swap']['total_usd']}. Regime: {s['execution_timing_regime']}."
    )
    return {
        "as_of": _now(),
        **s,
        "summary": summary,
        "methodology": (
            "base_fee_gwei = next-block base fee from eth_feeHistory; priority fee percentiles (p10/p25/p50/p75/p90) are medians "
            "of the feeHistory reward percentiles across the last 10 blocks. effective gas price = base fee + p50 priority fee. "
            "Blob base fee from eth_blobBaseFee (feeHistory baseFeePerBlobGas fallback); blob utilization = blobGasUsed / target "
            "per block. Costs: 21,000 gas ETH transfer, 65,000 gas ERC-20 transfer, 150,000 gas Uniswap v3 swap x effective gas "
            "price x ETH/USD. Regime uses the base fee level, its percentile over the last ~120 blocks and block fullness."
        ),
    }


async def l2_fee_comparison(chains: str | None = None) -> dict[str, Any]:
    sel = parse_chains(chains)
    rows, errs, px = await all_l2(sel)
    if not rows:
        raise RuntimeError("no L2 data available: " + "; ".join(errs))
    for op in GAS_UNITS:
        _rank(rows, op)
    rows.sort(key=lambda r: r["rank_by_operation"]["swap"])
    cheapest = {op: min(rows, key=lambda r: r["rank_by_operation"][op])["chain"] for op in GAS_UNITS}
    l1 = None
    try:
        l1s = await l1_snapshot()
        l1 = {"chain": "ethereum", "base_fee_gwei": l1s["base_fee_gwei"],
              "effective_gas_price_gwei": l1s["effective_gas_price_gwei"],
              "estimated_costs_usd": {op: l1s["estimated_costs"][op]["total_usd"] for op in GAS_UNITS}}
    except Exception as exc:  # noqa: BLE001
        errs.append(f"ethereum: {str(exc)[:120]}")
    parts = [f"{rw['name']} ${rw['estimated_costs']['swap']['total_usd']}" for rw in rows]
    return {
        "as_of": _now(),
        "filters": {"chains": sel},
        "prices_usd": {"ETH": px["ETH"]["usd"], "POL": px["POL"]["usd"]},
        "cheapest_chain": cheapest,
        "ranked_by_swap_cost": rows,
        "ethereum_l1_reference": l1,
        "upstream_errors": errs,
        "summary": "Estimated swap cost, cheapest first: " + ", ".join(parts) + f". Cheapest for a swap: {cheapest['swap']}.",
        "methodology": (
            "Per chain: eth_feeHistory (10 blocks) next base fee + median p50 priority fee = effective gas price; execution cost = "
            "gas units (21k ETH transfer, 65k ERC-20 transfer, 150k DEX swap) x effective gas price x native-token USD. Base and "
            "Optimism add the OP Stack L1 data fee (Ecotone formula from the GasPriceOracle predeploy); Arbitrum adds its L1 calldata "
            "component (ArbGasInfo per-byte price); total = execution + L1 data fee. Ranked cheapest to most expensive by total swap cost."
        ),
    }


async def execution_cost_brief(operation: str | None = None) -> dict[str, Any]:
    op = parse_operation(operation)
    l1_res, l2_res = await asyncio.gather(l1_snapshot(), all_l2(list(L2_CHAINS)), return_exceptions=True)
    errs: list[str] = []
    l1 = None if isinstance(l1_res, BaseException) else l1_res
    if l1 is None:
        errs.append(f"ethereum: {str(l1_res)[:160]}")
    rows: list[dict[str, Any]] = []
    px = None
    if not isinstance(l2_res, BaseException):
        rows, e2, px = l2_res
        errs += e2
    else:
        errs.append(str(l2_res)[:160])
    if l1 is None and not rows:
        raise RuntimeError("no fee data available: " + "; ".join(errs))

    cands: list[dict[str, Any]] = []
    if l1:
        cands.append({"chain": "ethereum", "name": "Ethereum", "type": "L1",
                      "effective_gas_price_gwei": l1["effective_gas_price_gwei"],
                      "cost_usd": l1["estimated_costs"][op]["total_usd"],
                      "cost_native": l1["estimated_costs"][op]["total_native"], "native": "ETH"})
    for rw in rows:
        ec = rw["estimated_costs"][op]
        cands.append({"chain": rw["chain"], "name": rw["name"], "type": rw["type"],
                      "effective_gas_price_gwei": rw["effective_gas_price_gwei"],
                      "cost_usd": ec["total_usd"], "cost_native": ec["total_native"], "native": rw["native"],
                      "execution_fee_usd": ec["execution_fee_usd"], "l1_data_fee_usd": ec.get("l1_data_fee_usd")})
    priced = [c for c in cands if c["cost_usd"] is not None]
    priced.sort(key=lambda c: c["cost_usd"])
    for i, c in enumerate(priced, 1):
        c["rank"] = i
    cheapest = priced[0] if priced else None
    cheapest_l2 = next((c for c in priced if c["chain"] != "ethereum"), None)
    l1_cost = next((c["cost_usd"] for c in priced if c["chain"] == "ethereum"), None)
    savings_multiple = round(l1_cost / cheapest_l2["cost_usd"], 1) if l1_cost and cheapest_l2 and cheapest_l2["cost_usd"] else None
    savings_usd = _usd(l1_cost - cheapest_l2["cost_usd"]) if l1_cost is not None and cheapest_l2 else None
    regime = l1["execution_timing_regime"] if l1 else "unknown"

    label = {"swap": "DEX swap (~150k gas)", "erc20_transfer": "ERC-20 transfer (~65k gas)", "eth_transfer": "native transfer (21k gas)"}[op]
    lines = [f"Execution cost brief for a {label}."]
    if cheapest:
        lines.append(f"Cheapest chain: {cheapest['name']} at ~${cheapest['cost_usd']}.")
    if l1_cost is not None:
        extra = (f", about {savings_multiple}x the cheapest L2 ({cheapest_l2['name']}), saving ~${savings_usd} per operation."
                 if savings_multiple else ".")
        lines.append(f"Ethereum L1 costs ~${l1_cost}" + extra)
    if l1:
        st = l1["base_fee_stats_gwei"]
        lines.append(f"L1 timing regime: {regime} (base fee {l1['base_fee_gwei']} gwei, {_ord(st['current_percentile_in_window'])} percentile "
                     f"of the last ~{st['window_blocks']} blocks); {l1['timing_advice']}.")
        bm = l1["blob_market"]
        lines.append(f"Blob market: blob base fee {bm['blob_base_fee_gwei']} gwei, {bm['blob_base_fee_trend_10_blocks']}, "
                     f"avg blob utilization {bm['blob_gas_used_ratio_avg_10']}.")
    if priced:
        lines.append("Ranking: " + " < ".join(f"{c['name']} ${c['cost_usd']}" for c in priced) + ".")
    rec = None
    if cheapest:
        if cheapest["chain"] == "ethereum":
            rec = "Execute on Ethereum L1" + (" now" if regime == "low" else "") + "."
        elif regime == "congested":
            rec = f"Use {cheapest['name']}; avoid L1 until congestion eases unless funds only exist on L1."
        else:
            rec = f"Use {cheapest['name']} for lowest cost; L1 is acceptable for L1-only liquidity."

    return {
        "as_of": _now(),
        "operation": op,
        "gas_units": GAS_UNITS[op],
        "recommendation": {
            "cheapest_chain": cheapest["chain"] if cheapest else None,
            "cheapest_cost_usd": cheapest["cost_usd"] if cheapest else None,
            "cheapest_l2": cheapest_l2["chain"] if cheapest_l2 else None,
            "l1_cost_usd": l1_cost,
            "l1_vs_cheapest_l2_savings_multiple": savings_multiple,
            "l1_vs_cheapest_l2_savings_usd": savings_usd,
            "execution_timing_regime": regime,
            "action": rec,
        },
        "ranking_cheapest_first": priced,
        "ethereum_l1": None if not l1 else {
            "block_number": l1["block_number"], "base_fee_gwei": l1["base_fee_gwei"],
            "priority_fee_gwei": l1["priority_fee_gwei"], "effective_gas_price_gwei": l1["effective_gas_price_gwei"],
            "base_fee_stats_gwei": l1["base_fee_stats_gwei"], "avg_block_gas_used_ratio_10": l1["avg_block_gas_used_ratio_10"],
            "blob_market": l1["blob_market"], "execution_timing_regime": regime, "timing_advice": l1["timing_advice"],
            "estimated_costs": l1["estimated_costs"],
        },
        "l2_chains": rows,
        "prices_usd": {"ETH": px["ETH"]["usd"], "POL": px["POL"]["usd"]} if px else None,
        "upstream_errors": errs,
        "agent_brief": " ".join(lines),
        "methodology": (
            "Combines live L1 fees (eth_feeHistory, eth_blobBaseFee) and L2 fees (Base, Arbitrum, Optimism, Polygon) with ETH/POL USD "
            "prices. L2 totals include L1 data-posting fees for OP Stack chains and Arbitrum. savings_multiple = L1 cost / cheapest L2 "
            "cost for the chosen operation. Regime from L1 base fee level, its percentile over the last ~120 blocks and block fullness."
        ),
    }
