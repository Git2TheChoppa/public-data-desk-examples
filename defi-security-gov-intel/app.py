"""DeFi Security, Hacks & DAO Governance Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import active_dao_votes, protocol_risk_brief, recent_hacks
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
DEFAULT_PUBLIC_BASE_URL = "https://defi-security-gov-intel.onrender.com"
PORT = int(os.getenv("PORT", "8413"))

SERVICE_NAME = "DeFi Security, Hacks & DAO Governance Intel"
SERVICE_DESCRIPTION = (
    "x402-paid DeFi security and DAO governance intelligence for agents, from DefiLlama's public hacks dataset and "
    "Snapshot's public GraphQL API: recent DeFi hacks and exploits with USD lost, chains, classification/technique, "
    "bridge and returned-funds flags, window totals and breakdowns by technique, classification, chain and target type; "
    "live Snapshot governance proposals across Aave, Arbitrum, Uniswap, Lido, ENS and Optimism with title, space, "
    "start/end times, time remaining, choices, scores, quorum, vote counts, leading choice and links (with recent closed "
    "proposals for context when few are active); and a protocol risk brief combining historical hack exposure with live "
    "governance activity, a transparent heuristic risk score and a structured agent brief (market-wide when no protocol "
    "is given). No query parameters required. Pay per call in USDC on Base."
)

_HACKS_SCHEMA = {
    "days": {"type": "integer", "description": "Lookback window in days (1-3650)", "default": 90},
    "chain": {"type": "string", "description": "Optional chain filter, e.g. Ethereum, Base, Arbitrum, Solana"},
    "technique": {"type": "string", "description": "Optional case-insensitive substring match on technique or classification, e.g. oracle, reentrancy"},
    "limit": {"type": "integer", "description": "Max incidents listed (1-200)", "default": 25},
}
_VOTES_SCHEMA = {
    "space": {"type": "string", "description": "Optional Snapshot space id, e.g. aavedao.eth, ens.eth"},
    "dao": {"type": "string", "description": "Optional DAO name: aave, arbitrum, uniswap, lido, ens, optimism"},
    "state": {"type": "string", "enum": ["active", "pending", "closed", "all"], "default": "active",
              "description": "Proposal state; active (default) also returns recent closed proposals for context when few are active"},
    "limit": {"type": "integer", "description": "Max proposals (1-100)", "default": 25},
}
_BRIEF_SCHEMA = {
    "protocol": {"type": "string", "description": "Optional protocol/DAO/chain, e.g. aave, uniswap, arbitrum, curve. Omitted = market-wide DeFi security & governance brief"},
}

_HACK_EX = {
    "date": "2026-12-22", "name": "SynFutures V3", "amount_lost_usd": 610000.0, "chains": ["Base"],
    "classification": None, "technique": None, "target_type": "DeFi Protocol", "bridge_hack": False,
    "returned_funds_usd": None, "funds_returned": False, "language": None, "defillama_id": "4215", "source": None,
    "description": "SynFutures V3 exploit ...",
}
_HACKS_EXAMPLE = {
    "window": {"days": 90, "from": "2026-09-24T02:30:00+00:00", "to": "2026-12-23T02:30:00+00:00"},
    "filters": {"chain": None, "technique": None, "limit": 25},
    "stats": {"incidents": 142, "total_lost_usd": 6710580545.06, "total_returned_usd": 6362234391.0,
              "incidents_with_unknown_amount": 25, "median_loss_usd": 437000.0,
              "bridge_hacks": {"count": 17, "amount_lost_usd": 46234169.0},
              "last_7_days": {"count": 18, "amount_lost_usd": 32387428.79},
              "largest_incident": {"date": "2026-10-29", "name": "Binance CEX", "amount_lost_usd": 6360000000.0,
                                   "chains": ["Ethereum", "Bitcoin"], "technique": "Key Leaked via Infrastructure"}},
    "breakdown_by_technique": [{"name": "Key Leaked via Infrastructure", "count": 10, "amount_lost_usd": 6390954150.0}],
    "breakdown_by_classification": [{"name": "Access Control", "count": 20, "amount_lost_usd": 120000000.0}],
    "breakdown_by_chain": [{"name": "Ethereum", "count": 41, "amount_lost_usd": 6452678222.99}],
    "breakdown_by_target_type": [{"name": "DeFi Protocol", "count": 110, "amount_lost_usd": 300000000.0}],
    "returned": 25,
    "hacks": [_HACK_EX],
    "summary": "142 hacks/exploits in the last 90 days with $6.71B lost; largest: Binance CEX (2026-10-29, $6.36B); last 7 days: 18 incidents, $32.39M.",
}
_PROP_EX = {
    "dao": "Aave", "space": "aavedao.eth", "space_name": "Aave DAO",
    "id": "0x246c963a8ae8d0a53703e4c8416a700f763c924411e14c2b44d5ff5c54bbe255",
    "title": "[ARFC] Onboard USAT to the Aave App and Update Stable Vault Allocation", "state": "active", "type": "basic",
    "start": "2026-12-23T...", "end": "2026-12-26T...", "time_remaining": "2d 13h", "time_remaining_hours": 61.5,
    "votes": 14, "quorum": 0.0, "quorum_reached": None, "scores_total": 12302.93,
    "results": [{"choice": "For", "score": 482.7, "share_pct": 3.92}, {"choice": "Against", "score": 11820.23, "share_pct": 96.08},
                {"choice": "Abstain", "score": 0.0, "share_pct": 0.0}],
    "leading_choice": "Against",
    "link": "https://snapshot.box/#/s:aavedao.eth/proposal/0x246c963a8ae8d0a53703e4c8416a700f763c924411e14c2b44d5ff5c54bbe255",
}
_VOTES_EXAMPLE = {
    "source": "https://hub.snapshot.org/graphql",
    "filters": {"space": None, "dao": None, "state": "active", "limit": 25},
    "spaces": {"aavedao.eth": {"dao": "Aave", "space_name": "Aave DAO", "followers": 157648, "proposals_total": 1006,
                               "active": 1, "pending": 0, "recent_closed_loaded": 59, "space_found": True}},
    "counts": {"active": 1, "pending": 0, "recent_closed_loaded": 359},
    "returned": 1,
    "proposals": [_PROP_EX],
    "recent_closed_fallback": [{"dao": "Lido", "space": "lido-snapshot.eth", "title": "GOOSE-4: Lido DAO Goals for 2027",
                                "state": "closed", "ended_ago": "2d 10h", "votes": 55, "leading_choice": "For"}],
    "summary": "1 active Snapshot proposal(s) across Aave, Arbitrum, Uniswap, Lido, ENS, Optimism; next to close: ... Showing 9 most recently closed proposal(s) for context.",
}
_BRIEF_EXAMPLE = {
    "protocol": None, "scope": "market_wide", "label": "DeFi market-wide", "matched_dao": None,
    "risk": {"risk_score": 78.0, "level": "high",
             "factors": ["Market-wide: 142 incidents / $6.71B lost in 90d; 435 / $8.96B in 365d",
                         "1 active governance proposal(s) - watch for parameter/risk changes"]},
    "hack_exposure": {"match_rule": "all recorded hacks (market-wide)", "incidents_all_time": 1438,
                      "amount_lost_all_time_usd": 27770445377.11, "incidents_365d": 435, "incidents_90d": 142},
    "market_context": {"defi_incidents_90d": 142, "defi_amount_lost_90d_usd": 6710580545.06},
    "governance": {"active_count": 1, "pending_count": 0, "closed_last_30d": 15, "active_proposals": [_PROP_EX]},
    "agent_brief": "DeFi market-wide risk brief: heuristic risk score 78.0/100 (high). DefiLlama: 1438 matched incident(s) all-time ($27.77B), 435 in 365d, 142 in 90d. Snapshot governance: 1 active, 0 pending, 15 closed in last 30d.",
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/recent-hacks": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need recent DeFi hacks and exploits from DefiLlama: incident list with date, protocol, USD lost, "
            "chains, classification, technique, target type, bridge-hack and returned-funds flags and description; window "
            "totals (incidents, total lost, returned, median loss, bridge hacks, last 7 days, largest incident) and "
            "breakdowns by technique, classification, chain and target type. Optional days (default 90), chain, technique, "
            "limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _HACKS_SCHEMA},
        "output_example": _HACKS_EXAMPLE,
        "tags": ["defi", "security", "hacks", "exploits", "defillama", "risk"],
    },
    "/v1/active-dao-votes": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live DAO governance votes from Snapshot across Aave, Arbitrum, Uniswap, Lido, ENS and "
            "Optimism: active proposals with title, space, start/end timestamps, time remaining, choices with scores and "
            "shares, quorum, voter count, leading choice, body excerpt and link; per-space counts, and recent closed "
            "proposals for context when few are active. Optional space/dao filter, state (active, pending, closed, all), "
            "limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _VOTES_SCHEMA},
        "output_example": _VOTES_EXAMPLE,
        "tags": ["dao", "governance", "snapshot", "proposals", "votes", "defi"],
    },
    "/v1/protocol-risk-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a protocol risk brief combining DefiLlama historical hack exposure (all-time / 365d / 90d "
            "incidents and losses, last and largest incident, techniques, recent incidents) with live Snapshot governance "
            "(active, pending and recently closed proposals), market-wide context, a transparent heuristic 0-100 risk "
            "score with factors, and a structured agent brief. Optional protocol (e.g. aave, uniswap, arbitrum, curve); "
            "omitted = market-wide DeFi security and governance brief. No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["defi", "security", "risk-brief", "governance", "protocol-risk", "due-diligence"],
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


@app.get("/v1/recent-hacks")
async def v1_recent_hacks(
    days: int = Query(90, ge=1, le=3650, description="Lookback window in days"),
    chain: str | None = Query(None, description="Optional chain filter, e.g. Ethereum, Base"),
    technique: str | None = Query(None, description="Optional substring on technique/classification, e.g. oracle"),
    limit: int = Query(25, ge=1, le=200, description="Max incidents listed (1-200)"),
) -> JSONResponse:
    return await _guard(recent_hacks(days, chain, technique, limit))


@app.get("/v1/active-dao-votes")
async def v1_active_dao_votes(
    space: str | None = Query(None, description="Optional Snapshot space id, e.g. aavedao.eth"),
    dao: str | None = Query(None, description="Optional DAO: aave, arbitrum, uniswap, lido, ens, optimism"),
    state: str = Query("active", description="active (default), pending, closed, all"),
    limit: int = Query(25, ge=1, le=100, description="Max proposals (1-100)"),
) -> JSONResponse:
    return await _guard(active_dao_votes(space, dao, state, limit))


@app.get("/v1/protocol-risk-brief")
async def v1_protocol_risk_brief(
    protocol: str | None = Query(None, description="Optional protocol/DAO/chain; omitted = market-wide brief"),
) -> JSONResponse:
    return await _guard(protocol_risk_brief(protocol))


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
            "GET /v1/recent-hacks": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/active-dao-votes": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/protocol-risk-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
