"""Macro Treasury Yields & Crypto Regime Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from scanner import crypto_spot_breadth, macro_regime_snapshot, treasury_yield_curve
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
DEFAULT_PUBLIC_BASE_URL = "https://macro-crypto-regime-intel.onrender.com"
PORT = int(os.getenv("PORT", "8412"))

SERVICE_NAME = "Macro Treasury Yields & Crypto Regime Intel"
SERVICE_DESCRIPTION = (
    "x402-paid macro and crypto regime intelligence for agents, from US Treasury and public crypto exchange APIs: "
    "the live US Treasury daily par yield curve (1M-30Y) with 1d/1w/1m/1y changes in bp, 10Y-2Y and 10Y-3M slopes, "
    "inversion and curve shape, TIPS real yields and breakeven inflation, Fiscal Data average interest rates on bills, "
    "notes, bonds, TIPS and FRNs with MoM/YoY changes, and total public debt; live crypto spot breadth across 19 majors "
    "(BTC, ETH, SOL, XRP, DOGE, LINK, AAVE, SUI, AVAX, ...) from Coinbase, Kraken and Hyperliquid with 24h returns, "
    "advance/decline, median return, dispersion, BTC vs alts leadership, volume leaders and Hyperliquid funding/OI; and "
    "a unified macro-crypto regime snapshot (risk-on / neutral / risk-off) with yield-pressure and breadth scores, key "
    "drivers and an agent summary. No query parameters required. Pay per call in USDC on Base."
)

_NO_INPUT_SCHEMA: dict[str, Any] = {}

_TYC_EXAMPLE = {
    "record_date": "2026-12-23",
    "par_yield_curve_pct": {
        "3m": {"yield_pct": 4.46, "change_bp": {"1d": 1.0, "1w": 6.0, "1m": 7.0, "1y": 80.0}},
        "2y": {"yield_pct": 4.86, "change_bp": {"1d": 1.0, "1w": 15.0, "1m": 23.0, "1y": 130.0}},
        "10y": {"yield_pct": 5.03, "change_bp": {"1d": 1.0, "1w": 13.0, "1m": 11.0, "1y": 85.0}},
        "30y": {"yield_pct": 5.42, "change_bp": {"1d": 1.0, "1w": 12.0, "1m": 13.0, "1y": 60.0}},
    },
    "slopes_bp": {"10y_minus_2y": 17.0, "10y_minus_3m": 57.0, "30y_minus_5y": 55.0, "butterfly_2s5s10s": -15.0},
    "inversion": {"10y_2y_inverted": False, "10y_3m_inverted": False, "curve_shape": "flat"},
    "ten_year": {"yield_pct": 5.03, "percentile_in_trailing_year": 88.1, "trailing_year_low": 3.97, "trailing_year_high": 5.31},
    "real_yields_tips": {"record_date": "2026-12-23", "tips_real_yields": {"10y": {"real_yield_pct": 2.86, "change_bp_1m": 8.0}},
                         "breakeven_inflation_pct": {"10y": 2.17}},
    "fiscal_data_average_rates": {"record_date": "2026-11-30", "average_interest_rates_on_treasury_securities": {
        "bills": {"avg_rate_pct": 4.101, "change_bp_mom": 8.7, "change_bp_yoy": 11.8},
        "notes": {"avg_rate_pct": 3.451, "change_bp_mom": 5.2, "change_bp_yoy": 31.8},
        "bonds": {"avg_rate_pct": 3.495, "change_bp_mom": 1.2, "change_bp_yoy": 14.9},
        "tips": {"avg_rate_pct": 1.243, "change_bp_mom": 1.6, "change_bp_yoy": 27.1},
        "frn": {"avg_rate_pct": 4.293, "change_bp_mom": 12.3, "change_bp_yoy": 32.8}}},
    "total_public_debt": {"record_date": "2026-12-22", "total_public_debt_usd": 40865066749677.99},
    "yield_pressure": {"yield_pressure_score": 83.2, "level": "high"},
    "summary": "US Treasury par curve 2026-12-23: 3M 4.46%, 2Y 4.86%, 10Y 5.03%, 30Y 5.42%; 10Y-2Y 17.0 bp, 10Y-3M 57.0 bp (flat). Yield pressure 83.2/100 (high).",
}
_CSB_EXAMPLE = {
    "breadth": {
        "assets_covered": 19, "advancing": 18, "declining": 1, "advancing_pct": 94.7, "advance_decline_ratio": 18.0,
        "mean_return_pct_24h": 1.317, "median_return_pct_24h": 1.11, "dispersion_stdev_pct": 1.143,
        "btc_vs_alts": {"btc_return_pct_24h": -0.508, "alt_median_return_pct_24h": 1.16, "alts_outperforming_btc": 18, "leadership": "alts_leading"},
        "top_gainers": [{"symbol": "UNI", "change_pct_24h": 4.022}],
        "spot_volume_leaders": [{"symbol": "BTC", "spot_volume_24h_usd": 179357469.11}],
        "breadth_score": 81.3, "breadth_label": "strong_advance",
    },
    "assets": [{"symbol": "BTC", "price_usd": 47161.9, "change_pct_24h": -0.508, "change_source": "coinbase_24h",
                "spot_volume_24h_usd": 179357469.11,
                "hyperliquid_perp": {"funding_annualized_pct": 10.95, "open_interest_usd": 2307755799.94}}],
    "hyperliquid_posture": {"median_major_funding_annualized_pct": 10.95, "positioning_posture": "neutral",
                            "share_of_all_perps_positive_funding_pct": 82.5},
    "summary": "18/19 majors advancing over 24h (94.7%), median 1.11%, BTC -0.508% vs alt median 1.16% (alts_leading); breadth score 81.3/100 (strong_advance).",
}
_MRS_EXAMPLE = {
    "regime": {"classification": "neutral", "regime_score": 58.0, "confidence": "low",
               "component_scores": {"crypto_breadth": 81.3, "rates_support": 16.8, "perp_positioning": 61.6}},
    "key_drivers": ["Crypto breadth 81.3/100: 18/19 majors up, median 24h 1.11%",
                    "Yield pressure 83.2/100 (high): 10Y yield 5.03% is at the 88.1th percentile of its trailing year"],
    "treasury": {"record_date": "2026-12-23", "yields_pct": {"3m": 4.46, "2y": 4.86, "10y": 5.03, "30y": 5.42}, "curve_shape": "flat",
                 "yield_pressure": {"yield_pressure_score": 83.2, "level": "high"}},
    "crypto_breadth": {"breadth_score": 81.3, "advancing_pct": 94.7, "median_return_pct_24h": 1.11},
    "hyperliquid_posture": {"median_major_funding_annualized_pct": 10.95, "positioning_posture": "neutral"},
    "agent_summary": "Macro-crypto regime: neutral (score 58.0/100, confidence low). Crypto breadth 81.3/100: 18/19 majors up, median 24h 1.11%. Yield pressure 83.2/100 (high).",
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/treasury-yield-curve": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live US Treasury rates and yield-curve analytics: daily par yield curve (1M, 3M, 6M, 1Y, "
            "2Y, 5Y, 10Y, 20Y, 30Y) with latest record date and 1d/1w/1m/1y changes in bp, 10Y-2Y / 10Y-3M / 30Y-5Y "
            "slopes, inversion flags and curve shape, 10Y percentile vs trailing year, TIPS real yields and breakeven "
            "inflation, US Treasury Fiscal Data average interest rates on bills, notes, bonds, TIPS and FRNs with "
            "MoM/YoY changes, total public debt, and a 0-100 yield-pressure score. No query parameters"
        ),
        "input": {},
        "schema": {"properties": _NO_INPUT_SCHEMA},
        "output_example": _TYC_EXAMPLE,
        "tags": ["macro", "treasury", "yield-curve", "interest-rates", "tips", "bonds"],
    },
    "/v1/crypto-spot-breadth": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live crypto market breadth across 19 majors (BTC, ETH, SOL, XRP, DOGE, LINK, AAVE, SUI, "
            "AVAX, BNB, ADA, LTC, DOT, HYPE, TRX, UNI, NEAR, APT, BCH) from Coinbase, Kraken and Hyperliquid: price and "
            "24h % change per asset, advancing vs declining %, advance/decline ratio, mean/median return, dispersion, "
            "BTC vs alts leadership, top gainers/losers, spot and perp volume leaders, a 0-100 breadth score, and "
            "Hyperliquid funding/open-interest posture. No query parameters"
        ),
        "input": {},
        "schema": {"properties": _NO_INPUT_SCHEMA},
        "output_example": _CSB_EXAMPLE,
        "tags": ["crypto", "breadth", "spot", "market-regime", "hyperliquid", "funding"],
    },
    "/v1/macro-regime-snapshot": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a unified macro-crypto regime read: US Treasury yields/curve and yield pressure combined "
            "with crypto spot breadth and Hyperliquid funding/OI posture into a risk-on / neutral / risk-off "
            "classification with a 0-100 regime score, confidence, component scores, key drivers and a structured agent "
            "summary. No query parameters"
        ),
        "input": {},
        "schema": {"properties": _NO_INPUT_SCHEMA},
        "output_example": _MRS_EXAMPLE,
        "tags": ["macro", "crypto", "regime", "risk-on", "risk-off", "treasury", "breadth"],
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


@app.get("/v1/treasury-yield-curve")
async def v1_treasury_yield_curve() -> JSONResponse:
    return await _guard(treasury_yield_curve())


@app.get("/v1/crypto-spot-breadth")
async def v1_crypto_spot_breadth() -> JSONResponse:
    return await _guard(crypto_spot_breadth())


@app.get("/v1/macro-regime-snapshot")
async def v1_macro_regime_snapshot() -> JSONResponse:
    return await _guard(macro_regime_snapshot())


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
            "GET /v1/treasury-yield-curve": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/crypto-spot-breadth": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/macro-regime-snapshot": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
