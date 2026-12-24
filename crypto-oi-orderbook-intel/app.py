"""Crypto Open Interest & Orderbook Imbalance Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from beraeco import berachain_ecosystem_brief, berachain_tvl_protocols, berachain_yields_stablecoins
from neareco import near_ecosystem_brief, near_tvl_protocols, near_yields_stablecoins
from scanner import market_microstructure, oi_leaderboard, orderbook_imbalance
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
PORT = int(os.getenv("PORT", "8407"))

SERVICE_NAME = "Crypto Open Interest & Orderbook Imbalance Intel"
SERVICE_DESCRIPTION = (
    "x402-paid live crypto derivatives microstructure for agents: cross-venue perpetual open interest (USD), 24h volume, "
    "OI/volume ratio and mark/index basis (Hyperliquid, dYdX v4, Gate, Bitget, KuCoin); L2 orderbook bid/ask depth and "
    "imbalance within 0.1/0.5/1% of mid, spreads and cross-venue mid divergence (Hyperliquid, Gate, Bitget, KuCoin); and a "
    "combined OI + orderbook + funding crowding/liquidity signal per symbol. Pay per call in USDC on Base."
)

_OI_EXAMPLE = {
    "venues": {"hyperliquid": {"ok": True, "markets": 177}, "dydx": {"ok": True, "markets": 20}},
    "leaderboard": [{
        "rank": 1, "symbol": "BTC", "venues_listed": ["bitget", "dydx", "gate", "hyperliquid", "kucoin"],
        "total_open_interest_usd": 6832294373.21, "total_volume_24h_usd": 7501448824.39, "oi_to_volume_ratio": 0.9108,
        "avg_mark_index_basis_bps": -1.43, "oi_weighted_funding_rate_8h": 0.0000734,
        "per_venue": {"hyperliquid": {"open_interest_usd": 2309470918.0, "volume_24h_usd": 2162842094.0,
                                     "oi_to_volume_ratio": 1.0678, "mark_index_basis_bps": -1.696}},
    }],
}
_OB_EXAMPLE = {
    "symbol": "BTC",
    "aggregate": {
        "depth": {"0.1%": {"bid_depth_usd": 30431413.0, "ask_depth_usd": 28314654.0, "imbalance": 0.036},
                  "1.0%": {"bid_depth_usd": 297220239.0, "ask_depth_usd": 304963841.0, "imbalance": -0.0129}},
        "avg_spread_bps": 0.0689,
        "mid_price_divergence": {"median_mid": 47182.175, "max_divergence_bps": 3.8786},
    },
    "per_venue": {"hyperliquid": {"mid_price": 47188.5, "spread_bps": 0.2119,
                                  "depth": {"0.5%": {"bid_depth_usd": 54365046.0, "ask_depth_usd": 50934994.0, "imbalance": 0.0326}}}},
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/oi-leaderboard": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live cross-venue crypto perpetual open interest: open interest (USD), 24h volume (USD), "
            "OI/volume ratio, mark/index basis (bps) and funding across Hyperliquid, dYdX v4, Gate, Bitget and KuCoin, "
            "aggregated per symbol and ranked by total open interest, with per-venue breakdown and venue OI share. "
            "Optional query: symbols=BTC,ETH  limit=25"
        ),
        "input": {"limit": 25},
        "schema": {
            "properties": {
                "symbols": {"type": "string", "description": "Comma-separated base symbols to filter, e.g. BTC,ETH,SOL"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 25},
            },
        },
        "output_example": _OI_EXAMPLE,
        "tags": ["open-interest", "perpetuals", "derivatives", "hyperliquid", "crypto"],
    },
    "/v1/orderbook-imbalance": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live L2 orderbook liquidity and imbalance for a crypto perpetual: bid/ask depth (USD) within "
            "0.1%, 0.5% and 1.0% of mid-price, bid/ask imbalance ratio (bid - ask) / (bid + ask), top-of-book spread in bps, "
            "and cross-venue mid-price divergence across Hyperliquid, Gate, Bitget and KuCoin. Optional query: symbol=BTC"
        ),
        "input": {"symbol": "BTC"},
        "schema": {
            "properties": {
                "symbol": {"type": "string", "default": "BTC", "description": "Base symbol, e.g. BTC, ETH, SOL"},
            },
        },
        "output_example": _OB_EXAMPLE,
        "tags": ["orderbook", "imbalance", "liquidity", "depth", "microstructure"],
    },
    "/v1/market-microstructure": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you want one combined microstructure read for a crypto perpetual: cross-venue open interest, L2 "
            "orderbook depth and imbalance, funding rates, mark/index basis, and a crowding (crowded_long / crowded_short / "
            "balanced) plus liquidity (thin / moderate / deep) signal with reasons. Optional query: symbol=BTC"
        ),
        "input": {"symbol": "BTC"},
        "schema": {
            "properties": {
                "symbol": {"type": "string", "default": "BTC", "description": "Base symbol, e.g. BTC, ETH, SOL"},
            },
        },
        "output_example": {
            "symbol": "BTC",
            "signal": {"crowding_label": "balanced", "crowding_score": 0.0, "liquidity_label": "deep",
                       "total_open_interest_usd": 6834923105.6, "oi_to_volume_ratio": 0.912,
                       "oi_weighted_funding_apr_pct": 8.09, "book_imbalance_1pct": -0.0129},
            "open_interest": {"per_venue": {"hyperliquid": {"open_interest_usd": 2310840611.0}}},
            "orderbook": {"aggregate": _OB_EXAMPLE["aggregate"]},
            "funding": {"hyperliquid": {"funding_rate_8h": 0.0001, "funding_apr_pct": 10.95}},
        },
        "tags": ["microstructure", "open-interest", "orderbook", "funding", "crowding"],
    },
}


# --- Milestone #38: Berachain Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped) so each Bazaar extension stays under PayAI's
# discovery size limit; the live paid responses are unchanged and return full lists.
_BERA_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_BERA_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T09:19:32+00:00',
 'chain': 'Berachain',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'berachain_chain': {'berachain_tvl_usd': 19024860.02,
                     'global_tvl_rank': 49,
                     'chains_ranked': 426,
                     'all_chains_tvl_usd': 60258394868.72,
                     'share_of_all_defi_tvl_pct': 0.032,
                     'chains_ranked_above': [{'chain': 'BOT Chain', 'tvl_usd': 23038592.57},
                                             {'chain': 'Katana', 'tvl_usd': 20426335.29}],
                     'chains_ranked_below': [{'chain': 'Morph', 'tvl_usd': 18659378.02},
                                             {'chain': 'Unichain', 'tvl_usd': 18386084.24}],
                     'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33015139539.2},
                                     {'rank': 2, 'chain': 'Base', 'tvl_usd': 4104852298.03},
                                     {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4076693048.81},
                                     {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985001111.08},
                                     {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3654999272.84}]},
 'berachain_defi': {'berachain_defi_protocols_count': 89,
                    'sum_berachain_defi_protocol_tvl_usd': 42269608.18,
                    'top_protocols': [{'rank': 1,
                                       'protocol': 'Kodiak Islands',
                                       'slug': 'kodiak-islands',
                                       'category': 'Liquidity Manager',
                                       'parent_protocol': 'parent#kodiak',
                                       'berachain_tvl_usd': 10862855.52,
                                       'share_of_berachain_defi_pct': 25.7,
                                       'tvl_change_1d_pct': -0.32,
                                       'tvl_change_7d_pct': 0.44,
                                       'overlaps_underlying': False},
                                      {'rank': 2,
                                       'protocol': 'Kodiak V3',
                                       'slug': 'kodiak-v3',
                                       'category': 'Dexs',
                                       'parent_protocol': 'parent#kodiak',
                                       'berachain_tvl_usd': 8679174.88,
                                       'share_of_berachain_defi_pct': 20.53,
                                       'tvl_change_1d_pct': -1.6,
                                       'tvl_change_7d_pct': -1.35,
                                       'overlaps_underlying': False},
                                      {'rank': 3,
                                       'protocol': 'Infrared Finance',
                                       'slug': 'infrared-finance',
                                       'category': 'Liquid Staking',
                                       'parent_protocol': None,
                                       'berachain_tvl_usd': 6554974.37,
                                       'share_of_berachain_defi_pct': 15.51,
                                       'tvl_change_1d_pct': 2.68,
                                       'tvl_change_7d_pct': 7.11,
                                       'overlaps_underlying': False},
                                      {'rank': 4,
                                       'protocol': 'BEND',
                                       'slug': 'bend',
                                       'category': 'Lending',
                                       'parent_protocol': None,
                                       'berachain_tvl_usd': 4940579.02,
                                       'share_of_berachain_defi_pct': 11.69,
                                       'tvl_change_1d_pct': 0.43,
                                       'tvl_change_7d_pct': -16.13,
                                       'overlaps_underlying': False},
                                      {'rank': 5,
                                       'protocol': 'Dolomite',
                                       'slug': 'dolomite',
                                       'category': 'Lending',
                                       'parent_protocol': None,
                                       'berachain_tvl_usd': 3490407.27,
                                       'share_of_berachain_defi_pct': 8.26,
                                       'tvl_change_1d_pct': 0.33,
                                       'tvl_change_7d_pct': 3.96,
                                       'overlaps_underlying': False},
                                      {'rank': 6,
                                       'protocol': 'Concrete',
                                       'slug': 'concrete',
                                       'category': 'Onchain Capital Allocator',
                                       'parent_protocol': None,
                                       'berachain_tvl_usd': 1485764.71,
                                       'share_of_berachain_defi_pct': 3.51,
                                       'tvl_change_1d_pct': 1.39,
                                       'tvl_change_7d_pct': 6.73,
                                       'overlaps_underlying': True},
                                      {'rank': 7,
                                       'protocol': 'Noon',
                                       'slug': 'noon',
                                       'category': 'Yield',
                                       'parent_protocol': None,
                                       'berachain_tvl_usd': 1253986.83,
                                       'share_of_berachain_defi_pct': 2.97,
                                       'tvl_change_1d_pct': -0.54,
                                       'tvl_change_7d_pct': -1.39,
                                       'overlaps_underlying': False},
                                      {'rank': 8,
                                       'protocol': 'Berafarm',
                                       'slug': 'berafarm',
                                       'category': 'Yield',
                                       'parent_protocol': None,
                                       'berachain_tvl_usd': 1008406.98,
                                       'share_of_berachain_defi_pct': 2.39,
                                       'tvl_change_1d_pct': 0.26,
                                       'tvl_change_7d_pct': 0.13,
                                       'overlaps_underlying': False}],
                    'concentration': {'hhi': 1562.9,
                                      'hhi_label': 'moderate',
                                      'top3_share_pct': 61.74,
                                      'leader': 'Kodiak Islands',
                                      'leader_share_pct': 25.7,
                                      'basis': 'share of summed Berachain TVL across DeFi protocols (excludes '
                                               'CEX/Bridge categories)'},
                    'tvl_weighted_change_1d_pct': 0.13,
                    'tvl_weighted_change_7d_pct': -0.18,
                    'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                   'momentum proxy.',
                    'category_breakdown': [{'category': 'Liquidity Manager',
                                            'berachain_tvl_usd': 11314798.13,
                                            'share_pct': 26.77},
                                           {'category': 'Dexs', 'berachain_tvl_usd': 9568115.88, 'share_pct': 22.64},
                                           {'category': 'Lending', 'berachain_tvl_usd': 8928807.86, 'share_pct': 21.12},
                                           {'category': 'Liquid Staking',
                                            'berachain_tvl_usd': 6857638.29,
                                            'share_pct': 16.22},
                                           {'category': 'Yield', 'berachain_tvl_usd': 2933562.7, 'share_pct': 6.94},
                                           {'category': 'Onchain Capital Allocator',
                                            'berachain_tvl_usd': 2049452.58,
                                            'share_pct': 4.85}],
                    'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'berachain_tvl_usd': 3588745.0},
                                         {'protocol': 'Orderly Bridge',
                                          'category': 'Bridge',
                                          'berachain_tvl_usd': 1414601.87},
                                         {'protocol': 'Bybit', 'category': 'CEX', 'berachain_tvl_usd': 1187370.94}]},
 'summary': 'Berachain chain TVL is $19.0M, rank #49 of 426 chains (0.032% of all-chain DeFi TVL). Top Berachain DeFi '
            'protocols: Kodiak Islands $10.9M, Kodiak V3 $8.7M, Infrared Finance $6.6M. Top-3 share 61.74%, HHI 1562.9 '
            '(moderate); TVL-weighted protocol change +0.13% 1d / -0.18% 7d.'}

_BERA_YS_EXAMPLE: dict = {'as_of': '2026-12-24T09:19:32+00:00',
 'chain': 'Berachain',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'berachain_stablecoins': {'total_berachain_stablecoin_supply_usd': 26448269.61,
                           'total_change_1d_pct': 2.82,
                           'total_change_7d_pct': -0.49,
                           'total_change_30d_pct': -13.78,
                           'net_flow_1d_usd': 724659.76,
                           'net_flow_7d_usd': -131421.0,
                           'net_flow_30d_usd': -4226805.59,
                           'usd_pegged_supply_usd': 26448269.61,
                           'stablecoins_tracked': 13,
                           'honey_dominance_pct': 15.23,
                           'usdc_dominance_pct': 14.93,
                           'usdt_dominance_pct': 20.06,
                           'dominance_note': "HONEY is DefiLlama's BUSD (Bera USD, gecko honey-3). USDC includes "
                                             'USDC.e (bridged) if listed separately; USDT includes USDT0 if listed '
                                             'separately. BYUSD is reported only if DefiLlama tracks it on Berachain.',
                           'featured': {'HONEY': 4026832.74,
                                        'USDC': 3947986.11,
                                        'USDT': 5305453.48,
                                        'USDE': 9984989.79,
                                        'USDA': 2693684.3,
                                        'NECT': 191949.81,
                                        'RUSD': 152212.14,
                                        'PYUSD': 132123.97,
                                        'MEAD': 12874.37,
                                        'FRXUSD': 22.95},
                           'top_stablecoins': [{'symbol': 'USDe',
                                                'name': 'Ethena USDe',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.9997789919999999,
                                                'supply_usd': 9984989.79,
                                                'share_pct': 37.75,
                                                'change_1d_pct': 10.79,
                                                'change_7d_pct': 6.91,
                                                'change_30d_pct': -11.43},
                                               {'symbol': 'USDT',
                                                'name': 'Tether',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.9989,
                                                'supply_usd': 5305453.48,
                                                'share_pct': 20.06,
                                                'change_1d_pct': -2.62,
                                                'change_7d_pct': -7.59,
                                                'change_30d_pct': -15.13},
                                               {'symbol': 'HONEY',
                                                'name': 'Honey (Berachain HONEY)',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 1.0000989155549698,
                                                'supply_usd': 4026832.74,
                                                'share_pct': 15.23,
                                                'change_1d_pct': -1.28,
                                                'change_7d_pct': -3.57,
                                                'change_30d_pct': -26.6},
                                               {'symbol': 'USDC',
                                                'name': 'USD Coin',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.9998589024,
                                                'supply_usd': 3947986.11,
                                                'share_pct': 14.93,
                                                'change_1d_pct': -1.31,
                                                'change_7d_pct': -4.65,
                                                'change_30d_pct': -11.82}],
                           'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'berachain_yields': {'min_pool_tvl_usd': 1000000.0,
                      'berachain_pools_total': 24,
                      'berachain_pools_above_min_tvl': 7,
                      'top_pools_by_tvl': [{'project': 'concrete',
                                            'symbol': 'CTWBTC',
                                            'pool_meta': 'Concrete-WBTC-Vault',
                                            'pool_id': '26cd1dcf-2e42-4a3f-b2fe-ef891f90a89d',
                                            'tvl_usd': 13791258.0,
                                            'apy_pct': 0.0,
                                            'apy_base_pct': 0.0,
                                            'apy_reward_pct': None,
                                            'apy_mean_30d_pct': 0.0,
                                            'stablecoin': False,
                                            'il_risk': 'no'},
                                           {'project': 'concrete',
                                            'symbol': 'CTUSDE',
                                            'pool_meta': 'Concrete-USDe-Vault',
                                            'pool_id': '622d3daa-fd45-4ab5-8420-f1fc64a00ccf',
                                            'tvl_usd': 13438040.0,
                                            'apy_pct': 0.0,
                                            'apy_base_pct': 0.0,
                                            'apy_reward_pct': None,
                                            'apy_mean_30d_pct': 0.0,
                                            'stablecoin': True,
                                            'il_risk': 'no'},
                                           {'project': 'dolomite',
                                            'symbol': 'STBTC',
                                            'pool_meta': None,
                                            'pool_id': '074af96b-f8ad-4295-b5f6-779f3a077d2f',
                                            'tvl_usd': 11748472.0,
                                            'apy_pct': 0.0,
                                            'apy_base_pct': 0.0,
                                            'apy_reward_pct': None,
                                            'apy_mean_30d_pct': 0.0,
                                            'stablecoin': False,
                                            'il_risk': 'no'},
                                           {'project': 'concrete',
                                            'symbol': 'CTBERALBTC',
                                            'pool_meta': 'Concrete-BeraLBTC-Vault',
                                            'pool_id': 'bbc19089-a03d-4b2d-a6dc-83374fecedaa',
                                            'tvl_usd': 5071150.0,
                                            'apy_pct': 0.0,
                                            'apy_base_pct': 0.0,
                                            'apy_reward_pct': None,
                                            'apy_mean_30d_pct': 0.0,
                                            'stablecoin': False,
                                            'il_risk': 'no'}],
                      'top_stablecoin_pools_by_apy': [],
                      'tvl_weighted_stablecoin_apy_pct': None,
                      'best_stablecoin_pool': None,
                      'projects': [{'project': 'concrete',
                                    'pools_above_min_tvl': 4,
                                    'tvl_usd': 34135345.0,
                                    'best_stable_apy_pct': None},
                                   {'project': 'dolomite',
                                    'pools_above_min_tvl': 2,
                                    'tvl_usd': 13484436.0,
                                    'best_stable_apy_pct': None},
                                   {'project': 'infrared-finance',
                                    'pools_above_min_tvl': 1,
                                    'tvl_usd': 4740972.0,
                                    'best_stable_apy_pct': None}]},
 'summary': 'Berachain stablecoin supply $26.4M (+2.82% 1d, -0.49% 7d, -13.78% 30d; 7d net flow $-131.4k); HONEY '
            'dominance 15.23%, USDC dominance 14.93%, USDT dominance 20.06%. Featured: HONEY $4.0M, USDC $3.9M, USDT '
            '$5.3M, USDE $10.0M, USDA $2.7M, NECT $191.9k, RUSD $152.2k, PYUSD $132.1k, MEAD $12.9k, FRXUSD $22.95. 7 '
            'Berachain pools with TVL >= $1M; TVL-weighted stablecoin APY n/a.'}

_BERA_BR_EXAMPLE: dict = {'as_of': '2026-12-24T09:19:32+00:00',
 'chain': 'Berachain',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'neutral',
                   'stablecoin_supply_usd': 26448269.61,
                   'stablecoin_change_1d_pct': 2.82,
                   'stablecoin_change_7d_pct': -0.49,
                   'stablecoin_change_30d_pct': -13.78,
                   'net_flow_7d_usd': -131421.0,
                   'protocol_tvl_weighted_change_7d_pct': -0.18,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'berachain_chain': {'berachain_tvl_usd': 19024860.02,
                     'global_tvl_rank': 49,
                     'chains_ranked': 426,
                     'all_chains_tvl_usd': 60258394868.72,
                     'share_of_all_defi_tvl_pct': 0.032,
                     'chains_ranked_above': [{'chain': 'BOT Chain', 'tvl_usd': 23038592.57},
                                             {'chain': 'Katana', 'tvl_usd': 20426335.29}],
                     'chains_ranked_below': [{'chain': 'Morph', 'tvl_usd': 18659378.02},
                                             {'chain': 'Unichain', 'tvl_usd': 18386084.24}],
                     'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33015139539.2},
                                     {'rank': 2, 'chain': 'Base', 'tvl_usd': 4104852298.03},
                                     {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4076693048.81},
                                     {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985001111.08},
                                     {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3654999272.84}]},
 'top_protocols': {'leader': 'Kodiak Islands',
                   'leader_share_pct': 25.7,
                   'top3_share_pct': 61.74,
                   'hhi': 1562.9,
                   'hhi_label': 'moderate',
                   'top5': [{'protocol': 'Kodiak Islands',
                             'category': 'Liquidity Manager',
                             'berachain_tvl_usd': 10862855.52,
                             'share_of_berachain_defi_pct': 25.7,
                             'tvl_change_1d_pct': -0.32,
                             'tvl_change_7d_pct': 0.44},
                            {'protocol': 'Kodiak V3',
                             'category': 'Dexs',
                             'berachain_tvl_usd': 8679174.88,
                             'share_of_berachain_defi_pct': 20.53,
                             'tvl_change_1d_pct': -1.6,
                             'tvl_change_7d_pct': -1.35},
                            {'protocol': 'Infrared Finance',
                             'category': 'Liquid Staking',
                             'berachain_tvl_usd': 6554974.37,
                             'share_of_berachain_defi_pct': 15.51,
                             'tvl_change_1d_pct': 2.68,
                             'tvl_change_7d_pct': 7.11},
                            {'protocol': 'BEND',
                             'category': 'Lending',
                             'berachain_tvl_usd': 4940579.02,
                             'share_of_berachain_defi_pct': 11.69,
                             'tvl_change_1d_pct': 0.43,
                             'tvl_change_7d_pct': -16.13},
                            {'protocol': 'Dolomite',
                             'category': 'Lending',
                             'berachain_tvl_usd': 3490407.27,
                             'share_of_berachain_defi_pct': 8.26,
                             'tvl_change_1d_pct': 0.33,
                             'tvl_change_7d_pct': 3.96}]},
 'stablecoins': {'total_berachain_stablecoin_supply_usd': 26448269.61,
                 'total_change_1d_pct': 2.82,
                 'total_change_7d_pct': -0.49,
                 'total_change_30d_pct': -13.78,
                 'net_flow_7d_usd': -131421.0,
                 'honey_dominance_pct': 15.23,
                 'usdc_dominance_pct': 14.93,
                 'usdt_dominance_pct': 20.06,
                 'featured': {'HONEY': 4026832.74,
                              'USDC': 3947986.11,
                              'USDT': 5305453.48,
                              'USDE': 9984989.79,
                              'USDA': 2693684.3,
                              'NECT': 191949.81,
                              'RUSD': 152212.14,
                              'PYUSD': 132123.97,
                              'MEAD': 12874.37,
                              'FRXUSD': 22.95}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [{'project': 'concrete',
                                      'symbol': 'CTWBTC',
                                      'pool_meta': 'Concrete-WBTC-Vault',
                                      'pool_id': '26cd1dcf-2e42-4a3f-b2fe-ef891f90a89d',
                                      'tvl_usd': 13791258.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'concrete',
                                      'symbol': 'CTUSDE',
                                      'pool_meta': 'Concrete-USDe-Vault',
                                      'pool_id': '622d3daa-fd45-4ab5-8420-f1fc64a00ccf',
                                      'tvl_usd': 13438040.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'dolomite',
                                      'symbol': 'STBTC',
                                      'pool_meta': None,
                                      'pool_id': '074af96b-f8ad-4295-b5f6-779f3a077d2f',
                                      'tvl_usd': 11748472.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': False,
                                      'il_risk': 'no'}]},
 'agent_brief': 'Berachain holds $19.0M TVL, #49 among 426 chains (0.032% of all DeFi TVL). Berachain stablecoin '
                'supply is $26.4M (+2.82% 1d, -0.49% 7d), signalling neutral; HONEY dominance 15.23%, USDC dominance '
                '14.93%, USDT dominance 20.06%. Kodiak Islands leads Berachain DeFi with 25.7% share (top-3 61.74%, '
                'HHI 1562.9, moderate). No Berachain stablecoin pools with TVL >= $1M and positive APY are currently '
                'listed. Informational only; not financial advice.'}


BERA_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/berachain-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Berachain ecosystem size and structure: live Berachain chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Berachain DeFi protocols by Berachain TVL (Kodiak Islands, "
            "Kodiak V3, Infrared Finance, BEND, Dolomite, Concrete and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, "
            "with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _BERA_NO_PARAMS,
        "output_example": _BERA_TVL_EXAMPLE,
        "tags": ["berachain", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/berachain-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Berachain stablecoin flows and yields: live Berachain stablecoin supply breakdown (HONEY, "
            "USDC, USDT, USDe, USDA and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and HONEY/USDC/USDT "
            "dominance; top Berachain DeFi yield pools (Concrete, Dolomite, Infrared, Kodiak, BEX, Bend, Beraborrow and others, "
            "TVL >= $1M) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _BERA_NO_PARAMS,
        "output_example": _BERA_YS_EXAMPLE,
        "tags": ["berachain", "stablecoins", "yields", "flows"],
    },
    "/v1/berachain-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Berachain ecosystem call: structured agent brief combining the Berachain capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "HONEY/USDC/USDT dominance, and top Berachain yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _BERA_NO_PARAMS,
        "output_example": _BERA_BR_EXAMPLE,
        "tags": ["berachain", "ecosystem", "brief", "agent"],
    },
}

# --- Milestone #51: NEAR Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows, pool_id omitted) to stay well
# under PayAI's 5KB output.example limit; live responses return the full lists.
_NEAR_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_NEAR_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T12:23:24+00:00',
 'chain': 'Near',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'near_chain': {'near_tvl_usd': 107691697.18,
                'global_tvl_rank': 23,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60620554235.45,
                'share_of_all_defi_tvl_pct': 0.178,
                'chains_ranked_above': [{'chain': 'Stellar', 'tvl_usd': 179894226.55},
                                        {'chain': 'Ink', 'tvl_usd': 151072962.16}],
                'chains_ranked_below': [{'chain': 'Pharos', 'tvl_usd': 101713787.84},
                                        {'chain': 'Flare', 'tvl_usd': 98850915.19}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33233145510.28},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4136790866.61},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108053161.83},
                                {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3995444794.23},
                                {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3674919375.05}],
                'chains_with_positive_tvl': 273,
                'rank_note': None},
 'near_defi': {'near_defi_protocols_count': 24,
               'near_protocols_listed_by_defillama': 47,
               'data_note': None,
               'sum_near_defi_protocol_tvl_usd': 230539152.51,
               'top_protocols': [{'rank': 1,
                                  'protocol': 'Rhea Lend',
                                  'slug': 'rhea-lend',
                                  'category': 'Lending',
                                  'parent_protocol': 'parent#rhea-finance',
                                  'near_tvl_usd': 90973732.05,
                                  'share_of_near_defi_pct': 39.46,
                                  'tvl_change_1d_pct': 4.39,
                                  'tvl_change_7d_pct': -1.12,
                                  'overlaps_underlying': False},
                                 {'rank': 2,
                                  'protocol': 'Meta Pool Near',
                                  'slug': 'meta-pool-near',
                                  'category': 'Liquid Staking',
                                  'parent_protocol': 'parent#meta-pool',
                                  'near_tvl_usd': 47897878.06,
                                  'share_of_near_defi_pct': 20.78,
                                  'tvl_change_1d_pct': 4.91,
                                  'tvl_change_7d_pct': -1.9,
                                  'overlaps_underlying': False},
                                 {'rank': 3,
                                  'protocol': 'RHEA LST',
                                  'slug': 'rhea-lst',
                                  'category': 'Liquid Staking',
                                  'parent_protocol': 'parent#rhea-finance',
                                  'near_tvl_usd': 43090237.63,
                                  'share_of_near_defi_pct': 18.69,
                                  'tvl_change_1d_pct': 4.2,
                                  'tvl_change_7d_pct': -1.4,
                                  'overlaps_underlying': False},
                                 {'rank': 4,
                                  'protocol': 'LiNEAR Protocol',
                                  'slug': 'linear-protocol',
                                  'category': 'Liquid Staking',
                                  'parent_protocol': None,
                                  'near_tvl_usd': 27511601.07,
                                  'share_of_near_defi_pct': 11.93,
                                  'tvl_change_1d_pct': 4.72,
                                  'tvl_change_7d_pct': -1.65,
                                  'overlaps_underlying': False},
                                 {'rank': 5,
                                  'protocol': 'Rhea Dex',
                                  'slug': 'rhea-dex',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#rhea-finance',
                                  'near_tvl_usd': 15168445.59,
                                  'share_of_near_defi_pct': 6.58,
                                  'tvl_change_1d_pct': 2.58,
                                  'tvl_change_7d_pct': -3.94,
                                  'overlaps_underlying': False},
                                 {'rank': 6,
                                  'protocol': 'KAIO',
                                  'slug': 'kaio',
                                  'category': 'RWA',
                                  'parent_protocol': None,
                                  'near_tvl_usd': 3479979.85,
                                  'share_of_near_defi_pct': 1.51,
                                  'tvl_change_1d_pct': 0.01,
                                  'tvl_change_7d_pct': -0.0,
                                  'overlaps_underlying': False},
                                 {'rank': 7,
                                  'protocol': 'Jumbo Exchange',
                                  'slug': 'jumbo-exchange',
                                  'category': 'Dexs',
                                  'parent_protocol': None,
                                  'near_tvl_usd': 675154.3,
                                  'share_of_near_defi_pct': 0.29,
                                  'tvl_change_1d_pct': 4.48,
                                  'tvl_change_7d_pct': -4.15,
                                  'overlaps_underlying': False},
                                 {'rank': 8,
                                  'protocol': 'HERE Wallet staking',
                                  'slug': 'here-wallet-staking',
                                  'category': 'Liquid Staking',
                                  'parent_protocol': None,
                                  'near_tvl_usd': 491733.95,
                                  'share_of_near_defi_pct': 0.21,
                                  'tvl_change_1d_pct': 3.85,
                                  'tvl_change_7d_pct': -2.11,
                                  'overlaps_underlying': False}],
               'concentration': {'hhi': 2526.4,
                                 'hhi_label': 'highly_concentrated',
                                 'top3_share_pct': 78.93,
                                 'leader': 'Rhea Lend',
                                 'leader_share_pct': 39.46,
                                 'basis': 'share of summed Near TVL across DeFi protocols (excludes CEX/Bridge '
                                          'categories)'},
               'tvl_weighted_change_1d_pct': 4.3,
               'tvl_weighted_change_7d_pct': -1.58,
               'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                              'momentum proxy.',
               'category_breakdown': [{'category': 'Liquid Staking', 'near_tvl_usd': 119020912.2, 'share_pct': 51.63},
                                      {'category': 'Lending', 'near_tvl_usd': 91328654.06, 'share_pct': 39.62},
                                      {'category': 'Dexs', 'near_tvl_usd': 15993406.11, 'share_pct': 6.94},
                                      {'category': 'RWA', 'near_tvl_usd': 3479979.85, 'share_pct': 1.51},
                                      {'category': 'Restaking', 'near_tvl_usd': 336520.49, 'share_pct': 0.15},
                                      {'category': 'Onchain Capital Allocator',
                                       'near_tvl_usd': 238884.49,
                                       'share_pct': 0.1}],
               'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'near_tvl_usd': 326484300.57},
                                    {'protocol': 'NEAR Intents', 'category': 'Bridge', 'near_tvl_usd': 62461926.05},
                                    {'protocol': 'NEAR Bridge',
                                     'category': 'Canonical Bridge',
                                     'near_tvl_usd': 31283185.73}],
               'example_note': 'Discovery example trimmed to top 8 protocols / 6 categories / 3 non-DeFi rows; live '
                               'responses list up to 15 protocols and full category breakdowns.'},
 'summary': 'Near chain TVL is $107.7M, rank #23 of 426 chains (0.178% of all-chain DeFi TVL). Top Near DeFi '
            'protocols: Rhea Lend $91.0M, Meta Pool Near $47.9M, RHEA LST $43.1M. Top-3 share 78.93%, HHI 2526.4 '
            '(highly_concentrated); TVL-weighted protocol change +4.30% 1d / -1.58% 7d.'}

_NEAR_YS_EXAMPLE: dict = {'as_of': '2026-12-24T12:23:25+00:00',
 'chain': 'Near',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'near_stablecoins': {'total_near_stablecoin_supply_usd': 130526875.2,
                      'total_change_1d_pct': -0.01,
                      'total_change_7d_pct': -1.83,
                      'total_change_30d_pct': -2.55,
                      'net_flow_1d_usd': -13421.1,
                      'net_flow_7d_usd': -2431802.49,
                      'net_flow_30d_usd': -3420239.97,
                      'usd_pegged_supply_usd': 130526875.2,
                      'stablecoins_tracked': 7,
                      'fdusd_dominance_pct': 0.0,
                      'usde_dominance_pct': 0.0,
                      'frxusd_dominance_pct': 0.0,
                      'usdc_dominance_pct': 69.18,
                      'usdt_dominance_pct': 30.03,
                      'dai_dominance_pct': 0.58,
                      'usn_dominance_pct': 0.05,
                      'frax_dominance_pct': 0.15,
                      'tusd_dominance_pct': 0.0,
                      'busd_dominance_pct': 0.0,
                      'dominance_note': 'Shares of total Near stablecoin supply (USD value, incl. any non-USD pegs). '
                                        'USDC includes USDC.e (bridged) if listed separately; USDT includes USDT0 if '
                                        'listed separately.',
                      'near_stablecoins_listed_by_defillama': 7,
                      'top_stablecoins': [{'symbol': 'USDC',
                                           'name': 'USD Coin',
                                           'price_usd': 0.9997741799999998,
                                           'supply_usd': 90296110.93,
                                           'share_pct': 69.18,
                                           'change_1d_pct': -0.01,
                                           'change_7d_pct': -2.63,
                                           'change_30d_pct': -3.38},
                                          {'symbol': 'USDT',
                                           'name': 'Tether',
                                           'price_usd': 0.99898,
                                           'supply_usd': 39202446.92,
                                           'share_pct': 30.03,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.01,
                                           'change_30d_pct': -0.69},
                                          {'symbol': 'DAI',
                                           'name': 'Dai',
                                           'price_usd': 0.9999767940496628,
                                           'supply_usd': 759511.28,
                                           'share_pct': 0.58,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.01,
                                           'change_30d_pct': -0.01},
                                          {'symbol': 'FRAX',
                                           'name': 'Frax',
                                           'price_usd': 0.9918398919471845,
                                           'supply_usd': 199289.5,
                                           'share_pct': 0.15,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 3.31,
                                           'change_30d_pct': 4.49},
                                          {'symbol': 'USN',
                                           'name': 'USN',
                                           'price_usd': 0.085087941893,
                                           'supply_usd': 68905.32,
                                           'share_pct': 0.05,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0},
                                          {'symbol': 'TUSD',
                                           'name': 'TrueUSD',
                                           'price_usd': 0.9988573219899892,
                                           'supply_usd': 509.09,
                                           'share_pct': 0.0,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0},
                                          {'symbol': 'BUSD',
                                           'name': 'Binance USD',
                                           'price_usd': 0.9983721286117714,
                                           'supply_usd': 102.16,
                                           'share_pct': 0.0,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0}],
                      'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'near_yields': {'min_pool_tvl_usd': 1000000.0,
                 'near_pools_total': 9,
                 'near_pools_above_min_tvl': 4,
                 'near_pools_below_min_tvl': 5,
                 'data_note': None,
                 'largest_near_pools_any_tvl': [{'project': 'rhea-lst',
                                                 'symbol': 'RNEAR',
                                                 'tvl_usd': 42945031.0,
                                                 'apy_pct': 4.51,
                                                 'stablecoin': False},
                                                {'project': 'rhea-lst',
                                                 'symbol': 'XRHEA',
                                                 'tvl_usd': 3335286.0,
                                                 'apy_pct': 5.751,
                                                 'stablecoin': False},
                                                {'project': 'rhea-lend',
                                                 'symbol': 'USDC',
                                                 'tvl_usd': 1928563.0,
                                                 'apy_pct': 8.62,
                                                 'stablecoin': True},
                                                {'project': 'rhea-lend',
                                                 'symbol': 'USDT',
                                                 'tvl_usd': 1625443.0,
                                                 'apy_pct': 5.041,
                                                 'stablecoin': True}],
                 'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= $1M; '
                                 'largest_near_pools_any_tvl lists the biggest Near pools regardless of size.',
                 'top_pools_by_tvl': [{'project': 'rhea-lst',
                                       'symbol': 'RNEAR',
                                       'tvl_usd': 42945031.0,
                                       'apy_pct': 4.51,
                                       'stablecoin': False},
                                      {'project': 'rhea-lst',
                                       'symbol': 'XRHEA',
                                       'tvl_usd': 3335286.0,
                                       'apy_pct': 5.751,
                                       'stablecoin': False},
                                      {'project': 'rhea-lend',
                                       'symbol': 'USDC',
                                       'tvl_usd': 1928563.0,
                                       'apy_pct': 8.62,
                                       'stablecoin': True},
                                      {'project': 'rhea-lend',
                                       'symbol': 'USDT',
                                       'tvl_usd': 1625443.0,
                                       'apy_pct': 5.041,
                                       'stablecoin': True}],
                 'top_stablecoin_pools_by_apy': [{'project': 'rhea-lend',
                                                  'symbol': 'USDC',
                                                  'tvl_usd': 1928563.0,
                                                  'apy_pct': 8.62,
                                                  'stablecoin': True},
                                                 {'project': 'rhea-lend',
                                                  'symbol': 'USDT',
                                                  'tvl_usd': 1625443.0,
                                                  'apy_pct': 5.041,
                                                  'stablecoin': True}],
                 'tvl_weighted_stablecoin_apy_pct': 6.983,
                 'best_stablecoin_pool': {'project': 'rhea-lend',
                                          'symbol': 'USDC',
                                          'tvl_usd': 1928563.0,
                                          'apy_pct': 8.62,
                                          'stablecoin': True},
                 'projects': [{'project': 'rhea-lst',
                               'pools_above_min_tvl': 2,
                               'tvl_usd': 46280317.0,
                               'best_stable_apy_pct': None},
                              {'project': 'rhea-lend',
                               'pools_above_min_tvl': 2,
                               'tvl_usd': 3554006.0,
                               'best_stable_apy_pct': 8.62}],
                 'example_note': 'Discovery example trimmed: up to 4 pools per list, pool_id omitted, featured '
                                 'stablecoin map omitted (same rows as top_stablecoins). Live responses include full '
                                 'lists.'},
 'summary': 'Near stablecoin supply $130.5M (-0.01% 1d, -1.83% 7d, -2.55% 30d; 7d net flow $-2.4M); USDC dominance '
            '69.18%, USDT dominance 30.03%, USN dominance 0.05%, DAI dominance 0.58%, FRAX dominance 0.15%. Featured: '
            'USDC $90.3M, USDT $39.2M, USN $68.9k, DAI $759.5k, FRAX $199.3k, TUSD $509.09, BUSD $102.16. 4 Near pools '
            'with TVL >= $1M; TVL-weighted stablecoin APY 6.983%; best stablecoin pool rhea-lend USDC at 8.62% APY '
            '($1.9M).'}

_NEAR_BR_EXAMPLE: dict = {'as_of': '2026-12-24T12:23:25+00:00',
 'chain': 'Near',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'outflows',
                   'stablecoin_supply_usd': 130526875.2,
                   'stablecoin_change_1d_pct': -0.01,
                   'stablecoin_change_7d_pct': -1.83,
                   'stablecoin_change_30d_pct': -2.55,
                   'net_flow_7d_usd': -2431802.49,
                   'protocol_tvl_weighted_change_7d_pct': -1.58,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'near_chain': {'near_tvl_usd': 107691697.18,
                'global_tvl_rank': 23,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60620554235.45,
                'share_of_all_defi_tvl_pct': 0.178,
                'chains_with_positive_tvl': 273,
                'rank_note': None},
 'top_protocols': {'leader': 'Rhea Lend',
                   'leader_share_pct': 39.46,
                   'top3_share_pct': 78.93,
                   'hhi': 2526.4,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'Rhea Lend',
                             'category': 'Lending',
                             'near_tvl_usd': 90973732.05,
                             'share_of_near_defi_pct': 39.46,
                             'tvl_change_1d_pct': 4.39,
                             'tvl_change_7d_pct': -1.12},
                            {'protocol': 'Meta Pool Near',
                             'category': 'Liquid Staking',
                             'near_tvl_usd': 47897878.06,
                             'share_of_near_defi_pct': 20.78,
                             'tvl_change_1d_pct': 4.91,
                             'tvl_change_7d_pct': -1.9},
                            {'protocol': 'RHEA LST',
                             'category': 'Liquid Staking',
                             'near_tvl_usd': 43090237.63,
                             'share_of_near_defi_pct': 18.69,
                             'tvl_change_1d_pct': 4.2,
                             'tvl_change_7d_pct': -1.4},
                            {'protocol': 'LiNEAR Protocol',
                             'category': 'Liquid Staking',
                             'near_tvl_usd': 27511601.07,
                             'share_of_near_defi_pct': 11.93,
                             'tvl_change_1d_pct': 4.72,
                             'tvl_change_7d_pct': -1.65},
                            {'protocol': 'Rhea Dex',
                             'category': 'Dexs',
                             'near_tvl_usd': 15168445.59,
                             'share_of_near_defi_pct': 6.58,
                             'tvl_change_1d_pct': 2.58,
                             'tvl_change_7d_pct': -3.94}]},
 'stablecoins': {'total_near_stablecoin_supply_usd': 130526875.2,
                 'total_change_1d_pct': -0.01,
                 'total_change_7d_pct': -1.83,
                 'total_change_30d_pct': -2.55,
                 'net_flow_7d_usd': -2431802.49,
                 'usdc_dominance_pct': 69.18,
                 'usdt_dominance_pct': 30.03,
                 'usn_dominance_pct': 0.05,
                 'dai_dominance_pct': 0.58,
                 'frax_dominance_pct': 0.15,
                 'featured': {'USDC': 90296110.93,
                              'USDT': 39202446.92,
                              'USN': 68905.32,
                              'DAI': 759511.28,
                              'FRAX': 199289.5,
                              'TUSD': 509.09,
                              'BUSD': 102.16}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 6.983,
                'best_stablecoin_pool': {'project': 'rhea-lend',
                                         'symbol': 'USDC',
                                         'pool_meta': None,
                                         'tvl_usd': 1928563.0,
                                         'apy_pct': 8.62,
                                         'apy_base_pct': 8.62,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 8.386,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'rhea-lend',
                                                 'symbol': 'USDC',
                                                 'tvl_usd': 1928563.0,
                                                 'apy_pct': 8.62,
                                                 'stablecoin': True},
                                                {'project': 'rhea-lend',
                                                 'symbol': 'USDT',
                                                 'tvl_usd': 1625443.0,
                                                 'apy_pct': 5.041,
                                                 'stablecoin': True}],
                'top_pools_by_tvl': [{'project': 'rhea-lst',
                                      'symbol': 'RNEAR',
                                      'tvl_usd': 42945031.0,
                                      'apy_pct': 4.51,
                                      'stablecoin': False},
                                     {'project': 'rhea-lst',
                                      'symbol': 'XRHEA',
                                      'tvl_usd': 3335286.0,
                                      'apy_pct': 5.751,
                                      'stablecoin': False},
                                     {'project': 'rhea-lend',
                                      'symbol': 'USDC',
                                      'tvl_usd': 1928563.0,
                                      'apy_pct': 8.62,
                                      'stablecoin': True}],
                'largest_near_pools_any_tvl': [{'project': 'rhea-lst',
                                                'symbol': 'RNEAR',
                                                'tvl_usd': 42945031.0,
                                                'apy_pct': 4.51,
                                                'stablecoin': False},
                                               {'project': 'rhea-lst',
                                                'symbol': 'XRHEA',
                                                'tvl_usd': 3335286.0,
                                                'apy_pct': 5.751,
                                                'stablecoin': False},
                                               {'project': 'rhea-lend',
                                                'symbol': 'USDC',
                                                'tvl_usd': 1928563.0,
                                                'apy_pct': 8.62,
                                                'stablecoin': True}]},
 'agent_brief': 'Near holds $107.7M TVL, #23 among 426 chains (0.178% of all DeFi TVL). Near stablecoin supply is '
                '$130.5M (-0.01% 1d, -1.83% 7d), signalling outflows; USDC dominance 69.18%, USDT dominance 30.03%, '
                'USN dominance 0.05%, DAI dominance 0.58%, FRAX dominance 0.15%. Rhea Lend leads Near DeFi with 39.46% '
                'share (top-3 78.93%, HHI 2526.4, highly_concentrated). TVL-weighted Near stablecoin APY is 6.983%, '
                'with rhea-lend USDC best at 8.62% ($1.9M TVL). Informational only; not financial advice.',
 'example_note': 'Discovery example trimmed: top 3 pools per list, pool_id omitted. Live responses include full lists. '
                 'Brief pool rows keep project, symbol, TVL, APY and stablecoin flag only; neighbouring chains '
                 'omitted.'}

NEAR_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/near-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Near ecosystem size and structure: live Near chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Near DeFi protocols by Near TVL (Rhea Lend, Meta Pool Near, "
            "RHEA LST, LiNEAR Protocol, Rhea Dex, KAIO and others) with category, 1d/7d growth and share; protocol "
            "concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream "
            "status, with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _NEAR_NO_PARAMS,
        "output_example": _NEAR_TVL_EXAMPLE,
        "tags": ["near", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/near-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Near stablecoin flows and yields: live Near stablecoin supply breakdown (USDC, USDT, "
            "USN, DAI, FRAX, TUSD, BUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and dominance; top "
            "Near DeFi yield pools (TVL >= $1M plus the largest Near pools of any size) by TVL and top stablecoin pools "
            "by APY, TVL-weighted stablecoin APY and per-project rollups. No query parameters required"
        ),
        "input": {},
        "schema": _NEAR_NO_PARAMS,
        "output_example": _NEAR_YS_EXAMPLE,
        "tags": ["near", "stablecoins", "yields", "apy", "usn"],
    },
    "/v1/near-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Near ecosystem call: structured agent brief combining the Near capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and top Near yield pools, with a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _NEAR_NO_PARAMS,
        "output_example": _NEAR_BR_EXAMPLE,
        "tags": ["near", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **BERA_PRODUCTS, **NEAR_PRODUCTS}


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


@app.get("/v1/oi-leaderboard")
async def v1_oi_leaderboard(
    symbols: str | None = Query(None, description="Comma-separated base symbols, e.g. BTC,ETH"),
    limit: int = Query(25, ge=1, le=200),
) -> JSONResponse:
    return await _run(oi_leaderboard(symbols=symbols, limit=limit))


@app.get("/v1/orderbook-imbalance")
async def v1_orderbook_imbalance(
    symbol: str = Query("BTC", min_length=1, max_length=30, description="Base symbol, e.g. BTC"),
) -> JSONResponse:
    return await _run(orderbook_imbalance(symbol=symbol))


@app.get("/v1/market-microstructure")
async def v1_market_microstructure(
    symbol: str = Query("BTC", min_length=1, max_length=30, description="Base symbol, e.g. BTC"),
) -> JSONResponse:
    return await _run(market_microstructure(symbol=symbol))


async def _run_bera(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/berachain-tvl-protocols")
async def v1_berachain_tvl_protocols() -> JSONResponse:
    return await _run_bera(berachain_tvl_protocols())


@app.get("/v1/berachain-yields-stablecoins")
async def v1_berachain_yields_stablecoins() -> JSONResponse:
    return await _run_bera(berachain_yields_stablecoins())


@app.get("/v1/berachain-ecosystem-brief")
async def v1_berachain_ecosystem_brief() -> JSONResponse:
    return await _run_bera(berachain_ecosystem_brief())


async def _run_near(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/near-tvl-protocols")
async def v1_near_tvl_protocols() -> JSONResponse:
    return await _run_near(near_tvl_protocols())


@app.get("/v1/near-yields-stablecoins")
async def v1_near_yields_stablecoins() -> JSONResponse:
    return await _run_near(near_yields_stablecoins())


@app.get("/v1/near-ecosystem-brief")
async def v1_near_ecosystem_brief() -> JSONResponse:
    return await _run_near(near_ecosystem_brief())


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
        "berachain_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in BERA_PRODUCTS.items()},
        "near_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in NEAR_PRODUCTS.items()},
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
            "GET /v1/oi-leaderboard?symbols=BTC,ETH&limit=25": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/orderbook-imbalance?symbol=BTC": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/market-microstructure?symbol=BTC": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Berachain Ecosystem Intel]" for path, p in BERA_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [NEAR Ecosystem Intel]" for path, p in NEAR_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
