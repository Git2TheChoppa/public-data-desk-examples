"""DexScreener + GoPlus Security public-API analytics for dex-token-risk-intel (no API keys needed)."""

from __future__ import annotations

import asyncio
import math
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

TTL = 45.0
DEX = "https://api.dexscreener.com"
GOPLUS = "https://api.gopluslabs.io/api/v1"
UA = {"User-Agent": "dex-token-risk-intel/1.0 (+x402)", "Accept": "application/json"}

DEFAULT_CHAIN = "base"
DEFAULT_SECURITY_ADDRESS = "0x4200000000000000000000000000000000000006"  # Base WETH
DEFAULT_DD_ADDRESS = "0x940181a94a35a4569e4529a3cdfb74e38fd98631"  # Base AERO

# canonical DexScreener chainId -> GoPlus chain id
CHAINS: dict[str, str] = {
    "base": "8453", "ethereum": "1", "bsc": "56", "arbitrum": "42161", "polygon": "137",
    "optimism": "10", "avalanche": "43114", "solana": "solana",
}
ALIASES: dict[str, str] = {
    "base": "base", "8453": "base",
    "ethereum": "ethereum", "eth": "ethereum", "1": "ethereum", "mainnet": "ethereum",
    "bsc": "bsc", "bnb": "bsc", "binance": "bsc", "56": "bsc",
    "arbitrum": "arbitrum", "arb": "arbitrum", "42161": "arbitrum",
    "polygon": "polygon", "matic": "polygon", "137": "polygon",
    "optimism": "optimism", "op": "optimism", "10": "optimism",
    "avalanche": "avalanche", "avax": "avalanche", "43114": "avalanche",
    "solana": "solana", "sol": "solana",
}
CHAIN_ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
EVM_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
SOL_ADDR_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
BURN_ADDRS = {"0x0000000000000000000000000000000000000000", "0x000000000000000000000000000000000000dead"}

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
        if len(_cache) > 2000:  # bound memory on the free instance
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:500]:
                _cache.pop(k, None)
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


def _flag(x: Any) -> bool | None:
    if x is None or x == "":
        return None
    s = str(x).strip().lower()
    if s in ("1", "true"):
        return True
    if s in ("0", "false"):
        return False
    return None


def _pct(x: Any) -> float | None:
    """GoPlus fractions ('0.05' = 5%) -> percent."""
    v = _f(x)
    return None if v is None else round(v * 100, 4)


def _iso(ms: float | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="seconds")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm_chain(chain: str | None) -> str:
    c = (chain or DEFAULT_CHAIN).strip().lower()
    if c in ALIASES:
        return ALIASES[c]
    if CHAIN_ID_RE.match(c):
        return c  # other DexScreener chains (e.g. sui, ton); GoPlus may be unavailable
    raise LookupError(f"invalid chain '{chain}'")


def norm_address(address: str | None, chain: str, default: str) -> str:
    a = (address or "").strip() or default
    if chain == "solana":
        if not SOL_ADDR_RE.match(a):
            raise LookupError(f"invalid Solana token address '{address}'")
        return a
    if EVM_ADDR_RE.match(a):
        return a.lower()
    if SOL_ADDR_RE.match(a) and not a.startswith("0x"):
        raise LookupError(f"address '{address}' looks like a Solana address; pass chain=solana")
    raise LookupError(f"invalid token address '{address}' (expected 0x + 40 hex chars)")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=8.0), headers=UA, follow_redirects=True)


async def _get_json(c: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None, retries: int = 1) -> Any:
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = await c.get(url, params=params)
            if r.status_code == 429 or r.status_code >= 500:
                last = RuntimeError(f"HTTP {r.status_code} from {url}")
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except (httpx.TransportError, ValueError) as exc:
            last = exc
            await asyncio.sleep(0.5 * (attempt + 1))
    raise RuntimeError(str(last) if last else f"request failed: {url}")


# ---------------------------------------------------------------- DexScreener

def _pair_view(p: dict[str, Any], token: str | None = None) -> dict[str, Any]:
    liq = p.get("liquidity") or {}
    vol = p.get("volume") or {}
    chg = p.get("priceChange") or {}
    tx = p.get("txns") or {}
    created = _f(p.get("pairCreatedAt"))
    age_days = None if created is None else round((time.time() * 1000 - created) / 86_400_000, 2)
    bt, qt = p.get("baseToken") or {}, p.get("quoteToken") or {}
    out = {
        "pair_address": p.get("pairAddress"),
        "dex": p.get("dexId"),
        "labels": p.get("labels"),
        "url": p.get("url"),
        "base_token": {"address": bt.get("address"), "symbol": bt.get("symbol"), "name": bt.get("name")},
        "quote_token": {"address": qt.get("address"), "symbol": qt.get("symbol"), "name": qt.get("name")},
        "price_usd": _f(p.get("priceUsd")),
        "liquidity_usd": _rnd(_f(liq.get("usd"))),
        "volume_usd": {"h1": _rnd(_f(vol.get("h1"))), "h6": _rnd(_f(vol.get("h6"))), "h24": _rnd(_f(vol.get("h24")))},
        "price_change_pct": {"m5": _f(chg.get("m5")), "h1": _f(chg.get("h1")), "h6": _f(chg.get("h6")), "h24": _f(chg.get("h24"))},
        "txns": {k: {"buys": (tx.get(k) or {}).get("buys"), "sells": (tx.get(k) or {}).get("sells")} for k in ("m5", "h1", "h6", "h24")},
        "fdv_usd": _rnd(_f(p.get("fdv"))),
        "market_cap_usd": _rnd(_f(p.get("marketCap"))),
        "pair_created_at": _iso(created),
        "pair_age_days": age_days,
    }
    if token:
        out["token_is_base"] = (bt.get("address") or "").lower() == token.lower()
    return out


def _liq(p: dict[str, Any]) -> float:
    return _f((p.get("liquidity") or {}).get("usd")) or 0.0


async def dex_token_pairs(c: httpx.AsyncClient, chain: str, address: str) -> list[dict[str, Any]]:
    async def load():
        d = await _get_json(c, f"{DEX}/token-pairs/v1/{chain}/{address}")
        return d if isinstance(d, list) else []
    val, _ = await cached(f"pairs:{chain}:{address.lower()}", load)
    return val


async def dex_pair_lookup(c: httpx.AsyncClient, chain: str, address: str) -> dict[str, Any] | None:
    try:
        d = await _get_json(c, f"{DEX}/latest/dex/pairs/{chain}/{address}")
    except Exception:  # noqa: BLE001
        return None
    pairs = (d or {}).get("pairs") or ([d["pair"]] if (d or {}).get("pair") else [])
    return pairs[0] if pairs else None


async def resolve_token(c: httpx.AsyncClient, chain: str, address: str) -> tuple[str, list[dict[str, Any]], str | None]:
    """Return (token_address, pairs, note). If address is a pair address, resolve to its base token."""
    pairs = await dex_token_pairs(c, chain, address)
    if pairs:
        return address, pairs, None
    p = await dex_pair_lookup(c, chain, address)
    if p and (p.get("baseToken") or {}).get("address"):
        tok = p["baseToken"]["address"]
        tok = tok.lower() if tok.startswith("0x") else tok
        pairs = await dex_token_pairs(c, chain, tok)
        return tok, pairs or [p], f"input address {address} is a pair; resolved to base token {tok}"
    return address, [], None


def _pairs_for_token(pairs: list[dict[str, Any]], token: str) -> list[dict[str, Any]]:
    # DexScreener already returns only pairs containing the token (as base or quote); keep all of them so
    # quote-side majors (e.g. USDT/USDC) are not undercounted. Base-side pairs first for price/FDV.
    tl = token.lower()
    base = [p for p in pairs if ((p.get("baseToken") or {}).get("address") or "").lower() == tl]
    quote = [p for p in pairs if p not in base]
    return sorted(base, key=_liq, reverse=True) + sorted(quote, key=_liq, reverse=True) if base else pairs


def _token_meta(pairs: list[dict[str, Any]], token: str) -> dict[str, Any]:
    tl = token.lower()
    for p in pairs:
        for side in ("baseToken", "quoteToken"):
            t = p.get(side) or {}
            if (t.get("address") or "").lower() == tl:
                info = p.get("info") or {}
                return {"name": t.get("name"), "symbol": t.get("symbol"),
                        "websites": [w.get("url") for w in info.get("websites") or []],
                        "socials": [s.get("url") for s in info.get("socials") or []],
                        "has_profile_info": bool(info)}
    return {}


# ---------------------------------------------------------------- GoPlus

async def goplus_security(c: httpx.AsyncClient, chain: str, address: str) -> dict[str, Any]:
    """Returns {available, source, data|None, note}. Never raises."""
    if chain not in CHAINS:
        return {"available": False, "source": None, "data": None,
                "note": f"GoPlus token security not integrated for chain '{chain}'"}
    gp = CHAINS[chain]

    async def load():
        url = f"{GOPLUS}/solana/token_security" if gp == "solana" else f"{GOPLUS}/token_security/{gp}"
        return await _get_json(c, url, {"contract_addresses": address})

    try:
        d, _ = await cached(f"gp:{chain}:{address.lower()}", load)
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "source": "goplus", "data": None, "note": f"GoPlus unavailable: {exc}"}
    if not isinstance(d, dict) or str(d.get("code")) != "1":
        msg = d.get("message") if isinstance(d, dict) else "bad response"
        code = d.get("code") if isinstance(d, dict) else None
        return {"available": False, "source": "goplus", "data": None,
                "note": f"GoPlus returned code {code} ({msg}); chain may be unsupported or rate-limited"}
    res = d.get("result") or {}
    data = None
    if isinstance(res, dict):
        for k, v in res.items():
            if k.lower() == address.lower():
                data = v
                break
        if data is None and len(res) == 1:
            data = next(iter(res.values()))
    if not data:
        return {"available": False, "source": "goplus", "data": None,
                "note": "GoPlus has no security record for this address on this chain"}
    return {"available": True, "source": "goplus", "data": data, "note": None}


# ---------------------------------------------------------------- risk scoring

def _level(score: float) -> str:
    if score >= 75:
        return "critical"
    if score >= 50:
        return "high"
    if score >= 25:
        return "moderate"
    return "low"


def score_evm(d: dict[str, Any]) -> dict[str, Any]:
    score = 0
    flags: list[dict[str, Any]] = []
    positives: list[str] = []

    def add(cond: Any, pts: int, flag: str, detail: str, severity: str = "medium") -> None:
        nonlocal score
        if cond:
            score += pts
            flags.append({"flag": flag, "severity": severity, "points": pts, "detail": detail})

    trust = _flag(d.get("trust_list"))
    honeypot = _flag(d.get("is_honeypot"))
    add(honeypot, 60, "honeypot", "GoPlus flags this token as a honeypot (cannot sell)", "critical")
    add(_flag(d.get("cannot_sell_all")), 25, "cannot_sell_all", "holders cannot sell their entire balance", "high")
    add(_flag(d.get("cannot_buy")), 20, "cannot_buy", "token cannot be bought on DEX", "high")
    buy_tax, sell_tax, tr_tax = _pct(d.get("buy_tax")), _pct(d.get("sell_tax")), _pct(d.get("transfer_tax"))
    for name, v in (("sell_tax", sell_tax), ("buy_tax", buy_tax)):
        if v is not None and v >= 50:
            add(True, 40, f"{name}_extreme", f"{name} {v}% (>= 50%)", "critical")
        elif v is not None and v >= 10:
            add(True, 20, f"{name}_high", f"{name} {v}% (>= 10%)", "high")
        elif v is not None and v >= 5:
            add(True, 8, f"{name}_moderate", f"{name} {v}% (>= 5%)")
    if tr_tax is not None and tr_tax >= 5:
        add(True, 10, "transfer_tax", f"transfer tax {tr_tax}%")
    open_src = _flag(d.get("is_open_source"))
    add(open_src is False, 25, "not_open_source", "contract source code is not verified", "high")
    if open_src:
        positives.append("contract source verified")
    add(_flag(d.get("is_proxy")), 6, "proxy", "upgradeable proxy contract (logic can change)", "low")
    owner = (d.get("owner_address") or "").lower()
    renounced = owner in BURN_ADDRS or (owner == "" and "owner_address" in d)
    mintable = _flag(d.get("is_mintable"))
    add(mintable and not renounced, 15, "mintable", "owner can mint new tokens", "high")
    if mintable and renounced:
        flags.append({"flag": "mintable_owner_renounced", "severity": "low", "points": 3,
                      "detail": "mint function exists but ownership appears renounced"})
        score += 3
    if renounced:
        positives.append("ownership renounced")
    add(_flag(d.get("hidden_owner")), 20, "hidden_owner", "hidden owner can control the contract", "high")
    add(_flag(d.get("can_take_back_ownership")), 20, "can_take_back_ownership", "renounced ownership can be reclaimed", "high")
    add(_flag(d.get("owner_change_balance")), 25, "owner_change_balance", "owner can modify holder balances", "critical")
    add(_flag(d.get("selfdestruct")), 20, "selfdestruct", "contract can self-destruct", "high")
    add(_flag(d.get("transfer_pausable")), 15, "transfer_pausable", "owner can pause transfers", "high")
    add(_flag(d.get("is_blacklisted")), 10, "blacklist", "contract has a blacklist function")
    add(_flag(d.get("is_whitelisted")), 6, "whitelist", "contract has a whitelist function", "low")
    add(_flag(d.get("slippage_modifiable")) or _flag(d.get("personal_slippage_modifiable")), 12,
        "tax_modifiable", "trading tax/slippage can be changed by owner")
    add(_flag(d.get("trading_cooldown")), 5, "trading_cooldown", "trading cooldown enabled", "low")
    add(_flag(d.get("honeypot_with_same_creator")), 15, "creator_prior_honeypot", "creator has deployed honeypots before", "high")
    add(_flag(d.get("external_call")), 3, "external_call", "contract calls external contracts during transfers", "low")

    holders = d.get("holders") or []
    top_holders = []
    for h in holders[:10]:
        top_holders.append({"address": h.get("address"), "percent": _pct(h.get("percent")),
                            "is_contract": bool(h.get("is_contract")), "is_locked": bool(h.get("is_locked")),
                            "tag": h.get("tag") or None})
    unlocked = [h for h in top_holders if not h["is_locked"] and (h["address"] or "").lower() not in BURN_ADDRS]
    top1 = unlocked[0]["percent"] if unlocked else None
    top10 = round(sum(h["percent"] or 0 for h in unlocked), 2) if unlocked else None
    if top1 is not None:
        if top1 >= 50:
            add(True, 20, "top_holder_dominant", f"largest unlocked holder owns {top1}% (>= 50%)", "high")
        elif top1 >= 20:
            add(True, 10, "top_holder_concentrated", f"largest unlocked holder owns {top1}% (>= 20%)")
    if top10 is not None and top10 >= 80 and (top1 or 0) < 50:
        add(True, 8, "top10_concentrated", f"top unlocked holders own {top10}% (>= 80%)")
    creator_pct = _pct(d.get("creator_percent"))
    owner_pct = _pct(d.get("owner_percent"))
    if creator_pct is not None and creator_pct >= 10:
        add(True, 10, "creator_large_holding", f"creator holds {creator_pct}%")
    if owner_pct is not None and owner_pct >= 10:
        add(True, 10, "owner_large_holding", f"owner holds {owner_pct}%")

    lp = d.get("lp_holders") or []
    lp_locked_pct = None
    lp_view = []
    if lp:
        lp_locked_pct = 0.0
        for h in lp:
            pct = _pct(h.get("percent")) or 0.0
            locked = bool(h.get("is_locked")) or (h.get("address") or "").lower() in BURN_ADDRS
            if locked:
                lp_locked_pct += pct
            lp_view.append({"address": h.get("address"), "percent": pct, "locked_or_burned": locked, "tag": h.get("tag") or None})
        lp_locked_pct = round(min(lp_locked_pct, 100.0), 2)
        if lp_locked_pct < 50:
            add(True, 10, "lp_mostly_unlocked", f"only {lp_locked_pct}% of LP tokens are locked/burned (< 50%)")
        else:
            positives.append(f"{lp_locked_pct}% of LP locked/burned")
    if trust:
        positives.append("GoPlus trust list token")
    cex = d.get("is_in_cex") or {}
    if _flag(cex.get("listed")):
        positives.append("listed on CEX: " + ", ".join(cex.get("cex_list") or []))

    score = max(0, min(100, score))
    if trust and honeypot is not True:
        score = min(score, 20)
    hc = _f(d.get("holder_count"))
    lhc = _f(d.get("lp_holder_count"))
    return {
        "risk_score": score,
        "risk_level": _level(score),
        "flags": flags,
        "positives": positives,
        "security": {
            "is_honeypot": honeypot, "cannot_sell_all": _flag(d.get("cannot_sell_all")), "cannot_buy": _flag(d.get("cannot_buy")),
            "buy_tax_pct": buy_tax, "sell_tax_pct": sell_tax, "transfer_tax_pct": tr_tax,
            "is_open_source": open_src, "is_proxy": _flag(d.get("is_proxy")), "is_mintable": mintable,
            "owner_address": d.get("owner_address") or None, "ownership_renounced": renounced,
            "hidden_owner": _flag(d.get("hidden_owner")), "can_take_back_ownership": _flag(d.get("can_take_back_ownership")),
            "owner_change_balance": _flag(d.get("owner_change_balance")), "selfdestruct": _flag(d.get("selfdestruct")),
            "transfer_pausable": _flag(d.get("transfer_pausable")), "is_blacklisted": _flag(d.get("is_blacklisted")),
            "is_whitelisted": _flag(d.get("is_whitelisted")), "slippage_modifiable": _flag(d.get("slippage_modifiable")),
            "trading_cooldown": _flag(d.get("trading_cooldown")), "honeypot_with_same_creator": _flag(d.get("honeypot_with_same_creator")),
            "trust_list": trust, "is_in_dex": _flag(d.get("is_in_dex")),
        },
        "holders": {
            "holder_count": int(hc) if hc is not None else None,
            "top1_unlocked_holder_pct": top1, "top10_unlocked_holders_pct": top10,
            "creator_address": d.get("creator_address"), "creator_pct": creator_pct, "owner_pct": owner_pct,
            "top_holders": top_holders,
        },
        "liquidity_providers": {"lp_holder_count": int(lhc) if lhc is not None else None,
                                "lp_locked_or_burned_pct": lp_locked_pct, "top_lp_holders": lp_view[:5]},
        "token": {"name": d.get("token_name"), "symbol": d.get("token_symbol"), "total_supply": _f(d.get("total_supply"))},
    }


def _sol_status(d: dict[str, Any], key: str) -> bool | None:
    v = d.get(key)
    if isinstance(v, dict):
        return _flag(v.get("status"))
    return _flag(v)


def score_solana(d: dict[str, Any]) -> dict[str, Any]:
    score = 0
    flags: list[dict[str, Any]] = []
    positives: list[str] = []

    def add(cond: Any, pts: int, flag: str, detail: str, severity: str = "medium") -> None:
        nonlocal score
        if cond:
            score += pts
            flags.append({"flag": flag, "severity": severity, "points": pts, "detail": detail})

    mintable = _sol_status(d, "mintable")
    freezable = _sol_status(d, "freezable")
    closable = _sol_status(d, "closable")
    bal_mut = _sol_status(d, "balance_mutable_authority")
    fee_up = _sol_status(d, "transfer_fee_upgradable")
    hook_up = _sol_status(d, "transfer_hook_upgradable")
    meta_mut = _sol_status(d, "metadata_mutable")
    non_transferable = _flag(d.get("non_transferable"))
    tf = ((d.get("transfer_fee") or {}).get("current_fee_rate") or {}).get("fee_rate")
    fee_pct = _pct(tf)
    add(mintable, 20, "mintable", "mint authority is still active (supply can be inflated)", "high")
    add(freezable, 25, "freezable", "freeze authority active (holder accounts can be frozen)", "high")
    add(closable, 25, "closable", "mint can be closed by an authority", "high")
    add(bal_mut, 30, "balance_mutable", "an authority can change holder balances", "critical")
    add(non_transferable, 40, "non_transferable", "token is non-transferable", "critical")
    if fee_pct:
        add(fee_pct >= 10, 20, "transfer_fee_high", f"transfer fee {fee_pct}%", "high")
        add(0 < fee_pct < 10, 6, "transfer_fee", f"transfer fee {fee_pct}%", "low")
    add(fee_up, 10, "transfer_fee_upgradable", "transfer fee can be changed")
    add(hook_up, 8, "transfer_hook_upgradable", "transfer hook program can be changed")
    add(bool(d.get("transfer_hook")), 6, "transfer_hook", "token has a transfer hook", "low")
    add(meta_mut, 3, "metadata_mutable", "metadata can be changed", "low")
    if str(d.get("default_account_state")) == "2":
        add(True, 15, "default_frozen", "new token accounts are frozen by default", "high")
    if mintable is False:
        positives.append("mint authority revoked")
    if freezable is False:
        positives.append("freeze authority revoked")
    trusted = d.get("trusted_token") in (1, "1")
    if trusted:
        positives.append("GoPlus trusted token")
    holders = d.get("holders") or []
    top = [{"address": h.get("account") or h.get("token_account") or h.get("address"), "percent": _pct(h.get("percent")),
            "is_locked": bool(h.get("is_locked")), "tag": h.get("tag") or None} for h in holders[:10]]
    unlocked = [h for h in top if not h["is_locked"]]
    top1 = unlocked[0]["percent"] if unlocked else None
    top10 = round(sum(h["percent"] or 0 for h in unlocked), 2) if unlocked else None
    if top1 is not None and top1 >= 50:
        add(True, 20, "top_holder_dominant", f"largest holder owns {top1}%", "high")
    elif top1 is not None and top1 >= 20:
        add(True, 10, "top_holder_concentrated", f"largest holder owns {top1}%")
    score = max(0, min(100, score))
    md = d.get("metadata") or {}
    hc = _f(d.get("holder_count"))
    return {
        "risk_score": score, "risk_level": _level(score), "flags": flags, "positives": positives,
        "security": {"mintable": mintable, "freezable": freezable, "closable": closable, "balance_mutable": bal_mut,
                     "non_transferable": non_transferable, "transfer_fee_pct": fee_pct, "transfer_fee_upgradable": fee_up,
                     "transfer_hook_upgradable": hook_up, "metadata_mutable": meta_mut,
                     "default_account_state": d.get("default_account_state"), "trusted_token": trusted},
        "holders": {"holder_count": int(hc) if hc is not None else None, "top1_unlocked_holder_pct": top1,
                    "top10_unlocked_holders_pct": top10, "top_holders": top},
        "liquidity_providers": None,
        "token": {"name": md.get("name"), "symbol": md.get("symbol"), "total_supply": _f(d.get("total_supply"))},
    }


def analyze_security(chain: str, gp: dict[str, Any]) -> dict[str, Any] | None:
    if not gp.get("available"):
        return None
    return score_solana(gp["data"]) if chain == "solana" else score_evm(gp["data"])


def _summary(sym: str | None, a: dict[str, Any] | None, gp: dict[str, Any]) -> str:
    name = sym or "token"
    if a is None:
        return f"GoPlus security data unavailable for {name}: {gp.get('note')}. Market data from DexScreener is included where available."
    fl = a["flags"]
    if not fl:
        return f"{name}: risk score {a['risk_score']}/100 ({a['risk_level']}); no contract risk flags detected."
    top = sorted(fl, key=lambda f: -f["points"])[:4]
    return (f"{name}: risk score {a['risk_score']}/100 ({a['risk_level']}); "
            + "; ".join(f["detail"] for f in top) + ".")


# ---------------------------------------------------------------- handlers

async def token_security(chain: str | None = None, address: str | None = None) -> dict[str, Any]:
    ch = norm_chain(chain)
    addr = norm_address(address, ch, DEFAULT_SECURITY_ADDRESS)
    async with _client() as c:
        tok, pairs, note = await resolve_token(c, ch, addr)
        if tok != addr:  # input was a pair address -> analyze the underlying token
            addr = tok
        gp = await goplus_security(c, ch, addr)
    a = analyze_security(ch, gp)
    if a is None and not pairs:
        raise LookupError(f"token {addr} not found on chain '{ch}' (no DexScreener pairs and no GoPlus record)")
    tp = _pairs_for_token(pairs, tok)
    best = max(tp, key=_liq) if tp else None
    meta = _token_meta(pairs, tok)
    sym = ((a or {}).get("token") or {}).get("symbol") or meta.get("symbol")
    return {
        "chain": ch, "address": addr, "note": note,
        "token": {"name": ((a or {}).get("token") or {}).get("name") or meta.get("name"), "symbol": sym},
        "goplus": {"available": gp["available"], "note": gp["note"]},
        "risk_score": a["risk_score"] if a else None,
        "risk_level": a["risk_level"] if a else "unknown",
        "summary": _summary(sym, a, gp),
        "flags": a["flags"] if a else [],
        "positives": a["positives"] if a else [],
        "security": a["security"] if a else None,
        "holders": a["holders"] if a else None,
        "liquidity_providers": a["liquidity_providers"] if a else None,
        "market": {
            "pairs_found": len(tp),
            "total_liquidity_usd": _rnd(sum(_liq(p) for p in tp)) if tp else None,
            "top_pair": _pair_view(best, tok) if best else None,
            "websites": meta.get("websites"), "socials": meta.get("socials"),
        },
        "sources": ["https://api.gopluslabs.io", "https://api.dexscreener.com"],
        "disclaimer": "Automated heuristic from public data; not financial advice or a guarantee of safety.",
        "generated_at": _now_iso(),
    }


async def trending_boosts(chain: str | None = None, limit: int | None = 15) -> dict[str, Any]:
    ch = norm_chain(chain) if chain else None
    try:
        lim = int(limit if limit is not None else 15)
    except (TypeError, ValueError) as exc:
        raise LookupError("limit must be an integer") from exc
    lim = max(1, min(lim, 30))
    async with _client() as c:
        async def load_top():
            return await _get_json(c, f"{DEX}/token-boosts/top/v1")
        async def load_latest():
            return await _get_json(c, f"{DEX}/token-boosts/latest/v1")
        (top, _), (latest, _) = await asyncio.gather(cached("boosts:top", load_top), cached("boosts:latest", load_latest))
        top = top if isinstance(top, list) else []
        latest = latest if isinstance(latest, list) else []
        latest_keys = {(x.get("chainId"), (x.get("tokenAddress") or "").lower()) for x in latest}
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for rank, x in enumerate(top, 1):
            k = (x.get("chainId"), (x.get("tokenAddress") or "").lower())
            if k[0] and k[1] and k not in merged:
                merged[k] = {**x, "top_rank": rank, "in_latest": k in latest_keys}
        for x in latest:
            k = (x.get("chainId"), (x.get("tokenAddress") or "").lower())
            if k[0] and k[1] and k not in merged:
                merged[k] = {**x, "top_rank": None, "in_latest": True}
        items = list(merged.values())
        by_chain: dict[str, int] = {}
        for x in items:
            by_chain[x["chainId"]] = by_chain.get(x["chainId"], 0) + 1
        if ch:
            items = [x for x in items if x.get("chainId") == ch]
        items = items[:lim]

        groups: dict[str, list[str]] = {}
        for x in items:
            groups.setdefault(x["chainId"], []).append(x["tokenAddress"])

        async def enrich(cid: str, addrs: list[str]) -> tuple[str, dict[str, dict[str, Any]], str | None]:
            key = f"tokens:{cid}:{','.join(sorted(a.lower() for a in addrs))}"
            async def load():
                return await _get_json(c, f"{DEX}/tokens/v1/{cid}/" + ",".join(addrs[:30]))
            try:
                d, _ = await cached(key, load)
            except Exception as exc:  # noqa: BLE001
                return cid, {}, str(exc)
            best: dict[str, dict[str, Any]] = {}
            agg: dict[str, dict[str, float]] = {}
            want = {a.lower() for a in addrs}
            for p in d if isinstance(d, list) else []:
                bt = ((p.get("baseToken") or {}).get("address") or "").lower()
                qt = ((p.get("quoteToken") or {}).get("address") or "").lower()
                t = bt if bt in want else (qt if qt in want else bt)
                if not t:
                    continue
                a = agg.setdefault(t, {"liq": 0.0, "vol": 0.0})
                a["liq"] += _liq(p)
                a["vol"] += _f((p.get("volume") or {}).get("h24")) or 0.0
                if t not in best or _liq(p) > _liq(best[t]):
                    best[t] = p
            return cid, {t: {"pair": best[t], **agg[t]} for t in best}, None

        results = await asyncio.gather(*(enrich(cid, addrs) for cid, addrs in groups.items()))
    idx: dict[tuple[str, str], dict[str, Any]] = {}
    errors: dict[str, str] = {}
    for cid, m, err in results:
        if err:
            errors[cid] = err
        for t, v in m.items():
            idx[(cid, t)] = v
    rows = []
    for x in items:
        e = idx.get((x["chainId"], x["tokenAddress"].lower()))
        row: dict[str, Any] = {
            "chain": x["chainId"], "token_address": x["tokenAddress"],
            "top_boost_rank": x.get("top_rank"), "in_latest_boosts": x.get("in_latest"),
            "boost_total_amount": x.get("totalAmount"),
            "description": (x.get("description") or "")[:200] or None,
            "links": [l.get("url") for l in x.get("links") or [] if l.get("url")][:5],
            "dexscreener_url": x.get("url"),
        }
        if e:
            pv = _pair_view(e["pair"], x["tokenAddress"])
            is_base = pv.get("token_is_base", True)
            side = pv["base_token"] if is_base else pv["quote_token"]
            row.update({
                "symbol": side["symbol"], "name": side["name"],
                "price_usd": pv["price_usd"] if is_base else None,
                "top_pair_liquidity_usd": pv["liquidity_usd"],
                "liquidity_usd_sum_returned_pairs": _rnd(e["liq"]),
                "volume_24h_usd_sum_returned_pairs": _rnd(e["vol"]),
                "price_change_pct": pv["price_change_pct"],
                "txns_24h": pv["txns"]["h24"],
                "fdv_usd": pv["fdv_usd"], "market_cap_usd": pv["market_cap_usd"],
                "pair_age_days": pv["pair_age_days"], "dex": pv["dex"], "top_pair_address": pv["pair_address"],
            })
            buys, sells = pv["txns"]["h24"]["buys"] or 0, pv["txns"]["h24"]["sells"] or 0
            warn = []
            if (pv["liquidity_usd"] or 0) < 10_000:
                warn.append("thin liquidity (< $10k)")
            if pv["pair_age_days"] is not None and pv["pair_age_days"] < 1:
                warn.append("pair younger than 1 day")
            if sells > 0 and buys / sells > 4 and buys > 50:
                warn.append("buys heavily outnumber sells")
            if sells == 0 and buys >= 20:
                warn.append("no sells in 24h")
            if (pv["price_change_pct"]["h24"] or 0) < -50:
                warn.append("price down > 50% in 24h")
            row["quick_warnings"] = warn
        else:
            row["market_data"] = "unavailable"
        rows.append(row)
    return {
        "chain_filter": ch, "limit": lim, "count": len(rows),
        "boosted_tokens_by_chain": dict(sorted(by_chain.items(), key=lambda kv: -kv[1])),
        "tokens": rows,
        "enrichment_errors": errors or None,
        "notes": [
            "Boosts are paid DexScreener promotions, not endorsements; boosted tokens are frequently high-risk.",
            "Sum fields cover the pairs DexScreener returns for the token (up to 30 per token).",
            "Use /v1/pair-due-diligence or /v1/token-security for contract-level rug checks.",
        ],
        "sources": ["https://api.dexscreener.com"],
        "generated_at": _now_iso(),
    }


async def pair_due_diligence(chain: str | None = None, address: str | None = None) -> dict[str, Any]:
    ch = norm_chain(chain)
    addr = norm_address(address, ch, DEFAULT_DD_ADDRESS)
    async with _client() as c:
        tok, pairs, note = await resolve_token(c, ch, addr)
        gp = await goplus_security(c, ch, tok)
    if not pairs and not gp.get("available"):
        raise LookupError(f"token {addr} not found on chain '{ch}' (no DexScreener pairs and no GoPlus record)")
    tp = sorted(_pairs_for_token(pairs, tok), key=_liq, reverse=True)
    meta = _token_meta(pairs, tok)
    a = analyze_security(ch, gp)

    total_liq = sum(_liq(p) for p in tp)
    vol24 = sum(_f((p.get("volume") or {}).get("h24")) or 0.0 for p in tp)
    buys = sum(((p.get("txns") or {}).get("h24") or {}).get("buys") or 0 for p in tp)
    sells = sum(((p.get("txns") or {}).get("h24") or {}).get("sells") or 0 for p in tp)
    ages = [_f(p.get("pairCreatedAt")) for p in tp if _f(p.get("pairCreatedAt")) is not None]
    oldest_days = None if not ages else round((time.time() * 1000 - min(ages)) / 86_400_000, 2)
    top = tp[0] if tp else None
    fdv = _f(top.get("fdv")) if top else None
    venues: dict[str, float] = {}
    for p in tp:
        venues[p.get("dexId") or "?"] = venues.get(p.get("dexId") or "?", 0.0) + _liq(p)

    liq_score = 0
    liq_flags: list[dict[str, Any]] = []

    def ladd(cond: Any, pts: int, flag: str, detail: str, severity: str = "medium") -> None:
        nonlocal liq_score
        if cond:
            liq_score += pts
            liq_flags.append({"flag": flag, "severity": severity, "points": pts, "detail": detail})

    if not tp:
        ladd(True, 40, "no_dex_pairs", "no DEX pairs found on DexScreener for this token on this chain", "high")
    else:
        ladd(total_liq < 5_000, 45, "liquidity_critical", f"total liquidity ~{total_liq:,.0f} USD (< 5k)", "critical")
        ladd(5_000 <= total_liq < 25_000, 25, "liquidity_low", f"total liquidity ~{total_liq:,.0f} USD (< 25k)", "high")
        ladd(25_000 <= total_liq < 100_000, 10, "liquidity_moderate", f"total liquidity ~{total_liq:,.0f} USD (< 100k)")
        if oldest_days is not None:
            ladd(oldest_days < 1, 25, "very_new_pair", f"oldest pair is {oldest_days} days old (< 1 day)", "high")
            ladd(1 <= oldest_days < 7, 12, "new_pair", f"oldest pair is {oldest_days} days old (< 7 days)")
        if fdv and total_liq > 0:
            ratio = fdv / total_liq
            ladd(ratio > 100, 15, "fdv_vs_liquidity_extreme", f"FDV is {ratio:,.0f}x total liquidity (> 100x)", "high")
            ladd(30 < ratio <= 100, 7, "fdv_vs_liquidity_high", f"FDV is {ratio:,.0f}x total liquidity (> 30x)", "low")
        if buys + sells >= 20:
            ladd(sells == 0 and buys >= 20, 25, "no_sells", f"{buys} buys and 0 sells in 24h (possible honeypot)", "high")
            ladd(sells > 0 and buys / sells > 5, 8, "buy_sell_imbalance", f"buys/sells 24h = {buys}/{sells}")
        if vol24 > 0 and total_liq > 0:
            ladd(vol24 / total_liq > 20, 8, "volume_liquidity_extreme", f"24h volume is {vol24 / total_liq:,.1f}x liquidity")
        chg24 = _f((top.get("priceChange") or {}).get("h24")) if top else None
        ladd(chg24 is not None and chg24 < -60, 10, "price_crash_24h", f"top pair price {chg24}% in 24h", "high")
        ladd(not meta.get("has_profile_info"), 3, "no_token_profile", "no DexScreener token profile (website/socials)", "low")

    contract_score = a["risk_score"] if a else None
    liq_score = min(100, liq_score)
    if contract_score is None:
        composite = min(100, liq_score + 10)  # unknown contract adds uncertainty
    else:
        composite = round(0.6 * contract_score + 0.4 * liq_score)
        if contract_score >= 75:
            composite = max(composite, contract_score)
    composite = int(min(100, composite))
    level = _level(composite)
    verdict = {
        "low": "LOW RISK signals: established liquidity and no major contract red flags detected.",
        "moderate": "MODERATE RISK: some caution flags; verify liquidity locks and holders before trading.",
        "high": "HIGH RISK: significant rug/liquidity red flags; treat as speculative.",
        "critical": "CRITICAL RISK: severe red flags (e.g. honeypot, owner balance control, or near-zero liquidity).",
    }[level]
    sym = ((a or {}).get("token") or {}).get("symbol") or meta.get("symbol")
    reasons = [f["detail"] for f in sorted((a["flags"] if a else []) + liq_flags, key=lambda f: -f["points"])][:8]
    return {
        "chain": ch, "address": addr, "token_address": tok, "note": note,
        "token": {"name": ((a or {}).get("token") or {}).get("name") or meta.get("name"), "symbol": sym,
                  "websites": meta.get("websites"), "socials": meta.get("socials")},
        "verdict": {"composite_risk_score": composite, "risk_level": level, "verdict": verdict,
                    "contract_risk_score": contract_score, "liquidity_risk_score": liq_score,
                    "key_reasons": reasons},
        "liquidity": {
            "pairs_found": len(tp),
            "total_liquidity_usd": _rnd(total_liq) if tp else None,
            "volume_24h_usd": _rnd(vol24) if tp else None,
            "txns_24h": {"buys": buys, "sells": sells, "buy_sell_ratio": round(buys / sells, 3) if sells else None},
            "oldest_pair_age_days": oldest_days,
            "fdv_usd": _rnd(fdv), "market_cap_usd": _rnd(_f(top.get("marketCap"))) if top else None,
            "fdv_to_liquidity": round(fdv / total_liq, 2) if fdv and total_liq else None,
            "venues_by_liquidity_usd": {k: _rnd(v) for k, v in sorted(venues.items(), key=lambda kv: -kv[1])},
            "top_pairs": [_pair_view(p, tok) for p in tp[:5]],
            "flags": liq_flags,
        },
        "contract_security": {
            "goplus_available": gp["available"], "note": gp["note"],
            "risk_score": contract_score, "risk_level": a["risk_level"] if a else "unknown",
            "flags": a["flags"] if a else [], "positives": a["positives"] if a else [],
            "security": a["security"] if a else None, "holders": a["holders"] if a else None,
            "liquidity_providers": a["liquidity_providers"] if a else None,
        },
        "sources": ["https://api.dexscreener.com", "https://api.gopluslabs.io"],
        "disclaimer": "Automated heuristic from public data; not financial advice or a guarantee of safety.",
        "generated_at": _now_iso(),
    }
