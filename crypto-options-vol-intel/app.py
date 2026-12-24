"""Crypto Options Volatility & Futures Basis Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import futures_basis, iv_surface, options_flow_summary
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
PORT = int(os.getenv("PORT", "8410"))

SERVICE_NAME = "Crypto Options Volatility & Futures Basis Intel"
SERVICE_DESCRIPTION = (
    "x402-paid live crypto options and futures intelligence for agents, from Deribit's public API (BTC and ETH): "
    "DVOL implied-volatility index, spot index price, ATM IV term structure across expiries and 25-delta / 10% OTM "
    "put-vs-call IV skew; dated futures and perpetual basis with exact days-to-expiry, raw and annualized basis, open "
    "interest and contango/backwardation curve shape; and options positioning with call vs put open interest and 24h "
    "volume, put/call ratios, top OI strikes and max pain. Pay per call in USDC on Base."
)

_CUR_SCHEMA = {"currency": {"type": "string", "enum": ["BTC", "ETH"], "default": "BTC", "description": "Deribit currency: BTC or ETH"}}

_IV_EXAMPLE = {
    "currency": "BTC", "index_price": 47112.81,
    "dvol": {"dvol": 63.9, "change_24h_points": -0.4, "high_24h": 64.5, "low_24h": 63.2},
    "iv_term_structure": {"shape": "contango (upward-sloping)", "front_expiry": {"expiry": "24DEC26", "atm_iv": 41.2},
                          "approx_30d_expiry": {"expiry": "29JAN27", "atm_iv": 52.0}, "back_expiry": {"expiry": "24SEP27", "atm_iv": 58.1}},
    "expiries": [{"expiry": "29JAN27", "days_to_expiry": 36.2, "forward_price": 47210.0, "atm_strike": 47000, "atm_iv": 52.0,
                  "call_25d_iv": 51.1, "put_25d_iv": 54.3, "skew_25d_put_minus_call": 3.2,
                  "otm_skew_10pct_put_minus_call": 4.1, "open_interest": {"calls": 12000.0, "puts": 9000.0, "put_call_ratio": 0.75}}],
}
_BASIS_EXAMPLE = {
    "currency": "BTC", "index_price": 47112.81,
    "perpetual": {"instrument": "BTC-PERPETUAL", "mark_price": 47121.45, "basis_pct": 0.018, "funding_8h": 0.0000123,
                  "funding_annualized_pct": 1.35, "open_interest_usd": 689112740},
    "dated_futures": [{"instrument": "BTC-26MAR27", "days_to_expiry": 92.25, "mark_price": 47464.72, "basis_pct": 0.7469,
                       "annualized_basis_apr_pct": 2.955, "open_interest_usd": 260578480}],
    "front_month": {"instrument": "BTC-25DEC26", "basis_pct": 0.016, "annualized_basis_apr_pct": 4.5},
    "curve": {"shape": "contango", "front_annualized_basis_apr_pct": 4.5, "back_annualized_basis_apr_pct": 3.6, "slope": "flattening/inverting"},
}
_FLOW_EXAMPLE = {
    "currency": "BTC", "index_price": 47112.81, "dvol": {"dvol": 63.9},
    "totals": {"call_open_interest": 250000.0, "put_open_interest": 160000.0, "put_call_oi_ratio": 0.64,
               "call_volume_24h": 15000.0, "put_volume_24h": 9000.0, "put_call_volume_ratio": 0.6, "positioning": "balanced"},
    "by_expiry": [{"expiry": "26MAR27", "call_open_interest": 60000.0, "put_open_interest": 40000.0, "max_pain_strike": 50000}],
    "top_oi_strikes_all_expiries": [{"strike": 100000, "call_open_interest": 20000.0, "put_open_interest": 5000.0, "total_open_interest": 25000.0}],
    "largest_oi_expiry_max_pain": {"expiry": "26MAR27", "max_pain_strike": 50000},
    "front_month_futures_basis": {"instrument": "BTC-25DEC26", "basis_pct": 0.016, "annualized_basis_apr_pct": 4.5},
    "combined_btc_eth": {"btc_eth_total_open_interest_usd": 30000000000, "btc_share_of_oi_usd_pct": 80.0},
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/iv-surface": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live crypto implied volatility: Deribit DVOL index with 24h/7d change and range, spot index "
            "price, ATM IV term structure across every listed expiry, 25-delta call/put IV and put-minus-call skew, 25-delta "
            "butterfly, 10% OTM put-vs-call skew, and per-expiry call/put open interest. Optional query: currency=BTC|ETH"
        ),
        "input": {"currency": "BTC"},
        "schema": {"properties": _CUR_SCHEMA},
        "output_example": _IV_EXAMPLE,
        "tags": ["crypto", "options", "implied-volatility", "dvol", "skew", "deribit"],
    },
    "/v1/futures-basis": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need the live crypto futures basis curve: Deribit dated futures with exact days-to-expiry, mark "
            "price, raw basis % vs index, annualized basis APR %, open interest USD and 24h volume; perpetual mark, basis "
            "and funding (8h and annualized); front-month basis, calendar spreads and contango/backwardation curve shape. "
            "Optional query: currency=BTC|ETH"
        ),
        "input": {"currency": "BTC"},
        "schema": {"properties": _CUR_SCHEMA},
        "output_example": _BASIS_EXAMPLE,
        "tags": ["crypto", "futures", "basis", "contango", "funding", "deribit"],
    },
    "/v1/options-flow-summary": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need crypto options positioning: total call vs put open interest and 24h volume, put/call OI and "
            "volume ratios, per-expiry breakdown with max pain, top OI strikes (gamma magnets), DVOL, IV term-structure "
            "shape, front-month futures basis, plus a combined BTC+ETH view and per-currency comparison. "
            "Optional query: currency=BTC|ETH"
        ),
        "input": {"currency": "BTC"},
        "schema": {"properties": _CUR_SCHEMA},
        "output_example": _FLOW_EXAMPLE,
        "tags": ["crypto", "options", "open-interest", "put-call-ratio", "max-pain", "deribit"],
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


async def _currency_run(fn, currency: str):
    try:
        return JSONResponse(await fn(currency))
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/iv-surface")
async def v1_iv_surface(
    currency: str = Query("BTC", description="BTC or ETH"),
) -> JSONResponse:
    return await _currency_run(iv_surface, currency)


@app.get("/v1/futures-basis")
async def v1_futures_basis(
    currency: str = Query("BTC", description="BTC or ETH"),
) -> JSONResponse:
    return await _currency_run(futures_basis, currency)


@app.get("/v1/options-flow-summary")
async def v1_options_flow_summary(
    currency: str = Query("BTC", description="BTC or ETH"),
) -> JSONResponse:
    return await _currency_run(options_flow_summary, currency)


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
            "GET /v1/iv-surface?currency=BTC": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/futures-basis?currency=BTC": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/options-flow-summary?currency=BTC": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
