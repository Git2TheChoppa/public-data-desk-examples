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
from toneco import ton_ecosystem_brief, ton_tvl_protocols, ton_yields_stablecoins
from arbeco import arbitrum_ecosystem_brief, arbitrum_tvl_protocols, arbitrum_yields_stablecoins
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

# --- Milestone #26: Arbitrum Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
_ARB_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_ARB_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T06:39:33+00:00',
 'chain': 'Arbitrum',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'arbitrum_chain': {'arbitrum_tvl_usd': 1087234810.57,
                    'global_tvl_rank': 7,
                    'chains_ranked': 426,
                    'all_chains_tvl_usd': 59887064400.14,
                    'share_of_all_defi_tvl_pct': 1.815,
                    'chains_ranked_above': [{'chain': 'BSC', 'tvl_usd': 3634309056.18},
                                            {'chain': 'Hyperliquid L1', 'tvl_usd': 2324739942.48}],
                    'chains_ranked_below': [{'chain': 'Robinhood Chain', 'tvl_usd': 986387273.13},
                                            {'chain': 'Monad', 'tvl_usd': 633455635.74}],
                    'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32759705407.55},
                                    {'rank': 2, 'chain': 'Base', 'tvl_usd': 4064329825.61},
                                    {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4057726959.45}]},
 'arbitrum_defi': {'arbitrum_defi_protocols_count': 756,
                   'sum_arbitrum_defi_protocol_tvl_usd': 1800787067.69,
                   'top_protocols': [{'rank': 1,
                                      'protocol': 'Aave V3',
                                      'slug': 'aave-v3',
                                      'category': 'Lending',
                                      'parent_protocol': 'parent#aave',
                                      'arbitrum_tvl_usd': 359527137.15,
                                      'share_of_arbitrum_defi_pct': 19.96,
                                      'tvl_change_1d_pct': 0.89,
                                      'tvl_change_7d_pct': 5.88,
                                      'overlaps_underlying': False},
                                     {'rank': 2,
                                      'protocol': 'Spark Savings',
                                      'slug': 'spark-savings',
                                      'category': 'Yield',
                                      'parent_protocol': 'parent#spark',
                                      'arbitrum_tvl_usd': 325621903.77,
                                      'share_of_arbitrum_defi_pct': 18.08,
                                      'tvl_change_1d_pct': -1.71,
                                      'tvl_change_7d_pct': -0.71,
                                      'overlaps_underlying': False},
                                     {'rank': 3,
                                      'protocol': 'Morpho Blue',
                                      'slug': 'morpho-blue',
                                      'category': 'Lending',
                                      'parent_protocol': 'parent#morpho',
                                      'arbitrum_tvl_usd': 152366139.74,
                                      'share_of_arbitrum_defi_pct': 8.46,
                                      'tvl_change_1d_pct': -0.06,
                                      'tvl_change_7d_pct': 3.53,
                                      'overlaps_underlying': False}],
                   'concentration': {'hhi': 986.6,
                                     'hhi_label': 'unconcentrated',
                                     'top3_share_pct': 46.51,
                                     'leader': 'Aave V3',
                                     'leader_share_pct': 19.96,
                                     'basis': 'share of summed Arbitrum TVL across DeFi protocols (excludes CEX/Bridge '
                                              'categories)'},
                   'tvl_weighted_change_1d_pct': 0.08,
                   'tvl_weighted_change_7d_pct': 2.37,
                   'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                  'momentum proxy.',
                   'category_breakdown': [{'category': 'Lending', 'arbitrum_tvl_usd': 705420544.52, 'share_pct': 39.17},
                                          {'category': 'Yield', 'arbitrum_tvl_usd': 373654812.41, 'share_pct': 20.75},
                                          {'category': 'Derivatives',
                                           'arbitrum_tvl_usd': 228893582.56,
                                           'share_pct': 12.71}],
                   'non_defi_context': [{'protocol': 'Binance CEX',
                                         'category': 'CEX',
                                         'arbitrum_tvl_usd': 460724004.47},
                                        {'protocol': 'OKX', 'category': 'CEX', 'arbitrum_tvl_usd': 119755979.85},
                                        {'protocol': 'Bybit', 'category': 'CEX', 'arbitrum_tvl_usd': 98570719.68}]},
 'summary': 'Arbitrum chain TVL is $1.09B, rank #7 of 426 chains (1.815% of all-chain DeFi TVL). Top Arbitrum DeFi '
            'protocols: Aave V3 $359.5M, Spark Savings $325.6M, Morpho Blue $152.4M. Top-3 share 46.51%, HHI 986.6 '
            '(unconcentrated); TVL-weighted protocol change +0.08% 1d / +2.37% 7d.'}

_ARB_YS_EXAMPLE: dict = {'as_of': '2026-12-24T06:39:33+00:00',
 'chain': 'Arbitrum',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'arbitrum_stablecoins': {'total_arbitrum_stablecoin_supply_usd': 3282668316.34,
                          'total_change_1d_pct': 4.21,
                          'total_change_7d_pct': -2.84,
                          'total_change_30d_pct': -23.14,
                          'net_flow_1d_usd': 132590994.05,
                          'net_flow_7d_usd': -95811045.29,
                          'net_flow_30d_usd': -988553904.61,
                          'usd_pegged_supply_usd': 3275804676.02,
                          'stablecoins_tracked': 88,
                          'usdc_dominance_pct': 59.17,
                          'usdt_dominance_pct': 27.53,
                          'dominance_note': 'USDC includes USDC.e (bridged); USDT includes USDT0 if listed separately.',
                          'featured': {'USDC': {'symbol': 'USDC',
                                                'name': 'USD Coin',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.9997938386999999,
                                                'supply_usd': 1942323431.71,
                                                'share_pct': 59.17,
                                                'change_1d_pct': 0.75,
                                                'change_7d_pct': -5.37,
                                                'change_30d_pct': -25.78},
                                       'USDT': {'symbol': 'USDT',
                                                'name': 'Tether',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.99882,
                                                'supply_usd': 903828701.3,
                                                'share_pct': 27.53,
                                                'change_1d_pct': -1.36,
                                                'change_7d_pct': -5.9,
                                                'change_30d_pct': -19.26},
                                       'DAI': {'symbol': 'DAI',
                                               'name': 'Dai',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 1.000119458377059,
                                               'supply_usd': 10954714.41,
                                               'share_pct': 0.33,
                                               'change_1d_pct': 0.0,
                                               'change_7d_pct': 0.0,
                                               'change_30d_pct': -22.42},
                                       'USDE': {'symbol': 'USDe',
                                                'name': 'Ethena USDe',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.9997139334999999,
                                                'supply_usd': 1612629.31,
                                                'share_pct': 0.05,
                                                'change_1d_pct': 0.0,
                                                'change_7d_pct': -0.38,
                                                'change_30d_pct': -6.38},
                                       'FRAX': {'symbol': 'FRAX',
                                                'name': 'Frax',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.9926075159442008,
                                                'supply_usd': 1877438.51,
                                                'share_pct': 0.06,
                                                'change_1d_pct': 0.0,
                                                'change_7d_pct': 0.0,
                                                'change_30d_pct': 0.0},
                                       'PYUSD': {'symbol': 'PYUSD',
                                                 'name': 'PayPal USD',
                                                 'peg_type': 'peggedUSD',
                                                 'price_usd': 0.999414289,
                                                 'supply_usd': 68924655.94,
                                                 'share_pct': 2.1,
                                                 'change_1d_pct': 1.35,
                                                 'change_7d_pct': -33.86,
                                                 'change_30d_pct': -57.85},
                                       'GHO': {'symbol': 'GHO',
                                               'name': 'GHO',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 0.9989453630861795,
                                               'supply_usd': 1501125.1,
                                               'share_pct': 0.05,
                                               'change_1d_pct': -0.59,
                                               'change_7d_pct': -5.74,
                                               'change_30d_pct': -22.09},
                                       'USDS': {'symbol': 'USDS',
                                                'name': 'Sky Dollar',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.9997452507557057,
                                                'supply_usd': 550461.69,
                                                'share_pct': 0.02,
                                                'change_1d_pct': 0.0,
                                                'change_7d_pct': 0.0,
                                                'change_30d_pct': 25.04}},
                          'top_stablecoins': [{'symbol': 'USDC',
                                               'name': 'USD Coin',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 0.9997938386999999,
                                               'supply_usd': 1942323431.71,
                                               'share_pct': 59.17,
                                               'change_1d_pct': 0.75,
                                               'change_7d_pct': -5.37,
                                               'change_30d_pct': -25.78},
                                              {'symbol': 'USDT',
                                               'name': 'Tether',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 0.99882,
                                               'supply_usd': 903828701.3,
                                               'share_pct': 27.53,
                                               'change_1d_pct': -1.36,
                                               'change_7d_pct': -5.9,
                                               'change_30d_pct': -19.26},
                                              {'symbol': 'USDX',
                                               'name': 'USDX Money USDX',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': None,
                                               'supply_usd': 119019084.21,
                                               'share_pct': 3.63,
                                               'change_1d_pct': None,
                                               'change_7d_pct': None,
                                               'change_30d_pct': None}],
                          'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'arbitrum_yields': {'min_pool_tvl_usd': 1000000.0,
                     'arbitrum_pools_total': 842,
                     'arbitrum_pools_above_min_tvl': 101,
                     'top_pools_by_tvl': [{'project': 'spark-savings',
                                           'symbol': 'USDS',
                                           'pool_meta': None,
                                           'pool_id': '9d499222-a01a-45bb-bbc9-f01c7923693b',
                                           'tvl_usd': 478606789.0,
                                           'apy_pct': 3.8,
                                           'apy_base_pct': 3.8,
                                           'apy_reward_pct': None,
                                           'apy_mean_30d_pct': 3.8,
                                           'stablecoin': True,
                                           'il_risk': 'no'},
                                          {'project': 'sky-lending',
                                           'symbol': 'SUSDS',
                                           'pool_meta': None,
                                           'pool_id': '3637ce7b-529b-49c1-964c-710a50b2939c',
                                           'tvl_usd': 478606789.0,
                                           'apy_pct': 3.8,
                                           'apy_base_pct': 3.8,
                                           'apy_reward_pct': None,
                                           'apy_mean_30d_pct': 3.8,
                                           'stablecoin': True,
                                           'il_risk': 'no'},
                                          {'project': 'usd-ai',
                                           'symbol': 'SUSDAI',
                                           'pool_meta': '30d unlock',
                                           'pool_id': '712ce948-bd9e-4f4a-8916-b72c447f7578',
                                           'tvl_usd': 417589770.0,
                                           'apy_pct': 8.31,
                                           'apy_base_pct': 8.31,
                                           'apy_reward_pct': None,
                                           'apy_mean_30d_pct': 7.072,
                                           'stablecoin': True,
                                           'il_risk': 'no'}],
                     'top_stablecoin_pools_by_apy': [{'project': 'morpho-blue',
                                                      'symbol': 'SARGT',
                                                      'pool_meta': None,
                                                      'pool_id': '777a36b7-602a-568c-a865-246a9f125022',
                                                      'tvl_usd': 9677525.0,
                                                      'apy_pct': 25.5,
                                                      'apy_base_pct': 0.0,
                                                      'apy_reward_pct': 25.5,
                                                      'apy_mean_30d_pct': 23.716,
                                                      'stablecoin': True,
                                                      'il_risk': 'no'},
                                                     {'project': 'pendle-v2',
                                                      'symbol': 'SUSDAI',
                                                      'pool_meta': 'For LP | Maturity 25FEB2027',
                                                      'pool_id': '0ab4e683-9d5b-43d3-aeb8-98dd1da1a694',
                                                      'tvl_usd': 2641658.0,
                                                      'apy_pct': 13.46,
                                                      'apy_base_pct': 12.697,
                                                      'apy_reward_pct': 0.763,
                                                      'apy_mean_30d_pct': 12.343,
                                                      'stablecoin': True,
                                                      'il_risk': 'no'},
                                                     {'project': 'drakewell-usddw',
                                                      'symbol': 'USDDW',
                                                      'pool_meta': 'Venzo vault',
                                                      'pool_id': '88d7696e-f8c7-5fec-a4b2-18e0c522b695',
                                                      'tvl_usd': 11748637.0,
                                                      'apy_pct': 11.807,
                                                      'apy_base_pct': 11.807,
                                                      'apy_reward_pct': None,
                                                      'apy_mean_30d_pct': 11.8,
                                                      'stablecoin': True,
                                                      'il_risk': 'no'}],
                     'tvl_weighted_stablecoin_apy_pct': 5.007,
                     'best_stablecoin_pool': {'project': 'morpho-blue',
                                              'symbol': 'SARGT',
                                              'pool_meta': None,
                                              'pool_id': '777a36b7-602a-568c-a865-246a9f125022',
                                              'tvl_usd': 9677525.0,
                                              'apy_pct': 25.5,
                                              'apy_base_pct': 0.0,
                                              'apy_reward_pct': 25.5,
                                              'apy_mean_30d_pct': 23.716,
                                              'stablecoin': True,
                                              'il_risk': 'no'},
                     'projects': [{'project': 'spiko',
                                   'pools_above_min_tvl': 4,
                                   'tvl_usd': 531958531.0,
                                   'best_stable_apy_pct': 3.854},
                                  {'project': 'spark-savings',
                                   'pools_above_min_tvl': 2,
                                   'tvl_usd': 480131652.0,
                                   'best_stable_apy_pct': 4.25},
                                  {'project': 'sky-lending',
                                   'pools_above_min_tvl': 1,
                                   'tvl_usd': 478606789.0,
                                   'best_stable_apy_pct': 3.8}]},
 'summary': 'Arbitrum stablecoin supply $3.28B (+4.21% 1d, -2.84% 7d, -23.14% 30d; 7d net flow $-95.8M); USDC '
            'dominance 59.17%, USDT dominance 27.53%. Featured: USDC $1.94B, USDT $903.8M, DAI $11.0M, USDE $1.6M. 101 '
            'Arbitrum pools with TVL >= $1M; TVL-weighted stablecoin APY 5.007%; best stablecoin pool morpho-blue '
            'SARGT at 25.5% APY ($9.7M).'}

_ARB_BR_EXAMPLE: dict = {'as_of': '2026-12-24T06:39:33+00:00',
 'chain': 'Arbitrum',
 'sources_ok': ['chains', 'protocols', 'stablecoins'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'outflows',
                   'stablecoin_supply_usd': 3282668316.34,
                   'stablecoin_change_1d_pct': 4.21,
                   'stablecoin_change_7d_pct': -2.84,
                   'stablecoin_change_30d_pct': -23.14,
                   'net_flow_7d_usd': -95811045.29,
                   'protocol_tvl_weighted_change_7d_pct': 2.37,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'arbitrum_chain': {'arbitrum_tvl_usd': 1087234810.57,
                    'global_tvl_rank': 7,
                    'chains_ranked': 426,
                    'all_chains_tvl_usd': 59887064400.14,
                    'share_of_all_defi_tvl_pct': 1.815,
                    'chains_ranked_above': [{'chain': 'BSC', 'tvl_usd': 3634309056.18},
                                            {'chain': 'Hyperliquid L1', 'tvl_usd': 2324739942.48}],
                    'chains_ranked_below': [{'chain': 'Robinhood Chain', 'tvl_usd': 986387273.13},
                                            {'chain': 'Monad', 'tvl_usd': 633455635.74}],
                    'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32759705407.55},
                                    {'rank': 2, 'chain': 'Base', 'tvl_usd': 4064329825.61},
                                    {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4057726959.45}]},
 'top_protocols': {'leader': 'Aave V3',
                   'leader_share_pct': 19.96,
                   'top3_share_pct': 46.51,
                   'hhi': 986.6,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'Aave V3',
                             'category': 'Lending',
                             'arbitrum_tvl_usd': 359527137.15,
                             'share_of_arbitrum_defi_pct': 19.96,
                             'tvl_change_1d_pct': 0.89,
                             'tvl_change_7d_pct': 5.88},
                            {'protocol': 'Spark Savings',
                             'category': 'Yield',
                             'arbitrum_tvl_usd': 325621903.77,
                             'share_of_arbitrum_defi_pct': 18.08,
                             'tvl_change_1d_pct': -1.71,
                             'tvl_change_7d_pct': -0.71},
                            {'protocol': 'Morpho Blue',
                             'category': 'Lending',
                             'arbitrum_tvl_usd': 152366139.74,
                             'share_of_arbitrum_defi_pct': 8.46,
                             'tvl_change_1d_pct': -0.06,
                             'tvl_change_7d_pct': 3.53}]},
 'stablecoins': {'total_arbitrum_stablecoin_supply_usd': 3282668316.34,
                 'total_change_1d_pct': 4.21,
                 'total_change_7d_pct': -2.84,
                 'total_change_30d_pct': -23.14,
                 'net_flow_7d_usd': -95811045.29,
                 'usdc_dominance_pct': 59.17,
                 'usdt_dominance_pct': 27.53,
                 'featured': {'USDC': 1942323431.71,
                              'USDT': 903828701.3,
                              'DAI': 10954714.41,
                              'USDE': 1612629.31,
                              'FRAX': 1877438.51,
                              'PYUSD': 68924655.94,
                              'GHO': 1501125.1,
                              'USDS': 550461.69}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 5.007,
                'best_stablecoin_pool': {'project': 'morpho-blue',
                                         'symbol': 'SARGT',
                                         'pool_meta': None,
                                         'pool_id': '777a36b7-602a-568c-a865-246a9f125022',
                                         'tvl_usd': 9677525.0,
                                         'apy_pct': 25.5,
                                         'apy_base_pct': 0.0,
                                         'apy_reward_pct': 25.5,
                                         'apy_mean_30d_pct': 23.716,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'morpho-blue',
                                                 'symbol': 'SARGT',
                                                 'pool_meta': None,
                                                 'pool_id': '777a36b7-602a-568c-a865-246a9f125022',
                                                 'tvl_usd': 9677525.0,
                                                 'apy_pct': 25.5,
                                                 'apy_base_pct': 0.0,
                                                 'apy_reward_pct': 25.5,
                                                 'apy_mean_30d_pct': 23.716,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'pendle-v2',
                                                 'symbol': 'SUSDAI',
                                                 'pool_meta': 'For LP | Maturity 25FEB2027',
                                                 'pool_id': '0ab4e683-9d5b-43d3-aeb8-98dd1da1a694',
                                                 'tvl_usd': 2641658.0,
                                                 'apy_pct': 13.46,
                                                 'apy_base_pct': 12.697,
                                                 'apy_reward_pct': 0.763,
                                                 'apy_mean_30d_pct': 12.343,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'drakewell-usddw',
                                                 'symbol': 'USDDW',
                                                 'pool_meta': 'Venzo vault',
                                                 'pool_id': '88d7696e-f8c7-5fec-a4b2-18e0c522b695',
                                                 'tvl_usd': 11748637.0,
                                                 'apy_pct': 11.807,
                                                 'apy_base_pct': 11.807,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 11.8,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'spark-savings',
                                      'symbol': 'USDS',
                                      'pool_meta': None,
                                      'pool_id': '9d499222-a01a-45bb-bbc9-f01c7923693b',
                                      'tvl_usd': 478606789.0,
                                      'apy_pct': 3.8,
                                      'apy_base_pct': 3.8,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 3.8,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'sky-lending',
                                      'symbol': 'SUSDS',
                                      'pool_meta': None,
                                      'pool_id': '3637ce7b-529b-49c1-964c-710a50b2939c',
                                      'tvl_usd': 478606789.0,
                                      'apy_pct': 3.8,
                                      'apy_base_pct': 3.8,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 3.8,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'usd-ai',
                                      'symbol': 'SUSDAI',
                                      'pool_meta': '30d unlock',
                                      'pool_id': '712ce948-bd9e-4f4a-8916-b72c447f7578',
                                      'tvl_usd': 417589770.0,
                                      'apy_pct': 8.31,
                                      'apy_base_pct': 8.31,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 7.072,
                                      'stablecoin': True,
                                      'il_risk': 'no'}]},
 'agent_brief': 'Arbitrum holds $1.09B TVL, #7 among 426 chains (1.815% of all DeFi TVL). Arbitrum stablecoin supply '
                'is $3.28B (+4.21% 1d, -2.84% 7d), signalling outflows; USDC dominance 59.17%, USDT dominance 27.53%. '
                'Aave V3 leads Arbitrum DeFi with 19.96% share (top-3 46.51%, HHI 986.6, unconcentrated). TVL-weighted '
                'Arbitrum stablecoin APY is 5.007%, with morpho-blue SARGT best at 25.5% ($9.7M TVL). Informational '
                'only; not financial advice.'}

ARB_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/arbitrum-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Arbitrum ecosystem size and structure: live Arbitrum chain TVL, global TVL rank and share of "
            "all DeFi TVL (DefiLlama chains); top Arbitrum DeFi protocols by Arbitrum TVL with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream "
            "status, with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _ARB_NO_PARAMS,
        "output_example": _ARB_TVL_EXAMPLE,
        "tags": ["arbitrum", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/arbitrum-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Arbitrum stablecoin flows and yields: live Arbitrum stablecoin supply breakdown (USDC, USDT, DAI, "
            "USDe and others) with total supply, 1d/7d/30d change, 1d/7d net flows and USDC/USDT dominance; top Arbitrum DeFi "
            "yield pools (Aave V3, Pendle, GMX, Camelot, Uniswap V3, Morpho, Compound and others, TVL >= $1M) by TVL and top "
            "stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. No query parameters required"
        ),
        "input": {},
        "schema": _ARB_NO_PARAMS,
        "output_example": _ARB_YS_EXAMPLE,
        "tags": ["arbitrum", "stablecoins", "yields", "flows"],
    },
    "/v1/arbitrum-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need an Arbitrum ecosystem call: structured agent brief combining the Arbitrum capital-flow signal "
            "(inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and USDC/USDT "
            "dominance, and top Arbitrum yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _ARB_NO_PARAMS,
        "output_example": _ARB_BR_EXAMPLE,
        "tags": ["arbitrum", "ecosystem", "brief", "agent"],
    },
}


# --- Milestone #47: TON Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows, pool_id omitted) to stay well
# under PayAI's 5KB output.example limit; live responses return the full lists.
_TON_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_TON_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T11:49:05+00:00',
 'chain': 'TON',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'ton_chain': {'ton_tvl_usd': 30400894.86,
               'global_tvl_rank': 41,
               'chains_ranked': 426,
               'all_chains_tvl_usd': 60586565770.82,
               'share_of_all_defi_tvl_pct': 0.05,
               'chains_ranked_above': [{'chain': 'Hydration', 'tvl_usd': 30681152.78},
                                       {'chain': 'XPR Network', 'tvl_usd': 30475620.85}],
               'chains_ranked_below': [{'chain': 'Vaulta', 'tvl_usd': 28106130.36},
                                       {'chain': 'Aptos', 'tvl_usd': 26741059.32}],
               'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33208141247.21},
                               {'rank': 2, 'chain': 'Base', 'tvl_usd': 4138123819.8},
                               {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4096662848.19},
                               {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3997814693.64},
                               {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3674025707.72}],
               'chains_with_positive_tvl': 273,
               'rank_note': None},
 'ton_defi': {'ton_defi_protocols_count': 53,
              'ton_protocols_listed_by_defillama': 88,
              'data_note': None,
              'sum_ton_defi_protocol_tvl_usd': 175868640.17,
              'top_protocols': [{'rank': 1,
                                 'protocol': 'Tonstakers LSD',
                                 'slug': 'tonstakers-lsd',
                                 'category': 'Liquid Staking',
                                 'parent_protocol': 'parent#tonstakers',
                                 'ton_tvl_usd': 113956327.61,
                                 'share_of_ton_defi_pct': 64.8,
                                 'tvl_change_1d_pct': 0.87,
                                 'tvl_change_7d_pct': -4.14,
                                 'overlaps_underlying': False},
                                {'rank': 2,
                                 'protocol': 'Stakee',
                                 'slug': 'stakee',
                                 'category': 'Liquid Staking',
                                 'parent_protocol': None,
                                 'ton_tvl_usd': 16502971.4,
                                 'share_of_ton_defi_pct': 9.38,
                                 'tvl_change_1d_pct': 1.39,
                                 'tvl_change_7d_pct': -4.11,
                                 'overlaps_underlying': False},
                                {'rank': 3,
                                 'protocol': 'STON.fi',
                                 'slug': 'ston.fi',
                                 'category': 'Dexs',
                                 'parent_protocol': None,
                                 'ton_tvl_usd': 16264583.38,
                                 'share_of_ton_defi_pct': 9.25,
                                 'tvl_change_1d_pct': 0.59,
                                 'tvl_change_7d_pct': -2.89,
                                 'overlaps_underlying': False},
                                {'rank': 4,
                                 'protocol': 'Hipo',
                                 'slug': 'hipo',
                                 'category': 'Liquid Staking',
                                 'parent_protocol': None,
                                 'ton_tvl_usd': 7492017.02,
                                 'share_of_ton_defi_pct': 4.26,
                                 'tvl_change_1d_pct': -1.21,
                                 'tvl_change_7d_pct': -11.4,
                                 'overlaps_underlying': False},
                                {'rank': 5,
                                 'protocol': 'KTON',
                                 'slug': 'kton',
                                 'category': 'Liquid Staking',
                                 'parent_protocol': None,
                                 'ton_tvl_usd': 4637729.05,
                                 'share_of_ton_defi_pct': 2.64,
                                 'tvl_change_1d_pct': 0.67,
                                 'tvl_change_7d_pct': -4.42,
                                 'overlaps_underlying': False},
                                {'rank': 6,
                                 'protocol': 'EVAA Protocol',
                                 'slug': 'evaa-protocol',
                                 'category': 'Lending',
                                 'parent_protocol': None,
                                 'ton_tvl_usd': 3853905.19,
                                 'share_of_ton_defi_pct': 2.19,
                                 'tvl_change_1d_pct': 0.76,
                                 'tvl_change_7d_pct': -27.04,
                                 'overlaps_underlying': False},
                                {'rank': 7,
                                 'protocol': 'DeDust',
                                 'slug': 'dedust',
                                 'category': 'Dexs',
                                 'parent_protocol': None,
                                 'ton_tvl_usd': 3066777.79,
                                 'share_of_ton_defi_pct': 1.74,
                                 'tvl_change_1d_pct': 0.82,
                                 'tvl_change_7d_pct': -2.94,
                                 'overlaps_underlying': False},
                                {'rank': 8,
                                 'protocol': 'Storm Trade',
                                 'slug': 'storm-trade',
                                 'category': 'Derivatives',
                                 'parent_protocol': None,
                                 'ton_tvl_usd': 2611995.2,
                                 'share_of_ton_defi_pct': 1.49,
                                 'tvl_change_1d_pct': 0.8,
                                 'tvl_change_7d_pct': -20.97,
                                 'overlaps_underlying': False}],
              'concentration': {'hhi': 4409.6,
                                'hhi_label': 'highly_concentrated',
                                'top3_share_pct': 83.43,
                                'leader': 'Tonstakers LSD',
                                'leader_share_pct': 64.8,
                                'basis': 'share of summed TON TVL across DeFi protocols (excludes CEX/Bridge '
                                         'categories)'},
              'tvl_weighted_change_1d_pct': 0.76,
              'tvl_weighted_change_7d_pct': -4.98,
              'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as '
                             'a momentum proxy.',
              'category_breakdown': [{'category': 'Liquid Staking',
                                      'ton_tvl_usd': 143877728.86,
                                      'share_pct': 81.81},
                                     {'category': 'Dexs', 'ton_tvl_usd': 21794530.33, 'share_pct': 12.39},
                                     {'category': 'Lending', 'ton_tvl_usd': 3924455.56, 'share_pct': 2.23},
                                     {'category': 'Derivatives', 'ton_tvl_usd': 2756326.4, 'share_pct': 1.57},
                                     {'category': 'Yield', 'ton_tvl_usd': 1577825.09, 'share_pct': 0.9},
                                     {'category': 'CDP', 'ton_tvl_usd': 1192602.98, 'share_pct': 0.68}],
              'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'ton_tvl_usd': 82636222.49},
                                   {'protocol': 'Bybit', 'category': 'CEX', 'ton_tvl_usd': 76573697.71},
                                   {'protocol': 'KuCoin', 'category': 'CEX', 'ton_tvl_usd': 30214552.85}],
              'example_note': 'Discovery example trimmed to top 8 protocols / 6 categories; live responses '
                              'list up to 15 protocols and 10 categories.'},
 'summary': 'TON chain TVL is $30.4M, rank #41 of 426 chains (0.05% of all-chain DeFi TVL). Top TON DeFi '
            'protocols: Tonstakers LSD $114.0M, Stakee $16.5M, STON.fi $16.3M. Top-3 share 83.43%, HHI '
            '4409.6 (highly_concentrated); TVL-weighted protocol change +0.76% 1d / -4.98% 7d.'}

_TON_YS_EXAMPLE: dict = {'as_of': '2026-12-24T11:49:05+00:00',
 'chain': 'TON',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'ton_stablecoins': {'total_ton_stablecoin_supply_usd': 537302411.84,
                     'total_change_1d_pct': -0.0,
                     'total_change_7d_pct': 1.32,
                     'total_change_30d_pct': -5.78,
                     'net_flow_1d_usd': -1.4,
                     'net_flow_7d_usd': 6994003.43,
                     'net_flow_30d_usd': -32975465.84,
                     'usd_pegged_supply_usd': 537302411.84,
                     'stablecoins_tracked': 3,
                     'fdusd_dominance_pct': 0.0,
                     'usde_dominance_pct': 10.24,
                     'frxusd_dominance_pct': 0.0,
                     'usdc_dominance_pct': 0.0,
                     'usdt_dominance_pct': 89.76,
                     'dominance_note': 'Shares of total TON stablecoin supply (USD value, incl. any non-USD '
                                       'pegs). USDC includes USDC.e (bridged) if listed separately; USDT '
                                       'includes USDT0 if listed separately.',
                     'ton_stablecoins_listed_by_defillama': 3,
                     'top_stablecoins': [{'symbol': 'USDT',
                                          'name': 'Tether',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.99899,
                                          'supply_usd': 482300278.74,
                                          'share_pct': 89.76,
                                          'change_1d_pct': 0.0,
                                          'change_7d_pct': 1.47,
                                          'change_30d_pct': -3.59},
                                         {'symbol': 'USDe',
                                          'name': 'Ethena USDe',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.9998391414999999,
                                          'supply_usd': 55001048.51,
                                          'share_pct': 10.24,
                                          'change_1d_pct': -0.0,
                                          'change_7d_pct': 0.0,
                                          'change_30d_pct': -21.42},
                                         {'symbol': 'FDUSD',
                                          'name': 'First Digital USD',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.997191818,
                                          'supply_usd': 1084.6,
                                          'share_pct': 0.0,
                                          'change_1d_pct': 0.0,
                                          'change_7d_pct': 0.0,
                                          'change_30d_pct': 0.0}],
                     'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'ton_yields': {'min_pool_tvl_usd': 1000000.0,
                'ton_pools_total': 97,
                'ton_pools_above_min_tvl': 8,
                'ton_pools_below_min_tvl': 89,
                'data_note': None,
                'largest_ton_pools_any_tvl': [{'project': 'tonstakers-lsd',
                                               'symbol': 'TSTON',
                                               'tvl_usd': 113498897.0,
                                               'apy_pct': 11.89,
                                               'apy_base_pct': 11.89,
                                               'apy_reward_pct': None,
                                               'apy_mean_30d_pct': 11.914,
                                               'stablecoin': False,
                                               'il_risk': 'no'},
                                              {'project': 'hipo',
                                               'symbol': 'HGRAM',
                                               'tvl_usd': 7472818.0,
                                               'apy_pct': 16.22,
                                               'apy_base_pct': 16.22,
                                               'apy_reward_pct': None,
                                               'apy_mean_30d_pct': 16.334,
                                               'stablecoin': False,
                                               'il_risk': 'no'},
                                              {'project': 'ston.fi',
                                               'symbol': 'GRAM-USD₮',
                                               'tvl_usd': 3797018.0,
                                               'apy_pct': 3.962,
                                               'apy_base_pct': 3.962,
                                               'apy_reward_pct': 0.0,
                                               'apy_mean_30d_pct': 7.928,
                                               'stablecoin': False,
                                               'il_risk': 'yes'},
                                              {'project': 'ston.fi',
                                               'symbol': 'GRAM-USD₮',
                                               'tvl_usd': 3694942.0,
                                               'apy_pct': 7.979,
                                               'apy_base_pct': 7.979,
                                               'apy_reward_pct': 0.0,
                                               'apy_mean_30d_pct': 11.58,
                                               'stablecoin': False,
                                               'il_risk': 'yes'}],
                'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with '
                                'TVL >= $1M; largest_ton_pools_any_tvl lists the biggest TON pools '
                                'regardless of size.',
                'top_pools_by_tvl': [{'project': 'tonstakers-lsd',
                                      'symbol': 'TSTON',
                                      'tvl_usd': 113498897.0,
                                      'apy_pct': 11.89,
                                      'apy_base_pct': 11.89,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 11.914,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'hipo',
                                      'symbol': 'HGRAM',
                                      'tvl_usd': 7472818.0,
                                      'apy_pct': 16.22,
                                      'apy_base_pct': 16.22,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 16.334,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'ston.fi',
                                      'symbol': 'GRAM-USD₮',
                                      'tvl_usd': 3797018.0,
                                      'apy_pct': 3.962,
                                      'apy_base_pct': 3.962,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 7.928,
                                      'stablecoin': False,
                                      'il_risk': 'yes'},
                                     {'project': 'ston.fi',
                                      'symbol': 'GRAM-USD₮',
                                      'tvl_usd': 3694942.0,
                                      'apy_pct': 7.979,
                                      'apy_base_pct': 7.979,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 11.58,
                                      'stablecoin': False,
                                      'il_risk': 'yes'}],
                'top_stablecoin_pools_by_apy': [{'project': 'storm-trade',
                                                 'symbol': 'USDT',
                                                 'tvl_usd': 1903588.0,
                                                 'apy_pct': 0.747,
                                                 'apy_base_pct': 0.747,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 0.998,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'tvl_weighted_stablecoin_apy_pct': 0.747,
                'best_stablecoin_pool': {'project': 'storm-trade',
                                         'symbol': 'USDT',
                                         'tvl_usd': 1903588.0,
                                         'apy_pct': 0.747,
                                         'apy_base_pct': 0.747,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 0.998,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'projects': [{'project': 'tonstakers-lsd',
                              'pools_above_min_tvl': 1,
                              'tvl_usd': 113498897.0,
                              'best_stable_apy_pct': None},
                             {'project': 'ston.fi',
                              'pools_above_min_tvl': 2,
                              'tvl_usd': 7491960.0,
                              'best_stable_apy_pct': None},
                             {'project': 'hipo',
                              'pools_above_min_tvl': 1,
                              'tvl_usd': 7472818.0,
                              'best_stable_apy_pct': None},
                             {'project': 'evaa-protocol',
                              'pools_above_min_tvl': 1,
                              'tvl_usd': 2908641.0,
                              'best_stable_apy_pct': None}],
                'example_note': 'Discovery example trimmed: up to 4 pools per list, pool_id omitted, '
                                'featured stablecoin map omitted (same rows as top_stablecoins). Live '
                                'responses include full lists.'},
 'summary': 'TON stablecoin supply $537.3M (-0.00% 1d, +1.32% 7d, -5.78% 30d; 7d net flow $7.0M); USDT '
            'dominance 89.76%, USDe dominance 10.24%. Featured: USDT $482.3M, USDE $55.0M, FDUSD $1.1k. 8 '
            'TON pools with TVL >= $1M; TVL-weighted stablecoin APY 0.747%; best stablecoin pool storm-trade '
            'USDT at 0.747% APY ($1.9M).'}

_TON_BR_EXAMPLE: dict = {'as_of': '2026-12-24T11:49:05+00:00',
 'chain': 'TON',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 537302411.84,
                   'stablecoin_change_1d_pct': -0.0,
                   'stablecoin_change_7d_pct': 1.32,
                   'stablecoin_change_30d_pct': -5.78,
                   'net_flow_7d_usd': 6994003.43,
                   'protocol_tvl_weighted_change_7d_pct': -4.98,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'ton_chain': {'ton_tvl_usd': 30400894.86,
               'global_tvl_rank': 41,
               'chains_ranked': 426,
               'all_chains_tvl_usd': 60586565770.82,
               'share_of_all_defi_tvl_pct': 0.05,
               'chains_ranked_above': [{'chain': 'Hydration', 'tvl_usd': 30681152.78},
                                       {'chain': 'XPR Network', 'tvl_usd': 30475620.85}],
               'chains_ranked_below': [{'chain': 'Vaulta', 'tvl_usd': 28106130.36},
                                       {'chain': 'Aptos', 'tvl_usd': 26741059.32}],
               'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33208141247.21},
                               {'rank': 2, 'chain': 'Base', 'tvl_usd': 4138123819.8},
                               {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4096662848.19}],
               'chains_with_positive_tvl': 273,
               'rank_note': None},
 'top_protocols': {'leader': 'Tonstakers LSD',
                   'leader_share_pct': 64.8,
                   'top3_share_pct': 83.43,
                   'hhi': 4409.6,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'Tonstakers LSD',
                             'category': 'Liquid Staking',
                             'ton_tvl_usd': 113956327.61,
                             'share_of_ton_defi_pct': 64.8,
                             'tvl_change_1d_pct': 0.87,
                             'tvl_change_7d_pct': -4.14},
                            {'protocol': 'Stakee',
                             'category': 'Liquid Staking',
                             'ton_tvl_usd': 16502971.4,
                             'share_of_ton_defi_pct': 9.38,
                             'tvl_change_1d_pct': 1.39,
                             'tvl_change_7d_pct': -4.11},
                            {'protocol': 'STON.fi',
                             'category': 'Dexs',
                             'ton_tvl_usd': 16264583.38,
                             'share_of_ton_defi_pct': 9.25,
                             'tvl_change_1d_pct': 0.59,
                             'tvl_change_7d_pct': -2.89},
                            {'protocol': 'Hipo',
                             'category': 'Liquid Staking',
                             'ton_tvl_usd': 7492017.02,
                             'share_of_ton_defi_pct': 4.26,
                             'tvl_change_1d_pct': -1.21,
                             'tvl_change_7d_pct': -11.4},
                            {'protocol': 'KTON',
                             'category': 'Liquid Staking',
                             'ton_tvl_usd': 4637729.05,
                             'share_of_ton_defi_pct': 2.64,
                             'tvl_change_1d_pct': 0.67,
                             'tvl_change_7d_pct': -4.42}]},
 'stablecoins': {'total_ton_stablecoin_supply_usd': 537302411.84,
                 'total_change_1d_pct': -0.0,
                 'total_change_7d_pct': 1.32,
                 'total_change_30d_pct': -5.78,
                 'net_flow_7d_usd': 6994003.43,
                 'usdt_dominance_pct': 89.76,
                 'usde_dominance_pct': 10.24,
                 'usdc_dominance_pct': 0.0,
                 'fdusd_dominance_pct': 0.0,
                 'featured': {'USDT': 482300278.74, 'USDE': 55001048.51, 'FDUSD': 1084.6}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 0.747,
                'best_stablecoin_pool': {'project': 'storm-trade',
                                         'symbol': 'USDT',
                                         'tvl_usd': 1903588.0,
                                         'apy_pct': 0.747,
                                         'apy_base_pct': 0.747,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 0.998,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'storm-trade',
                                                 'symbol': 'USDT',
                                                 'tvl_usd': 1903588.0,
                                                 'apy_pct': 0.747,
                                                 'apy_base_pct': 0.747,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 0.998,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'tonstakers-lsd',
                                      'symbol': 'TSTON',
                                      'tvl_usd': 113498897.0,
                                      'apy_pct': 11.89,
                                      'apy_base_pct': 11.89,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 11.914,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'hipo',
                                      'symbol': 'HGRAM',
                                      'tvl_usd': 7472818.0,
                                      'apy_pct': 16.22,
                                      'apy_base_pct': 16.22,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 16.334,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'ston.fi',
                                      'symbol': 'GRAM-USD₮',
                                      'tvl_usd': 3797018.0,
                                      'apy_pct': 3.962,
                                      'apy_base_pct': 3.962,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 7.928,
                                      'stablecoin': False,
                                      'il_risk': 'yes'},
                                     {'project': 'ston.fi',
                                      'symbol': 'GRAM-USD₮',
                                      'tvl_usd': 3694942.0,
                                      'apy_pct': 7.979,
                                      'apy_base_pct': 7.979,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 11.58,
                                      'stablecoin': False,
                                      'il_risk': 'yes'}],
                'largest_ton_pools_any_tvl': [{'project': 'tonstakers-lsd',
                                               'symbol': 'TSTON',
                                               'tvl_usd': 113498897.0,
                                               'apy_pct': 11.89,
                                               'apy_base_pct': 11.89,
                                               'apy_reward_pct': None,
                                               'apy_mean_30d_pct': 11.914,
                                               'stablecoin': False,
                                               'il_risk': 'no'},
                                              {'project': 'hipo',
                                               'symbol': 'HGRAM',
                                               'tvl_usd': 7472818.0,
                                               'apy_pct': 16.22,
                                               'apy_base_pct': 16.22,
                                               'apy_reward_pct': None,
                                               'apy_mean_30d_pct': 16.334,
                                               'stablecoin': False,
                                               'il_risk': 'no'},
                                              {'project': 'ston.fi',
                                               'symbol': 'GRAM-USD₮',
                                               'tvl_usd': 3797018.0,
                                               'apy_pct': 3.962,
                                               'apy_base_pct': 3.962,
                                               'apy_reward_pct': 0.0,
                                               'apy_mean_30d_pct': 7.928,
                                               'stablecoin': False,
                                               'il_risk': 'yes'},
                                              {'project': 'ston.fi',
                                               'symbol': 'GRAM-USD₮',
                                               'tvl_usd': 3694942.0,
                                               'apy_pct': 7.979,
                                               'apy_base_pct': 7.979,
                                               'apy_reward_pct': 0.0,
                                               'apy_mean_30d_pct': 11.58,
                                               'stablecoin': False,
                                               'il_risk': 'yes'}]},
 'agent_brief': 'TON holds $30.4M TVL, #41 among 426 chains (0.05% of all DeFi TVL). TON stablecoin supply '
                'is $537.3M (-0.00% 1d, +1.32% 7d), signalling inflows; USDT dominance 89.76%, USDe '
                'dominance 10.24%. Tonstakers LSD leads TON DeFi with 64.8% share (top-3 83.43%, HHI 4409.6, '
                'highly_concentrated). TVL-weighted TON stablecoin APY is 0.747%, with storm-trade USDT best '
                'at 0.747% ($1.9M TVL). Informational only; not financial advice.',
 'example_note': 'Discovery example trimmed: top 4 pools per list, pool_id omitted. Live responses include '
                 'full lists.'}

TON_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/ton-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need TON ecosystem size and structure: live TON chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top TON DeFi protocols by TON TVL (Tonstakers, Stakee, "
            "STON.fi, Hipo, EVAA Protocol, DeDust and others) with category, 1d/7d growth and share; protocol "
            "concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream "
            "status, with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _TON_NO_PARAMS,
        "output_example": _TON_TVL_EXAMPLE,
        "tags": ["ton", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/ton-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need TON stablecoin flows and yields: live TON stablecoin supply breakdown (USDT, USDe, "
            "FDUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDT/USDe dominance; top "
            "TON DeFi yield pools (TVL >= $1M plus the largest TON pools of any size) by TVL and top stablecoin pools "
            "by APY, TVL-weighted stablecoin APY and per-project rollups. No query parameters required"
        ),
        "input": {},
        "schema": _TON_NO_PARAMS,
        "output_example": _TON_YS_EXAMPLE,
        "tags": ["ton", "stablecoins", "yields", "apy", "usdt"],
    },
    "/v1/ton-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a TON ecosystem call: structured agent brief combining the TON capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and USDT/USDe dominance, and top TON yield pools, with a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _TON_NO_PARAMS,
        "output_example": _TON_BR_EXAMPLE,
        "tags": ["ton", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **ARB_PRODUCTS, **TON_PRODUCTS}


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
for path, p in ALL_PRODUCTS.items():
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


async def _run_arb(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/arbitrum-tvl-protocols")
async def v1_arbitrum_tvl_protocols() -> JSONResponse:
    return await _run_arb(arbitrum_tvl_protocols())


@app.get("/v1/arbitrum-yields-stablecoins")
async def v1_arbitrum_yields_stablecoins() -> JSONResponse:
    return await _run_arb(arbitrum_yields_stablecoins())


@app.get("/v1/arbitrum-ecosystem-brief")
async def v1_arbitrum_ecosystem_brief() -> JSONResponse:
    return await _run_arb(arbitrum_ecosystem_brief())


async def _run_ton(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/ton-tvl-protocols")
async def v1_ton_tvl_protocols() -> JSONResponse:
    return await _run_ton(ton_tvl_protocols())


@app.get("/v1/ton-yields-stablecoins")
async def v1_ton_yields_stablecoins() -> JSONResponse:
    return await _run_ton(ton_yields_stablecoins())


@app.get("/v1/ton-ecosystem-brief")
async def v1_ton_ecosystem_brief() -> JSONResponse:
    return await _run_ton(ton_ecosystem_brief())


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
        "arbitrum_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in ARB_PRODUCTS.items()},
        "ton_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in TON_PRODUCTS.items()},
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
            for path, p in ALL_PRODUCTS.items()
        ],
        "free": {"root": f"{base}/", "health": f"{base}/health", "discovery": f"{base}/.well-known/x402", "openapi": f"{base}/openapi.json"},
        "facilitator": {"baseUrl": FACILITATOR_URL, "kinds": [{"x402Version": 2, "scheme": "exact", "network": NETWORK}]},
        "mcp": {
            "note": "HTTP x402 endpoints; MCP clients can wrap each GET as a paid tool.",
            "tools": [
                {"name": path.strip("/").replace("/", "_").replace("-", "_"), "endpoint": f"{base}{path}", "method": "GET", "price_usdc": p["usd"], "inputSchema": {"type": "object", **p["schema"]}}
                for path, p in ALL_PRODUCTS.items()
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
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Arbitrum Ecosystem Intel]" for path, p in ARB_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [TON Ecosystem Intel]" for path, p in TON_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
