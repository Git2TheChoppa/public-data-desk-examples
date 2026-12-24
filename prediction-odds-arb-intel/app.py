"""Prediction Market Cross-Venue Odds & Arb Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import cross_venue_arb, event_consensus_brief, high_conviction_movers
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
DEFAULT_PUBLIC_BASE_URL = "https://prediction-odds-arb-intel.onrender.com"
PORT = int(os.getenv("PORT", "8414"))

SERVICE_NAME = "Prediction Market Cross-Venue Odds & Arb Intel"
SERVICE_DESCRIPTION = (
    "x402-paid prediction-market intelligence for agents, from Polymarket's public Gamma API and Kalshi's public API: "
    "cross-venue matches between live Polymarket and Kalshi markets with implied-probability spreads (pp / bps), "
    "executable gross arb edge from bids/asks, direction and 24h volume on both sides, plus top unmatched high-volume "
    "markets; high-conviction and moving markets across both venues (top 24h volume, >80% or <20% conviction, biggest "
    "24h probability movers, tightest spreads); and an event consensus brief with volume-weighted cross-venue consensus "
    "probabilities, venue disagreement alerts, venue totals and category breakdowns, and a structured agent brief "
    "(market-wide when no topic or query is given). No query parameters required. Pay per call in USDC on Base."
)

_ARB_SCHEMA = {
    "min_spread_bps": {"type": "number", "description": "Optional minimum absolute probability spread in bps (100 bps = 1pp)", "default": 0},
    "limit": {"type": "integer", "description": "Max matched pairs (1-100)", "default": 20},
}
_MOVERS_SCHEMA = {
    "venue": {"type": "string", "enum": ["all", "polymarket", "kalshi"], "default": "all"},
    "limit": {"type": "integer", "description": "Max markets per list (1-100)", "default": 25},
}
_BRIEF_SCHEMA = {
    "topic": {"type": "string", "description": "Optional topic: macro, politics, elections, geopolitics, crypto, sports, tech/ai, entertainment, weather"},
    "query": {"type": "string", "description": "Optional keyword(s), e.g. 'fed', 'bitcoin', 'newsom'. Omitted topic and query = market-wide brief"},
}

_PM_EX = {
    "venue": "polymarket", "id": "512345", "title": "Will Gavin Newsom win the 2028 Democratic presidential nomination?",
    "event_title": "Democratic Presidential Nominee 2028", "outcome_label": "Yes", "prob": 0.1405, "bid": 0.14, "ask": 0.141,
    "spread": 0.001, "change_24h": 0.004, "volume_24h": 48210.5, "volume_total": 3910221.2, "liquidity": 210344.1,
    "open_interest": None, "end": "2028-11-07T00:00:00Z", "category": "elections", "sports_type": None,
    "url": "https://polymarket.com/event/democratic-presidential-nominee-2028",
}
_K_EX = {
    "venue": "kalshi", "id": "KXPRESNOMD-28-GNEWS", "title": "Will Gavin Newsom be the Democratic Presidential nominee in 2028?",
    "event_title": "2028 Democratic presidential nominee", "outcome_label": "Gavin Newsom", "prob": 0.125, "bid": 0.12,
    "ask": 0.13, "spread": 0.01, "change_24h": -0.01, "volume_24h": 21044.0, "volume_total": 812345.0, "liquidity": None,
    "open_interest": 402113.2, "end": "2028-11-08T00:00:00Z", "category": "elections", "kalshi_category": "Elections",
    "url": "https://kalshi.com/markets/kxpresnomd",
}
_PAIR_EX = {
    "match_score": 1.113, "category": "elections", "polymarket": _PM_EX, "kalshi": _K_EX,
    "polymarket_prob": 0.1405, "kalshi_prob": 0.125, "spread_pp": 1.55, "spread_bps": 155,
    "gross_arb_edge": 0.01, "gross_arb_edge_bps": 100, "arb_direction": "buy YES on Kalshi, buy NO on Polymarket",
    "volume_24h_combined": 69254.5,
}
_ARB_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "filters": {"min_spread_bps": 0, "limit": 20},
    "coverage": {"polymarket_markets": 1184, "kalshi_markets": 24001, "matches": 405},
    "stats": {"pairs_returned": 20, "pairs_meeting_min_spread": 405, "positive_gross_edge_pairs": 37, "median_spread_bps": 60},
    "pairs": [_PAIR_EX],
    "top_unmatched_high_volume": {"polymarket": [_PM_EX], "kalshi": [_K_EX]},
    "summary": "405 cross-venue market matches between Polymarket and Kalshi; 405 with |spread| >= 0 bps; 37 show a positive gross executable edge before fees.",
}
_MOVERS_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "filters": {"venue": "all", "limit": 25},
    "coverage": {"polymarket_markets": 1184, "kalshi_markets": 24001, "scanned": 25185},
    "by_category": [{"category": "sports", "markets": 15000, "volume_24h": 21003445.0}],
    "top_by_volume_24h": [_PM_EX],
    "high_conviction": [_K_EX],
    "biggest_24h_movers": [_PM_EX],
    "tightest_spread_liquid": [_K_EX],
    "summary": "25185 live markets scanned (all); 25 high-conviction (>80% or <20%) markets ranked.",
}
_BRIEF_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "scope": {"topic": None, "query": None, "label": "market-wide (macro, politics, crypto, sports and more)"},
    "venue_totals": {"polymarket": {"markets": 1184, "volume_24h": 41230988.1, "liquidity": 180223344.0},
                     "kalshi": {"markets": 24001, "volume_24h": 38112233.0, "open_interest": 90233112.0}},
    "by_category": {"sports": {"polymarket_markets": 600, "kalshi_markets": 15000, "polymarket_volume_24h": 2.1e7, "kalshi_volume_24h": 2.5e7}},
    "cross_venue_consensus": [{"polymarket_title": _PM_EX["title"], "kalshi_title": _K_EX["title"], "category": "elections",
                               "polymarket_prob": 0.1405, "kalshi_prob": 0.125, "consensus_prob": 0.1358,
                               "disagreement_pp": 1.55, "volume_24h_combined": 69254.5}],
    "venue_disagreement_alerts": [],
    "top_polymarket": [_PM_EX],
    "top_kalshi": [_K_EX],
    "agent_brief": "Prediction-market consensus brief for market-wide ...: 1184 Polymarket and 24001 Kalshi live markets in scope.",
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/cross-venue-arb": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need cross-venue prediction market arbitrage intel: live Polymarket vs Kalshi markets matched by "
            "title/entity/keyword similarity and category, with implied probabilities, spread in percentage points and bps, "
            "executable gross arb edge from bids/asks and direction, bid/ask, 24h volume, liquidity/open interest and links "
            "on both sides, plus top unmatched high-volume markets per venue. Optional min_spread_bps, limit (default 20). "
            "No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _ARB_SCHEMA},
        "output_example": _ARB_EXAMPLE,
        "tags": ["prediction-markets", "polymarket", "kalshi", "arbitrage", "odds", "cross-venue"],
    },
    "/v1/high-conviction-movers": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need high-volume, high-conviction prediction markets across Polymarket and Kalshi: top markets by "
            "24h volume, high-conviction markets (>80% or <20%), biggest 24h probability movers, and tightest-spread liquid "
            "markets, each with probability, bid/ask, spread, 24h change, volume, category, signals and link, plus a category "
            "breakdown. Optional venue (all, polymarket, kalshi), limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _MOVERS_SCHEMA},
        "output_example": _MOVERS_EXAMPLE,
        "tags": ["prediction-markets", "polymarket", "kalshi", "movers", "conviction", "volume"],
    },
    "/v1/event-consensus-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a prediction market consensus brief across Polymarket and Kalshi: volume-weighted cross-venue "
            "consensus probabilities for matched markets, venue disagreement alerts (>= 5pp), venue totals (markets, 24h "
            "volume, liquidity / open interest), category breakdown, top markets per venue and a structured agent brief. "
            "Optional topic (macro, politics, elections, crypto, sports, ...) or query keyword; omitted = market-wide brief. "
            "No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["prediction-markets", "polymarket", "kalshi", "consensus", "brief", "odds"],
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




@app.get("/v1/cross-venue-arb")
async def v1_cross_venue_arb(
    min_spread_bps: float = Query(0, ge=0, description="Minimum absolute probability spread in bps"),
    limit: int = Query(20, ge=1, le=100, description="Max matched pairs (1-100)"),
) -> JSONResponse:
    return await _guard(cross_venue_arb(min_spread_bps, limit))


@app.get("/v1/high-conviction-movers")
async def v1_high_conviction_movers(
    venue: str = Query("all", description="all (default), polymarket, kalshi"),
    limit: int = Query(25, ge=1, le=100, description="Max markets per list (1-100)"),
) -> JSONResponse:
    return await _guard(high_conviction_movers(venue, limit))


@app.get("/v1/event-consensus-brief")
async def v1_event_consensus_brief(
    topic: str | None = Query(None, description="Optional topic, e.g. macro, politics, crypto, sports"),
    query: str | None = Query(None, description="Optional keyword(s), e.g. fed, bitcoin"),
) -> JSONResponse:
    return await _guard(event_consensus_brief(topic, query))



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
            "GET /v1/cross-venue-arb": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/high-conviction-movers": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/event-consensus-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
