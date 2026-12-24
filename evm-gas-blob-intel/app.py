"""EVM Gas, Blob Fee & L2 Sequencer Cost Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import execution_cost_brief, l1_gas_blobs, l2_fee_comparison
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
DEFAULT_PUBLIC_BASE_URL = "https://evm-gas-blob-intel.onrender.com"
PORT = int(os.getenv("PORT", "8417"))

SERVICE_NAME = "EVM Gas, Blob Fee & L2 Sequencer Cost Intel"
SERVICE_DESCRIPTION = (
    "x402-paid EVM gas intelligence for agents, from free public JSON-RPC endpoints (Ethereum, Base, Arbitrum, Optimism, "
    "Polygon; multiple fallback RPCs per chain) and Coinbase / CoinPaprika / CoinGecko ETH and POL USD prices: live Ethereum L1 "
    "base fee, priority fee percentiles (p10-p90), EIP-4844 blob base fee and blob utilization, and estimated USD cost of an ETH "
    "transfer (21k gas), ERC-20 transfer (65k gas) and Uniswap v3 swap (150k gas); live gas price, base / priority fee and "
    "estimated transfer / swap USD cost (incl. L1 data fees on OP Stack and Arbitrum) across Base, Arbitrum, Optimism and Polygon, "
    "ranked cheapest first; and an execution-cost brief recommending the cheapest chain, the L1-vs-L2 savings multiple and the "
    "execution-timing regime (low / normal / congested). No query parameters required. Pay per call in USDC on Base."
)

_L2_SCHEMA = {
    "chains": {"type": "string", "description": "Optional comma-separated L2 filter: base, arbitrum, optimism, polygon (aliases arb, op, pol, matic). Omitted = all four"},
}
_BRIEF_SCHEMA = {
    "operation": {"type": "string", "enum": ["swap", "erc20_transfer", "eth_transfer"], "default": "swap",
                  "description": "Operation to price: swap (150k gas), erc20_transfer (65k gas) or eth_transfer (21k gas)"},
}

_L1_EXAMPLE = {'as_of': '2026-12-24T03:49:44+00:00',
 'chain': 'ethereum',
 'name': 'Ethereum',
 'chain_id': 1,
 'native': 'ETH',
 'type': 'L1',
 'block_number': 26697657,
 'block_timestamp': 1798084175,
 'rpc': 'https://ethereum-rpc.publicnode.com',
 'base_fee_wei': 65736495,
 'base_fee_gwei': 0.065736,
 'latest_block_base_fee_gwei': 0.064818,
 'priority_fee_gwei': {'p10': 0.0, 'p25': 0.000565, 'p50': 0.008529, 'p75': 0.039344, 'p90': 0.337788},
 'suggested_priority_fee_gwei': 0.008529,
 'gas_price_gwei': 0.064818,
 'effective_gas_price_gwei': 0.074265,
 'avg_block_gas_used_ratio_10': 0.4814,
 'priority_fee_window_blocks': 10,
 'base_fee_stats_gwei': {'window_blocks': 121, 'min': 0.06337, 'median': 0.077362, 'max': 0.094618, 'current_percentile_in_window': 4.2},
 'blob_market': {'blob_base_fee_wei': 4043795,
                 'blob_base_fee_gwei': 0.004044,
                 'blob_gas_used_ratio_latest_block': 0.3333,
                 'blob_gas_used_ratio_avg_10': 0.1905,
                 'latest_block_blob_gas_used': 917504,
                 'latest_block_excess_blob_gas': 177449494,
                 'blob_base_fee_trend_10_blocks': 'flat',
                 'est_cost_per_blob_usd': 0.00080889},
 'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                      'execution_fee_native': 1.559571e-06,
                                      'execution_fee_usd': 0.00238011,
                                      'total_native': 1.559571e-06,
                                      'total_usd': 0.00238011},
                     'erc20_transfer': {'gas_units': 65000,
                                        'execution_fee_native': 4.827245e-06,
                                        'execution_fee_usd': 0.007367,
                                        'total_native': 4.827245e-06,
                                        'total_usd': 0.007367},
                     'swap': {'gas_units': 150000,
                              'execution_fee_native': 1.1139796e-05,
                              'execution_fee_usd': 0.017,
                              'total_native': 1.1139796e-05,
                              'total_usd': 0.017}},
 'execution_timing_regime': 'low',
 'timing_advice': 'good time to execute on L1',
 'prices_usd': {'ETH': 1526.13},
 'sources': {'rpc': 'https://ethereum-rpc.publicnode.com',
             'eth_price': 'coinbase:ETH-USD',
             'stale_cache': False,
             'rpc_fallback_errors': [],
             'price_errors': []},
 'summary': 'Ethereum L1 base fee 0.065736 gwei, suggested priority fee 0.008529 gwei; blob base fee 0.004044 gwei (flat). Est. cost: ETH '
            'transfer $0.00238011, ERC-20 transfer $0.007367, Uniswap v3 swap $0.017. Regime: low.',
 'methodology': 'base_fee_gwei = next-block base fee from eth_feeHistory; priority fee percentiles (p10/p25/p50/p75/p90) are medians of '
                'the feeHistory reward percentiles across the last 10 blocks. effective gas price = base fee + p50 priority fee. Blob base '
                'fee from eth_blobBaseFee (feeHistory baseFeePerBlobGas fallback); blob utilization = blobGasUsed / target per block. '
                'Costs: 21,000 gas ETH transfer, 65,000 gas ERC-20 transfer, 150,000 gas Uniswap v3 swap x effective gas price x ETH/USD. '
                'Regime uses the base fee level, its percentile over the last ~120 blocks and block fullness.'}
_L2_EXAMPLE = {'as_of': '2026-12-24T03:49:45+00:00',
 'filters': {'chains': ['base', 'arbitrum', 'optimism', 'polygon']},
 'prices_usd': {'ETH': 1526.13, 'POL': 0.05623},
 'cheapest_chain': {'eth_transfer': 'optimism', 'erc20_transfer': 'optimism', 'swap': 'optimism'},
 'ranked_by_swap_cost': [{'chain': 'optimism',
                          'name': 'OP Mainnet',
                          'chain_id': 10,
                          'native': 'ETH',
                          'type': 'L2 (OP Stack)',
                          'block_number': 161242703,
                          'block_timestamp': 1798084183,
                          'rpc': 'https://mainnet.optimism.io',
                          'base_fee_wei': 10067,
                          'base_fee_gwei': 1e-05,
                          'latest_block_base_fee_gwei': 1e-05,
                          'priority_fee_gwei': {'p10': 1e-06, 'p25': 1e-06, 'p50': 5e-06, 'p75': 5e-06, 'p90': 0.002503},
                          'suggested_priority_fee_gwei': 0.001,
                          'gas_price_gwei': 0.00101,
                          'effective_gas_price_gwei': 0.00101,
                          'avg_block_gas_used_ratio_10': 0.4672,
                          'native_token_usd': 1526.13,
                          'l1_data_fee': {'available': True,
                                          'method': 'OP Stack GasPriceOracle (Fjord formula, estimate)',
                                          'l1_base_fee_gwei': 0.072937,
                                          'base_fee_scalar': 5227,
                                          'l1_blob_base_fee_gwei': 0.004325,
                                          'blob_base_fee_scalar': 1014213,
                                          'est_swap_l1_data_fee_wei': 2586771345.0},
                          'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                                               'execution_fee_native': 2.1211e-08,
                                                               'execution_fee_usd': 3.237e-05,
                                                               'l1_data_fee_native': 1.357e-09,
                                                               'l1_data_fee_usd': 2.07e-06,
                                                               'total_native': 2.2568e-08,
                                                               'total_usd': 3.444e-05},
                                              'erc20_transfer': {'gas_units': 65000,
                                                                 'execution_fee_native': 6.5654e-08,
                                                                 'execution_fee_usd': 0.0001002,
                                                                 'l1_data_fee_native': 1.603e-09,
                                                                 'l1_data_fee_usd': 2.45e-06,
                                                                 'total_native': 6.7257e-08,
                                                                 'total_usd': 0.00010264},
                                              'swap': {'gas_units': 150000,
                                                       'execution_fee_native': 1.5151e-07,
                                                       'execution_fee_usd': 0.00023122,
                                                       'l1_data_fee_native': 2.587e-09,
                                                       'l1_data_fee_usd': 3.95e-06,
                                                       'total_native': 1.54097e-07,
                                                       'total_usd': 0.00023517}},
                          'stale_cache': False,
                          'rpc_fallback_errors': [],
                          'rank_by_operation': {'eth_transfer': 1, 'erc20_transfer': 1, 'swap': 1}},
                         {'chain': 'base',
                          'name': 'Base',
                          'chain_id': 8453,
                          'native': 'ETH',
                          'type': 'L2 (OP Stack)',
                          'block_number': 74469046,
                          'block_timestamp': 1798084184,
                          'rpc': 'https://mainnet.base.org',
                          'base_fee_wei': 5000000,
                          'base_fee_gwei': 0.005,
                          'latest_block_base_fee_gwei': 0.005,
                          'priority_fee_gwei': {'p10': 0.0005, 'p25': 0.001, 'p50': 0.001118, 'p75': 0.002, 'p90': 0.0055},
                          'suggested_priority_fee_gwei': 0.001118,
                          'gas_price_gwei': 0.006,
                          'effective_gas_price_gwei': 0.006118,
                          'avg_block_gas_used_ratio_10': 0.073,
                          'native_token_usd': 1526.13,
                          'l1_data_fee': {'available': True,
                                          'method': 'OP Stack GasPriceOracle (Fjord formula, estimate)',
                                          'l1_base_fee_gwei': 0.07697,
                                          'base_fee_scalar': 2269,
                                          'l1_blob_base_fee_gwei': 0.00391,
                                          'blob_base_fee_scalar': 1055762,
                                          'est_swap_l1_data_fee_wei': 1707543111.0},
                          'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                                               'execution_fee_native': 1.28481e-07,
                                                               'execution_fee_usd': 0.00019608,
                                                               'l1_data_fee_native': 8.96e-10,
                                                               'l1_data_fee_usd': 1.37e-06,
                                                               'total_native': 1.29376e-07,
                                                               'total_usd': 0.00019745},
                                              'erc20_transfer': {'gas_units': 65000,
                                                                 'execution_fee_native': 3.97678e-07,
                                                                 'execution_fee_usd': 0.00060691,
                                                                 'l1_data_fee_native': 1.058e-09,
                                                                 'l1_data_fee_usd': 1.61e-06,
                                                                 'total_native': 3.98736e-07,
                                                                 'total_usd': 0.00060852},
                                              'swap': {'gas_units': 150000,
                                                       'execution_fee_native': 9.17719e-07,
                                                       'execution_fee_usd': 0.00140056,
                                                       'l1_data_fee_native': 1.708e-09,
                                                       'l1_data_fee_usd': 2.61e-06,
                                                       'total_native': 9.19426e-07,
                                                       'total_usd': 0.00140316}},
                          'stale_cache': False,
                          'rpc_fallback_errors': [],
                          'rank_by_operation': {'eth_transfer': 2, 'erc20_transfer': 2, 'swap': 2}},
                         {'chain': 'polygon',
                          'name': 'Polygon PoS',
                          'chain_id': 137,
                          'native': 'POL',
                          'type': 'sidechain / PoS',
                          'block_number': 99585770,
                          'block_timestamp': 1798084183,
                          'rpc': 'https://polygon-bor-rpc.publicnode.com',
                          'base_fee_wei': 247390244066,
                          'base_fee_gwei': 247.390244,
                          'latest_block_base_fee_gwei': 250.0,
                          'priority_fee_gwei': {'p10': 39.375, 'p25': 75.0, 'p50': 75.0, 'p75': 75.0, 'p90': 93.6},
                          'suggested_priority_fee_gwei': 75.0,
                          'gas_price_gwei': 275.0,
                          'effective_gas_price_gwei': 322.390244,
                          'avg_block_gas_used_ratio_10': 0.1087,
                          'native_token_usd': 0.05623,
                          'l1_data_fee': {'available': False, 'note': 'Polygon PoS has no L1 data fee'},
                          'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                                               'execution_fee_native': 0.006770195125,
                                                               'execution_fee_usd': 0.00038069,
                                                               'total_native': 0.006770195125,
                                                               'total_usd': 0.00038069},
                                              'erc20_transfer': {'gas_units': 65000,
                                                                 'execution_fee_native': 0.020955365864,
                                                                 'execution_fee_usd': 0.00117832,
                                                                 'total_native': 0.020955365864,
                                                                 'total_usd': 0.00117832},
                                              'swap': {'gas_units': 150000,
                                                       'execution_fee_native': 0.04835853661,
                                                       'execution_fee_usd': 0.0027192,
                                                       'total_native': 0.04835853661,
                                                       'total_usd': 0.0027192}},
                          'stale_cache': False,
                          'rpc_fallback_errors': [],
                          'rank_by_operation': {'eth_transfer': 3, 'erc20_transfer': 3, 'swap': 3}},
                         {'chain': 'arbitrum',
                          'name': 'Arbitrum One',
                          'chain_id': 42161,
                          'native': 'ETH',
                          'type': 'L2 (Nitro)',
                          'block_number': 536172490,
                          'block_timestamp': 1798084183,
                          'rpc': 'https://arb1.arbitrum.io/rpc',
                          'base_fee_wei': 20016000,
                          'base_fee_gwei': 0.020016,
                          'latest_block_base_fee_gwei': 0.020006,
                          'priority_fee_gwei': {'p10': 0.0, 'p25': 0.0, 'p50': 0.0, 'p75': 0.0, 'p90': 0.0},
                          'suggested_priority_fee_gwei': 0.0,
                          'gas_price_gwei': 0.020016,
                          'effective_gas_price_gwei': 0.020016,
                          'avg_block_gas_used_ratio_10': 0.0443,
                          'native_token_usd': 1526.13,
                          'l1_data_fee': {'available': True,
                                          'method': 'ArbGasInfo.getPricesInWei (per L1 calldata byte, estimate)',
                                          'per_l1_calldata_byte_wei': 29561712,
                                          'l1_base_fee_estimate_gwei': 0.020002},
                          'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                                               'execution_fee_native': 4.20336e-07,
                                                               'execution_fee_usd': 0.00064149,
                                                               'l1_data_fee_native': 3.252e-09,
                                                               'l1_data_fee_usd': 4.96e-06,
                                                               'total_native': 4.23588e-07,
                                                               'total_usd': 0.00064645},
                                              'erc20_transfer': {'gas_units': 65000,
                                                                 'execution_fee_native': 1.30104e-06,
                                                                 'execution_fee_usd': 0.00198556,
                                                                 'l1_data_fee_native': 4.139e-09,
                                                                 'l1_data_fee_usd': 6.32e-06,
                                                                 'total_native': 1.305179e-06,
                                                                 'total_usd': 0.00199187},
                                              'swap': {'gas_units': 150000,
                                                       'execution_fee_native': 3.0024e-06,
                                                       'execution_fee_usd': 0.00458205,
                                                       'l1_data_fee_native': 7.686e-09,
                                                       'l1_data_fee_usd': 1.173e-05,
                                                       'total_native': 3.010086e-06,
                                                       'total_usd': 0.00459378}},
                          'stale_cache': False,
                          'rpc_fallback_errors': [],
                          'rank_by_operation': {'eth_transfer': 4, 'erc20_transfer': 4, 'swap': 4}}],
 'ethereum_l1_reference': {'chain': 'ethereum',
                           'base_fee_gwei': 0.065736,
                           'effective_gas_price_gwei': 0.074265,
                           'estimated_costs_usd': {'eth_transfer': 0.00238011, 'erc20_transfer': 0.007367, 'swap': 0.017}},
 'upstream_errors': [],
 'summary': 'Estimated swap cost, cheapest first: OP Mainnet $0.00023517, Base $0.00140316, Polygon PoS $0.0027192, Arbitrum One '
            '$0.00459378. Cheapest for a swap: optimism.',
 'methodology': 'Per chain: eth_feeHistory (10 blocks) next base fee + median p50 priority fee = effective gas price; execution cost = gas '
                'units (21k ETH transfer, 65k ERC-20 transfer, 150k DEX swap) x effective gas price x native-token USD. Base and Optimism '
                'add the OP Stack L1 data fee (Ecotone formula from the GasPriceOracle predeploy); Arbitrum adds its L1 calldata component '
                '(ArbGasInfo per-byte price); total = execution + L1 data fee. Ranked cheapest to most expensive by total swap cost.'}
_BRIEF_EXAMPLE = {'as_of': '2026-12-24T03:49:45+00:00',
 'operation': 'swap',
 'gas_units': 150000,
 'recommendation': {'cheapest_chain': 'optimism',
                    'cheapest_cost_usd': 0.00023517,
                    'cheapest_l2': 'optimism',
                    'l1_cost_usd': 0.017,
                    'l1_vs_cheapest_l2_savings_multiple': 72.3,
                    'l1_vs_cheapest_l2_savings_usd': 0.0168,
                    'execution_timing_regime': 'low',
                    'action': 'Use OP Mainnet for lowest cost; L1 is acceptable for L1-only liquidity.'},
 'ranking_cheapest_first': [{'chain': 'optimism',
                             'name': 'OP Mainnet',
                             'type': 'L2 (OP Stack)',
                             'effective_gas_price_gwei': 0.00101,
                             'cost_usd': 0.00023517,
                             'cost_native': 1.54097e-07,
                             'native': 'ETH',
                             'execution_fee_usd': 0.00023122,
                             'l1_data_fee_usd': 3.95e-06,
                             'rank': 1},
                            {'chain': 'base',
                             'name': 'Base',
                             'type': 'L2 (OP Stack)',
                             'effective_gas_price_gwei': 0.006118,
                             'cost_usd': 0.00140316,
                             'cost_native': 9.19426e-07,
                             'native': 'ETH',
                             'execution_fee_usd': 0.00140056,
                             'l1_data_fee_usd': 2.61e-06,
                             'rank': 2},
                            {'chain': 'polygon',
                             'name': 'Polygon PoS',
                             'type': 'sidechain / PoS',
                             'effective_gas_price_gwei': 322.390244,
                             'cost_usd': 0.0027192,
                             'cost_native': 0.04835853661,
                             'native': 'POL',
                             'execution_fee_usd': 0.0027192,
                             'l1_data_fee_usd': None,
                             'rank': 3},
                            {'chain': 'arbitrum',
                             'name': 'Arbitrum One',
                             'type': 'L2 (Nitro)',
                             'effective_gas_price_gwei': 0.020016,
                             'cost_usd': 0.00459378,
                             'cost_native': 3.010086e-06,
                             'native': 'ETH',
                             'execution_fee_usd': 0.00458205,
                             'l1_data_fee_usd': 1.173e-05,
                             'rank': 4},
                            {'chain': 'ethereum',
                             'name': 'Ethereum',
                             'type': 'L1',
                             'effective_gas_price_gwei': 0.074265,
                             'cost_usd': 0.017,
                             'cost_native': 1.1139796e-05,
                             'native': 'ETH',
                             'rank': 5}],
 'ethereum_l1': {'block_number': 26697657,
                 'base_fee_gwei': 0.065736,
                 'priority_fee_gwei': {'p10': 0.0, 'p25': 0.000565, 'p50': 0.008529, 'p75': 0.039344, 'p90': 0.337788},
                 'effective_gas_price_gwei': 0.074265,
                 'base_fee_stats_gwei': {'window_blocks': 121,
                                         'min': 0.06337,
                                         'median': 0.077362,
                                         'max': 0.094618,
                                         'current_percentile_in_window': 4.2},
                 'avg_block_gas_used_ratio_10': 0.4814,
                 'blob_market': {'blob_base_fee_wei': 4043795,
                                 'blob_base_fee_gwei': 0.004044,
                                 'blob_gas_used_ratio_latest_block': 0.3333,
                                 'blob_gas_used_ratio_avg_10': 0.1905,
                                 'latest_block_blob_gas_used': 917504,
                                 'latest_block_excess_blob_gas': 177449494,
                                 'blob_base_fee_trend_10_blocks': 'flat',
                                 'est_cost_per_blob_usd': 0.00080889},
                 'execution_timing_regime': 'low',
                 'timing_advice': 'good time to execute on L1',
                 'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                                      'execution_fee_native': 1.559571e-06,
                                                      'execution_fee_usd': 0.00238011,
                                                      'total_native': 1.559571e-06,
                                                      'total_usd': 0.00238011},
                                     'erc20_transfer': {'gas_units': 65000,
                                                        'execution_fee_native': 4.827245e-06,
                                                        'execution_fee_usd': 0.007367,
                                                        'total_native': 4.827245e-06,
                                                        'total_usd': 0.007367},
                                     'swap': {'gas_units': 150000,
                                              'execution_fee_native': 1.1139796e-05,
                                              'execution_fee_usd': 0.017,
                                              'total_native': 1.1139796e-05,
                                              'total_usd': 0.017}}},
 'l2_chains': [{'chain': 'base',
                'name': 'Base',
                'chain_id': 8453,
                'native': 'ETH',
                'type': 'L2 (OP Stack)',
                'block_number': 74469046,
                'block_timestamp': 1798084184,
                'rpc': 'https://mainnet.base.org',
                'base_fee_wei': 5000000,
                'base_fee_gwei': 0.005,
                'latest_block_base_fee_gwei': 0.005,
                'priority_fee_gwei': {'p10': 0.0005, 'p25': 0.001, 'p50': 0.001118, 'p75': 0.002, 'p90': 0.0055},
                'suggested_priority_fee_gwei': 0.001118,
                'gas_price_gwei': 0.006,
                'effective_gas_price_gwei': 0.006118,
                'avg_block_gas_used_ratio_10': 0.073,
                'native_token_usd': 1526.13,
                'l1_data_fee': {'available': True,
                                'method': 'OP Stack GasPriceOracle (Fjord formula, estimate)',
                                'l1_base_fee_gwei': 0.07697,
                                'base_fee_scalar': 2269,
                                'l1_blob_base_fee_gwei': 0.00391,
                                'blob_base_fee_scalar': 1055762,
                                'est_swap_l1_data_fee_wei': 1707543111.0},
                'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                                     'execution_fee_native': 1.28481e-07,
                                                     'execution_fee_usd': 0.00019608,
                                                     'l1_data_fee_native': 8.96e-10,
                                                     'l1_data_fee_usd': 1.37e-06,
                                                     'total_native': 1.29376e-07,
                                                     'total_usd': 0.00019745},
                                    'erc20_transfer': {'gas_units': 65000,
                                                       'execution_fee_native': 3.97678e-07,
                                                       'execution_fee_usd': 0.00060691,
                                                       'l1_data_fee_native': 1.058e-09,
                                                       'l1_data_fee_usd': 1.61e-06,
                                                       'total_native': 3.98736e-07,
                                                       'total_usd': 0.00060852},
                                    'swap': {'gas_units': 150000,
                                             'execution_fee_native': 9.17719e-07,
                                             'execution_fee_usd': 0.00140056,
                                             'l1_data_fee_native': 1.708e-09,
                                             'l1_data_fee_usd': 2.61e-06,
                                             'total_native': 9.19426e-07,
                                             'total_usd': 0.00140316}},
                'stale_cache': False,
                'rpc_fallback_errors': []},
               {'chain': 'arbitrum',
                'name': 'Arbitrum One',
                'chain_id': 42161,
                'native': 'ETH',
                'type': 'L2 (Nitro)',
                'block_number': 536172490,
                'block_timestamp': 1798084183,
                'rpc': 'https://arb1.arbitrum.io/rpc',
                'base_fee_wei': 20016000,
                'base_fee_gwei': 0.020016,
                'latest_block_base_fee_gwei': 0.020006,
                'priority_fee_gwei': {'p10': 0.0, 'p25': 0.0, 'p50': 0.0, 'p75': 0.0, 'p90': 0.0},
                'suggested_priority_fee_gwei': 0.0,
                'gas_price_gwei': 0.020016,
                'effective_gas_price_gwei': 0.020016,
                'avg_block_gas_used_ratio_10': 0.0443,
                'native_token_usd': 1526.13,
                'l1_data_fee': {'available': True,
                                'method': 'ArbGasInfo.getPricesInWei (per L1 calldata byte, estimate)',
                                'per_l1_calldata_byte_wei': 29561712,
                                'l1_base_fee_estimate_gwei': 0.020002},
                'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                                     'execution_fee_native': 4.20336e-07,
                                                     'execution_fee_usd': 0.00064149,
                                                     'l1_data_fee_native': 3.252e-09,
                                                     'l1_data_fee_usd': 4.96e-06,
                                                     'total_native': 4.23588e-07,
                                                     'total_usd': 0.00064645},
                                    'erc20_transfer': {'gas_units': 65000,
                                                       'execution_fee_native': 1.30104e-06,
                                                       'execution_fee_usd': 0.00198556,
                                                       'l1_data_fee_native': 4.139e-09,
                                                       'l1_data_fee_usd': 6.32e-06,
                                                       'total_native': 1.305179e-06,
                                                       'total_usd': 0.00199187},
                                    'swap': {'gas_units': 150000,
                                             'execution_fee_native': 3.0024e-06,
                                             'execution_fee_usd': 0.00458205,
                                             'l1_data_fee_native': 7.686e-09,
                                             'l1_data_fee_usd': 1.173e-05,
                                             'total_native': 3.010086e-06,
                                             'total_usd': 0.00459378}},
                'stale_cache': False,
                'rpc_fallback_errors': []},
               {'chain': 'optimism',
                'name': 'OP Mainnet',
                'chain_id': 10,
                'native': 'ETH',
                'type': 'L2 (OP Stack)',
                'block_number': 161242703,
                'block_timestamp': 1798084183,
                'rpc': 'https://mainnet.optimism.io',
                'base_fee_wei': 10067,
                'base_fee_gwei': 1e-05,
                'latest_block_base_fee_gwei': 1e-05,
                'priority_fee_gwei': {'p10': 1e-06, 'p25': 1e-06, 'p50': 5e-06, 'p75': 5e-06, 'p90': 0.002503},
                'suggested_priority_fee_gwei': 0.001,
                'gas_price_gwei': 0.00101,
                'effective_gas_price_gwei': 0.00101,
                'avg_block_gas_used_ratio_10': 0.4672,
                'native_token_usd': 1526.13,
                'l1_data_fee': {'available': True,
                                'method': 'OP Stack GasPriceOracle (Fjord formula, estimate)',
                                'l1_base_fee_gwei': 0.072937,
                                'base_fee_scalar': 5227,
                                'l1_blob_base_fee_gwei': 0.004325,
                                'blob_base_fee_scalar': 1014213,
                                'est_swap_l1_data_fee_wei': 2586771345.0},
                'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                                     'execution_fee_native': 2.1211e-08,
                                                     'execution_fee_usd': 3.237e-05,
                                                     'l1_data_fee_native': 1.357e-09,
                                                     'l1_data_fee_usd': 2.07e-06,
                                                     'total_native': 2.2568e-08,
                                                     'total_usd': 3.444e-05},
                                    'erc20_transfer': {'gas_units': 65000,
                                                       'execution_fee_native': 6.5654e-08,
                                                       'execution_fee_usd': 0.0001002,
                                                       'l1_data_fee_native': 1.603e-09,
                                                       'l1_data_fee_usd': 2.45e-06,
                                                       'total_native': 6.7257e-08,
                                                       'total_usd': 0.00010264},
                                    'swap': {'gas_units': 150000,
                                             'execution_fee_native': 1.5151e-07,
                                             'execution_fee_usd': 0.00023122,
                                             'l1_data_fee_native': 2.587e-09,
                                             'l1_data_fee_usd': 3.95e-06,
                                             'total_native': 1.54097e-07,
                                             'total_usd': 0.00023517}},
                'stale_cache': False,
                'rpc_fallback_errors': []},
               {'chain': 'polygon',
                'name': 'Polygon PoS',
                'chain_id': 137,
                'native': 'POL',
                'type': 'sidechain / PoS',
                'block_number': 99585770,
                'block_timestamp': 1798084183,
                'rpc': 'https://polygon-bor-rpc.publicnode.com',
                'base_fee_wei': 247390244066,
                'base_fee_gwei': 247.390244,
                'latest_block_base_fee_gwei': 250.0,
                'priority_fee_gwei': {'p10': 39.375, 'p25': 75.0, 'p50': 75.0, 'p75': 75.0, 'p90': 93.6},
                'suggested_priority_fee_gwei': 75.0,
                'gas_price_gwei': 275.0,
                'effective_gas_price_gwei': 322.390244,
                'avg_block_gas_used_ratio_10': 0.1087,
                'native_token_usd': 0.05623,
                'l1_data_fee': {'available': False, 'note': 'Polygon PoS has no L1 data fee'},
                'estimated_costs': {'eth_transfer': {'gas_units': 21000,
                                                     'execution_fee_native': 0.006770195125,
                                                     'execution_fee_usd': 0.00038069,
                                                     'total_native': 0.006770195125,
                                                     'total_usd': 0.00038069},
                                    'erc20_transfer': {'gas_units': 65000,
                                                       'execution_fee_native': 0.020955365864,
                                                       'execution_fee_usd': 0.00117832,
                                                       'total_native': 0.020955365864,
                                                       'total_usd': 0.00117832},
                                    'swap': {'gas_units': 150000,
                                             'execution_fee_native': 0.04835853661,
                                             'execution_fee_usd': 0.0027192,
                                             'total_native': 0.04835853661,
                                             'total_usd': 0.0027192}},
                'stale_cache': False,
                'rpc_fallback_errors': []}],
 'prices_usd': {'ETH': 1526.13, 'POL': 0.05623},
 'upstream_errors': [],
 'agent_brief': 'Execution cost brief for a DEX swap (~150k gas). Cheapest chain: OP Mainnet at ~$0.00023517. Ethereum L1 costs ~$0.017, '
                'about 72.3x the cheapest L2 (OP Mainnet), saving ~$0.0168 per operation. L1 timing regime: low (base fee 0.065736 gwei, '
                '4.2th percentile of the last ~121 blocks); good time to execute on L1. Blob market: blob base fee 0.004044 gwei, flat, '
                'avg blob utilization 0.1905. Ranking: OP Mainnet $0.00023517 < Base $0.00140316 < Polygon PoS $0.0027192 < Arbitrum One '
                '$0.00459378 < Ethereum $0.017.',
 'methodology': 'Combines live L1 fees (eth_feeHistory, eth_blobBaseFee) and L2 fees (Base, Arbitrum, Optimism, Polygon) with ETH/POL USD '
                'prices. L2 totals include L1 data-posting fees for OP Stack chains and Arbitrum. savings_multiple = L1 cost / cheapest L2 '
                'cost for the chosen operation. Regime from L1 base fee level, its percentile over the last ~120 blocks and block '
                'fullness.'}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/l1-gas-blobs": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live Ethereum L1 gas and blob fees: next-block base fee (gwei), priority fee percentiles "
            "p10/p25/p50/p75/p90 over the last 10 blocks, eth_gasPrice, EIP-4844 blob base fee (gwei and wei), blob gas "
            "utilization and trend, base fee stats vs the last ~120 blocks, execution-timing regime (low / normal / congested) "
            "and estimated USD cost of an ETH transfer (21k gas), ERC-20 transfer (65k gas) and Uniswap v3 swap (150k gas). "
            "No query parameters required"
        ),
        "input": {},
        "schema": {"properties": {}},
        "output_example": _L1_EXAMPLE,
        "tags": ["ethereum", "gas", "gas-price", "blob-fee", "eip-4844", "fees"],
    },
    "/v1/l2-fee-comparison": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need to compare L2 transaction costs: live gas price, base fee and priority fee on Base, Arbitrum, "
            "Optimism and Polygon, plus estimated USD cost of an ETH transfer, ERC-20 transfer and DEX swap (including L1 data "
            "fees on OP Stack chains and Arbitrum), ranked cheapest to most expensive, with the cheapest chain per operation and "
            "an Ethereum L1 reference. Optional chains filter (comma-separated). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _L2_SCHEMA},
        "output_example": _L2_EXAMPLE,
        "tags": ["l2", "base", "arbitrum", "optimism", "polygon", "gas", "fees", "sequencer"],
    },
    "/v1/execution-cost-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need an execution-cost brief before sending a transaction: combines live Ethereum L1 fees, the blob "
            "market and L2 fees (Base, Arbitrum, Optimism, Polygon) into a structured agent brief with a cheapest-first ranking, "
            "the recommended cheapest chain, the L1-vs-L2 savings multiple and USD savings, and the L1 execution-timing regime "
            "(low / normal / congested). Optional operation: swap (default), erc20_transfer, eth_transfer. No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["gas", "execution-cost", "l2", "brief", "fees", "timing"],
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






@app.get("/v1/l1-gas-blobs")
async def v1_l1_gas_blobs() -> JSONResponse:
    return await _guard(l1_gas_blobs())


@app.get("/v1/l2-fee-comparison")
async def v1_l2_fee_comparison(
    chains: str | None = Query(None, description="Optional comma-separated L2 filter: base, arbitrum, optimism, polygon"),
) -> JSONResponse:
    return await _guard(l2_fee_comparison(chains))


@app.get("/v1/execution-cost-brief")
async def v1_execution_cost_brief(
    operation: str | None = Query(None, description="Optional operation: swap (default), erc20_transfer, eth_transfer"),
) -> JSONResponse:
    return await _guard(execution_cost_brief(operation))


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
            "GET /v1/l1-gas-blobs": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/l2-fee-comparison": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/execution-cost-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
