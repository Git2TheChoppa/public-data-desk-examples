"""Bitcoin On-Chain Mempool, Fee & Hashrate Intel - x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from network import btc_network_brief, difficulty_hashrate, mempool_fees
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
DEFAULT_PUBLIC_BASE_URL = "https://btc-mempool-network-intel.onrender.com"
PORT = int(os.getenv("PORT", "8421"))

SERVICE_NAME = "Bitcoin On-Chain Mempool, Fee & Hashrate Intel"
SERVICE_DESCRIPTION = (
    "x402-paid Bitcoin on-chain network intelligence for agents, from free public APIs: mempool.space recommended fees, mempool "
    "backlog, difficulty adjustment and 30-day hashrate (blockstream.info fallback), plus BTC/USD from Coinbase (CoinPaprika "
    "fallback). Returns live fastest/half-hour/hour/economy/minimum sat/vB fees with USD cost of a standard 140-vB native SegWit "
    "transaction and mempool backlog, difficulty retarget progress and hashrate trend, and a structured Bitcoin network brief "
    "classifying the fee congestion regime (low, normal, elevated, congested, extreme) and miner pressure outlook (easing, neutral, "
    "tightening) with a recommended broadcast strategy. No query parameters required. Pay per call in USDC on Base."
)

DATA_SOURCES = [
    "mempool.space: https://mempool.space/api/v1/fees/recommended, /api/mempool, /api/v1/difficulty-adjustment, /api/v1/mining/hashrate/1m, /api/blocks/tip/height",
    "blockstream.info (fallback): https://blockstream.info/api/fee-estimates, /api/mempool, /api/blocks/tip/height",
    "Coinbase: https://api.coinbase.com/v2/prices/BTC-USD/spot (BTC/USD)",
    "CoinPaprika: https://api.coinpaprika.com/v1/tickers/btc-bitcoin (BTC/USD fallback)",
]

_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_MF_EXAMPLE: dict = {'as_of': '2026-12-24T04:30:18+00:00',
 'sources_ok': ['difficulty',
                'fees_blockstream',
                'fees_mempool',
                'hashrate',
                'mempool_blockstream',
                'mempool_mempool',
                'price_coinbase',
                'price_coinpaprika',
                'tip_blockstream',
                'tip_mempool'],
 'upstream_errors': [],
 'stale_cache': False,
 'fees_sat_vb': {'fastestFee': 1.0, 'halfHourFee': 1.0, 'hourFee': 1.0, 'economyFee': 1.0, 'minimumFee': 1.0},
 'fees_source': 'mempool.space',
 'fee_tiers_standard_segwit': {'fastest': {'sat_vb': 1.0,
                                           'target': '~next block',
                                           'tx_fee_sats_140vb': 140,
                                           'tx_fee_btc_140vb': 1.4e-06,
                                           'tx_fee_usd_140vb': 0.0661},
                               'half_hour': {'sat_vb': 1.0,
                                             'target': '~3 blocks / 30 min',
                                             'tx_fee_sats_140vb': 140,
                                             'tx_fee_btc_140vb': 1.4e-06,
                                             'tx_fee_usd_140vb': 0.0661},
                               'hour': {'sat_vb': 1.0,
                                        'target': '~6 blocks / 1 hour',
                                        'tx_fee_sats_140vb': 140,
                                        'tx_fee_btc_140vb': 1.4e-06,
                                        'tx_fee_usd_140vb': 0.0661},
                               'economy': {'sat_vb': 1.0,
                                           'target': 'low priority',
                                           'tx_fee_sats_140vb': 140,
                                           'tx_fee_btc_140vb': 1.4e-06,
                                           'tx_fee_usd_140vb': 0.0661},
                               'minimum': {'sat_vb': 1.0,
                                           'target': 'relay minimum',
                                           'tx_fee_sats_140vb': 140,
                                           'tx_fee_btc_140vb': 1.4e-06,
                                           'tx_fee_usd_140vb': 0.0661}},
 'standard_tx': {'type': 'native SegWit P2WPKH, 1 input / 2 outputs', 'vsize_vb': 140},
 'btc_price': {'btc_usd': 47196.33, 'source': 'coinbase'},
 'mempool': {'tx_count': 83857,
             'vsize_vb': 38173865,
             'vsize_vmb': 38.17,
             'total_fee_btc': 0.0536864,
             'total_fee_usd': 2533.8,
             'estimated_blocks_to_clear': 38.2,
             'estimated_hours_to_clear': 6.4,
             'avg_fee_sat_vb': 0.141,
             'fee_histogram_top': [{'sat_vb': 3.02, 'vsize_vb': 50115},
                                   {'sat_vb': 1.81, 'vsize_vb': 50012},
                                   {'sat_vb': 1.09, 'vsize_vb': 50536},
                                   {'sat_vb': 1.08, 'vsize_vb': 51743},
                                   {'sat_vb': 1.02, 'vsize_vb': 57557},
                                   {'sat_vb': 1.0, 'vsize_vb': 50423}],
             'source': 'mempool.space'},
 'fee_regime': 'low',
 'summary': 'BTC fees: fastest 1.0 sat/vB, half-hour 1.0, hour 1.0, economy 1.0, min 1.0 (mempool.space); a 140-vB '
            'SegWit tx costs 140 sats (~$0.0661) at fastest. Mempool holds 83,857 txs / 38.17 vMB (~38.2 blocks to '
            'clear), fees 0.0536864 BTC. Fee regime: low.',
 'fee_regime_definitions': {'low': 'fastest < 5 sat/vB',
                            'normal': '5-15',
                            'elevated': '15-50 (or < 15 with backlog >= 60 blocks)',
                            'congested': '50-150',
                            'extreme': '>= 150'},
 'disclaimer': 'Informational network analytics only; fee estimates are not guarantees of confirmation time.'}

_DH_EXAMPLE: dict = {'as_of': '2026-12-24T04:30:18+00:00',
 'sources_ok': ['difficulty',
                'fees_blockstream',
                'fees_mempool',
                'hashrate',
                'mempool_blockstream',
                'mempool_mempool',
                'price_coinbase',
                'price_coinpaprika',
                'tip_blockstream',
                'tip_mempool'],
 'upstream_errors': [],
 'stale_cache': False,
 'tip_height': 981390,
 'tip_source': 'mempool.space',
 'difficulty_adjustment': {'progress_pct': 80.06,
                           'estimated_retarget_change_pct': -5.63,
                           'remaining_blocks': 402,
                           'remaining_time_seconds': 255749,
                           'remaining_time_human': '2d 23h 2m',
                           'estimated_retarget_at': '2026-12-27T03:32:47+00:00',
                           'previous_retarget_pct': -7.18,
                           'next_retarget_height': 981792,
                           'avg_block_time_seconds': 636.2,
                           'expected_blocks_so_far': 1711.4,
                           'source': 'mempool.space'},
 'hashrate_30d': {'current_hashrate_eh_s': 856.69,
                  'avg_7d_eh_s': 843.4,
                  'avg_30d_eh_s': 943.07,
                  'change_30d_pct': -15.86,
                  'current_vs_30d_avg_pct': -9.16,
                  'current_difficulty': 134676186573113.9,
                  'current_difficulty_t': 134.68,
                  'days_in_window': 30,
                  'difficulty_adjustments_in_window': [{'height': 977760,
                                                        'at': '2026-11-27T05:17:20+00:00',
                                                        'difficulty_t': 145.09,
                                                        'adjustment_pct': 7.61},
                                                       {'height': 979776,
                                                        'at': '2026-12-12T07:16:40+00:00',
                                                        'difficulty_t': 134.68,
                                                        'adjustment_pct': -7.18}],
                  'daily_avg_eh_s_last_7d': [848.6, 789.0, 893.3, 907.2, 790.0, 890.5, 785.2],
                  'source': 'mempool.space'},
 'miner_outlook': 'easing',
 'miner_outlook_basis': 'estimated retarget -5.63%, 30d hashrate -15.86%',
 'summary': 'Tip height 981390. Difficulty epoch 80.06% complete; 402 blocks (~2d 23h 2m) to retarget, estimated '
            'change -5.63%; previous retarget -7.18%. Hashrate 856.69 EH/s (7d avg 843.4, 30d avg 943.07, 30d change '
            '-15.86%), difficulty 134.68T. Miner outlook: easing.',
 'miner_outlook_definitions': {'easing': 'difficulty expected to fall (est. retarget <= -2%) and/or hashrate trending '
                                         'down: miner margin pressure',
                               'tightening': 'difficulty expected to rise (est. retarget >= +2%) and/or hashrate '
                                             'trending up',
                               'neutral': 'otherwise'},
 'disclaimer': 'Informational network analytics only; retarget estimates change as blocks are found.'}

_BR_EXAMPLE: dict = {'as_of': '2026-12-24T04:30:18+00:00',
 'sources_ok': ['difficulty',
                'fees_blockstream',
                'fees_mempool',
                'hashrate',
                'mempool_blockstream',
                'mempool_mempool',
                'price_coinbase',
                'price_coinpaprika',
                'tip_blockstream',
                'tip_mempool'],
 'upstream_errors': [],
 'stale_cache': False,
 'fee_regime': 'low',
 'miner_pressure': 'easing',
 'miner_pressure_basis': 'estimated retarget -5.63%, 30d hashrate -15.86%',
 'recommended_fee_tier': 'economy',
 'recommended_fee_sat_vb': 1.0,
 'broadcast_strategy': 'Fees are at/near the relay floor: use the economy fee for non-urgent transfers, batch payouts '
                       'into one transaction to save overhead, and consolidating UTXOs is cheap now.',
 'agent_brief': 'Bitcoin fees are low: fastest 1.0 sat/vB, hour 1.0, economy 1.0 (140-vB SegWit tx ~$0.0661). Mempool '
                'backlog is 83,857 txs / 38.17 vMB, about 38.2 blocks (~6.4h) to clear. Difficulty is 80.06% through '
                'the epoch with an estimated retarget of -5.63% in 402 blocks. Hashrate is 856.69 EH/s (-15.86% over '
                '30d). Miner pressure outlook: easing (estimated retarget -5.63%, 30d hashrate -15.86%). Broadcast '
                'strategy: Fees are at/near the relay floor: use the economy fee for non-urgent transfers, batch '
                'payouts into one transaction to save overhead, and consolidating UTXOs is cheap now.',
 'fees': {'fees_sat_vb': {'fastestFee': 1.0, 'halfHourFee': 1.0, 'hourFee': 1.0, 'economyFee': 1.0, 'minimumFee': 1.0},
          'source': 'mempool.space',
          'fee_tiers_standard_segwit': {'fastest': {'sat_vb': 1.0,
                                                    'target': '~next block',
                                                    'tx_fee_sats_140vb': 140,
                                                    'tx_fee_btc_140vb': 1.4e-06,
                                                    'tx_fee_usd_140vb': 0.0661},
                                        'half_hour': {'sat_vb': 1.0,
                                                      'target': '~3 blocks / 30 min',
                                                      'tx_fee_sats_140vb': 140,
                                                      'tx_fee_btc_140vb': 1.4e-06,
                                                      'tx_fee_usd_140vb': 0.0661},
                                        'hour': {'sat_vb': 1.0,
                                                 'target': '~6 blocks / 1 hour',
                                                 'tx_fee_sats_140vb': 140,
                                                 'tx_fee_btc_140vb': 1.4e-06,
                                                 'tx_fee_usd_140vb': 0.0661},
                                        'economy': {'sat_vb': 1.0,
                                                    'target': 'low priority',
                                                    'tx_fee_sats_140vb': 140,
                                                    'tx_fee_btc_140vb': 1.4e-06,
                                                    'tx_fee_usd_140vb': 0.0661},
                                        'minimum': {'sat_vb': 1.0,
                                                    'target': 'relay minimum',
                                                    'tx_fee_sats_140vb': 140,
                                                    'tx_fee_btc_140vb': 1.4e-06,
                                                    'tx_fee_usd_140vb': 0.0661}},
          'btc_price': {'btc_usd': 47196.33, 'source': 'coinbase'}},
 'mempool': {'tx_count': 83857,
             'vsize_vb': 38173865,
             'vsize_vmb': 38.17,
             'total_fee_btc': 0.0536864,
             'total_fee_usd': 2533.8,
             'estimated_blocks_to_clear': 38.2,
             'estimated_hours_to_clear': 6.4,
             'avg_fee_sat_vb': 0.141,
             'fee_histogram_top': [{'sat_vb': 3.02, 'vsize_vb': 50115},
                                   {'sat_vb': 1.81, 'vsize_vb': 50012},
                                   {'sat_vb': 1.09, 'vsize_vb': 50536},
                                   {'sat_vb': 1.08, 'vsize_vb': 51743},
                                   {'sat_vb': 1.02, 'vsize_vb': 57557},
                                   {'sat_vb': 1.0, 'vsize_vb': 50423}],
             'source': 'mempool.space'},
 'difficulty_adjustment': {'progress_pct': 80.06,
                           'estimated_retarget_change_pct': -5.63,
                           'remaining_blocks': 402,
                           'remaining_time_seconds': 255749,
                           'remaining_time_human': '2d 23h 2m',
                           'estimated_retarget_at': '2026-12-27T03:32:47+00:00',
                           'previous_retarget_pct': -7.18,
                           'next_retarget_height': 981792,
                           'avg_block_time_seconds': 636.2,
                           'expected_blocks_so_far': 1711.4,
                           'source': 'mempool.space'},
 'hashrate_30d': {'current_hashrate_eh_s': 856.69,
                  'avg_7d_eh_s': 843.4,
                  'avg_30d_eh_s': 943.07,
                  'change_30d_pct': -15.86,
                  'current_vs_30d_avg_pct': -9.16,
                  'current_difficulty': 134676186573113.9,
                  'current_difficulty_t': 134.68,
                  'days_in_window': 30,
                  'difficulty_adjustments_in_window': [{'height': 977760,
                                                        'at': '2026-11-27T05:17:20+00:00',
                                                        'difficulty_t': 145.09,
                                                        'adjustment_pct': 7.61},
                                                       {'height': 979776,
                                                        'at': '2026-12-12T07:16:40+00:00',
                                                        'difficulty_t': 134.68,
                                                        'adjustment_pct': -7.18}],
                  'daily_avg_eh_s_last_7d': [848.6, 789.0, 893.3, 907.2, 790.0, 890.5, 785.2],
                  'source': 'mempool.space'},
 'tip_height': 981390,
 'fee_regime_definitions': {'low': 'fastest < 5 sat/vB',
                            'normal': '5-15',
                            'elevated': '15-50 (or < 15 with backlog >= 60 blocks)',
                            'congested': '50-150',
                            'extreme': '>= 150'},
 'miner_pressure_definitions': {'easing': 'difficulty expected to fall (est. retarget <= -2%) and/or hashrate trending '
                                          'down: miner margin pressure',
                                'tightening': 'difficulty expected to rise (est. retarget >= +2%) and/or hashrate '
                                              'trending up',
                                'neutral': 'otherwise'},
 'disclaimer': 'Informational network analytics only; not financial advice and not a confirmation-time guarantee.'}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/mempool-fees": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live Bitcoin fees and mempool state: fastest, half-hour, hour, economy and minimum sat/vB fee rates, "
            "estimated sats/BTC/USD cost of a standard 140-vB native SegWit transaction at each tier (live BTC/USD), mempool tx count, "
            "total vSize (vB and vMB), total fees (BTC and USD), fee histogram and estimated blocks to clear, plus a fee regime label. "
            "sources_ok / upstream_errors report fallbacks. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _MF_EXAMPLE,
        "tags": ["bitcoin", "mempool", "fees", "sat-vb", "onchain"],
    },
    "/v1/difficulty-hashrate": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Bitcoin difficulty and hashrate: current tip height, difficulty adjustment progress %, estimated "
            "retarget % change, remaining blocks and time, estimated retarget timestamp (UTC), previous retarget %, and the 30-day "
            "network hashrate trend (current, 7d and 30d average EH/s, 30d % change, current difficulty) with a miner outlook "
            "(easing / neutral / tightening). No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _DH_EXAMPLE,
        "tags": ["bitcoin", "difficulty", "hashrate", "mining", "retarget"],
    },
    "/v1/btc-network-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Bitcoin network call: structured agent brief combining mempool congestion and fees with difficulty "
            "retarget and hashrate trend, classifying the fee regime (low, normal, elevated, congested, extreme) and miner pressure "
            "outlook (easing, neutral, tightening), with a recommended fee tier and broadcast strategy (batch/wait vs pay fastest) "
            "and a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _BR_EXAMPLE,
        "tags": ["bitcoin", "mempool", "fees", "brief", "agent"],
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
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/mempool-fees")
async def v1_mempool_fees() -> JSONResponse:
    return await _guard(mempool_fees())


@app.get("/v1/difficulty-hashrate")
async def v1_difficulty_hashrate() -> JSONResponse:
    return await _guard(difficulty_hashrate())


@app.get("/v1/btc-network-brief")
async def v1_btc_network_brief() -> JSONResponse:
    return await _guard(btc_network_brief())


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
        "data_sources": DATA_SOURCES,
        "endpoints": {
            "GET /health": "free",
            "GET /.well-known/x402": "free discovery catalog",
            "GET /openapi.json": "free OpenAPI",
            "GET /v1/mempool-fees": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/difficulty-hashrate": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/btc-network-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }
