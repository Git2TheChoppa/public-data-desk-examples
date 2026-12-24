"""Stablecoin Depeg, Bridge TVL & Chain Flow Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import bridge_flows, chain_capital_rotation, stablecoin_peg_risk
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
PORT = int(os.getenv("PORT", "8408"))

SERVICE_NAME = "Stablecoin Depeg, Bridge TVL & Chain Flow Intel"
SERVICE_DESCRIPTION = (
    "x402-paid live stablecoin and cross-chain capital flow intelligence for agents, from DefiLlama's public APIs: "
    "stablecoin peg deviation (bps) vs USD/fiat peg, 1d/7d/30d supply change, circulating market cap, peg mechanism and "
    "ranked depeg risk alerts; bridge 24h/7d/30d volume, per-chain breakdown and net inflow/outflow momentum; and a "
    "combined chain TVL + stablecoin supply + bridge net flow capital rotation report across L1s/L2s (Base, Ethereum, "
    "Arbitrum, Solana, Optimism, ...). Pay per call in USDC on Base."
)

_PEG_EXAMPLE = {
    "summary": {"stablecoins_above_min_mcap": 118, "total_circulating_mcap_usd": 276000000000.0,
                "usd_pegged_mcap_weighted_deviation_bps": -8.4, "usd_pegged_off_peg_100bps_count": 3},
    "depeg_risk_alerts": [{"rank": 1, "symbol": "apxUSD", "risk_score": 22.3, "risk_level": "medium",
                           "peg_status": "depeg_watch", "peg_deviation_bps": -222.77, "circulating_mcap_usd": 252811821.0}],
    "stablecoins": [{"rank": 1, "symbol": "USDT", "peg_currency": "USD", "peg_mechanism": "fiat-backed", "price_usd": 0.9989,
                     "peg_deviation_bps": -11.0, "peg_status": "on_peg", "circulating_mcap_usd": 169478602395.07,
                     "supply_change_pct": {"1d": -0.136, "7d": -1.182, "30d": -2.97}, "risk_level": "low"}],
}
_BRIDGE_EXAMPLE = {
    "totals": {"volume_24h_usd": 1324208785.07, "volume_7d_usd": 7416326752.18, "volume_30d_usd": 44371483419.04,
               "momentum": {"volume_24h_vs_7d_daily_avg": 1.25, "label": "accelerating"}},
    "bridges": [{"rank": 1, "name": "Circle CCTP", "volume_24h_usd": 438159079.0, "volume_7d_usd": 2100000000.0,
                 "volume_30d_usd": 9000000000.0, "momentum": {"label": "steady"}}],
    "chain_breakdown": [{"rank": 1, "chain": "Ethereum", "bridge_volume_24h_usd": 1080180141.0,
                         "incoming_24h_usd": 599781623.0, "outgoing_24h_usd": 480398518.0, "net_flow_24h_usd": 119383105.0,
                         "flow_direction_24h": "inflow"}],
}
_ROT_EXAMPLE = {
    "summary": {"chains_ranked": 180, "total_chain_tvl_usd": 90000000000.0, "total_stablecoin_mcap_usd": 280000000000.0},
    "chains": [{"rank": 1, "chain": "Ethereum", "tvl_usd": 32592504775.75, "stablecoin_mcap_usd": 130200000000.0,
                "stablecoin_supply_change_pct": {"1d": 0.1, "7d": -0.8, "30d": -2.1}, "bridge_net_flow_24h_usd": 119383105.0,
                "rotation_score": -3.2, "rotation_label": "neutral"}],
    "top_inflows": [{"chain": "Base", "rotation_score": 18.4, "rotation_label": "inflow"}],
    "top_outflows": [{"chain": "Solana", "rotation_score": -14.1, "rotation_label": "outflow"}],
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/stablecoin-peg-risk": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live stablecoin depeg risk: price vs peg deviation in bps (USD pegs and non-USD fiat pegs "
            "via FX reference rates), peg status, 1d/7d/30d circulating supply change, circulating market cap, peg type and "
            "mechanism, top chains, and stablecoins ranked by a transparent depeg risk score with reasons. "
            "Optional query: min_mcap_usd=10000000  limit=30"
        ),
        "input": {"min_mcap_usd": 10000000, "limit": 30},
        "schema": {
            "properties": {
                "min_mcap_usd": {"type": "number", "minimum": 0, "default": 10000000, "description": "Minimum circulating market cap (USD) to include"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30},
            },
        },
        "output_example": _PEG_EXAMPLE,
        "tags": ["stablecoin", "depeg", "peg", "risk", "defillama"],
    },
    "/v1/bridge-flows": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live cross-chain bridge flows: 24h/7d/30d bridge volume per bridge and in total, volume "
            "momentum, per-chain bridge volume breakdown, and chain net flow (incoming - outgoing) momentum with top "
            "inflow and outflow chains. Optional query: limit=25"
        ),
        "input": {"limit": 25},
        "schema": {
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 25},
            },
        },
        "output_example": _BRIDGE_EXAMPLE,
        "tags": ["bridge", "cross-chain", "flows", "net-flow", "defillama"],
    },
    "/v1/chain-capital-rotation": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you want a ranked capital rotation report across L1s/L2s (Base, Ethereum, Arbitrum, Solana, "
            "Optimism, ...): chain TVL, stablecoin market cap and 1d/7d/30d stablecoin supply change, bridge volume and "
            "net bridge flow, combined into a rotation score and inflow/outflow label, with top inflow/outflow chains. "
            "Optional query: limit=25"
        ),
        "input": {"limit": 25},
        "schema": {
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 25},
            },
        },
        "output_example": _ROT_EXAMPLE,
        "tags": ["chain", "tvl", "capital-rotation", "stablecoin", "bridge", "defillama"],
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


@app.get("/v1/stablecoin-peg-risk")
async def v1_stablecoin_peg_risk(
    min_mcap_usd: float = Query(10_000_000, ge=0, description="Minimum circulating market cap (USD)"),
    limit: int = Query(30, ge=1, le=200),
) -> JSONResponse:
    return await _run(stablecoin_peg_risk(min_mcap_usd=min_mcap_usd, limit=limit))


@app.get("/v1/bridge-flows")
async def v1_bridge_flows(limit: int = Query(25, ge=1, le=200)) -> JSONResponse:
    return await _run(bridge_flows(limit=limit))


@app.get("/v1/chain-capital-rotation")
async def v1_chain_capital_rotation(limit: int = Query(25, ge=1, le=200)) -> JSONResponse:
    return await _run(chain_capital_rotation(limit=limit))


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
            "GET /v1/stablecoin-peg-risk?min_mcap_usd=10000000&limit=30": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/bridge-flows?limit=25": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/chain-capital-rotation?limit=25": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
