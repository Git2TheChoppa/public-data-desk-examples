"""Crypto Token Unlocks, Emissions & Vesting Cliff Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import fdv_overhang_screener, unlock_shock_brief, upcoming_unlocks
from seieco import sei_ecosystem_brief, sei_tvl_protocols, sei_yields_stablecoins
from unichaineco import unichain_ecosystem_brief, unichain_tvl_protocols, unichain_yields_stablecoins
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
DEFAULT_PUBLIC_BASE_URL = "https://token-unlocks-emissions-intel.onrender.com"
PORT = int(os.getenv("PORT", "8415"))

SERVICE_NAME = "Crypto Token Unlocks, Emissions & Vesting Cliff Intel"
SERVICE_DESCRIPTION = (
    "x402-paid crypto token unlock, emissions and vesting intelligence for agents, from DeFiLlama's public emissions/unlock "
    "schedules joined with live CoinGecko market data (CoinPaprika fallback): upcoming token unlocks over 7/30/90 days "
    "(vesting cliffs, recurring cliffs and linear emissions) ranked by USD value and by % of circulating supply, with unlock "
    "date, token amount, USD value, % of circulating supply, days to unlock and recipient allocations; an FDV overhang "
    "screener ranking tokens by FDV-to-circulating-market-cap ratio with locked/uncirculated % of supply and scheduled "
    "emission inflation pressure; and an unlock supply-shock brief scoring unlock USD vs 24h trading volume (days of volume "
    "to absorb), dilution and FDV overhang into a 0-100 shock score and structured agent brief (market-wide when no token is "
    "given). No query parameters required. Pay per call in USDC on Base."
)

_UNLOCKS_SCHEMA = {
    "days": {"type": "integer", "description": "Lookahead window in days (1-90; typical 7, 30, 90)", "default": 30},
    "limit": {"type": "integer", "description": "Max rows per ranked list (1-100)", "default": 25},
}
_FDV_SCHEMA = {
    "min_mcap_usd": {"type": "number", "description": "Optional minimum circulating market cap in USD", "default": 0},
    "limit": {"type": "integer", "description": "Max tokens per ranked list (1-100)", "default": 25},
}
_BRIEF_SCHEMA = {
    "token": {"type": "string", "description": "Optional token slug, name or symbol, e.g. arbitrum, sui, aptos, ONDO. Omitted = market-wide top unlock supply-shock brief"},
    "symbol": {"type": "string", "description": "Optional token symbol, e.g. ARB, SUI, TIA (alias of token)"},
    "days": {"type": "integer", "description": "Lookahead window in days (1-90)", "default": 30},
}

_EV_EX = {
    "slug": "ondo-finance", "name": "Ondo Finance", "symbol": "ONDO", "coingecko_id": "ondo-finance", "category": "RWA",
    "unlock_type": "cliff", "unlock_date": "2027-01-17T17:25:48+00:00", "days_to_unlock": 24.59, "window_days": None,
    "token_amount": 1710101379.64, "usd_value": 279728123.07, "pct_of_circulating_supply": 35.1198,
    "allocations": [{"recipient": "Private Sale", "category": "privateSale", "amount": 1710101379.64}],
    "price_usd": 0.1636, "circulating_supply": 4869330647.0, "volume_24h_usd": 101800000.0, "market_data_source": "coingecko",
    "rank_by_usd_value": 2, "rank_by_pct_of_circulating": 2,
}
_TOK_EX = {
    "slug": "ondo-finance", "name": "Ondo Finance", "symbol": "ONDO", "coingecko_id": "ondo-finance", "category": "RWA",
    "token_amount": 1710101379.64, "usd_value": 279728123.07, "pct_of_circulating_supply": 35.1198,
    "next_cliff_date": "2027-01-17T17:25:48+00:00", "next_cliff_days": 24.59, "cliff_events_in_window": 1,
    "volume_24h_usd": 101800000.0, "unlock_usd_to_24h_volume": 2.748,
}
_UNLOCKS_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "filters": {"days": 30, "limit": 25},
    "coverage": {"emissions_protocols_listed": 370, "emissions_schedules_loaded": 370, "tokens_with_market_data": 305,
                 "tokens_with_unlocks_in_window": 180, "unlock_events": 215, "excluded": {"ant": "tokenized_stock"}},
    "totals": {"unlock_usd_in_window": 1543955779.35},
    "unlocks_ranked_by_usd_value": [_EV_EX],
    "unlocks_ranked_by_pct_of_circulating_supply": [_EV_EX],
    "tokens_ranked_by_total_unlock_usd": [_TOK_EX],
    "summary": "180 tokens have scheduled unlocks/emissions in the next 30 days, totalling $1.54B across 215 unlock events/streams.",
    "methodology": "Unlock amounts come from DeFiLlama emission schedules ...",
    "upstream_errors": [],
}
_FDV_EX = {
    "slug": "memecore", "name": "MemeCore", "symbol": "M", "coingecko_id": "memecore", "category": "Chain",
    "price_usd": 0.4879, "market_cap_usd": 1128179746.0, "fdv_usd": 4879375000.0, "fdv_to_mcap_ratio": 4.325,
    "circulating_supply": 2312335428.59, "fully_diluted_supply": 10000000000.0, "circulating_pct_of_supply": 23.12,
    "locked_uncirculated_pct_of_supply": 76.88, "scheduled_emission_30d_tokens": 56111111.11,
    "scheduled_emission_30d_usd": 27376386.67, "scheduled_emission_30d_pct_of_circulating": 2.427,
    "scheduled_emission_365d_tokens": 673333333.3, "annual_inflation_pct_of_circulating": 29.12, "emission_pressure": "high",
    "volume_24h_usd": 733900.0, "market_cap_rank": 60, "market_data_source": "coingecko",
    "allocation_pct_current": {"insiders": 40.0, "ecosystem": 60.0}, "rank": 1,
}
_FDV_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "filters": {"min_mcap_usd": 0, "limit": 25},
    "coverage": {"emissions_schedules_loaded": 370, "tokens_with_market_data": 305, "tokens_screened": 305, "excluded": {}},
    "tokens_ranked_by_fdv_overhang": [_FDV_EX],
    "tokens_ranked_by_emission_inflation": [{"slug": "memecore", "name": "MemeCore", "symbol": "M", "market_cap_usd": 1128179746.0,
                                             "fdv_to_mcap_ratio": 4.325, "annual_inflation_pct_of_circulating": 29.12,
                                             "emission_pressure": "high", "scheduled_emission_30d_pct_of_circulating": 2.427}],
    "summary": "305 tokens screened (market cap >= $0.00).",
    "methodology": "FDV = max(CoinGecko FDV, price x fully diluted supply) ...",
    "upstream_errors": [],
}
_SHOCK_EX = {
    "slug": "arbitrum-foundation", "name": "Arbitrum Foundation", "symbol": "ARB", "coingecko_id": "arbitrum", "category": "Canonical Bridge",
    "window_days": 30, "unlock_tokens_in_window": 108050000.0, "unlock_usd_in_window": 11512003.16,
    "unlock_pct_of_circulating_supply": 1.5, "volume_24h_usd": 97510000.0, "days_of_volume_to_absorb": 0.118,
    "cliff_events_in_window": 1,
    "next_cliff": {"date": "2027-01-14T00:00:00+00:00", "days_to_unlock": 21.76, "token_amount": 92650000.0, "usd_value": 9870000.0,
                   "pct_of_circulating_supply": 1.286, "allocations": []},
    "largest_cliff": {"date": "2027-01-14T00:00:00+00:00", "days_to_unlock": 21.76, "token_amount": 92650000.0, "usd_value": 9870000.0,
                      "pct_of_circulating_supply": 1.286, "allocations": []},
    "price_usd": 0.1065, "market_cap_usd": 767690000.0, "fdv_usd": 1066000000.0, "fdv_to_mcap_ratio": 1.388,
    "locked_uncirculated_pct_of_supply": 27.95, "annual_inflation_pct_of_circulating": 4.66, "emission_pressure": "low",
    "shock_score": 13.5, "shock_level": "low", "market_data_source": "coingecko",
}
_BRIEF_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "scope": {"token": None, "label": "market-wide", "days": 30},
    "coverage": {"emissions_schedules_loaded": 370, "tokens_with_market_data": 305, "tokens_with_unlocks_in_window": 180, "excluded": {}},
    "totals": {"unlock_usd_in_window": 1543955779.35, "shock_levels": {"low": 92, "moderate": 36, "high": 32, "severe": 20}},
    "top_supply_shocks": [_SHOCK_EX],
    "largest_unlocks_by_usd": [{"slug": "bitcoin", "name": "Bitcoin", "symbol": "BTC", "unlock_usd_in_window": 616547529.94,
                                "unlock_pct_of_circulating_supply": 0.065, "days_of_volume_to_absorb": 0.028,
                                "fdv_to_mcap_ratio": 1.0, "shock_score": 1.2, "shock_level": "low"}],
    "hardest_to_absorb_vs_volume": [],
    "agent_brief": "Market-wide unlock supply-shock brief, next 30 days: 180 tokens with scheduled unlocks/emissions totalling $1.54B.",
    "methodology": "shock_score 0-100 = absorption + dilution + FDV overhang ...",
    "upstream_errors": [],
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/upcoming-unlocks": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need upcoming crypto token unlocks and emissions: vesting cliffs, recurring cliffs and linear "
            "emissions over the next 7/30/90 days from DeFiLlama unlock schedules, priced with live CoinGecko data, ranked by "
            "USD value and by % of circulating supply, with unlock date, days to unlock, token amount, USD value, % of "
            "circulating supply, recipient allocations, and per-token totals with unlock USD vs 24h volume. Optional days "
            "(default 30), limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _UNLOCKS_SCHEMA},
        "output_example": _UNLOCKS_EXAMPLE,
        "tags": ["token-unlocks", "vesting", "cliff", "emissions", "supply", "defillama"],
    },
    "/v1/fdv-overhang-screener": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need to screen tokens for FDV overhang and emission inflation: tokens ranked by FDV-to-circulating-"
            "market-cap ratio, with circulating and fully diluted supply, locked/uncirculated % of supply, scheduled 30d/365d "
            "emissions, annual emission inflation as % of circulating supply and pressure level, plus a separate ranking by "
            "emission inflation. Optional min_mcap_usd, limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _FDV_SCHEMA},
        "output_example": _FDV_EXAMPLE,
        "tags": ["fdv", "overhang", "dilution", "inflation", "emissions", "tokenomics"],
    },
    "/v1/unlock-shock-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need an unlock supply-shock brief: scheduled unlock USD vs 24h trading volume (days of volume to "
            "absorb), unlock % of circulating supply, next and largest cliffs, FDV overhang and emission inflation combined "
            "into a 0-100 shock score and level, risk flags, 7/30/90d windows and a structured agent brief for one token; "
            "without a token, a market-wide brief with top supply shocks, largest unlocks and hardest-to-absorb unlocks. "
            "Optional token or symbol (e.g. ARB, sui), days (default 30). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["token-unlocks", "supply-shock", "vesting", "brief", "risk", "volume"],
    },
}

# --- Milestone #43: Sei Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped, featured stablecoins as supply USD) so each Bazaar
# extension stays under PayAI's discovery size limit; the live paid responses are unchanged and return full lists.
_SEI_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_SEI_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T10:11:00+00:00',
 'chain': 'Sei',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'sei_chain': {'sei_tvl_usd': 14699306.42,
               'global_tvl_rank': 55,
               'chains_ranked': 426,
               'all_chains_tvl_usd': 60424160919.22,
               'share_of_all_defi_tvl_pct': 0.024,
               'chains_ranked_above': [{'chain': 'Elysium', 'tvl_usd': 16044724.48},
                                       {'chain': 'Linea', 'tvl_usd': 15493174.68}],
               'chains_ranked_below': [{'chain': 'Canton', 'tvl_usd': 14563237.1},
                                       {'chain': 'Fraxtal', 'tvl_usd': 14235221.78}],
               'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33116479063.91},
                               {'rank': 2, 'chain': 'Base', 'tvl_usd': 4103053730.37},
                               {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4085038077.77}]},
 'sei_defi': {'sei_defi_protocols_count': 54,
              'sum_sei_defi_protocol_tvl_usd': 35638105.41,
              'top_protocols': [{'rank': 1,
                                 'protocol': 'KAIO',
                                 'slug': 'kaio',
                                 'category': 'RWA',
                                 'parent_protocol': None,
                                 'sei_tvl_usd': 14679588.44,
                                 'share_of_sei_defi_pct': 41.19,
                                 'tvl_change_1d_pct': 0.0,
                                 'tvl_change_7d_pct': 0.0,
                                 'overlaps_underlying': False},
                                {'rank': 2,
                                 'protocol': 'Saphyre V3',
                                 'slug': 'saphyre-v3',
                                 'category': 'Dexs',
                                 'parent_protocol': 'parent#dragon-swap',
                                 'sei_tvl_usd': 8581703.17,
                                 'share_of_sei_defi_pct': 24.08,
                                 'tvl_change_1d_pct': 1.03,
                                 'tvl_change_7d_pct': 2.75,
                                 'overlaps_underlying': False},
                                {'rank': 3,
                                 'protocol': 'Zoo Finance',
                                 'slug': 'zoo-finance',
                                 'category': 'Yield',
                                 'parent_protocol': None,
                                 'sei_tvl_usd': 3200981.65,
                                 'share_of_sei_defi_pct': 8.98,
                                 'tvl_change_1d_pct': 0.66,
                                 'tvl_change_7d_pct': 7.37,
                                 'overlaps_underlying': False}],
              'concentration': {'hhi': 2525.3,
                                'hhi_label': 'highly_concentrated',
                                'top3_share_pct': 74.25,
                                'leader': 'KAIO',
                                'leader_share_pct': 41.19,
                                'basis': 'share of summed Sei TVL across DeFi protocols (excludes CEX/Bridge '
                                         'categories)'},
              'tvl_weighted_change_1d_pct': 0.68,
              'tvl_weighted_change_7d_pct': 1.88,
              'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                             'momentum proxy.',
              'category_breakdown': [{'category': 'RWA', 'sei_tvl_usd': 14686538.7, 'share_pct': 41.21},
                                     {'category': 'Dexs', 'sei_tvl_usd': 9388945.87, 'share_pct': 26.35},
                                     {'category': 'Lending', 'sei_tvl_usd': 5226939.07, 'share_pct': 14.67}],
              'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'sei_tvl_usd': 40271459.99},
                                   {'protocol': 'Bitget', 'category': 'CEX', 'sei_tvl_usd': 1791174.9},
                                   {'protocol': 'LayerZero V2', 'category': 'Bridge', 'sei_tvl_usd': 1365576.12}]},
 'summary': 'Sei chain TVL is $14.7M, rank #55 of 426 chains (0.024% of all-chain DeFi TVL). Top Sei DeFi protocols: '
            'KAIO $14.7M, Saphyre V3 $8.6M, Zoo Finance $3.2M. Top-3 share 74.25%, HHI 2525.3 (highly_concentrated); '
            'TVL-weighted protocol change +0.68% 1d / +1.88% 7d.'}

_SEI_YS_EXAMPLE: dict = {'as_of': '2026-12-24T10:11:00+00:00',
 'chain': 'Sei',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'sei_stablecoins': {'total_sei_stablecoin_supply_usd': 37596914.38,
                     'total_change_1d_pct': 0.03,
                     'total_change_7d_pct': -0.69,
                     'total_change_30d_pct': -13.73,
                     'net_flow_1d_usd': 12972.59,
                     'net_flow_7d_usd': -261425.75,
                     'net_flow_30d_usd': -5982838.64,
                     'usd_pegged_supply_usd': 37596914.38,
                     'stablecoins_tracked': 10,
                     'usde_dominance_pct': 0.0,
                     'usdc_dominance_pct': 89.64,
                     'usdt_dominance_pct': 4.17,
                     'dominance_note': 'Shares of total Sei stablecoin supply (USD value, incl. non-USD pegs). USDC '
                                       'includes USDC.e (bridged) if listed separately; USDT includes USDT0 if listed '
                                       "separately; USDe dominance is USDe's share of Sei stablecoin supply.",
                     'featured': {'USDC': 33702557.23,
                                  'USDT': 1567471.48,
                                  'FRXUSD': 8630.7,
                                  'PYUSD': 127213.81,
                                  'RUSD': 0.0},
                     'top_stablecoins': [{'symbol': 'USDC',
                                          'name': 'USD Coin',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.9998240325,
                                          'supply_usd': 33702557.23,
                                          'share_pct': 89.64,
                                          'change_1d_pct': 0.0,
                                          'change_7d_pct': -0.61,
                                          'change_30d_pct': -8.38},
                                         {'symbol': 'syUSD',
                                          'name': 'Synnax Stablecoin',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': None,
                                          'supply_usd': 2150642.29,
                                          'share_pct': 5.72,
                                          'change_1d_pct': 0.0,
                                          'change_7d_pct': -2.0,
                                          'change_30d_pct': -40.09},
                                         {'symbol': 'USDT',
                                          'name': 'Tether',
                                          'peg_type': 'peggedUSD',
                                          'price_usd': 0.99894,
                                          'supply_usd': 1567471.48,
                                          'share_pct': 4.17,
                                          'change_1d_pct': 0.73,
                                          'change_7d_pct': -0.7,
                                          'change_30d_pct': 1.32}],
                     'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'sei_yields': {'min_pool_tvl_usd': 1000000.0,
                'sei_pools_total': 8,
                'sei_pools_above_min_tvl': 3,
                'sei_pools_below_min_tvl': 3,
                'largest_sei_pools_any_tvl': [{'project': 'ondo-yield-assets',
                                               'symbol': 'USDY',
                                               'pool_meta': 'US Dollar Yield',
                                               'pool_id': '1f8a60c7-e307-42cd-844c-18dec84f5137',
                                               'tvl_usd': 261333956.0,
                                               'apy_pct': 3.83,
                                               'apy_base_pct': 3.83,
                                               'apy_reward_pct': None,
                                               'apy_mean_30d_pct': 3.781,
                                               'stablecoin': False,
                                               'il_risk': 'no'},
                                              {'project': 'apollo-diversified-credit-securitize-fund',
                                               'symbol': 'ACRED',
                                               'pool_meta': None,
                                               'pool_id': '0dad484d-368d-4213-a9a1-0a065e0f7701',
                                               'tvl_usd': 15671996.0,
                                               'apy_pct': 1.733,
                                               'apy_base_pct': 1.733,
                                               'apy_reward_pct': None,
                                               'apy_mean_30d_pct': 0.678,
                                               'stablecoin': False,
                                               'il_risk': 'no'},
                                              {'project': 'takara-lend',
                                               'symbol': 'SPSEI',
                                               'pool_meta': None,
                                               'pool_id': 'e1874db0-b8b4-4a8e-b338-029b1b70efc7',
                                               'tvl_usd': 1876229.0,
                                               'apy_pct': 0.001,
                                               'apy_base_pct': 0.001,
                                               'apy_reward_pct': 0.0,
                                               'apy_mean_30d_pct': 0.001,
                                               'stablecoin': False,
                                               'il_risk': 'no'}],
                'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= $1M; '
                                'largest_sei_pools_any_tvl lists the biggest Sei pools regardless of size.',
                'top_pools_by_tvl': [{'project': 'ondo-yield-assets',
                                      'symbol': 'USDY',
                                      'pool_meta': 'US Dollar Yield',
                                      'pool_id': '1f8a60c7-e307-42cd-844c-18dec84f5137',
                                      'tvl_usd': 261333956.0,
                                      'apy_pct': 3.83,
                                      'apy_base_pct': 3.83,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 3.781,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'apollo-diversified-credit-securitize-fund',
                                      'symbol': 'ACRED',
                                      'pool_meta': None,
                                      'pool_id': '0dad484d-368d-4213-a9a1-0a065e0f7701',
                                      'tvl_usd': 15671996.0,
                                      'apy_pct': 1.733,
                                      'apy_base_pct': 1.733,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.678,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'takara-lend',
                                      'symbol': 'SPSEI',
                                      'pool_meta': None,
                                      'pool_id': 'e1874db0-b8b4-4a8e-b338-029b1b70efc7',
                                      'tvl_usd': 1876229.0,
                                      'apy_pct': 0.001,
                                      'apy_base_pct': 0.001,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 0.001,
                                      'stablecoin': False,
                                      'il_risk': 'no'}],
                'top_stablecoin_pools_by_apy': [],
                'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'projects': [{'project': 'ondo-yield-assets',
                              'pools_above_min_tvl': 1,
                              'tvl_usd': 261333956.0,
                              'best_stable_apy_pct': None},
                             {'project': 'apollo-diversified-credit-securitize-fund',
                              'pools_above_min_tvl': 1,
                              'tvl_usd': 15671996.0,
                              'best_stable_apy_pct': None},
                             {'project': 'takara-lend',
                              'pools_above_min_tvl': 1,
                              'tvl_usd': 1876229.0,
                              'best_stable_apy_pct': None}]},
 'summary': 'Sei stablecoin supply $37.6M (+0.03% 1d, -0.69% 7d, -13.73% 30d; 7d net flow $-261.4k); USDe dominance '
            '0.0%, USDC dominance 89.64%, USDT dominance 4.17%. Featured: USDC $33.7M, USDT $1.6M, FRXUSD $8.6k, PYUSD '
            '$127.2k, RUSD $0. 3 Sei pools with TVL >= $1M; TVL-weighted stablecoin APY n/a.'}

_SEI_BR_EXAMPLE: dict = {'as_of': '2026-12-24T10:11:00+00:00',
 'chain': 'Sei',
 'sources_ok': ['chains', 'protocols', 'stablecoins'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'neutral',
                   'stablecoin_supply_usd': 37596914.38,
                   'stablecoin_change_1d_pct': 0.03,
                   'stablecoin_change_7d_pct': -0.69,
                   'stablecoin_change_30d_pct': -13.73,
                   'net_flow_7d_usd': -261425.75,
                   'protocol_tvl_weighted_change_7d_pct': 1.88,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'sei_chain': {'sei_tvl_usd': 14699306.42,
               'global_tvl_rank': 55,
               'chains_ranked': 426,
               'all_chains_tvl_usd': 60424160919.22,
               'share_of_all_defi_tvl_pct': 0.024,
               'chains_ranked_above': [{'chain': 'Elysium', 'tvl_usd': 16044724.48},
                                       {'chain': 'Linea', 'tvl_usd': 15493174.68}],
               'chains_ranked_below': [{'chain': 'Canton', 'tvl_usd': 14563237.1},
                                       {'chain': 'Fraxtal', 'tvl_usd': 14235221.78}],
               'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33116479063.91},
                               {'rank': 2, 'chain': 'Base', 'tvl_usd': 4103053730.37},
                               {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4085038077.77}]},
 'top_protocols': {'leader': 'KAIO',
                   'leader_share_pct': 41.19,
                   'top3_share_pct': 74.25,
                   'hhi': 2525.3,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'KAIO',
                             'category': 'RWA',
                             'sei_tvl_usd': 14679588.44,
                             'share_of_sei_defi_pct': 41.19,
                             'tvl_change_1d_pct': 0.0,
                             'tvl_change_7d_pct': 0.0},
                            {'protocol': 'Saphyre V3',
                             'category': 'Dexs',
                             'sei_tvl_usd': 8581703.17,
                             'share_of_sei_defi_pct': 24.08,
                             'tvl_change_1d_pct': 1.03,
                             'tvl_change_7d_pct': 2.75},
                            {'protocol': 'Zoo Finance',
                             'category': 'Yield',
                             'sei_tvl_usd': 3200981.65,
                             'share_of_sei_defi_pct': 8.98,
                             'tvl_change_1d_pct': 0.66,
                             'tvl_change_7d_pct': 7.37}]},
 'stablecoins': {'total_sei_stablecoin_supply_usd': 37596914.38,
                 'total_change_1d_pct': 0.03,
                 'total_change_7d_pct': -0.69,
                 'total_change_30d_pct': -13.73,
                 'net_flow_7d_usd': -261425.75,
                 'usde_dominance_pct': 0.0,
                 'usdc_dominance_pct': 89.64,
                 'usdt_dominance_pct': 4.17,
                 'featured': {'USDC': 33702557.23,
                              'USDT': 1567471.48,
                              'FRXUSD': 8630.7,
                              'PYUSD': 127213.81,
                              'RUSD': 0.0}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [{'project': 'ondo-yield-assets',
                                      'symbol': 'USDY',
                                      'pool_meta': 'US Dollar Yield',
                                      'pool_id': '1f8a60c7-e307-42cd-844c-18dec84f5137',
                                      'tvl_usd': 261333956.0,
                                      'apy_pct': 3.83,
                                      'apy_base_pct': 3.83,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 3.781,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'apollo-diversified-credit-securitize-fund',
                                      'symbol': 'ACRED',
                                      'pool_meta': None,
                                      'pool_id': '0dad484d-368d-4213-a9a1-0a065e0f7701',
                                      'tvl_usd': 15671996.0,
                                      'apy_pct': 1.733,
                                      'apy_base_pct': 1.733,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.678,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'takara-lend',
                                      'symbol': 'SPSEI',
                                      'pool_meta': None,
                                      'pool_id': 'e1874db0-b8b4-4a8e-b338-029b1b70efc7',
                                      'tvl_usd': 1876229.0,
                                      'apy_pct': 0.001,
                                      'apy_base_pct': 0.001,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 0.001,
                                      'stablecoin': False,
                                      'il_risk': 'no'}],
                'largest_sei_pools_any_tvl': [{'project': 'ondo-yield-assets',
                                               'symbol': 'USDY',
                                               'pool_meta': 'US Dollar Yield',
                                               'pool_id': '1f8a60c7-e307-42cd-844c-18dec84f5137',
                                               'tvl_usd': 261333956.0,
                                               'apy_pct': 3.83,
                                               'apy_base_pct': 3.83,
                                               'apy_reward_pct': None,
                                               'apy_mean_30d_pct': 3.781,
                                               'stablecoin': False,
                                               'il_risk': 'no'},
                                              {'project': 'apollo-diversified-credit-securitize-fund',
                                               'symbol': 'ACRED',
                                               'pool_meta': None,
                                               'pool_id': '0dad484d-368d-4213-a9a1-0a065e0f7701',
                                               'tvl_usd': 15671996.0,
                                               'apy_pct': 1.733,
                                               'apy_base_pct': 1.733,
                                               'apy_reward_pct': None,
                                               'apy_mean_30d_pct': 0.678,
                                               'stablecoin': False,
                                               'il_risk': 'no'},
                                              {'project': 'takara-lend',
                                               'symbol': 'SPSEI',
                                               'pool_meta': None,
                                               'pool_id': 'e1874db0-b8b4-4a8e-b338-029b1b70efc7',
                                               'tvl_usd': 1876229.0,
                                               'apy_pct': 0.001,
                                               'apy_base_pct': 0.001,
                                               'apy_reward_pct': 0.0,
                                               'apy_mean_30d_pct': 0.001,
                                               'stablecoin': False,
                                               'il_risk': 'no'}]},
 'agent_brief': 'Sei holds $14.7M TVL, #55 among 426 chains (0.024% of all DeFi TVL). Sei stablecoin supply is $37.6M '
                '(+0.03% 1d, -0.69% 7d), signalling neutral; USDe dominance 0.0%, USDC dominance 89.64%, USDT '
                'dominance 4.17%. KAIO leads Sei DeFi with 41.19% share (top-3 74.25%, HHI 2525.3, '
                'highly_concentrated). No Sei stablecoin pools with TVL >= $1M and positive APY are currently listed. '
                'Informational only; not financial advice.'}

SEI_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/sei-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Sei ecosystem size and structure: live Sei chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Sei DeFi protocols by Sei TVL (KAIO, Saphyre V3, "
            "Zoo Finance, YeiLend, Splashing Stake and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, "
            "with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _SEI_NO_PARAMS,
        "output_example": _SEI_TVL_EXAMPLE,
        "tags": ["sei", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/sei-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Sei stablecoin flows and yields: live Sei stablecoin supply breakdown (USDC, "
            "USDT, syUSD, PYUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT "
            "dominance; top Sei DeFi yield pools (Ondo USDY, Apollo ACRED, Takara Lend and others; "
            "TVL >= $1M plus the largest Sei pools of any size) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _SEI_NO_PARAMS,
        "output_example": _SEI_YS_EXAMPLE,
        "tags": ["sei", "stablecoins", "yields", "apy"],
    },
    "/v1/sei-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Sei ecosystem call: structured agent brief combining the Sei capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT dominance, and top Sei yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _SEI_NO_PARAMS,
        "output_example": _SEI_BR_EXAMPLE,
        "tags": ["sei", "ecosystem", "brief", "capital-flows"],
    },
}


# --- Milestone #58: Unichain Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows) to stay well
# under PayAI's 5KB output.example limit; live responses return the full lists.
_UNICHAIN_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_UNICHAIN_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T13:35:37+00:00',
 'chain': 'Unichain',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'unichain_chain': {'unichain_tvl_usd': 18456517.22,
                    'global_tvl_rank': 51,
                    'chains_ranked': 426,
                    'all_chains_tvl_usd': 60600832248.15,
                    'share_of_all_defi_tvl_pct': 0.03,
                    'chains_ranked_above': [{'chain': 'Berachain', 'tvl_usd': 19053633.83},
                                            {'chain': 'Morph', 'tvl_usd': 18703897.44}],
                    'chains_ranked_below': [{'chain': 'Hedera', 'tvl_usd': 17715564.69},
                                            {'chain': 'Elysium', 'tvl_usd': 16073761.68}],
                    'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33186339996.22},
                                    {'rank': 2, 'chain': 'Base', 'tvl_usd': 4151361403.54},
                                    {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108492607.01}],
                    'chains_with_positive_tvl': 274,
                    'rank_note': None,
                    'chain_key_note': 'DefiLlama chain key "Unichain"; verified live on DefiLlama /v2/chains, '
                                      'protocols and stablecoins.'},
 'unichain_defi': {'unichain_defi_protocols_count': 49,
                   'unichain_protocols_listed_by_defillama': 66,
                   'data_note': None,
                   'sum_unichain_defi_protocol_tvl_usd': 21060808.81,
                   'top_protocols': [{'rank': 1,
                                      'protocol': 'Uniswap V3',
                                      'slug': 'uniswap-v3',
                                      'category': 'Dexs',
                                      'parent_protocol': 'parent#uniswap',
                                      'unichain_tvl_usd': 9024108.11,
                                      'share_of_unichain_defi_pct': 42.85,
                                      'tvl_change_1d_pct': 2.04,
                                      'tvl_change_7d_pct': 6.83,
                                      'overlaps_underlying': False},
                                     {'rank': 2,
                                      'protocol': 'Uniswap V4',
                                      'slug': 'uniswap-v4',
                                      'category': 'Dexs',
                                      'parent_protocol': 'parent#uniswap',
                                      'unichain_tvl_usd': 7325189.5,
                                      'share_of_unichain_defi_pct': 34.78,
                                      'tvl_change_1d_pct': 3.42,
                                      'tvl_change_7d_pct': 5.3,
                                      'overlaps_underlying': False},
                                     {'rank': 3,
                                      'protocol': 'alphagrowth',
                                      'slug': 'alphagrowth',
                                      'category': 'Risk Curators',
                                      'parent_protocol': None,
                                      'unichain_tvl_usd': 1486359.17,
                                      'share_of_unichain_defi_pct': 7.06,
                                      'tvl_change_1d_pct': 0.62,
                                      'tvl_change_7d_pct': 6.06,
                                      'overlaps_underlying': True},
                                     {'rank': 4,
                                      'protocol': 'Euler V2',
                                      'slug': 'euler-v2',
                                      'category': 'Lending',
                                      'parent_protocol': 'parent#euler',
                                      'unichain_tvl_usd': 1030474.61,
                                      'share_of_unichain_defi_pct': 4.89,
                                      'tvl_change_1d_pct': 0.47,
                                      'tvl_change_7d_pct': 0.43,
                                      'overlaps_underlying': False},
                                     {'rank': 5,
                                      'protocol': 'Aegis Markets',
                                      'slug': 'aegis-markets',
                                      'category': 'Liquidity Manager',
                                      'parent_protocol': None,
                                      'unichain_tvl_usd': 821516.67,
                                      'share_of_unichain_defi_pct': 3.9,
                                      'tvl_change_1d_pct': 2.25,
                                      'tvl_change_7d_pct': 6.41,
                                      'overlaps_underlying': False}],
                   'concentration': {'hhi': 3144.9,
                                     'hhi_label': 'highly_concentrated',
                                     'top3_share_pct': 84.69,
                                     'leader': 'Uniswap V3',
                                     'leader_share_pct': 42.85,
                                     'basis': 'share of summed Unichain TVL across DeFi protocols (excludes CEX/Bridge '
                                              'categories)'},
                   'tvl_weighted_change_1d_pct': 2.3,
                   'tvl_weighted_change_7d_pct': 5.74,
                   'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                  'momentum proxy.',
                   'category_breakdown': [{'category': 'Dexs', 'unichain_tvl_usd': 16496350.41, 'share_pct': 78.33},
                                          {'category': 'Lending', 'unichain_tvl_usd': 1823034.55, 'share_pct': 8.66},
                                          {'category': 'Risk Curators',
                                           'unichain_tvl_usd': 1653317.81,
                                           'share_pct': 7.85},
                                          {'category': 'Liquidity Manager',
                                           'unichain_tvl_usd': 823444.67,
                                           'share_pct': 3.91},
                                          {'category': 'Cross Chain Bridge',
                                           'unichain_tvl_usd': 84168.98,
                                           'share_pct': 0.4}],
                   'non_defi_context': [{'protocol': 'OKX', 'category': 'CEX', 'unichain_tvl_usd': 65885681.5},
                                        {'protocol': 'LayerZero V2',
                                         'category': 'Bridge',
                                         'unichain_tvl_usd': 68773.21},
                                        {'protocol': 't3rn Bridge', 'category': 'Bridge', 'unichain_tvl_usd': 0.1}]},
 'summary': 'Unichain chain TVL is $18.5M, rank #51 of 426 chains (0.03% of all-chain DeFi TVL). Top Unichain DeFi '
            'protocols: Uniswap V3 $9.0M, Uniswap V4 $7.3M, alphagrowth $1.5M. Top-3 share 84.69%, HHI 3144.9 '
            '(highly_concentrated); TVL-weighted protocol change +2.30% 1d / +5.74% 7d.',
 'example_note': 'Discovery example trimmed: fewer list rows. Live responses include full lists.'}
_UNICHAIN_YS_EXAMPLE: dict = {'as_of': '2026-12-24T13:35:38+00:00',
 'chain': 'Unichain',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'unichain_stablecoins': {'total_unichain_stablecoin_supply_usd': 89507641.73,
                          'total_change_1d_pct': 0.49,
                          'total_change_7d_pct': 6.39,
                          'total_change_30d_pct': 90.56,
                          'net_flow_1d_usd': 437008.14,
                          'net_flow_7d_usd': 5379934.82,
                          'net_flow_30d_usd': 42536950.53,
                          'usd_pegged_supply_usd': 89507641.73,
                          'stablecoins_tracked': 8,
                          'usde_dominance_pct': 0.0,
                          'usdc_dominance_pct': 22.39,
                          'usdt_dominance_pct': 77.6,
                          'dai_dominance_pct': 0.0,
                          'frax_dominance_pct': 0.0,
                          'dominance_note': 'Shares of total Unichain stablecoin supply (USD value, incl. any non-USD '
                                            'pegs). USDC includes USDC.e (bridged) if listed separately; USDT includes '
                                            'USDT0 if listed separately.',
                          'unichain_stablecoins_listed_by_defillama': 8,
                          'featured': {'USDC': {'symbol': 'USDC',
                                                'name': 'USD Coin',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.9997691759999998,
                                                'supply_usd': 20039225.16,
                                                'share_pct': 22.39,
                                                'change_1d_pct': 0.84,
                                                'change_7d_pct': 6.14,
                                                'change_30d_pct': 9.9},
                                       'USDT': {'symbol': 'USDT',
                                                'name': 'Tether',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.99898,
                                                'supply_usd': 69461912.89,
                                                'share_pct': 77.6,
                                                'change_1d_pct': 0.39,
                                                'change_7d_pct': 6.47,
                                                'change_30d_pct': 141.77},
                                       'DAI': {'symbol': 'DAI',
                                               'name': 'Dai',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 1.0000303023169483,
                                               'supply_usd': 4359.01,
                                               'share_pct': 0.0,
                                               'change_1d_pct': 0.0,
                                               'change_7d_pct': 0.0,
                                               'change_30d_pct': -1.78}},
                          'unpriced_stablecoins': [],
                          'no_price_stablecoins': [],
                          'depegged_stablecoins': [],
                          'priced_stablecoin_supply_usd': 89507641.73,
                          'data_quality_note': 'DefiLlama reports Unichain circulating supply at peg value. Assets '
                                               'with price_usd null (if any) and deeply depegged assets (price < '
                                               '$0.90) are still counted at peg value in '
                                               'total_unichain_stablecoin_supply_usd; priced_stablecoin_supply_usd '
                                               'excludes assets with no price.',
                          'top_stablecoins': [{'symbol': 'USDT',
                                               'name': 'Tether',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 0.99898,
                                               'supply_usd': 69461912.89,
                                               'share_pct': 77.6,
                                               'change_1d_pct': 0.39,
                                               'change_7d_pct': 6.47,
                                               'change_30d_pct': 141.77},
                                              {'symbol': 'USDC',
                                               'name': 'USD Coin',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 0.9997691759999998,
                                               'supply_usd': 20039225.16,
                                               'share_pct': 22.39,
                                               'change_1d_pct': 0.84,
                                               'change_7d_pct': 6.14,
                                               'change_30d_pct': 9.9},
                                              {'symbol': 'DAI',
                                               'name': 'Dai',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 1.0000303023169483,
                                               'supply_usd': 4359.01,
                                               'share_pct': 0.0,
                                               'change_1d_pct': 0.0,
                                               'change_7d_pct': 0.0,
                                               'change_30d_pct': -1.78},
                                              {'symbol': 'FRXUSD',
                                               'name': 'Frax USD',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 0.9999437116998189,
                                               'supply_usd': 1824.25,
                                               'share_pct': 0.0,
                                               'change_1d_pct': 0.0,
                                               'change_7d_pct': 4.34,
                                               'change_30d_pct': 4.34}],
                          'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'unichain_yields': {'min_pool_tvl_usd': 1000000.0,
                     'unichain_pools_total': 24,
                     'unichain_pools_above_min_tvl': 3,
                     'unichain_pools_below_min_tvl': 21,
                     'data_note': None,
                     'below_min_tvl_note': None,
                     'largest_unichain_pools_any_tvl': [{'project': 'uniswap-v4',
                                                         'symbol': 'ETH-USDC',
                                                         'pool_meta': '0.05%',
                                                         'pool_id': '9b6ab030-0d7a-4a13-8b6a-ca5045071d7a',
                                                         'tvl_usd': 2483916.0,
                                                         'apy_pct': 14.924,
                                                         'apy_base_pct': 14.924,
                                                         'apy_reward_pct': None,
                                                         'apy_mean_30d_pct': 15.466,
                                                         'stablecoin': False,
                                                         'il_risk': 'yes'},
                                                        {'project': 'uniswap-v4',
                                                         'symbol': 'ETH-WBTC',
                                                         'pool_meta': 'Dynamic fee (hook)',
                                                         'pool_id': '8af2800a-b820-5f24-b8a0-c7836ba971da',
                                                         'tvl_usd': 1387201.0,
                                                         'apy_pct': 1.848,
                                                         'apy_base_pct': 1.848,
                                                         'apy_reward_pct': None,
                                                         'apy_mean_30d_pct': 2.151,
                                                         'stablecoin': False,
                                                         'il_risk': 'yes'}],
                     'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= '
                                     '$1M; largest_unichain_pools_any_tvl lists the biggest Unichain pools regardless '
                                     'of size.',
                     'top_pools_by_tvl': [{'project': 'uniswap-v4',
                                           'symbol': 'ETH-USDC',
                                           'pool_meta': '0.05%',
                                           'pool_id': '9b6ab030-0d7a-4a13-8b6a-ca5045071d7a',
                                           'tvl_usd': 2483916.0,
                                           'apy_pct': 14.924,
                                           'apy_base_pct': 14.924,
                                           'apy_reward_pct': None,
                                           'apy_mean_30d_pct': 15.466,
                                           'stablecoin': False,
                                           'il_risk': 'yes'},
                                          {'project': 'uniswap-v4',
                                           'symbol': 'ETH-WBTC',
                                           'pool_meta': 'Dynamic fee (hook)',
                                           'pool_id': '8af2800a-b820-5f24-b8a0-c7836ba971da',
                                           'tvl_usd': 1387201.0,
                                           'apy_pct': 1.848,
                                           'apy_base_pct': 1.848,
                                           'apy_reward_pct': None,
                                           'apy_mean_30d_pct': 2.151,
                                           'stablecoin': False,
                                           'il_risk': 'yes'}],
                     'top_stablecoin_pools_by_apy': [],
                     'tvl_weighted_stablecoin_apy_pct': None,
                     'best_stablecoin_pool': None,
                     'projects': [{'project': 'uniswap-v4',
                                   'pools_above_min_tvl': 3,
                                   'tvl_usd': 5238713.0,
                                   'best_stable_apy_pct': None}]},
 'summary': 'Unichain stablecoin supply $89.5M (+0.49% 1d, +6.39% 7d, +90.56% 30d; 7d net flow $5.4M); USDC dominance '
            '22.39%, USDT dominance 77.6%, DAI dominance 0.0%, FRAX dominance 0.0%. Featured: USDC $20.0M, USDT '
            '$69.5M, DAI $4.4k. 3 Unichain pools with TVL >= $1M; TVL-weighted stablecoin APY n/a.',
 'example_note': 'Discovery example trimmed: fewer list rows. Live responses include full lists.'}
_UNICHAIN_BR_EXAMPLE: dict = {'as_of': '2026-12-24T13:35:38+00:00',
 'chain': 'Unichain',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 89507641.73,
                   'stablecoin_change_1d_pct': 0.49,
                   'stablecoin_change_7d_pct': 6.39,
                   'stablecoin_change_30d_pct': 90.56,
                   'net_flow_7d_usd': 5379934.82,
                   'protocol_tvl_weighted_change_7d_pct': 5.74,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'unichain_chain': {'unichain_tvl_usd': 18456517.22,
                    'global_tvl_rank': 51,
                    'chains_ranked': 426,
                    'all_chains_tvl_usd': 60600832248.15,
                    'share_of_all_defi_tvl_pct': 0.03,
                    'chains_ranked_above': [{'chain': 'Berachain', 'tvl_usd': 19053633.83},
                                            {'chain': 'Morph', 'tvl_usd': 18703897.44}],
                    'chains_ranked_below': [{'chain': 'Hedera', 'tvl_usd': 17715564.69},
                                            {'chain': 'Elysium', 'tvl_usd': 16073761.68}],
                    'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33186339996.22},
                                    {'rank': 2, 'chain': 'Base', 'tvl_usd': 4151361403.54},
                                    {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108492607.01}],
                    'chains_with_positive_tvl': 274,
                    'rank_note': None,
                    'chain_key_note': 'DefiLlama chain key "Unichain"; verified live on DefiLlama /v2/chains, '
                                      'protocols and stablecoins.'},
 'top_protocols': {'leader': 'Uniswap V3',
                   'leader_share_pct': 42.85,
                   'top3_share_pct': 84.69,
                   'hhi': 3144.9,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'Uniswap V3',
                             'category': 'Dexs',
                             'unichain_tvl_usd': 9024108.11,
                             'share_of_unichain_defi_pct': 42.85,
                             'tvl_change_1d_pct': 2.04,
                             'tvl_change_7d_pct': 6.83},
                            {'protocol': 'Uniswap V4',
                             'category': 'Dexs',
                             'unichain_tvl_usd': 7325189.5,
                             'share_of_unichain_defi_pct': 34.78,
                             'tvl_change_1d_pct': 3.42,
                             'tvl_change_7d_pct': 5.3},
                            {'protocol': 'alphagrowth',
                             'category': 'Risk Curators',
                             'unichain_tvl_usd': 1486359.17,
                             'share_of_unichain_defi_pct': 7.06,
                             'tvl_change_1d_pct': 0.62,
                             'tvl_change_7d_pct': 6.06},
                            {'protocol': 'Euler V2',
                             'category': 'Lending',
                             'unichain_tvl_usd': 1030474.61,
                             'share_of_unichain_defi_pct': 4.89,
                             'tvl_change_1d_pct': 0.47,
                             'tvl_change_7d_pct': 0.43}]},
 'stablecoins': {'total_unichain_stablecoin_supply_usd': 89507641.73,
                 'total_change_1d_pct': 0.49,
                 'total_change_7d_pct': 6.39,
                 'total_change_30d_pct': 90.56,
                 'net_flow_7d_usd': 5379934.82,
                 'usdc_dominance_pct': 22.39,
                 'usdt_dominance_pct': 77.6,
                 'dai_dominance_pct': 0.0,
                 'frax_dominance_pct': 0.0,
                 'featured': {'USDC': 20039225.16, 'USDT': 69461912.89, 'DAI': 4359.01},
                 'unpriced_stablecoins': []},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [{'project': 'uniswap-v4',
                                      'symbol': 'ETH-USDC',
                                      'pool_meta': '0.05%',
                                      'pool_id': '9b6ab030-0d7a-4a13-8b6a-ca5045071d7a',
                                      'tvl_usd': 2483916.0,
                                      'apy_pct': 14.924,
                                      'apy_base_pct': 14.924,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 15.466,
                                      'stablecoin': False,
                                      'il_risk': 'yes'},
                                     {'project': 'uniswap-v4',
                                      'symbol': 'ETH-WBTC',
                                      'pool_meta': 'Dynamic fee (hook)',
                                      'pool_id': '8af2800a-b820-5f24-b8a0-c7836ba971da',
                                      'tvl_usd': 1387201.0,
                                      'apy_pct': 1.848,
                                      'apy_base_pct': 1.848,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 2.151,
                                      'stablecoin': False,
                                      'il_risk': 'yes'}],
                'largest_unichain_pools_any_tvl': [{'project': 'uniswap-v4',
                                                    'symbol': 'ETH-USDC',
                                                    'pool_meta': '0.05%',
                                                    'pool_id': '9b6ab030-0d7a-4a13-8b6a-ca5045071d7a',
                                                    'tvl_usd': 2483916.0,
                                                    'apy_pct': 14.924,
                                                    'apy_base_pct': 14.924,
                                                    'apy_reward_pct': None,
                                                    'apy_mean_30d_pct': 15.466,
                                                    'stablecoin': False,
                                                    'il_risk': 'yes'},
                                                   {'project': 'uniswap-v4',
                                                    'symbol': 'ETH-WBTC',
                                                    'pool_meta': 'Dynamic fee (hook)',
                                                    'pool_id': '8af2800a-b820-5f24-b8a0-c7836ba971da',
                                                    'tvl_usd': 1387201.0,
                                                    'apy_pct': 1.848,
                                                    'apy_base_pct': 1.848,
                                                    'apy_reward_pct': None,
                                                    'apy_mean_30d_pct': 2.151,
                                                    'stablecoin': False,
                                                    'il_risk': 'yes'}]},
 'agent_brief': 'Unichain holds $18.5M TVL, #51 among 426 chains (0.03% of all DeFi TVL). Unichain stablecoin supply '
                'is $89.5M (+0.49% 1d, +6.39% 7d), signalling inflows; USDC dominance 22.39%, USDT dominance 77.6%, '
                'DAI dominance 0.0%, FRAX dominance 0.0%. Uniswap V3 leads Unichain DeFi with 42.85% share (top-3 '
                '84.69%, HHI 3144.9, highly_concentrated). No Unichain stablecoin pools with TVL >= $1M and positive '
                'APY are currently listed. Informational only; not financial advice.',
 'example_note': 'Discovery example trimmed: fewer list rows. Live responses include full lists.'}

UNICHAIN_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/unichain-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Unichain ecosystem size and structure: live Unichain chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Unichain DeFi protocols by Unichain TVL (Uniswap V3, "
            "Uniswap V4, alphagrowth, Euler V2, Aegis Markets and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. DefiLlama chain key 'Unichain' verified live. "
            "sources_ok / upstream_errors report upstream status, with stale-cache fallback. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _UNICHAIN_NO_PARAMS,
        "output_example": _UNICHAIN_TVL_EXAMPLE,
        "tags": ["unichain", "unichain-network", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/unichain-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Unichain stablecoin flows and yields: live Unichain stablecoin supply breakdown (USDT "
            "(incl. USDT0), USDC, DAI, FRXUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and "
            "dominance; top Unichain DeFi yield pools (TVL >= $1M plus largest_unichain_pools_any_tvl) by TVL and top "
            "stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups, with data-quality flags for "
            "unpriced or depegged stablecoins. No query parameters required"
        ),
        "input": {},
        "schema": _UNICHAIN_NO_PARAMS,
        "output_example": _UNICHAIN_YS_EXAMPLE,
        "tags": ["unichain", "unichain-network", "stablecoins", "yields", "apy", "usdc"],
    },
    "/v1/unichain-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Unichain ecosystem call: structured agent brief combining the Unichain capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and top Unichain yield pools, with a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _UNICHAIN_NO_PARAMS,
        "output_example": _UNICHAIN_BR_EXAMPLE,
        "tags": ["unichain", "unichain-network", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **SEI_PRODUCTS, **UNICHAIN_PRODUCTS}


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
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc




@app.get("/v1/upcoming-unlocks")
async def v1_upcoming_unlocks(
    days: int = Query(30, ge=1, le=90, description="Lookahead window in days (1-90; typical 7, 30, 90)"),
    limit: int = Query(25, ge=1, le=100, description="Max rows per ranked list (1-100)"),
) -> JSONResponse:
    return await _guard(upcoming_unlocks(days, limit))


@app.get("/v1/fdv-overhang-screener")
async def v1_fdv_overhang_screener(
    min_mcap_usd: float = Query(0, ge=0, description="Minimum circulating market cap in USD"),
    limit: int = Query(25, ge=1, le=100, description="Max tokens per ranked list (1-100)"),
) -> JSONResponse:
    return await _guard(fdv_overhang_screener(min_mcap_usd, limit))


@app.get("/v1/unlock-shock-brief")
async def v1_unlock_shock_brief(
    token: str | None = Query(None, description="Optional token slug, name or symbol, e.g. arbitrum, sui, ONDO"),
    symbol: str | None = Query(None, description="Optional token symbol, e.g. ARB, SUI, TIA"),
    days: int = Query(30, ge=1, le=90, description="Lookahead window in days (1-90)"),
) -> JSONResponse:
    return await _guard(unlock_shock_brief(token, symbol, days))



async def _run_sei(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/sei-tvl-protocols")
async def v1_sei_tvl_protocols() -> JSONResponse:
    return await _run_sei(sei_tvl_protocols())


@app.get("/v1/sei-yields-stablecoins")
async def v1_sei_yields_stablecoins() -> JSONResponse:
    return await _run_sei(sei_yields_stablecoins())


@app.get("/v1/sei-ecosystem-brief")
async def v1_sei_ecosystem_brief() -> JSONResponse:
    return await _run_sei(sei_ecosystem_brief())


async def _run_unichain(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/unichain-tvl-protocols")
async def v1_unichain_tvl_protocols() -> JSONResponse:
    return await _run_unichain(unichain_tvl_protocols())


@app.get("/v1/unichain-yields-stablecoins")
async def v1_unichain_yields_stablecoins() -> JSONResponse:
    return await _run_unichain(unichain_yields_stablecoins())


@app.get("/v1/unichain-ecosystem-brief")
async def v1_unichain_ecosystem_brief() -> JSONResponse:
    return await _run_unichain(unichain_ecosystem_brief())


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
        "sei_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in SEI_PRODUCTS.items()},
        "unichain_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in UNICHAIN_PRODUCTS.items()},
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
        "endpoints": {
            "GET /health": "free",
            "GET /.well-known/x402": "free discovery catalog",
            "GET /openapi.json": "free OpenAPI",
            "GET /v1/upcoming-unlocks": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/fdv-overhang-screener": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/unlock-shock-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Sei Ecosystem Intel]" for path, p in SEI_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Unichain Ecosystem Intel]" for path, p in UNICHAIN_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
