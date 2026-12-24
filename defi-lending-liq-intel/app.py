"""DeFi Lending Rates, Utilization & Liquidation Risk Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from avaxeco import avalanche_ecosystem_brief, avalanche_tvl_protocols, avalanche_yields_stablecoins
from scanner import borrow_stress_brief, lending_rates_top, utilization_spikes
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
DEFAULT_PUBLIC_BASE_URL = "https://defi-lending-liq-intel.onrender.com"
PORT = int(os.getenv("PORT", "8416"))

SERVICE_NAME = "DeFi Lending Rates, Utilization & Liquidation Risk Intel"
SERVICE_DESCRIPTION = (
    "x402-paid DeFi lending intelligence for agents, from DeFiLlama's public yields/borrow dataset (Aave, Morpho, Compound, "
    "Spark, Venus, Kamino, Euler, Fluid and more; Morpho / DeFiLlama pools fallbacks): top supply and borrow APYs, net "
    "borrow-supply spread, TVL, total supplied/borrowed and utilization across major lending protocols and chains; "
    "high-utilization pools approaching kink / rate-spike thresholds ranked by utilization and borrow stress; and a borrow "
    "stress brief with a 0-100 DeFi lending stress score, borrow-cost spikes, kink-zone pool count and TVL at risk, top "
    "carry / de-risk signals and a structured agent summary (market-wide when no chain or protocol is given). "
    "No query parameters required. Pay per call in USDC on Base."
)

_RATES_SCHEMA = {
    "chain": {"type": "string", "description": "Optional chain filter, e.g. Ethereum, Base, Arbitrum, Solana (aliases: eth, arb, op, bnb)"},
    "protocol": {"type": "string", "description": "Optional protocol filter, e.g. aave-v3, morpho-blue, compound-v3 (aliases: aave, morpho, compound)"},
    "symbol": {"type": "string", "description": "Optional asset symbol filter, e.g. USDC, WETH"},
    "min_tvl_usd": {"type": "number", "description": "Minimum pool size (total supplied USD)", "default": 1000000},
    "limit": {"type": "integer", "description": "Max rows per ranked list (1-100)", "default": 25},
}
_UTIL_SCHEMA = {
    "min_utilization_pct": {"type": "number", "description": "Minimum utilization % to include (0-120)", "default": 80},
    "min_tvl_usd": {"type": "number", "description": "Minimum pool size (total supplied USD)", "default": 500000},
    "limit": {"type": "integer", "description": "Max rows per ranked list (1-100)", "default": 25},
    "chain": {"type": "string", "description": "Optional chain filter"},
    "protocol": {"type": "string", "description": "Optional protocol filter"},
}
_BRIEF_SCHEMA = {
    "chain": {"type": "string", "description": "Optional chain filter, e.g. Base. Omitted = market-wide"},
    "protocol": {"type": "string", "description": "Optional protocol filter, e.g. aave-v3. Omitted = market-wide"},
}

_POOL_EX = {
    "protocol": "dolomite", "chain": "Ethereum", "symbol": "USD1", "pool_meta": None, "stablecoin": True,
    "supply_apy": 32.005, "supply_apy_base": 32.005, "supply_apy_reward": None, "borrow_apy": 34.969,
    "borrow_apy_reward": None, "borrow_apy_net": 34.969, "net_spread_apy": 2.964, "tvl_usd": 0.0,
    "total_supplied_usd": 75845659.0, "total_borrowed_usd": 76255243.0, "available_liquidity_usd": 0.0,
    "utilization_pct": 100.54, "utilization_zone": "critical", "ltv": 0.0, "supply_apy_change_1d": 0.1,
    "supply_apy_change_7d": -0.4, "pool_id": "…", "rank": 1,
}
_RATES_EXAMPLE = {
    "as_of": "2026-12-24T03:30:00+00:00",
    "filters": {"chain": None, "protocol": None, "symbol": None, "min_tvl_usd": 1000000, "limit": 25},
    "coverage": {"pools_in_dataset": 1437, "pools_matching_filters": 1431, "pools_above_min_tvl": 600, "pools_with_borrow_rate": 571,
                 "source": "defillama:yields.llama.fi/poolsBorrow", "borrow_metrics_available": True, "upstream_errors": []},
    "market_summary": {"total_supplied_usd": 31330110870.0, "total_borrowed_usd": 18118577996.0, "aggregate_utilization_pct": 57.83,
                       "supply_weighted_supply_apy": 1.567, "borrow_weighted_borrow_apy": 3.983, "median_stablecoin_borrow_apy": 5.053},
    "top_supply_apy": [_POOL_EX], "top_borrow_apy": [_POOL_EX], "cheapest_borrow_apy": [_POOL_EX],
    "top_net_spread": [_POOL_EX], "largest_by_supplied": [_POOL_EX],
    "by_protocol_chain": [{"protocol": "aave-v3", "chain": "Ethereum", "pools": 24, "total_supplied_usd": 13041295423.0,
                           "total_borrowed_usd": 7561535273.0, "utilization_pct": 57.98, "supply_weighted_supply_apy": 1.761,
                           "borrow_weighted_borrow_apy": 3.41}],
    "summary": "600 lending pools (size >= $1.00M) across 81 protocol/chain pairs: $31.33B supplied, $18.12B borrowed, aggregate utilization 57.8%.",
    "methodology": "Pool size for min_tvl_usd = total supplied USD ...",
}
_UTIL_EX = dict(_POOL_EX, borrow_stress_score=90.0, borrow_stress_level="severe", borrow_apy_vs_median=7.01,
                withdrawable_before_100pct_usd=0.0)
_UTIL_EXAMPLE = {
    "as_of": "2026-12-24T03:30:00+00:00",
    "filters": {"min_utilization_pct": 80, "min_tvl_usd": 500000, "limit": 25, "chain": None, "protocol": None},
    "coverage": {"pools_in_dataset": 1437, "pools_with_utilization_above_min_tvl": 680, "pools_at_or_above_threshold": 199,
                 "source": "defillama:yields.llama.fi/poolsBorrow", "borrow_metrics_available": True, "upstream_errors": []},
    "utilization_zones": {"elevated": {"pools": 134, "total_supplied_usd": 9642139105.0, "total_borrowed_usd": 8178478019.0, "available_liquidity_usd": 1463661086.0},
                          "kink": {"pools": 43, "total_supplied_usd": 1033039350.0, "total_borrowed_usd": 949192101.0, "available_liquidity_usd": 83847249.0},
                          "critical": {"pools": 22, "total_supplied_usd": 499639842.0, "total_borrowed_usd": 484923613.0, "available_liquidity_usd": 15133896.0}},
    "median_borrow_apy_reference": 4.99,
    "ranked_by_utilization": [_UTIL_EX], "ranked_by_borrow_stress": [_UTIL_EX],
    "summary": "199 of 680 lending pools (size >= $500.0K) are at or above 80% utilization; 65 pools are in the kink zone (>= 90%), of which 22 are critical (>= 95%).",
    "methodology": "Utilization zones: elevated 80-90%, kink 90-95%, critical >= 95% ...",
}
_BRIEF_EXAMPLE = {
    "as_of": "2026-12-24T03:30:00+00:00",
    "scope": {"chain": None, "protocol": None, "label": "market-wide"},
    "coverage": {"pools_in_dataset": 1437, "pools_in_scope": 1431, "pools_in_scope_above_500k": 725,
                 "source": "defillama:yields.llama.fi/poolsBorrow", "borrow_metrics_available": True, "upstream_errors": []},
    "stress": {"stress_score": 26.8, "stress_level": "low",
               "components": {"aggregate_utilization": 12.5, "kink_zone_borrow_share": 7.9, "stablecoin_borrow_cost": 3.0, "borrow_cost_spikes": 3.4}},
    "totals": {"total_supplied_usd": 31422461068.0, "total_borrowed_usd": 18162367911.0, "aggregate_utilization_pct": 57.8,
               "borrow_weighted_borrow_apy": 3.988, "median_stablecoin_borrow_apy": 4.988, "stablecoin_borrow_weighted_borrow_apy": 4.818,
               "elevated_utilization_pools": 134, "kink_zone_pools": 65, "kink_zone_borrowed_usd": 1434115714.0,
               "kink_zone_supplied_usd": 1532679192.0, "kink_zone_borrow_share_pct": 7.9, "critical_utilization_pools": 22,
               "borrow_cost_spike_pools": 41, "supply_apy_1d_jump_pools": 9},
    "top_stressed_pools": [_UTIL_EX], "borrow_cost_spikes": [_UTIL_EX], "supply_apy_1d_jumps": [_POOL_EX],
    "carry_signals": {"top_stablecoin_supply_apy": [], "negative_spread_reward_subsidized": []},
    "de_risk_signals": [_UTIL_EX],
    "by_protocol": [{"protocol": "aave-v3", "pools": 60, "total_supplied_usd": 20000000000.0, "total_borrowed_usd": 11000000000.0,
                     "utilization_pct": 55.0, "kink_zone_pools": 3, "borrow_weighted_borrow_apy": 3.6}],
    "agent_brief": "DeFi lending stress brief (market-wide): stress score 26.8/100 (low). ...",
    "methodology": "stress_score 0-100 = aggregate utilization + kink-zone borrow share + stablecoin borrow cost + borrow-cost spikes ...",
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/lending-rates-top": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need current DeFi lending rates: top supply APYs, top and cheapest borrow APYs, net borrow-supply "
            "spread, TVL, total supplied/borrowed, available liquidity and utilization across major lending protocols (Aave, "
            "Morpho, Compound, Spark, Venus, Kamino, Euler, Fluid...) and chains, plus per protocol/chain aggregates and a "
            "market summary. Optional chain, protocol, symbol, min_tvl_usd (default 1000000), limit (default 25). "
            "No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _RATES_SCHEMA},
        "output_example": _RATES_EXAMPLE,
        "tags": ["defi", "lending", "apy", "borrow-rates", "supply-rates", "aave", "morpho"],
    },
    "/v1/utilization-spikes": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need DeFi lending utilization and liquidity risk: pools at high utilization approaching kink / "
            "borrow rate-spike thresholds, ranked by utilization % and by a 0-100 borrow stress score, with utilization zone "
            "(elevated / kink / critical), borrow APY vs median, withdrawable liquidity before 100% utilization, and counts "
            "and TVL per utilization zone. Optional min_utilization_pct (default 80), min_tvl_usd (default 500000), limit "
            "(default 25), chain, protocol. No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _UTIL_SCHEMA},
        "output_example": _UTIL_EXAMPLE,
        "tags": ["defi", "lending", "utilization", "liquidity-risk", "kink", "liquidation-risk"],
    },
    "/v1/borrow-stress-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a DeFi lending stress brief: overall 0-100 lending stress score and level with components, "
            "aggregate utilization, borrow-cost spikes, 1d supply APY jumps, kink-zone pool count and borrowed/supplied USD at "
            "risk, top stressed pools, top stablecoin carry signals, de-risk signals, per-protocol breakdown and a structured "
            "agent summary. Optional chain and/or protocol (omitted = market-wide). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["defi", "lending", "stress", "borrow-cost", "liquidation-risk", "brief"],
    },
}


# --- Milestone #31: Avalanche Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped) so each Bazaar extension stays under PayAI's
# discovery size limit; the live paid responses are unchanged and return full lists.
_AVAX_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_AVAX_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T07:50:29+00:00',
 'chain': 'Avalanche',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'avax_chain': {'avax_tvl_usd': 419552542.02,
                'global_tvl_rank': 14,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60068182048.92,
                'share_of_all_defi_tvl_pct': 0.698,
                'chains_ranked_above': [{'chain': 'Anubis', 'tvl_usd': 456229936.19},
                                        {'chain': 'Bitcoin', 'tvl_usd': 431664576.6}],
                'chains_ranked_below': [{'chain': 'Stable', 'tvl_usd': 401440436.91},
                                        {'chain': 'OP Mainnet', 'tvl_usd': 383801145.74}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32879582584.69},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4089568458.38},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4061670716.12},
                                {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985630597.88},
                                {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3640509081.22}]},
 'avax_defi': {'avax_defi_protocols_count': 353,
               'sum_avax_defi_protocol_tvl_usd': 1035506951.59,
               'top_protocols': [{'rank': 1,
                                  'protocol': 'Grove Finance',
                                  'slug': 'grove-finance',
                                  'category': 'Onchain Capital Allocator',
                                  'parent_protocol': None,
                                  'avax_tvl_usd': 265520250.0,
                                  'share_of_avax_defi_pct': 25.64,
                                  'tvl_change_1d_pct': 0.94,
                                  'tvl_change_7d_pct': 3.37,
                                  'overlaps_underlying': True},
                                 {'rank': 2,
                                  'protocol': 'Aave V3',
                                  'slug': 'aave-v3',
                                  'category': 'Lending',
                                  'parent_protocol': 'parent#aave',
                                  'avax_tvl_usd': 188732784.33,
                                  'share_of_avax_defi_pct': 18.23,
                                  'tvl_change_1d_pct': 1.6,
                                  'tvl_change_7d_pct': 6.48,
                                  'overlaps_underlying': False},
                                 {'rank': 3,
                                  'protocol': 'Benqi Staked Avax',
                                  'slug': 'benqi-staked-avax',
                                  'category': 'Liquid Staking',
                                  'parent_protocol': 'parent#benqi',
                                  'avax_tvl_usd': 135724190.79,
                                  'share_of_avax_defi_pct': 13.11,
                                  'tvl_change_1d_pct': 2.78,
                                  'tvl_change_7d_pct': 0.9,
                                  'overlaps_underlying': False},
                                 {'rank': 4,
                                  'protocol': 'Avant avUSD',
                                  'slug': 'avant-avusd',
                                  'category': 'Basis Trading',
                                  'parent_protocol': 'parent#avant-protocol',
                                  'avax_tvl_usd': 88723720.25,
                                  'share_of_avax_defi_pct': 8.57,
                                  'tvl_change_1d_pct': -0.1,
                                  'tvl_change_7d_pct': 2.65,
                                  'overlaps_underlying': False},
                                 {'rank': 5,
                                  'protocol': 'Benqi Lending',
                                  'slug': 'benqi-lending',
                                  'category': 'Lending',
                                  'parent_protocol': 'parent#benqi',
                                  'avax_tvl_usd': 69531855.41,
                                  'share_of_avax_defi_pct': 6.71,
                                  'tvl_change_1d_pct': 2.64,
                                  'tvl_change_7d_pct': 0.79,
                                  'overlaps_underlying': False},
                                 {'rank': 6,
                                  'protocol': 'Aave V4',
                                  'slug': 'aave-v4',
                                  'category': 'Lending',
                                  'parent_protocol': 'parent#aave',
                                  'avax_tvl_usd': 61750442.77,
                                  'share_of_avax_defi_pct': 5.96,
                                  'tvl_change_1d_pct': 1.92,
                                  'tvl_change_7d_pct': 8.62,
                                  'overlaps_underlying': False},
                                 {'rank': 7,
                                  'protocol': 'Ethena Pay',
                                  'slug': 'ethena-pay',
                                  'category': 'Crypto Card Issuer',
                                  'parent_protocol': 'parent#ethena',
                                  'avax_tvl_usd': 41143475.13,
                                  'share_of_avax_defi_pct': 3.97,
                                  'tvl_change_1d_pct': 2.94,
                                  'tvl_change_7d_pct': 24.83,
                                  'overlaps_underlying': False},
                                 {'rank': 8,
                                  'protocol': 'Upshift',
                                  'slug': 'upshift',
                                  'category': 'Onchain Capital Allocator',
                                  'parent_protocol': None,
                                  'avax_tvl_usd': 30918946.91,
                                  'share_of_avax_defi_pct': 2.99,
                                  'tvl_change_1d_pct': 0.75,
                                  'tvl_change_7d_pct': 5.93,
                                  'overlaps_underlying': True}],
               'concentration': {'hhi': 1352.7,
                                 'hhi_label': 'unconcentrated',
                                 'top3_share_pct': 56.97,
                                 'leader': 'Grove Finance',
                                 'leader_share_pct': 25.64,
                                 'basis': 'share of summed Avalanche TVL across DeFi protocols (excludes CEX/Bridge '
                                          'categories)'},
               'tvl_weighted_change_1d_pct': 1.44,
               'tvl_weighted_change_7d_pct': 4.4,
               'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                              'momentum proxy.',
               'category_breakdown': [{'category': 'Lending', 'avax_tvl_usd': 331886962.98, 'share_pct': 32.05},
                                      {'category': 'Onchain Capital Allocator',
                                       'avax_tvl_usd': 309529484.54,
                                       'share_pct': 29.89},
                                      {'category': 'Liquid Staking', 'avax_tvl_usd': 136638793.04, 'share_pct': 13.2},
                                      {'category': 'Basis Trading', 'avax_tvl_usd': 88732172.47, 'share_pct': 8.57},
                                      {'category': 'Dexs', 'avax_tvl_usd': 76352670.23, 'share_pct': 7.37},
                                      {'category': 'Crypto Card Issuer',
                                       'avax_tvl_usd': 41143475.13,
                                       'share_pct': 3.97}],
               'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'avax_tvl_usd': 185346918.24},
                                    {'protocol': 'Robinhood', 'category': 'CEX', 'avax_tvl_usd': 78851635.32},
                                    {'protocol': 'Bybit', 'category': 'CEX', 'avax_tvl_usd': 60724559.68}]},
 'summary': 'Avalanche chain TVL is $419.6M, rank #14 of 426 chains (0.698% of all-chain DeFi TVL). Top Avalanche DeFi '
            'protocols: Grove Finance $265.5M, Aave V3 $188.7M, Benqi Staked Avax $135.7M. Top-3 share 56.97%, HHI '
            '1352.7 (unconcentrated); TVL-weighted protocol change +1.44% 1d / +4.40% 7d.'}

_AVAX_YS_EXAMPLE: dict = {'as_of': '2026-12-24T07:50:30+00:00',
 'chain': 'Avalanche',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'avax_stablecoins': {'total_avax_stablecoin_supply_usd': 1040932941.99,
                      'total_change_1d_pct': -2.88,
                      'total_change_7d_pct': 0.08,
                      'total_change_30d_pct': 9.66,
                      'net_flow_1d_usd': -30905079.0,
                      'net_flow_7d_usd': 879826.58,
                      'net_flow_30d_usd': 91705177.39,
                      'usd_pegged_supply_usd': 1036461890.82,
                      'stablecoins_tracked': 51,
                      'usdc_dominance_pct': 21.53,
                      'usdt_dominance_pct': 23.29,
                      'dominance_note': 'USDC includes USDC.e (bridged); USDT includes USDT0 if listed separately.',
                      'featured': {'USDC': 224123076.51,
                                   'USDT': 242447127.08,
                                   'DAI': 7776528.44,
                                   'AUSD': 2187165.74,
                                   'USDE': 328760176.84,
                                   'AVUSD': 87965792.71,
                                   'USP': 65437888.76,
                                   'GHO': 20057776.37,
                                   'EURC': 2115459.84},
                      'top_stablecoins': [{'symbol': 'USDe',
                                           'name': 'Ethena USDe',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9997189379999999,
                                           'supply_usd': 328760176.84,
                                           'share_pct': 31.58,
                                           'change_1d_pct': 11.9,
                                           'change_7d_pct': 127.65,
                                           'change_30d_pct': 172.87},
                                          {'symbol': 'USDT',
                                           'name': 'Tether',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.99882,
                                           'supply_usd': 242447127.08,
                                           'share_pct': 23.29,
                                           'change_1d_pct': -5.82,
                                           'change_7d_pct': -23.02,
                                           'change_30d_pct': -33.7},
                                          {'symbol': 'USDC',
                                           'name': 'USD Coin',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.999768879,
                                           'supply_usd': 224123076.51,
                                           'share_pct': 21.53,
                                           'change_1d_pct': -2.55,
                                           'change_7d_pct': -22.56,
                                           'change_30d_pct': -4.59},
                                          {'symbol': 'avUSD',
                                           'name': 'Avant USD',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9991473656668161,
                                           'supply_usd': 87965792.71,
                                           'share_pct': 8.45,
                                           'change_1d_pct': -0.04,
                                           'change_7d_pct': 2.91,
                                           'change_30d_pct': -1.26}],
                      'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'avax_yields': {'min_pool_tvl_usd': 1000000.0,
                 'avax_pools_total': 251,
                 'avax_pools_above_min_tvl': 48,
                 'top_pools_by_tvl': [{'project': 'blackrock-buidl',
                                       'symbol': 'BUIDL',
                                       'pool_meta': None,
                                       'pool_id': '0906793c-ec02-4c77-9e0e-eee007269d2f',
                                       'tvl_usd': 319679179.0,
                                       'apy_pct': 4.093,
                                       'apy_base_pct': 4.093,
                                       'apy_reward_pct': None,
                                       'apy_mean_30d_pct': 3.973,
                                       'stablecoin': False,
                                       'il_risk': 'no'},
                                      {'project': 'aave-v4',
                                       'symbol': 'USDE',
                                       'pool_meta': 'Core',
                                       'pool_id': 'a911fe13-adbd-5122-9445-9061da4cd5b5',
                                       'tvl_usd': 308383613.0,
                                       'apy_pct': 0.0,
                                       'apy_base_pct': 0.0,
                                       'apy_reward_pct': None,
                                       'apy_mean_30d_pct': 0.0,
                                       'stablecoin': True,
                                       'il_risk': 'no'},
                                      {'project': 'centrifuge-protocol',
                                       'symbol': 'USDC',
                                       'pool_meta': 'Janus Henderson AAA CLO Fund',
                                       'pool_id': '80359eae-ff65-4fa6-842d-c971dc2928de',
                                       'tvl_usd': 265464333.0,
                                       'apy_pct': 6.365,
                                       'apy_base_pct': 6.365,
                                       'apy_reward_pct': None,
                                       'apy_mean_30d_pct': 4.829,
                                       'stablecoin': True,
                                       'il_risk': 'no'},
                                      {'project': 'benqi-staked-avax',
                                       'symbol': 'SAVAX',
                                       'pool_meta': 'Unstaking Cooldown: 15days',
                                       'pool_id': '3790c3e5-8644-4f6b-8feb-12434d8b99f9',
                                       'tvl_usd': 135974584.0,
                                       'apy_pct': 1.486,
                                       'apy_base_pct': 1.486,
                                       'apy_reward_pct': None,
                                       'apy_mean_30d_pct': 4.324,
                                       'stablecoin': False,
                                       'il_risk': 'no'}],
                 'top_stablecoin_pools_by_apy': [{'project': 'opentrade',
                                                  'symbol': 'USDC',
                                                  'pool_meta': 'XDFIS',
                                                  'pool_id': 'ce5ed5c2-635b-5bf2-9385-9e2a8fb2e11a',
                                                  'tvl_usd': 36708599.0,
                                                  'apy_pct': 10.7,
                                                  'apy_base_pct': 10.7,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 9.984,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'opentrade',
                                                  'symbol': 'USDC',
                                                  'pool_meta': 'XUPL',
                                                  'pool_id': '6b14d50c-890d-502d-a8cb-e8e9ed3be701',
                                                  'tvl_usd': 10996610.0,
                                                  'apy_pct': 9.501,
                                                  'apy_base_pct': 9.501,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 9.5,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'opentrade',
                                                  'symbol': 'USDC',
                                                  'pool_meta': 'xTradeflowCEMP90-USDCAva-1',
                                                  'pool_id': '6bdcc5a8-e335-50bb-99b8-065f3bfceb20',
                                                  'tvl_usd': 11485872.0,
                                                  'apy_pct': 7.9,
                                                  'apy_base_pct': 7.9,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 7.9,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'}],
                 'tvl_weighted_stablecoin_apy_pct': 6.622,
                 'best_stablecoin_pool': {'project': 'opentrade',
                                          'symbol': 'USDC',
                                          'pool_meta': 'XDFIS',
                                          'pool_id': 'ce5ed5c2-635b-5bf2-9385-9e2a8fb2e11a',
                                          'tvl_usd': 36708599.0,
                                          'apy_pct': 10.7,
                                          'apy_base_pct': 10.7,
                                          'apy_reward_pct': None,
                                          'apy_mean_30d_pct': 9.984,
                                          'stablecoin': True,
                                          'il_risk': 'no'},
                 'projects': [{'project': 'aave-v4',
                               'pools_above_min_tvl': 6,
                               'tvl_usd': 376293875.0,
                               'best_stable_apy_pct': 5.482},
                              {'project': 'blackrock-buidl',
                               'pools_above_min_tvl': 1,
                               'tvl_usd': 319679179.0,
                               'best_stable_apy_pct': None},
                              {'project': 'centrifuge-protocol',
                               'pools_above_min_tvl': 1,
                               'tvl_usd': 265464333.0,
                               'best_stable_apy_pct': 6.365}]},
 'summary': 'Avalanche stablecoin supply $1.04B (-2.88% 1d, +0.08% 7d, +9.66% 30d; 7d net flow $879.8k); USDC '
            'dominance 21.53%, USDT dominance 23.29%. Featured: USDC $224.1M, USDT $242.4M, DAI $7.8M, AUSD $2.2M, '
            'USDE $328.8M, AVUSD $88.0M, USP $65.4M, GHO $20.1M, USDS $14.2M, EURC $2.1M. 48 Avalanche pools with TVL '
            '>= $1M; TVL-weighted stablecoin APY 6.622%; best stablecoin pool opentrade USDC at 10.7% APY ($36.7M).'}

_AVAX_BR_EXAMPLE: dict = {'as_of': '2026-12-24T07:50:30+00:00',
 'chain': 'Avalanche',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'neutral',
                   'stablecoin_supply_usd': 1040932941.99,
                   'stablecoin_change_1d_pct': -2.88,
                   'stablecoin_change_7d_pct': 0.08,
                   'stablecoin_change_30d_pct': 9.66,
                   'net_flow_7d_usd': 879826.58,
                   'protocol_tvl_weighted_change_7d_pct': 4.4,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'avax_chain': {'avax_tvl_usd': 419552542.02,
                'global_tvl_rank': 14,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60068182048.92,
                'share_of_all_defi_tvl_pct': 0.698,
                'chains_ranked_above': [{'chain': 'Anubis', 'tvl_usd': 456229936.19},
                                        {'chain': 'Bitcoin', 'tvl_usd': 431664576.6}],
                'chains_ranked_below': [{'chain': 'Stable', 'tvl_usd': 401440436.91},
                                        {'chain': 'OP Mainnet', 'tvl_usd': 383801145.74}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32879582584.69},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4089568458.38},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4061670716.12},
                                {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985630597.88},
                                {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3640509081.22}]},
 'top_protocols': {'leader': 'Grove Finance',
                   'leader_share_pct': 25.64,
                   'top3_share_pct': 56.97,
                   'hhi': 1352.7,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'Grove Finance',
                             'category': 'Onchain Capital Allocator',
                             'avax_tvl_usd': 265520250.0,
                             'share_of_avax_defi_pct': 25.64,
                             'tvl_change_1d_pct': 0.94,
                             'tvl_change_7d_pct': 3.37},
                            {'protocol': 'Aave V3',
                             'category': 'Lending',
                             'avax_tvl_usd': 188732784.33,
                             'share_of_avax_defi_pct': 18.23,
                             'tvl_change_1d_pct': 1.6,
                             'tvl_change_7d_pct': 6.48},
                            {'protocol': 'Benqi Staked Avax',
                             'category': 'Liquid Staking',
                             'avax_tvl_usd': 135724190.79,
                             'share_of_avax_defi_pct': 13.11,
                             'tvl_change_1d_pct': 2.78,
                             'tvl_change_7d_pct': 0.9},
                            {'protocol': 'Avant avUSD',
                             'category': 'Basis Trading',
                             'avax_tvl_usd': 88723720.25,
                             'share_of_avax_defi_pct': 8.57,
                             'tvl_change_1d_pct': -0.1,
                             'tvl_change_7d_pct': 2.65},
                            {'protocol': 'Benqi Lending',
                             'category': 'Lending',
                             'avax_tvl_usd': 69531855.41,
                             'share_of_avax_defi_pct': 6.71,
                             'tvl_change_1d_pct': 2.64,
                             'tvl_change_7d_pct': 0.79}]},
 'stablecoins': {'total_avax_stablecoin_supply_usd': 1040932941.99,
                 'total_change_1d_pct': -2.88,
                 'total_change_7d_pct': 0.08,
                 'total_change_30d_pct': 9.66,
                 'net_flow_7d_usd': 879826.58,
                 'usdc_dominance_pct': 21.53,
                 'usdt_dominance_pct': 23.29,
                 'featured': {'USDC': 224123076.51,
                              'USDT': 242447127.08,
                              'DAI': 7776528.44,
                              'AUSD': 2187165.74,
                              'USDE': 328760176.84,
                              'AVUSD': 87965792.71,
                              'USP': 65437888.76,
                              'GHO': 20057776.37,
                              'EURC': 2115459.84}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 6.622,
                'best_stablecoin_pool': {'project': 'opentrade',
                                         'symbol': 'USDC',
                                         'pool_meta': 'XDFIS',
                                         'pool_id': 'ce5ed5c2-635b-5bf2-9385-9e2a8fb2e11a',
                                         'tvl_usd': 36708599.0,
                                         'apy_pct': 10.7,
                                         'apy_base_pct': 10.7,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 9.984,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'opentrade',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'XDFIS',
                                                 'pool_id': 'ce5ed5c2-635b-5bf2-9385-9e2a8fb2e11a',
                                                 'tvl_usd': 36708599.0,
                                                 'apy_pct': 10.7,
                                                 'apy_base_pct': 10.7,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 9.984,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'opentrade',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'XUPL',
                                                 'pool_id': '6b14d50c-890d-502d-a8cb-e8e9ed3be701',
                                                 'tvl_usd': 10996610.0,
                                                 'apy_pct': 9.501,
                                                 'apy_base_pct': 9.501,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 9.5,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'blackrock-buidl',
                                      'symbol': 'BUIDL',
                                      'pool_meta': None,
                                      'pool_id': '0906793c-ec02-4c77-9e0e-eee007269d2f',
                                      'tvl_usd': 319679179.0,
                                      'apy_pct': 4.093,
                                      'apy_base_pct': 4.093,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 3.973,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'aave-v4',
                                      'symbol': 'USDE',
                                      'pool_meta': 'Core',
                                      'pool_id': 'a911fe13-adbd-5122-9445-9061da4cd5b5',
                                      'tvl_usd': 308383613.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': True,
                                      'il_risk': 'no'}]},
 'agent_brief': 'Avalanche holds $419.6M TVL, #14 among 426 chains (0.698% of all DeFi TVL). Avalanche stablecoin '
                'supply is $1.04B (-2.88% 1d, +0.08% 7d), signalling neutral; USDC dominance 21.53%, USDT dominance '
                '23.29%. Grove Finance leads Avalanche DeFi with 25.64% share (top-3 56.97%, HHI 1352.7, '
                'unconcentrated). TVL-weighted Avalanche stablecoin APY is 6.622%, with opentrade USDC best at 10.7% '
                '($36.7M TVL). Informational only; not financial advice.'}

AVAX_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/avalanche-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Avalanche ecosystem size and structure: live Avalanche chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Avalanche DeFi protocols by Avalanche TVL (Aave V3, Aave V4, "
            "Benqi, Grove Finance, Avant and others) with category, 1d/7d growth and share; protocol concentration "
            "(HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, with "
            "stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _AVAX_NO_PARAMS,
        "output_example": _AVAX_TVL_EXAMPLE,
        "tags": ["avalanche", "avax", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/avalanche-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Avalanche stablecoin flows and yields: live Avalanche stablecoin supply breakdown (USDe, "
            "USDT, USDC, avUSD, USP, DAI, AUSD, GHO, EURC and others) with total supply, 1d/7d/30d change, 1d/7d/30d net "
            "flows and USDC/USDT dominance; top Avalanche DeFi yield pools (Aave, Benqi, BlackRock BUIDL, Centrifuge, "
            "Avant, Pharaoh and others, TVL >= $1M) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY "
            "and per-project rollups. No query parameters required"
        ),
        "input": {},
        "schema": _AVAX_NO_PARAMS,
        "output_example": _AVAX_YS_EXAMPLE,
        "tags": ["avalanche", "avax", "stablecoins", "yields", "flows"],
    },
    "/v1/avalanche-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need an Avalanche ecosystem call: structured agent brief combining the Avalanche capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT dominance, and top Avalanche yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _AVAX_NO_PARAMS,
        "output_example": _AVAX_BR_EXAMPLE,
        "tags": ["avalanche", "avax", "ecosystem", "brief", "agent"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **AVAX_PRODUCTS}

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




@app.get("/v1/lending-rates-top")
async def v1_lending_rates_top(
    chain: str | None = Query(None, description="Optional chain filter, e.g. Ethereum, Base, Arbitrum, Solana"),
    protocol: str | None = Query(None, description="Optional protocol filter, e.g. aave-v3, morpho-blue, compound-v3"),
    symbol: str | None = Query(None, description="Optional asset symbol filter, e.g. USDC, WETH"),
    min_tvl_usd: float = Query(1_000_000, ge=0, description="Minimum pool size (total supplied USD)"),
    limit: int = Query(25, ge=1, le=100, description="Max rows per ranked list (1-100)"),
) -> JSONResponse:
    return await _guard(lending_rates_top(chain, protocol, symbol, min_tvl_usd, limit))


@app.get("/v1/utilization-spikes")
async def v1_utilization_spikes(
    min_utilization_pct: float = Query(80, ge=0, le=120, description="Minimum utilization % to include"),
    min_tvl_usd: float = Query(500_000, ge=0, description="Minimum pool size (total supplied USD)"),
    limit: int = Query(25, ge=1, le=100, description="Max rows per ranked list (1-100)"),
    chain: str | None = Query(None, description="Optional chain filter"),
    protocol: str | None = Query(None, description="Optional protocol filter"),
) -> JSONResponse:
    return await _guard(utilization_spikes(min_utilization_pct, min_tvl_usd, limit, chain, protocol))


@app.get("/v1/borrow-stress-brief")
async def v1_borrow_stress_brief(
    chain: str | None = Query(None, description="Optional chain filter, e.g. Base"),
    protocol: str | None = Query(None, description="Optional protocol filter, e.g. aave-v3"),
) -> JSONResponse:
    return await _guard(borrow_stress_brief(chain, protocol))


async def _run_avax(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/avalanche-tvl-protocols")
async def v1_avalanche_tvl_protocols() -> JSONResponse:
    return await _run_avax(avalanche_tvl_protocols())


@app.get("/v1/avalanche-yields-stablecoins")
async def v1_avalanche_yields_stablecoins() -> JSONResponse:
    return await _run_avax(avalanche_yields_stablecoins())


@app.get("/v1/avalanche-ecosystem-brief")
async def v1_avalanche_ecosystem_brief() -> JSONResponse:
    return await _run_avax(avalanche_ecosystem_brief())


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
        "avalanche_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in AVAX_PRODUCTS.items()},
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
            "GET /v1/lending-rates-top": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/utilization-spikes": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/borrow-stress-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Avalanche Ecosystem Intel]" for path, p in AVAX_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
