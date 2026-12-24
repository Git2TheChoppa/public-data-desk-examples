"""Crypto Token Unlocks, Emissions & Vesting Cliff Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import fdv_overhang_screener, unlock_shock_brief, upcoming_unlocks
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
DEFAULT_PUBLIC_BASE_URL = "https://token-unlocks-emissions-intel.onrender.com"
PORT = int(os.getenv("PORT", "8415"))

SERVICE_NAME = "Crypto Token Unlocks, Emissions & Vesting Cliff Intel"
SERVICE_DESCRIPTION = (
    "x402-paid crypto token unlock, emissions and vesting intelligence for agents, from DeFiLlama's public emissions/unlock "
    "schedules joined with live CoinGecko market data (CoinPaprika fallback): upcoming token unlocks over 7/30/90 days "
    "(vesting cliffs, recurring cliffs and linear emissions) ranked by USD value and by % of circulating supply, with unlock "
    "date, token amount, USD value, % of circulating supply, days to unlock and recipient allocations; an FDV overhang "
    "screener ranking tokens by FDV-to-circulating-market-cap ratio with locked/uncirculated % of supply and scheduled "
    "emission inflation pressure; and an unlock supply-shock brief scoring unlock USD vs 24h trading volume (days of volume "
    "to absorb), dilution and FDV overhang into a 0-100 shock score and structured agent brief (market-wide when no token is "
    "given). No query parameters required. Pay per call in USDC on Base."
)

_UNLOCKS_SCHEMA = {
    "days": {"type": "integer", "description": "Lookahead window in days (1-90; typical 7, 30, 90)", "default": 30},
    "limit": {"type": "integer", "description": "Max rows per ranked list (1-100)", "default": 25},
}
_FDV_SCHEMA = {
    "min_mcap_usd": {"type": "number", "description": "Optional minimum circulating market cap in USD", "default": 0},
    "limit": {"type": "integer", "description": "Max tokens per ranked list (1-100)", "default": 25},
}
_BRIEF_SCHEMA = {
    "token": {"type": "string", "description": "Optional token slug, name or symbol, e.g. arbitrum, sui, aptos, ONDO. Omitted = market-wide top unlock supply-shock brief"},
    "symbol": {"type": "string", "description": "Optional token symbol, e.g. ARB, SUI, TIA (alias of token)"},
    "days": {"type": "integer", "description": "Lookahead window in days (1-90)", "default": 30},
}

_EV_EX = {
    "slug": "ondo-finance", "name": "Ondo Finance", "symbol": "ONDO", "coingecko_id": "ondo-finance", "category": "RWA",
    "unlock_type": "cliff", "unlock_date": "2027-01-17T17:25:48+00:00", "days_to_unlock": 24.59, "window_days": None,
    "token_amount": 1710101379.64, "usd_value": 279728123.07, "pct_of_circulating_supply": 35.1198,
    "allocations": [{"recipient": "Private Sale", "category": "privateSale", "amount": 1710101379.64}],
    "price_usd": 0.1636, "circulating_supply": 4869330647.0, "volume_24h_usd": 101800000.0, "market_data_source": "coingecko",
    "rank_by_usd_value": 2, "rank_by_pct_of_circulating": 2,
}
_TOK_EX = {
    "slug": "ondo-finance", "name": "Ondo Finance", "symbol": "ONDO", "coingecko_id": "ondo-finance", "category": "RWA",
    "token_amount": 1710101379.64, "usd_value": 279728123.07, "pct_of_circulating_supply": 35.1198,
    "next_cliff_date": "2027-01-17T17:25:48+00:00", "next_cliff_days": 24.59, "cliff_events_in_window": 1,
    "volume_24h_usd": 101800000.0, "unlock_usd_to_24h_volume": 2.748,
}
_UNLOCKS_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "filters": {"days": 30, "limit": 25},
    "coverage": {"emissions_protocols_listed": 370, "emissions_schedules_loaded": 370, "tokens_with_market_data": 305,
                 "tokens_with_unlocks_in_window": 180, "unlock_events": 215, "excluded": {"ant": "tokenized_stock"}},
    "totals": {"unlock_usd_in_window": 1543955779.35},
    "unlocks_ranked_by_usd_value": [_EV_EX],
    "unlocks_ranked_by_pct_of_circulating_supply": [_EV_EX],
    "tokens_ranked_by_total_unlock_usd": [_TOK_EX],
    "summary": "180 tokens have scheduled unlocks/emissions in the next 30 days, totalling $1.54B across 215 unlock events/streams.",
    "methodology": "Unlock amounts come from DeFiLlama emission schedules ...",
    "upstream_errors": [],
}
_FDV_EX = {
    "slug": "memecore", "name": "MemeCore", "symbol": "M", "coingecko_id": "memecore", "category": "Chain",
    "price_usd": 0.4879, "market_cap_usd": 1128179746.0, "fdv_usd": 4879375000.0, "fdv_to_mcap_ratio": 4.325,
    "circulating_supply": 2312335428.59, "fully_diluted_supply": 10000000000.0, "circulating_pct_of_supply": 23.12,
    "locked_uncirculated_pct_of_supply": 76.88, "scheduled_emission_30d_tokens": 56111111.11,
    "scheduled_emission_30d_usd": 27376386.67, "scheduled_emission_30d_pct_of_circulating": 2.427,
    "scheduled_emission_365d_tokens": 673333333.3, "annual_inflation_pct_of_circulating": 29.12, "emission_pressure": "high",
    "volume_24h_usd": 733900.0, "market_cap_rank": 60, "market_data_source": "coingecko",
    "allocation_pct_current": {"insiders": 40.0, "ecosystem": 60.0}, "rank": 1,
}
_FDV_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "filters": {"min_mcap_usd": 0, "limit": 25},
    "coverage": {"emissions_schedules_loaded": 370, "tokens_with_market_data": 305, "tokens_screened": 305, "excluded": {}},
    "tokens_ranked_by_fdv_overhang": [_FDV_EX],
    "tokens_ranked_by_emission_inflation": [{"slug": "memecore", "name": "MemeCore", "symbol": "M", "market_cap_usd": 1128179746.0,
                                             "fdv_to_mcap_ratio": 4.325, "annual_inflation_pct_of_circulating": 29.12,
                                             "emission_pressure": "high", "scheduled_emission_30d_pct_of_circulating": 2.427}],
    "summary": "305 tokens screened (market cap >= $0.00).",
    "methodology": "FDV = max(CoinGecko FDV, price x fully diluted supply) ...",
    "upstream_errors": [],
}
_SHOCK_EX = {
    "slug": "arbitrum-foundation", "name": "Arbitrum Foundation", "symbol": "ARB", "coingecko_id": "arbitrum", "category": "Canonical Bridge",
    "window_days": 30, "unlock_tokens_in_window": 108050000.0, "unlock_usd_in_window": 11512003.16,
    "unlock_pct_of_circulating_supply": 1.5, "volume_24h_usd": 97510000.0, "days_of_volume_to_absorb": 0.118,
    "cliff_events_in_window": 1,
    "next_cliff": {"date": "2027-01-14T00:00:00+00:00", "days_to_unlock": 21.76, "token_amount": 92650000.0, "usd_value": 9870000.0,
                   "pct_of_circulating_supply": 1.286, "allocations": []},
    "largest_cliff": {"date": "2027-01-14T00:00:00+00:00", "days_to_unlock": 21.76, "token_amount": 92650000.0, "usd_value": 9870000.0,
                      "pct_of_circulating_supply": 1.286, "allocations": []},
    "price_usd": 0.1065, "market_cap_usd": 767690000.0, "fdv_usd": 1066000000.0, "fdv_to_mcap_ratio": 1.388,
    "locked_uncirculated_pct_of_supply": 27.95, "annual_inflation_pct_of_circulating": 4.66, "emission_pressure": "low",
    "shock_score": 13.5, "shock_level": "low", "market_data_source": "coingecko",
}
_BRIEF_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "scope": {"token": None, "label": "market-wide", "days": 30},
    "coverage": {"emissions_schedules_loaded": 370, "tokens_with_market_data": 305, "tokens_with_unlocks_in_window": 180, "excluded": {}},
    "totals": {"unlock_usd_in_window": 1543955779.35, "shock_levels": {"low": 92, "moderate": 36, "high": 32, "severe": 20}},
    "top_supply_shocks": [_SHOCK_EX],
    "largest_unlocks_by_usd": [{"slug": "bitcoin", "name": "Bitcoin", "symbol": "BTC", "unlock_usd_in_window": 616547529.94,
                                "unlock_pct_of_circulating_supply": 0.065, "days_of_volume_to_absorb": 0.028,
                                "fdv_to_mcap_ratio": 1.0, "shock_score": 1.2, "shock_level": "low"}],
    "hardest_to_absorb_vs_volume": [],
    "agent_brief": "Market-wide unlock supply-shock brief, next 30 days: 180 tokens with scheduled unlocks/emissions totalling $1.54B.",
    "methodology": "shock_score 0-100 = absorption + dilution + FDV overhang ...",
    "upstream_errors": [],
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/upcoming-unlocks": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need upcoming crypto token unlocks and emissions: vesting cliffs, recurring cliffs and linear "
            "emissions over the next 7/30/90 days from DeFiLlama unlock schedules, priced with live CoinGecko data, ranked by "
            "USD value and by % of circulating supply, with unlock date, days to unlock, token amount, USD value, % of "
            "circulating supply, recipient allocations, and per-token totals with unlock USD vs 24h volume. Optional days "
            "(default 30), limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _UNLOCKS_SCHEMA},
        "output_example": _UNLOCKS_EXAMPLE,
        "tags": ["token-unlocks", "vesting", "cliff", "emissions", "supply", "defillama"],
    },
    "/v1/fdv-overhang-screener": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need to screen tokens for FDV overhang and emission inflation: tokens ranked by FDV-to-circulating-"
            "market-cap ratio, with circulating and fully diluted supply, locked/uncirculated % of supply, scheduled 30d/365d "
            "emissions, annual emission inflation as % of circulating supply and pressure level, plus a separate ranking by "
            "emission inflation. Optional min_mcap_usd, limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _FDV_SCHEMA},
        "output_example": _FDV_EXAMPLE,
        "tags": ["fdv", "overhang", "dilution", "inflation", "emissions", "tokenomics"],
    },
    "/v1/unlock-shock-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need an unlock supply-shock brief: scheduled unlock USD vs 24h trading volume (days of volume to "
            "absorb), unlock % of circulating supply, next and largest cliffs, FDV overhang and emission inflation combined "
            "into a 0-100 shock score and level, risk flags, 7/30/90d windows and a structured agent brief for one token; "
            "without a token, a market-wide brief with top supply shocks, largest unlocks and hardest-to-absorb unlocks. "
            "Optional token or symbol (e.g. ARB, sui), days (default 30). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["token-unlocks", "supply-shock", "vesting", "brief", "risk", "volume"],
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




@app.get("/v1/upcoming-unlocks")
async def v1_upcoming_unlocks(
    days: int = Query(30, ge=1, le=90, description="Lookahead window in days (1-90; typical 7, 30, 90)"),
    limit: int = Query(25, ge=1, le=100, description="Max rows per ranked list (1-100)"),
) -> JSONResponse:
    return await _guard(upcoming_unlocks(days, limit))


@app.get("/v1/fdv-overhang-screener")
async def v1_fdv_overhang_screener(
    min_mcap_usd: float = Query(0, ge=0, description="Minimum circulating market cap in USD"),
    limit: int = Query(25, ge=1, le=100, description="Max tokens per ranked list (1-100)"),
) -> JSONResponse:
    return await _guard(fdv_overhang_screener(min_mcap_usd, limit))


@app.get("/v1/unlock-shock-brief")
async def v1_unlock_shock_brief(
    token: str | None = Query(None, description="Optional token slug, name or symbol, e.g. arbitrum, sui, ONDO"),
    symbol: str | None = Query(None, description="Optional token symbol, e.g. ARB, SUI, TIA"),
    days: int = Query(30, ge=1, le=90, description="Lookahead window in days (1-90)"),
) -> JSONResponse:
    return await _guard(unlock_shock_brief(token, symbol, days))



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
            "GET /v1/upcoming-unlocks": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/fdv-overhang-screener": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/unlock-shock-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
