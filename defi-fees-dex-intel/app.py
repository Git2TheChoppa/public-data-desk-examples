"""DeFi Protocol Revenue, Fees & DEX Volume Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from bsceco import bsc_ecosystem_brief, bsc_tvl_protocols, bsc_yields_stablecoins
from stellareco import stellar_ecosystem_brief, stellar_tvl_protocols, stellar_yields_stablecoins
from scanner import dex_volume_leaders, fee_efficiency_screen, protocol_revenue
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
PORT = int(os.getenv("PORT", "8409"))

SERVICE_NAME = "DeFi Protocol Revenue, Fees & DEX Volume Intel"
SERVICE_DESCRIPTION = (
    "x402-paid live DeFi fundamentals intelligence for agents, from DefiLlama's public APIs: protocol 24h/7d/30d fees "
    "and protocol revenue, revenue-to-fee take rate and 7d momentum (optionally per chain or category); DEX spot volume "
    "leaders with 24h/7d/30d volume, market share %, 1d/7d change, parent-protocol aggregation and top chains; and a "
    "fee-efficiency screen joining fees, revenue, TVL, market cap and DEX volume to rank protocols by annualized "
    "fees/TVL yield, P/F and P/S multiples, and momentum. Pay per call in USDC on Base."
)

_REV_EXAMPLE = {
    "summary": {"protocols_matched": 3100, "fees": {"total_24h_usd": 58861758.1, "total_7d_usd": 377474457.95},
                "revenue": {"total_24h_usd": 35596780.68}, "revenue_to_fee_take_rate": {"24h": 0.6048}},
    "protocols": [{"rank": 1, "name": "Tether", "category": "Stablecoin Issuer",
                   "fees_usd": {"24h": 16945387, "7d": 118000000, "30d": 505000000},
                   "revenue_usd": {"24h": 16945387, "7d": 118000000, "30d": 505000000},
                   "revenue_to_fee_take_rate": {"24h": 1.0, "7d": 1.0, "30d": 1.0},
                   "fees_change_pct": {"1d": -1.2, "7d": 3.4}, "momentum_7d": {"label": "steady"}}],
}
_DEX_EXAMPLE = {
    "summary": {"total_24h_usd": 6372407416.19, "total_7d_usd": 39381325494.05, "change_1d_pct": -8.51, "dexs_tracked": 1769},
    "dexs": [{"rank": 1, "name": "Aero Slipstream", "parent": "aerodrome", "volume_usd": {"24h": 801815227, "7d": 4200000000},
              "market_share_pct": {"24h": 12.58}, "change_pct": {"1d": 4.1, "7d": -12.3}, "momentum": {"label": "steady"}}],
    "top_chains_by_volume_24h": [{"rank": 1, "chain": "Solana", "volume_24h_usd": 1800000000, "share_pct": 28.2}],
}
_EFF_EXAMPLE = {
    "summary": {"protocols_screened": 420, "with_mcap": 150, "median_fees_to_tvl_yield_pct": 3.1},
    "by_fees_to_tvl_yield": [{"rank": 1, "name": "Hyperliquid Perps", "category": "Derivatives", "tvl_usd": 4000000000,
                              "annualized_fees_usd": 900000000, "fees_to_tvl_yield_pct": 22.5, "mcap_usd": 12000000000,
                              "pf_ratio": 13.3, "ps_ratio": 15.1, "momentum_7d": {"label": "steady"}}],
    "lowest_pf": [{"name": "Example", "pf_ratio": 2.4}],
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/protocol-revenue": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live DeFi protocol fundamentals: 24h/7d/30d fees and protocol revenue per protocol, "
            "revenue-to-fee take rate, 1d/7d/1m fee and revenue change, 7d momentum, annualized run-rate, plus market "
            "totals and top categories by fees. Optional query: chain=Base  category=Lending  limit=30"
        ),
        "input": {"limit": 30},
        "schema": {
            "properties": {
                "chain": {"type": "string", "description": "Optional chain filter, e.g. Base, Ethereum, Solana, Arbitrum"},
                "category": {"type": "string", "description": "Optional DefiLlama category filter, e.g. Dexs, Lending, Derivatives, Liquid Staking"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30},
            },
        },
        "output_example": _REV_EXAMPLE,
        "tags": ["defi", "fees", "revenue", "fundamentals", "defillama"],
    },
    "/v1/dex-volume-leaders": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live DEX spot volume leaders: 24h/7d/30d volume per DEX, market share %, 1d/7d/1m change, "
            "momentum, parent-protocol aggregation (e.g. Uniswap V2+V3+V4), top chains by 24h volume, and top 1d gainers. "
            "Optional query: chain=Base  limit=30"
        ),
        "input": {"limit": 30},
        "schema": {
            "properties": {
                "chain": {"type": "string", "description": "Optional chain filter, e.g. Base, Ethereum, Solana, Arbitrum"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30},
            },
        },
        "output_example": _DEX_EXAMPLE,
        "tags": ["dex", "volume", "market-share", "defi", "defillama"],
    },
    "/v1/fee-efficiency-screen": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you want a DeFi valuation / capital-efficiency screen: protocols joined across fees, revenue, TVL, "
            "token market cap and DEX volume, ranked by annualized fees/TVL yield, with revenue/TVL yield, P/F "
            "(mcap / annualized fees) and P/S (mcap / annualized revenue) multiples, take rate and 7d momentum, plus "
            "lowest P/F and P/S lists. Optional query: min_tvl_usd=10000000  limit=30"
        ),
        "input": {"min_tvl_usd": 10000000, "limit": 30},
        "schema": {
            "properties": {
                "min_tvl_usd": {"type": "number", "minimum": 0, "default": 10000000, "description": "Minimum TVL (USD) to include"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30},
            },
        },
        "output_example": _EFF_EXAMPLE,
        "tags": ["defi", "valuation", "pf-ratio", "ps-ratio", "capital-efficiency", "tvl", "defillama"],
    },
}


# --- Milestone #30: BNB Smart Chain (BSC) Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped) so each Bazaar extension stays under PayAI's
# discovery size limit; the live paid responses are unchanged and return full lists.
_BSC_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_BSC_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T07:40:55+00:00',
 'chain': 'BSC',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'bsc_chain': {'bsc_tvl_usd': 3640509081.22,
               'global_tvl_rank': 5,
               'chains_ranked': 426,
               'all_chains_tvl_usd': 60068182048.92,
               'share_of_all_defi_tvl_pct': 6.061,
               'chains_ranked_above': [{'chain': 'Solana', 'tvl_usd': 4061670716.12},
                                       {'chain': 'Tron', 'tvl_usd': 3985630597.88}],
               'chains_ranked_below': [{'chain': 'Hyperliquid L1', 'tvl_usd': 2321950025.42},
                                       {'chain': 'Arbitrum', 'tvl_usd': 1091373255.57}],
               'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32879582584.69},
                               {'rank': 2, 'chain': 'Base', 'tvl_usd': 4089568458.38},
                               {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4061670716.12},
                               {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985630597.88},
                               {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3640509081.22}]},
 'bsc_defi': {'bsc_defi_protocols_count': 774,
              'sum_bsc_defi_protocol_tvl_usd': 5521788420.09,
              'top_protocols': [{'rank': 1,
                                 'protocol': 'PancakeSwap AMM',
                                 'slug': 'pancakeswap-amm',
                                 'category': 'Dexs',
                                 'parent_protocol': 'parent#pancakeswap',
                                 'bsc_tvl_usd': 1023008620.03,
                                 'share_of_bsc_defi_pct': 18.53,
                                 'tvl_change_1d_pct': 0.95,
                                 'tvl_change_7d_pct': 2.32,
                                 'overlaps_underlying': False},
                                {'rank': 2,
                                 'protocol': 'Venus Core Pool',
                                 'slug': 'venus-core-pool',
                                 'category': 'Lending',
                                 'parent_protocol': 'parent#venus-finance',
                                 'bsc_tvl_usd': 765373987.65,
                                 'share_of_bsc_defi_pct': 13.86,
                                 'tvl_change_1d_pct': 1.97,
                                 'tvl_change_7d_pct': 2.85,
                                 'overlaps_underlying': False},
                                {'rank': 3,
                                 'protocol': 'Lista Lending',
                                 'slug': 'lista-lending',
                                 'category': 'Lending',
                                 'parent_protocol': 'parent#lista-dao',
                                 'bsc_tvl_usd': 608850112.95,
                                 'share_of_bsc_defi_pct': 11.03,
                                 'tvl_change_1d_pct': 1.33,
                                 'tvl_change_7d_pct': -0.12,
                                 'overlaps_underlying': False},
                                {'rank': 4,
                                 'protocol': 'PancakeSwap AMM V3',
                                 'slug': 'pancakeswap-amm-v3',
                                 'category': 'Dexs',
                                 'parent_protocol': 'parent#pancakeswap',
                                 'bsc_tvl_usd': 480022808.01,
                                 'share_of_bsc_defi_pct': 8.69,
                                 'tvl_change_1d_pct': 16.46,
                                 'tvl_change_7d_pct': -0.11,
                                 'overlaps_underlying': False},
                                {'rank': 5,
                                 'protocol': 'Lista Liquid Staking',
                                 'slug': 'lista-liquid-staking',
                                 'category': 'Liquid Staking',
                                 'parent_protocol': 'parent#lista-dao',
                                 'bsc_tvl_usd': 437949734.26,
                                 'share_of_bsc_defi_pct': 7.93,
                                 'tvl_change_1d_pct': 1.64,
                                 'tvl_change_7d_pct': 6.26,
                                 'overlaps_underlying': False},
                                {'rank': 6,
                                 'protocol': 'Gauntlet',
                                 'slug': 'gauntlet',
                                 'category': 'Risk Curators',
                                 'parent_protocol': None,
                                 'bsc_tvl_usd': 384753942.47,
                                 'share_of_bsc_defi_pct': 6.97,
                                 'tvl_change_1d_pct': 0.18,
                                 'tvl_change_7d_pct': 4.12,
                                 'overlaps_underlying': True},
                                {'rank': 7,
                                 'protocol': 'Binance staked ETH',
                                 'slug': 'binance-staked-eth',
                                 'category': 'Liquid Staking',
                                 'parent_protocol': None,
                                 'bsc_tvl_usd': 326732179.65,
                                 'share_of_bsc_defi_pct': 5.92,
                                 'tvl_change_1d_pct': 0.92,
                                 'tvl_change_7d_pct': 10.21,
                                 'overlaps_underlying': False},
                                {'rank': 8,
                                 'protocol': 'Aave V3',
                                 'slug': 'aave-v3',
                                 'category': 'Lending',
                                 'parent_protocol': 'parent#aave',
                                 'bsc_tvl_usd': 152073281.99,
                                 'share_of_bsc_defi_pct': 2.75,
                                 'tvl_change_1d_pct': 1.6,
                                 'tvl_change_7d_pct': 6.48,
                                 'overlaps_underlying': False}],
              'concentration': {'hhi': 910.5,
                                'hhi_label': 'unconcentrated',
                                'top3_share_pct': 43.41,
                                'leader': 'PancakeSwap AMM',
                                'leader_share_pct': 18.53,
                                'basis': 'share of summed BSC TVL across DeFi protocols (excludes CEX/Bridge '
                                         'categories)'},
              'tvl_weighted_change_1d_pct': 2.4,
              'tvl_weighted_change_7d_pct': 2.98,
              'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                             'momentum proxy.',
              'category_breakdown': [{'category': 'Dexs', 'bsc_tvl_usd': 1751850908.98, 'share_pct': 31.73},
                                     {'category': 'Lending', 'bsc_tvl_usd': 1541345338.41, 'share_pct': 27.91},
                                     {'category': 'Liquid Staking', 'bsc_tvl_usd': 765231484.65, 'share_pct': 13.86},
                                     {'category': 'Basis Trading', 'bsc_tvl_usd': 406462879.64, 'share_pct': 7.36},
                                     {'category': 'Risk Curators', 'bsc_tvl_usd': 386386908.16, 'share_pct': 7.0},
                                     {'category': 'Yield', 'bsc_tvl_usd': 191789368.5, 'share_pct': 3.47}],
              'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'bsc_tvl_usd': 3118568981.78},
                                   {'protocol': 'Gate', 'category': 'CEX', 'bsc_tvl_usd': 561269430.65},
                                   {'protocol': 'Bitget', 'category': 'CEX', 'bsc_tvl_usd': 485467749.47}]},
 'summary': 'BSC chain TVL is $3.64B, rank #5 of 426 chains (6.061% of all-chain DeFi TVL). Top BSC DeFi protocols: '
            'PancakeSwap AMM $1.02B, Venus Core Pool $765.4M, Lista Lending $608.9M. Top-3 share 43.41%, HHI 910.5 '
            '(unconcentrated); TVL-weighted protocol change +2.40% 1d / +2.98% 7d.'}

_BSC_YS_EXAMPLE: dict = {'as_of': '2026-12-24T07:40:55+00:00',
 'chain': 'BSC',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'bsc_stablecoins': {'total_bsc_stablecoin_supply_usd': 14100685843.32,
                     'total_change_1d_pct': 2.88,
                     'total_change_7d_pct': 2.67,
                     'total_change_30d_pct': 1.95,
                     'net_flow_1d_usd': 395076672.04,
                     'net_flow_7d_usd': 366244454.29,
                     'net_flow_30d_usd': 269821701.97,
                     'usd_pegged_supply_usd': 14097283375.95,
                     'stablecoins_tracked': 73,
                     'usdc_dominance_pct': 10.56,
                     'usdt_dominance_pct': 64.08,
                     'dominance_note': 'USDC includes USDC.e (bridged); USDT includes USDT0 if listed separately.',
                     'featured': {'USDT': 9035348796.18,
                                  'USDC': 1488398658.18,
                                  'U': 1120562732.34,
                                  'USD1': 892891692.57,
                                  'USDX': 528473467.52,
                                  'BUSD': 230647561.08,
                                  'FDUSD': 53767400.21,
                                  'DAI': 25611817.61,
                                  'USDD': 18664503.7},
                     'top_stablecoins': [{'symbol': 'USDT',
                                          'name': 'Tether',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.99882,
                                          'supply_usd': 9035348796.18,
                                          'share_pct': 64.08,
                                          'change_1d_pct': -1.51,
                                          'change_7d_pct': -1.51,
                                          'change_30d_pct': -1.51},
                                         {'symbol': 'USDC',
                                          'name': 'USD Coin',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.999768879,
                                          'supply_usd': 1488398658.18,
                                          'share_pct': 10.56,
                                          'change_1d_pct': -0.02,
                                          'change_7d_pct': -0.02,
                                          'change_30d_pct': -0.02},
                                         {'symbol': 'U',
                                          'name': 'United Stables',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 1.000061935042615,
                                          'supply_usd': 1120562732.34,
                                          'share_pct': 7.95,
                                          'change_1d_pct': 0.0,
                                          'change_7d_pct': 1.91,
                                          'change_30d_pct': 9.91},
                                         {'symbol': 'USD1',
                                          'name': 'World Liberty Financial USD',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.9986302242,
                                          'supply_usd': 892891692.57,
                                          'share_pct': 6.33,
                                          'change_1d_pct': 0.0,
                                          'change_7d_pct': -0.78,
                                          'change_30d_pct': -18.5}],
                     'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'bsc_yields': {'min_pool_tvl_usd': 1000000.0,
                'bsc_pools_total': 493,
                'bsc_pools_above_min_tvl': 65,
                'top_pools_by_tvl': [{'project': 'circle-usyc',
                                      'symbol': 'USYC',
                                      'pool_meta': None,
                                      'pool_id': '7c0a89c7-70cf-460c-b62e-cb278bf97e8f',
                                      'tvl_usd': 2504174182.0,
                                      'apy_pct': 3.572,
                                      'apy_base_pct': 3.572,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 3.551,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'lista-liquid-staking',
                                      'symbol': 'SLISBNB',
                                      'pool_meta': None,
                                      'pool_id': '50bb5f69-85ea-4f70-81da-3661a1633fc4',
                                      'tvl_usd': 438902882.0,
                                      'apy_pct': 0.771,
                                      'apy_base_pct': 0.771,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.716,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'binance-staked-eth',
                                      'symbol': 'WBETH',
                                      'pool_meta': None,
                                      'pool_id': '566c64cb-c1ec-4027-bb67-1e9326d6d48a',
                                      'tvl_usd': 327828109.0,
                                      'apy_pct': 2.132,
                                      'apy_base_pct': 2.132,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 2.376,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'blackrock-buidl',
                                      'symbol': 'BUIDL',
                                      'pool_meta': None,
                                      'pool_id': '55402b0b-af35-452b-b015-627b4233f0f1',
                                      'tvl_usd': 271177372.0,
                                      'apy_pct': 4.124,
                                      'apy_base_pct': 4.124,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 4.004,
                                      'stablecoin': False,
                                      'il_risk': 'no'}],
                'top_stablecoin_pools_by_apy': [{'project': 'unitas-usdu',
                                                 'symbol': 'SUSDU',
                                                 'pool_meta': None,
                                                 'pool_id': '3e78432a-f58b-46b2-ba69-1b446efc3e21',
                                                 'tvl_usd': 49348543.0,
                                                 'apy_pct': 16.091,
                                                 'apy_base_pct': 16.091,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 14.968,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'zerobase-cedefi',
                                                 'symbol': 'USDT',
                                                 'pool_meta': None,
                                                 'pool_id': 'a116d53b-69ab-4665-a7c1-6813b3ebb728',
                                                 'tvl_usd': 15221013.0,
                                                 'apy_pct': 8.76,
                                                 'apy_base_pct': 6.76,
                                                 'apy_reward_pct': 2.0,
                                                 'apy_mean_30d_pct': 8.76,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'zerobase-cedefi',
                                                 'symbol': 'USDC',
                                                 'pool_meta': None,
                                                 'pool_id': '51a44bca-7228-4138-a61f-fab53b7ef4c2',
                                                 'tvl_usd': 1491890.0,
                                                 'apy_pct': 8.76,
                                                 'apy_base_pct': 6.76,
                                                 'apy_reward_pct': 2.0,
                                                 'apy_mean_30d_pct': 8.76,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'tvl_weighted_stablecoin_apy_pct': 3.888,
                'best_stablecoin_pool': {'project': 'unitas-usdu',
                                         'symbol': 'SUSDU',
                                         'pool_meta': None,
                                         'pool_id': '3e78432a-f58b-46b2-ba69-1b446efc3e21',
                                         'tvl_usd': 49348543.0,
                                         'apy_pct': 16.091,
                                         'apy_base_pct': 16.091,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 14.968,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'projects': [{'project': 'circle-usyc',
                              'pools_above_min_tvl': 1,
                              'tvl_usd': 2504174182.0,
                              'best_stable_apy_pct': None},
                             {'project': 'venus-core-pool',
                              'pools_above_min_tvl': 18,
                              'tvl_usd': 761354492.0,
                              'best_stable_apy_pct': 2.833},
                             {'project': 'lista-liquid-staking',
                              'pools_above_min_tvl': 1,
                              'tvl_usd': 438902882.0,
                              'best_stable_apy_pct': None}]},
 'summary': 'BSC stablecoin supply $14.10B (+2.88% 1d, +2.67% 7d, +1.95% 30d; 7d net flow $366.2M); USDC dominance '
            '10.56%, USDT dominance 64.08%. Featured: USDT $9.04B, USDC $1.49B, U $1.12B, USD1 $892.9M, USDX $528.5M, '
            'BUSD $230.6M, FDUSD $53.8M, DAI $25.6M, USDD $18.7M. 65 BSC pools with TVL >= $1M; TVL-weighted '
            'stablecoin APY 3.888%; best stablecoin pool unitas-usdu SUSDU at 16.091% APY ($49.3M).'}

_BSC_BR_EXAMPLE: dict = {'as_of': '2026-12-24T07:40:55+00:00',
 'chain': 'BSC',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 14100685843.32,
                   'stablecoin_change_1d_pct': 2.88,
                   'stablecoin_change_7d_pct': 2.67,
                   'stablecoin_change_30d_pct': 1.95,
                   'net_flow_7d_usd': 366244454.29,
                   'protocol_tvl_weighted_change_7d_pct': 2.98,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'bsc_chain': {'bsc_tvl_usd': 3640509081.22,
               'global_tvl_rank': 5,
               'chains_ranked': 426,
               'all_chains_tvl_usd': 60068182048.92,
               'share_of_all_defi_tvl_pct': 6.061,
               'chains_ranked_above': [{'chain': 'Solana', 'tvl_usd': 4061670716.12},
                                       {'chain': 'Tron', 'tvl_usd': 3985630597.88}],
               'chains_ranked_below': [{'chain': 'Hyperliquid L1', 'tvl_usd': 2321950025.42},
                                       {'chain': 'Arbitrum', 'tvl_usd': 1091373255.57}],
               'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32879582584.69},
                               {'rank': 2, 'chain': 'Base', 'tvl_usd': 4089568458.38},
                               {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4061670716.12},
                               {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985630597.88},
                               {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3640509081.22}]},
 'top_protocols': {'leader': 'PancakeSwap AMM',
                   'leader_share_pct': 18.53,
                   'top3_share_pct': 43.41,
                   'hhi': 910.5,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'PancakeSwap AMM',
                             'category': 'Dexs',
                             'bsc_tvl_usd': 1023008620.03,
                             'share_of_bsc_defi_pct': 18.53,
                             'tvl_change_1d_pct': 0.95,
                             'tvl_change_7d_pct': 2.32},
                            {'protocol': 'Venus Core Pool',
                             'category': 'Lending',
                             'bsc_tvl_usd': 765373987.65,
                             'share_of_bsc_defi_pct': 13.86,
                             'tvl_change_1d_pct': 1.97,
                             'tvl_change_7d_pct': 2.85},
                            {'protocol': 'Lista Lending',
                             'category': 'Lending',
                             'bsc_tvl_usd': 608850112.95,
                             'share_of_bsc_defi_pct': 11.03,
                             'tvl_change_1d_pct': 1.33,
                             'tvl_change_7d_pct': -0.12},
                            {'protocol': 'PancakeSwap AMM V3',
                             'category': 'Dexs',
                             'bsc_tvl_usd': 480022808.01,
                             'share_of_bsc_defi_pct': 8.69,
                             'tvl_change_1d_pct': 16.46,
                             'tvl_change_7d_pct': -0.11},
                            {'protocol': 'Lista Liquid Staking',
                             'category': 'Liquid Staking',
                             'bsc_tvl_usd': 437949734.26,
                             'share_of_bsc_defi_pct': 7.93,
                             'tvl_change_1d_pct': 1.64,
                             'tvl_change_7d_pct': 6.26}]},
 'stablecoins': {'total_bsc_stablecoin_supply_usd': 14100685843.32,
                 'total_change_1d_pct': 2.88,
                 'total_change_7d_pct': 2.67,
                 'total_change_30d_pct': 1.95,
                 'net_flow_7d_usd': 366244454.29,
                 'usdc_dominance_pct': 10.56,
                 'usdt_dominance_pct': 64.08,
                 'featured': {'USDT': 9035348796.18,
                              'USDC': 1488398658.18,
                              'U': 1120562732.34,
                              'USD1': 892891692.57,
                              'USDX': 528473467.52,
                              'BUSD': 230647561.08,
                              'FDUSD': 53767400.21,
                              'DAI': 25611817.61,
                              'USDD': 18664503.7}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 3.888,
                'best_stablecoin_pool': {'project': 'unitas-usdu',
                                         'symbol': 'SUSDU',
                                         'pool_meta': None,
                                         'pool_id': '3e78432a-f58b-46b2-ba69-1b446efc3e21',
                                         'tvl_usd': 49348543.0,
                                         'apy_pct': 16.091,
                                         'apy_base_pct': 16.091,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 14.968,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'unitas-usdu',
                                                 'symbol': 'SUSDU',
                                                 'pool_meta': None,
                                                 'pool_id': '3e78432a-f58b-46b2-ba69-1b446efc3e21',
                                                 'tvl_usd': 49348543.0,
                                                 'apy_pct': 16.091,
                                                 'apy_base_pct': 16.091,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 14.968,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'zerobase-cedefi',
                                                 'symbol': 'USDT',
                                                 'pool_meta': None,
                                                 'pool_id': 'a116d53b-69ab-4665-a7c1-6813b3ebb728',
                                                 'tvl_usd': 15221013.0,
                                                 'apy_pct': 8.76,
                                                 'apy_base_pct': 6.76,
                                                 'apy_reward_pct': 2.0,
                                                 'apy_mean_30d_pct': 8.76,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'circle-usyc',
                                      'symbol': 'USYC',
                                      'pool_meta': None,
                                      'pool_id': '7c0a89c7-70cf-460c-b62e-cb278bf97e8f',
                                      'tvl_usd': 2504174182.0,
                                      'apy_pct': 3.572,
                                      'apy_base_pct': 3.572,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 3.551,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'lista-liquid-staking',
                                      'symbol': 'SLISBNB',
                                      'pool_meta': None,
                                      'pool_id': '50bb5f69-85ea-4f70-81da-3661a1633fc4',
                                      'tvl_usd': 438902882.0,
                                      'apy_pct': 0.771,
                                      'apy_base_pct': 0.771,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.716,
                                      'stablecoin': False,
                                      'il_risk': 'no'}]},
 'agent_brief': 'BSC holds $3.64B TVL, #5 among 426 chains (6.061% of all DeFi TVL). BSC stablecoin supply is $14.10B '
                '(+2.88% 1d, +2.67% 7d), signalling inflows; USDC dominance 10.56%, USDT dominance 64.08%. PancakeSwap '
                'AMM leads BSC DeFi with 18.53% share (top-3 43.41%, HHI 910.5, unconcentrated). TVL-weighted BSC '
                'stablecoin APY is 3.888%, with unitas-usdu SUSDU best at 16.091% ($49.3M TVL). Informational only; '
                'not financial advice.'}

BSC_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/bsc-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need BNB Smart Chain (BSC) ecosystem size and structure: live BSC chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top BSC DeFi protocols by BSC TVL (PancakeSwap, Venus, Lista DAO, "
            "Gauntlet, Binance staked ETH, Aave V3 and others) with category, 1d/7d growth and share; protocol concentration "
            "(HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, with "
            "stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _BSC_NO_PARAMS,
        "output_example": _BSC_TVL_EXAMPLE,
        "tags": ["bsc", "bnb-chain", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/bsc-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need BSC stablecoin flows and yields: live BSC stablecoin supply breakdown (USDT, USDC, U, USD1, "
            "USDX, BUSD, FDUSD, DAI, USDD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and "
            "USDT/USDC dominance; top BSC DeFi yield pools (PancakeSwap, Venus, Lista DAO, Pendle, Aave V3, Uniswap V3 "
            "and others, TVL >= $1M) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY "
            "and per-project rollups. No query parameters required"
        ),
        "input": {},
        "schema": _BSC_NO_PARAMS,
        "output_example": _BSC_YS_EXAMPLE,
        "tags": ["bsc", "bnb-chain", "stablecoins", "yields", "flows"],
    },
    "/v1/bsc-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a BNB Smart Chain (BSC) ecosystem call: structured agent brief combining the BSC capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDT/USDC dominance, and top BSC yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _BSC_NO_PARAMS,
        "output_example": _BSC_BR_EXAMPLE,
        "tags": ["bsc", "bnb-chain", "ecosystem", "brief", "agent"],
    },
}

# --- Milestone #52: Stellar Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows, pool_id omitted) to stay well
# under PayAI's 5KB output.example limit; live responses return the full lists.
_STELLAR_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_STELLAR_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T12:32:27+00:00',
 'chain': 'Stellar',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'stellar_chain': {'stellar_tvl_usd': 179836941.9,
                   'global_tvl_rank': 21,
                   'chains_ranked': 426,
                   'all_chains_tvl_usd': 60582673305.07,
                   'share_of_all_defi_tvl_pct': 0.297,
                   'chains_ranked_above': [{'chain': 'X Layer', 'tvl_usd': 267571540.85},
                                           {'chain': 'Provenance', 'tvl_usd': 200072336.63}],
                   'chains_ranked_below': [{'chain': 'Ink', 'tvl_usd': 151164103.79},
                                           {'chain': 'Near', 'tvl_usd': 107687895.74}],
                   'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33206993895.41},
                                   {'rank': 2, 'chain': 'Base', 'tvl_usd': 4136798081.74},
                                   {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4107499970.82},
                                   {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3991433182.6},
                                   {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3674506774.3}],
                   'chains_with_positive_tvl': 273,
                   'rank_note': None},
 'stellar_defi': {'stellar_defi_protocols_count': 29,
                  'stellar_protocols_listed_by_defillama': 50,
                  'data_note': None,
                  'sum_stellar_defi_protocol_tvl_usd': 675459018.48,
                  'top_protocols': [{'rank': 1,
                                     'protocol': 'Upshift',
                                     'slug': 'upshift',
                                     'category': 'Onchain Capital Allocator',
                                     'parent_protocol': None,
                                     'stellar_tvl_usd': 238671696.66,
                                     'share_of_stellar_defi_pct': 35.33,
                                     'tvl_change_1d_pct': 0.86,
                                     'tvl_change_7d_pct': 5.63,
                                     'overlaps_underlying': True},
                                    {'rank': 2,
                                     'protocol': 'Stellar DeFi Hub',
                                     'slug': 'stellar-defi-hub',
                                     'category': 'Farm',
                                     'parent_protocol': 'parent#sentora',
                                     'stellar_tvl_usd': 196246772.04,
                                     'share_of_stellar_defi_pct': 29.05,
                                     'tvl_change_1d_pct': 2.91,
                                     'tvl_change_7d_pct': 28.67,
                                     'overlaps_underlying': False},
                                    {'rank': 3,
                                     'protocol': 'Blend Pools V2',
                                     'slug': 'blend-pools-v2',
                                     'category': 'Lending',
                                     'parent_protocol': 'parent#blend',
                                     'stellar_tvl_usd': 92136549.06,
                                     'share_of_stellar_defi_pct': 13.64,
                                     'tvl_change_1d_pct': 1.42,
                                     'tvl_change_7d_pct': -8.13,
                                     'overlaps_underlying': False},
                                    {'rank': 4,
                                     'protocol': 'Gami Labs',
                                     'slug': 'gami-labs',
                                     'category': 'Risk Curators',
                                     'parent_protocol': None,
                                     'stellar_tvl_usd': 41994863.04,
                                     'share_of_stellar_defi_pct': 6.22,
                                     'tvl_change_1d_pct': 0.29,
                                     'tvl_change_7d_pct': 2.73,
                                     'overlaps_underlying': True},
                                    {'rank': 5,
                                     'protocol': 'Aquarius Stellar',
                                     'slug': 'aquarius-stellar',
                                     'category': 'Dexs',
                                     'parent_protocol': None,
                                     'stellar_tvl_usd': 34236426.45,
                                     'share_of_stellar_defi_pct': 5.07,
                                     'tvl_change_1d_pct': 0.73,
                                     'tvl_change_7d_pct': 1.67,
                                     'overlaps_underlying': False},
                                    {'rank': 6,
                                     'protocol': 'DeFindex',
                                     'slug': 'defindex',
                                     'category': 'Yield Aggregator',
                                     'parent_protocol': None,
                                     'stellar_tvl_usd': 17596786.22,
                                     'share_of_stellar_defi_pct': 2.61,
                                     'tvl_change_1d_pct': 0.55,
                                     'tvl_change_7d_pct': 2.42,
                                     'overlaps_underlying': False},
                                    {'rank': 7,
                                     'protocol': 'Sushi Stellar',
                                     'slug': 'sushi-stellar',
                                     'category': 'Dexs',
                                     'parent_protocol': 'parent#sushi',
                                     'stellar_tvl_usd': 15445497.51,
                                     'share_of_stellar_defi_pct': 2.29,
                                     'tvl_change_1d_pct': -4.67,
                                     'tvl_change_7d_pct': -4.75,
                                     'overlaps_underlying': False},
                                    {'rank': 8,
                                     'protocol': 'Templar Lending',
                                     'slug': 'templar-lending',
                                     'category': 'Lending',
                                     'parent_protocol': 'parent#templar-protocol',
                                     'stellar_tvl_usd': 10691761.41,
                                     'share_of_stellar_defi_pct': 1.58,
                                     'tvl_change_1d_pct': 1.58,
                                     'tvl_change_7d_pct': 2.86,
                                     'overlaps_underlying': False}],
                  'concentration': {'hhi': 2361.2,
                                    'hhi_label': 'moderate',
                                    'top3_share_pct': 78.03,
                                    'leader': 'Upshift',
                                    'leader_share_pct': 35.33,
                                    'basis': 'share of summed Stellar TVL across DeFi protocols (excludes CEX/Bridge '
                                             'categories)'},
                  'tvl_weighted_change_1d_pct': 1.37,
                  'tvl_weighted_change_7d_pct': 9.29,
                  'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                 'momentum proxy.',
                  'category_breakdown': [{'category': 'Onchain Capital Allocator',
                                          'stellar_tvl_usd': 238671696.66,
                                          'share_pct': 35.33},
                                         {'category': 'Farm', 'stellar_tvl_usd': 196255925.48, 'share_pct': 29.06},
                                         {'category': 'Lending', 'stellar_tvl_usd': 106861748.65, 'share_pct': 15.82},
                                         {'category': 'Dexs', 'stellar_tvl_usd': 66649617.05, 'share_pct': 9.87},
                                         {'category': 'Risk Curators',
                                          'stellar_tvl_usd': 41994863.04,
                                          'share_pct': 6.22},
                                         {'category': 'Yield Aggregator',
                                          'stellar_tvl_usd': 17620490.08,
                                          'share_pct': 2.61}],
                  'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'stellar_tvl_usd': 292025668.57},
                                       {'protocol': 'Bitstamp', 'category': 'CEX', 'stellar_tvl_usd': 20157720.99},
                                       {'protocol': 'Poloniex', 'category': 'CEX', 'stellar_tvl_usd': 13191749.91}],
                  'example_note': 'Discovery example trimmed to top 8 protocols / 6 categories / 3 non-DeFi rows; live '
                                  'responses list up to 15 protocols and full category breakdowns.'},
 'summary': 'Stellar chain TVL is $179.8M, rank #21 of 426 chains (0.297% of all-chain DeFi TVL). Top Stellar DeFi '
            'protocols: Upshift $238.7M, Stellar DeFi Hub $196.2M, Blend Pools V2 $92.1M. Top-3 share 78.03%, HHI '
            '2361.2 (moderate); TVL-weighted protocol change +1.37% 1d / +9.29% 7d.'}

_STELLAR_YS_EXAMPLE: dict = {'as_of': '2026-12-24T12:32:28+00:00',
 'chain': 'Stellar',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'stellar_stablecoins': {'total_stellar_stablecoin_supply_usd': 625998741.12,
                         'total_change_1d_pct': 3.46,
                         'total_change_7d_pct': 28.01,
                         'total_change_30d_pct': 48.52,
                         'net_flow_1d_usd': 20954070.57,
                         'net_flow_7d_usd': 136987514.69,
                         'net_flow_30d_usd': 204515802.57,
                         'usd_pegged_supply_usd': 603324737.23,
                         'stablecoins_tracked': 17,
                         'usde_dominance_pct': 0.06,
                         'usdc_dominance_pct': 70.91,
                         'usdt_dominance_pct': 0.0,
                         'dai_dominance_pct': 0.0,
                         'pyusd_dominance_pct': 17.07,
                         'eurc_dominance_pct': 3.44,
                         'mgusd_dominance_pct': 4.06,
                         'ylds_dominance_pct': 4.06,
                         'dominance_note': 'Shares of total Stellar stablecoin supply (USD value, incl. any non-USD '
                                           'pegs). USDC includes USDC.e (bridged) if listed separately; USDT includes '
                                           'USDT0 if listed separately.',
                         'stellar_stablecoins_listed_by_defillama': 21,
                         'top_stablecoins': [{'symbol': 'USDC',
                                              'name': 'USD Coin',
                                              'price_usd': 0.9997741799999998,
                                              'supply_usd': 443867641.17,
                                              'share_pct': 70.91,
                                              'change_1d_pct': 3.71,
                                              'change_7d_pct': 28.55,
                                              'change_30d_pct': 35.87},
                                             {'symbol': 'PYUSD',
                                              'name': 'PayPal USD',
                                              'price_usd': 0.9994744874999999,
                                              'supply_usd': 106852979.13,
                                              'share_pct': 17.07,
                                              'change_1d_pct': 5.02,
                                              'change_7d_pct': 56.65,
                                              'change_30d_pct': 496.75},
                                             {'symbol': 'YLDS',
                                              'name': 'YLDS',
                                              'price_usd': 1.0007222856175455,
                                              'supply_usd': 25415707.23,
                                              'share_pct': 4.06,
                                              'change_1d_pct': 0.0,
                                              'change_7d_pct': 0.0,
                                              'change_30d_pct': 0.3},
                                             {'symbol': 'MGUSD',
                                              'name': 'MoneyGram USD',
                                              'price_usd': None,
                                              'supply_usd': 25392561.44,
                                              'share_pct': 4.06,
                                              'change_1d_pct': 0.0,
                                              'change_7d_pct': 0.0,
                                              'change_30d_pct': 0.29},
                                             {'symbol': 'EURCV',
                                              'name': 'EUR CoinVertible',
                                              'price_usd': 1.0681248888472843,
                                              'supply_usd': 17148272.93,
                                              'share_pct': 2.74,
                                              'change_1d_pct': 0.0,
                                              'change_7d_pct': 0.0,
                                              'change_30d_pct': 0.0},
                                             {'symbol': 'EURC',
                                              'name': 'EURC',
                                              'price_usd': 1.068432825,
                                              'supply_usd': 3282934.25,
                                              'share_pct': 0.52,
                                              'change_1d_pct': -2.87,
                                              'change_7d_pct': -5.79,
                                              'change_30d_pct': -29.24}],
                         'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'stellar_yields': {'min_pool_tvl_usd': 1000000.0,
                    'stellar_pools_total': 21,
                    'stellar_pools_above_min_tvl': 7,
                    'stellar_pools_below_min_tvl': 14,
                    'data_note': None,
                    'largest_stellar_pools_any_tvl': [{'project': 'ondo-yield-assets',
                                                       'symbol': 'USDY',
                                                       'tvl_usd': 543892769.0,
                                                       'apy_pct': 3.83,
                                                       'stablecoin': False},
                                                      {'project': 'blend-pools-v2',
                                                       'symbol': 'XLM',
                                                       'tvl_usd': 81764981.0,
                                                       'apy_pct': 0.018,
                                                       'stablecoin': False},
                                                      {'project': 'gami-labs',
                                                       'symbol': 'EARNUSDC',
                                                       'tvl_usd': 37334096.0,
                                                       'apy_pct': 10.0,
                                                       'stablecoin': True}],
                    'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= '
                                    '$1M; largest_stellar_pools_any_tvl lists the biggest Stellar pools regardless of '
                                    'size.',
                    'top_pools_by_tvl': [{'project': 'ondo-yield-assets',
                                          'symbol': 'USDY',
                                          'tvl_usd': 543892769.0,
                                          'apy_pct': 3.83,
                                          'stablecoin': False},
                                         {'project': 'blend-pools-v2',
                                          'symbol': 'XLM',
                                          'tvl_usd': 81764981.0,
                                          'apy_pct': 0.018,
                                          'stablecoin': False},
                                         {'project': 'gami-labs',
                                          'symbol': 'EARNUSDC',
                                          'tvl_usd': 37334096.0,
                                          'apy_pct': 10.0,
                                          'stablecoin': True}],
                    'top_stablecoin_pools_by_apy': [{'project': 'gami-labs',
                                                     'symbol': 'EARNUSDC',
                                                     'tvl_usd': 37334096.0,
                                                     'apy_pct': 10.0,
                                                     'stablecoin': True},
                                                    {'project': 'blend-pools-v2',
                                                     'symbol': 'USDC',
                                                     'tvl_usd': 1496895.0,
                                                     'apy_pct': 6.541,
                                                     'stablecoin': True},
                                                    {'project': 'blend-pools-v2',
                                                     'symbol': 'USDC',
                                                     'tvl_usd': 8673707.0,
                                                     'apy_pct': 0.001,
                                                     'stablecoin': True}],
                    'tvl_weighted_stablecoin_apy_pct': 8.065,
                    'best_stablecoin_pool': {'project': 'gami-labs',
                                             'symbol': 'EARNUSDC',
                                             'tvl_usd': 37334096.0,
                                             'apy_pct': 10.0,
                                             'stablecoin': True},
                    'projects': [{'project': 'ondo-yield-assets',
                                  'pools_above_min_tvl': 1,
                                  'tvl_usd': 543892769.0,
                                  'best_stable_apy_pct': None},
                                 {'project': 'blend-pools-v2',
                                  'pools_above_min_tvl': 3,
                                  'tvl_usd': 91935583.0,
                                  'best_stable_apy_pct': 6.541},
                                 {'project': 'gami-labs',
                                  'pools_above_min_tvl': 2,
                                  'tvl_usd': 41928394.0,
                                  'best_stable_apy_pct': 10.0}],
                    'example_note': 'Discovery example trimmed: up to 3 pools per list, pool_id omitted, featured '
                                    'stablecoin map omitted (same rows as top_stablecoins). Live responses include '
                                    'full lists.'},
 'summary': 'Stellar stablecoin supply $626.0M (+3.46% 1d, +28.01% 7d, +48.52% 30d; 7d net flow $137.0M); USDC '
            'dominance 70.91%, PYUSD dominance 17.07%, EUR-pegged (EURC, EURCV, EURS) dominance 3.44%, MGUSD '
            'dominance 4.06%, YLDS dominance 4.06%. Featured: USDC $443.9M, PYUSD $106.9M, MGUSD $25.4M, YLDS $25.4M, '
            'EURCV $17.1M, EURC $3.3M, EURS $1.1M, AUDD $1.1M, USDV $1.1M, USDE $405.8k. 7 Stellar pools with TVL >= '
            '$1M; TVL-weighted stablecoin APY 8.065%; best stablecoin pool gami-labs EARNUSDC at 10.0% APY ($37.3M).'}

_STELLAR_BR_EXAMPLE: dict = {'as_of': '2026-12-24T12:32:28+00:00',
 'chain': 'Stellar',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 625998741.12,
                   'stablecoin_change_1d_pct': 3.46,
                   'stablecoin_change_7d_pct': 28.01,
                   'stablecoin_change_30d_pct': 48.52,
                   'net_flow_7d_usd': 136987514.69,
                   'protocol_tvl_weighted_change_7d_pct': 9.29,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'stellar_chain': {'stellar_tvl_usd': 179836941.9,
                   'global_tvl_rank': 21,
                   'chains_ranked': 426,
                   'all_chains_tvl_usd': 60582673305.07,
                   'share_of_all_defi_tvl_pct': 0.297,
                   'chains_with_positive_tvl': 273,
                   'rank_note': None},
 'top_protocols': {'leader': 'Upshift',
                   'leader_share_pct': 35.33,
                   'top3_share_pct': 78.03,
                   'hhi': 2361.2,
                   'hhi_label': 'moderate',
                   'top5': [{'protocol': 'Upshift',
                             'category': 'Onchain Capital Allocator',
                             'stellar_tvl_usd': 238671696.66,
                             'share_of_stellar_defi_pct': 35.33,
                             'tvl_change_1d_pct': 0.86,
                             'tvl_change_7d_pct': 5.63},
                            {'protocol': 'Stellar DeFi Hub',
                             'category': 'Farm',
                             'stellar_tvl_usd': 196246772.04,
                             'share_of_stellar_defi_pct': 29.05,
                             'tvl_change_1d_pct': 2.91,
                             'tvl_change_7d_pct': 28.67},
                            {'protocol': 'Blend Pools V2',
                             'category': 'Lending',
                             'stellar_tvl_usd': 92136549.06,
                             'share_of_stellar_defi_pct': 13.64,
                             'tvl_change_1d_pct': 1.42,
                             'tvl_change_7d_pct': -8.13},
                            {'protocol': 'Gami Labs',
                             'category': 'Risk Curators',
                             'stellar_tvl_usd': 41994863.04,
                             'share_of_stellar_defi_pct': 6.22,
                             'tvl_change_1d_pct': 0.29,
                             'tvl_change_7d_pct': 2.73},
                            {'protocol': 'Aquarius Stellar',
                             'category': 'Dexs',
                             'stellar_tvl_usd': 34236426.45,
                             'share_of_stellar_defi_pct': 5.07,
                             'tvl_change_1d_pct': 0.73,
                             'tvl_change_7d_pct': 1.67}]},
 'stablecoins': {'total_stellar_stablecoin_supply_usd': 625998741.12,
                 'total_change_1d_pct': 3.46,
                 'total_change_7d_pct': 28.01,
                 'total_change_30d_pct': 48.52,
                 'net_flow_7d_usd': 136987514.69,
                 'usdc_dominance_pct': 70.91,
                 'pyusd_dominance_pct': 17.07,
                 'eurc_dominance_pct': 3.44,
                 'mgusd_dominance_pct': 4.06,
                 'ylds_dominance_pct': 4.06,
                 'featured': {'USDC': 443867641.17,
                              'PYUSD': 106852979.13,
                              'MGUSD': 25392561.44,
                              'YLDS': 25415707.23,
                              'EURCV': 17148272.93,
                              'EURC': 3282934.25,
                              'EURS': 1122075.65,
                              'AUDD': 1116688.93,
                              'USDV': 1100000.0,
                              'USDE': 405799.6}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 8.065,
                'best_stablecoin_pool': {'project': 'gami-labs',
                                         'symbol': 'EARNUSDC',
                                         'pool_meta': 'Gami earnUSDC',
                                         'tvl_usd': 37334096.0,
                                         'apy_pct': 10.0,
                                         'apy_base_pct': 10.0,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 10.0,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'gami-labs',
                                                 'symbol': 'EARNUSDC',
                                                 'tvl_usd': 37334096.0,
                                                 'apy_pct': 10.0,
                                                 'stablecoin': True},
                                                {'project': 'blend-pools-v2',
                                                 'symbol': 'USDC',
                                                 'tvl_usd': 1496895.0,
                                                 'apy_pct': 6.541,
                                                 'stablecoin': True},
                                                {'project': 'blend-pools-v2',
                                                 'symbol': 'USDC',
                                                 'tvl_usd': 8673707.0,
                                                 'apy_pct': 0.001,
                                                 'stablecoin': True}],
                'top_pools_by_tvl': [{'project': 'ondo-yield-assets',
                                      'symbol': 'USDY',
                                      'tvl_usd': 543892769.0,
                                      'apy_pct': 3.83,
                                      'stablecoin': False},
                                     {'project': 'blend-pools-v2',
                                      'symbol': 'XLM',
                                      'tvl_usd': 81764981.0,
                                      'apy_pct': 0.018,
                                      'stablecoin': False},
                                     {'project': 'gami-labs',
                                      'symbol': 'EARNUSDC',
                                      'tvl_usd': 37334096.0,
                                      'apy_pct': 10.0,
                                      'stablecoin': True}],
                'largest_stellar_pools_any_tvl': [{'project': 'ondo-yield-assets',
                                                   'symbol': 'USDY',
                                                   'tvl_usd': 543892769.0,
                                                   'apy_pct': 3.83,
                                                   'stablecoin': False},
                                                  {'project': 'blend-pools-v2',
                                                   'symbol': 'XLM',
                                                   'tvl_usd': 81764981.0,
                                                   'apy_pct': 0.018,
                                                   'stablecoin': False},
                                                  {'project': 'gami-labs',
                                                   'symbol': 'EARNUSDC',
                                                   'tvl_usd': 37334096.0,
                                                   'apy_pct': 10.0,
                                                   'stablecoin': True}]},
 'agent_brief': 'Stellar holds $179.8M TVL, #21 among 426 chains (0.297% of all DeFi TVL). Stellar stablecoin supply '
                'is $626.0M (+3.46% 1d, +28.01% 7d), signalling inflows; USDC dominance 70.91%, PYUSD dominance '
                '17.07%, EUR-pegged (EURC, EURCV, EURS) dominance 3.44%, MGUSD dominance 4.06%, YLDS dominance 4.06%. '
                'Upshift leads Stellar DeFi with 35.33% share (top-3 78.03%, HHI 2361.2, moderate). TVL-weighted '
                'Stellar stablecoin APY is 8.065%, with gami-labs EARNUSDC best at 10.0% ($37.3M TVL). Informational '
                'only; not financial advice.',
 'example_note': 'Discovery example trimmed: top 3 pools per list, pool_id omitted. Live responses include full lists. '
                 'Brief pool rows keep project, symbol, TVL, APY and stablecoin flag only; neighbouring chains '
                 'omitted.'}

STELLAR_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/stellar-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Stellar ecosystem size and structure: live Stellar chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Stellar DeFi protocols by Stellar TVL (Upshift, Stellar DeFi Hub, "
            "Blend Pools V2, Gami Labs, Aquarius Stellar, DeFindex, Sushi Stellar and others) with category, 1d/7d growth and share; protocol "
            "concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream "
            "status, with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _STELLAR_NO_PARAMS,
        "output_example": _STELLAR_TVL_EXAMPLE,
        "tags": ["stellar", "xlm", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/stellar-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Stellar stablecoin flows and yields: live Stellar stablecoin supply breakdown (USDC, "
            "PYUSD, MGUSD, YLDS, EURCV, EURC, EURS and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and dominance; top "
            "Stellar DeFi yield pools (TVL >= $1M plus the largest Stellar pools of any size) by TVL and top stablecoin pools "
            "by APY, TVL-weighted stablecoin APY and per-project rollups. No query parameters required"
        ),
        "input": {},
        "schema": _STELLAR_NO_PARAMS,
        "output_example": _STELLAR_YS_EXAMPLE,
        "tags": ["stellar", "xlm", "stablecoins", "yields", "apy", "usdc"],
    },
    "/v1/stellar-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Stellar ecosystem call: structured agent brief combining the Stellar capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and top Stellar yield pools, with a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _STELLAR_NO_PARAMS,
        "output_example": _STELLAR_BR_EXAMPLE,
        "tags": ["stellar", "xlm", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **BSC_PRODUCTS, **STELLAR_PRODUCTS}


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


@app.get("/v1/protocol-revenue")
async def v1_protocol_revenue(
    chain: str | None = Query(None, description="Optional chain filter, e.g. Base"),
    category: str | None = Query(None, description="Optional category filter, e.g. Lending"),
    limit: int = Query(30, ge=1, le=200),
) -> JSONResponse:
    return await _run(protocol_revenue(chain=chain, category=category, limit=limit))


@app.get("/v1/dex-volume-leaders")
async def v1_dex_volume_leaders(
    chain: str | None = Query(None, description="Optional chain filter, e.g. Base"),
    limit: int = Query(30, ge=1, le=200),
) -> JSONResponse:
    return await _run(dex_volume_leaders(chain=chain, limit=limit))


@app.get("/v1/fee-efficiency-screen")
async def v1_fee_efficiency_screen(
    min_tvl_usd: float = Query(10_000_000, ge=0, description="Minimum TVL (USD)"),
    limit: int = Query(30, ge=1, le=200),
) -> JSONResponse:
    return await _run(fee_efficiency_screen(min_tvl_usd=min_tvl_usd, limit=limit))


async def _run_bsc(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/bsc-tvl-protocols")
async def v1_bsc_tvl_protocols() -> JSONResponse:
    return await _run_bsc(bsc_tvl_protocols())


@app.get("/v1/bsc-yields-stablecoins")
async def v1_bsc_yields_stablecoins() -> JSONResponse:
    return await _run_bsc(bsc_yields_stablecoins())


@app.get("/v1/bsc-ecosystem-brief")
async def v1_bsc_ecosystem_brief() -> JSONResponse:
    return await _run_bsc(bsc_ecosystem_brief())


async def _run_stellar(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/stellar-tvl-protocols")
async def v1_stellar_tvl_protocols() -> JSONResponse:
    return await _run_stellar(stellar_tvl_protocols())


@app.get("/v1/stellar-yields-stablecoins")
async def v1_stellar_yields_stablecoins() -> JSONResponse:
    return await _run_stellar(stellar_yields_stablecoins())


@app.get("/v1/stellar-ecosystem-brief")
async def v1_stellar_ecosystem_brief() -> JSONResponse:
    return await _run_stellar(stellar_ecosystem_brief())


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
        "bsc_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in BSC_PRODUCTS.items()},
        "stellar_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in STELLAR_PRODUCTS.items()},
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
            "GET /v1/protocol-revenue?chain=&category=&limit=30": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/dex-volume-leaders?chain=&limit=30": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/fee-efficiency-screen?min_tvl_usd=10000000&limit=30": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [BSC Ecosystem Intel]" for path, p in BSC_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Stellar Ecosystem Intel]" for path, p in STELLAR_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
