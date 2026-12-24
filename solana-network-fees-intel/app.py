"""Solana Network, Priority Fees, Jito Tips & Execution Intel - x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from network import epoch_tps_health, priority_fees_jito, solana_execution_brief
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
DEFAULT_PUBLIC_BASE_URL = "https://solana-network-fees-intel.onrender.com"
PORT = int(os.getenv("PORT", "8421"))

SERVICE_NAME = "Solana Network, Priority Fees, Jito Tips & Execution Intel"
SERVICE_DESCRIPTION = (
    "x402-paid Solana execution intelligence for agents, from free public APIs: Solana mainnet JSON-RPC "
    "(api.mainnet-beta.solana.com with solana-rpc.publicnode.com fallback) getRecentPrioritizationFees, recent-block ComputeBudget "
    "priority fees, getEpochInfo, getRecentPerformanceSamples and getInflationRate, the Jito bundle tip floor, and SOL/USD from "
    "Coinbase (CoinPaprika fallback). Returns live priority fee percentiles (micro-lamports/CU) with SOL/USD cost of a standard "
    "200k-CU swap, Jito tip floor percentiles, epoch progress, TPS and slot-time health, inflation, and a structured execution brief "
    "classifying the congestion regime (low, normal, elevated, congested, extreme) with recommended priority fee and Jito tip for "
    "standard vs fast landing. No query parameters required. Pay per call in USDC on Base."
)

DATA_SOURCES = [
    "Solana mainnet JSON-RPC: https://api.mainnet-beta.solana.com (getRecentPrioritizationFees, getSlot, getBlock, getEpochInfo, getRecentPerformanceSamples, getInflationRate)",
    "Solana RPC fallback: https://solana-rpc.publicnode.com",
    "Jito tip floor: https://bundles.jito.wtf/api/v1/bundles/tip_floor",
    "Coinbase: https://api.coinbase.com/v2/prices/SOL-USD/spot (SOL/USD)",
    "CoinPaprika: https://api.coinpaprika.com/v1/tickers/sol-solana (SOL/USD fallback)",
]

_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_PF_EXAMPLE: dict = {'as_of': '2026-12-24T04:46:12+00:00',
 'sources_ok': ['epoch_info',
                'inflation_rate',
                'jito_tip_floor',
                'observed_priority_fees_block',
                'performance_samples',
                'price_coinbase',
                'price_coinpaprika',
                'prio_fees_rpc'],
 'upstream_errors': [],
 'stale_cache': False,
 'prioritization_fees_rpc': {'sample_size': 150,
                             'non_zero_count': 0,
                             'non_zero_share_pct': 0.0,
                             'p25': 0.0,
                             'p50': 0.0,
                             'p75': 0.0,
                             'p90': 0.0,
                             'p99': 0.0,
                             'max': 0.0,
                             'mean': 0.0,
                             'non_zero_percentiles': None,
                             'slot_range': [485269873, 485270022],
                             'unit': 'micro-lamports per compute unit',
                             'rpc': 'solana_rpc_mainnet',
                             'method': 'getRecentPrioritizationFees (no account filter: minimum fee to land per recent '
                                       'slot)',
                             'estimated_cost_standard_swap_200k_cu': {'p25': {'micro_lamports_per_cu': 0.0,
                                                                              'priority_fee': {'lamports': 0,
                                                                                               'sol': 0.0,
                                                                                               'usd': 0.0},
                                                                              'total_fee_incl_base': {'lamports': 5000,
                                                                                                      'sol': 5e-06,
                                                                                                      'usd': 0.000295}},
                                                                      'p50': {'micro_lamports_per_cu': 0.0,
                                                                              'priority_fee': {'lamports': 0,
                                                                                               'sol': 0.0,
                                                                                               'usd': 0.0},
                                                                              'total_fee_incl_base': {'lamports': 5000,
                                                                                                      'sol': 5e-06,
                                                                                                      'usd': 0.000295}},
                                                                      'p75': {'micro_lamports_per_cu': 0.0,
                                                                              'priority_fee': {'lamports': 0,
                                                                                               'sol': 0.0,
                                                                                               'usd': 0.0},
                                                                              'total_fee_incl_base': {'lamports': 5000,
                                                                                                      'sol': 5e-06,
                                                                                                      'usd': 0.000295}},
                                                                      'p90': {'micro_lamports_per_cu': 0.0,
                                                                              'priority_fee': {'lamports': 0,
                                                                                               'sol': 0.0,
                                                                                               'usd': 0.0},
                                                                              'total_fee_incl_base': {'lamports': 5000,
                                                                                                      'sol': 5e-06,
                                                                                                      'usd': 0.000295}},
                                                                      'p99': {'micro_lamports_per_cu': 0.0,
                                                                              'priority_fee': {'lamports': 0,
                                                                                               'sol': 0.0,
                                                                                               'usd': 0.0},
                                                                              'total_fee_incl_base': {'lamports': 5000,
                                                                                                      'sol': 5e-06,
                                                                                                      'usd': 0.000295}},
                                                                      'max': {'micro_lamports_per_cu': 0.0,
                                                                              'priority_fee': {'lamports': 0,
                                                                                               'sol': 0.0,
                                                                                               'usd': 0.0},
                                                                              'total_fee_incl_base': {'lamports': 5000,
                                                                                                      'sol': 5e-06,
                                                                                                      'usd': 0.000295}}}},
 'observed_priority_fees_recent_block': {'sample_size': 287,
                                         'non_zero_count': 110,
                                         'non_zero_share_pct': 38.3,
                                         'p25': 0.0,
                                         'p50': 0.0,
                                         'p75': 10100.0,
                                         'p90': 61136.0,
                                         'p99': 1000000.0,
                                         'max': 73612800.0,
                                         'mean': 365183.9,
                                         'non_zero_percentiles': {'p25': 2000.0,
                                                                  'p50': 38611.0,
                                                                  'p75': 67311.0,
                                                                  'p90': 281820.0,
                                                                  'p99': 19000000.0},
                                         'block_slot': 485269982,
                                         'block_time': 1798087563,
                                         'transactions_in_block': 287,
                                         'vote_transactions_excluded': 0,
                                         'failed_non_vote_transactions': 134,
                                         'median_requested_cu_limit': 60290,
                                         'unit': 'micro-lamports per compute unit',
                                         'rpc': 'solana_rpc_mainnet',
                                         'method': 'decoded ComputeBudget SetComputeUnitPrice from non-vote '
                                                   'transactions in a recent confirmed block (0 = no priority fee set)',
                                         'estimated_cost_standard_swap_200k_cu': {'p25': {'micro_lamports_per_cu': 0.0,
                                                                                          'priority_fee': {'lamports': 0,
                                                                                                           'sol': 0.0,
                                                                                                           'usd': 0.0},
                                                                                          'total_fee_incl_base': {'lamports': 5000,
                                                                                                                  'sol': 5e-06,
                                                                                                                  'usd': 0.000295}},
                                                                                  'p50': {'micro_lamports_per_cu': 0.0,
                                                                                          'priority_fee': {'lamports': 0,
                                                                                                           'sol': 0.0,
                                                                                                           'usd': 0.0},
                                                                                          'total_fee_incl_base': {'lamports': 5000,
                                                                                                                  'sol': 5e-06,
                                                                                                                  'usd': 0.000295}},
                                                                                  'p75': {'micro_lamports_per_cu': 10100.0,
                                                                                          'priority_fee': {'lamports': 2020,
                                                                                                           'sol': 2.02e-06,
                                                                                                           'usd': 0.000119},
                                                                                          'total_fee_incl_base': {'lamports': 7020,
                                                                                                                  'sol': 7.02e-06,
                                                                                                                  'usd': 0.000415}},
                                                                                  'p90': {'micro_lamports_per_cu': 61136.0,
                                                                                          'priority_fee': {'lamports': 12228,
                                                                                                           'sol': 1.2228e-05,
                                                                                                           'usd': 0.000722},
                                                                                          'total_fee_incl_base': {'lamports': 17228,
                                                                                                                  'sol': 1.7228e-05,
                                                                                                                  'usd': 0.001018}},
                                                                                  'p99': {'micro_lamports_per_cu': 1000000.0,
                                                                                          'priority_fee': {'lamports': 200000,
                                                                                                           'sol': 0.0002,
                                                                                                           'usd': 0.011816},
                                                                                          'total_fee_incl_base': {'lamports': 205000,
                                                                                                                  'sol': 0.000205,
                                                                                                                  'usd': 0.012111}},
                                                                                  'max': {'micro_lamports_per_cu': 73612800.0,
                                                                                          'priority_fee': {'lamports': 14722560,
                                                                                                           'sol': 0.01472256,
                                                                                                           'usd': 0.869809},
                                                                                          'total_fee_incl_base': {'lamports': 14727560,
                                                                                                                  'sol': 0.01472756,
                                                                                                                  'usd': 0.870104}}}},
 'jito_tip_floor': {'available': True,
                    'tips': {'p25': {'sol': 1.0000000000000002e-06, 'lamports': 1000, 'usd': 5.9e-05},
                             'p50': {'sol': 1.415e-06, 'lamports': 1415, 'usd': 8.4e-05},
                             'p75': {'sol': 1e-05, 'lamports': 10000, 'usd': 0.000591},
                             'p95': {'sol': 0.000110828, 'lamports': 110828, 'usd': 0.006548},
                             'p99': {'sol': 0.0002788593999999979, 'lamports': 278859, 'usd': 0.016475},
                             'ema_p50': {'sol': 1.4167290650892728e-06, 'lamports': 1417, 'usd': 8.4e-05}},
                    'time': '2026-12-24T04:45:21+00:00',
                    'source': 'bundles.jito.wtf',
                    'percentiles': 'landed bundle tips: 25th, 50th, 75th, 95th, 99th and EMA of the 50th'},
 'sol_price': {'sol_usd': 59.08, 'source': 'coinbase'},
 'cost_model': {'compute_unit_limit': 200000,
                'base_signature_fee_lamports': 5000,
                'priority_fee_lamports': 'ceil(micro_lamports_per_cu * compute_unit_limit / 1e6)',
                'assumes': '1 signature'},
 'summary': 'Observed priority fees in recent block 485269982: p50 0, p75 10100, p90 61136, p99 1000000 '
            'micro-lamports/CU (110/287 non-vote txs set a fee). RPC getRecentPrioritizationFees minimum-to-land: p50 '
            '0, p75 0, p90 0, max 0 micro-lamports/CU (0/150 slots non-zero). Jito tip floor p50 1.415e-06 SOL, p75 '
            '1e-05 SOL, p95 0.000110828 SOL (p75 ~$0.000591). SOL $59.08 (coinbase).'}

_EH_EXAMPLE: dict = {'as_of': '2026-12-24T04:46:12+00:00',
 'sources_ok': ['epoch_info',
                'inflation_rate',
                'jito_tip_floor',
                'observed_priority_fees_block',
                'performance_samples',
                'price_coinbase',
                'price_coinpaprika',
                'prio_fees_rpc'],
 'upstream_errors': [],
 'stale_cache': False,
 'epoch_info': {'epoch': 1123,
                'slot_index': 134022,
                'slots_in_epoch': 432000,
                'progress_pct': 31.02,
                'slots_remaining': 297978,
                'absolute_slot': 485270022,
                'block_height': 463271239,
                'transaction_count': 572572899961,
                'rpc': 'solana_rpc_mainnet',
                'estimated_seconds_remaining': 64124,
                'estimated_time_remaining_human': '17h 48m',
                'estimated_epoch_end_at': '2026-12-24T22:34:57+00:00',
                'slot_time_ms_used_for_estimate': 215.2},
 'performance': {'samples': 10,
                 'latest': {'slot': 485269824,
                            'sample_period_secs': 60,
                            'num_slots': 281,
                            'total_tps': 1285.7,
                            'non_vote_tps': 1285.7,
                            'vote_share_pct': 0.0,
                            'avg_slot_time_ms': 213.5},
                 'avg_total_tps': 1320.9,
                 'avg_non_vote_tps': 1320.9,
                 'avg_vote_share_pct': 0.0,
                 'avg_slot_time_ms': 215.2,
                 'min_non_vote_tps': 1118.1,
                 'max_non_vote_tps': 1538.4,
                 'target_slot_time_ms': 400.0,
                 'recent_samples': [{'slot': 485269824,
                                     'sample_period_secs': 60,
                                     'num_slots': 281,
                                     'total_tps': 1285.7,
                                     'non_vote_tps': 1285.7,
                                     'vote_share_pct': 0.0,
                                     'avg_slot_time_ms': 213.5},
                                    {'slot': 485269543,
                                     'sample_period_secs': 60,
                                     'num_slots': 280,
                                     'total_tps': 1484.3,
                                     'non_vote_tps': 1484.3,
                                     'vote_share_pct': 0.0,
                                     'avg_slot_time_ms': 214.3},
                                    {'slot': 485269263,
                                     'sample_period_secs': 60,
                                     'num_slots': 279,
                                     'total_tps': 1157.5,
                                     'non_vote_tps': 1157.5,
                                     'vote_share_pct': 0.0,
                                     'avg_slot_time_ms': 215.1}],
                 'rpc': 'solana_rpc_mainnet',
                 'note': 'vote_share_pct = (numTransactions - numNonVoteTransactions) / numTransactions as reported by '
                         'the RPC'},
 'inflation': {'total': 0.03499008040352606,
               'validator': 0.03499008040352606,
               'foundation': 0.0,
               'epoch': 1123,
               'total_pct': 3.499,
               'rpc': 'solana_rpc_mainnet'},
 'network_health': 'healthy',
 'network_health_definitions': {'healthy': 'avg slot time <= 450 ms',
                                'slightly_slow': '<= 550 ms',
                                'degraded': '<= 800 ms',
                                'severely_degraded': '> 800 ms'},
 'summary': 'Epoch 1123 is 31.02% complete (297978 slots left, ~17h 48m); slot 485270022, block height 463271239. '
            'Recent throughput avg 1320.9 total TPS / 1320.9 non-vote TPS over 10 samples, avg slot time 215.2 ms '
            '(target 400 ms). Inflation 3.499% (validator 0.03499008040352606, foundation 0.0). Network health: '
            'healthy.'}

_BR_EXAMPLE: dict = {'as_of': '2026-12-24T04:46:12+00:00',
 'sources_ok': ['epoch_info',
                'inflation_rate',
                'jito_tip_floor',
                'observed_priority_fees_block',
                'performance_samples',
                'price_coinbase',
                'price_coinpaprika',
                'prio_fees_rpc'],
 'upstream_errors': [],
 'stale_cache': False,
 'congestion_regime': 'normal',
 'congestion_basis': 'observed_priority_fees_recent_block',
 'network_health': 'healthy',
 'recommendations': {'standard_landing': {'priority_fee_micro_lamports_per_cu': 11000,
                                          'basis': 'observed_priority_fees_recent_block p75',
                                          'priority_fee': {'lamports': 2200, 'sol': 2.2e-06, 'usd': 0.00013},
                                          'total_fee_incl_base': {'lamports': 7200, 'sol': 7.2e-06, 'usd': 0.000425},
                                          'jito_tip': {'percentile': 'p50',
                                                       'sol': 1.415e-06,
                                                       'lamports': 1415,
                                                       'usd': 8.4e-05},
                                          'note': 'typical inclusion within a few slots without bundles'},
                     'fast_landing': {'priority_fee_micro_lamports_per_cu': 62000,
                                      'basis': 'observed_priority_fees_recent_block p90',
                                      'priority_fee': {'lamports': 12400, 'sol': 1.24e-05, 'usd': 0.000733},
                                      'total_fee_incl_base': {'lamports': 17400, 'sol': 1.74e-05, 'usd': 0.001028},
                                      'jito_tip': {'percentile': 'p75',
                                                   'sol': 1e-05,
                                                   'lamports': 10000,
                                                   'usd': 0.000591},
                                      'note': 'competitive inclusion / bundle landing; use the p95 tip for urgent or '
                                              'contested trades'},
                     'urgent_landing': {'priority_fee_micro_lamports_per_cu': 1000000,
                                        'basis': 'observed_priority_fees_recent_block p99',
                                        'jito_tip': {'percentile': 'p95',
                                                     'sol': 0.000110828,
                                                     'lamports': 110828,
                                                     'usd': 0.006548},
                                        'note': 'urgent / contested execution'}},
 'agent_brief': 'Solana congestion is normal: observed priority fees p50 0, p75 10100, p90 61136 micro-lamports/CU '
                'across 287 non-vote txs in block 485269982. RPC getRecentPrioritizationFees minimum-to-land p75 is 0. '
                'Jito landed tip floor p50 1.415e-06 SOL, p75 1e-05 SOL, p95 0.000110828 SOL. Throughput ~1320.9 '
                'non-vote TPS, avg slot time 215.2 ms (healthy). Recommended priority fee: standard 11,000 '
                'micro-lamports/CU (~2.2e-06 SOL for a 200k CU swap), fast 62,000 micro-lamports/CU (~1.24e-05 SOL). '
                'Recommended Jito tip: standard 1.415e-06 SOL (p50), fast 1e-05 SOL (p75). SOL $59.08.',
 'priority_fees': {'prioritization_fees_rpc': {'sample_size': 150,
                                               'non_zero_count': 0,
                                               'non_zero_share_pct': 0.0,
                                               'p25': 0.0,
                                               'p50': 0.0,
                                               'p75': 0.0,
                                               'p90': 0.0,
                                               'p99': 0.0,
                                               'max': 0.0,
                                               'mean': 0.0,
                                               'non_zero_percentiles': None,
                                               'slot_range': [485269873, 485270022],
                                               'unit': 'micro-lamports per compute unit',
                                               'rpc': 'solana_rpc_mainnet',
                                               'method': 'getRecentPrioritizationFees (no account filter: minimum fee '
                                                         'to land per recent slot)',
                                               'estimated_cost_standard_swap_200k_cu': {'p25': {'micro_lamports_per_cu': 0.0,
                                                                                                'priority_fee': {'lamports': 0,
                                                                                                                 'sol': 0.0,
                                                                                                                 'usd': 0.0},
                                                                                                'total_fee_incl_base': {'lamports': 5000,
                                                                                                                        'sol': 5e-06,
                                                                                                                        'usd': 0.000295}},
                                                                                        'p50': {'micro_lamports_per_cu': 0.0,
                                                                                                'priority_fee': {'lamports': 0,
                                                                                                                 'sol': 0.0,
                                                                                                                 'usd': 0.0},
                                                                                                'total_fee_incl_base': {'lamports': 5000,
                                                                                                                        'sol': 5e-06,
                                                                                                                        'usd': 0.000295}},
                                                                                        'p75': {'micro_lamports_per_cu': 0.0,
                                                                                                'priority_fee': {'lamports': 0,
                                                                                                                 'sol': 0.0,
                                                                                                                 'usd': 0.0},
                                                                                                'total_fee_incl_base': {'lamports': 5000,
                                                                                                                        'sol': 5e-06,
                                                                                                                        'usd': 0.000295}},
                                                                                        'p90': {'micro_lamports_per_cu': 0.0,
                                                                                                'priority_fee': {'lamports': 0,
                                                                                                                 'sol': 0.0,
                                                                                                                 'usd': 0.0},
                                                                                                'total_fee_incl_base': {'lamports': 5000,
                                                                                                                        'sol': 5e-06,
                                                                                                                        'usd': 0.000295}},
                                                                                        'p99': {'micro_lamports_per_cu': 0.0,
                                                                                                'priority_fee': {'lamports': 0,
                                                                                                                 'sol': 0.0,
                                                                                                                 'usd': 0.0},
                                                                                                'total_fee_incl_base': {'lamports': 5000,
                                                                                                                        'sol': 5e-06,
                                                                                                                        'usd': 0.000295}},
                                                                                        'max': {'micro_lamports_per_cu': 0.0,
                                                                                                'priority_fee': {'lamports': 0,
                                                                                                                 'sol': 0.0,
                                                                                                                 'usd': 0.0},
                                                                                                'total_fee_incl_base': {'lamports': 5000,
                                                                                                                        'sol': 5e-06,
                                                                                                                        'usd': 0.000295}}}},
                   'observed_priority_fees_recent_block': {'sample_size': 287,
                                                           'non_zero_count': 110,
                                                           'non_zero_share_pct': 38.3,
                                                           'p25': 0.0,
                                                           'p50': 0.0,
                                                           'p75': 10100.0,
                                                           'p90': 61136.0,
                                                           'p99': 1000000.0,
                                                           'max': 73612800.0,
                                                           'mean': 365183.9,
                                                           'non_zero_percentiles': {'p25': 2000.0,
                                                                                    'p50': 38611.0,
                                                                                    'p75': 67311.0,
                                                                                    'p90': 281820.0,
                                                                                    'p99': 19000000.0},
                                                           'block_slot': 485269982,
                                                           'block_time': 1798087563,
                                                           'transactions_in_block': 287,
                                                           'vote_transactions_excluded': 0,
                                                           'failed_non_vote_transactions': 134,
                                                           'median_requested_cu_limit': 60290,
                                                           'unit': 'micro-lamports per compute unit',
                                                           'rpc': 'solana_rpc_mainnet',
                                                           'method': 'decoded ComputeBudget SetComputeUnitPrice from '
                                                                     'non-vote transactions in a recent confirmed '
                                                                     'block (0 = no priority fee set)',
                                                           'estimated_cost_standard_swap_200k_cu': {'p25': {'micro_lamports_per_cu': 0.0,
                                                                                                            'priority_fee': {'lamports': 0,
                                                                                                                             'sol': 0.0,
                                                                                                                             'usd': 0.0},
                                                                                                            'total_fee_incl_base': {'lamports': 5000,
                                                                                                                                    'sol': 5e-06,
                                                                                                                                    'usd': 0.000295}},
                                                                                                    'p50': {'micro_lamports_per_cu': 0.0,
                                                                                                            'priority_fee': {'lamports': 0,
                                                                                                                             'sol': 0.0,
                                                                                                                             'usd': 0.0},
                                                                                                            'total_fee_incl_base': {'lamports': 5000,
                                                                                                                                    'sol': 5e-06,
                                                                                                                                    'usd': 0.000295}},
                                                                                                    'p75': {'micro_lamports_per_cu': 10100.0,
                                                                                                            'priority_fee': {'lamports': 2020,
                                                                                                                             'sol': 2.02e-06,
                                                                                                                             'usd': 0.000119},
                                                                                                            'total_fee_incl_base': {'lamports': 7020,
                                                                                                                                    'sol': 7.02e-06,
                                                                                                                                    'usd': 0.000415}},
                                                                                                    'p90': {'micro_lamports_per_cu': 61136.0,
                                                                                                            'priority_fee': {'lamports': 12228,
                                                                                                                             'sol': 1.2228e-05,
                                                                                                                             'usd': 0.000722},
                                                                                                            'total_fee_incl_base': {'lamports': 17228,
                                                                                                                                    'sol': 1.7228e-05,
                                                                                                                                    'usd': 0.001018}},
                                                                                                    'p99': {'micro_lamports_per_cu': 1000000.0,
                                                                                                            'priority_fee': {'lamports': 200000,
                                                                                                                             'sol': 0.0002,
                                                                                                                             'usd': 0.011816},
                                                                                                            'total_fee_incl_base': {'lamports': 205000,
                                                                                                                                    'sol': 0.000205,
                                                                                                                                    'usd': 0.012111}},
                                                                                                    'max': {'micro_lamports_per_cu': 73612800.0,
                                                                                                            'priority_fee': {'lamports': 14722560,
                                                                                                                             'sol': 0.01472256,
                                                                                                                             'usd': 0.869809},
                                                                                                            'total_fee_incl_base': {'lamports': 14727560,
                                                                                                                                    'sol': 0.01472756,
                                                                                                                                    'usd': 0.870104}}}},
                   'sol_price': {'sol_usd': 59.08, 'source': 'coinbase'},
                   'cost_model': {'compute_unit_limit': 200000,
                                  'base_signature_fee_lamports': 5000,
                                  'priority_fee_lamports': 'ceil(micro_lamports_per_cu * compute_unit_limit / 1e6)',
                                  'assumes': '1 signature'}},
 'jito_tip_floor': {'available': True,
                    'tips': {'p25': {'sol': 1.0000000000000002e-06, 'lamports': 1000, 'usd': 5.9e-05},
                             'p50': {'sol': 1.415e-06, 'lamports': 1415, 'usd': 8.4e-05},
                             'p75': {'sol': 1e-05, 'lamports': 10000, 'usd': 0.000591},
                             'p95': {'sol': 0.000110828, 'lamports': 110828, 'usd': 0.006548},
                             'p99': {'sol': 0.0002788593999999979, 'lamports': 278859, 'usd': 0.016475},
                             'ema_p50': {'sol': 1.4167290650892728e-06, 'lamports': 1417, 'usd': 8.4e-05}},
                    'time': '2026-12-24T04:45:21+00:00',
                    'source': 'bundles.jito.wtf',
                    'percentiles': 'landed bundle tips: 25th, 50th, 75th, 95th, 99th and EMA of the 50th'},
 'network': {'epoch_info': {'epoch': 1123,
                            'slot_index': 134022,
                            'slots_in_epoch': 432000,
                            'progress_pct': 31.02,
                            'slots_remaining': 297978,
                            'absolute_slot': 485270022,
                            'block_height': 463271239,
                            'transaction_count': 572572899961,
                            'rpc': 'solana_rpc_mainnet',
                            'estimated_seconds_remaining': 64124,
                            'estimated_time_remaining_human': '17h 48m',
                            'estimated_epoch_end_at': '2026-12-24T22:34:57+00:00',
                            'slot_time_ms_used_for_estimate': 215.2},
             'performance': {'samples': 10,
                             'latest': {'slot': 485269824,
                                        'sample_period_secs': 60,
                                        'num_slots': 281,
                                        'total_tps': 1285.7,
                                        'non_vote_tps': 1285.7,
                                        'vote_share_pct': 0.0,
                                        'avg_slot_time_ms': 213.5},
                             'avg_total_tps': 1320.9,
                             'avg_non_vote_tps': 1320.9,
                             'avg_vote_share_pct': 0.0,
                             'avg_slot_time_ms': 215.2,
                             'min_non_vote_tps': 1118.1,
                             'max_non_vote_tps': 1538.4,
                             'target_slot_time_ms': 400.0,
                             'rpc': 'solana_rpc_mainnet',
                             'note': 'vote_share_pct = (numTransactions - numNonVoteTransactions) / numTransactions as '
                                     'reported by the RPC'},
             'inflation': {'total': 0.03499008040352606,
                           'validator': 0.03499008040352606,
                           'foundation': 0.0,
                           'epoch': 1123,
                           'total_pct': 3.499,
                           'rpc': 'solana_rpc_mainnet'}},
 'congestion_regime_definitions': {'low': 'observed p75 priority fee <= 1,000 micro-lamports/CU',
                                   'normal': 'observed p75 <= 25,000',
                                   'elevated': 'observed p75 <= 150,000',
                                   'congested': 'observed p75 <= 1,000,000',
                                   'extreme': 'observed p75 > 1,000,000',
                                   'modifier': 'one level higher if avg slot time > 600 ms (slow blocks)'},
 'disclaimer': 'Informational execution analytics only; not financial advice and not a landing guarantee.'}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/priority-fees-jito": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live Solana priority fees and Jito tips: getRecentPrioritizationFees percentiles (p25, p50, p75, p90, "
            "p99, max, non-zero count, sample size, micro-lamports/CU) plus observed ComputeBudget priority fees decoded from a recent "
            "confirmed block, estimated priority fee and total fee (incl. 5,000-lamport base fee) in lamports/SOL/USD for a standard "
            "200,000-CU swap at each percentile, the Jito landed bundle tip floor (25th, 50th, 75th, 95th, 99th, EMA 50th) in SOL and "
            "USD, and live SOL/USD. sources_ok / upstream_errors report fallbacks. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _PF_EXAMPLE,
        "tags": ["solana", "priority-fees", "jito", "tips", "execution"],
    },
    "/v1/epoch-tps-health": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Solana network health: epoch, slotIndex, slotsInEpoch, progress %, slots remaining, absolute slot, block "
            "height and estimated time remaining in the epoch; recent performance samples (total TPS, non-vote TPS, vote share %, avg "
            "slot time ms) over the last 10 samples; current inflation rate (total, validator, foundation, epoch); and a network health "
            "label from slot time. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _EH_EXAMPLE,
        "tags": ["solana", "epoch", "tps", "slot-time", "inflation"],
    },
    "/v1/solana-execution-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Solana execution call: structured agent brief combining priority fees, Jito tip floor, TPS and slot-time "
            "health, classifying the congestion regime (low, normal, elevated, congested, extreme), with concrete recommended priority "
            "fee (micro-lamports/CU, SOL/USD cost for a 200k-CU swap) and Jito tip (SOL + USD) for standard vs fast landing, plus a "
            "concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _BR_EXAMPLE,
        "tags": ["solana", "priority-fees", "jito", "brief", "agent"],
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


@app.get("/v1/priority-fees-jito")
async def v1_priority_fees_jito() -> JSONResponse:
    return await _guard(priority_fees_jito())


@app.get("/v1/epoch-tps-health")
async def v1_epoch_tps_health() -> JSONResponse:
    return await _guard(epoch_tps_health())


@app.get("/v1/solana-execution-brief")
async def v1_solana_execution_brief() -> JSONResponse:
    return await _guard(solana_execution_brief())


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
            "GET /v1/priority-fees-jito": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/epoch-tps-health": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/solana-execution-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }
