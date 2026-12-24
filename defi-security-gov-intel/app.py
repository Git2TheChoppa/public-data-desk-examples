"""DeFi Security, Hacks & DAO Governance Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import active_dao_votes, protocol_risk_brief, recent_hacks
from zksynceco import zksync_ecosystem_brief, zksync_tvl_protocols, zksync_yields_stablecoins
from fantomeco import fantom_ecosystem_brief, fantom_tvl_protocols, fantom_yields_stablecoins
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
DEFAULT_PUBLIC_BASE_URL = "https://defi-security-gov-intel.onrender.com"
PORT = int(os.getenv("PORT", "8413"))

SERVICE_NAME = "DeFi Security, Hacks & DAO Governance Intel"
SERVICE_DESCRIPTION = (
    "x402-paid DeFi security and DAO governance intelligence for agents, from DefiLlama's public hacks dataset and "
    "Snapshot's public GraphQL API: recent DeFi hacks and exploits with USD lost, chains, classification/technique, "
    "bridge and returned-funds flags, window totals and breakdowns by technique, classification, chain and target type; "
    "live Snapshot governance proposals across Aave, Arbitrum, Uniswap, Lido, ENS and Optimism with title, space, "
    "start/end times, time remaining, choices, scores, quorum, vote counts, leading choice and links (with recent closed "
    "proposals for context when few are active); and a protocol risk brief combining historical hack exposure with live "
    "governance activity, a transparent heuristic risk score and a structured agent brief (market-wide when no protocol "
    "is given). No query parameters required. Pay per call in USDC on Base."
)

_HACKS_SCHEMA = {
    "days": {"type": "integer", "description": "Lookback window in days (1-3650)", "default": 90},
    "chain": {"type": "string", "description": "Optional chain filter, e.g. Ethereum, Base, Arbitrum, Solana"},
    "technique": {"type": "string", "description": "Optional case-insensitive substring match on technique or classification, e.g. oracle, reentrancy"},
    "limit": {"type": "integer", "description": "Max incidents listed (1-200)", "default": 25},
}
_VOTES_SCHEMA = {
    "space": {"type": "string", "description": "Optional Snapshot space id, e.g. aavedao.eth, ens.eth"},
    "dao": {"type": "string", "description": "Optional DAO name: aave, arbitrum, uniswap, lido, ens, optimism"},
    "state": {"type": "string", "enum": ["active", "pending", "closed", "all"], "default": "active",
              "description": "Proposal state; active (default) also returns recent closed proposals for context when few are active"},
    "limit": {"type": "integer", "description": "Max proposals (1-100)", "default": 25},
}
_BRIEF_SCHEMA = {
    "protocol": {"type": "string", "description": "Optional protocol/DAO/chain, e.g. aave, uniswap, arbitrum, curve. Omitted = market-wide DeFi security & governance brief"},
}

_HACK_EX = {
    "date": "2026-12-22", "name": "SynFutures V3", "amount_lost_usd": 610000.0, "chains": ["Base"],
    "classification": None, "technique": None, "target_type": "DeFi Protocol", "bridge_hack": False,
    "returned_funds_usd": None, "funds_returned": False, "language": None, "defillama_id": "4215", "source": None,
    "description": "SynFutures V3 exploit ...",
}
_HACKS_EXAMPLE = {
    "window": {"days": 90, "from": "2026-09-24T02:30:00+00:00", "to": "2026-12-23T02:30:00+00:00"},
    "filters": {"chain": None, "technique": None, "limit": 25},
    "stats": {"incidents": 142, "total_lost_usd": 6710580545.06, "total_returned_usd": 6362234391.0,
              "incidents_with_unknown_amount": 25, "median_loss_usd": 437000.0,
              "bridge_hacks": {"count": 17, "amount_lost_usd": 46234169.0},
              "last_7_days": {"count": 18, "amount_lost_usd": 32387428.79},
              "largest_incident": {"date": "2026-10-29", "name": "Binance CEX", "amount_lost_usd": 6360000000.0,
                                   "chains": ["Ethereum", "Bitcoin"], "technique": "Key Leaked via Infrastructure"}},
    "breakdown_by_technique": [{"name": "Key Leaked via Infrastructure", "count": 10, "amount_lost_usd": 6390954150.0}],
    "breakdown_by_classification": [{"name": "Access Control", "count": 20, "amount_lost_usd": 120000000.0}],
    "breakdown_by_chain": [{"name": "Ethereum", "count": 41, "amount_lost_usd": 6452678222.99}],
    "breakdown_by_target_type": [{"name": "DeFi Protocol", "count": 110, "amount_lost_usd": 300000000.0}],
    "returned": 25,
    "hacks": [_HACK_EX],
    "summary": "142 hacks/exploits in the last 90 days with $6.71B lost; largest: Binance CEX (2026-10-29, $6.36B); last 7 days: 18 incidents, $32.39M.",
}
_PROP_EX = {
    "dao": "Aave", "space": "aavedao.eth", "space_name": "Aave DAO",
    "id": "0x246c963a8ae8d0a53703e4c8416a700f763c924411e14c2b44d5ff5c54bbe255",
    "title": "[ARFC] Onboard USAT to the Aave App and Update Stable Vault Allocation", "state": "active", "type": "basic",
    "start": "2026-12-23T...", "end": "2026-12-26T...", "time_remaining": "2d 13h", "time_remaining_hours": 61.5,
    "votes": 14, "quorum": 0.0, "quorum_reached": None, "scores_total": 12302.93,
    "results": [{"choice": "For", "score": 482.7, "share_pct": 3.92}, {"choice": "Against", "score": 11820.23, "share_pct": 96.08},
                {"choice": "Abstain", "score": 0.0, "share_pct": 0.0}],
    "leading_choice": "Against",
    "link": "https://snapshot.box/#/s:aavedao.eth/proposal/0x246c963a8ae8d0a53703e4c8416a700f763c924411e14c2b44d5ff5c54bbe255",
}
_VOTES_EXAMPLE = {
    "source": "https://hub.snapshot.org/graphql",
    "filters": {"space": None, "dao": None, "state": "active", "limit": 25},
    "spaces": {"aavedao.eth": {"dao": "Aave", "space_name": "Aave DAO", "followers": 157648, "proposals_total": 1006,
                               "active": 1, "pending": 0, "recent_closed_loaded": 59, "space_found": True}},
    "counts": {"active": 1, "pending": 0, "recent_closed_loaded": 359},
    "returned": 1,
    "proposals": [_PROP_EX],
    "recent_closed_fallback": [{"dao": "Lido", "space": "lido-snapshot.eth", "title": "GOOSE-4: Lido DAO Goals for 2027",
                                "state": "closed", "ended_ago": "2d 10h", "votes": 55, "leading_choice": "For"}],
    "summary": "1 active Snapshot proposal(s) across Aave, Arbitrum, Uniswap, Lido, ENS, Optimism; next to close: ... Showing 9 most recently closed proposal(s) for context.",
}
_BRIEF_EXAMPLE = {
    "protocol": None, "scope": "market_wide", "label": "DeFi market-wide", "matched_dao": None,
    "risk": {"risk_score": 78.0, "level": "high",
             "factors": ["Market-wide: 142 incidents / $6.71B lost in 90d; 435 / $8.96B in 365d",
                         "1 active governance proposal(s) - watch for parameter/risk changes"]},
    "hack_exposure": {"match_rule": "all recorded hacks (market-wide)", "incidents_all_time": 1438,
                      "amount_lost_all_time_usd": 27770445377.11, "incidents_365d": 435, "incidents_90d": 142},
    "market_context": {"defi_incidents_90d": 142, "defi_amount_lost_90d_usd": 6710580545.06},
    "governance": {"active_count": 1, "pending_count": 0, "closed_last_30d": 15, "active_proposals": [_PROP_EX]},
    "agent_brief": "DeFi market-wide risk brief: heuristic risk score 78.0/100 (high). DefiLlama: 1438 matched incident(s) all-time ($27.77B), 435 in 365d, 142 in 90d. Snapshot governance: 1 active, 0 pending, 15 closed in last 30d.",
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/recent-hacks": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need recent DeFi hacks and exploits from DefiLlama: incident list with date, protocol, USD lost, "
            "chains, classification, technique, target type, bridge-hack and returned-funds flags and description; window "
            "totals (incidents, total lost, returned, median loss, bridge hacks, last 7 days, largest incident) and "
            "breakdowns by technique, classification, chain and target type. Optional days (default 90), chain, technique, "
            "limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _HACKS_SCHEMA},
        "output_example": _HACKS_EXAMPLE,
        "tags": ["defi", "security", "hacks", "exploits", "defillama", "risk"],
    },
    "/v1/active-dao-votes": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live DAO governance votes from Snapshot across Aave, Arbitrum, Uniswap, Lido, ENS and "
            "Optimism: active proposals with title, space, start/end timestamps, time remaining, choices with scores and "
            "shares, quorum, voter count, leading choice, body excerpt and link; per-space counts, and recent closed "
            "proposals for context when few are active. Optional space/dao filter, state (active, pending, closed, all), "
            "limit (default 25). No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _VOTES_SCHEMA},
        "output_example": _VOTES_EXAMPLE,
        "tags": ["dao", "governance", "snapshot", "proposals", "votes", "defi"],
    },
    "/v1/protocol-risk-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a protocol risk brief combining DefiLlama historical hack exposure (all-time / 365d / 90d "
            "incidents and losses, last and largest incident, techniques, recent incidents) with live Snapshot governance "
            "(active, pending and recently closed proposals), market-wide context, a transparent heuristic 0-100 risk "
            "score with factors, and a structured agent brief. Optional protocol (e.g. aave, uniswap, arbitrum, curve); "
            "omitted = market-wide DeFi security and governance brief. No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["defi", "security", "risk-brief", "governance", "protocol-risk", "due-diligence"],
    },
}


# --- Milestone #41: zkSync Era Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped, featured stablecoins as supply USD) so each Bazaar
# extension stays under PayAI's discovery size limit; the live paid responses are unchanged and return full lists.
_ZKSYNC_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_ZKSYNC_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T09:52:31+00:00',
 'chain': 'zkSync Era',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'zksync_chain': {'zksync_tvl_usd': 8543126.83,
                  'global_tvl_rank': 69,
                  'chains_ranked': 426,
                  'all_chains_tvl_usd': 60276006613.93,
                  'share_of_all_defi_tvl_pct': 0.014,
                  'chains_ranked_above': [{'chain': 'MegaETH', 'tvl_usd': 8868453.11},
                                          {'chain': 'Soneium', 'tvl_usd': 8721744.4}],
                  'chains_ranked_below': [{'chain': 'Ronin', 'tvl_usd': 7099741.75},
                                          {'chain': 'Flow', 'tvl_usd': 7009036.11}],
                  'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33024809196.02},
                                  {'rank': 2, 'chain': 'Base', 'tvl_usd': 4101416114.11},
                                  {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4082950261.55},
                                  {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3983138030.31},
                                  {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3657517097.63}]},
 'zksync_defi': {'zksync_defi_protocols_count': 100,
                 'sum_zksync_defi_protocol_tvl_usd': 8673416.27,
                 'top_protocols': [{'rank': 1,
                                    'protocol': 'SyncSwap',
                                    'slug': 'syncswap',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#syncswap-protocol',
                                    'zksync_tvl_usd': 4505581.1,
                                    'share_of_zksync_defi_pct': 51.95,
                                    'tvl_change_1d_pct': 0.94,
                                    'tvl_change_7d_pct': 4.91,
                                    'overlaps_underlying': False},
                                   {'rank': 2,
                                    'protocol': 'Koi Finance AMM',
                                    'slug': 'koi-finance-amm',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#koi-finance',
                                    'zksync_tvl_usd': 905383.79,
                                    'share_of_zksync_defi_pct': 10.44,
                                    'tvl_change_1d_pct': 0.9,
                                    'tvl_change_7d_pct': 5.76,
                                    'overlaps_underlying': False},
                                   {'rank': 3,
                                    'protocol': 'SpaceFi zkSync',
                                    'slug': 'spacefi-zksync',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#spacefi',
                                    'zksync_tvl_usd': 641520.79,
                                    'share_of_zksync_defi_pct': 7.4,
                                    'tvl_change_1d_pct': 1.01,
                                    'tvl_change_7d_pct': 4.35,
                                    'overlaps_underlying': False},
                                   {'rank': 4,
                                    'protocol': 'zkSwap V2',
                                    'slug': 'zkswap-v2',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#zkswap-finance',
                                    'zksync_tvl_usd': 348827.09,
                                    'share_of_zksync_defi_pct': 4.02,
                                    'tvl_change_1d_pct': 1.28,
                                    'tvl_change_7d_pct': 7.75,
                                    'overlaps_underlying': False},
                                   {'rank': 5,
                                    'protocol': 'Aave V3',
                                    'slug': 'aave-v3',
                                    'category': 'Lending',
                                    'parent_protocol': 'parent#aave',
                                    'zksync_tvl_usd': 316408.77,
                                    'share_of_zksync_defi_pct': 3.65,
                                    'tvl_change_1d_pct': 1.44,
                                    'tvl_change_7d_pct': 6.63,
                                    'overlaps_underlying': False},
                                   {'rank': 6,
                                    'protocol': 'PancakeSwap AMM V3',
                                    'slug': 'pancakeswap-amm-v3',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#pancakeswap',
                                    'zksync_tvl_usd': 214360.03,
                                    'share_of_zksync_defi_pct': 2.47,
                                    'tvl_change_1d_pct': 16.99,
                                    'tvl_change_7d_pct': 0.31,
                                    'overlaps_underlying': False},
                                   {'rank': 7,
                                    'protocol': 'Uniswap V3',
                                    'slug': 'uniswap-v3',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#uniswap',
                                    'zksync_tvl_usd': 199400.44,
                                    'share_of_zksync_defi_pct': 2.3,
                                    'tvl_change_1d_pct': 0.74,
                                    'tvl_change_7d_pct': 7.17,
                                    'overlaps_underlying': False},
                                   {'rank': 8,
                                    'protocol': 'Venus Core Pool',
                                    'slug': 'venus-core-pool',
                                    'category': 'Lending',
                                    'parent_protocol': 'parent#venus-finance',
                                    'zksync_tvl_usd': 185904.61,
                                    'share_of_zksync_defi_pct': 2.14,
                                    'tvl_change_1d_pct': 8.16,
                                    'tvl_change_7d_pct': 4.01,
                                    'overlaps_underlying': False}],
                 'concentration': {'hhi': 2922.0,
                                   'hhi_label': 'highly_concentrated',
                                   'top3_share_pct': 69.78,
                                   'leader': 'SyncSwap',
                                   'leader_share_pct': 51.95,
                                   'basis': 'share of summed zkSync Era TVL across DeFi protocols (excludes CEX/Bridge '
                                            'categories)'},
                 'tvl_weighted_change_1d_pct': 1.43,
                 'tvl_weighted_change_7d_pct': 4.89,
                 'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                'momentum proxy.',
                 'category_breakdown': [{'category': 'Dexs', 'zksync_tvl_usd': 7472929.23, 'share_pct': 86.16},
                                        {'category': 'Lending', 'zksync_tvl_usd': 770868.95, 'share_pct': 8.89},
                                        {'category': 'Cross Chain Bridge',
                                         'zksync_tvl_usd': 110845.04,
                                         'share_pct': 1.28},
                                        {'category': 'Derivatives', 'zksync_tvl_usd': 77380.14, 'share_pct': 0.89},
                                        {'category': 'Options', 'zksync_tvl_usd': 71277.57, 'share_pct': 0.82},
                                        {'category': 'RWA', 'zksync_tvl_usd': 58863.16, 'share_pct': 0.68}],
                 'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'zksync_tvl_usd': 14410646.21},
                                      {'protocol': 'Bybit', 'category': 'CEX', 'zksync_tvl_usd': 4991816.63},
                                      {'protocol': 'LayerZero V2',
                                       'category': 'Bridge',
                                       'zksync_tvl_usd': 1690966.42}]},
 'summary': 'zkSync Era chain TVL is $8.5M, rank #69 of 426 chains (0.014% of all-chain DeFi TVL). Top zkSync Era DeFi '
            'protocols: SyncSwap $4.5M, Koi Finance AMM $905.4k, SpaceFi zkSync $641.5k. Top-3 share 69.78%, HHI '
            '2922.0 (highly_concentrated); TVL-weighted protocol change +1.43% 1d / +4.89% 7d.'}
_ZKSYNC_YS_EXAMPLE: dict = {'as_of': '2026-12-24T09:52:31+00:00',
 'chain': 'zkSync Era',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'zksync_stablecoins': {'total_zksync_stablecoin_supply_usd': 32463410.82,
                        'total_change_1d_pct': 0.08,
                        'total_change_7d_pct': 0.06,
                        'total_change_30d_pct': -6.43,
                        'net_flow_1d_usd': 25504.24,
                        'net_flow_7d_usd': 17947.97,
                        'net_flow_30d_usd': -2230920.71,
                        'usd_pegged_supply_usd': 32131895.3,
                        'stablecoins_tracked': 15,
                        'zkusd_dominance_pct': 3.63,
                        'usdc_dominance_pct': 88.32,
                        'usdt_dominance_pct': 6.0,
                        'dominance_note': 'Shares of total zkSync Era stablecoin supply (USD value, incl. non-USD '
                                          'pegs). USDC includes USDC.e (bridged) if listed separately; USDT includes '
                                          'USDT0 if listed separately. zkUSD is zkSync-native zkUSD.',
                        'featured': {'USDC': 28672449.25,
                                     'USDT': 1949291.9,
                                     'ZKUSD': 1179099.48,
                                     'DAI': 85442.88,
                                     'USDE': 2568.43,
                                     'FRXUSD': 0.04,
                                     'GRAI': 18827.47},
                        'top_stablecoins': [{'symbol': 'USDC',
                                             'name': 'USD Coin',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9998589024,
                                             'supply_usd': 28672449.25,
                                             'share_pct': 88.32,
                                             'change_1d_pct': 0.11,
                                             'change_7d_pct': 0.15,
                                             'change_30d_pct': -6.71},
                                            {'symbol': 'USDT',
                                             'name': 'Tether',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9989,
                                             'supply_usd': 1949291.9,
                                             'share_pct': 6.0,
                                             'change_1d_pct': -0.35,
                                             'change_7d_pct': -1.08,
                                             'change_30d_pct': -6.47},
                                            {'symbol': 'zkUSD',
                                             'name': 'zkUSD Dollar',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': None,
                                             'supply_usd': 1179099.48,
                                             'share_pct': 3.63,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': 0.0},
                                            {'symbol': 'FPI',
                                             'name': 'Frax Price Index',
                                             'peg_type': 'peggedVAR',
                                             'price_usd': 1.1515476833507083,
                                             'supply_usd': 331515.52,
                                             'share_pct': 1.02,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': 0.0},
                                            {'symbol': 'BUSD',
                                             'name': 'Binance Peg BUSD',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 1.0010024609503387,
                                             'supply_usd': 138930.33,
                                             'share_pct': 0.43,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': -14.28}],
                        'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'zksync_yields': {'min_pool_tvl_usd': 1000000.0,
                   'zksync_pools_total': 8,
                   'zksync_pools_above_min_tvl': 0,
                   'zksync_pools_below_min_tvl': 8,
                   'largest_zksync_pools_any_tvl': [{'project': 'zkswap-v2',
                                                     'symbol': 'LONG-WETH',
                                                     'pool_meta': None,
                                                     'pool_id': '472dd466-6dd3-425d-aa76-5ccc7c59faa5',
                                                     'tvl_usd': 141747.0,
                                                     'apy_pct': 0.0,
                                                     'apy_base_pct': 0.0,
                                                     'apy_reward_pct': 0.0,
                                                     'apy_mean_30d_pct': 0.011,
                                                     'stablecoin': False,
                                                     'il_risk': 'yes'},
                                                    {'project': 'zkswap-v2',
                                                     'symbol': 'USDC.E-WETH',
                                                     'pool_meta': None,
                                                     'pool_id': '275cc0a1-571b-41f2-a467-ec69efbf4e47',
                                                     'tvl_usd': 95967.0,
                                                     'apy_pct': 2.677,
                                                     'apy_base_pct': 2.677,
                                                     'apy_reward_pct': 0.0,
                                                     'apy_mean_30d_pct': 4.048,
                                                     'stablecoin': False,
                                                     'il_risk': 'yes'},
                                                    {'project': 'symbiosis',
                                                     'symbol': 'USDC.E',
                                                     'pool_meta': None,
                                                     'pool_id': '55cef2b5-318a-4cd2-be72-17e31311c32d',
                                                     'tvl_usd': 93405.0,
                                                     'apy_pct': 0.931,
                                                     'apy_base_pct': 0.931,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 0.628,
                                                     'stablecoin': True,
                                                     'il_risk': 'no'},
                                                    {'project': 'zkswap-v2',
                                                     'symbol': 'ZK-WETH',
                                                     'pool_meta': None,
                                                     'pool_id': '91a79cd0-dc28-4e5a-8de3-12053f80a5b7',
                                                     'tvl_usd': 40199.0,
                                                     'apy_pct': 13.3,
                                                     'apy_base_pct': 13.3,
                                                     'apy_reward_pct': 0.0,
                                                     'apy_mean_30d_pct': 11.974,
                                                     'stablecoin': False,
                                                     'il_risk': 'yes'},
                                                    {'project': 'zkswap-v2',
                                                     'symbol': 'ZF-WETH',
                                                     'pool_meta': None,
                                                     'pool_id': '21d42ad5-f34b-4fe6-b03d-778fcce1c549',
                                                     'tvl_usd': 30544.0,
                                                     'apy_pct': 0.004,
                                                     'apy_base_pct': 0.004,
                                                     'apy_reward_pct': 0.0,
                                                     'apy_mean_30d_pct': 0.005,
                                                     'stablecoin': False,
                                                     'il_risk': 'yes'}],
                   'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= '
                                   '$1M; largest_zksync_pools_any_tvl lists the biggest zkSync Era pools regardless of '
                                   'size.',
                   'top_pools_by_tvl': [],
                   'top_stablecoin_pools_by_apy': [],
                   'tvl_weighted_stablecoin_apy_pct': None,
                   'best_stablecoin_pool': None,
                   'projects': []},
 'summary': 'zkSync Era stablecoin supply $32.5M (+0.08% 1d, +0.06% 7d, -6.43% 30d; 7d net flow $17.9k); zkUSD '
            'dominance 3.63%, USDC dominance 88.32%, USDT dominance 6.0%. Featured: USDC $28.7M, USDT $1.9M, ZKUSD '
            '$1.2M, DAI $85.4k, USDE $2.6k, FRXUSD $0.04, GRAI $18.8k. 0 zkSync Era pools with TVL >= $1M; '
            'TVL-weighted stablecoin APY n/a.'}
_ZKSYNC_BR_EXAMPLE: dict = {'as_of': '2026-12-24T09:52:31+00:00',
 'chain': 'zkSync Era',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'neutral',
                   'stablecoin_supply_usd': 32463410.82,
                   'stablecoin_change_1d_pct': 0.08,
                   'stablecoin_change_7d_pct': 0.06,
                   'stablecoin_change_30d_pct': -6.43,
                   'net_flow_7d_usd': 17947.97,
                   'protocol_tvl_weighted_change_7d_pct': 4.89,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'zksync_chain': {'zksync_tvl_usd': 8543126.83,
                  'global_tvl_rank': 69,
                  'chains_ranked': 426,
                  'all_chains_tvl_usd': 60276006613.93,
                  'share_of_all_defi_tvl_pct': 0.014,
                  'chains_ranked_above': [{'chain': 'MegaETH', 'tvl_usd': 8868453.11},
                                          {'chain': 'Soneium', 'tvl_usd': 8721744.4}],
                  'chains_ranked_below': [{'chain': 'Ronin', 'tvl_usd': 7099741.75},
                                          {'chain': 'Flow', 'tvl_usd': 7009036.11}],
                  'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33024809196.02},
                                  {'rank': 2, 'chain': 'Base', 'tvl_usd': 4101416114.11},
                                  {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4082950261.55},
                                  {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3983138030.31},
                                  {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3657517097.63}]},
 'top_protocols': {'leader': 'SyncSwap',
                   'leader_share_pct': 51.95,
                   'top3_share_pct': 69.78,
                   'hhi': 2922.0,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'SyncSwap',
                             'category': 'Dexs',
                             'zksync_tvl_usd': 4505581.1,
                             'share_of_zksync_defi_pct': 51.95,
                             'tvl_change_1d_pct': 0.94,
                             'tvl_change_7d_pct': 4.91},
                            {'protocol': 'Koi Finance AMM',
                             'category': 'Dexs',
                             'zksync_tvl_usd': 905383.79,
                             'share_of_zksync_defi_pct': 10.44,
                             'tvl_change_1d_pct': 0.9,
                             'tvl_change_7d_pct': 5.76},
                            {'protocol': 'SpaceFi zkSync',
                             'category': 'Dexs',
                             'zksync_tvl_usd': 641520.79,
                             'share_of_zksync_defi_pct': 7.4,
                             'tvl_change_1d_pct': 1.01,
                             'tvl_change_7d_pct': 4.35},
                            {'protocol': 'zkSwap V2',
                             'category': 'Dexs',
                             'zksync_tvl_usd': 348827.09,
                             'share_of_zksync_defi_pct': 4.02,
                             'tvl_change_1d_pct': 1.28,
                             'tvl_change_7d_pct': 7.75},
                            {'protocol': 'Aave V3',
                             'category': 'Lending',
                             'zksync_tvl_usd': 316408.77,
                             'share_of_zksync_defi_pct': 3.65,
                             'tvl_change_1d_pct': 1.44,
                             'tvl_change_7d_pct': 6.63}]},
 'stablecoins': {'total_zksync_stablecoin_supply_usd': 32463410.82,
                 'total_change_1d_pct': 0.08,
                 'total_change_7d_pct': 0.06,
                 'total_change_30d_pct': -6.43,
                 'net_flow_7d_usd': 17947.97,
                 'zkusd_dominance_pct': 3.63,
                 'usdc_dominance_pct': 88.32,
                 'usdt_dominance_pct': 6.0,
                 'featured': {'USDC': 28672449.25,
                              'USDT': 1949291.9,
                              'ZKUSD': 1179099.48,
                              'DAI': 85442.88,
                              'USDE': 2568.43,
                              'FRXUSD': 0.04,
                              'GRAI': 18827.47}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [],
                'largest_zksync_pools_any_tvl': [{'project': 'zkswap-v2',
                                                  'symbol': 'LONG-WETH',
                                                  'pool_meta': None,
                                                  'pool_id': '472dd466-6dd3-425d-aa76-5ccc7c59faa5',
                                                  'tvl_usd': 141747.0,
                                                  'apy_pct': 0.0,
                                                  'apy_base_pct': 0.0,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 0.011,
                                                  'stablecoin': False,
                                                  'il_risk': 'yes'},
                                                 {'project': 'zkswap-v2',
                                                  'symbol': 'USDC.E-WETH',
                                                  'pool_meta': None,
                                                  'pool_id': '275cc0a1-571b-41f2-a467-ec69efbf4e47',
                                                  'tvl_usd': 95967.0,
                                                  'apy_pct': 2.677,
                                                  'apy_base_pct': 2.677,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 4.048,
                                                  'stablecoin': False,
                                                  'il_risk': 'yes'},
                                                 {'project': 'symbiosis',
                                                  'symbol': 'USDC.E',
                                                  'pool_meta': None,
                                                  'pool_id': '55cef2b5-318a-4cd2-be72-17e31311c32d',
                                                  'tvl_usd': 93405.0,
                                                  'apy_pct': 0.931,
                                                  'apy_base_pct': 0.931,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 0.628,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'zkswap-v2',
                                                  'symbol': 'ZK-WETH',
                                                  'pool_meta': None,
                                                  'pool_id': '91a79cd0-dc28-4e5a-8de3-12053f80a5b7',
                                                  'tvl_usd': 40199.0,
                                                  'apy_pct': 13.3,
                                                  'apy_base_pct': 13.3,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 11.974,
                                                  'stablecoin': False,
                                                  'il_risk': 'yes'},
                                                 {'project': 'zkswap-v2',
                                                  'symbol': 'ZF-WETH',
                                                  'pool_meta': None,
                                                  'pool_id': '21d42ad5-f34b-4fe6-b03d-778fcce1c549',
                                                  'tvl_usd': 30544.0,
                                                  'apy_pct': 0.004,
                                                  'apy_base_pct': 0.004,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 0.005,
                                                  'stablecoin': False,
                                                  'il_risk': 'yes'}]},
 'agent_brief': 'zkSync Era holds $8.5M TVL, #69 among 426 chains (0.014% of all DeFi TVL). zkSync Era stablecoin '
                'supply is $32.5M (+0.08% 1d, +0.06% 7d), signalling neutral; zkUSD dominance 3.63%, USDC dominance '
                '88.32%, USDT dominance 6.0%. SyncSwap leads zkSync Era DeFi with 51.95% share (top-3 69.78%, HHI '
                '2922.0, highly_concentrated). No zkSync Era stablecoin pools with TVL >= $1M and positive APY are '
                'currently listed. Informational only; not financial advice.'}


ZKSYNC_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/zksync-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need zkSync Era ecosystem size and structure: live zkSync Era chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top zkSync Era DeFi protocols by zkSync Era TVL (SyncSwap, "
            "Koi Finance, SpaceFi and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, "
            "with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _ZKSYNC_NO_PARAMS,
        "output_example": _ZKSYNC_TVL_EXAMPLE,
        "tags": ["zksync", "zksync-era", "tvl", "defi", "protocols"],
    },
    "/v1/zksync-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need zkSync Era stablecoin flows and yields: live zkSync Era stablecoin supply breakdown (USDC, "
            "USDT, zkUSD, DAI, BUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT "
            "dominance; top zkSync Era DeFi yield pools (zkSwap, Symbiosis, PancakeSwap and others; "
            "TVL >= $1M plus the largest zkSync Era pools of any size) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _ZKSYNC_NO_PARAMS,
        "output_example": _ZKSYNC_YS_EXAMPLE,
        "tags": ["zksync", "zksync-era", "stablecoins", "yields"],
    },
    "/v1/zksync-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a zkSync Era ecosystem call: structured agent brief combining the zkSync Era capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT dominance, and top zkSync Era yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _ZKSYNC_NO_PARAMS,
        "output_example": _ZKSYNC_BR_EXAMPLE,
        "tags": ["zksync", "zksync-era", "ecosystem", "brief"],
    },
}


# --- Milestone #56: Fantom Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows) to stay well
# under PayAI's 5KB output.example limit; live responses return the full lists.
_FANTOM_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_FANTOM_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T13:20:58+00:00',
 'chain': 'Fantom',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'fantom_chain': {'fantom_tvl_usd': 1267363.31,
                  'global_tvl_rank': 109,
                  'chains_ranked': 426,
                  'all_chains_tvl_usd': 60568321749.44,
                  'share_of_all_defi_tvl_pct': 0.002,
                  'chains_ranked_above': [{'chain': 'Abstract', 'tvl_usd': 1405380.37},
                                          {'chain': 'Beam', 'tvl_usd': 1343498.96}],
                  'chains_ranked_below': [{'chain': 'ApeChain', 'tvl_usd': 1243647.64},
                                          {'chain': 'Dexalot', 'tvl_usd': 1220401.3}],
                  'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33179283190.86},
                                  {'rank': 2, 'chain': 'Base', 'tvl_usd': 4147166833.84},
                                  {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108492189.18}],
                  'chains_with_positive_tvl': 273,
                  'rank_note': None,
                  'chain_key_note': 'DefiLlama chain key "Fantom"; Sonic (Fantom successor) is tracked separately by '
                                    'DefiLlama and excluded.'},
 'fantom_defi': {'fantom_defi_protocols_count': 208,
                 'fantom_protocols_listed_by_defillama': 293,
                 'data_note': None,
                 'sum_fantom_defi_protocol_tvl_usd': 1546960.69,
                 'top_protocols': [{'rank': 1,
                                    'protocol': 'SpookySwap V2',
                                    'slug': 'spookyswap-v2',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#spookyswap',
                                    'fantom_tvl_usd': 461791.71,
                                    'share_of_fantom_defi_pct': 29.85,
                                    'tvl_change_1d_pct': 2.09,
                                    'tvl_change_7d_pct': 10.29,
                                    'overlaps_underlying': False},
                                   {'rank': 2,
                                    'protocol': 'SpiritSwap AMM',
                                    'slug': 'spiritswap-amm',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#spiritswap',
                                    'fantom_tvl_usd': 205256.56,
                                    'share_of_fantom_defi_pct': 13.27,
                                    'tvl_change_1d_pct': 1.84,
                                    'tvl_change_7d_pct': 4.84,
                                    'overlaps_underlying': False},
                                   {'rank': 3,
                                    'protocol': 'Beets DEX',
                                    'slug': 'beets-dex',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#beethoven-x',
                                    'fantom_tvl_usd': 179074.5,
                                    'share_of_fantom_defi_pct': 11.58,
                                    'tvl_change_1d_pct': 3.66,
                                    'tvl_change_7d_pct': 7.45,
                                    'overlaps_underlying': False},
                                   {'rank': 4,
                                    'protocol': 'Liquid Driver',
                                    'slug': 'liquid-driver',
                                    'category': 'Yield',
                                    'parent_protocol': None,
                                    'fantom_tvl_usd': 117405.67,
                                    'share_of_fantom_defi_pct': 7.59,
                                    'tvl_change_1d_pct': 2.74,
                                    'tvl_change_7d_pct': 5.76,
                                    'overlaps_underlying': False},
                                   {'rank': 5,
                                    'protocol': 'Yearn Finance',
                                    'slug': 'yearn-finance',
                                    'category': 'Yield Aggregator',
                                    'parent_protocol': 'parent#yearn',
                                    'fantom_tvl_usd': 61979.94,
                                    'share_of_fantom_defi_pct': 4.01,
                                    'tvl_change_1d_pct': 0.8,
                                    'tvl_change_7d_pct': 1.53,
                                    'overlaps_underlying': False}],
                 'concentration': {'hhi': 1321.8,
                                   'hhi_label': 'unconcentrated',
                                   'top3_share_pct': 54.7,
                                   'leader': 'SpookySwap V2',
                                   'leader_share_pct': 29.85,
                                   'basis': 'share of summed Fantom TVL across DeFi protocols (excludes CEX/Bridge '
                                            'categories)'},
                 'tvl_weighted_change_1d_pct': 2.21,
                 'tvl_weighted_change_7d_pct': 6.29,
                 'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                'momentum proxy.',
                 'category_breakdown': [{'category': 'Dexs', 'fantom_tvl_usd': 1060908.76, 'share_pct': 68.58},
                                        {'category': 'Yield', 'fantom_tvl_usd': 179723.79, 'share_pct': 11.62},
                                        {'category': 'Yield Aggregator', 'fantom_tvl_usd': 94068.05, 'share_pct': 6.08},
                                        {'category': 'Lending', 'fantom_tvl_usd': 84339.1, 'share_pct': 5.45},
                                        {'category': 'Cross Chain Bridge',
                                         'fantom_tvl_usd': 44722.59,
                                         'share_pct': 2.89}],
                 'non_defi_context': [{'protocol': 'LayerZero V2', 'category': 'Bridge', 'fantom_tvl_usd': 1004169.7},
                                      {'protocol': 'Multichain', 'category': 'Bridge', 'fantom_tvl_usd': 274382.81},
                                      {'protocol': 'VenomBridge', 'category': 'Bridge', 'fantom_tvl_usd': 1647.31}]},
 'summary': 'Fantom chain TVL is $1.3M, rank #109 of 426 chains (0.002% of all-chain DeFi TVL). Top Fantom DeFi '
            'protocols: SpookySwap V2 $461.8k, SpiritSwap AMM $205.3k, Beets DEX $179.1k. Top-3 share 54.7%, HHI '
            '1321.8 (unconcentrated); TVL-weighted protocol change +2.21% 1d / +6.29% 7d.',
 'example_note': 'Discovery example trimmed: top 5 protocols, top 5 categories. Live responses include full lists.'}
_FANTOM_YS_EXAMPLE: dict = {'as_of': '2026-12-24T13:20:59+00:00',
 'chain': 'Fantom',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'fantom_stablecoins': {'total_fantom_stablecoin_supply_usd': 20294079.91,
                        'total_change_1d_pct': 0.0,
                        'total_change_7d_pct': -0.02,
                        'total_change_30d_pct': -0.13,
                        'net_flow_1d_usd': 80.8,
                        'net_flow_7d_usd': -4122.17,
                        'net_flow_30d_usd': -26870.68,
                        'usd_pegged_supply_usd': 20212117.08,
                        'stablecoins_tracked': 13,
                        'usde_dominance_pct': 0.0,
                        'usdc_dominance_pct': 1.39,
                        'usdt_dominance_pct': 0.01,
                        'dai_dominance_pct': 0.0,
                        'frax_dominance_pct': 2.61,
                        'fantom_stablecoins_listed_by_defillama': 20,
                        'featured': {'USDC': {'symbol': 'USDC',
                                              'name': 'USD Coin',
                                              'peg_type': 'peggedUSD',
                                              'price_usd': 0.9997691759999998,
                                              'supply_usd': 281626.23,
                                              'share_pct': 1.39,
                                              'change_1d_pct': -0.02,
                                              'change_7d_pct': -1.61,
                                              'change_30d_pct': -9.27},
                                     'USDT': {'symbol': 'USDT',
                                              'name': 'Tether',
                                              'peg_type': 'peggedUSD',
                                              'price_usd': 0.99898,
                                              'supply_usd': 2633.26,
                                              'share_pct': 0.01,
                                              'change_1d_pct': 0.0,
                                              'change_7d_pct': 0.0,
                                              'change_30d_pct': -0.05},
                                     'DAI': {'symbol': 'DAI',
                                             'name': 'Dai',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 1.0000303023169483,
                                             'supply_usd': 28.2,
                                             'share_pct': 0.0,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': 0.0},
                                     'FRAX': {'symbol': 'FRAX',
                                              'name': 'Frax',
                                              'peg_type': 'peggedUSD',
                                              'price_usd': 0.9917010315734518,
                                              'supply_usd': 529545.65,
                                              'share_pct': 2.61,
                                              'change_1d_pct': 0.0,
                                              'change_7d_pct': 0.0,
                                              'change_30d_pct': 0.0}},
                        'unpriced_stablecoins': [],
                        'no_price_stablecoins': [{'symbol': 'FUSD',
                                                  'supply_usd_at_peg': 18936995.52,
                                                  'share_pct': 93.31},
                                                 {'symbol': 'USDB', 'supply_usd_at_peg': 147529.41, 'share_pct': 0.73},
                                                 {'symbol': 'USDP', 'supply_usd_at_peg': 92.93, 'share_pct': 0.0},
                                                 {'symbol': 'SUSD', 'supply_usd_at_peg': 58.94, 'share_pct': 0.0}],
                        'depegged_stablecoins': [{'symbol': 'TOR',
                                                  'price_usd': 0.015189495556336991,
                                                  'supply_usd_at_peg': 259292.0},
                                                 {'symbol': 'MIM',
                                                  'price_usd': 0.015640863503775783,
                                                  'supply_usd_at_peg': 30862.4}],
                        'priced_stablecoin_supply_usd': 1209403.1,
                        'data_quality_note': 'DefiLlama reports Fantom circulating supply at peg value. Assets with '
                                             'price_usd null (e.g. FUSD / Fantom USD) and deeply depegged assets '
                                             '(price < $0.90) are still counted at peg value in '
                                             'total_fantom_stablecoin_supply_usd; priced_stablecoin_supply_usd '
                                             'excludes assets with no price.',
                        'top_stablecoins': [{'symbol': 'FUSD',
                                             'name': 'Fantom USD',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': None,
                                             'supply_usd': 18936995.52,
                                             'share_pct': 93.31,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': 0.0},
                                            {'symbol': 'FRAX',
                                             'name': 'Frax',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9917010315734518,
                                             'supply_usd': 529545.65,
                                             'share_pct': 2.61,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': 0.0},
                                            {'symbol': 'USDC',
                                             'name': 'USD Coin',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9997691759999998,
                                             'supply_usd': 281626.23,
                                             'share_pct': 1.39,
                                             'change_1d_pct': -0.02,
                                             'change_7d_pct': -1.61,
                                             'change_30d_pct': -9.27},
                                            {'symbol': 'TOR',
                                             'name': 'TOR',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.015189495556336991,
                                             'supply_usd': 259292.0,
                                             'share_pct': 1.28,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': 0.0}],
                        'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'fantom_yields': {'min_pool_tvl_usd': 1000000.0,
                   'fantom_pools_total': 11,
                   'fantom_pools_above_min_tvl': 1,
                   'fantom_pools_below_min_tvl': 10,
                   'data_note': None,
                   'below_min_tvl_note': None,
                   'largest_fantom_pools_any_tvl': [{'project': 'curve-dex',
                                                     'symbol': 'FUSDT-BTC-ETH',
                                                     'pool_meta': None,
                                                     'pool_id': '0ead1be3-46fe-4baa-9523-bedbba278069',
                                                     'tvl_usd': 1982996.0,
                                                     'apy_pct': 0.0,
                                                     'apy_base_pct': 0.0,
                                                     'apy_reward_pct': 0.0,
                                                     'apy_mean_30d_pct': 0.0,
                                                     'stablecoin': False,
                                                     'il_risk': 'yes'},
                                                    {'project': 'curve-dex',
                                                     'symbol': 'GDAI-GUSDC-GFUSDT',
                                                     'pool_meta': None,
                                                     'pool_id': '721ebf86-c8dd-4b3f-a8ee-34e1e1da2309',
                                                     'tvl_usd': 915437.0,
                                                     'apy_pct': 0.0,
                                                     'apy_base_pct': 0.0,
                                                     'apy_reward_pct': 0.0,
                                                     'apy_mean_30d_pct': 0.0,
                                                     'stablecoin': True,
                                                     'il_risk': 'no'}],
                   'top_pools_by_tvl': [{'project': 'curve-dex',
                                         'symbol': 'FUSDT-BTC-ETH',
                                         'pool_meta': None,
                                         'pool_id': '0ead1be3-46fe-4baa-9523-bedbba278069',
                                         'tvl_usd': 1982996.0,
                                         'apy_pct': 0.0,
                                         'apy_base_pct': 0.0,
                                         'apy_reward_pct': 0.0,
                                         'apy_mean_30d_pct': 0.0,
                                         'stablecoin': False,
                                         'il_risk': 'yes'}],
                   'top_stablecoin_pools_by_apy': [],
                   'tvl_weighted_stablecoin_apy_pct': None,
                   'best_stablecoin_pool': None,
                   'projects': [{'project': 'curve-dex',
                                 'pools_above_min_tvl': 1,
                                 'tvl_usd': 1982996.0,
                                 'best_stable_apy_pct': None}]},
 'summary': 'Fantom stablecoin supply $20.3M (+0.00% 1d, -0.02% 7d, -0.13% 30d; 7d net flow $-4.1k); USDC dominance '
            '1.39%, USDT dominance 0.01%, DAI dominance 0.0%, FRAX dominance 2.61%. Featured: USDC $281.6k, USDT '
            '$2.6k, DAI $28.20, FRAX $529.5k, MIM $30.9k, TOR $259.3k, NUSD $23.1k, PAR $82.0k. 1 Fantom pools with '
            'TVL >= $1M; TVL-weighted stablecoin APY n/a.',
 'example_note': 'Discovery example trimmed: top 5 stablecoins, featured USDC/USDT/DAI/FRAX, top 3 pools. Live '
                 'responses include full lists.'}
_FANTOM_BR_EXAMPLE: dict = {'as_of': '2026-12-24T13:20:59+00:00',
 'chain': 'Fantom',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'neutral',
                   'stablecoin_supply_usd': 20294079.91,
                   'stablecoin_change_1d_pct': 0.0,
                   'stablecoin_change_7d_pct': -0.02,
                   'stablecoin_change_30d_pct': -0.13,
                   'net_flow_7d_usd': -4122.17,
                   'protocol_tvl_weighted_change_7d_pct': 6.29,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'fantom_chain': {'fantom_tvl_usd': 1267363.31,
                  'global_tvl_rank': 109,
                  'chains_ranked': 426,
                  'all_chains_tvl_usd': 60568321749.44,
                  'share_of_all_defi_tvl_pct': 0.002,
                  'chains_ranked_above': [{'chain': 'Abstract', 'tvl_usd': 1405380.37},
                                          {'chain': 'Beam', 'tvl_usd': 1343498.96}],
                  'chains_ranked_below': [{'chain': 'ApeChain', 'tvl_usd': 1243647.64},
                                          {'chain': 'Dexalot', 'tvl_usd': 1220401.3}],
                  'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33179283190.86},
                                  {'rank': 2, 'chain': 'Base', 'tvl_usd': 4147166833.84},
                                  {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108492189.18}],
                  'chains_with_positive_tvl': 273,
                  'rank_note': None,
                  'chain_key_note': 'DefiLlama chain key "Fantom"; Sonic (Fantom successor) is tracked separately by '
                                    'DefiLlama and excluded.'},
 'top_protocols': {'leader': 'SpookySwap V2',
                   'leader_share_pct': 29.85,
                   'top3_share_pct': 54.7,
                   'hhi': 1321.8,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'SpookySwap V2',
                             'category': 'Dexs',
                             'fantom_tvl_usd': 461791.71,
                             'share_of_fantom_defi_pct': 29.85,
                             'tvl_change_1d_pct': 2.09,
                             'tvl_change_7d_pct': 10.29},
                            {'protocol': 'SpiritSwap AMM',
                             'category': 'Dexs',
                             'fantom_tvl_usd': 205256.56,
                             'share_of_fantom_defi_pct': 13.27,
                             'tvl_change_1d_pct': 1.84,
                             'tvl_change_7d_pct': 4.84},
                            {'protocol': 'Beets DEX',
                             'category': 'Dexs',
                             'fantom_tvl_usd': 179074.5,
                             'share_of_fantom_defi_pct': 11.58,
                             'tvl_change_1d_pct': 3.66,
                             'tvl_change_7d_pct': 7.45}]},
 'stablecoins': {'total_fantom_stablecoin_supply_usd': 20294079.91,
                 'total_change_1d_pct': 0.0,
                 'total_change_7d_pct': -0.02,
                 'total_change_30d_pct': -0.13,
                 'net_flow_7d_usd': -4122.17,
                 'usdc_dominance_pct': 1.39,
                 'usdt_dominance_pct': 0.01,
                 'dai_dominance_pct': 0.0,
                 'frax_dominance_pct': 2.61,
                 'featured': {'USDC': 281626.23,
                              'USDT': 2633.26,
                              'DAI': 28.2,
                              'FRAX': 529545.65,
                              'MIM': 30862.4,
                              'TOR': 259292.0,
                              'NUSD': 23145.15,
                              'PAR': 81962.82},
                 'unpriced_stablecoins': []},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [{'project': 'curve-dex',
                                      'symbol': 'FUSDT-BTC-ETH',
                                      'pool_meta': None,
                                      'pool_id': '0ead1be3-46fe-4baa-9523-bedbba278069',
                                      'tvl_usd': 1982996.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': False,
                                      'il_risk': 'yes'}],
                'largest_fantom_pools_any_tvl': [{'project': 'curve-dex',
                                                  'symbol': 'FUSDT-BTC-ETH',
                                                  'pool_meta': None,
                                                  'pool_id': '0ead1be3-46fe-4baa-9523-bedbba278069',
                                                  'tvl_usd': 1982996.0,
                                                  'apy_pct': 0.0,
                                                  'apy_base_pct': 0.0,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 0.0,
                                                  'stablecoin': False,
                                                  'il_risk': 'yes'},
                                                 {'project': 'curve-dex',
                                                  'symbol': 'GDAI-GUSDC-GFUSDT',
                                                  'pool_meta': None,
                                                  'pool_id': '721ebf86-c8dd-4b3f-a8ee-34e1e1da2309',
                                                  'tvl_usd': 915437.0,
                                                  'apy_pct': 0.0,
                                                  'apy_base_pct': 0.0,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 0.0,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'curve-dex',
                                                  'symbol': 'DAI-USDC',
                                                  'pool_meta': None,
                                                  'pool_id': '617b89e7-e3de-4402-83b1-b100372ad5e8',
                                                  'tvl_usd': 306103.0,
                                                  'apy_pct': 0.0,
                                                  'apy_base_pct': 0.0,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 0.0,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'}]},
 'agent_brief': 'Fantom holds $1.3M TVL, #109 among 426 chains (0.002% of all DeFi TVL). Fantom stablecoin supply is '
                '$20.3M (+0.00% 1d, -0.02% 7d), signalling neutral; USDC dominance 1.39%, USDT dominance 0.01%, DAI '
                'dominance 0.0%, FRAX dominance 2.61%. SpookySwap V2 leads Fantom DeFi with 29.85% share (top-3 54.7%, '
                'HHI 1321.8, unconcentrated). No Fantom stablecoin pools with TVL >= $1M and positive APY are '
                'currently listed. Informational only; not financial advice.',
 'example_note': 'Discovery example trimmed: top 3 protocols per list. Live responses include full lists.'}

FANTOM_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/fantom-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Fantom ecosystem size and structure: live Fantom chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Fantom DeFi protocols by Fantom TVL (SpookySwap V2, "
            "SpiritSwap AMM, Beets DEX, Liquid Driver, Yearn Finance and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. Sonic (Fantom successor) is a separate "
            "DefiLlama chain and excluded. sources_ok / upstream_errors report upstream status, with stale-cache fallback. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _FANTOM_NO_PARAMS,
        "output_example": _FANTOM_TVL_EXAMPLE,
        "tags": ["fantom", "ftm", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/fantom-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Fantom stablecoin flows and yields: live Fantom stablecoin supply breakdown (FUSD, FRAX, "
            "USDC, TOR, USDT, DAI and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and dominance; top "
            "Fantom DeFi yield pools (TVL >= $1M plus largest_fantom_pools_any_tvl) by TVL and top stablecoin pools by "
            "APY, TVL-weighted stablecoin APY and per-project rollups, with data-quality flags for unpriced or depegged "
            "stablecoins. No query parameters required"
        ),
        "input": {},
        "schema": _FANTOM_NO_PARAMS,
        "output_example": _FANTOM_YS_EXAMPLE,
        "tags": ["fantom", "ftm", "stablecoins", "yields", "apy", "usdc"],
    },
    "/v1/fantom-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Fantom ecosystem call: structured agent brief combining the Fantom capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and top Fantom yield pools, with a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _FANTOM_NO_PARAMS,
        "output_example": _FANTOM_BR_EXAMPLE,
        "tags": ["fantom", "ftm", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **ZKSYNC_PRODUCTS, **FANTOM_PRODUCTS}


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


@app.get("/v1/recent-hacks")
async def v1_recent_hacks(
    days: int = Query(90, ge=1, le=3650, description="Lookback window in days"),
    chain: str | None = Query(None, description="Optional chain filter, e.g. Ethereum, Base"),
    technique: str | None = Query(None, description="Optional substring on technique/classification, e.g. oracle"),
    limit: int = Query(25, ge=1, le=200, description="Max incidents listed (1-200)"),
) -> JSONResponse:
    return await _guard(recent_hacks(days, chain, technique, limit))


@app.get("/v1/active-dao-votes")
async def v1_active_dao_votes(
    space: str | None = Query(None, description="Optional Snapshot space id, e.g. aavedao.eth"),
    dao: str | None = Query(None, description="Optional DAO: aave, arbitrum, uniswap, lido, ens, optimism"),
    state: str = Query("active", description="active (default), pending, closed, all"),
    limit: int = Query(25, ge=1, le=100, description="Max proposals (1-100)"),
) -> JSONResponse:
    return await _guard(active_dao_votes(space, dao, state, limit))


@app.get("/v1/protocol-risk-brief")
async def v1_protocol_risk_brief(
    protocol: str | None = Query(None, description="Optional protocol/DAO/chain; omitted = market-wide brief"),
) -> JSONResponse:
    return await _guard(protocol_risk_brief(protocol))


async def _run_zksync(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/zksync-tvl-protocols")
async def v1_zksync_tvl_protocols() -> JSONResponse:
    return await _run_zksync(zksync_tvl_protocols())


@app.get("/v1/zksync-yields-stablecoins")
async def v1_zksync_yields_stablecoins() -> JSONResponse:
    return await _run_zksync(zksync_yields_stablecoins())


@app.get("/v1/zksync-ecosystem-brief")
async def v1_zksync_ecosystem_brief() -> JSONResponse:
    return await _run_zksync(zksync_ecosystem_brief())


async def _run_fantom(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/fantom-tvl-protocols")
async def v1_fantom_tvl_protocols() -> JSONResponse:
    return await _run_fantom(fantom_tvl_protocols())


@app.get("/v1/fantom-yields-stablecoins")
async def v1_fantom_yields_stablecoins() -> JSONResponse:
    return await _run_fantom(fantom_yields_stablecoins())


@app.get("/v1/fantom-ecosystem-brief")
async def v1_fantom_ecosystem_brief() -> JSONResponse:
    return await _run_fantom(fantom_ecosystem_brief())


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
        "zksync_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in ZKSYNC_PRODUCTS.items()},
        "fantom_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in FANTOM_PRODUCTS.items()},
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
            "GET /v1/recent-hacks": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/active-dao-votes": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/protocol-risk-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [zkSync Era Ecosystem Intel]" for path, p in ZKSYNC_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Fantom Ecosystem Intel]" for path, p in FANTOM_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
