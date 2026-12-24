"""Prediction Market Cross-Venue Odds & Arb Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import cross_venue_arb, event_consensus_brief, high_conviction_movers
from mantleeco import mantle_ecosystem_brief, mantle_tvl_protocols, mantle_yields_stablecoins
from modeeco import mode_ecosystem_brief, mode_tvl_protocols, mode_yields_stablecoins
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
DEFAULT_PUBLIC_BASE_URL = "https://prediction-odds-arb-intel.onrender.com"
PORT = int(os.getenv("PORT", "8414"))

SERVICE_NAME = "Prediction Market Cross-Venue Odds & Arb Intel"
SERVICE_DESCRIPTION = (
    "x402-paid prediction-market intelligence for agents, from Polymarket's public Gamma API and Kalshi's public API: "
    "cross-venue matches between live Polymarket and Kalshi markets with implied-probability spreads (pp / bps), "
    "executable gross arb edge from bids/asks, direction and 24h volume on both sides, plus top unmatched high-volume "
    "markets; high-conviction and moving markets across both venues (top 24h volume, >80% or <20% conviction, biggest "
    "24h probability movers, tightest spreads); and an event consensus brief with volume-weighted cross-venue consensus "
    "probabilities, venue disagreement alerts, venue totals and category breakdowns, and a structured agent brief "
    "(market-wide when no topic or query is given). No query parameters required. Pay per call in USDC on Base."
)

_ARB_SCHEMA = {
    "min_spread_bps": {"type": "number", "description": "Optional minimum absolute probability spread in bps (100 bps = 1pp)", "default": 0},
    "limit": {"type": "integer", "description": "Max matched pairs (1-100)", "default": 20},
}
_MOVERS_SCHEMA = {
    "venue": {"type": "string", "enum": ["all", "polymarket", "kalshi"], "default": "all"},
    "limit": {"type": "integer", "description": "Max markets per list (1-100)", "default": 25},
}
_BRIEF_SCHEMA = {
    "topic": {"type": "string", "description": "Optional topic: macro, politics, elections, geopolitics, crypto, sports, tech/ai, entertainment, weather"},
    "query": {"type": "string", "description": "Optional keyword(s), e.g. 'fed', 'bitcoin', 'newsom'. Omitted topic and query = market-wide brief"},
}

_PM_EX = {
    "venue": "polymarket", "id": "512345", "title": "Will Gavin Newsom win the 2028 Democratic presidential nomination?",
    "event_title": "Democratic Presidential Nominee 2028", "outcome_label": "Yes", "prob": 0.1405, "bid": 0.14, "ask": 0.141,
    "spread": 0.001, "change_24h": 0.004, "volume_24h": 48210.5, "volume_total": 3910221.2, "liquidity": 210344.1,
    "open_interest": None, "end": "2028-11-07T00:00:00Z", "category": "elections", "sports_type": None,
    "url": "https://polymarket.com/event/democratic-presidential-nominee-2028",
}
_K_EX = {
    "venue": "kalshi", "id": "KXPRESNOMD-28-GNEWS", "title": "Will Gavin Newsom be the Democratic Presidential nominee in 2028?",
    "event_title": "2028 Democratic presidential nominee", "outcome_label": "Gavin Newsom", "prob": 0.125, "bid": 0.12,
    "ask": 0.13, "spread": 0.01, "change_24h": -0.01, "volume_24h": 21044.0, "volume_total": 812345.0, "liquidity": None,
    "open_interest": 402113.2, "end": "2028-11-08T00:00:00Z", "category": "elections", "kalshi_category": "Elections",
    "url": "https://kalshi.com/markets/kxpresnomd",
}
_PAIR_EX = {
    "match_score": 1.113, "category": "elections", "polymarket": _PM_EX, "kalshi": _K_EX,
    "polymarket_prob": 0.1405, "kalshi_prob": 0.125, "spread_pp": 1.55, "spread_bps": 155,
    "gross_arb_edge": 0.01, "gross_arb_edge_bps": 100, "arb_direction": "buy YES on Kalshi, buy NO on Polymarket",
    "volume_24h_combined": 69254.5,
}
_ARB_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "filters": {"min_spread_bps": 0, "limit": 20},
    "coverage": {"polymarket_markets": 1184, "kalshi_markets": 24001, "matches": 405},
    "stats": {"pairs_returned": 20, "pairs_meeting_min_spread": 405, "positive_gross_edge_pairs": 37, "median_spread_bps": 60},
    "pairs": [_PAIR_EX],
    "top_unmatched_high_volume": {"polymarket": [_PM_EX], "kalshi": [_K_EX]},
    "summary": "405 cross-venue market matches between Polymarket and Kalshi; 405 with |spread| >= 0 bps; 37 show a positive gross executable edge before fees.",
}
_MOVERS_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "filters": {"venue": "all", "limit": 25},
    "coverage": {"polymarket_markets": 1184, "kalshi_markets": 24001, "scanned": 25185},
    "by_category": [{"category": "sports", "markets": 15000, "volume_24h": 21003445.0}],
    "top_by_volume_24h": [_PM_EX],
    "high_conviction": [_K_EX],
    "biggest_24h_movers": [_PM_EX],
    "tightest_spread_liquid": [_K_EX],
    "summary": "25185 live markets scanned (all); 25 high-conviction (>80% or <20%) markets ranked.",
}
_BRIEF_EXAMPLE = {
    "as_of": "2026-12-24T03:00:00+00:00",
    "scope": {"topic": None, "query": None, "label": "market-wide (macro, politics, crypto, sports and more)"},
    "venue_totals": {"polymarket": {"markets": 1184, "volume_24h": 41230988.1, "liquidity": 180223344.0},
                     "kalshi": {"markets": 24001, "volume_24h": 38112233.0, "open_interest": 90233112.0}},
    "by_category": {"sports": {"polymarket_markets": 600, "kalshi_markets": 15000, "polymarket_volume_24h": 2.1e7, "kalshi_volume_24h": 2.5e7}},
    "cross_venue_consensus": [{"polymarket_title": _PM_EX["title"], "kalshi_title": _K_EX["title"], "category": "elections",
                               "polymarket_prob": 0.1405, "kalshi_prob": 0.125, "consensus_prob": 0.1358,
                               "disagreement_pp": 1.55, "volume_24h_combined": 69254.5}],
    "venue_disagreement_alerts": [],
    "top_polymarket": [_PM_EX],
    "top_kalshi": [_K_EX],
    "agent_brief": "Prediction-market consensus brief for market-wide ...: 1184 Polymarket and 24001 Kalshi live markets in scope.",
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/cross-venue-arb": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need cross-venue prediction market arbitrage intel: live Polymarket vs Kalshi markets matched by "
            "title/entity/keyword similarity and category, with implied probabilities, spread in percentage points and bps, "
            "executable gross arb edge from bids/asks and direction, bid/ask, 24h volume, liquidity/open interest and links "
            "on both sides, plus top unmatched high-volume markets per venue. Optional min_spread_bps, limit (default 20). "
            "No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _ARB_SCHEMA},
        "output_example": _ARB_EXAMPLE,
        "tags": ["prediction-markets", "polymarket", "kalshi", "arbitrage", "odds", "cross-venue"],
    },
    "/v1/high-conviction-movers": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need high-volume, high-conviction prediction markets across Polymarket and Kalshi: top markets by "
            "24h volume, high-conviction markets (>80% or <20%), biggest 24h probability movers, and tightest-spread liquid "
            "markets, each with probability, bid/ask, spread, 24h change, volume, category, signals and link, plus a category "
            "breakdown. Optional venue (all, polymarket, kalshi), limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _MOVERS_SCHEMA},
        "output_example": _MOVERS_EXAMPLE,
        "tags": ["prediction-markets", "polymarket", "kalshi", "movers", "conviction", "volume"],
    },
    "/v1/event-consensus-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a prediction market consensus brief across Polymarket and Kalshi: volume-weighted cross-venue "
            "consensus probabilities for matched markets, venue disagreement alerts (>= 5pp), venue totals (markets, 24h "
            "volume, liquidity / open interest), category breakdown, top markets per venue and a structured agent brief. "
            "Optional topic (macro, politics, elections, crypto, sports, ...) or query keyword; omitted = market-wide brief. "
            "No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["prediction-markets", "polymarket", "kalshi", "consensus", "brief", "odds"],
    },
}

# --- Milestone #42: Mantle Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped, featured stablecoins as supply USD) so each Bazaar
# extension stays under PayAI's discovery size limit; the live paid responses are unchanged and return full lists.
_MANTLE_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_MANTLE_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T10:00:54+00:00',
 'chain': 'Mantle',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'mantle_chain': {'mantle_tvl_usd': 47972213.15,
                  'global_tvl_rank': 32,
                  'chains_ranked': 426,
                  'all_chains_tvl_usd': 60424160919.22,
                  'share_of_all_defi_tvl_pct': 0.079,
                  'chains_ranked_above': [{'chain': 'dYdX', 'tvl_usd': 55015798.2},
                                          {'chain': 'PulseChain', 'tvl_usd': 52068673.68}],
                  'chains_ranked_below': [{'chain': 'Rootstock', 'tvl_usd': 41493741.41},
                                          {'chain': 'Stacks', 'tvl_usd': 40037415.51}],
                  'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33116479063.91},
                                  {'rank': 2, 'chain': 'Base', 'tvl_usd': 4103053730.37},
                                  {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4085038077.77},
                                  {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3994521642.24},
                                  {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3670746480.2}]},
 'mantle_defi': {'mantle_defi_protocols_count': 95,
                 'sum_mantle_defi_protocol_tvl_usd': 198673910.27,
                 'top_protocols': [{'rank': 1,
                                    'protocol': 'CIAN Yield Layer',
                                    'slug': 'cian-yield-layer',
                                    'category': 'Yield Aggregator',
                                    'parent_protocol': 'parent#cian-protocol',
                                    'mantle_tvl_usd': 149302937.77,
                                    'share_of_mantle_defi_pct': 75.15,
                                    'tvl_change_1d_pct': 1.47,
                                    'tvl_change_7d_pct': 5.7,
                                    'overlaps_underlying': False},
                                   {'rank': 2,
                                    'protocol': 'Aave V3',
                                    'slug': 'aave-v3',
                                    'category': 'Lending',
                                    'parent_protocol': 'parent#aave',
                                    'mantle_tvl_usd': 16235816.64,
                                    'share_of_mantle_defi_pct': 8.17,
                                    'tvl_change_1d_pct': 1.44,
                                    'tvl_change_7d_pct': 6.63,
                                    'overlaps_underlying': False},
                                   {'rank': 3,
                                    'protocol': 'Agni Finance',
                                    'slug': 'agni-finance',
                                    'category': 'Dexs',
                                    'parent_protocol': None,
                                    'mantle_tvl_usd': 12816510.94,
                                    'share_of_mantle_defi_pct': 6.45,
                                    'tvl_change_1d_pct': 0.64,
                                    'tvl_change_7d_pct': 2.45,
                                    'overlaps_underlying': False},
                                   {'rank': 4,
                                    'protocol': 'Merchant Moe Liquidity Book',
                                    'slug': 'merchant-moe-liquidity-book',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#merchant-moe',
                                    'mantle_tvl_usd': 8012844.17,
                                    'share_of_mantle_defi_pct': 4.03,
                                    'tvl_change_1d_pct': 1.41,
                                    'tvl_change_7d_pct': 3.35,
                                    'overlaps_underlying': False},
                                   {'rank': 5,
                                    'protocol': 'Fluxion Network',
                                    'slug': 'fluxion-network',
                                    'category': 'Dexs',
                                    'parent_protocol': None,
                                    'mantle_tvl_usd': 5721571.92,
                                    'share_of_mantle_defi_pct': 2.88,
                                    'tvl_change_1d_pct': 1.1,
                                    'tvl_change_7d_pct': -11.56,
                                    'overlaps_underlying': False},
                                   {'rank': 6,
                                    'protocol': 'INIT Capital',
                                    'slug': 'init-capital',
                                    'category': 'Lending',
                                    'parent_protocol': None,
                                    'mantle_tvl_usd': 1495299.62,
                                    'share_of_mantle_defi_pct': 0.75,
                                    'tvl_change_1d_pct': 0.62,
                                    'tvl_change_7d_pct': 2.09,
                                    'overlaps_underlying': False},
                                   {'rank': 7,
                                    'protocol': 'Apex Omni',
                                    'slug': 'apex-omni',
                                    'category': 'Derivatives',
                                    'parent_protocol': 'parent#apex-protocol',
                                    'mantle_tvl_usd': 1152002.69,
                                    'share_of_mantle_defi_pct': 0.58,
                                    'tvl_change_1d_pct': 0.26,
                                    'tvl_change_7d_pct': -1.7,
                                    'overlaps_underlying': False},
                                   {'rank': 8,
                                    'protocol': 'Stargate V2',
                                    'slug': 'stargate-v2',
                                    'category': 'Cross Chain Bridge',
                                    'parent_protocol': 'parent#stargate-finance',
                                    'mantle_tvl_usd': 963747.74,
                                    'share_of_mantle_defi_pct': 0.49,
                                    'tvl_change_1d_pct': 0.19,
                                    'tvl_change_7d_pct': 4.5,
                                    'overlaps_underlying': False}],
                 'concentration': {'hhi': 5781.9,
                                   'hhi_label': 'highly_concentrated',
                                   'top3_share_pct': 89.77,
                                   'leader': 'CIAN Yield Layer',
                                   'leader_share_pct': 75.15,
                                   'basis': 'share of summed Mantle TVL across DeFi protocols (excludes CEX/Bridge '
                                            'categories)'},
                 'tvl_weighted_change_1d_pct': 1.38,
                 'tvl_weighted_change_7d_pct': 4.88,
                 'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                'momentum proxy.',
                 'category_breakdown': [{'category': 'Yield Aggregator',
                                         'mantle_tvl_usd': 149352070.76,
                                         'share_pct': 75.17},
                                        {'category': 'Dexs', 'mantle_tvl_usd': 27078151.38, 'share_pct': 13.63},
                                        {'category': 'Lending', 'mantle_tvl_usd': 18000250.82, 'share_pct': 9.06},
                                        {'category': 'Cross Chain Bridge',
                                         'mantle_tvl_usd': 1403686.95,
                                         'share_pct': 0.71},
                                        {'category': 'Derivatives', 'mantle_tvl_usd': 1199469.35, 'share_pct': 0.6},
                                        {'category': 'RWA', 'mantle_tvl_usd': 947485.74, 'share_pct': 0.48}],
                 'non_defi_context': [{'protocol': 'Bybit', 'category': 'CEX', 'mantle_tvl_usd': 295666196.27},
                                      {'protocol': 'LayerZero V2', 'category': 'Bridge', 'mantle_tvl_usd': 963496.08},
                                      {'protocol': 'Zoomex', 'category': 'CEX', 'mantle_tvl_usd': 746489.83}]},
 'summary': 'Mantle chain TVL is $48.0M, rank #32 of 426 chains (0.079% of all-chain DeFi TVL). Top Mantle DeFi '
            'protocols: CIAN Yield Layer $149.3M, Aave V3 $16.2M, Agni Finance $12.8M. Top-3 share 89.77%, HHI 5781.9 '
            '(highly_concentrated); TVL-weighted protocol change +1.38% 1d / +4.88% 7d.'}

_MANTLE_YS_EXAMPLE: dict = {'as_of': '2026-12-24T10:00:54+00:00',
 'chain': 'Mantle',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'mantle_stablecoins': {'total_mantle_stablecoin_supply_usd': 489885486.77,
                        'total_change_1d_pct': 0.85,
                        'total_change_7d_pct': 1.84,
                        'total_change_30d_pct': -0.56,
                        'net_flow_1d_usd': 4121935.69,
                        'net_flow_7d_usd': 8836932.65,
                        'net_flow_30d_usd': -2771931.34,
                        'usd_pegged_supply_usd': 489885486.77,
                        'stablecoins_tracked': 9,
                        'usde_dominance_pct': 9.11,
                        'usdc_dominance_pct': 3.27,
                        'usdt_dominance_pct': 85.85,
                        'dominance_note': 'Shares of total Mantle stablecoin supply (USD value, incl. non-USD pegs). '
                                          'USDC includes USDC.e (bridged) if listed separately; USDT includes USDT0 if '
                                          "listed separately; USDe dominance is USDe's share of Mantle stablecoin "
                                          'supply.',
                        'featured': {'USDC': 16012169.95, 'USDT': 420566788.94, 'USDE': 44616247.53, 'GRAI': 6392.99},
                        'top_stablecoins': [{'symbol': 'USDT',
                                             'name': 'Tether',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9989,
                                             'supply_usd': 420566788.94,
                                             'share_pct': 85.85,
                                             'change_1d_pct': 0.9,
                                             'change_7d_pct': 0.26,
                                             'change_30d_pct': -0.91},
                                            {'symbol': 'USDe',
                                             'name': 'Ethena USDe',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9997789919999999,
                                             'supply_usd': 44616247.53,
                                             'share_pct': 9.11,
                                             'change_1d_pct': -0.03,
                                             'change_7d_pct': 0.07,
                                             'change_30d_pct': -8.98},
                                            {'symbol': 'USDC',
                                             'name': 'USD Coin',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9998589024,
                                             'supply_usd': 16012169.95,
                                             'share_pct': 3.27,
                                             'change_1d_pct': 2.46,
                                             'change_7d_pct': 92.77,
                                             'change_30d_pct': 51.43}],
                        'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'mantle_yields': {'min_pool_tvl_usd': 1000000.0,
                   'mantle_pools_total': 38,
                   'mantle_pools_above_min_tvl': 4,
                   'mantle_pools_below_min_tvl': 34,
                   'largest_mantle_pools_any_tvl': [{'project': 'aave-v3',
                                                     'symbol': 'SYRUPUSDT',
                                                     'pool_meta': None,
                                                     'pool_id': '4dfb0ee0-6fa3-4b8b-83f7-b92e83f5242f',
                                                     'tvl_usd': 5845229.0,
                                                     'apy_pct': 0.0,
                                                     'apy_base_pct': 0.0,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 0.0,
                                                     'stablecoin': True,
                                                     'il_risk': 'no'},
                                                    {'project': 'aave-v3',
                                                     'symbol': 'FBTC',
                                                     'pool_meta': None,
                                                     'pool_id': '6654267d-19f2-4245-8e18-3670f699e490',
                                                     'tvl_usd': 5069199.0,
                                                     'apy_pct': 0.0,
                                                     'apy_base_pct': 0.0,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 0.0,
                                                     'stablecoin': False,
                                                     'il_risk': 'no'},
                                                    {'project': 'fluxion-network',
                                                     'symbol': 'USDT0-WETH',
                                                     'pool_meta': '0.3%',
                                                     'pool_id': '70f8fccf-080b-5d78-8a67-0e87a0a578a5',
                                                     'tvl_usd': 4077502.0,
                                                     'apy_pct': 6.672,
                                                     'apy_base_pct': 6.672,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 13.498,
                                                     'stablecoin': False,
                                                     'il_risk': 'yes'}],
                   'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= '
                                   '$1M; largest_mantle_pools_any_tvl lists the biggest Mantle pools regardless of '
                                   'size.',
                   'top_pools_by_tvl': [{'project': 'aave-v3',
                                         'symbol': 'SYRUPUSDT',
                                         'pool_meta': None,
                                         'pool_id': '4dfb0ee0-6fa3-4b8b-83f7-b92e83f5242f',
                                         'tvl_usd': 5845229.0,
                                         'apy_pct': 0.0,
                                         'apy_base_pct': 0.0,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 0.0,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                                        {'project': 'aave-v3',
                                         'symbol': 'FBTC',
                                         'pool_meta': None,
                                         'pool_id': '6654267d-19f2-4245-8e18-3670f699e490',
                                         'tvl_usd': 5069199.0,
                                         'apy_pct': 0.0,
                                         'apy_base_pct': 0.0,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 0.0,
                                         'stablecoin': False,
                                         'il_risk': 'no'},
                                        {'project': 'fluxion-network',
                                         'symbol': 'USDT0-WETH',
                                         'pool_meta': '0.3%',
                                         'pool_id': '70f8fccf-080b-5d78-8a67-0e87a0a578a5',
                                         'tvl_usd': 4077502.0,
                                         'apy_pct': 6.672,
                                         'apy_base_pct': 6.672,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 13.498,
                                         'stablecoin': False,
                                         'il_risk': 'yes'}],
                   'top_stablecoin_pools_by_apy': [{'project': 'aave-v3',
                                                    'symbol': 'USDT0',
                                                    'pool_meta': None,
                                                    'pool_id': '47da0cdd-7b1d-4927-9545-20b53b73afa8',
                                                    'tvl_usd': 2661830.0,
                                                    'apy_pct': 4.476,
                                                    'apy_base_pct': 2.173,
                                                    'apy_reward_pct': 2.303,
                                                    'apy_mean_30d_pct': 5.52,
                                                    'stablecoin': True,
                                                    'il_risk': 'no'}],
                   'tvl_weighted_stablecoin_apy_pct': 4.476,
                   'best_stablecoin_pool': {'project': 'aave-v3',
                                            'symbol': 'USDT0',
                                            'pool_meta': None,
                                            'pool_id': '47da0cdd-7b1d-4927-9545-20b53b73afa8',
                                            'tvl_usd': 2661830.0,
                                            'apy_pct': 4.476,
                                            'apy_base_pct': 2.173,
                                            'apy_reward_pct': 2.303,
                                            'apy_mean_30d_pct': 5.52,
                                            'stablecoin': True,
                                            'il_risk': 'no'},
                   'projects': [{'project': 'aave-v3',
                                 'pools_above_min_tvl': 3,
                                 'tvl_usd': 13576258.0,
                                 'best_stable_apy_pct': 4.476},
                                {'project': 'fluxion-network',
                                 'pools_above_min_tvl': 1,
                                 'tvl_usd': 4077502.0,
                                 'best_stable_apy_pct': None}]},
 'summary': 'Mantle stablecoin supply $489.9M (+0.85% 1d, +1.84% 7d, -0.56% 30d; 7d net flow $8.8M); USDe dominance '
            '9.11%, USDC dominance 3.27%, USDT dominance 85.85%. Featured: USDC $16.0M, USDT $420.6M, USDE $44.6M, '
            'GRAI $6.4k. 4 Mantle pools with TVL >= $1M; TVL-weighted stablecoin APY 4.476%; best stablecoin pool '
            'aave-v3 USDT0 at 4.476% APY ($2.7M).'}

_MANTLE_BR_EXAMPLE: dict = {'as_of': '2026-12-24T10:00:54+00:00',
 'chain': 'Mantle',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 489885486.77,
                   'stablecoin_change_1d_pct': 0.85,
                   'stablecoin_change_7d_pct': 1.84,
                   'stablecoin_change_30d_pct': -0.56,
                   'net_flow_7d_usd': 8836932.65,
                   'protocol_tvl_weighted_change_7d_pct': 4.88,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'mantle_chain': {'mantle_tvl_usd': 47972213.15,
                  'global_tvl_rank': 32,
                  'chains_ranked': 426,
                  'all_chains_tvl_usd': 60424160919.22,
                  'share_of_all_defi_tvl_pct': 0.079,
                  'chains_ranked_above': [{'chain': 'dYdX', 'tvl_usd': 55015798.2},
                                          {'chain': 'PulseChain', 'tvl_usd': 52068673.68}],
                  'chains_ranked_below': [{'chain': 'Rootstock', 'tvl_usd': 41493741.41},
                                          {'chain': 'Stacks', 'tvl_usd': 40037415.51}],
                  'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33116479063.91},
                                  {'rank': 2, 'chain': 'Base', 'tvl_usd': 4103053730.37},
                                  {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4085038077.77},
                                  {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3994521642.24},
                                  {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3670746480.2}]},
 'top_protocols': {'leader': 'CIAN Yield Layer',
                   'leader_share_pct': 75.15,
                   'top3_share_pct': 89.77,
                   'hhi': 5781.9,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'CIAN Yield Layer',
                             'category': 'Yield Aggregator',
                             'mantle_tvl_usd': 149302937.77,
                             'share_of_mantle_defi_pct': 75.15,
                             'tvl_change_1d_pct': 1.47,
                             'tvl_change_7d_pct': 5.7},
                            {'protocol': 'Aave V3',
                             'category': 'Lending',
                             'mantle_tvl_usd': 16235816.64,
                             'share_of_mantle_defi_pct': 8.17,
                             'tvl_change_1d_pct': 1.44,
                             'tvl_change_7d_pct': 6.63},
                            {'protocol': 'Agni Finance',
                             'category': 'Dexs',
                             'mantle_tvl_usd': 12816510.94,
                             'share_of_mantle_defi_pct': 6.45,
                             'tvl_change_1d_pct': 0.64,
                             'tvl_change_7d_pct': 2.45},
                            {'protocol': 'Merchant Moe Liquidity Book',
                             'category': 'Dexs',
                             'mantle_tvl_usd': 8012844.17,
                             'share_of_mantle_defi_pct': 4.03,
                             'tvl_change_1d_pct': 1.41,
                             'tvl_change_7d_pct': 3.35}]},
 'stablecoins': {'total_mantle_stablecoin_supply_usd': 489885486.77,
                 'total_change_1d_pct': 0.85,
                 'total_change_7d_pct': 1.84,
                 'total_change_30d_pct': -0.56,
                 'net_flow_7d_usd': 8836932.65,
                 'usde_dominance_pct': 9.11,
                 'usdc_dominance_pct': 3.27,
                 'usdt_dominance_pct': 85.85,
                 'featured': {'USDC': 16012169.95, 'USDT': 420566788.94, 'USDE': 44616247.53, 'GRAI': 6392.99}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 4.476,
                'best_stablecoin_pool': {'project': 'aave-v3',
                                         'symbol': 'USDT0',
                                         'pool_meta': None,
                                         'pool_id': '47da0cdd-7b1d-4927-9545-20b53b73afa8',
                                         'tvl_usd': 2661830.0,
                                         'apy_pct': 4.476,
                                         'apy_base_pct': 2.173,
                                         'apy_reward_pct': 2.303,
                                         'apy_mean_30d_pct': 5.52,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'aave-v3',
                                                 'symbol': 'USDT0',
                                                 'pool_meta': None,
                                                 'pool_id': '47da0cdd-7b1d-4927-9545-20b53b73afa8',
                                                 'tvl_usd': 2661830.0,
                                                 'apy_pct': 4.476,
                                                 'apy_base_pct': 2.173,
                                                 'apy_reward_pct': 2.303,
                                                 'apy_mean_30d_pct': 5.52,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'aave-v3',
                                      'symbol': 'SYRUPUSDT',
                                      'pool_meta': None,
                                      'pool_id': '4dfb0ee0-6fa3-4b8b-83f7-b92e83f5242f',
                                      'tvl_usd': 5845229.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'aave-v3',
                                      'symbol': 'FBTC',
                                      'pool_meta': None,
                                      'pool_id': '6654267d-19f2-4245-8e18-3670f699e490',
                                      'tvl_usd': 5069199.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': False,
                                      'il_risk': 'no'}],
                'largest_mantle_pools_any_tvl': [{'project': 'aave-v3',
                                                  'symbol': 'SYRUPUSDT',
                                                  'pool_meta': None,
                                                  'pool_id': '4dfb0ee0-6fa3-4b8b-83f7-b92e83f5242f',
                                                  'tvl_usd': 5845229.0,
                                                  'apy_pct': 0.0,
                                                  'apy_base_pct': 0.0,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 0.0,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'aave-v3',
                                                  'symbol': 'FBTC',
                                                  'pool_meta': None,
                                                  'pool_id': '6654267d-19f2-4245-8e18-3670f699e490',
                                                  'tvl_usd': 5069199.0,
                                                  'apy_pct': 0.0,
                                                  'apy_base_pct': 0.0,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 0.0,
                                                  'stablecoin': False,
                                                  'il_risk': 'no'},
                                                 {'project': 'fluxion-network',
                                                  'symbol': 'USDT0-WETH',
                                                  'pool_meta': '0.3%',
                                                  'pool_id': '70f8fccf-080b-5d78-8a67-0e87a0a578a5',
                                                  'tvl_usd': 4077502.0,
                                                  'apy_pct': 6.672,
                                                  'apy_base_pct': 6.672,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 13.498,
                                                  'stablecoin': False,
                                                  'il_risk': 'yes'}]},
 'agent_brief': 'Mantle holds $48.0M TVL, #32 among 426 chains (0.079% of all DeFi TVL). Mantle stablecoin supply is '
                '$489.9M (+0.85% 1d, +1.84% 7d), signalling inflows; USDe dominance 9.11%, USDC dominance 3.27%, USDT '
                'dominance 85.85%. CIAN Yield Layer leads Mantle DeFi with 75.15% share (top-3 89.77%, HHI 5781.9, '
                'highly_concentrated). TVL-weighted Mantle stablecoin APY is 4.476%, with aave-v3 USDT0 best at 4.476% '
                '($2.7M TVL). Informational only; not financial advice.'}

MANTLE_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/mantle-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Mantle ecosystem size and structure: live Mantle chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Mantle DeFi protocols by Mantle TVL (CIAN Yield Layer, "
            "Aave V3, Agni Finance, Merchant Moe and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, "
            "with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _MANTLE_NO_PARAMS,
        "output_example": _MANTLE_TVL_EXAMPLE,
        "tags": ["mantle", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/mantle-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Mantle stablecoin flows and yields: live Mantle stablecoin supply breakdown (USDT, "
            "USDe, USDC, AUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDT/USDe/USDC "
            "dominance; top Mantle DeFi yield pools (Aave V3, Fluxion Network and others; "
            "TVL >= $1M plus the largest Mantle pools of any size) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _MANTLE_NO_PARAMS,
        "output_example": _MANTLE_YS_EXAMPLE,
        "tags": ["mantle", "stablecoins", "yields", "apy"],
    },
    "/v1/mantle-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Mantle ecosystem call: structured agent brief combining the Mantle capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDT/USDe/USDC dominance, and top Mantle yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _MANTLE_NO_PARAMS,
        "output_example": _MANTLE_BR_EXAMPLE,
        "tags": ["mantle", "ecosystem", "brief", "capital-flows"],
    },
}


# --- Milestone #57: Mode Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows) to stay well
# under PayAI's 5KB output.example limit; live responses return the full lists.
_MODE_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_MODE_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T13:26:42+00:00',
 'chain': 'Mode',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'mode_chain': {'mode_tvl_usd': 409614.63,
                'global_tvl_rank': 133,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60568321749.44,
                'share_of_all_defi_tvl_pct': 0.001,
                'chains_ranked_above': [{'chain': 'Ergo', 'tvl_usd': 482897.32},
                                        {'chain': 'Starcoin', 'tvl_usd': 452745.02}],
                'chains_ranked_below': [{'chain': 'Terra Classic', 'tvl_usd': 403252.62},
                                        {'chain': 'Inertia', 'tvl_usd': 401871.32}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33179283190.86},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4147166833.84},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108492189.18}],
                'chains_with_positive_tvl': 273,
                'rank_note': None,
                'chain_key_note': 'DefiLlama chain key "Mode"; verified live on DefiLlama /v2/chains, protocols and '
                                  'stablecoins.'},
 'mode_defi': {'mode_defi_protocols_count': 54,
               'mode_protocols_listed_by_defillama': 78,
               'data_note': None,
               'sum_mode_defi_protocol_tvl_usd': 805640.99,
               'top_protocols': [{'rank': 1,
                                  'protocol': 'Renzo',
                                  'slug': 'renzo',
                                  'category': 'Liquid Restaking',
                                  'parent_protocol': None,
                                  'mode_tvl_usd': 346313.44,
                                  'share_of_mode_defi_pct': 42.99,
                                  'tvl_change_1d_pct': 3.6,
                                  'tvl_change_7d_pct': 9.83,
                                  'overlaps_underlying': False},
                                 {'rank': 2,
                                  'protocol': 'Sturdy V2',
                                  'slug': 'sturdy-v2',
                                  'category': 'Lending',
                                  'parent_protocol': 'parent#sturdy',
                                  'mode_tvl_usd': 130771.87,
                                  'share_of_mode_defi_pct': 16.23,
                                  'tvl_change_1d_pct': 2.67,
                                  'tvl_change_7d_pct': 11.17,
                                  'overlaps_underlying': False},
                                 {'rank': 3,
                                  'protocol': 'KIM Exchange V3',
                                  'slug': 'kim-exchange-v3',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#kim-exchange',
                                  'mode_tvl_usd': 85078.64,
                                  'share_of_mode_defi_pct': 10.56,
                                  'tvl_change_1d_pct': 1.98,
                                  'tvl_change_7d_pct': 9.21,
                                  'overlaps_underlying': False},
                                 {'rank': 4,
                                  'protocol': 'KIM Exchange V2',
                                  'slug': 'kim-exchange-v2',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#kim-exchange',
                                  'mode_tvl_usd': 69513.36,
                                  'share_of_mode_defi_pct': 8.63,
                                  'tvl_change_1d_pct': 1.42,
                                  'tvl_change_7d_pct': 5.01,
                                  'overlaps_underlying': False},
                                 {'rank': 5,
                                  'protocol': 'SwapMode V2',
                                  'slug': 'swapmode-v2',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#swapmode',
                                  'mode_tvl_usd': 32168.68,
                                  'share_of_mode_defi_pct': 3.99,
                                  'tvl_change_1d_pct': 1.67,
                                  'tvl_change_7d_pct': 3.46,
                                  'overlaps_underlying': False}],
               'concentration': {'hhi': 2342.1,
                                 'hhi_label': 'moderate',
                                 'top3_share_pct': 69.78,
                                 'leader': 'Renzo',
                                 'leader_share_pct': 42.99,
                                 'basis': 'share of summed Mode TVL across DeFi protocols (excludes CEX/Bridge '
                                          'categories)'},
               'tvl_weighted_change_1d_pct': 2.73,
               'tvl_weighted_change_7d_pct': 8.66,
               'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                              'momentum proxy.',
               'category_breakdown': [{'category': 'Liquid Restaking', 'mode_tvl_usd': 346313.44, 'share_pct': 42.99},
                                      {'category': 'Dexs', 'mode_tvl_usd': 248085.28, 'share_pct': 30.79},
                                      {'category': 'Lending', 'mode_tvl_usd': 134192.76, 'share_pct': 16.66},
                                      {'category': 'Yield', 'mode_tvl_usd': 32286.9, 'share_pct': 4.01},
                                      {'category': 'Leveraged Farming', 'mode_tvl_usd': 19317.69, 'share_pct': 2.4}],
               'non_defi_context': [{'protocol': 'LayerZero V2', 'category': 'Bridge', 'mode_tvl_usd': 16416.01},
                                    {'protocol': 'Gate', 'category': 'CEX', 'mode_tvl_usd': 10252.62},
                                    {'protocol': 'Connext', 'category': 'Bridge', 'mode_tvl_usd': 26.72}]},
 'summary': 'Mode chain TVL is $409.6k, rank #133 of 426 chains (0.001% of all-chain DeFi TVL). Top Mode DeFi '
            'protocols: Renzo $346.3k, Sturdy V2 $130.8k, KIM Exchange V3 $85.1k. Top-3 share 69.78%, HHI 2342.1 '
            '(moderate); TVL-weighted protocol change +2.73% 1d / +8.66% 7d.',
 'example_note': 'Discovery example trimmed: fewer list rows. Live responses include full lists.'}
_MODE_YS_EXAMPLE: dict = {'as_of': '2026-12-24T13:26:42+00:00',
 'chain': 'Mode',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'mode_stablecoins': {'total_mode_stablecoin_supply_usd': 544418.46,
                      'total_change_1d_pct': -0.23,
                      'total_change_7d_pct': -6.2,
                      'total_change_30d_pct': -13.34,
                      'net_flow_1d_usd': -1235.26,
                      'net_flow_7d_usd': -35994.91,
                      'net_flow_30d_usd': -83831.24,
                      'usd_pegged_supply_usd': 544418.46,
                      'stablecoins_tracked': 5,
                      'usde_dominance_pct': 0.18,
                      'usdc_dominance_pct': 66.57,
                      'usdt_dominance_pct': 33.23,
                      'dai_dominance_pct': 0.0,
                      'frax_dominance_pct': 0.0,
                      'dominance_note': 'Shares of total Mode stablecoin supply (USD value, incl. any non-USD pegs). '
                                        'USDC includes USDC.e (bridged) if listed separately; USDT includes USDT0 if '
                                        'listed separately.',
                      'mode_stablecoins_listed_by_defillama': 5,
                      'featured': {'USDC': {'symbol': 'USDC',
                                            'name': 'USD Coin',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9997691759999998,
                                            'supply_usd': 362407.84,
                                            'share_pct': 66.57,
                                            'change_1d_pct': -0.34,
                                            'change_7d_pct': -4.74,
                                            'change_30d_pct': -7.58},
                                   'USDT': {'symbol': 'USDT',
                                            'name': 'Tether',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.99898,
                                            'supply_usd': 180896.66,
                                            'share_pct': 33.23,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': -9.03,
                                            'change_30d_pct': -23.03},
                                   'USDE': {'symbol': 'USDe',
                                            'name': 'Ethena USDe',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9997691759999998,
                                            'supply_usd': 974.54,
                                            'share_pct': 0.18,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': 0.0,
                                            'change_30d_pct': 0.0}},
                      'unpriced_stablecoins': [],
                      'no_price_stablecoins': [{'symbol': 'USDA', 'supply_usd_at_peg': 126.11, 'share_pct': 0.02}],
                      'depegged_stablecoins': [],
                      'priced_stablecoin_supply_usd': 544292.34,
                      'data_quality_note': 'DefiLlama reports Mode circulating supply at peg value. Assets with '
                                           'price_usd null (if any) and deeply depegged assets (price < $0.90) are '
                                           'still counted at peg value in total_mode_stablecoin_supply_usd; '
                                           'priced_stablecoin_supply_usd excludes assets with no price.',
                      'top_stablecoins': [{'symbol': 'USDC',
                                           'name': 'USD Coin',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9997691759999998,
                                           'supply_usd': 362407.84,
                                           'share_pct': 66.57,
                                           'change_1d_pct': -0.34,
                                           'change_7d_pct': -4.74,
                                           'change_30d_pct': -7.58},
                                          {'symbol': 'USDT',
                                           'name': 'Tether',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.99898,
                                           'supply_usd': 180896.66,
                                           'share_pct': 33.23,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': -9.03,
                                           'change_30d_pct': -23.03},
                                          {'symbol': 'USDe',
                                           'name': 'Ethena USDe',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9997691759999998,
                                           'supply_usd': 974.54,
                                           'share_pct': 0.18,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0},
                                          {'symbol': 'USDA',
                                           'name': 'Avalon USDa',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': None,
                                           'supply_usd': 126.11,
                                           'share_pct': 0.02,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0},
                                          {'symbol': 'FRXUSD',
                                           'name': 'Frax USD',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9999437116998189,
                                           'supply_usd': 13.3,
                                           'share_pct': 0.0,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0}],
                      'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'mode_yields': {'min_pool_tvl_usd': 1000000.0,
                 'mode_pools_total': 0,
                 'mode_pools_above_min_tvl': 0,
                 'mode_pools_below_min_tvl': 0,
                 'data_note': "DefiLlama yields currently lists no Mode pools (chain 'Mode' is absent from /pools, "
                              'which covers 102 chains), so pool rankings and the TVL-weighted stablecoin APY are '
                              'empty.',
                 'below_min_tvl_note': None,
                 'largest_mode_pools_any_tvl': [],
                 'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= $1M; '
                                 'largest_mode_pools_any_tvl lists the biggest Mode pools regardless of size.',
                 'top_pools_by_tvl': [],
                 'top_stablecoin_pools_by_apy': [],
                 'tvl_weighted_stablecoin_apy_pct': None,
                 'best_stablecoin_pool': None,
                 'projects': []},
 'summary': 'Mode stablecoin supply $544.4k (-0.23% 1d, -6.20% 7d, -13.34% 30d; 7d net flow $-36.0k); USDC dominance '
            '66.57%, USDT dominance 33.23%, DAI dominance 0.0%, FRAX dominance 0.0%. Featured: USDC $362.4k, USDT '
            "$180.9k, USDE $974.54. DefiLlama yields currently lists no Mode pools (chain 'Mode' is absent from "
            '/pools, which covers 102 chains), so pool rankings and the TVL-weighted stablecoin APY are empty.',
 'example_note': 'Discovery example trimmed: fewer list rows. Live responses include full lists.'}
_MODE_BR_EXAMPLE: dict = {'as_of': '2026-12-24T13:26:42+00:00',
 'chain': 'Mode',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'outflows',
                   'stablecoin_supply_usd': 544418.46,
                   'stablecoin_change_1d_pct': -0.23,
                   'stablecoin_change_7d_pct': -6.2,
                   'stablecoin_change_30d_pct': -13.34,
                   'net_flow_7d_usd': -35994.91,
                   'protocol_tvl_weighted_change_7d_pct': 8.66,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'mode_chain': {'mode_tvl_usd': 409614.63,
                'global_tvl_rank': 133,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60568321749.44,
                'share_of_all_defi_tvl_pct': 0.001,
                'chains_ranked_above': [{'chain': 'Ergo', 'tvl_usd': 482897.32},
                                        {'chain': 'Starcoin', 'tvl_usd': 452745.02}],
                'chains_ranked_below': [{'chain': 'Terra Classic', 'tvl_usd': 403252.62},
                                        {'chain': 'Inertia', 'tvl_usd': 401871.32}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33179283190.86},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4147166833.84},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108492189.18}],
                'chains_with_positive_tvl': 273,
                'rank_note': None,
                'chain_key_note': 'DefiLlama chain key "Mode"; verified live on DefiLlama /v2/chains, protocols and '
                                  'stablecoins.'},
 'top_protocols': {'leader': 'Renzo',
                   'leader_share_pct': 42.99,
                   'top3_share_pct': 69.78,
                   'hhi': 2342.1,
                   'hhi_label': 'moderate',
                   'top5': [{'protocol': 'Renzo',
                             'category': 'Liquid Restaking',
                             'mode_tvl_usd': 346313.44,
                             'share_of_mode_defi_pct': 42.99,
                             'tvl_change_1d_pct': 3.6,
                             'tvl_change_7d_pct': 9.83},
                            {'protocol': 'Sturdy V2',
                             'category': 'Lending',
                             'mode_tvl_usd': 130771.87,
                             'share_of_mode_defi_pct': 16.23,
                             'tvl_change_1d_pct': 2.67,
                             'tvl_change_7d_pct': 11.17},
                            {'protocol': 'KIM Exchange V3',
                             'category': 'Dexs',
                             'mode_tvl_usd': 85078.64,
                             'share_of_mode_defi_pct': 10.56,
                             'tvl_change_1d_pct': 1.98,
                             'tvl_change_7d_pct': 9.21},
                            {'protocol': 'KIM Exchange V2',
                             'category': 'Dexs',
                             'mode_tvl_usd': 69513.36,
                             'share_of_mode_defi_pct': 8.63,
                             'tvl_change_1d_pct': 1.42,
                             'tvl_change_7d_pct': 5.01},
                            {'protocol': 'SwapMode V2',
                             'category': 'Dexs',
                             'mode_tvl_usd': 32168.68,
                             'share_of_mode_defi_pct': 3.99,
                             'tvl_change_1d_pct': 1.67,
                             'tvl_change_7d_pct': 3.46}]},
 'stablecoins': {'total_mode_stablecoin_supply_usd': 544418.46,
                 'total_change_1d_pct': -0.23,
                 'total_change_7d_pct': -6.2,
                 'total_change_30d_pct': -13.34,
                 'net_flow_7d_usd': -35994.91,
                 'usdc_dominance_pct': 66.57,
                 'usdt_dominance_pct': 33.23,
                 'dai_dominance_pct': 0.0,
                 'frax_dominance_pct': 0.0,
                 'featured': {'USDC': 362407.84, 'USDT': 180896.66, 'USDE': 974.54},
                 'unpriced_stablecoins': []},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [],
                'largest_mode_pools_any_tvl': []},
 'agent_brief': 'Mode holds $409.6k TVL, #133 among 426 chains (0.001% of all DeFi TVL). Mode stablecoin supply is '
                '$544.4k (-0.23% 1d, -6.20% 7d), signalling outflows; USDC dominance 66.57%, USDT dominance 33.23%, '
                'DAI dominance 0.0%, FRAX dominance 0.0%. Renzo leads Mode DeFi with 42.99% share (top-3 69.78%, HHI '
                "2342.1, moderate). DefiLlama yields currently lists no Mode pools (chain 'Mode' is absent from "
                '/pools, which covers 102 chains), so pool rankings and the TVL-weighted stablecoin APY are empty. '
                'Informational only; not financial advice.',
 'example_note': 'Discovery example trimmed: fewer list rows. Live responses include full lists.'}

MODE_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/mode-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Mode ecosystem size and structure: live Mode chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Mode DeFi protocols by Mode TVL (Renzo, Sturdy V2, "
            "KIM Exchange V3/V2, SwapMode V2 and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. DefiLlama chain key 'Mode' verified live. "
            "sources_ok / upstream_errors report upstream status, with stale-cache fallback. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _MODE_NO_PARAMS,
        "output_example": _MODE_TVL_EXAMPLE,
        "tags": ["mode", "mode-network", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/mode-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Mode stablecoin flows and yields: live Mode stablecoin supply breakdown (USDC, USDT, "
            "USDe, USDA, FRXUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and dominance; top "
            "Mode DeFi yield pools (TVL >= $1M plus largest_mode_pools_any_tvl) by TVL and top stablecoin pools by "
            "APY, TVL-weighted stablecoin APY and per-project rollups, with data-quality flags for unpriced or depegged "
            "stablecoins. No query parameters required"
        ),
        "input": {},
        "schema": _MODE_NO_PARAMS,
        "output_example": _MODE_YS_EXAMPLE,
        "tags": ["mode", "mode-network", "stablecoins", "yields", "apy", "usdc"],
    },
    "/v1/mode-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Mode ecosystem call: structured agent brief combining the Mode capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and top Mode yield pools, with a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _MODE_NO_PARAMS,
        "output_example": _MODE_BR_EXAMPLE,
        "tags": ["mode", "mode-network", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **MANTLE_PRODUCTS, **MODE_PRODUCTS}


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




@app.get("/v1/cross-venue-arb")
async def v1_cross_venue_arb(
    min_spread_bps: float = Query(0, ge=0, description="Minimum absolute probability spread in bps"),
    limit: int = Query(20, ge=1, le=100, description="Max matched pairs (1-100)"),
) -> JSONResponse:
    return await _guard(cross_venue_arb(min_spread_bps, limit))


@app.get("/v1/high-conviction-movers")
async def v1_high_conviction_movers(
    venue: str = Query("all", description="all (default), polymarket, kalshi"),
    limit: int = Query(25, ge=1, le=100, description="Max markets per list (1-100)"),
) -> JSONResponse:
    return await _guard(high_conviction_movers(venue, limit))


@app.get("/v1/event-consensus-brief")
async def v1_event_consensus_brief(
    topic: str | None = Query(None, description="Optional topic, e.g. macro, politics, crypto, sports"),
    query: str | None = Query(None, description="Optional keyword(s), e.g. fed, bitcoin"),
) -> JSONResponse:
    return await _guard(event_consensus_brief(topic, query))



async def _run_mantle(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/mantle-tvl-protocols")
async def v1_mantle_tvl_protocols() -> JSONResponse:
    return await _run_mantle(mantle_tvl_protocols())


@app.get("/v1/mantle-yields-stablecoins")
async def v1_mantle_yields_stablecoins() -> JSONResponse:
    return await _run_mantle(mantle_yields_stablecoins())


@app.get("/v1/mantle-ecosystem-brief")
async def v1_mantle_ecosystem_brief() -> JSONResponse:
    return await _run_mantle(mantle_ecosystem_brief())


async def _run_mode(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/mode-tvl-protocols")
async def v1_mode_tvl_protocols() -> JSONResponse:
    return await _run_mode(mode_tvl_protocols())


@app.get("/v1/mode-yields-stablecoins")
async def v1_mode_yields_stablecoins() -> JSONResponse:
    return await _run_mode(mode_yields_stablecoins())


@app.get("/v1/mode-ecosystem-brief")
async def v1_mode_ecosystem_brief() -> JSONResponse:
    return await _run_mode(mode_ecosystem_brief())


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
        "mantle_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in MANTLE_PRODUCTS.items()},
        "mode_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in MODE_PRODUCTS.items()},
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
            "GET /v1/cross-venue-arb": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/high-conviction-movers": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/event-consensus-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Mantle Ecosystem Intel]" for path, p in MANTLE_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Mode Ecosystem Intel]" for path, p in MODE_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
