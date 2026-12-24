"""Base Ecosystem TVL, Stablecoin Flows & x402 Agent Economy Intel - x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""


from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from baseeco import base_ecosystem_brief, base_tvl_protocols, base_yields_stablecoins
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
DEFAULT_PUBLIC_BASE_URL = "https://base-ecosystem-intel.onrender.com"
PORT = int(os.getenv("PORT", "8421"))

SERVICE_NAME = "Base Ecosystem TVL, Stablecoin Flows & x402 Agent Economy Intel"
SERVICE_DESCRIPTION = (
    "x402-paid Base ecosystem intelligence for agents, from free public APIs: DefiLlama chains (Base TVL, global TVL rank, share "
    "of all DeFi TVL), DefiLlama protocols (top Base DeFi protocols by Base TVL, 1d/7d change, category, HHI concentration and "
    "top-3 share), DefiLlama stablecoins (Base stablecoin supply breakdown: USDC, USDbC, DAI, EURC, USDT, USDe and more, 1d/7d/30d "
    "flows, USDC dominance), DefiLlama yields (top Base pools with TVL >= $1M across Morpho, Aave, Aerodrome, Uniswap and others), "
    "Base mainnet JSON-RPC (live block height and gas price, ERC-20 transfer cost in USD) and the PayAI x402 Bazaar discovery index "
    "(count of indexed x402 resources). Returns a structured Base ecosystem brief with an agent_brief paragraph. "
    "No query parameters required. Pay per call in USDC on Base."
)

DATA_SOURCES = [
    "DefiLlama chains: https://api.llama.fi/v2/chains (Base TVL, global rank, share)",
    "DefiLlama protocols: https://api.llama.fi/protocols (Base TVL per protocol, category, 1d/7d change)",
    "DefiLlama stablecoins: https://stablecoins.llama.fi/stablecoins?includePrices=true (Base stablecoin supply)",
    "DefiLlama yields: https://yields.llama.fi/pools (Base yield pools)",
    "Base mainnet JSON-RPC: https://mainnet.base.org (fallback https://base-rpc.publicnode.com)",
    "DefiLlama coins: https://coins.llama.fi/prices/current/coingecko:ethereum (ETH/USD; Coinbase spot fallback)",
    "PayAI Bazaar discovery: https://facilitator.payai.network/discovery/resources?limit=1 (pagination.total)",
]

_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T06:10:41+00:00',
 'sources_ok': ['base_gas', 'chains', 'eth_price', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'base_chain': {'base_tvl_usd': 4064113412.92,
                'global_tvl_rank': 2,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 59862525365.58,
                'share_of_all_defi_tvl_pct': 6.789,
                'chains_ranked_above': [{'chain': 'Ethereum', 'tvl_usd': 32749428654.73}],
                'chains_ranked_below': [{'chain': 'Solana', 'tvl_usd': 4056603603.95},
                                        {'chain': 'Tron', 'tvl_usd': 3974127500.93}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32749428654.73},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4064113412.92},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4056603603.95},
                                {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3974127500.93},
                                {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3629596551.13}]},
 'base_defi': {'base_defi_protocols_count': 730,
               'sum_base_defi_protocol_tvl_usd': 6183360997.62,
               'top_protocols': [{'rank': 1,
                                  'protocol': 'Morpho Blue',
                                  'slug': 'morpho-blue',
                                  'category': 'Lending',
                                  'parent_protocol': 'parent#morpho',
                                  'base_tvl_usd': 2871856196.27,
                                  'share_of_base_defi_pct': 46.44,
                                  'tvl_change_1d_pct': -0.06,
                                  'tvl_change_7d_pct': 3.53,
                                  'overlaps_underlying': False},
                                 {'rank': 2,
                                  'protocol': 'Steakhouse Financial',
                                  'slug': 'steakhouse-financial',
                                  'category': 'Risk Curators',
                                  'parent_protocol': None,
                                  'base_tvl_usd': 949386688.85,
                                  'share_of_base_defi_pct': 15.35,
                                  'tvl_change_1d_pct': 2.01,
                                  'tvl_change_7d_pct': 4.88,
                                  'overlaps_underlying': True},
                                 {'rank': 3,
                                  'protocol': 'Gauntlet',
                                  'slug': 'gauntlet',
                                  'category': 'Risk Curators',
                                  'parent_protocol': None,
                                  'base_tvl_usd': 563391173.05,
                                  'share_of_base_defi_pct': 9.11,
                                  'tvl_change_1d_pct': 0.18,
                                  'tvl_change_7d_pct': 4.12,
                                  'overlaps_underlying': True},
                                 {'rank': 4,
                                  'protocol': 'Aave V3',
                                  'slug': 'aave-v3',
                                  'category': 'Lending',
                                  'parent_protocol': 'parent#aave',
                                  'base_tvl_usd': 380469060.14,
                                  'share_of_base_defi_pct': 6.15,
                                  'tvl_change_1d_pct': 0.89,
                                  'tvl_change_7d_pct': 5.88,
                                  'overlaps_underlying': False},
                                 {'rank': 5,
                                  'protocol': 'Uniswap V3',
                                  'slug': 'uniswap-v3',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#uniswap',
                                  'base_tvl_usd': 244887346.4,
                                  'share_of_base_defi_pct': 3.96,
                                  'tvl_change_1d_pct': -0.26,
                                  'tvl_change_7d_pct': 8.27,
                                  'overlaps_underlying': False}],
               'concentration': {'hhi': 2541.5,
                                 'hhi_label': 'highly_concentrated',
                                 'top3_share_pct': 70.91,
                                 'leader': 'Morpho Blue',
                                 'leader_share_pct': 46.44,
                                 'basis': 'share of summed Base TVL across DeFi protocols (excludes CEX/Bridge '
                                          'categories)'},
               'tvl_weighted_change_1d_pct': 0.59,
               'tvl_weighted_change_7d_pct': 4.7,
               'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                              'momentum proxy.',
               'category_breakdown': [{'category': 'Lending', 'base_tvl_usd': 3361006728.05, 'share_pct': 54.36},
                                      {'category': 'Risk Curators', 'base_tvl_usd': 1656148252.39, 'share_pct': 26.78},
                                      {'category': 'Dexs', 'base_tvl_usd': 647176799.88, 'share_pct': 10.47},
                                      {'category': 'Onchain Capital Allocator',
                                       'base_tvl_usd': 200007115.44,
                                       'share_pct': 3.23},
                                      {'category': 'Yield Aggregator', 'base_tvl_usd': 53153969.55, 'share_pct': 0.86}],
               'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'base_tvl_usd': 234063847.73},
                                    {'protocol': 'Bybit', 'category': 'CEX', 'base_tvl_usd': 135080608.34},
                                    {'protocol': 'Gate', 'category': 'CEX', 'base_tvl_usd': 111074207.79},
                                    {'protocol': 'KuCoin', 'category': 'CEX', 'base_tvl_usd': 93880587.83},
                                    {'protocol': 'Bitget', 'category': 'CEX', 'base_tvl_usd': 77666747.57}]},
 'base_network': {'block_number': 74511331,
                  'gas_price_wei': 6000000,
                  'gas_price_gwei': 0.006,
                  'erc20_transfer_gas_units': 65000,
                  'erc20_transfer_cost_eth': 3.9e-07,
                  'erc20_transfer_cost_usd': 0.000601,
                  'eth_price_usd': 1541.3976271000001,
                  'eth_price_source': 'defillama_coins',
                  'rpc': 'base_rpc_mainnet_base_org',
                  'note': 'L2 execution cost only; Base L1 data fee is extra and usually small.'},
 'summary': 'Base chain TVL is $4.06B, rank #2 of 426 chains (6.789% of all-chain DeFi TVL). Top Base DeFi protocols: '
            'Morpho Blue $2.87B, Steakhouse Financial $949.4M, Gauntlet $563.4M. Top-3 share 70.91%, HHI 2541.5 '
            '(highly_concentrated); TVL-weighted protocol change +0.59% 1d / +4.70% 7d. Base block 74511331, gas 0.006 '
            'gwei, ERC-20 transfer ~$0.000601.'}

_YS_EXAMPLE: dict = {'as_of': '2026-12-24T06:10:42+00:00',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'base_stablecoins': {'total_base_stablecoin_supply_usd': 5170523432.82,
                      'total_change_1d_pct': 0.48,
                      'total_change_7d_pct': 2.17,
                      'total_change_30d_pct': 5.81,
                      'net_flow_1d_usd': 24905325.11,
                      'net_flow_7d_usd': 109765124.47,
                      'usd_pegged_supply_usd': 5087886487.94,
                      'stablecoins_tracked': 109,
                      'usdc_dominance_pct': 81.88,
                      'featured': {'USDC': {'symbol': 'USDC',
                                            'name': 'USD Coin',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9997938386999999,
                                            'supply_usd': 4233666942.68,
                                            'share_pct': 81.88,
                                            'change_1d_pct': 0.68,
                                            'change_7d_pct': 2.45,
                                            'change_30d_pct': -1.2},
                                   'USDBC': {'symbol': 'USDBC',
                                             'supply_usd': 0.0,
                                             'note': 'not tracked on Base by DefiLlama'},
                                   'DAI': {'symbol': 'DAI',
                                           'supply_usd': 0.0,
                                           'note': 'not tracked on Base by DefiLlama'},
                                   'EURC': {'symbol': 'EURC',
                                            'name': 'EURC',
                                            'peg_type': 'peggedEUR',
                                            'price_usd': 1.068058467025037,
                                            'supply_usd': 53229697.73,
                                            'share_pct': 1.03,
                                            'change_1d_pct': -1.71,
                                            'change_7d_pct': 2.41,
                                            'change_30d_pct': -1.99},
                                   'USDT': {'symbol': 'USDT',
                                            'name': 'Tether',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.99882,
                                            'supply_usd': 70198.58,
                                            'share_pct': 0.0,
                                            'change_1d_pct': 0.04,
                                            'change_7d_pct': 0.2,
                                            'change_30d_pct': 7.76},
                                   'USDE': {'symbol': 'USDe',
                                            'name': 'Ethena USDe',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9997139334999999,
                                            'supply_usd': 254043264.05,
                                            'share_pct': 4.91,
                                            'change_1d_pct': -1.36,
                                            'change_7d_pct': 3.97,
                                            'change_30d_pct': 292.98}},
                      'top_stablecoins': [{'symbol': 'USDC',
                                           'name': 'USD Coin',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9997938386999999,
                                           'supply_usd': 4233666942.68,
                                           'share_pct': 81.88,
                                           'change_1d_pct': 0.68,
                                           'change_7d_pct': 2.45,
                                           'change_30d_pct': -1.2},
                                          {'symbol': 'OUSD',
                                           'name': 'Open USD',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9991771150441554,
                                           'supply_usd': 301287826.36,
                                           'share_pct': 5.83,
                                           'change_1d_pct': -1.15,
                                           'change_7d_pct': -0.33,
                                           'change_30d_pct': 219.5},
                                          {'symbol': 'USDe',
                                           'name': 'Ethena USDe',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9997139334999999,
                                           'supply_usd': 254043264.05,
                                           'share_pct': 4.91,
                                           'change_1d_pct': -1.36,
                                           'change_7d_pct': 3.97,
                                           'change_30d_pct': 292.98},
                                          {'symbol': 'rwaUSDi',
                                           'name': 'Multipli rwaUSDi',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9997938386999999,
                                           'supply_usd': 112904019.58,
                                           'share_pct': 2.18,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.44,
                                           'change_30d_pct': -31.76},
                                          {'symbol': 'cgUSD',
                                           'name': 'Cygnus Finance Global USD',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9728895407871135,
                                           'supply_usd': 74191622.21,
                                           'share_pct': 1.43,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0},
                                          {'symbol': 'EURC',
                                           'name': 'EURC',
                                           'peg_type': 'peggedEUR',
                                           'price_usd': 1.068058467025037,
                                           'supply_usd': 53229697.73,
                                           'share_pct': 1.03,
                                           'change_1d_pct': -1.71,
                                           'change_7d_pct': 2.41,
                                           'change_30d_pct': -1.99}],
                      'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'base_yields': {'min_pool_tvl_usd': 1000000.0,
                 'base_pools_total': 2289,
                 'base_pools_above_min_tvl': 199,
                 'top_pools_by_tvl': [{'project': 'morpho-blue',
                                       'symbol': 'CBBTC',
                                       'pool_meta': None,
                                       'pool_id': '7d33d57d-36dc-414b-9538-22a223250468',
                                       'tvl_usd': 1849186943.0,
                                       'apy_pct': 0.0,
                                       'apy_base_pct': 0.0,
                                       'apy_reward_pct': None,
                                       'apy_mean_30d_pct': 0.0,
                                       'stablecoin': False,
                                       'il_risk': 'no'},
                                      {'project': 'morpho-blue',
                                       'symbol': 'SIRLOINUSDC',
                                       'pool_meta': None,
                                       'pool_id': '8276be38-acc6-4005-ab0d-62680f49f4df',
                                       'tvl_usd': 400075935.0,
                                       'apy_pct': 5.309,
                                       'apy_base_pct': 3.038,
                                       'apy_reward_pct': 2.271,
                                       'apy_mean_30d_pct': 4.92,
                                       'stablecoin': True,
                                       'il_risk': 'no'},
                                      {'project': 'morpho-blue',
                                       'symbol': 'STEAKUSDC',
                                       'pool_meta': None,
                                       'pool_id': 'ba68527f-8ec2-4c55-827a-8f4673ae047c',
                                       'tvl_usd': 297043511.0,
                                       'apy_pct': 4.293,
                                       'apy_base_pct': 4.293,
                                       'apy_reward_pct': None,
                                       'apy_mean_30d_pct': 4.529,
                                       'stablecoin': True,
                                       'il_risk': 'no'},
                                      {'project': 'morpho-blue',
                                       'symbol': 'GTUSDCP',
                                       'pool_meta': None,
                                       'pool_id': 'e0672197-9f3e-4414-bca5-e6b4c90aa469',
                                       'tvl_usd': 262633336.0,
                                       'apy_pct': 4.293,
                                       'apy_base_pct': 4.293,
                                       'apy_reward_pct': None,
                                       'apy_mean_30d_pct': 4.461,
                                       'stablecoin': True,
                                       'il_risk': 'no'},
                                      {'project': 'morpho-blue',
                                       'symbol': 'USDE',
                                       'pool_meta': None,
                                       'pool_id': '2d3b68a8-33d3-47e0-a4c0-0bafef4b01d5',
                                       'tvl_usd': 256538343.0,
                                       'apy_pct': 4.75,
                                       'apy_base_pct': 0.0,
                                       'apy_reward_pct': 4.75,
                                       'apy_mean_30d_pct': 4.775,
                                       'stablecoin': True,
                                       'il_risk': 'no'}],
                 'top_stablecoin_pools_by_apy': [{'project': 'harvest-finance',
                                                  'symbol': 'USDC',
                                                  'pool_meta': '40 Acres',
                                                  'pool_id': '062ba2ef-c132-4989-8e67-0ea2ebd37888',
                                                  'tvl_usd': 1453637.0,
                                                  'apy_pct': 20.7,
                                                  'apy_base_pct': 20.7,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 24.166,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'veranta',
                                                  'symbol': 'USDC',
                                                  'pool_meta': 'vault',
                                                  'pool_id': 'ae3397ed-1f0f-4aa4-ab62-44413ea8cd9e',
                                                  'tvl_usd': 9052962.0,
                                                  'apy_pct': 15.982,
                                                  'apy_base_pct': 15.982,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 18.523,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'morpho-blue',
                                                  'symbol': 'NOONECOUSDC',
                                                  'pool_meta': None,
                                                  'pool_id': '89c36167-17ae-571a-8adf-fca819b3a600',
                                                  'tvl_usd': 3976851.0,
                                                  'apy_pct': 9.339,
                                                  'apy_base_pct': 6.362,
                                                  'apy_reward_pct': 2.977,
                                                  'apy_mean_30d_pct': 9.438,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'morpho-blue',
                                                  'symbol': 'RE7VENICEUSDC',
                                                  'pool_meta': None,
                                                  'pool_id': 'ca125e22-b9c3-5422-b8e2-49e104121f77',
                                                  'tvl_usd': 12859480.0,
                                                  'apy_pct': 9.209,
                                                  'apy_base_pct': 4.495,
                                                  'apy_reward_pct': 4.714,
                                                  'apy_mean_30d_pct': 11.16,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'morpho-blue',
                                                  'symbol': 'BITMXNBP',
                                                  'pool_meta': None,
                                                  'pool_id': '0fce1c82-7429-451f-a41f-301fb9b28075',
                                                  'tvl_usd': 3205615.0,
                                                  'apy_pct': 9.052,
                                                  'apy_base_pct': 0.935,
                                                  'apy_reward_pct': 8.117,
                                                  'apy_mean_30d_pct': 9.72,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'}],
                 'tvl_weighted_stablecoin_apy_pct': 4.776,
                 'best_stablecoin_pool': {'project': 'harvest-finance',
                                          'symbol': 'USDC',
                                          'pool_meta': '40 Acres',
                                          'pool_id': '062ba2ef-c132-4989-8e67-0ea2ebd37888',
                                          'tvl_usd': 1453637.0,
                                          'apy_pct': 20.7,
                                          'apy_base_pct': 20.7,
                                          'apy_reward_pct': None,
                                          'apy_mean_30d_pct': 24.166,
                                          'stablecoin': True,
                                          'il_risk': 'no'},
                 'projects': [{'project': 'morpho-blue',
                               'pools_above_min_tvl': 65,
                               'tvl_usd': 4214586338.0,
                               'best_stable_apy_pct': 9.339},
                              {'project': 'aave-v3',
                               'pools_above_min_tvl': 9,
                               'tvl_usd': 378940660.0,
                               'best_stable_apy_pct': 3.457},
                              {'project': 'uniswap-v3',
                               'pools_above_min_tvl': 22,
                               'tvl_usd': 144802281.0,
                               'best_stable_apy_pct': 1.228},
                              {'project': 'midas-rwa',
                               'pools_above_min_tvl': 1,
                               'tvl_usd': 103793747.0,
                               'best_stable_apy_pct': 6.54},
                              {'project': 'aero-slipstream',
                               'pools_above_min_tvl': 21,
                               'tvl_usd': 66576286.0,
                               'best_stable_apy_pct': None},
                              {'project': 'gauntlet',
                               'pools_above_min_tvl': 1,
                               'tvl_usd': 34585678.0,
                               'best_stable_apy_pct': 5.324}]},
 'summary': 'Base stablecoin supply $5.17B (+0.48% 1d, +2.17% 7d); USDC dominance 81.88%. Featured: USDC $4.23B, USDBC '
            '$0, DAI $0, EURC $53.2M, USDT $70.2k. 199 Base pools with TVL >= $1M; TVL-weighted stablecoin APY 4.776%; '
            'best stablecoin pool harvest-finance USDC at 20.7% APY ($1.5M).'}

_BR_EXAMPLE: dict = {'as_of': '2026-12-24T06:10:42+00:00',
 'sources_ok': ['base_gas', 'chains', 'eth_price', 'payai_bazaar', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 5170523432.82,
                   'stablecoin_change_1d_pct': 0.48,
                   'stablecoin_change_7d_pct': 2.17,
                   'net_flow_7d_usd': 109765124.47,
                   'protocol_tvl_weighted_change_7d_pct': 4.7,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else flat'},
 'base_chain': {'base_tvl_usd': 4064113412.92,
                'global_tvl_rank': 2,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 59862525365.58,
                'share_of_all_defi_tvl_pct': 6.789,
                'chains_ranked_above': [{'chain': 'Ethereum', 'tvl_usd': 32749428654.73}],
                'chains_ranked_below': [{'chain': 'Solana', 'tvl_usd': 4056603603.95},
                                        {'chain': 'Tron', 'tvl_usd': 3974127500.93}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32749428654.73},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4064113412.92},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4056603603.95},
                                {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3974127500.93},
                                {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3629596551.13}]},
 'top_protocols': {'leader': 'Morpho Blue',
                   'leader_share_pct': 46.44,
                   'top3_share_pct': 70.91,
                   'hhi': 2541.5,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'Morpho Blue',
                             'category': 'Lending',
                             'base_tvl_usd': 2871856196.27,
                             'share_of_base_defi_pct': 46.44,
                             'tvl_change_7d_pct': 3.53},
                            {'protocol': 'Steakhouse Financial',
                             'category': 'Risk Curators',
                             'base_tvl_usd': 949386688.85,
                             'share_of_base_defi_pct': 15.35,
                             'tvl_change_7d_pct': 4.88},
                            {'protocol': 'Gauntlet',
                             'category': 'Risk Curators',
                             'base_tvl_usd': 563391173.05,
                             'share_of_base_defi_pct': 9.11,
                             'tvl_change_7d_pct': 4.12},
                            {'protocol': 'Aave V3',
                             'category': 'Lending',
                             'base_tvl_usd': 380469060.14,
                             'share_of_base_defi_pct': 6.15,
                             'tvl_change_7d_pct': 5.88},
                            {'protocol': 'Uniswap V3',
                             'category': 'Dexs',
                             'base_tvl_usd': 244887346.4,
                             'share_of_base_defi_pct': 3.96,
                             'tvl_change_7d_pct': 8.27}]},
 'stablecoins': {'total_base_stablecoin_supply_usd': 5170523432.82,
                 'total_change_1d_pct': 0.48,
                 'total_change_7d_pct': 2.17,
                 'usdc_dominance_pct': 81.88,
                 'featured': {'USDC': 4233666942.68,
                              'USDBC': 0.0,
                              'DAI': 0.0,
                              'EURC': 53229697.73,
                              'USDT': 70198.58,
                              'USDE': 254043264.05}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 4.776,
                'best_stablecoin_pool': {'project': 'harvest-finance',
                                         'symbol': 'USDC',
                                         'pool_meta': '40 Acres',
                                         'pool_id': '062ba2ef-c132-4989-8e67-0ea2ebd37888',
                                         'tvl_usd': 1453637.0,
                                         'apy_pct': 20.7,
                                         'apy_base_pct': 20.7,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 24.166,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'harvest-finance',
                                                 'symbol': 'USDC',
                                                 'pool_meta': '40 Acres',
                                                 'pool_id': '062ba2ef-c132-4989-8e67-0ea2ebd37888',
                                                 'tvl_usd': 1453637.0,
                                                 'apy_pct': 20.7,
                                                 'apy_base_pct': 20.7,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 24.166,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'veranta',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'vault',
                                                 'pool_id': 'ae3397ed-1f0f-4aa4-ab62-44413ea8cd9e',
                                                 'tvl_usd': 9052962.0,
                                                 'apy_pct': 15.982,
                                                 'apy_base_pct': 15.982,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 18.523,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'morpho-blue',
                                                 'symbol': 'NOONECOUSDC',
                                                 'pool_meta': None,
                                                 'pool_id': '89c36167-17ae-571a-8adf-fca819b3a600',
                                                 'tvl_usd': 3976851.0,
                                                 'apy_pct': 9.339,
                                                 'apy_base_pct': 6.362,
                                                 'apy_reward_pct': 2.977,
                                                 'apy_mean_30d_pct': 9.438,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'morpho-blue',
                                      'symbol': 'CBBTC',
                                      'pool_meta': None,
                                      'pool_id': '7d33d57d-36dc-414b-9538-22a223250468',
                                      'tvl_usd': 1849186943.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'morpho-blue',
                                      'symbol': 'SIRLOINUSDC',
                                      'pool_meta': None,
                                      'pool_id': '8276be38-acc6-4005-ab0d-62680f49f4df',
                                      'tvl_usd': 400075935.0,
                                      'apy_pct': 5.309,
                                      'apy_base_pct': 3.038,
                                      'apy_reward_pct': 2.271,
                                      'apy_mean_30d_pct': 4.92,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'morpho-blue',
                                      'symbol': 'STEAKUSDC',
                                      'pool_meta': None,
                                      'pool_id': 'ba68527f-8ec2-4c55-827a-8f4673ae047c',
                                      'tvl_usd': 297043511.0,
                                      'apy_pct': 4.293,
                                      'apy_base_pct': 4.293,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 4.529,
                                      'stablecoin': True,
                                      'il_risk': 'no'}]},
 'base_network': {'block_number': 74511331,
                  'gas_price_wei': 6000000,
                  'gas_price_gwei': 0.006,
                  'erc20_transfer_gas_units': 65000,
                  'erc20_transfer_cost_eth': 3.9e-07,
                  'erc20_transfer_cost_usd': 0.000601,
                  'eth_price_usd': 1541.3976271000001,
                  'eth_price_source': 'defillama_coins',
                  'rpc': 'base_rpc_mainnet_base_org',
                  'note': 'L2 execution cost only; Base L1 data fee is extra and usually small.'},
 'x402_agent_economy': {'source': 'https://facilitator.payai.network/discovery/resources?limit=1',
                        'payai_bazaar_indexed_resources': 24686,
                        'x402_version': 1,
                        'note': 'pagination.total across the PayAI Bazaar discovery index (all networks).'},
 'agent_brief': 'Base holds $4.06B TVL, #2 among 426 chains (6.789% of all DeFi TVL). Base stablecoin supply is $5.17B '
                '(+0.48% 1d, +2.17% 7d), signalling inflows; USDC dominance 81.88%. Morpho Blue leads Base DeFi with '
                '46.44% share (top-3 70.91%, HHI 2541.5, highly_concentrated). TVL-weighted Base stablecoin APY is '
                '4.776%, with harvest-finance USDC best at 20.7% ($1.5M TVL). Base gas is 0.006 gwei at block 74511331 '
                '(~$0.000601 per ERC-20 transfer). The PayAI x402 Bazaar indexes 24,686 paid resources, showing the '
                'scale of the agent payment economy. Informational only; not financial advice.'}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/base-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Base ecosystem size and structure: live Base chain TVL, global TVL rank and share of all DeFi TVL; "
            "top Base DeFi protocols by Base TVL with category, 1d/7d change and share; protocol concentration (HHI + top-3 share) "
            "and category breakdown; live Base block height and gas price (gwei) with estimated ERC-20 transfer cost in USD. "
            "sources_ok / upstream_errors report fallbacks. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _TVL_EXAMPLE,
        "tags": ["base", "tvl", "defi", "protocols", "gas"],
    },
    "/v1/base-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Base stablecoin flows and yields: live Base stablecoin supply breakdown (USDC, USDbC, DAI, EURC, "
            "USDT, USDe and others) with total supply, 1d/7d/30d change, net flows and USDC dominance; top Base DeFi yield pools "
            "(Morpho, Aave V3, Aerodrome, Uniswap V3 and others, TVL >= $1M) by TVL and top stablecoin pools by APY, plus "
            "per-project rollups. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _YS_EXAMPLE,
        "tags": ["base", "stablecoins", "yields", "flows"],
    },
    "/v1/base-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Base ecosystem call: structured agent brief combining Base TVL rank and top protocols, stablecoin "
            "supply and capital-flow signal, top Base yield pools, live Base gas, and live PayAI x402 Bazaar agent-economy stats "
            "(indexed x402 resource count), with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _BR_EXAMPLE,
        "tags": ["base", "ecosystem", "x402", "brief", "agent"],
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


@app.get("/v1/base-yields-stablecoins")
async def v1_base_yields_stablecoins() -> JSONResponse:
    return await _guard(base_yields_stablecoins())


@app.get("/v1/base-tvl-protocols")
async def v1_base_tvl_protocols() -> JSONResponse:
    return await _guard(base_tvl_protocols())


@app.get("/v1/base-ecosystem-brief")
async def v1_base_ecosystem_brief() -> JSONResponse:
    return await _guard(base_ecosystem_brief())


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
            "GET /v1/base-yields-stablecoins": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/base-tvl-protocols": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/base-ecosystem-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }


