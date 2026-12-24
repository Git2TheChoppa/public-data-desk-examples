"""DeFi Protocol Revenue, Fees & DEX Volume Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import dex_volume_leaders, fee_efficiency_screen, protocol_revenue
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
PORT = int(os.getenv("PORT", "8409"))

SERVICE_NAME = "DeFi Protocol Revenue, Fees & DEX Volume Intel"
SERVICE_DESCRIPTION = (
    "x402-paid live DeFi fundamentals intelligence for agents, from DefiLlama's public APIs: protocol 24h/7d/30d fees "
    "and protocol revenue, revenue-to-fee take rate and 7d momentum (optionally per chain or category); DEX spot volume "
    "leaders with 24h/7d/30d volume, market share %, 1d/7d change, parent-protocol aggregation and top chains; and a "
    "fee-efficiency screen joining fees, revenue, TVL, market cap and DEX volume to rank protocols by annualized "
    "fees/TVL yield, P/F and P/S multiples, and momentum. Pay per call in USDC on Base."
)

_REV_EXAMPLE = {
    "summary": {"protocols_matched": 3100, "fees": {"total_24h_usd": 58861758.1, "total_7d_usd": 377474457.95},
                "revenue": {"total_24h_usd": 35596780.68}, "revenue_to_fee_take_rate": {"24h": 0.6048}},
    "protocols": [{"rank": 1, "name": "Tether", "category": "Stablecoin Issuer",
                   "fees_usd": {"24h": 16945387, "7d": 118000000, "30d": 505000000},
                   "revenue_usd": {"24h": 16945387, "7d": 118000000, "30d": 505000000},
                   "revenue_to_fee_take_rate": {"24h": 1.0, "7d": 1.0, "30d": 1.0},
                   "fees_change_pct": {"1d": -1.2, "7d": 3.4}, "momentum_7d": {"label": "steady"}}],
}
_DEX_EXAMPLE = {
    "summary": {"total_24h_usd": 6372407416.19, "total_7d_usd": 39381325494.05, "change_1d_pct": -8.51, "dexs_tracked": 1769},
    "dexs": [{"rank": 1, "name": "Aero Slipstream", "parent": "aerodrome", "volume_usd": {"24h": 801815227, "7d": 4200000000},
              "market_share_pct": {"24h": 12.58}, "change_pct": {"1d": 4.1, "7d": -12.3}, "momentum": {"label": "steady"}}],
    "top_chains_by_volume_24h": [{"rank": 1, "chain": "Solana", "volume_24h_usd": 1800000000, "share_pct": 28.2}],
}
_EFF_EXAMPLE = {
    "summary": {"protocols_screened": 420, "with_mcap": 150, "median_fees_to_tvl_yield_pct": 3.1},
    "by_fees_to_tvl_yield": [{"rank": 1, "name": "Hyperliquid Perps", "category": "Derivatives", "tvl_usd": 4000000000,
                              "annualized_fees_usd": 900000000, "fees_to_tvl_yield_pct": 22.5, "mcap_usd": 12000000000,
                              "pf_ratio": 13.3, "ps_ratio": 15.1, "momentum_7d": {"label": "steady"}}],
    "lowest_pf": [{"name": "Example", "pf_ratio": 2.4}],
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/protocol-revenue": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live DeFi protocol fundamentals: 24h/7d/30d fees and protocol revenue per protocol, "
            "revenue-to-fee take rate, 1d/7d/1m fee and revenue change, 7d momentum, annualized run-rate, plus market "
            "totals and top categories by fees. Optional query: chain=Base  category=Lending  limit=30"
        ),
        "input": {"limit": 30},
        "schema": {
            "properties": {
                "chain": {"type": "string", "description": "Optional chain filter, e.g. Base, Ethereum, Solana, Arbitrum"},
                "category": {"type": "string", "description": "Optional DefiLlama category filter, e.g. Dexs, Lending, Derivatives, Liquid Staking"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30},
            },
        },
        "output_example": _REV_EXAMPLE,
        "tags": ["defi", "fees", "revenue", "fundamentals", "defillama"],
    },
    "/v1/dex-volume-leaders": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live DEX spot volume leaders: 24h/7d/30d volume per DEX, market share %, 1d/7d/1m change, "
            "momentum, parent-protocol aggregation (e.g. Uniswap V2+V3+V4), top chains by 24h volume, and top 1d gainers. "
            "Optional query: chain=Base  limit=30"
        ),
        "input": {"limit": 30},
        "schema": {
            "properties": {
                "chain": {"type": "string", "description": "Optional chain filter, e.g. Base, Ethereum, Solana, Arbitrum"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30},
            },
        },
        "output_example": _DEX_EXAMPLE,
        "tags": ["dex", "volume", "market-share", "defi", "defillama"],
    },
    "/v1/fee-efficiency-screen": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you want a DeFi valuation / capital-efficiency screen: protocols joined across fees, revenue, TVL, "
            "token market cap and DEX volume, ranked by annualized fees/TVL yield, with revenue/TVL yield, P/F "
            "(mcap / annualized fees) and P/S (mcap / annualized revenue) multiples, take rate and 7d momentum, plus "
            "lowest P/F and P/S lists. Optional query: min_tvl_usd=10000000  limit=30"
        ),
        "input": {"min_tvl_usd": 10000000, "limit": 30},
        "schema": {
            "properties": {
                "min_tvl_usd": {"type": "number", "minimum": 0, "default": 10000000, "description": "Minimum TVL (USD) to include"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30},
            },
        },
        "output_example": _EFF_EXAMPLE,
        "tags": ["defi", "valuation", "pf-ratio", "ps-ratio", "capital-efficiency", "tvl", "defillama"],
    },
}


def public_base(request: Request | None = None) -> str:
    """RENDER_EXTERNAL_URL first, then PUBLIC_BASE_URL, then the request's own base URL."""
    env = os.getenv("RENDER_EXTERNAL_URL") or os.getenv("PUBLIC_BASE_URL")
    if env:
        return env.rstrip("/")
    if request is not None:
        return str(request.base_url).rstrip("/")
    return f"http://127.0.0.1:{PORT}"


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


async def _run(coro):
    try:
        return JSONResponse(await coro)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/protocol-revenue")
async def v1_protocol_revenue(
    chain: str | None = Query(None, description="Optional chain filter, e.g. Base"),
    category: str | None = Query(None, description="Optional category filter, e.g. Lending"),
    limit: int = Query(30, ge=1, le=200),
) -> JSONResponse:
    return await _run(protocol_revenue(chain=chain, category=category, limit=limit))


@app.get("/v1/dex-volume-leaders")
async def v1_dex_volume_leaders(
    chain: str | None = Query(None, description="Optional chain filter, e.g. Base"),
    limit: int = Query(30, ge=1, le=200),
) -> JSONResponse:
    return await _run(dex_volume_leaders(chain=chain, limit=limit))


@app.get("/v1/fee-efficiency-screen")
async def v1_fee_efficiency_screen(
    min_tvl_usd: float = Query(10_000_000, ge=0, description="Minimum TVL (USD)"),
    limit: int = Query(30, ge=1, le=200),
) -> JSONResponse:
    return await _run(fee_efficiency_screen(min_tvl_usd=min_tvl_usd, limit=limit))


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
            "GET /v1/protocol-revenue?chain=&category=&limit=30": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/dex-volume-leaders?chain=&limit=30": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/fee-efficiency-screen?min_tvl_usd=10000000&limit=30": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
