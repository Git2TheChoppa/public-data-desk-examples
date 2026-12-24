"""DeFi Yield & Perp Funding Rate Scanner — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import defi_yields, funding_arb, yield_arb_snapshot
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
PORT = int(os.getenv("PORT", "8406"))

SERVICE_NAME = "DeFi Yield & Perp Funding Rate Scanner"
SERVICE_DESCRIPTION = (
    "x402-paid live DeFi intelligence for agents: cross-venue perpetual funding rates and funding-rate arb pairs "
    "(Hyperliquid, dYdX v4, Gate, Bitget, KuCoin), DefiLlama yield pools ranked by APY, and a combined "
    "yield + funding snapshot with delta-neutral carry ideas. Pay per call in USDC on Base."
)

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/funding-arb": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live perpetual futures funding rates and cross-venue funding-rate arbitrage: "
            "normalized 8h and annualized funding APRs across Hyperliquid, dYdX v4, Gate, Bitget and KuCoin, "
            "ranked long/short venue pairs by funding spread, plus top positive/negative funding markets. "
            "Optional query: symbols=BTC,ETH  min_venues=2  min_volume_usd=1000000  limit=20"
        ),
        "input": {"symbols": "BTC,ETH,SOL", "limit": 20},
        "schema": {
            "properties": {
                "symbols": {"type": "string", "description": "Comma-separated base symbols to filter, e.g. BTC,ETH,SOL"},
                "min_venues": {"type": "integer", "minimum": 2, "default": 2, "description": "Minimum venues listing the symbol"},
                "min_volume_usd": {"type": "number", "minimum": 0, "default": 1000000, "description": "Minimum 24h volume (USD) per venue market"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        },
        "output_example": {
            "venues": {"hyperliquid": {"ok": True, "markets": 177}, "dydx": {"ok": True, "markets": 20}},
            "arb_pairs": [{
                "symbol": "BTC", "short_venue": "dydx", "short_funding_apr_pct": 39.26,
                "long_venue": "kucoin", "long_funding_apr_pct": -0.11, "spread_apr_pct": 39.37,
                "per_venue": {"hyperliquid": {"funding_rate_8h": 0.0001, "funding_apr_pct": 10.95}},
            }],
            "top_positive_funding": [{"venue": "bitget", "market": "INITUSDT", "funding_apr_pct": 422.2}],
            "top_negative_funding": [{"venue": "gate", "market": "DIA_USDT", "funding_apr_pct": -12586.6}],
        },
        "tags": ["funding", "perpetuals", "arbitrage", "hyperliquid", "defi"],
    },
    "/v1/defi-yields": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need the best live DeFi yields on a chain (default Base): DefiLlama yield pools filtered by "
            "chain, minimum TVL, stablecoin-only and project, ranked by APY with base/reward APY breakdown, 30d mean APY, "
            "TVL, project, symbol, exposure and IL risk. Optional query: chain=Base  min_tvl=1000000  "
            "stablecoin_only=false  limit=20  project=aave-v3"
        ),
        "input": {"chain": "Base", "min_tvl": 1000000, "stablecoin_only": False, "limit": 20},
        "schema": {
            "properties": {
                "chain": {"type": "string", "default": "Base", "description": "DefiLlama chain name (e.g. Base, Ethereum, Arbitrum) or 'all'"},
                "min_tvl": {"type": "number", "minimum": 0, "default": 1000000},
                "stablecoin_only": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                "project": {"type": "string", "description": "Optional DefiLlama project slug filter, e.g. morpho-blue"},
                "exclude_outliers": {"type": "boolean", "default": True},
            },
        },
        "output_example": {
            "matched_pools": 167,
            "top_by_apy": [{
                "project": "morpho-blue", "chain": "Base", "symbol": "STEAKUSDC", "tvl_usd": 297043511,
                "apy": 4.29, "apy_base": 4.29, "apy_reward": None, "stablecoin": True, "il_risk": "no",
            }],
            "largest_by_tvl": [],
        },
        "tags": ["defi", "yields", "apy", "base", "defillama"],
    },
    "/v1/yield-arb-snapshot": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you want one combined market snapshot for yield and carry strategies: top Base stablecoin yields, "
            "top cross-venue perpetual funding-rate arb pairs, highest/lowest funding markets, and a ranked "
            "delta-neutral carry summary (stablecoin yield + short perp, or long/short perp across venues). "
            "Optional query: limit=10  min_tvl=1000000"
        ),
        "input": {"limit": 10},
        "schema": {
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "min_tvl": {"type": "number", "minimum": 0, "default": 1000000},
            },
        },
        "output_example": {
            "base_stablecoin_yields": [{"project": "morpho-blue", "symbol": "SIRLOINUSDC", "apy": 5.31, "tvl_usd": 399412003}],
            "perp_funding_arb_pairs": [{"symbol": "BTC", "short_venue": "dydx", "long_venue": "kucoin", "spread_apr_pct": 39.37}],
            "delta_neutral_carry": {"best": {"name": "cross-venue perp funding arb", "estimated_total_apr_pct": 39.37}, "candidates": []},
        },
        "tags": ["defi", "yields", "funding", "carry", "delta-neutral", "base"],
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


@app.get("/v1/funding-arb")
async def v1_funding_arb(
    symbols: str | None = Query(None, description="Comma-separated base symbols, e.g. BTC,ETH"),
    min_venues: int = Query(2, ge=2, le=5),
    min_volume_usd: float = Query(1_000_000, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> JSONResponse:
    try:
        return JSONResponse(await funding_arb(symbols=symbols, min_venues=min_venues,
                                              min_volume_usd=min_volume_usd, limit=limit))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/defi-yields")
async def v1_defi_yields(
    chain: str = Query("Base"),
    min_tvl: float = Query(1_000_000, ge=0),
    stablecoin_only: bool = Query(False),
    limit: int = Query(20, ge=1, le=100),
    project: str | None = Query(None),
    exclude_outliers: bool = Query(True),
) -> JSONResponse:
    try:
        return JSONResponse(await defi_yields(chain=chain, min_tvl=min_tvl, stablecoin_only=stablecoin_only,
                                              limit=limit, project=project, exclude_outliers=exclude_outliers))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/yield-arb-snapshot")
async def v1_yield_arb_snapshot(
    limit: int = Query(10, ge=1, le=50),
    min_tvl: float = Query(1_000_000, ge=0),
) -> JSONResponse:
    try:
        return JSONResponse(await yield_arb_snapshot(limit=limit, min_tvl=min_tvl))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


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
            "GET /v1/funding-arb?symbols=BTC,ETH&limit=20": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/defi-yields?chain=Base&min_tvl=1000000&stablecoin_only=false&limit=20": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/yield-arb-snapshot?limit=10": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
