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
from flareeco import flare_ecosystem_brief, flare_tvl_protocols, flare_yields_stablecoins
from suieco import sui_ecosystem_brief, sui_tvl_protocols, sui_yields_stablecoins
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




# --- Milestone #33: Sui Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped) so each Bazaar extension stays under PayAI's
# discovery size limit; the live paid responses are unchanged and return full lists.
_SUI_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_SUI_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T08:24:31+00:00',
 'chain': 'Sui',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'sui_chain': {'sui_tvl_usd': 351277116.79,
               'global_tvl_rank': 17,
               'chains_ranked': 426,
               'all_chains_tvl_usd': 60082828608.48,
               'share_of_all_defi_tvl_pct': 0.585,
               'chains_ranked_above': [{'chain': 'Stable', 'tvl_usd': 401181797.38},
                                       {'chain': 'OP Mainnet', 'tvl_usd': 383777679.15}],
               'chains_ranked_below': [{'chain': 'Plasma', 'tvl_usd': 341331450.44},
                                       {'chain': 'X Layer', 'tvl_usd': 270480330.45}],
               'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.41},
                               {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492843.93},
                               {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                               {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                               {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'sui_defi': {'sui_defi_protocols_count': 96,
              'sum_sui_defi_protocol_tvl_usd': 546673637.8,
              'top_protocols': [{'rank': 1,
                                 'protocol': 'Suilend',
                                 'slug': 'suilend',
                                 'category': 'Lending',
                                 'parent_protocol': 'parent#suilend-protocol',
                                 'sui_tvl_usd': 92115306.5,
                                 'share_of_sui_defi_pct': 16.85,
                                 'tvl_change_1d_pct': 1.43,
                                 'tvl_change_7d_pct': -1.17,
                                 'overlaps_underlying': False},
                                {'rank': 2,
                                 'protocol': 'Fluid Lending',
                                 'slug': 'fluid-lending',
                                 'category': 'Lending',
                                 'parent_protocol': 'parent#fluid',
                                 'sui_tvl_usd': 71522697.59,
                                 'share_of_sui_defi_pct': 13.08,
                                 'tvl_change_1d_pct': 0.8,
                                 'tvl_change_7d_pct': 6.72,
                                 'overlaps_underlying': False},
                                {'rank': 3,
                                 'protocol': 'NAVI Lending',
                                 'slug': 'navi-lending',
                                 'category': 'Lending',
                                 'parent_protocol': 'parent#navi-protocol',
                                 'sui_tvl_usd': 64280088.98,
                                 'share_of_sui_defi_pct': 11.76,
                                 'tvl_change_1d_pct': 2.72,
                                 'tvl_change_7d_pct': -1.87,
                                 'overlaps_underlying': False},
                                {'rank': 4,
                                 'protocol': 'Avalon CeDeFi',
                                 'slug': 'avalon-cedefi',
                                 'category': 'Anchor BTC',
                                 'parent_protocol': 'parent#avalon-labs',
                                 'sui_tvl_usd': 61020000.54,
                                 'share_of_sui_defi_pct': 11.16,
                                 'tvl_change_1d_pct': 1.1,
                                 'tvl_change_7d_pct': None,
                                 'overlaps_underlying': False},
                                {'rank': 5,
                                 'protocol': 'Current',
                                 'slug': 'current',
                                 'category': 'Lending',
                                 'parent_protocol': None,
                                 'sui_tvl_usd': 42183217.7,
                                 'share_of_sui_defi_pct': 7.72,
                                 'tvl_change_1d_pct': -1.18,
                                 'tvl_change_7d_pct': -0.69,
                                 'overlaps_underlying': False},
                                {'rank': 6,
                                 'protocol': 'SpringSui',
                                 'slug': 'springsui',
                                 'category': 'Liquid Staking',
                                 'parent_protocol': 'parent#suilend-protocol',
                                 'sui_tvl_usd': 35897664.81,
                                 'share_of_sui_defi_pct': 6.57,
                                 'tvl_change_1d_pct': 2.0,
                                 'tvl_change_7d_pct': 5.21,
                                 'overlaps_underlying': False},
                                {'rank': 7,
                                 'protocol': 'Ember',
                                 'slug': 'ember',
                                 'category': 'RWA',
                                 'parent_protocol': None,
                                 'sui_tvl_usd': 35654976.28,
                                 'share_of_sui_defi_pct': 6.52,
                                 'tvl_change_1d_pct': 3.42,
                                 'tvl_change_7d_pct': 4.03,
                                 'overlaps_underlying': False},
                                {'rank': 8,
                                 'protocol': 'Bucket Protocol V2',
                                 'slug': 'bucket-protocol-v2',
                                 'category': 'CDP',
                                 'parent_protocol': 'parent#bucket-protocol',
                                 'sui_tvl_usd': 30003497.47,
                                 'share_of_sui_defi_pct': 5.49,
                                 'tvl_change_1d_pct': 1.22,
                                 'tvl_change_7d_pct': 5.62,
                                 'overlaps_underlying': False}],
              'concentration': {'hhi': 929.1,
                                'hhi_label': 'unconcentrated',
                                'top3_share_pct': 41.69,
                                'leader': 'Suilend',
                                'leader_share_pct': 16.85,
                                'basis': 'share of summed Sui TVL across DeFi protocols (excludes CEX/Bridge '
                                         'categories)'},
              'tvl_weighted_change_1d_pct': 1.33,
              'tvl_weighted_change_7d_pct': 2.08,
              'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                             'momentum proxy.',
              'category_breakdown': [{'category': 'Lending', 'sui_tvl_usd': 277998994.5, 'share_pct': 50.85},
                                     {'category': 'Liquid Staking', 'sui_tvl_usd': 69512678.25, 'share_pct': 12.72},
                                     {'category': 'Anchor BTC', 'sui_tvl_usd': 61031309.51, 'share_pct': 11.16},
                                     {'category': 'RWA', 'sui_tvl_usd': 44509823.11, 'share_pct': 8.14},
                                     {'category': 'Dexs', 'sui_tvl_usd': 38507954.85, 'share_pct': 7.04},
                                     {'category': 'CDP', 'sui_tvl_usd': 30462044.42, 'share_pct': 5.57}],
              'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'sui_tvl_usd': 376853775.86},
                                   {'protocol': 'Bybit', 'category': 'CEX', 'sui_tvl_usd': 71892124.55},
                                   {'protocol': 'Gate', 'category': 'CEX', 'sui_tvl_usd': 15071736.41}]},
 'summary': 'Sui chain TVL is $351.3M, rank #17 of 426 chains (0.585% of all-chain DeFi TVL). Top Sui DeFi protocols: '
            'Suilend $92.1M, Fluid Lending $71.5M, NAVI Lending $64.3M. Top-3 share 41.69%, HHI 929.1 '
            '(unconcentrated); TVL-weighted protocol change +1.33% 1d / +2.08% 7d.'}

_SUI_YS_EXAMPLE: dict = {'as_of': '2026-12-24T08:24:32+00:00',
 'chain': 'Sui',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'sui_stablecoins': {'total_sui_stablecoin_supply_usd': 587489320.49,
                     'total_change_1d_pct': 6.45,
                     'total_change_7d_pct': 10.27,
                     'total_change_30d_pct': -1.3,
                     'net_flow_1d_usd': 35600531.39,
                     'net_flow_7d_usd': 54718534.18,
                     'net_flow_30d_usd': -7764789.54,
                     'usd_pegged_supply_usd': 587489320.49,
                     'stablecoins_tracked': 8,
                     'usdc_dominance_pct': 78.93,
                     'usdt_dominance_pct': 1.17,
                     'dominance_note': 'USDC includes USDC.e (bridged) if listed separately; USDT includes USDT0 if '
                                       'listed separately.',
                     'featured': {'USDC': 463684914.34,
                                  'USDT': 6849728.08,
                                  'FDUSD': 3572593.33,
                                  'AUSD': 1873346.0,
                                  'BUCK': 16106967.0,
                                  'USDSUI': 65860827.56,
                                  'RCUSD': 18848921.29,
                                  'SUIUSDE': 10692022.9},
                     'top_stablecoins': [{'symbol': 'USDC',
                                          'name': 'USD Coin',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.99981383675,
                                          'supply_usd': 463684914.34,
                                          'share_pct': 78.93,
                                          'change_1d_pct': 8.31,
                                          'change_7d_pct': 25.02,
                                          'change_30d_pct': 8.43},
                                         {'symbol': 'USDSUI',
                                          'name': 'Sui Dollar',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.9995854034075408,
                                          'supply_usd': 65860827.56,
                                          'share_pct': 11.21,
                                          'change_1d_pct': -0.0,
                                          'change_7d_pct': 1.88,
                                          'change_30d_pct': -6.0},
                                         {'symbol': 'rcUSD',
                                          'name': 'R25 rcUSD',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.9996851601312553,
                                          'supply_usd': 18848921.29,
                                          'share_pct': 3.21,
                                          'change_1d_pct': 0.02,
                                          'change_7d_pct': 3.42,
                                          'change_30d_pct': 3.0},
                                         {'symbol': 'BUCK',
                                          'name': 'Bucket Protocol BUCK Stablecoin',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.9956373955497124,
                                          'supply_usd': 16106967.0,
                                          'share_pct': 2.74,
                                          'change_1d_pct': 0.0,
                                          'change_7d_pct': -0.0,
                                          'change_30d_pct': 2.75}],
                     'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'sui_yields': {'min_pool_tvl_usd': 1000000.0,
                'sui_pools_total': 229,
                'sui_pools_above_min_tvl': 41,
                'top_pools_by_tvl': [{'project': 'fluid-lending',
                                      'symbol': 'USDC',
                                      'pool_meta': None,
                                      'pool_id': '35410fb0-63ab-5b79-8c9d-80e86bdd6ff2',
                                      'tvl_usd': 50941437.0,
                                      'apy_pct': 0.58,
                                      'apy_base_pct': 0.58,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 1.128,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'suilend',
                                      'symbol': 'SSUI',
                                      'pool_meta': None,
                                      'pool_id': 'f57bcee2-9eac-565b-a9a9-88c15e040196',
                                      'tvl_usd': 34592980.0,
                                      'apy_pct': 0.842,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': 0.842,
                                      'apy_mean_30d_pct': 0.839,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'navi-lending',
                                      'symbol': 'BUCK',
                                      'pool_meta': None,
                                      'pool_id': '1c81c0b0-db5e-4140-95bc-664c973e2d36',
                                      'tvl_usd': 14790199.0,
                                      'apy_pct': 0.329,
                                      'apy_base_pct': 0.329,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 0.339,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'current',
                                      'symbol': 'SVBTC',
                                      'pool_meta': 'MainMarket',
                                      'pool_id': '3bbe0b8f-839c-5aa5-bba0-90cf28e005d4',
                                      'tvl_usd': 13079451.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': False,
                                      'il_risk': 'no'}],
                'top_stablecoin_pools_by_apy': [{'project': 'ember',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'Ember Concentrated Liquidity',
                                                 'pool_id': '0a3c5663-73bd-4d8a-bdcc-5e529a8b741d',
                                                 'tvl_usd': 1378852.0,
                                                 'apy_pct': 12.462,
                                                 'apy_base_pct': 10.609,
                                                 'apy_reward_pct': 1.852,
                                                 'apy_mean_30d_pct': 13.487,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'ember',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'R25 Treasury',
                                                 'pool_id': '0ce62070-5201-47d1-84d5-f76d7e0cf5c0',
                                                 'tvl_usd': 12989718.0,
                                                 'apy_pct': 12.262,
                                                 'apy_base_pct': 8.262,
                                                 'apy_reward_pct': 4.0,
                                                 'apy_mean_30d_pct': 11.726,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'ember',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'Ember Earn',
                                                 'pool_id': 'a1a9916c-63b2-49a1-b4b0-cbe8a9e7275c',
                                                 'tvl_usd': 9636354.0,
                                                 'apy_pct': 10.078,
                                                 'apy_base_pct': 10.078,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 9.412,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'tvl_weighted_stablecoin_apy_pct': 4.684,
                'best_stablecoin_pool': {'project': 'ember',
                                         'symbol': 'USDC',
                                         'pool_meta': 'Ember Concentrated Liquidity',
                                         'pool_id': '0a3c5663-73bd-4d8a-bdcc-5e529a8b741d',
                                         'tvl_usd': 1378852.0,
                                         'apy_pct': 12.462,
                                         'apy_base_pct': 10.609,
                                         'apy_reward_pct': 1.852,
                                         'apy_mean_30d_pct': 13.487,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'projects': [{'project': 'suilend',
                              'pools_above_min_tvl': 11,
                              'tvl_usd': 86051841.0,
                              'best_stable_apy_pct': 5.787},
                             {'project': 'navi-lending',
                              'pools_above_min_tvl': 10,
                              'tvl_usd': 53399792.0,
                              'best_stable_apy_pct': 6.133},
                             {'project': 'fluid-lending',
                              'pools_above_min_tvl': 1,
                              'tvl_usd': 50941437.0,
                              'best_stable_apy_pct': 0.58}]},
 'summary': 'Sui stablecoin supply $587.5M (+6.45% 1d, +10.27% 7d, -1.30% 30d; 7d net flow $54.7M); USDC dominance '
            '78.93%, USDT dominance 1.17%. Featured: USDC $463.7M, USDT $6.8M, FDUSD $3.6M, AUSD $1.9M, BUCK $16.1M, '
            'USDSUI $65.9M, RCUSD $18.8M, SUIUSDE $10.7M. 41 Sui pools with TVL >= $1M; TVL-weighted stablecoin APY '
            '4.684%; best stablecoin pool ember USDC at 12.462% APY ($1.4M).'}

_SUI_BR_EXAMPLE: dict = {'as_of': '2026-12-24T08:24:32+00:00',
 'chain': 'Sui',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 587489320.49,
                   'stablecoin_change_1d_pct': 6.45,
                   'stablecoin_change_7d_pct': 10.27,
                   'stablecoin_change_30d_pct': -1.3,
                   'net_flow_7d_usd': 54718534.18,
                   'protocol_tvl_weighted_change_7d_pct': 2.08,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'sui_chain': {'sui_tvl_usd': 351277116.79,
               'global_tvl_rank': 17,
               'chains_ranked': 426,
               'all_chains_tvl_usd': 60082828608.48,
               'share_of_all_defi_tvl_pct': 0.585,
               'chains_ranked_above': [{'chain': 'Stable', 'tvl_usd': 401181797.38},
                                       {'chain': 'OP Mainnet', 'tvl_usd': 383777679.15}],
               'chains_ranked_below': [{'chain': 'Plasma', 'tvl_usd': 341331450.44},
                                       {'chain': 'X Layer', 'tvl_usd': 270480330.45}],
               'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.41},
                               {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492843.93},
                               {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                               {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                               {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'top_protocols': {'leader': 'Suilend',
                   'leader_share_pct': 16.85,
                   'top3_share_pct': 41.69,
                   'hhi': 929.1,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'Suilend',
                             'category': 'Lending',
                             'sui_tvl_usd': 92115306.5,
                             'share_of_sui_defi_pct': 16.85,
                             'tvl_change_1d_pct': 1.43,
                             'tvl_change_7d_pct': -1.17},
                            {'protocol': 'Fluid Lending',
                             'category': 'Lending',
                             'sui_tvl_usd': 71522697.59,
                             'share_of_sui_defi_pct': 13.08,
                             'tvl_change_1d_pct': 0.8,
                             'tvl_change_7d_pct': 6.72},
                            {'protocol': 'NAVI Lending',
                             'category': 'Lending',
                             'sui_tvl_usd': 64280088.98,
                             'share_of_sui_defi_pct': 11.76,
                             'tvl_change_1d_pct': 2.72,
                             'tvl_change_7d_pct': -1.87},
                            {'protocol': 'Avalon CeDeFi',
                             'category': 'Anchor BTC',
                             'sui_tvl_usd': 61020000.54,
                             'share_of_sui_defi_pct': 11.16,
                             'tvl_change_1d_pct': 1.1,
                             'tvl_change_7d_pct': None},
                            {'protocol': 'Current',
                             'category': 'Lending',
                             'sui_tvl_usd': 42183217.7,
                             'share_of_sui_defi_pct': 7.72,
                             'tvl_change_1d_pct': -1.18,
                             'tvl_change_7d_pct': -0.69}]},
 'stablecoins': {'total_sui_stablecoin_supply_usd': 587489320.49,
                 'total_change_1d_pct': 6.45,
                 'total_change_7d_pct': 10.27,
                 'total_change_30d_pct': -1.3,
                 'net_flow_7d_usd': 54718534.18,
                 'usdc_dominance_pct': 78.93,
                 'usdt_dominance_pct': 1.17,
                 'featured': {'USDC': 463684914.34,
                              'USDT': 6849728.08,
                              'FDUSD': 3572593.33,
                              'AUSD': 1873346.0,
                              'BUCK': 16106967.0,
                              'USDSUI': 65860827.56,
                              'RCUSD': 18848921.29,
                              'SUIUSDE': 10692022.9}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 4.684,
                'best_stablecoin_pool': {'project': 'ember',
                                         'symbol': 'USDC',
                                         'pool_meta': 'Ember Concentrated Liquidity',
                                         'pool_id': '0a3c5663-73bd-4d8a-bdcc-5e529a8b741d',
                                         'tvl_usd': 1378852.0,
                                         'apy_pct': 12.462,
                                         'apy_base_pct': 10.609,
                                         'apy_reward_pct': 1.852,
                                         'apy_mean_30d_pct': 13.487,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'ember',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'Ember Concentrated Liquidity',
                                                 'pool_id': '0a3c5663-73bd-4d8a-bdcc-5e529a8b741d',
                                                 'tvl_usd': 1378852.0,
                                                 'apy_pct': 12.462,
                                                 'apy_base_pct': 10.609,
                                                 'apy_reward_pct': 1.852,
                                                 'apy_mean_30d_pct': 13.487,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'ember',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'R25 Treasury',
                                                 'pool_id': '0ce62070-5201-47d1-84d5-f76d7e0cf5c0',
                                                 'tvl_usd': 12989718.0,
                                                 'apy_pct': 12.262,
                                                 'apy_base_pct': 8.262,
                                                 'apy_reward_pct': 4.0,
                                                 'apy_mean_30d_pct': 11.726,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'fluid-lending',
                                      'symbol': 'USDC',
                                      'pool_meta': None,
                                      'pool_id': '35410fb0-63ab-5b79-8c9d-80e86bdd6ff2',
                                      'tvl_usd': 50941437.0,
                                      'apy_pct': 0.58,
                                      'apy_base_pct': 0.58,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 1.128,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'suilend',
                                      'symbol': 'SSUI',
                                      'pool_meta': None,
                                      'pool_id': 'f57bcee2-9eac-565b-a9a9-88c15e040196',
                                      'tvl_usd': 34592980.0,
                                      'apy_pct': 0.842,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': 0.842,
                                      'apy_mean_30d_pct': 0.839,
                                      'stablecoin': False,
                                      'il_risk': 'no'}]},
 'agent_brief': 'Sui holds $351.3M TVL, #17 among 426 chains (0.585% of all DeFi TVL). Sui stablecoin supply is '
                '$587.5M (+6.45% 1d, +10.27% 7d), signalling inflows; USDC dominance 78.93%, USDT dominance 1.17%. '
                'Suilend leads Sui DeFi with 16.85% share (top-3 41.69%, HHI 929.1, unconcentrated). TVL-weighted Sui '
                'stablecoin APY is 4.684%, with ember USDC best at 12.462% ($1.4M TVL). Informational only; not '
                'financial advice.'}

SUI_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/sui-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Sui ecosystem size and structure: live Sui chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Sui DeFi protocols by Sui TVL (Suilend, Fluid Lending, NAVI, "
            "Avalon, SpringSui and others) with category, 1d/7d growth and share; protocol concentration "
            "(HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, with "
            "stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _SUI_NO_PARAMS,
        "output_example": _SUI_TVL_EXAMPLE,
        "tags": ["sui", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/sui-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Sui stablecoin flows and yields: live Sui stablecoin supply breakdown (USDC, "
            "USDT, USDSUI, rcUSD, BUCK, suiUSDe, FDUSD, AUSD) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT "
            "dominance; top Sui DeFi yield pools (Suilend, NAVI, Fluid, Cetus, Scallop, Bluefin, Ember and others, "
            "TVL >= $1M) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _SUI_NO_PARAMS,
        "output_example": _SUI_YS_EXAMPLE,
        "tags": ["sui", "stablecoins", "yields", "flows"],
    },
    "/v1/sui-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Sui ecosystem call: structured agent brief combining the Sui capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT dominance, and top Sui yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _SUI_NO_PARAMS,
        "output_example": _SUI_BR_EXAMPLE,
        "tags": ["sui", "ecosystem", "brief", "agent"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **SUI_PRODUCTS}

# --- Milestone #63: Flare Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows, verbose note fields
# omitted) to stay well under PayAI's 5KB output.example limit; live responses return the full lists and fields.
# DefiLlama yields /pools currently lists only 1 Flare pool (below $1M TVL), so it appears in
# largest_flare_pools_any_tvl.
_FLARE_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}
_FLARE_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T14:15:12+00:00',
 'chain': 'Flare',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'flare_chain': {'flare_tvl_usd': 98853869.73,
                 'global_tvl_rank': 25,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60673465923.3,
                 'share_of_all_defi_tvl_pct': 0.163,
                 'chains_ranked_above': [{'chain': 'Near', 'tvl_usd': 106775672.26},
                                         {'chain': 'Pharos', 'tvl_usd': 101854913.9}],
                 'chains_ranked_below': [{'chain': 'Gnosis', 'tvl_usd': 66058225.91},
                                         {'chain': 'Tempo', 'tvl_usd': 65698567.24}],
                 'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33238044453.54},
                                 {'rank': 2, 'chain': 'Base', 'tvl_usd': 4161811830.91},
                                 {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108479564.33}],
                 'chains_with_positive_tvl': 275,
                 'rank_note': None,
                 'chain_key_note': 'DefiLlama chain key "Flare"; verified live on DefiLlama /v2/chains, protocols and '
                                   'stablecoins (and yields /pools lists Flare pools).'},
 'flare_defi': {'flare_defi_protocols_count': 43,
                'flare_protocols_listed_by_defillama': 57,
                'data_note': None,
                'sum_flare_defi_protocol_tvl_usd': 207267022.05,
                'top_protocols': [{'rank': 1,
                                   'protocol': 'Firelight',
                                   'category': 'Insurance',
                                   'flare_tvl_usd': 40891654.12,
                                   'share_of_flare_defi_pct': 19.73,
                                   'tvl_change_1d_pct': 3.87,
                                   'tvl_change_7d_pct': 8.26,
                                   'overlaps_underlying': False},
                                  {'rank': 2,
                                   'protocol': 'Clearstar',
                                   'category': 'Risk Curators',
                                   'flare_tvl_usd': 35569539.27,
                                   'share_of_flare_defi_pct': 17.16,
                                   'tvl_change_1d_pct': 1.1,
                                   'tvl_change_7d_pct': 13.59,
                                   'overlaps_underlying': True},
                                  {'rank': 3,
                                   'protocol': 'Upshift',
                                   'category': 'Onchain Capital Allocator',
                                   'flare_tvl_usd': 24649642.85,
                                   'share_of_flare_defi_pct': 11.89,
                                   'tvl_change_1d_pct': 0.88,
                                   'tvl_change_7d_pct': 5.56,
                                   'overlaps_underlying': True},
                                  {'rank': 4,
                                   'protocol': 'Morpho Blue',
                                   'category': 'Lending',
                                   'flare_tvl_usd': 23228245.53,
                                   'share_of_flare_defi_pct': 11.21,
                                   'tvl_change_1d_pct': 1.27,
                                   'tvl_change_7d_pct': 3.62,
                                   'overlaps_underlying': False},
                                  {'rank': 5,
                                   'protocol': 'Kinetic',
                                   'category': 'Lending',
                                   'flare_tvl_usd': 17135268.14,
                                   'share_of_flare_defi_pct': 8.27,
                                   'tvl_change_1d_pct': 2.15,
                                   'tvl_change_7d_pct': 2.15,
                                   'overlaps_underlying': False}],
                'concentration': {'hhi': 1133.9,
                                  'hhi_label': 'unconcentrated',
                                  'top3_share_pct': 48.78,
                                  'leader': 'Firelight',
                                  'leader_share_pct': 19.73,
                                  'basis': 'share of summed Flare TVL across DeFi protocols (excludes CEX/Bridge '
                                           'categories)'},
                'tvl_weighted_change_1d_pct': 1.57,
                'tvl_weighted_change_7d_pct': 5.46,
                'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                               'momentum proxy.',
                'category_breakdown': [{'category': 'Lending', 'flare_tvl_usd': 54642305.36, 'share_pct': 26.36},
                                       {'category': 'Insurance', 'flare_tvl_usd': 40891654.12, 'share_pct': 19.73},
                                       {'category': 'Risk Curators', 'flare_tvl_usd': 39439349.48, 'share_pct': 19.03},
                                       {'category': 'Onchain Capital Allocator',
                                        'flare_tvl_usd': 28653794.13,
                                        'share_pct': 13.82}],
                'non_defi_context': [{'protocol': 'LayerZero V2', 'category': 'Bridge', 'flare_tvl_usd': 29491752.84},
                                     {'protocol': 'FAssets', 'category': 'Bridge', 'flare_tvl_usd': 9056664.99},
                                     {'protocol': 'Gate', 'category': 'CEX', 'flare_tvl_usd': 1038227.6}]},
 'summary': 'Flare chain TVL is $98.9M, rank #25 of 426 chains (0.163% of all-chain DeFi TVL). Top Flare DeFi '
            'protocols: Firelight $40.9M, Clearstar $35.6M, Upshift $24.6M. Top-3 share 48.78%, HHI 1133.9 '
            '(unconcentrated); TVL-weighted protocol change +1.57% 1d / +5.46% 7d.'}
_FLARE_YS_EXAMPLE: dict = {'as_of': '2026-12-24T14:15:13+00:00',
 'chain': 'Flare',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'flare_stablecoins': {'total_flare_stablecoin_supply_usd': 32601814.55,
                       'total_change_1d_pct': 0.29,
                       'total_change_7d_pct': -9.93,
                       'total_change_30d_pct': -11.7,
                       'net_flow_1d_usd': 95843.85,
                       'net_flow_7d_usd': -3595152.29,
                       'net_flow_30d_usd': -4318626.0,
                       'usd_pegged_supply_usd': 32601814.55,
                       'stablecoins_tracked': 3,
                       'usde_dominance_pct': 0.0,
                       'usdc_dominance_pct': 4.96,
                       'usdt_dominance_pct': 62.99,
                       'dai_dominance_pct': 0.0,
                       'frax_dominance_pct': 0.0,
                       'usdg_dominance_pct': 0.0,
                       'pyusd_dominance_pct': 0.0,
                       'usdsc_dominance_pct': 0.0,
                       'flare_stablecoins_listed_by_defillama': 3,
                       'featured': {'USDC': {'symbol': 'USDC',
                                             'supply_usd': 1616546.45,
                                             'share_pct': 4.96,
                                             'change_7d_pct': -21.69},
                                    'USDT': {'symbol': 'USDT',
                                             'supply_usd': 20535153.97,
                                             'share_pct': 62.99,
                                             'change_7d_pct': -4.92}},
                       'unpriced_stablecoins': [],
                       'no_price_stablecoins': [],
                       'depegged_stablecoins': [],
                       'priced_stablecoin_supply_usd': 32601814.55,
                       'top_stablecoins': [{'symbol': 'USDT',
                                            'supply_usd': 20535153.97,
                                            'share_pct': 62.99,
                                            'change_1d_pct': 0.47,
                                            'change_7d_pct': -4.92,
                                            'change_30d_pct': 1.68},
                                           {'symbol': 'USDX',
                                            'supply_usd': 10450114.13,
                                            'share_pct': 32.05,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': -16.62,
                                            'change_30d_pct': -25.74},
                                           {'symbol': 'USDC',
                                            'supply_usd': 1616546.45,
                                            'share_pct': 4.96,
                                            'change_1d_pct': 0.01,
                                            'change_7d_pct': -21.69,
                                            'change_30d_pct': -39.07}]},
 'flare_yields': {'min_pool_tvl_usd': 1000000.0,
                  'flare_pools_total': 59,
                  'flare_pools_above_min_tvl': 11,
                  'flare_pools_below_min_tvl': 48,
                  'data_note': None,
                  'below_min_tvl_note': None,
                  'largest_flare_pools_any_tvl': [{'project': 'kinetic',
                                                   'symbol': 'FXRP',
                                                   'pool_meta': None,
                                                   'tvl_usd': 12428362.0,
                                                   'apy_pct': 0.035,
                                                   'apy_base_pct': 0.035,
                                                   'apy_reward_pct': None,
                                                   'apy_mean_30d_pct': 0.621,
                                                   'stablecoin': False,
                                                   'il_risk': 'no'},
                                                  {'project': 'mystic-finance-lending',
                                                   'symbol': 'COREUSDT0',
                                                   'pool_meta': None,
                                                   'tvl_usd': 11703066.0,
                                                   'apy_pct': 3.221,
                                                   'apy_base_pct': 3.221,
                                                   'apy_reward_pct': None,
                                                   'apy_mean_30d_pct': 4.972,
                                                   'stablecoin': True,
                                                   'il_risk': 'no'},
                                                  {'project': 'sceptre-liquid',
                                                   'symbol': 'SFLR',
                                                   'pool_meta': 'Unstaking Cooldown: 14.5days',
                                                   'tvl_usd': 7339510.0,
                                                   'apy_pct': 7.644,
                                                   'apy_base_pct': 7.644,
                                                   'apy_reward_pct': None,
                                                   'apy_mean_30d_pct': 8.503,
                                                   'stablecoin': False,
                                                   'il_risk': 'no'}],
                  'min_tvl_note': 'Pools with TVL >= $1M; largest_flare_pools_any_tvl lists the biggest pools at any '
                                  'size.',
                  'top_pools_by_tvl': [{'project': 'kinetic',
                                        'symbol': 'FXRP',
                                        'pool_meta': None,
                                        'tvl_usd': 12428362.0,
                                        'apy_pct': 0.035,
                                        'apy_base_pct': 0.035,
                                        'apy_reward_pct': None,
                                        'apy_mean_30d_pct': 0.621,
                                        'stablecoin': False,
                                        'il_risk': 'no'},
                                       {'project': 'mystic-finance-lending',
                                        'symbol': 'COREUSDT0',
                                        'pool_meta': None,
                                        'tvl_usd': 11703066.0,
                                        'apy_pct': 3.221,
                                        'apy_base_pct': 3.221,
                                        'apy_reward_pct': None,
                                        'apy_mean_30d_pct': 4.972,
                                        'stablecoin': True,
                                        'il_risk': 'no'},
                                       {'project': 'sceptre-liquid',
                                        'symbol': 'SFLR',
                                        'pool_meta': 'Unstaking Cooldown: 14.5days',
                                        'tvl_usd': 7339510.0,
                                        'apy_pct': 7.644,
                                        'apy_base_pct': 7.644,
                                        'apy_reward_pct': None,
                                        'apy_mean_30d_pct': 8.503,
                                        'stablecoin': False,
                                        'il_risk': 'no'}],
                  'top_stablecoin_pools_by_apy': [{'project': 'clearpool-lending',
                                                   'symbol': 'USDX',
                                                   'pool_meta': 'USDX (Hex Trust)',
                                                   'tvl_usd': 5608372.0,
                                                   'apy_pct': 3.499,
                                                   'apy_base_pct': 3.499,
                                                   'apy_reward_pct': 0.0,
                                                   'apy_mean_30d_pct': 3.499,
                                                   'stablecoin': True,
                                                   'il_risk': 'no'},
                                                  {'project': 'mystic-finance-lending',
                                                   'symbol': 'COREUSDT0',
                                                   'pool_meta': None,
                                                   'tvl_usd': 11703066.0,
                                                   'apy_pct': 3.221,
                                                   'apy_base_pct': 3.221,
                                                   'apy_reward_pct': None,
                                                   'apy_mean_30d_pct': 4.972,
                                                   'stablecoin': True,
                                                   'il_risk': 'no'},
                                                  {'project': 'sparkdex-v3.1',
                                                   'symbol': 'USD₮0-USDC.E',
                                                   'pool_meta': None,
                                                   'tvl_usd': 1163331.0,
                                                   'apy_pct': 0.093,
                                                   'apy_base_pct': 0.093,
                                                   'apy_reward_pct': None,
                                                   'apy_mean_30d_pct': 0.193,
                                                   'stablecoin': True,
                                                   'il_risk': 'no'}],
                  'tvl_weighted_stablecoin_apy_pct': 3.108,
                  'best_stablecoin_pool': {'project': 'clearpool-lending',
                                           'symbol': 'USDX',
                                           'pool_meta': 'USDX (Hex Trust)',
                                           'tvl_usd': 5608372.0,
                                           'apy_pct': 3.499,
                                           'apy_base_pct': 3.499,
                                           'apy_reward_pct': 0.0,
                                           'apy_mean_30d_pct': 3.499,
                                           'stablecoin': True,
                                           'il_risk': 'no'},
                  'projects': [{'project': 'kinetic',
                                'pools_above_min_tvl': 2,
                                'tvl_usd': 14589454.0,
                                'best_stable_apy_pct': None}]},
 'summary': 'Flare stablecoin supply $32.6M (+0.29% 1d, -9.93% 7d, -11.70% 30d; 7d net flow $-3.6M); USDC dominance '
            '4.96%, USDT dominance 62.99%, DAI dominance 0.0%, FRAX dominance 0.0%. Featured: USDC $1.6M, USDT $20.5M. '
            '11 Flare pools with TVL >= $1M; TVL-weighted stablecoin APY 3.108%; best stablecoin pool '
            'clearpool-lending USDX at 3.499% APY ($5.6M).'}
_FLARE_BR_EXAMPLE: dict = {'as_of': '2026-12-24T14:15:13+00:00',
 'chain': 'Flare',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'outflows',
                   'stablecoin_supply_usd': 32601814.55,
                   'stablecoin_change_1d_pct': 0.29,
                   'stablecoin_change_7d_pct': -9.93,
                   'stablecoin_change_30d_pct': -11.7,
                   'net_flow_7d_usd': -3595152.29,
                   'protocol_tvl_weighted_change_7d_pct': 5.46,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'flare_chain': {'flare_tvl_usd': 98853869.73,
                 'global_tvl_rank': 25,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60673465923.3,
                 'share_of_all_defi_tvl_pct': 0.163,
                 'chains_ranked_above': [{'chain': 'Near', 'tvl_usd': 106775672.26},
                                         {'chain': 'Pharos', 'tvl_usd': 101854913.9}],
                 'chains_ranked_below': [{'chain': 'Gnosis', 'tvl_usd': 66058225.91},
                                         {'chain': 'Tempo', 'tvl_usd': 65698567.24}],
                 'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33238044453.54},
                                 {'rank': 2, 'chain': 'Base', 'tvl_usd': 4161811830.91},
                                 {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108479564.33}],
                 'chains_with_positive_tvl': 275,
                 'rank_note': None,
                 'chain_key_note': 'DefiLlama chain key "Flare"; verified live on DefiLlama /v2/chains, protocols and '
                                   'stablecoins (and yields /pools lists Flare pools).'},
 'top_protocols': {'leader': 'Firelight',
                   'leader_share_pct': 19.73,
                   'top3_share_pct': 48.78,
                   'hhi': 1133.9,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'Firelight',
                             'category': 'Insurance',
                             'flare_tvl_usd': 40891654.12,
                             'share_of_flare_defi_pct': 19.73,
                             'tvl_change_1d_pct': 3.87,
                             'tvl_change_7d_pct': 8.26},
                            {'protocol': 'Clearstar',
                             'category': 'Risk Curators',
                             'flare_tvl_usd': 35569539.27,
                             'share_of_flare_defi_pct': 17.16,
                             'tvl_change_1d_pct': 1.1,
                             'tvl_change_7d_pct': 13.59},
                            {'protocol': 'Upshift',
                             'category': 'Onchain Capital Allocator',
                             'flare_tvl_usd': 24649642.85,
                             'share_of_flare_defi_pct': 11.89,
                             'tvl_change_1d_pct': 0.88,
                             'tvl_change_7d_pct': 5.56}]},
 'stablecoins': {'total_flare_stablecoin_supply_usd': 32601814.55,
                 'total_change_1d_pct': 0.29,
                 'total_change_7d_pct': -9.93,
                 'total_change_30d_pct': -11.7,
                 'net_flow_7d_usd': -3595152.29,
                 'usdsc_dominance_pct': 0.0,
                 'usdc_dominance_pct': 4.96,
                 'usdt_dominance_pct': 62.99,
                 'dai_dominance_pct': 0.0,
                 'frax_dominance_pct': 0.0,
                 'featured': {'USDC': 1616546.45, 'USDT': 20535153.97},
                 'unpriced_stablecoins': []},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 3.108,
                'best_stablecoin_pool': {'project': 'clearpool-lending',
                                         'symbol': 'USDX',
                                         'pool_meta': 'USDX (Hex Trust)',
                                         'pool_id': None,
                                         'tvl_usd': 5608372.0,
                                         'apy_pct': 3.499,
                                         'apy_base_pct': 3.499,
                                         'apy_reward_pct': 0.0,
                                         'apy_mean_30d_pct': 3.499,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'clearpool-lending',
                                                 'symbol': 'USDX',
                                                 'pool_meta': 'USDX (Hex Trust)',
                                                 'tvl_usd': 5608372.0,
                                                 'apy_pct': 3.499,
                                                 'apy_base_pct': 3.499,
                                                 'apy_reward_pct': 0.0,
                                                 'apy_mean_30d_pct': 3.499,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'mystic-finance-lending',
                                                 'symbol': 'COREUSDT0',
                                                 'pool_meta': None,
                                                 'tvl_usd': 11703066.0,
                                                 'apy_pct': 3.221,
                                                 'apy_base_pct': 3.221,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 4.972,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'kinetic',
                                      'symbol': 'FXRP',
                                      'pool_meta': None,
                                      'tvl_usd': 12428362.0,
                                      'apy_pct': 0.035,
                                      'apy_base_pct': 0.035,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.621,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'mystic-finance-lending',
                                      'symbol': 'COREUSDT0',
                                      'pool_meta': None,
                                      'tvl_usd': 11703066.0,
                                      'apy_pct': 3.221,
                                      'apy_base_pct': 3.221,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 4.972,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'sceptre-liquid',
                                      'symbol': 'SFLR',
                                      'pool_meta': 'Unstaking Cooldown: 14.5days',
                                      'tvl_usd': 7339510.0,
                                      'apy_pct': 7.644,
                                      'apy_base_pct': 7.644,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 8.503,
                                      'stablecoin': False,
                                      'il_risk': 'no'}],
                'largest_flare_pools_any_tvl': [{'project': 'kinetic',
                                                 'symbol': 'FXRP',
                                                 'pool_meta': None,
                                                 'tvl_usd': 12428362.0,
                                                 'apy_pct': 0.035,
                                                 'apy_base_pct': 0.035,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 0.621,
                                                 'stablecoin': False,
                                                 'il_risk': 'no'},
                                                {'project': 'mystic-finance-lending',
                                                 'symbol': 'COREUSDT0',
                                                 'pool_meta': None,
                                                 'tvl_usd': 11703066.0,
                                                 'apy_pct': 3.221,
                                                 'apy_base_pct': 3.221,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 4.972,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}]},
 'agent_brief': 'Flare holds $98.9M TVL, #25 among 426 chains (0.163% of all DeFi TVL). Flare stablecoin supply is '
                '$32.6M (+0.29% 1d, -9.93% 7d), signalling outflows; USDC dominance 4.96%, USDT dominance 62.99%. '
                'Firelight leads Flare DeFi with 19.73% share (top-3 48.78%, HHI 1133.9, unconcentrated). TVL-weighted '
                'Flare stablecoin APY is 3.108%, with clearpool-lending USDX best at 3.499% ($5.6M TVL). Informational '
                'only; not financial advice.'}

FLARE_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/flare-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Flare ecosystem size and structure: live Flare chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Flare DeFi protocols by Flare TVL (Firelight, Clearstar, "
            "Upshift, Morpho Blue, Kinetic and others) with category, 1d/7d growth and share; protocol concentration "
            "(HHI + top-3 share) and category breakdown. DefiLlama chain key 'Flare' verified live. "
            "sources_ok / upstream_errors report upstream status, with stale-cache fallback. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _FLARE_NO_PARAMS,
        "output_example": _FLARE_TVL_EXAMPLE,
        "tags": ["flare", "flare-network", "flr", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/flare-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Flare stablecoin flows and yields: live Flare stablecoin supply breakdown (USDT, "
            "USDX, USDC and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows "
            "and USDC/USDT dominance; top Flare DeFi yield pools (TVL >= $1M plus largest_flare_pools_any_tvl) by "
            "TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups, with data-quality flags for unpriced or depegged "
            "stablecoins. No query parameters required"
        ),
        "input": {},
        "schema": _FLARE_NO_PARAMS,
        "output_example": _FLARE_YS_EXAMPLE,
        "tags": ["flare", "stablecoins", "yields", "apy", "usdc"],
    },
    "/v1/flare-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Flare ecosystem call: structured agent brief combining the Flare capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and top Flare yield pools, with a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _FLARE_NO_PARAMS,
        "output_example": _FLARE_BR_EXAMPLE,
        "tags": ["flare", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **SUI_PRODUCTS}

ALL_PRODUCTS = {**ALL_PRODUCTS, **FLARE_PRODUCTS}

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

async def _run_sui(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/sui-tvl-protocols")
async def v1_sui_tvl_protocols() -> JSONResponse:
    return await _run_sui(sui_tvl_protocols())


@app.get("/v1/sui-yields-stablecoins")
async def v1_sui_yields_stablecoins() -> JSONResponse:
    return await _run_sui(sui_yields_stablecoins())


@app.get("/v1/sui-ecosystem-brief")
async def v1_sui_ecosystem_brief() -> JSONResponse:
    return await _run_sui(sui_ecosystem_brief())


async def _run_flare(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/flare-tvl-protocols")
async def v1_flare_tvl_protocols() -> JSONResponse:
    return await _run_flare(flare_tvl_protocols())


@app.get("/v1/flare-yields-stablecoins")
async def v1_flare_yields_stablecoins() -> JSONResponse:
    return await _run_flare(flare_yields_stablecoins())


@app.get("/v1/flare-ecosystem-brief")
async def v1_flare_ecosystem_brief() -> JSONResponse:
    return await _run_flare(flare_ecosystem_brief())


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
        "sui_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in SUI_PRODUCTS.items()},
        "flare_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in FLARE_PRODUCTS.items()},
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
        "data_sources": DATA_SOURCES,
        "endpoints": {
            "GET /health": "free",
            "GET /.well-known/x402": "free discovery catalog",
            "GET /openapi.json": "free OpenAPI",
            "GET /v1/mempool-fees": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/difficulty-hashrate": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/btc-network-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Sui Ecosystem Intel]" for path, p in SUI_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Flare Ecosystem Intel]" for path, p in FLARE_PRODUCTS.items()},
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }
