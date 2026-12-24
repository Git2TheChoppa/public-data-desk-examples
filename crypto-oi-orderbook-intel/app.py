"""Crypto Open Interest & Orderbook Imbalance Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import market_microstructure, oi_leaderboard, orderbook_imbalance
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
PORT = int(os.getenv("PORT", "8407"))

SERVICE_NAME = "Crypto Open Interest & Orderbook Imbalance Intel"
SERVICE_DESCRIPTION = (
    "x402-paid live crypto derivatives microstructure for agents: cross-venue perpetual open interest (USD), 24h volume, "
    "OI/volume ratio and mark/index basis (Hyperliquid, dYdX v4, Gate, Bitget, KuCoin); L2 orderbook bid/ask depth and "
    "imbalance within 0.1/0.5/1% of mid, spreads and cross-venue mid divergence (Hyperliquid, Gate, Bitget, KuCoin); and a "
    "combined OI + orderbook + funding crowding/liquidity signal per symbol. Pay per call in USDC on Base."
)

_OI_EXAMPLE = {
    "venues": {"hyperliquid": {"ok": True, "markets": 177}, "dydx": {"ok": True, "markets": 20}},
    "leaderboard": [{
        "rank": 1, "symbol": "BTC", "venues_listed": ["bitget", "dydx", "gate", "hyperliquid", "kucoin"],
        "total_open_interest_usd": 6832294373.21, "total_volume_24h_usd": 7501448824.39, "oi_to_volume_ratio": 0.9108,
        "avg_mark_index_basis_bps": -1.43, "oi_weighted_funding_rate_8h": 0.0000734,
        "per_venue": {"hyperliquid": {"open_interest_usd": 2309470918.0, "volume_24h_usd": 2162842094.0,
                                     "oi_to_volume_ratio": 1.0678, "mark_index_basis_bps": -1.696}},
    }],
}
_OB_EXAMPLE = {
    "symbol": "BTC",
    "aggregate": {
        "depth": {"0.1%": {"bid_depth_usd": 30431413.0, "ask_depth_usd": 28314654.0, "imbalance": 0.036},
                  "1.0%": {"bid_depth_usd": 297220239.0, "ask_depth_usd": 304963841.0, "imbalance": -0.0129}},
        "avg_spread_bps": 0.0689,
        "mid_price_divergence": {"median_mid": 47182.175, "max_divergence_bps": 3.8786},
    },
    "per_venue": {"hyperliquid": {"mid_price": 47188.5, "spread_bps": 0.2119,
                                  "depth": {"0.5%": {"bid_depth_usd": 54365046.0, "ask_depth_usd": 50934994.0, "imbalance": 0.0326}}}},
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/oi-leaderboard": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live cross-venue crypto perpetual open interest: open interest (USD), 24h volume (USD), "
            "OI/volume ratio, mark/index basis (bps) and funding across Hyperliquid, dYdX v4, Gate, Bitget and KuCoin, "
            "aggregated per symbol and ranked by total open interest, with per-venue breakdown and venue OI share. "
            "Optional query: symbols=BTC,ETH  limit=25"
        ),
        "input": {"limit": 25},
        "schema": {
            "properties": {
                "symbols": {"type": "string", "description": "Comma-separated base symbols to filter, e.g. BTC,ETH,SOL"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 25},
            },
        },
        "output_example": _OI_EXAMPLE,
        "tags": ["open-interest", "perpetuals", "derivatives", "hyperliquid", "crypto"],
    },
    "/v1/orderbook-imbalance": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live L2 orderbook liquidity and imbalance for a crypto perpetual: bid/ask depth (USD) within "
            "0.1%, 0.5% and 1.0% of mid-price, bid/ask imbalance ratio (bid - ask) / (bid + ask), top-of-book spread in bps, "
            "and cross-venue mid-price divergence across Hyperliquid, Gate, Bitget and KuCoin. Optional query: symbol=BTC"
        ),
        "input": {"symbol": "BTC"},
        "schema": {
            "properties": {
                "symbol": {"type": "string", "default": "BTC", "description": "Base symbol, e.g. BTC, ETH, SOL"},
            },
        },
        "output_example": _OB_EXAMPLE,
        "tags": ["orderbook", "imbalance", "liquidity", "depth", "microstructure"],
    },
    "/v1/market-microstructure": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you want one combined microstructure read for a crypto perpetual: cross-venue open interest, L2 "
            "orderbook depth and imbalance, funding rates, mark/index basis, and a crowding (crowded_long / crowded_short / "
            "balanced) plus liquidity (thin / moderate / deep) signal with reasons. Optional query: symbol=BTC"
        ),
        "input": {"symbol": "BTC"},
        "schema": {
            "properties": {
                "symbol": {"type": "string", "default": "BTC", "description": "Base symbol, e.g. BTC, ETH, SOL"},
            },
        },
        "output_example": {
            "symbol": "BTC",
            "signal": {"crowding_label": "balanced", "crowding_score": 0.0, "liquidity_label": "deep",
                       "total_open_interest_usd": 6834923105.6, "oi_to_volume_ratio": 0.912,
                       "oi_weighted_funding_apr_pct": 8.09, "book_imbalance_1pct": -0.0129},
            "open_interest": {"per_venue": {"hyperliquid": {"open_interest_usd": 2310840611.0}}},
            "orderbook": {"aggregate": _OB_EXAMPLE["aggregate"]},
            "funding": {"hyperliquid": {"funding_rate_8h": 0.0001, "funding_apr_pct": 10.95}},
        },
        "tags": ["microstructure", "open-interest", "orderbook", "funding", "crowding"],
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


@app.get("/v1/oi-leaderboard")
async def v1_oi_leaderboard(
    symbols: str | None = Query(None, description="Comma-separated base symbols, e.g. BTC,ETH"),
    limit: int = Query(25, ge=1, le=200),
) -> JSONResponse:
    return await _run(oi_leaderboard(symbols=symbols, limit=limit))


@app.get("/v1/orderbook-imbalance")
async def v1_orderbook_imbalance(
    symbol: str = Query("BTC", min_length=1, max_length=30, description="Base symbol, e.g. BTC"),
) -> JSONResponse:
    return await _run(orderbook_imbalance(symbol=symbol))


@app.get("/v1/market-microstructure")
async def v1_market_microstructure(
    symbol: str = Query("BTC", min_length=1, max_length=30, description="Base symbol, e.g. BTC"),
) -> JSONResponse:
    return await _run(market_microstructure(symbol=symbol))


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
            "GET /v1/oi-leaderboard?symbols=BTC,ETH&limit=25": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/orderbook-imbalance?symbol=BTC": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/market-microstructure?symbol=BTC": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
