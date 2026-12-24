"""DeFi Lending Rates, Utilization & Liquidation Risk Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import borrow_stress_brief, lending_rates_top, utilization_spikes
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
DEFAULT_PUBLIC_BASE_URL = "https://defi-lending-liq-intel.onrender.com"
PORT = int(os.getenv("PORT", "8416"))

SERVICE_NAME = "DeFi Lending Rates, Utilization & Liquidation Risk Intel"
SERVICE_DESCRIPTION = (
    "x402-paid DeFi lending intelligence for agents, from DeFiLlama's public yields/borrow dataset (Aave, Morpho, Compound, "
    "Spark, Venus, Kamino, Euler, Fluid and more; Morpho / DeFiLlama pools fallbacks): top supply and borrow APYs, net "
    "borrow-supply spread, TVL, total supplied/borrowed and utilization across major lending protocols and chains; "
    "high-utilization pools approaching kink / rate-spike thresholds ranked by utilization and borrow stress; and a borrow "
    "stress brief with a 0-100 DeFi lending stress score, borrow-cost spikes, kink-zone pool count and TVL at risk, top "
    "carry / de-risk signals and a structured agent summary (market-wide when no chain or protocol is given). "
    "No query parameters required. Pay per call in USDC on Base."
)

_RATES_SCHEMA = {
    "chain": {"type": "string", "description": "Optional chain filter, e.g. Ethereum, Base, Arbitrum, Solana (aliases: eth, arb, op, bnb)"},
    "protocol": {"type": "string", "description": "Optional protocol filter, e.g. aave-v3, morpho-blue, compound-v3 (aliases: aave, morpho, compound)"},
    "symbol": {"type": "string", "description": "Optional asset symbol filter, e.g. USDC, WETH"},
    "min_tvl_usd": {"type": "number", "description": "Minimum pool size (total supplied USD)", "default": 1000000},
    "limit": {"type": "integer", "description": "Max rows per ranked list (1-100)", "default": 25},
}
_UTIL_SCHEMA = {
    "min_utilization_pct": {"type": "number", "description": "Minimum utilization % to include (0-120)", "default": 80},
    "min_tvl_usd": {"type": "number", "description": "Minimum pool size (total supplied USD)", "default": 500000},
    "limit": {"type": "integer", "description": "Max rows per ranked list (1-100)", "default": 25},
    "chain": {"type": "string", "description": "Optional chain filter"},
    "protocol": {"type": "string", "description": "Optional protocol filter"},
}
_BRIEF_SCHEMA = {
    "chain": {"type": "string", "description": "Optional chain filter, e.g. Base. Omitted = market-wide"},
    "protocol": {"type": "string", "description": "Optional protocol filter, e.g. aave-v3. Omitted = market-wide"},
}

_POOL_EX = {
    "protocol": "dolomite", "chain": "Ethereum", "symbol": "USD1", "pool_meta": None, "stablecoin": True,
    "supply_apy": 32.005, "supply_apy_base": 32.005, "supply_apy_reward": None, "borrow_apy": 34.969,
    "borrow_apy_reward": None, "borrow_apy_net": 34.969, "net_spread_apy": 2.964, "tvl_usd": 0.0,
    "total_supplied_usd": 75845659.0, "total_borrowed_usd": 76255243.0, "available_liquidity_usd": 0.0,
    "utilization_pct": 100.54, "utilization_zone": "critical", "ltv": 0.0, "supply_apy_change_1d": 0.1,
    "supply_apy_change_7d": -0.4, "pool_id": "…", "rank": 1,
}
_RATES_EXAMPLE = {
    "as_of": "2026-12-24T03:30:00+00:00",
    "filters": {"chain": None, "protocol": None, "symbol": None, "min_tvl_usd": 1000000, "limit": 25},
    "coverage": {"pools_in_dataset": 1437, "pools_matching_filters": 1431, "pools_above_min_tvl": 600, "pools_with_borrow_rate": 571,
                 "source": "defillama:yields.llama.fi/poolsBorrow", "borrow_metrics_available": True, "upstream_errors": []},
    "market_summary": {"total_supplied_usd": 31330110870.0, "total_borrowed_usd": 18118577996.0, "aggregate_utilization_pct": 57.83,
                       "supply_weighted_supply_apy": 1.567, "borrow_weighted_borrow_apy": 3.983, "median_stablecoin_borrow_apy": 5.053},
    "top_supply_apy": [_POOL_EX], "top_borrow_apy": [_POOL_EX], "cheapest_borrow_apy": [_POOL_EX],
    "top_net_spread": [_POOL_EX], "largest_by_supplied": [_POOL_EX],
    "by_protocol_chain": [{"protocol": "aave-v3", "chain": "Ethereum", "pools": 24, "total_supplied_usd": 13041295423.0,
                           "total_borrowed_usd": 7561535273.0, "utilization_pct": 57.98, "supply_weighted_supply_apy": 1.761,
                           "borrow_weighted_borrow_apy": 3.41}],
    "summary": "600 lending pools (size >= $1.00M) across 81 protocol/chain pairs: $31.33B supplied, $18.12B borrowed, aggregate utilization 57.8%.",
    "methodology": "Pool size for min_tvl_usd = total supplied USD ...",
}
_UTIL_EX = dict(_POOL_EX, borrow_stress_score=90.0, borrow_stress_level="severe", borrow_apy_vs_median=7.01,
                withdrawable_before_100pct_usd=0.0)
_UTIL_EXAMPLE = {
    "as_of": "2026-12-24T03:30:00+00:00",
    "filters": {"min_utilization_pct": 80, "min_tvl_usd": 500000, "limit": 25, "chain": None, "protocol": None},
    "coverage": {"pools_in_dataset": 1437, "pools_with_utilization_above_min_tvl": 680, "pools_at_or_above_threshold": 199,
                 "source": "defillama:yields.llama.fi/poolsBorrow", "borrow_metrics_available": True, "upstream_errors": []},
    "utilization_zones": {"elevated": {"pools": 134, "total_supplied_usd": 9642139105.0, "total_borrowed_usd": 8178478019.0, "available_liquidity_usd": 1463661086.0},
                          "kink": {"pools": 43, "total_supplied_usd": 1033039350.0, "total_borrowed_usd": 949192101.0, "available_liquidity_usd": 83847249.0},
                          "critical": {"pools": 22, "total_supplied_usd": 499639842.0, "total_borrowed_usd": 484923613.0, "available_liquidity_usd": 15133896.0}},
    "median_borrow_apy_reference": 4.99,
    "ranked_by_utilization": [_UTIL_EX], "ranked_by_borrow_stress": [_UTIL_EX],
    "summary": "199 of 680 lending pools (size >= $500.0K) are at or above 80% utilization; 65 pools are in the kink zone (>= 90%), of which 22 are critical (>= 95%).",
    "methodology": "Utilization zones: elevated 80-90%, kink 90-95%, critical >= 95% ...",
}
_BRIEF_EXAMPLE = {
    "as_of": "2026-12-24T03:30:00+00:00",
    "scope": {"chain": None, "protocol": None, "label": "market-wide"},
    "coverage": {"pools_in_dataset": 1437, "pools_in_scope": 1431, "pools_in_scope_above_500k": 725,
                 "source": "defillama:yields.llama.fi/poolsBorrow", "borrow_metrics_available": True, "upstream_errors": []},
    "stress": {"stress_score": 26.8, "stress_level": "low",
               "components": {"aggregate_utilization": 12.5, "kink_zone_borrow_share": 7.9, "stablecoin_borrow_cost": 3.0, "borrow_cost_spikes": 3.4}},
    "totals": {"total_supplied_usd": 31422461068.0, "total_borrowed_usd": 18162367911.0, "aggregate_utilization_pct": 57.8,
               "borrow_weighted_borrow_apy": 3.988, "median_stablecoin_borrow_apy": 4.988, "stablecoin_borrow_weighted_borrow_apy": 4.818,
               "elevated_utilization_pools": 134, "kink_zone_pools": 65, "kink_zone_borrowed_usd": 1434115714.0,
               "kink_zone_supplied_usd": 1532679192.0, "kink_zone_borrow_share_pct": 7.9, "critical_utilization_pools": 22,
               "borrow_cost_spike_pools": 41, "supply_apy_1d_jump_pools": 9},
    "top_stressed_pools": [_UTIL_EX], "borrow_cost_spikes": [_UTIL_EX], "supply_apy_1d_jumps": [_POOL_EX],
    "carry_signals": {"top_stablecoin_supply_apy": [], "negative_spread_reward_subsidized": []},
    "de_risk_signals": [_UTIL_EX],
    "by_protocol": [{"protocol": "aave-v3", "pools": 60, "total_supplied_usd": 20000000000.0, "total_borrowed_usd": 11000000000.0,
                     "utilization_pct": 55.0, "kink_zone_pools": 3, "borrow_weighted_borrow_apy": 3.6}],
    "agent_brief": "DeFi lending stress brief (market-wide): stress score 26.8/100 (low). ...",
    "methodology": "stress_score 0-100 = aggregate utilization + kink-zone borrow share + stablecoin borrow cost + borrow-cost spikes ...",
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/lending-rates-top": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need current DeFi lending rates: top supply APYs, top and cheapest borrow APYs, net borrow-supply "
            "spread, TVL, total supplied/borrowed, available liquidity and utilization across major lending protocols (Aave, "
            "Morpho, Compound, Spark, Venus, Kamino, Euler, Fluid...) and chains, plus per protocol/chain aggregates and a "
            "market summary. Optional chain, protocol, symbol, min_tvl_usd (default 1000000), limit (default 25). "
            "No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _RATES_SCHEMA},
        "output_example": _RATES_EXAMPLE,
        "tags": ["defi", "lending", "apy", "borrow-rates", "supply-rates", "aave", "morpho"],
    },
    "/v1/utilization-spikes": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need DeFi lending utilization and liquidity risk: pools at high utilization approaching kink / "
            "borrow rate-spike thresholds, ranked by utilization % and by a 0-100 borrow stress score, with utilization zone "
            "(elevated / kink / critical), borrow APY vs median, withdrawable liquidity before 100% utilization, and counts "
            "and TVL per utilization zone. Optional min_utilization_pct (default 80), min_tvl_usd (default 500000), limit "
            "(default 25), chain, protocol. No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _UTIL_SCHEMA},
        "output_example": _UTIL_EXAMPLE,
        "tags": ["defi", "lending", "utilization", "liquidity-risk", "kink", "liquidation-risk"],
    },
    "/v1/borrow-stress-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a DeFi lending stress brief: overall 0-100 lending stress score and level with components, "
            "aggregate utilization, borrow-cost spikes, 1d supply APY jumps, kink-zone pool count and borrowed/supplied USD at "
            "risk, top stressed pools, top stablecoin carry signals, de-risk signals, per-protocol breakdown and a structured "
            "agent summary. Optional chain and/or protocol (omitted = market-wide). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["defi", "lending", "stress", "borrow-cost", "liquidation-risk", "brief"],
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




@app.get("/v1/lending-rates-top")
async def v1_lending_rates_top(
    chain: str | None = Query(None, description="Optional chain filter, e.g. Ethereum, Base, Arbitrum, Solana"),
    protocol: str | None = Query(None, description="Optional protocol filter, e.g. aave-v3, morpho-blue, compound-v3"),
    symbol: str | None = Query(None, description="Optional asset symbol filter, e.g. USDC, WETH"),
    min_tvl_usd: float = Query(1_000_000, ge=0, description="Minimum pool size (total supplied USD)"),
    limit: int = Query(25, ge=1, le=100, description="Max rows per ranked list (1-100)"),
) -> JSONResponse:
    return await _guard(lending_rates_top(chain, protocol, symbol, min_tvl_usd, limit))


@app.get("/v1/utilization-spikes")
async def v1_utilization_spikes(
    min_utilization_pct: float = Query(80, ge=0, le=120, description="Minimum utilization % to include"),
    min_tvl_usd: float = Query(500_000, ge=0, description="Minimum pool size (total supplied USD)"),
    limit: int = Query(25, ge=1, le=100, description="Max rows per ranked list (1-100)"),
    chain: str | None = Query(None, description="Optional chain filter"),
    protocol: str | None = Query(None, description="Optional protocol filter"),
) -> JSONResponse:
    return await _guard(utilization_spikes(min_utilization_pct, min_tvl_usd, limit, chain, protocol))


@app.get("/v1/borrow-stress-brief")
async def v1_borrow_stress_brief(
    chain: str | None = Query(None, description="Optional chain filter, e.g. Base"),
    protocol: str | None = Query(None, description="Optional protocol filter, e.g. aave-v3"),
) -> JSONResponse:
    return await _guard(borrow_stress_brief(chain, protocol))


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
                "example": f"{base}{path}",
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
            "GET /v1/lending-rates-top": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/utilization-spikes": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/borrow-stress-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
