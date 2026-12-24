"""ClearCA Base Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from intel import gas_and_pools, normalize_address, token_check, wallet_profile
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
PORT = int(os.getenv("PORT", "8405"))
HERE = Path(__file__).resolve().parent

SERVICE_NAME = "ClearCA Base Intel"
SERVICE_DESCRIPTION = (
    "x402-paid live Base (eip155:8453) on-chain intelligence for agents: token safety check, "
    "wallet profile, and gas/pool snapshot. Pay per call in USDC on Base."
)

PRODUCTS = {
    "/v1/token-check": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need to vet a Base token before trading or accepting it: live bytecode, ERC-20 "
            "metadata, owner/proxy, Sourcify verification, DexScreener liquidity/volume/pair age, GoPlus and "
            "honeypot.is flags, and a risk level. Query: address=0x..."
        ),
        "input": {"address": USDC_BASE},
        "schema": {
            "properties": {"address": {"type": "string", "pattern": "^0x[0-9a-fA-F]{40}$", "description": "Base token contract address"}},
            "required": ["address"],
        },
        "output_example": {
            "chain": "base", "address": USDC_BASE.lower(), "is_contract": True,
            "token": {"name": "USD Coin", "symbol": "USDC", "decimals": 6},
            "verification": {"verified": True, "match": "exact_match"},
            "market": {"pair_count": 30, "total_liquidity_usd": 12345678.9},
            "risk": {"level": "low", "score": 0, "flags": []},
        },
        "tags": ["base", "token", "risk", "honeypot"],
    },
    "/v1/wallet-profile": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need a quick live profile of a Base address: ETH, USDC and WETH balances, "
            "transaction count, contract vs EOA (incl. EIP-7702 delegation), and Basename/ENS if any. Query: address=0x..."
        ),
        "input": {"address": USDC_BASE},
        "schema": {
            "properties": {"address": {"type": "string", "pattern": "^0x[0-9a-fA-F]{40}$", "description": "Base address"}},
            "required": ["address"],
        },
        "output_example": {
            "chain": "base", "address": "0x...", "account_type": "eoa", "tx_count_nonce": 12,
            "balances": {"ETH": {"formatted": 0.01}, "USDC": {"formatted": 5.0}, "WETH": {"formatted": 0.0}},
            "name": None,
        },
        "tags": ["base", "wallet", "balances"],
    },
    "/v1/gas-and-pools": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need current Base network conditions: latest block, gas price, base and priority "
            "fees, top Base WETH/stable DEX pools with WETH/USD prices, liquidity and cross-pool spread."
        ),
        "input": {},
        "schema": {"properties": {}},
        "output_example": {
            "chain": "base", "block_number": 40000000,
            "gas": {"gas_price_gwei": 0.005, "base_fee_gwei": 0.004},
            "weth_stable_pools": [{"dex": "aerodrome", "weth_price_usd": 3000.0}],
            "weth_usd_spread": {"spread_bps": 3.1},
        },
        "tags": ["base", "gas", "dex", "prices"],
    },
}


def public_base(request: Request | None = None) -> str:
    env = os.getenv("PUBLIC_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL")
    if env:
        return env.rstrip("/")
    f = HERE / "PUBLIC_URL.txt"
    if f.exists():
        v = f.read_text().strip()
        if v.startswith("http"):
            return v.rstrip("/")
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


def _addr_or_400(address: str) -> str:
    a = normalize_address(address)
    if not a:
        raise HTTPException(status_code=400, detail="Invalid address; expected 0x + 40 hex chars")
    return a


@app.get("/v1/token-check")
async def v1_token_check(address: str = Query(..., description="Base token contract address 0x...")) -> JSONResponse:
    a = _addr_or_400(address)
    try:
        return JSONResponse(await token_check(a))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/wallet-profile")
async def v1_wallet_profile(address: str = Query(..., description="Base address 0x...")) -> JSONResponse:
    a = _addr_or_400(address)
    try:
        return JSONResponse(await wallet_profile(a))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/gas-and-pools")
async def v1_gas_and_pools() -> JSONResponse:
    try:
        return JSONResponse(await gas_and_pools())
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
            **{f"GET {path}" + ("?address=0x..." if p["input"] else ""): f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic)" for path, p in PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
