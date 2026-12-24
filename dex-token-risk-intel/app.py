"""DEX Token Liquidity & Rug-Risk Scanner — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import pair_due_diligence, token_security, trending_boosts
from x402.extensions.bazaar import OutputConfig, bazaar_resource_server_extension, declare_discovery_extension
from x402.http import FacilitatorConfig, HTTPFacilitatorClient, PaymentOption
from x402.http.middleware.fastapi import PaymentMiddlewareASGI
from x402.http.types import RouteConfig
from x402.mechanisms.evm.exact import ExactEvmServerScheme
from x402.schemas import AssetAmount
from x402.server import x402ResourceServer

PAY_TO = os.getenv("X402_PAY_TO", "0xe079A87621f74467A4b3B8411cEe3a1C536245da")
USDC_BASE = os.getenv("X402_USDC", "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913")
NETWORK = "eip155:8453"
FACILITATOR_URL = os.getenv("X402_FACILITATOR_URL", "https://facilitator.payai.network")
DEFAULT_PUBLIC_BASE_URL = "https://dex-token-risk-intel.onrender.com"
PORT = int(os.getenv("PORT", "8411"))

SERVICE_NAME = "DEX Token Liquidity & Rug-Risk Scanner"
SERVICE_DESCRIPTION = (
    "x402-paid DEX token liquidity and rug-risk intelligence for agents, from DexScreener and GoPlus Security public "
    "APIs: token contract security flags (honeypot, buy/sell tax, mintable, proxy, hidden owner, blacklist, pausable, "
    "holder and LP concentration) with a 0-100 risk score; DexScreener trending boosted tokens enriched with live "
    "liquidity, volume, price change and buy/sell stats; and combined pair due-diligence reports with liquidity depth, "
    "pair age, DEX venues, FDV and a composite rug-risk verdict. Chains: Base, Ethereum, BSC, Arbitrum, Polygon, "
    "Optimism, Avalanche, Solana and more. Pay per call in USDC on Base."
)

_CHAIN_DESC = ("Chain: base, ethereum, bsc, arbitrum, polygon, optimism, avalanche, solana (names, aliases or EVM "
               "chain IDs like 8453); other DexScreener chain IDs accepted with DexScreener-only data")
_SEC_SCHEMA = {
    "chain": {"type": "string", "default": "base", "description": _CHAIN_DESC},
    "address": {"type": "string", "default": "0x4200000000000000000000000000000000000006",
                "description": "Token contract address (a pair address is resolved to its base token). Default: Base WETH"},
}
_TREND_SCHEMA = {
    "chain": {"type": "string", "description": "Optional chain filter, e.g. solana or base. Default: all chains"},
    "limit": {"type": "integer", "default": 15, "minimum": 1, "maximum": 30, "description": "Max tokens to return"},
}
_DD_SCHEMA = {
    "chain": {"type": "string", "default": "base", "description": _CHAIN_DESC},
    "address": {"type": "string", "default": "0x940181a94a35a4569e4529a3cdfb74e38fd98631",
                "description": "Token contract address (a pair address is resolved to its base token). Default: Base AERO"},
}

_SEC_EXAMPLE = {
    "chain": "base", "address": "0x4200000000000000000000000000000000000006",
    "token": {"name": "Wrapped Ether", "symbol": "WETH"},
    "goplus": {"available": True, "note": None},
    "risk_score": 10, "risk_level": "low",
    "summary": "WETH: risk score 10/100 (low); largest unlocked holder owns 33.11% (>= 20%).",
    "flags": [{"flag": "top_holder_concentrated", "severity": "medium", "points": 10, "detail": "largest unlocked holder owns 33.11% (>= 20%)"}],
    "positives": ["contract source verified"],
    "security": {"is_honeypot": False, "buy_tax_pct": None, "sell_tax_pct": None, "is_open_source": True, "is_proxy": False,
                 "is_mintable": False, "ownership_renounced": True, "hidden_owner": False, "transfer_pausable": False},
    "holders": {"holder_count": 5407373, "top1_unlocked_holder_pct": 33.11, "top10_unlocked_holders_pct": 60.2},
    "market": {"pairs_found": 30, "total_liquidity_usd": 92790022.44},
}
_TREND_EXAMPLE = {
    "chain_filter": None, "limit": 15, "count": 15,
    "boosted_tokens_by_chain": {"solana": 23, "ink": 1, "robinhood": 1},
    "tokens": [{"chain": "solana", "token_address": "8LLRMDqzLQ2QSJRLfhND349W5D6TWhsLgtvkZEhUpump", "symbol": "ICEFROG",
                "top_boost_rank": 2, "in_latest_boosts": False, "boost_total_amount": 100, "price_usd": 0.00012,
                "top_pair_liquidity_usd": 4824.73, "volume_24h_usd_sum_returned_pairs": 139191.69,
                "price_change_pct": {"h1": -12.1, "h24": -67.24}, "txns_24h": {"buys": 900, "sells": 700},
                "pair_age_days": 0.4, "dex": "pumpswap",
                "quick_warnings": ["thin liquidity (< $10k)", "pair younger than 1 day", "price down > 50% in 24h"]}],
}
_DD_EXAMPLE = {
    "chain": "base", "address": "0x940181a94a35a4569e4529a3cdfb74e38fd98631",
    "token_address": "0x940181a94a35a4569e4529a3cdfb74e38fd98631", "token": {"name": "Aerodrome", "symbol": "AERO"},
    "verdict": {"composite_risk_score": 33, "risk_level": "moderate",
                "verdict": "MODERATE RISK: some caution flags; verify liquidity locks and holders before trading.",
                "contract_risk_score": 45, "liquidity_risk_score": 15,
                "key_reasons": ["largest unlocked holder owns 90.23% (>= 50%)", "owner can mint new tokens"]},
    "liquidity": {"pairs_found": 30, "total_liquidity_usd": 5549546.19, "volume_24h_usd": 1307475.73,
                  "txns_24h": {"buys": 7342, "sells": 7685, "buy_sell_ratio": 0.955}, "oldest_pair_age_days": 1213.88,
                  "fdv_to_liquidity": 137.24, "venues_by_liquidity_usd": {"aerodrome": 3983019.37, "uniswap": 1223956.15},
                  "top_pairs": [{"pair_address": "0x6cDcb1C4A4D1C3C6d054b27AC5B77e89eAFb971d", "dex": "aerodrome",
                                 "liquidity_usd": 2382706.99, "pair_age_days": 1213.88}]},
    "contract_security": {"goplus_available": True, "risk_score": 45, "risk_level": "moderate",
                          "flags": [{"flag": "mintable", "severity": "high", "points": 15, "detail": "owner can mint new tokens"}]},
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/token-security": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need a token rug-risk / honeypot check: GoPlus Security contract flags (honeypot, cannot sell "
            "all, buy/sell/transfer tax, open source, proxy, mintable, owner and renounced status, hidden owner, "
            "balance-changing owner, pausable, blacklist, modifiable tax), holder concentration, LP lock share, plus a "
            "computed 0-100 risk score, risk level and plain-English summary, with DexScreener liquidity context. "
            "Optional query: chain (default base), address (default Base WETH 0x4200...0006)"
        ),
        "input": {"chain": "base", "address": "0x4200000000000000000000000000000000000006"},
        "schema": {"properties": _SEC_SCHEMA},
        "output_example": _SEC_EXAMPLE,
        "tags": ["crypto", "dex", "token-security", "rug-risk", "honeypot", "goplus"],
    },
    "/v1/trending-boosts": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need currently trending DEX tokens: DexScreener top and latest boosted tokens merged and "
            "ranked, enriched with live price, top-pair and total liquidity, 24h volume, price change, 24h buys/sells, "
            "FDV, market cap, pair age, DEX venue and quick risk warnings (thin liquidity, very new pair, crash). "
            "Optional query: chain (filter), limit (default 15, max 30)"
        ),
        "input": {"limit": 15},
        "schema": {"properties": _TREND_SCHEMA},
        "output_example": _TREND_EXAMPLE,
        "tags": ["crypto", "dex", "trending", "boosts", "dexscreener", "liquidity"],
    },
    "/v1/pair-due-diligence": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a full token due-diligence report before trading: DexScreener liquidity across the top "
            "pairs (TVL, 24h volume, buys/sells, FDV, market cap, pair age, DEX venues, FDV/liquidity) plus GoPlus token "
            "security flags, combined into contract and liquidity risk scores and a composite rug-risk verdict with key "
            "reasons. Optional query: chain (default base), address (default Base AERO 0x9401...8631)"
        ),
        "input": {"chain": "base", "address": "0x940181a94a35a4569e4529a3cdfb74e38fd98631"},
        "schema": {"properties": _DD_SCHEMA},
        "output_example": _DD_EXAMPLE,
        "tags": ["crypto", "dex", "due-diligence", "liquidity", "rug-risk", "dexscreener", "goplus"],
    },
}


def public_base(request: Request | None = None) -> str:
    """RENDER_EXTERNAL_URL first, then PUBLIC_BASE_URL, then the default public Render URL."""
    env = os.getenv("RENDER_EXTERNAL_URL") or os.getenv("PUBLIC_BASE_URL")
    if env:
        return env.rstrip("/")
    return DEFAULT_PUBLIC_BASE_URL


def _accepts(amount: str) -> list[dict[str, Any]]:
    return [{
        "scheme": "exact",
        "network": NETWORK,
        "amount": amount,
        "asset": USDC_BASE,
        "payTo": PAY_TO,
        "maxTimeoutSeconds": 120,
        "extra": {"name": "USD Coin", "version": "2"},
    }]


facilitator = HTTPFacilitatorClient(FacilitatorConfig(url=FACILITATOR_URL))
resource_server = x402ResourceServer(facilitator)
resource_server.register(NETWORK, ExactEvmServerScheme())
resource_server.register_extension(bazaar_resource_server_extension)

_pub = public_base()
routes: dict[str, RouteConfig] = {}
for path, p in PRODUCTS.items():
    routes[f"GET {path}"] = RouteConfig(
        accepts=[PaymentOption(
            scheme="exact",
            pay_to=PAY_TO,
            price=AssetAmount(amount=p["amount"], asset=USDC_BASE, extra={"name": "USD Coin", "version": "2"}),
            network=NETWORK,
            max_timeout_seconds=120,
        )],
        resource=f"{_pub}{path}",
        mime_type="application/json",
        description=p["desc"],
        service_name=SERVICE_NAME,
        tags=p["tags"],
        extensions=declare_discovery_extension(
            input=p["input"],
            input_schema=p["schema"],
            output=OutputConfig(example=p["output_example"]),
        ),
    )

app = FastAPI(title=SERVICE_NAME, description=SERVICE_DESCRIPTION, version="1.0.0")
app.add_middleware(PaymentMiddlewareASGI, routes=routes, server=resource_server)


async def _guard(coro):
    try:
        return JSONResponse(await coro)
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/token-security")
async def v1_token_security(
    chain: str = Query("base", description=_CHAIN_DESC),
    address: str | None = Query(None, description="Token address; default Base WETH 0x4200000000000000000000000000000000000006"),
) -> JSONResponse:
    return await _guard(token_security(chain, address))


@app.get("/v1/trending-boosts")
async def v1_trending_boosts(
    chain: str | None = Query(None, description="Optional chain filter, e.g. solana, base"),
    limit: int = Query(15, ge=1, le=30, description="Max tokens (1-30)"),
) -> JSONResponse:
    return await _guard(trending_boosts(chain, limit))


@app.get("/v1/pair-due-diligence")
async def v1_pair_due_diligence(
    chain: str = Query("base", description=_CHAIN_DESC),
    address: str | None = Query(None, description="Token address; default Base AERO 0x940181a94a35a4569e4529a3cdfb74e38fd98631"),
) -> JSONResponse:
    return await _guard(pair_due_diligence(chain, address))


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "ok": True,
        "service": SERVICE_NAME,
        "network": NETWORK,
        "pay_to": PAY_TO,
        "asset": USDC_BASE,
        "facilitator": FACILITATOR_URL,
        "public_base_url": public_base(),
        "prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in PRODUCTS.items()},
    }


def _catalog(base: str) -> dict[str, Any]:
    return {
        "x402Version": 2,
        "kind": "resource-server",
        "name": SERVICE_NAME,
        "description": SERVICE_DESCRIPTION,
        "network": NETWORK,
        "payTo": PAY_TO,
        "asset": {"address": USDC_BASE, "symbol": "USDC", "decimals": 6, "standard": "EIP-3009"},
        "resources": [
            {
                "url": f"{base}{path}",
                "resource": f"{base}{path}",
                "method": "GET",
                "type": "http",
                "description": p["desc"],
                "mimeType": "application/json",
                "price": f"${p['usd']} USDC",
                "accepts": _accepts(p["amount"]),
                "inputSchema": {"type": "object", **p["schema"]},
                "example": (f"{base}{path}?" + "&".join(f"{k}={v}" for k, v in p["input"].items())) if p["input"] else f"{base}{path}",
                "extensions": declare_discovery_extension(input=p["input"], input_schema=p["schema"], output=OutputConfig(example=p["output_example"])),
            }
            for path, p in PRODUCTS.items()
        ],
        "free": {"root": f"{base}/", "health": f"{base}/health", "discovery": f"{base}/.well-known/x402", "openapi": f"{base}/openapi.json"},
        "facilitator": {"baseUrl": FACILITATOR_URL, "kinds": [{"x402Version": 2, "scheme": "exact", "network": NETWORK}]},
        "mcp": {
            "note": "HTTP x402 endpoints; MCP clients can wrap each GET as a paid tool.",
            "tools": [
                {"name": path.strip("/").replace("/", "_").replace("-", "_"), "endpoint": f"{base}{path}", "method": "GET", "price_usdc": p["usd"], "inputSchema": {"type": "object", **p["schema"]}}
                for path, p in PRODUCTS.items()
            ],
        },
        "docs": f"{base}/",
    }


@app.get("/.well-known/x402")
async def well_known(request: Request) -> JSONResponse:
    return JSONResponse(_catalog(public_base(request)))


@app.get("/")
async def root(request: Request) -> dict[str, Any]:
    base = public_base(request)
    return {
        "service": SERVICE_NAME,
        "description": SERVICE_DESCRIPTION,
        "protocol": "x402 v2 (HTTP 402, exact scheme, USDC on Base eip155:8453)",
        "pay_to": PAY_TO,
        "endpoints": {
            "GET /health": "free",
            "GET /.well-known/x402": "free discovery catalog",
            "GET /openapi.json": "free OpenAPI",
            "GET /v1/token-security?chain=base&address=0x4200000000000000000000000000000000000006": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/trending-boosts?limit=15": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/pair-due-diligence?chain=base&address=0x940181a94a35a4569e4529a3cdfb74e38fd98631": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
