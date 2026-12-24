"""DeFi Yield & Perp Funding Rate Scanner — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import defi_yields, funding_arb, yield_arb_snapshot
from soniceco import sonic_ecosystem_brief, sonic_tvl_protocols, sonic_yields_stablecoins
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
PORT = int(os.getenv("PORT", "8406"))

SERVICE_NAME = "DeFi Yield & Perp Funding Rate Scanner"
SERVICE_DESCRIPTION = (
    "x402-paid live DeFi intelligence for agents: cross-venue perpetual funding rates and funding-rate arb pairs "
    "(Hyperliquid, dYdX v4, Gate, Bitget, KuCoin), DefiLlama yield pools ranked by APY, and a combined "
    "yield + funding snapshot with delta-neutral carry ideas. Pay per call in USDC on Base."
)

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/funding-arb": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live perpetual futures funding rates and cross-venue funding-rate arbitrage: "
            "normalized 8h and annualized funding APRs across Hyperliquid, dYdX v4, Gate, Bitget and KuCoin, "
            "ranked long/short venue pairs by funding spread, plus top positive/negative funding markets. "
            "Optional query: symbols=BTC,ETH  min_venues=2  min_volume_usd=1000000  limit=20"
        ),
        "input": {"symbols": "BTC,ETH,SOL", "limit": 20},
        "schema": {
            "properties": {
                "symbols": {"type": "string", "description": "Comma-separated base symbols to filter, e.g. BTC,ETH,SOL"},
                "min_venues": {"type": "integer", "minimum": 2, "default": 2, "description": "Minimum venues listing the symbol"},
                "min_volume_usd": {"type": "number", "minimum": 0, "default": 1000000, "description": "Minimum 24h volume (USD) per venue market"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        },
        "output_example": {
            "venues": {"hyperliquid": {"ok": True, "markets": 177}, "dydx": {"ok": True, "markets": 20}},
            "arb_pairs": [{
                "symbol": "BTC", "short_venue": "dydx", "short_funding_apr_pct": 39.26,
                "long_venue": "kucoin", "long_funding_apr_pct": -0.11, "spread_apr_pct": 39.37,
                "per_venue": {"hyperliquid": {"funding_rate_8h": 0.0001, "funding_apr_pct": 10.95}},
            }],
            "top_positive_funding": [{"venue": "bitget", "market": "INITUSDT", "funding_apr_pct": 422.2}],
            "top_negative_funding": [{"venue": "gate", "market": "DIA_USDT", "funding_apr_pct": -12586.6}],
        },
        "tags": ["funding", "perpetuals", "arbitrage", "hyperliquid", "defi"],
    },
    "/v1/defi-yields": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need the best live DeFi yields on a chain (default Base): DefiLlama yield pools filtered by "
            "chain, minimum TVL, stablecoin-only and project, ranked by APY with base/reward APY breakdown, 30d mean APY, "
            "TVL, project, symbol, exposure and IL risk. Optional query: chain=Base  min_tvl=1000000  "
            "stablecoin_only=false  limit=20  project=aave-v3"
        ),
        "input": {"chain": "Base", "min_tvl": 1000000, "stablecoin_only": False, "limit": 20},
        "schema": {
            "properties": {
                "chain": {"type": "string", "default": "Base", "description": "DefiLlama chain name (e.g. Base, Ethereum, Arbitrum) or 'all'"},
                "min_tvl": {"type": "number", "minimum": 0, "default": 1000000},
                "stablecoin_only": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                "project": {"type": "string", "description": "Optional DefiLlama project slug filter, e.g. morpho-blue"},
                "exclude_outliers": {"type": "boolean", "default": True},
            },
        },
        "output_example": {
            "matched_pools": 167,
            "top_by_apy": [{
                "project": "morpho-blue", "chain": "Base", "symbol": "STEAKUSDC", "tvl_usd": 297043511,
                "apy": 4.29, "apy_base": 4.29, "apy_reward": None, "stablecoin": True, "il_risk": "no",
            }],
            "largest_by_tvl": [],
        },
        "tags": ["defi", "yields", "apy", "base", "defillama"],
    },
    "/v1/yield-arb-snapshot": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you want one combined market snapshot for yield and carry strategies: top Base stablecoin yields, "
            "top cross-venue perpetual funding-rate arb pairs, highest/lowest funding markets, and a ranked "
            "delta-neutral carry summary (stablecoin yield + short perp, or long/short perp across venues). "
            "Optional query: limit=10  min_tvl=1000000"
        ),
        "input": {"limit": 10},
        "schema": {
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "min_tvl": {"type": "number", "minimum": 0, "default": 1000000},
            },
        },
        "output_example": {
            "base_stablecoin_yields": [{"project": "morpho-blue", "symbol": "SIRLOINUSDC", "apy": 5.31, "tvl_usd": 399412003}],
            "perp_funding_arb_pairs": [{"symbol": "BTC", "short_venue": "dydx", "long_venue": "kucoin", "spread_apr_pct": 39.37}],
            "delta_neutral_carry": {"best": {"name": "cross-venue perp funding arb", "estimated_total_apr_pct": 39.37}, "candidates": []},
        },
        "tags": ["defi", "yields", "funding", "carry", "delta-neutral", "base"],
    },
}


# --- Milestone #37: Sonic Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped) so each Bazaar extension stays under PayAI's
# discovery size limit; the live paid responses are unchanged and return full lists.
_SONIC_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_SONIC_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T09:09:56+00:00',
 'chain': 'Sonic',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'sonic_chain': {'sonic_tvl_usd': 9818247.33,
                 'global_tvl_rank': 65,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60258394868.72,
                 'share_of_all_defi_tvl_pct': 0.016,
                 'chains_ranked_above': [{'chain': 'MultiversX', 'tvl_usd': 9922889.62},
                                         {'chain': 'ReyaChain', 'tvl_usd': 9842806.72}],
                 'chains_ranked_below': [{'chain': 'Kava', 'tvl_usd': 8895984.11},
                                         {'chain': 'MegaETH', 'tvl_usd': 8868452.94}],
                 'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33015139539.2},
                                 {'rank': 2, 'chain': 'Base', 'tvl_usd': 4104852298.03},
                                 {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4076693048.81},
                                 {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985001111.08},
                                 {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3654999272.84}]},
 'sonic_defi': {'sonic_defi_protocols_count': 137,
                'sum_sonic_defi_protocol_tvl_usd': 20024860.22,
                'top_protocols': [{'rank': 1,
                                   'protocol': 'Beets LST',
                                   'slug': 'beets-lst',
                                   'category': 'Liquid Staking',
                                   'parent_protocol': 'parent#beethoven-x',
                                   'sonic_tvl_usd': 2912879.71,
                                   'share_of_sonic_defi_pct': 14.55,
                                   'tvl_change_1d_pct': 2.66,
                                   'tvl_change_7d_pct': 6.06,
                                   'overlaps_underlying': False},
                                  {'rank': 2,
                                   'protocol': 'Spectra V2',
                                   'slug': 'spectra-v2',
                                   'category': 'Yield',
                                   'parent_protocol': 'parent#spectra',
                                   'sonic_tvl_usd': 2715438.59,
                                   'share_of_sonic_defi_pct': 13.56,
                                   'tvl_change_1d_pct': 1.02,
                                   'tvl_change_7d_pct': 2.67,
                                   'overlaps_underlying': False},
                                  {'rank': 3,
                                   'protocol': 'Aave V3',
                                   'slug': 'aave-v3',
                                   'category': 'Lending',
                                   'parent_protocol': 'parent#aave',
                                   'sonic_tvl_usd': 2036463.92,
                                   'share_of_sonic_defi_pct': 10.17,
                                   'tvl_change_1d_pct': 1.44,
                                   'tvl_change_7d_pct': 6.63,
                                   'overlaps_underlying': False},
                                  {'rank': 4,
                                   'protocol': 'Silo V2',
                                   'slug': 'silo-v2',
                                   'category': 'Lending',
                                   'parent_protocol': 'parent#silo-finance',
                                   'sonic_tvl_usd': 1298561.54,
                                   'share_of_sonic_defi_pct': 6.48,
                                   'tvl_change_1d_pct': 1.04,
                                   'tvl_change_7d_pct': 1.76,
                                   'overlaps_underlying': False},
                                  {'rank': 5,
                                   'protocol': 'Shadow Exchange CLMM',
                                   'slug': 'shadow-exchange-clmm',
                                   'category': 'Dexs',
                                   'parent_protocol': 'parent#shadow-exchange',
                                   'sonic_tvl_usd': 1254496.46,
                                   'share_of_sonic_defi_pct': 6.26,
                                   'tvl_change_1d_pct': 0.6,
                                   'tvl_change_7d_pct': 1.51,
                                   'overlaps_underlying': False},
                                  {'rank': 6,
                                   'protocol': 'Shadow Exchange Legacy',
                                   'slug': 'shadow-exchange-legacy',
                                   'category': 'Dexs',
                                   'parent_protocol': 'parent#shadow-exchange',
                                   'sonic_tvl_usd': 934830.9,
                                   'share_of_sonic_defi_pct': 4.67,
                                   'tvl_change_1d_pct': 0.68,
                                   'tvl_change_7d_pct': 1.05,
                                   'overlaps_underlying': False},
                                  {'rank': 7,
                                   'protocol': 'Flying Tulip Lend',
                                   'slug': 'flying-tulip-lend',
                                   'category': 'Lending',
                                   'parent_protocol': 'parent#flying-tulip',
                                   'sonic_tvl_usd': 930046.56,
                                   'share_of_sonic_defi_pct': 4.64,
                                   'tvl_change_1d_pct': 1.09,
                                   'tvl_change_7d_pct': 5.05,
                                   'overlaps_underlying': False},
                                  {'rank': 8,
                                   'protocol': 'Flying Tulip ftUSD',
                                   'slug': 'flying-tulip-ftusd',
                                   'category': 'Basis Trading',
                                   'parent_protocol': 'parent#flying-tulip',
                                   'sonic_tvl_usd': 854513.09,
                                   'share_of_sonic_defi_pct': 4.27,
                                   'tvl_change_1d_pct': 0.57,
                                   'tvl_change_7d_pct': 6.22,
                                   'overlaps_underlying': False}],
                'concentration': {'hhi': 697.9,
                                  'hhi_label': 'unconcentrated',
                                  'top3_share_pct': 38.28,
                                  'leader': 'Beets LST',
                                  'leader_share_pct': 14.55,
                                  'basis': 'share of summed Sonic TVL across DeFi protocols (excludes CEX/Bridge '
                                           'categories)'},
                'tvl_weighted_change_1d_pct': 1.76,
                'tvl_weighted_change_7d_pct': 4.73,
                'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                               'momentum proxy.',
                'category_breakdown': [{'category': 'Dexs', 'sonic_tvl_usd': 4720641.1, 'share_pct': 23.57},
                                       {'category': 'Lending', 'sonic_tvl_usd': 4700463.59, 'share_pct': 23.47},
                                       {'category': 'Yield', 'sonic_tvl_usd': 3829096.14, 'share_pct': 19.12},
                                       {'category': 'Liquid Staking', 'sonic_tvl_usd': 3156883.01, 'share_pct': 15.76},
                                       {'category': 'Yield Aggregator', 'sonic_tvl_usd': 1002325.17, 'share_pct': 5.01},
                                       {'category': 'Basis Trading', 'sonic_tvl_usd': 854513.09, 'share_pct': 4.27}],
                'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'sonic_tvl_usd': 44728099.7},
                                     {'protocol': 'Bybit', 'category': 'CEX', 'sonic_tvl_usd': 6931309.37},
                                     {'protocol': 'KuCoin', 'category': 'CEX', 'sonic_tvl_usd': 5498599.01}]},
 'summary': 'Sonic chain TVL is $9.8M, rank #65 of 426 chains (0.016% of all-chain DeFi TVL). Top Sonic DeFi '
            'protocols: Beets LST $2.9M, Spectra V2 $2.7M, Aave V3 $2.0M. Top-3 share 38.28%, HHI 697.9 '
            '(unconcentrated); TVL-weighted protocol change +1.76% 1d / +4.73% 7d.'}

_SONIC_YS_EXAMPLE: dict = {'as_of': '2026-12-24T09:09:57+00:00',
 'chain': 'Sonic',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'sonic_stablecoins': {'total_sonic_stablecoin_supply_usd': 58623122.38,
                       'total_change_1d_pct': 7.95,
                       'total_change_7d_pct': -8.37,
                       'total_change_30d_pct': -38.67,
                       'net_flow_1d_usd': 4318023.17,
                       'net_flow_7d_usd': -5353228.69,
                       'net_flow_30d_usd': -36968382.86,
                       'usd_pegged_supply_usd': 58612946.08,
                       'stablecoins_tracked': 16,
                       'usdc_dominance_pct': 93.67,
                       'usdt_dominance_pct': 0.0,
                       'dominance_note': 'USDC includes USDC.e (bridged) if listed separately; USDT includes USDT0 if '
                                         'listed separately.',
                       'featured': {'USDC': 54911812.55,
                                    'SCUSD': 327564.61,
                                    'FRXUSD': 929518.79,
                                    'USSD': 918681.37,
                                    'FTUSD': 853441.78,
                                    'USDA': 309748.13,
                                    'DUSD': 211629.11,
                                    'CRVUSD': 17458.02,
                                    'MSUSD': 95186.05,
                                    'SATUSD': 33487.98,
                                    'EURC': 10170.97},
                       'top_stablecoins': [{'symbol': 'USDC',
                                            'name': 'USD Coin',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9998589024,
                                            'supply_usd': 54911812.55,
                                            'share_pct': 93.67,
                                            'change_1d_pct': 8.55,
                                            'change_7d_pct': -8.87,
                                            'change_30d_pct': -40.17},
                                           {'symbol': 'FRXUSD',
                                            'name': 'Frax USD',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 1.0000210726361396,
                                            'supply_usd': 929518.79,
                                            'share_pct': 1.59,
                                            'change_1d_pct': 0.02,
                                            'change_7d_pct': 0.38,
                                            'change_30d_pct': -0.23},
                                           {'symbol': 'USSD',
                                            'name': 'US Sonic Dollar',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9996196547185101,
                                            'supply_usd': 918681.37,
                                            'share_pct': 1.57,
                                            'change_1d_pct': 0.02,
                                            'change_7d_pct': 0.35,
                                            'change_30d_pct': -0.28}],
                       'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'sonic_yields': {'min_pool_tvl_usd': 1000000.0,
                  'sonic_pools_total': 71,
                  'sonic_pools_above_min_tvl': 3,
                  'top_pools_by_tvl': [{'project': 'trevee-earn',
                                        'symbol': 'WSTKSCUSD',
                                        'pool_meta': None,
                                        'pool_id': '4755c634-2e97-4547-be2b-0989e373cccb',
                                        'tvl_usd': 2945669.0,
                                        'apy_pct': 0.0,
                                        'apy_base_pct': 0.0,
                                        'apy_reward_pct': None,
                                        'apy_mean_30d_pct': 0.0,
                                        'stablecoin': True,
                                        'il_risk': 'no'},
                                       {'project': 'beets-dex-v3',
                                        'symbol': 'BPT-VDUSD-VGUSDC-RE7SCUSD',
                                        'pool_meta': None,
                                        'pool_id': '0cede7ea-5fa4-4870-bd6e-677a9d88e572',
                                        'tvl_usd': 2769296.0,
                                        'apy_pct': 0.0,
                                        'apy_base_pct': 0.0,
                                        'apy_reward_pct': 0.0,
                                        'apy_mean_30d_pct': 0.0,
                                        'stablecoin': False,
                                        'il_risk': 'yes'},
                                       {'project': 'flying-tulip-lend',
                                        'symbol': 'STS',
                                        'pool_meta': None,
                                        'pool_id': 'bc090bb6-a338-5d76-ab16-fb24c092e0f5',
                                        'tvl_usd': 1102953.0,
                                        'apy_pct': 0.0,
                                        'apy_base_pct': 0.0,
                                        'apy_reward_pct': None,
                                        'apy_mean_30d_pct': 0.0,
                                        'stablecoin': False,
                                        'il_risk': 'no'}],
                  'top_stablecoin_pools_by_apy': [],
                  'tvl_weighted_stablecoin_apy_pct': None,
                  'best_stablecoin_pool': None,
                  'projects': [{'project': 'trevee-earn',
                                'pools_above_min_tvl': 1,
                                'tvl_usd': 2945669.0,
                                'best_stable_apy_pct': None},
                               {'project': 'beets-dex-v3',
                                'pools_above_min_tvl': 1,
                                'tvl_usd': 2769296.0,
                                'best_stable_apy_pct': None},
                               {'project': 'flying-tulip-lend',
                                'pools_above_min_tvl': 1,
                                'tvl_usd': 1102953.0,
                                'best_stable_apy_pct': None}]},
 'summary': 'Sonic stablecoin supply $58.6M (+7.95% 1d, -8.37% 7d, -38.67% 30d; 7d net flow $-5.4M); USDC dominance '
            '93.67%, USDT dominance 0.0%. Featured: USDC $54.9M, SCUSD $327.6k, FRXUSD $929.5k, USSD $918.7k, FTUSD '
            '$853.4k, USDA $309.7k, DUSD $211.6k, CRVUSD $17.5k, MSUSD $95.2k, SATUSD $33.5k, EURC $10.2k. 3 Sonic '
            'pools with TVL >= $1M; TVL-weighted stablecoin APY n/a.'}

_SONIC_BR_EXAMPLE: dict = {'as_of': '2026-12-24T09:09:57+00:00',
 'chain': 'Sonic',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'outflows',
                   'stablecoin_supply_usd': 58623122.38,
                   'stablecoin_change_1d_pct': 7.95,
                   'stablecoin_change_7d_pct': -8.37,
                   'stablecoin_change_30d_pct': -38.67,
                   'net_flow_7d_usd': -5353228.69,
                   'protocol_tvl_weighted_change_7d_pct': 4.73,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'sonic_chain': {'sonic_tvl_usd': 9818247.33,
                 'global_tvl_rank': 65,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60258394868.72,
                 'share_of_all_defi_tvl_pct': 0.016,
                 'chains_ranked_above': [{'chain': 'MultiversX', 'tvl_usd': 9922889.62},
                                         {'chain': 'ReyaChain', 'tvl_usd': 9842806.72}],
                 'chains_ranked_below': [{'chain': 'Kava', 'tvl_usd': 8895984.11},
                                         {'chain': 'MegaETH', 'tvl_usd': 8868452.94}],
                 'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33015139539.2},
                                 {'rank': 2, 'chain': 'Base', 'tvl_usd': 4104852298.03},
                                 {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4076693048.81},
                                 {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985001111.08},
                                 {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3654999272.84}]},
 'top_protocols': {'leader': 'Beets LST',
                   'leader_share_pct': 14.55,
                   'top3_share_pct': 38.28,
                   'hhi': 697.9,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'Beets LST',
                             'category': 'Liquid Staking',
                             'sonic_tvl_usd': 2912879.71,
                             'share_of_sonic_defi_pct': 14.55,
                             'tvl_change_1d_pct': 2.66,
                             'tvl_change_7d_pct': 6.06},
                            {'protocol': 'Spectra V2',
                             'category': 'Yield',
                             'sonic_tvl_usd': 2715438.59,
                             'share_of_sonic_defi_pct': 13.56,
                             'tvl_change_1d_pct': 1.02,
                             'tvl_change_7d_pct': 2.67},
                            {'protocol': 'Aave V3',
                             'category': 'Lending',
                             'sonic_tvl_usd': 2036463.92,
                             'share_of_sonic_defi_pct': 10.17,
                             'tvl_change_1d_pct': 1.44,
                             'tvl_change_7d_pct': 6.63},
                            {'protocol': 'Silo V2',
                             'category': 'Lending',
                             'sonic_tvl_usd': 1298561.54,
                             'share_of_sonic_defi_pct': 6.48,
                             'tvl_change_1d_pct': 1.04,
                             'tvl_change_7d_pct': 1.76},
                            {'protocol': 'Shadow Exchange CLMM',
                             'category': 'Dexs',
                             'sonic_tvl_usd': 1254496.46,
                             'share_of_sonic_defi_pct': 6.26,
                             'tvl_change_1d_pct': 0.6,
                             'tvl_change_7d_pct': 1.51}]},
 'stablecoins': {'total_sonic_stablecoin_supply_usd': 58623122.38,
                 'total_change_1d_pct': 7.95,
                 'total_change_7d_pct': -8.37,
                 'total_change_30d_pct': -38.67,
                 'net_flow_7d_usd': -5353228.69,
                 'usdc_dominance_pct': 93.67,
                 'usdt_dominance_pct': 0.0,
                 'featured': {'USDC': 54911812.55,
                              'SCUSD': 327564.61,
                              'FRXUSD': 929518.79,
                              'USSD': 918681.37,
                              'FTUSD': 853441.78,
                              'USDA': 309748.13,
                              'DUSD': 211629.11,
                              'CRVUSD': 17458.02,
                              'MSUSD': 95186.05,
                              'SATUSD': 33487.98,
                              'EURC': 10170.97}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [{'project': 'trevee-earn',
                                      'symbol': 'WSTKSCUSD',
                                      'pool_meta': None,
                                      'pool_id': '4755c634-2e97-4547-be2b-0989e373cccb',
                                      'tvl_usd': 2945669.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': True,
                                      'il_risk': 'no'},
                                     {'project': 'beets-dex-v3',
                                      'symbol': 'BPT-VDUSD-VGUSDC-RE7SCUSD',
                                      'pool_meta': None,
                                      'pool_id': '0cede7ea-5fa4-4870-bd6e-677a9d88e572',
                                      'tvl_usd': 2769296.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': False,
                                      'il_risk': 'yes'},
                                     {'project': 'flying-tulip-lend',
                                      'symbol': 'STS',
                                      'pool_meta': None,
                                      'pool_id': 'bc090bb6-a338-5d76-ab16-fb24c092e0f5',
                                      'tvl_usd': 1102953.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': False,
                                      'il_risk': 'no'}]},
 'agent_brief': 'Sonic holds $9.8M TVL, #65 among 426 chains (0.016% of all DeFi TVL). Sonic stablecoin supply is '
                '$58.6M (+7.95% 1d, -8.37% 7d), signalling outflows; USDC dominance 93.67%, USDT dominance 0.0%. Beets '
                'LST leads Sonic DeFi with 14.55% share (top-3 38.28%, HHI 697.9, unconcentrated). No Sonic stablecoin '
                'pools with TVL >= $1M and positive APY are currently listed. Informational only; not financial '
                'advice.'}


SONIC_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/sonic-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Sonic ecosystem size and structure: live Sonic chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Sonic DeFi protocols by Sonic TVL (Beets, Spectra, Aave V3, "
            "Silo, Shadow Exchange and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, "
            "with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _SONIC_NO_PARAMS,
        "output_example": _SONIC_TVL_EXAMPLE,
        "tags": ["sonic", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/sonic-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Sonic stablecoin flows and yields: live Sonic stablecoin supply breakdown (USDC, "
            "scUSD, frxUSD, USSD, ftUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT "
            "dominance; top Sonic DeFi yield pools (Beets, Silo, Shadow, Aave V3, Pendle, Rings, Euler, Trevee and others, "
            "TVL >= $1M) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _SONIC_NO_PARAMS,
        "output_example": _SONIC_YS_EXAMPLE,
        "tags": ["sonic", "stablecoins", "yields", "flows"],
    },
    "/v1/sonic-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Sonic ecosystem call: structured agent brief combining the Sonic capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT dominance, and top Sonic yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _SONIC_NO_PARAMS,
        "output_example": _SONIC_BR_EXAMPLE,
        "tags": ["sonic", "ecosystem", "brief", "agent"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **SONIC_PRODUCTS}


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


@app.get("/v1/funding-arb")
async def v1_funding_arb(
    symbols: str | None = Query(None, description="Comma-separated base symbols, e.g. BTC,ETH"),
    min_venues: int = Query(2, ge=2, le=5),
    min_volume_usd: float = Query(1_000_000, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> JSONResponse:
    try:
        return JSONResponse(await funding_arb(symbols=symbols, min_venues=min_venues,
                                              min_volume_usd=min_volume_usd, limit=limit))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/defi-yields")
async def v1_defi_yields(
    chain: str = Query("Base"),
    min_tvl: float = Query(1_000_000, ge=0),
    stablecoin_only: bool = Query(False),
    limit: int = Query(20, ge=1, le=100),
    project: str | None = Query(None),
    exclude_outliers: bool = Query(True),
) -> JSONResponse:
    try:
        return JSONResponse(await defi_yields(chain=chain, min_tvl=min_tvl, stablecoin_only=stablecoin_only,
                                              limit=limit, project=project, exclude_outliers=exclude_outliers))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/yield-arb-snapshot")
async def v1_yield_arb_snapshot(
    limit: int = Query(10, ge=1, le=50),
    min_tvl: float = Query(1_000_000, ge=0),
) -> JSONResponse:
    try:
        return JSONResponse(await yield_arb_snapshot(limit=limit, min_tvl=min_tvl))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


async def _run_sonic(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/sonic-tvl-protocols")
async def v1_sonic_tvl_protocols() -> JSONResponse:
    return await _run_sonic(sonic_tvl_protocols())


@app.get("/v1/sonic-yields-stablecoins")
async def v1_sonic_yields_stablecoins() -> JSONResponse:
    return await _run_sonic(sonic_yields_stablecoins())


@app.get("/v1/sonic-ecosystem-brief")
async def v1_sonic_ecosystem_brief() -> JSONResponse:
    return await _run_sonic(sonic_ecosystem_brief())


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
        "sonic_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in SONIC_PRODUCTS.items()},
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
            "GET /v1/funding-arb?symbols=BTC,ETH&limit=20": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/defi-yields?chain=Base&min_tvl=1000000&stablecoin_only=false&limit=20": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/yield-arb-snapshot?limit=10": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Sonic Ecosystem Intel]" for path, p in SONIC_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
