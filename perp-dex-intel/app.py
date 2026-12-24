"""DeFi Perp DEX Volume, Open Interest & Funding Arbitrage Intel - x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""


from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from hypeeco import hyperliquid_ecosystem_brief, hyperliquid_tvl_protocols, hyperliquid_yields_stablecoins
from zoraeco import zora_ecosystem_brief, zora_tvl_protocols, zora_yields_stablecoins
from perp import hl_dydx_funding_arb, perp_dex_brief, perp_dex_leaders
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
DEFAULT_PUBLIC_BASE_URL = "https://perp-dex-intel.onrender.com"
PORT = int(os.getenv("PORT", "8421"))

SERVICE_NAME = "DeFi Perp DEX Volume, Open Interest & Funding Arbitrage Intel"
SERVICE_DESCRIPTION = (
    "x402-paid DeFi perpetual DEX intelligence for agents, from free public APIs: on-chain perp DEX volume leaders by 24h/7d/30d "
    "volume with market share, 1d/7d momentum, open interest and HHI concentration (DefiLlama derivatives volume when available, "
    "otherwise CoinGecko derivatives exchanges + 30d volume charts, with DefiLlama open interest); live Hyperliquid vs dYdX v4 "
    "perp funding (1h annualized), open interest, mark/oracle prices and 24h volume for matched symbols, with cross-DEX funding-arb "
    "spreads, recommended long/short venue legs, liquidity filters and single-venue cash-and-carry plays; plus a structured agent "
    "brief. No query parameters required. Pay per call in USDC on Base."
)

DATA_SOURCES = [
    "DefiLlama derivatives volume: https://api.llama.fi/overview/derivatives?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true (tried first; Pro-only on the free API as of 2026-12, falls back to CoinGecko)",
    "CoinGecko derivatives exchanges: https://api.coingecko.com/api/v3/derivatives/exchanges?per_page=250 (24h volume + OI for on-chain perp DEXs)",
    "CoinGecko exchange volume chart: https://api.coingecko.com/api/v3/exchanges/{id}/volume_chart?days=30 (7d/30d volume, momentum)",
    "DefiLlama open interest: https://api.llama.fi/overview/open-interest?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true",
    "Coinbase BTC/USD spot: https://api.coinbase.com/v2/prices/BTC-USD/spot (fallback CoinGecko simple price)",
    "Hyperliquid: POST https://api.hyperliquid.xyz/info with body type=metaAndAssetCtxs (funding, OI, mark price, 24h volume)",
    "dYdX v4 indexer: https://indexer.dydx.trade/v4/perpetualMarkets (nextFundingRate, OI, oracle price, 24h volume)",
]

_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_LD_EXAMPLE: dict = {'as_of': '2026-12-24T05:42:59+00:00',
 'sources_ok': ['btc_price', 'coingecko_derivatives', 'coingecko_volume_chart'],
 'upstream_errors': ['defillama_derivatives: HTTP 402 (DefiLlama Pro-only endpoint on the free API)'],
 'stale_cache': False,
 'stale_sources': [],
 'volume_basis': 'coingecko_derivatives_exchanges_fallback',
 'btc_usd': 47463.5,
 'btc_usd_source': 'coinbase',
 'venues_counted': 38,
 'totals': {'volume_24h_usd': 16116408464.0,
            'volume_7d_usd': 131845751544.0,
            'volume_30d_usd': 626596415399.0,
            'open_interest_usd': 9673903302.0},
 'concentration': {'leader': 'Hyperliquid',
                   'leader_share_pct': 36.5,
                   'top3_share_pct': 61.16,
                   'hhi_24h': 1777.0,
                   'hhi_label': 'moderately_concentrated'},
 'top_by_volume_24h': [{'rank': 1,
                        'perp_dex': 'Hyperliquid',
                        'coingecko_id': 'hyperliquid',
                        'volume_24h_usd': 5883263625.0,
                        'volume_7d_usd': 54297235607.0,
                        'volume_30d_usd': 275780974339.0,
                        'open_interest_usd': 5401763504.0,
                        'market_share_24h_pct': 36.5,
                        'market_share_7d_pct': 41.18,
                        'market_share_30d_pct': 44.01,
                        'momentum_1d_pct': 28.05,
                        'momentum_7d_pct': 6.93,
                        'perp_pairs': 374},
                       {'rank': 2,
                        'perp_dex': 'Variational Omni',
                        'coingecko_id': 'variational-omni',
                        'volume_24h_usd': 2190770396.0,
                        'volume_7d_usd': 15713003387.0,
                        'volume_30d_usd': 66168758625.0,
                        'open_interest_usd': 588710674.0,
                        'market_share_24h_pct': 13.59,
                        'market_share_7d_pct': 11.92,
                        'market_share_30d_pct': 10.56,
                        'momentum_1d_pct': 13.57,
                        'momentum_7d_pct': 9.09,
                        'perp_pairs': 613},
                       {'rank': 3,
                        'perp_dex': 'Lighter',
                        'coingecko_id': 'lighter',
                        'volume_24h_usd': 1782891860.0,
                        'volume_7d_usd': 13929905373.0,
                        'volume_30d_usd': 56175125964.0,
                        'open_interest_usd': 353104234.0,
                        'market_share_24h_pct': 11.06,
                        'market_share_7d_pct': 10.57,
                        'market_share_30d_pct': 8.97,
                        'momentum_1d_pct': 15.36,
                        'momentum_7d_pct': 31.9,
                        'perp_pairs': 208}],
 'top_by_volume_7d': [{'rank': 1,
                       'perp_dex': 'Hyperliquid',
                       'volume_7d_usd': 54297235607.0,
                       'market_share_7d_pct': 41.18},
                      {'rank': 2,
                       'perp_dex': 'Variational Omni',
                       'volume_7d_usd': 15713003387.0,
                       'market_share_7d_pct': 11.92},
                      {'rank': 3, 'perp_dex': 'Lighter', 'volume_7d_usd': 13929905373.0, 'market_share_7d_pct': 10.57}],
 'top_by_volume_30d': [{'rank': 1,
                        'perp_dex': 'Hyperliquid',
                        'volume_30d_usd': 275780974339.0,
                        'market_share_30d_pct': 44.01},
                       {'rank': 2,
                        'perp_dex': 'Variational Omni',
                        'volume_30d_usd': 66168758625.0,
                        'market_share_30d_pct': 10.56},
                       {'rank': 3,
                        'perp_dex': 'Lighter',
                        'volume_30d_usd': 56175125964.0,
                        'market_share_30d_pct': 8.97}],
 'momentum_1d_gainers': [{'perp_dex': 'SoDEX', 'momentum_1d_pct': 28.13},
                         {'perp_dex': 'Hyperliquid', 'momentum_1d_pct': 28.05},
                         {'perp_dex': 'Aster', 'momentum_1d_pct': 22.84}],
 'momentum_1d_losers': [{'perp_dex': 'Arcus', 'momentum_1d_pct': -36.35},
                        {'perp_dex': 'ApeX Omni', 'momentum_1d_pct': -13.19},
                        {'perp_dex': 'edgeX', 'momentum_1d_pct': -8.69}],
 'notes': ['DefiLlama /overview/derivatives is Pro-only on the free API (HTTP 402); volumes come from CoinGecko '
           'derivatives exchanges (BTC-denominated, converted at spot BTC/USD) for a curated list of on-chain perp '
           'DEXs. 7d/30d volumes sum CoinGecko daily volume_chart points (BTC) at current BTC/USD; 1d momentum '
           'compares the last two completed UTC days, 7d momentum compares the last 7 completed days with the prior 7.',
           'HHI = sum of squared 24h market-share percentages (0-10000): <1500 unconcentrated, 1500-2500 moderate, '
           '>2500 highly concentrated.',
           'Informational only; not financial advice.']}

_FA_EXAMPLE: dict = {'as_of': '2026-12-24T05:42:59+00:00',
 'sources_ok': ['dydx', 'hyperliquid'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'funding_interval': '1h on both venues; annualized = hourly rate x 24 x 365',
 'venues': {'hyperliquid': {'markets': 177,
                            'liquid_markets': 79,
                            'total_open_interest_usd': 6202000157.0,
                            'total_volume_24h_usd': 3558602987.0,
                            'median_funding_annualized_pct': 10.95,
                            'btc': {'funding_annualized_pct': 10.95,
                                    'price': 47510.0,
                                    'open_interest_usd': 2325777229.0},
                            'eth': {'funding_annualized_pct': 10.95,
                                    'price': 1539.6,
                                    'open_interest_usd': 1012941213.0}},
            'dydx_v4': {'markets': 20,
                        'liquid_markets': 2,
                        'total_open_interest_usd': 53934934.0,
                        'total_volume_24h_usd': 4396782.0,
                        'median_funding_annualized_pct': 0.0,
                        'btc': {'funding_annualized_pct': 59.511,
                                'price': 47480.89391,
                                'open_interest_usd': 23554816.0},
                        'eth': {'funding_annualized_pct': 19.825, 'price': 1538.4, 'open_interest_usd': 22349806.0}}},
 'liquidity_filter': {'min_open_interest_usd': 1000000.0,
                      'min_volume_24h_usd': 250000.0,
                      'rule': 'both legs must pass on cross-DEX arbs'},
 'matched_symbols': 20,
 'liquid_matched_symbols': 2,
 'cross_dex_funding_arb': [{'symbol': 'BTC',
                            'hyperliquid_market': 'BTC',
                            'hyperliquid_funding_1h_pct': 0.00125,
                            'hyperliquid_funding_annualized_pct': 10.95,
                            'dydx_funding_1h_pct': 0.006793,
                            'dydx_funding_annualized_pct': 59.511,
                            'spread_annualized_pct': -48.561,
                            'spread_annualized_bps': -4856.1,
                            'abs_spread_annualized_pct': 48.561,
                            'long_venue': 'Hyperliquid',
                            'short_venue': 'dYdX v4',
                            'hyperliquid_mark_price': 47510.0,
                            'dydx_oracle_price': 47480.89391,
                            'mark_price_diff_bps': 6.1,
                            'hyperliquid_open_interest_usd': 2325777229.0,
                            'dydx_open_interest_usd': 23554816.0,
                            'hyperliquid_volume_24h_usd': 1858740418.0,
                            'dydx_volume_24h_usd': 3062427.0,
                            'liquid': True},
                           {'symbol': 'ETH',
                            'hyperliquid_market': 'ETH',
                            'hyperliquid_funding_1h_pct': 0.00125,
                            'hyperliquid_funding_annualized_pct': 10.95,
                            'dydx_funding_1h_pct': 0.002263,
                            'dydx_funding_annualized_pct': 19.825,
                            'spread_annualized_pct': -8.875,
                            'spread_annualized_bps': -887.5,
                            'abs_spread_annualized_pct': 8.875,
                            'long_venue': 'Hyperliquid',
                            'short_venue': 'dYdX v4',
                            'hyperliquid_mark_price': 1539.6,
                            'dydx_oracle_price': 1538.4,
                            'mark_price_diff_bps': 7.8,
                            'hyperliquid_open_interest_usd': 1012941213.0,
                            'dydx_open_interest_usd': 22349806.0,
                            'hyperliquid_volume_24h_usd': 590355057.0,
                            'dydx_volume_24h_usd': 987897.0,
                            'liquid': True}],
 'cash_and_carry': [{'venue': 'Hyperliquid',
                     'symbol': 'INIT',
                     'funding_annualized_pct': -4380.0,
                     'funding_1h_pct': -0.5,
                     'strategy': 'long_perp_short_spot',
                     'carry_apr_pct': 4380.0,
                     'open_interest_usd': 1518236.0,
                     'volume_24h_usd': 7192631.0},
                    {'venue': 'Hyperliquid',
                     'symbol': 'MEME',
                     'funding_annualized_pct': -271.299,
                     'funding_1h_pct': -0.03097,
                     'strategy': 'long_perp_short_spot',
                     'carry_apr_pct': 271.299,
                     'open_interest_usd': 1016009.0,
                     'volume_24h_usd': 769726.0},
                    {'venue': 'Hyperliquid',
                     'symbol': 'WLFI',
                     'funding_annualized_pct': -145.287,
                     'funding_1h_pct': -0.016585,
                     'strategy': 'long_perp_short_spot',
                     'carry_apr_pct': 145.287,
                     'open_interest_usd': 5510069.0,
                     'volume_24h_usd': 4542700.0}],
 'positive_carry_count': 63,
 'negative_carry_count': 18,
 'notes': ['Cross-DEX arb: long the venue with the lower funding rate and short the venue with the higher funding '
           'rate; net APR = absolute annualized funding spread, before fees, slippage and borrow costs.',
           'Cash-and-carry: positive funding -> short perp / long spot collects funding; negative funding -> long perp '
           '/ short spot.',
           'Informational only; not financial advice.']}

_BR_EXAMPLE: dict = {'as_of': '2026-12-24T05:42:59+00:00',
 'sources_ok': ['btc_price', 'coingecko_derivatives', 'coingecko_volume_chart'],
 'upstream_errors': ['defillama_derivatives: HTTP 402 (DefiLlama Pro-only endpoint on the free API)'],
 'stale_cache': False,
 'stale_sources': [],
 'regime': 'perp_liquidity_competitive_with_funding_dislocation',
 'volume_leaders': {'volume_basis': 'coingecko_derivatives_exchanges_fallback',
                    'totals': {'volume_24h_usd': 16116408464.0,
                               'volume_7d_usd': 131845751544.0,
                               'volume_30d_usd': 626596415399.0,
                               'open_interest_usd': 9673903302.0},
                    'concentration': {'leader': 'Hyperliquid',
                                      'leader_share_pct': 36.5,
                                      'top3_share_pct': 61.16,
                                      'hhi_24h': 1777.0,
                                      'hhi_label': 'moderately_concentrated'},
                    'top_by_volume_24h': [{'rank': 1,
                                           'perp_dex': 'Hyperliquid',
                                           'coingecko_id': 'hyperliquid',
                                           'volume_24h_usd': 5883263625.0,
                                           'volume_7d_usd': 54297235607.0,
                                           'volume_30d_usd': 275780974339.0,
                                           'open_interest_usd': 5401763504.0,
                                           'market_share_24h_pct': 36.5,
                                           'market_share_7d_pct': 41.18,
                                           'market_share_30d_pct': 44.01,
                                           'momentum_1d_pct': 28.05,
                                           'momentum_7d_pct': 6.93,
                                           'perp_pairs': 374},
                                          {'rank': 2,
                                           'perp_dex': 'Variational Omni',
                                           'coingecko_id': 'variational-omni',
                                           'volume_24h_usd': 2190770396.0,
                                           'volume_7d_usd': 15713003387.0,
                                           'volume_30d_usd': 66168758625.0,
                                           'open_interest_usd': 588710674.0,
                                           'market_share_24h_pct': 13.59,
                                           'market_share_7d_pct': 11.92,
                                           'market_share_30d_pct': 10.56,
                                           'momentum_1d_pct': 13.57,
                                           'momentum_7d_pct': 9.09,
                                           'perp_pairs': 613},
                                          {'rank': 3,
                                           'perp_dex': 'Lighter',
                                           'coingecko_id': 'lighter',
                                           'volume_24h_usd': 1782891860.0,
                                           'volume_7d_usd': 13929905373.0,
                                           'volume_30d_usd': 56175125964.0,
                                           'open_interest_usd': 353104234.0,
                                           'market_share_24h_pct': 11.06,
                                           'market_share_7d_pct': 10.57,
                                           'market_share_30d_pct': 8.97,
                                           'momentum_1d_pct': 15.36,
                                           'momentum_7d_pct': 31.9,
                                           'perp_pairs': 208}],
                    'top_by_volume_7d': [{'rank': 1,
                                          'perp_dex': 'Hyperliquid',
                                          'volume_7d_usd': 54297235607.0,
                                          'market_share_7d_pct': 41.18},
                                         {'rank': 2,
                                          'perp_dex': 'Variational Omni',
                                          'volume_7d_usd': 15713003387.0,
                                          'market_share_7d_pct': 11.92},
                                         {'rank': 3,
                                          'perp_dex': 'Lighter',
                                          'volume_7d_usd': 13929905373.0,
                                          'market_share_7d_pct': 10.57}]},
 'top_cross_dex_funding_arbs': [{'symbol': 'BTC',
                                 'long_venue': 'Hyperliquid',
                                 'short_venue': 'dYdX v4',
                                 'abs_spread_annualized_pct': 48.561,
                                 'spread_annualized_bps': -4856.1,
                                 'hyperliquid_funding_annualized_pct': 10.95,
                                 'dydx_funding_annualized_pct': 59.511,
                                 'hyperliquid_open_interest_usd': 2325777229.0,
                                 'dydx_open_interest_usd': 23554816.0},
                                {'symbol': 'ETH',
                                 'long_venue': 'Hyperliquid',
                                 'short_venue': 'dYdX v4',
                                 'abs_spread_annualized_pct': 8.875,
                                 'spread_annualized_bps': -887.5,
                                 'hyperliquid_funding_annualized_pct': 10.95,
                                 'dydx_funding_annualized_pct': 19.825,
                                 'hyperliquid_open_interest_usd': 1012941213.0,
                                 'dydx_open_interest_usd': 22349806.0}],
 'top_cash_and_carry': [{'venue': 'Hyperliquid',
                         'symbol': 'INIT',
                         'funding_annualized_pct': -4380.0,
                         'funding_1h_pct': -0.5,
                         'strategy': 'long_perp_short_spot',
                         'carry_apr_pct': 4380.0,
                         'open_interest_usd': 1518236.0,
                         'volume_24h_usd': 7192631.0},
                        {'venue': 'Hyperliquid',
                         'symbol': 'MEME',
                         'funding_annualized_pct': -271.299,
                         'funding_1h_pct': -0.03097,
                         'strategy': 'long_perp_short_spot',
                         'carry_apr_pct': 271.299,
                         'open_interest_usd': 1016009.0,
                         'volume_24h_usd': 769726.0},
                        {'venue': 'Hyperliquid',
                         'symbol': 'WLFI',
                         'funding_annualized_pct': -145.287,
                         'funding_1h_pct': -0.016585,
                         'strategy': 'long_perp_short_spot',
                         'carry_apr_pct': 145.287,
                         'open_interest_usd': 5510069.0,
                         'volume_24h_usd': 4542700.0}],
 'venue_funding_summary': {'hyperliquid': {'markets': 177,
                                           'liquid_markets': 79,
                                           'total_open_interest_usd': 6202000157.0,
                                           'total_volume_24h_usd': 3558602987.0,
                                           'median_funding_annualized_pct': 10.95,
                                           'btc': {'funding_annualized_pct': 10.95,
                                                   'price': 47510.0,
                                                   'open_interest_usd': 2325777229.0},
                                           'eth': {'funding_annualized_pct': 10.95,
                                                   'price': 1539.6,
                                                   'open_interest_usd': 1012941213.0}},
                           'dydx_v4': {'markets': 20,
                                       'liquid_markets': 2,
                                       'total_open_interest_usd': 53934934.0,
                                       'total_volume_24h_usd': 4396782.0,
                                       'median_funding_annualized_pct': 0.0,
                                       'btc': {'funding_annualized_pct': 59.511,
                                               'price': 47480.89391,
                                               'open_interest_usd': 23554816.0},
                                       'eth': {'funding_annualized_pct': 19.825,
                                               'price': 1538.4,
                                               'open_interest_usd': 22349806.0}}},
 'liquidity_filter': {'min_open_interest_usd': 1000000.0,
                      'min_volume_24h_usd': 250000.0,
                      'rule': 'both legs must pass on cross-DEX arbs'},
 'notes': ['Net APR is gross of fees, slippage, borrow and venue risk.', 'Informational only; not financial advice.'],
 'agent_brief': 'On-chain perp DEX 24h volume totals $16.12B across 38 venues; Hyperliquid leads with 36.5% share, '
                'top-3 share 61.16%, HHI 1777 (moderately_concentrated). Top cross-DEX funding arb: BTC long '
                'Hyperliquid / short dYdX v4 for 48.561% annualized spread (2 liquid matched pairs). Top single-venue '
                'cash-and-carry: INIT on Hyperliquid (long_perp_short_spot) at 4380.0% annualized funding. '
                'Informational only; not financial advice.'}


PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/perp-dex-leaders": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need on-chain perp DEX market structure: live top perpetual DEXs by 24h, 7d and 30d volume (USD), "
            "market share %, 1d/7d volume momentum %, open interest, and HHI concentration / leader share / top-3 share. "
            "sources_ok / upstream_errors report fallbacks. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _LD_EXAMPLE,
        "tags": ["defi", "perp-dex", "derivatives", "volume", "open-interest", "market-share"],
    },
    "/v1/hl-dydx-funding-arb": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live perp funding arbitrage data: Hyperliquid vs dYdX v4 funding rates (1h, annualized %), "
            "open interest (USD), mark/oracle prices and 24h volume for matched symbols (BTC, ETH, SOL, LINK, AAVE, UNI, AVAX, DOGE...), "
            "annualized funding spread (bps and %), recommended long_venue / short_venue legs, top cross-DEX funding arbs and "
            "single-venue cash-and-carry plays filtered by minimum OI and volume. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _FA_EXAMPLE,
        "tags": ["defi", "perp-dex", "funding-rate", "arbitrage", "hyperliquid", "dydx"],
    },
    "/v1/perp-dex-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a perp DEX market call: structured agent brief combining perp DEX volume leaders and liquidity "
            "concentration (HHI + leader share), top cross-DEX funding-arb trades (long/short legs + net annualized APR), top "
            "single-venue cash-and-carry funding plays, a regime label, and a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _BR_EXAMPLE,
        "tags": ["defi", "perp-dex", "funding-rate", "arbitrage", "brief", "agent"],
    },
}


# --- Milestone #36: Hyperliquid Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped) so each Bazaar extension stays under PayAI's
# discovery size limit; the live paid responses are unchanged and return full lists.
_HL_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_HL_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T08:55:59+00:00',
 'chain': 'Hyperliquid L1',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'hyperliquid_chain': {'hyperliquid_tvl_usd': 2323600472.28,
                       'global_tvl_rank': 6,
                       'chains_ranked': 426,
                       'all_chains_tvl_usd': 60082828898.76,
                       'share_of_all_defi_tvl_pct': 3.867,
                       'chains_ranked_above': [{'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                               {'chain': 'BSC', 'tvl_usd': 3642316313.66}],
                       'chains_ranked_below': [{'chain': 'Arbitrum', 'tvl_usd': 1091225892.65},
                                               {'chain': 'Robinhood Chain', 'tvl_usd': 989916029.02}],
                       'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.46},
                                       {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492732.58},
                                       {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                                       {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                       {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'hyperliquid_defi': {'hyperliquid_defi_protocols_count': 187,
                      'sum_hyperliquid_defi_protocol_tvl_usd': 3357060538.95,
                      'top_protocols': [{'rank': 1,
                                         'protocol': 'Hyperliquid Earn',
                                         'slug': 'hyperliquid-earn',
                                         'category': 'Lending',
                                         'parent_protocol': 'parent#hyperliquid',
                                         'hyperliquid_tvl_usd': 1553842796.91,
                                         'share_of_hyperliquid_defi_pct': 46.29,
                                         'tvl_change_1d_pct': 1.03,
                                         'tvl_change_7d_pct': 1.98,
                                         'overlaps_underlying': False},
                                        {'rank': 2,
                                         'protocol': 'Kinetiq kHYPE',
                                         'slug': 'kinetiq-khype',
                                         'category': 'Liquid Staking',
                                         'parent_protocol': 'parent#kinetiq',
                                         'hyperliquid_tvl_usd': 604978197.23,
                                         'share_of_hyperliquid_defi_pct': 18.02,
                                         'tvl_change_1d_pct': 4.54,
                                         'tvl_change_7d_pct': 5.55,
                                         'overlaps_underlying': False},
                                        {'rank': 3,
                                         'protocol': 'HyperLend Pooled',
                                         'slug': 'hyperlend-pooled',
                                         'category': 'Lending',
                                         'parent_protocol': 'parent#hyperlend',
                                         'hyperliquid_tvl_usd': 242457826.44,
                                         'share_of_hyperliquid_defi_pct': 7.22,
                                         'tvl_change_1d_pct': 4.23,
                                         'tvl_change_7d_pct': 6.42,
                                         'overlaps_underlying': False},
                                        {'rank': 4,
                                         'protocol': 'stHYPE',
                                         'slug': 'sthype',
                                         'category': 'Liquid Staking',
                                         'parent_protocol': 'parent#valantis',
                                         'hyperliquid_tvl_usd': 154857825.25,
                                         'share_of_hyperliquid_defi_pct': 4.61,
                                         'tvl_change_1d_pct': 5.9,
                                         'tvl_change_7d_pct': 7.72,
                                         'overlaps_underlying': False},
                                        {'rank': 5,
                                         'protocol': 'Hyperliquid HLP',
                                         'slug': 'hyperliquid-hlp',
                                         'category': 'Derivatives',
                                         'parent_protocol': 'parent#hyperliquid',
                                         'hyperliquid_tvl_usd': 136543781.69,
                                         'share_of_hyperliquid_defi_pct': 4.07,
                                         'tvl_change_1d_pct': 0.1,
                                         'tvl_change_7d_pct': 0.41,
                                         'overlaps_underlying': False},
                                        {'rank': 6,
                                         'protocol': 'Hyperliquid Spot Orderbook',
                                         'slug': 'hyperliquid-spot-orderbook',
                                         'category': 'Dexs',
                                         'parent_protocol': 'parent#hyperliquid',
                                         'hyperliquid_tvl_usd': 123706586.99,
                                         'share_of_hyperliquid_defi_pct': 3.68,
                                         'tvl_change_1d_pct': 7.66,
                                         'tvl_change_7d_pct': -0.34,
                                         'overlaps_underlying': False},
                                        {'rank': 7,
                                         'protocol': 'Morpho Blue',
                                         'slug': 'morpho-blue',
                                         'category': 'Lending',
                                         'parent_protocol': 'parent#morpho',
                                         'hyperliquid_tvl_usd': 123697627.89,
                                         'share_of_hyperliquid_defi_pct': 3.68,
                                         'tvl_change_1d_pct': 0.2,
                                         'tvl_change_7d_pct': 3.79,
                                         'overlaps_underlying': False},
                                        {'rank': 8,
                                         'protocol': 'Rysk V12',
                                         'slug': 'rysk-v12',
                                         'category': 'Options Vault',
                                         'parent_protocol': 'parent#rysk-finance',
                                         'hyperliquid_tvl_usd': 37365048.12,
                                         'share_of_hyperliquid_defi_pct': 1.11,
                                         'tvl_change_1d_pct': 5.06,
                                         'tvl_change_7d_pct': 9.11,
                                         'overlaps_underlying': False}],
                      'concentration': {'hhi': 2591.8,
                                        'hhi_label': 'highly_concentrated',
                                        'top3_share_pct': 71.53,
                                        'leader': 'Hyperliquid Earn',
                                        'leader_share_pct': 46.29,
                                        'basis': 'share of summed Hyperliquid TVL across DeFi protocols (excludes '
                                                 'CEX/Bridge categories)'},
                      'tvl_weighted_change_1d_pct': 2.4,
                      'tvl_weighted_change_7d_pct': 3.28,
                      'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                     'momentum proxy.',
                      'category_breakdown': [{'category': 'Lending',
                                              'hyperliquid_tvl_usd': 1926564519.34,
                                              'share_pct': 57.39},
                                             {'category': 'Liquid Staking',
                                              'hyperliquid_tvl_usd': 813660002.01,
                                              'share_pct': 24.24},
                                             {'category': 'Dexs',
                                              'hyperliquid_tvl_usd': 192863077.18,
                                              'share_pct': 5.74},
                                             {'category': 'Derivatives',
                                              'hyperliquid_tvl_usd': 156176080.31,
                                              'share_pct': 4.65},
                                             {'category': 'Onchain Capital Allocator',
                                              'hyperliquid_tvl_usd': 84600949.83,
                                              'share_pct': 2.52},
                                             {'category': 'Yield Aggregator',
                                              'hyperliquid_tvl_usd': 44653953.51,
                                              'share_pct': 1.33}],
                      'non_defi_context': [{'protocol': 'Hyperliquid Bridge',
                                            'category': 'Bridge',
                                            'hyperliquid_tvl_usd': 5381145017.1},
                                           {'protocol': 'Binance CEX',
                                            'category': 'CEX',
                                            'hyperliquid_tvl_usd': 286315071.44},
                                           {'protocol': 'Bybit',
                                            'category': 'CEX',
                                            'hyperliquid_tvl_usd': 208219350.67}]},
 'summary': 'Hyperliquid chain TVL is $2.32B, rank #6 of 426 chains (3.867% of all-chain DeFi TVL). Top Hyperliquid '
            'DeFi protocols: Hyperliquid Earn $1.55B, Kinetiq kHYPE $605.0M, HyperLend Pooled $242.5M. Top-3 share '
            '71.53%, HHI 2591.8 (highly_concentrated); TVL-weighted protocol change +2.40% 1d / +3.28% 7d.'}

_HL_YS_EXAMPLE: dict = {'as_of': '2026-12-24T08:56:00+00:00',
 'chain': 'Hyperliquid L1',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'hyperliquid_stablecoins': {'total_hyperliquid_stablecoin_supply_usd': 5665691903.75,
                             'total_change_1d_pct': -0.64,
                             'total_change_7d_pct': 1.2,
                             'total_change_30d_pct': -3.86,
                             'net_flow_1d_usd': -36379972.06,
                             'net_flow_7d_usd': 67204783.23,
                             'net_flow_30d_usd': -227719962.75,
                             'usd_pegged_supply_usd': 5665546369.26,
                             'stablecoins_tracked': 21,
                             'usdc_dominance_pct': 98.92,
                             'usdt_dominance_pct': 0.73,
                             'dominance_note': 'USDC includes USDC.e (bridged) if listed separately; USDT includes '
                                               'USDT0 if listed separately.',
                             'featured': {'USDC': 5604313690.24,
                                          'USDT': 41496864.69,
                                          'USDE': 5386949.4,
                                          'FEUSD': 5222646.27,
                                          'USDH': 4317904.33,
                                          'USDM': 1833447.28,
                                          'BEATUSD': 974781.48,
                                          'USDG': 940726.28,
                                          'USDP': 292649.42,
                                          'M': 290165.98,
                                          'KEI': 200431.39,
                                          'USDV': 119490.35,
                                          'USDXL': 100501.12,
                                          'FRXUSD': 43049.39,
                                          'USH': 12045.93},
                             'top_stablecoins': [{'symbol': 'USDC',
                                                  'name': 'USD Coin',
                                                  'peg_type': 'peggedUSD',
                                                  'price_usd': 0.99981383675,
                                                  'supply_usd': 5604313690.24,
                                                  'share_pct': 98.92,
                                                  'change_1d_pct': -0.65,
                                                  'change_7d_pct': 1.18,
                                                  'change_30d_pct': -3.67},
                                                 {'symbol': 'USDT',
                                                  'name': 'Tether',
                                                  'peg_type': 'peggedUSD',
                                                  'price_usd': 0.99884,
                                                  'supply_usd': 41496864.69,
                                                  'share_pct': 0.73,
                                                  'change_1d_pct': 0.92,
                                                  'change_7d_pct': 4.05,
                                                  'change_30d_pct': -18.21},
                                                 {'symbol': 'USDe',
                                                  'name': 'Ethena USDe',
                                                  'peg_type': 'peggedUSD',
                                                  'price_usd': 0.9996240599999999,
                                                  'supply_usd': 5386949.4,
                                                  'share_pct': 0.1,
                                                  'change_1d_pct': 0.0,
                                                  'change_7d_pct': -3.75,
                                                  'change_30d_pct': -10.86}],
                             'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'hyperliquid_yields': {'min_pool_tvl_usd': 1000000.0,
                        'hyperliquid_pools_total': 418,
                        'hyperliquid_pools_above_min_tvl': 69,
                        'top_pools_by_tvl': [{'project': 'hyperliquid-earn',
                                              'symbol': 'HYPE',
                                              'pool_meta': None,
                                              'pool_id': 'db58e292-3f7b-58d0-901c-d24bf9c55439',
                                              'tvl_usd': 1144988651.0,
                                              'apy_pct': 0.0,
                                              'apy_base_pct': 0.0,
                                              'apy_reward_pct': None,
                                              'apy_mean_30d_pct': 0.0,
                                              'stablecoin': False,
                                              'il_risk': 'no'},
                                             {'project': 'kinetiq-khype',
                                              'symbol': 'KHYPE',
                                              'pool_meta': None,
                                              'pool_id': '9f25a954-db87-4bb2-a8b2-4be0b843a44c',
                                              'tvl_usd': 593782949.0,
                                              'apy_pct': 1.838,
                                              'apy_base_pct': 1.838,
                                              'apy_reward_pct': None,
                                              'apy_mean_30d_pct': 1.955,
                                              'stablecoin': False,
                                              'il_risk': 'no'},
                                             {'project': 'hyperliquid-earn',
                                              'symbol': 'UBTC',
                                              'pool_meta': None,
                                              'pool_id': '633c679d-8a54-592f-98ad-0c62505c1169',
                                              'tvl_usd': 204573901.0,
                                              'apy_pct': 0.0,
                                              'apy_base_pct': 0.0,
                                              'apy_reward_pct': None,
                                              'apy_mean_30d_pct': 0.0,
                                              'stablecoin': False,
                                              'il_risk': 'no'}],
                        'top_stablecoin_pools_by_apy': [{'project': 'growihf',
                                                         'symbol': 'USDC',
                                                         'pool_meta': 'Hyperliquid Vault',
                                                         'pool_id': '90c0b5b5-6e92-47b8-b644-fcb4a4a0d708',
                                                         'tvl_usd': 7774233.0,
                                                         'apy_pct': 98.602,
                                                         'apy_base_pct': None,
                                                         'apy_reward_pct': None,
                                                         'apy_mean_30d_pct': 295.563,
                                                         'stablecoin': True,
                                                         'il_risk': 'no'},
                                                        {'project': 'liminal-basis',
                                                         'symbol': 'LIMUSD',
                                                         'pool_meta': 'Diversified Hyperliquid yield',
                                                         'pool_id': '835f689d-0339-51e7-b2a2-e96652e2dbeb',
                                                         'tvl_usd': 11688126.0,
                                                         'apy_pct': 10.306,
                                                         'apy_base_pct': 10.306,
                                                         'apy_reward_pct': None,
                                                         'apy_mean_30d_pct': 10.254,
                                                         'stablecoin': True,
                                                         'il_risk': 'no'},
                                                        {'project': 'morpho-blue',
                                                         'symbol': 'FEUSDC',
                                                         'pool_meta': None,
                                                         'pool_id': '8622e84a-794b-4b68-aad2-a6a2e0e0d2c7',
                                                         'tvl_usd': 2321933.0,
                                                         'apy_pct': 9.658,
                                                         'apy_base_pct': 9.658,
                                                         'apy_reward_pct': None,
                                                         'apy_mean_30d_pct': 5.853,
                                                         'stablecoin': True,
                                                         'il_risk': 'no'}],
                        'tvl_weighted_stablecoin_apy_pct': 7.186,
                        'best_stablecoin_pool': {'project': 'growihf',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'Hyperliquid Vault',
                                                 'pool_id': '90c0b5b5-6e92-47b8-b644-fcb4a4a0d708',
                                                 'tvl_usd': 7774233.0,
                                                 'apy_pct': 98.602,
                                                 'apy_base_pct': None,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 295.563,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                        'projects': [{'project': 'hyperliquid-earn',
                                      'pools_above_min_tvl': 4,
                                      'tvl_usd': 1554806634.0,
                                      'best_stable_apy_pct': 2.97},
                                     {'project': 'kinetiq-khype',
                                      'pools_above_min_tvl': 2,
                                      'tvl_usd': 604494197.0,
                                      'best_stable_apy_pct': None},
                                     {'project': 'hyperlend-pooled',
                                      'pools_above_min_tvl': 7,
                                      'tvl_usd': 241532094.0,
                                      'best_stable_apy_pct': 6.825}]},
 'summary': 'Hyperliquid stablecoin supply $5.67B (-0.64% 1d, +1.20% 7d, -3.86% 30d; 7d net flow $67.2M); USDC '
            'dominance 98.92%, USDT dominance 0.73%. Featured: USDC $5.60B, USDT $41.5M, USDE $5.4M, FEUSD $5.2M, USDH '
            '$4.3M, USDM $1.8M, BEATUSD $974.8k, USDG $940.7k, USDP $292.6k, M $290.2k, KEI $200.4k, USDV $119.5k, '
            'USDXL $100.5k, FRXUSD $43.0k, USH $12.0k. 69 Hyperliquid pools with TVL >= $1M; TVL-weighted stablecoin '
            'APY 7.186%; best stablecoin pool growihf USDC at 98.602% APY ($7.8M).'}

_HL_BR_EXAMPLE: dict = {'as_of': '2026-12-24T08:56:00+00:00',
 'chain': 'Hyperliquid L1',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 5665691903.75,
                   'stablecoin_change_1d_pct': -0.64,
                   'stablecoin_change_7d_pct': 1.2,
                   'stablecoin_change_30d_pct': -3.86,
                   'net_flow_7d_usd': 67204783.23,
                   'protocol_tvl_weighted_change_7d_pct': 3.28,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'hyperliquid_chain': {'hyperliquid_tvl_usd': 2323600472.28,
                       'global_tvl_rank': 6,
                       'chains_ranked': 426,
                       'all_chains_tvl_usd': 60082828898.76,
                       'share_of_all_defi_tvl_pct': 3.867,
                       'chains_ranked_above': [{'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                               {'chain': 'BSC', 'tvl_usd': 3642316313.66}],
                       'chains_ranked_below': [{'chain': 'Arbitrum', 'tvl_usd': 1091225892.65},
                                               {'chain': 'Robinhood Chain', 'tvl_usd': 989916029.02}],
                       'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.46},
                                       {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492732.58},
                                       {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                                       {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                       {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'top_protocols': {'leader': 'Hyperliquid Earn',
                   'leader_share_pct': 46.29,
                   'top3_share_pct': 71.53,
                   'hhi': 2591.8,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'Hyperliquid Earn',
                             'category': 'Lending',
                             'hyperliquid_tvl_usd': 1553842796.91,
                             'share_of_hyperliquid_defi_pct': 46.29,
                             'tvl_change_1d_pct': 1.03,
                             'tvl_change_7d_pct': 1.98},
                            {'protocol': 'Kinetiq kHYPE',
                             'category': 'Liquid Staking',
                             'hyperliquid_tvl_usd': 604978197.23,
                             'share_of_hyperliquid_defi_pct': 18.02,
                             'tvl_change_1d_pct': 4.54,
                             'tvl_change_7d_pct': 5.55},
                            {'protocol': 'HyperLend Pooled',
                             'category': 'Lending',
                             'hyperliquid_tvl_usd': 242457826.44,
                             'share_of_hyperliquid_defi_pct': 7.22,
                             'tvl_change_1d_pct': 4.23,
                             'tvl_change_7d_pct': 6.42},
                            {'protocol': 'stHYPE',
                             'category': 'Liquid Staking',
                             'hyperliquid_tvl_usd': 154857825.25,
                             'share_of_hyperliquid_defi_pct': 4.61,
                             'tvl_change_1d_pct': 5.9,
                             'tvl_change_7d_pct': 7.72},
                            {'protocol': 'Hyperliquid HLP',
                             'category': 'Derivatives',
                             'hyperliquid_tvl_usd': 136543781.69,
                             'share_of_hyperliquid_defi_pct': 4.07,
                             'tvl_change_1d_pct': 0.1,
                             'tvl_change_7d_pct': 0.41}]},
 'stablecoins': {'total_hyperliquid_stablecoin_supply_usd': 5665691903.75,
                 'total_change_1d_pct': -0.64,
                 'total_change_7d_pct': 1.2,
                 'total_change_30d_pct': -3.86,
                 'net_flow_7d_usd': 67204783.23,
                 'usdc_dominance_pct': 98.92,
                 'usdt_dominance_pct': 0.73,
                 'featured': {'USDC': 5604313690.24,
                              'USDT': 41496864.69,
                              'USDE': 5386949.4,
                              'FEUSD': 5222646.27,
                              'USDH': 4317904.33,
                              'USDM': 1833447.28,
                              'BEATUSD': 974781.48,
                              'USDG': 940726.28,
                              'USDP': 292649.42,
                              'M': 290165.98,
                              'KEI': 200431.39,
                              'USDV': 119490.35,
                              'USDXL': 100501.12,
                              'FRXUSD': 43049.39,
                              'USH': 12045.93}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 7.186,
                'best_stablecoin_pool': {'project': 'growihf',
                                         'symbol': 'USDC',
                                         'pool_meta': 'Hyperliquid Vault',
                                         'pool_id': '90c0b5b5-6e92-47b8-b644-fcb4a4a0d708',
                                         'tvl_usd': 7774233.0,
                                         'apy_pct': 98.602,
                                         'apy_base_pct': None,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 295.563,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'growihf',
                                                 'symbol': 'USDC',
                                                 'pool_meta': 'Hyperliquid Vault',
                                                 'pool_id': '90c0b5b5-6e92-47b8-b644-fcb4a4a0d708',
                                                 'tvl_usd': 7774233.0,
                                                 'apy_pct': 98.602,
                                                 'apy_base_pct': None,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 295.563,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'liminal-basis',
                                                 'symbol': 'LIMUSD',
                                                 'pool_meta': 'Diversified Hyperliquid yield',
                                                 'pool_id': '835f689d-0339-51e7-b2a2-e96652e2dbeb',
                                                 'tvl_usd': 11688126.0,
                                                 'apy_pct': 10.306,
                                                 'apy_base_pct': 10.306,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 10.254,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'hyperliquid-earn',
                                      'symbol': 'HYPE',
                                      'pool_meta': None,
                                      'pool_id': 'db58e292-3f7b-58d0-901c-d24bf9c55439',
                                      'tvl_usd': 1144988651.0,
                                      'apy_pct': 0.0,
                                      'apy_base_pct': 0.0,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.0,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'kinetiq-khype',
                                      'symbol': 'KHYPE',
                                      'pool_meta': None,
                                      'pool_id': '9f25a954-db87-4bb2-a8b2-4be0b843a44c',
                                      'tvl_usd': 593782949.0,
                                      'apy_pct': 1.838,
                                      'apy_base_pct': 1.838,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 1.955,
                                      'stablecoin': False,
                                      'il_risk': 'no'}]},
 'agent_brief': 'Hyperliquid holds $2.32B TVL, #6 among 426 chains (3.867% of all DeFi TVL). Hyperliquid stablecoin '
                'supply is $5.67B (-0.64% 1d, +1.20% 7d), signalling inflows; USDC dominance 98.92%, USDT dominance '
                '0.73%. Hyperliquid Earn leads Hyperliquid DeFi with 46.29% share (top-3 71.53%, HHI 2591.8, '
                'highly_concentrated). TVL-weighted Hyperliquid stablecoin APY is 7.186%, with growihf USDC best at '
                '98.602% ($7.8M TVL). Informational only; not financial advice.'}


HL_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/hyperliquid-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Hyperliquid ecosystem size and structure: live Hyperliquid L1 chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Hyperliquid DeFi protocols by Hyperliquid TVL (Hyperliquid Earn, "
            "Kinetiq kHYPE, HyperLend Pooled, stHYPE, Hyperliquid HLP, Morpho Blue and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, "
            "with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _HL_NO_PARAMS,
        "output_example": _HL_TVL_EXAMPLE,
        "tags": ["hyperliquid", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/hyperliquid-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Hyperliquid stablecoin flows and yields: live Hyperliquid stablecoin supply breakdown (USDC, "
            "USDT, USDe, feUSD, USDH and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT "
            "dominance; top Hyperliquid DeFi yield pools (Hyperliquid Earn, Kinetiq, HyperLend, stHYPE, HLP, Morpho, Felix and others, "
            "TVL >= $1M) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _HL_NO_PARAMS,
        "output_example": _HL_YS_EXAMPLE,
        "tags": ["hyperliquid", "stablecoins", "yields", "flows"],
    },
    "/v1/hyperliquid-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Hyperliquid ecosystem call: structured agent brief combining the Hyperliquid capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT dominance, and top Hyperliquid yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _HL_NO_PARAMS,
        "output_example": _HL_BR_EXAMPLE,
        "tags": ["hyperliquid", "ecosystem", "brief", "agent"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **HL_PRODUCTS}

# --- Milestone #66: Zora Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24 (full payloads; compact JSON is under 4KB each, well under
# PayAI's 5KB output.example limit).
# DefiLlama chain key is "Zora" on /v2/chains, protocols chainTvls and stablecoins chainCirculating. DefiLlama yields
# /pools currently lists no Zora chain, so Zora yields are reported as valid empty data with an explicit data_note.
_ZORA_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}
_ZORA_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T15:29:54+00:00',
 'chain': 'Zora',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'zora_chain': {'zora_tvl_usd': 35500.95,
                'global_tvl_rank': 208,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60818784998.98,
                'share_of_all_defi_tvl_pct': 0.0,
                'chains_ranked_above': [{'chain': 'Lens', 'tvl_usd': 37009.46},
                                        {'chain': 'Eclipse', 'tvl_usd': 36152.74}],
                'chains_ranked_below': [{'chain': 'EnergyWeb', 'tvl_usd': 34122.68},
                                        {'chain': 'Chromia', 'tvl_usd': 32319.85}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33359252456.96},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4172084243.39},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4105541565.05},
                                {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3991719666.29},
                                {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3709353144.44}],
                'chains_with_positive_tvl': 276,
                'rank_note': None,
                'chain_key_note': 'DefiLlama chain key "Zora" verified live on /v2/chains, protocols chainTvls, and '
                                  'stablecoins chainCirculating; DefiLlama yields /pools currently lists no Zora '
                                  'chain.'},
 'zora_defi': {'zora_defi_protocols_count': 7,
               'zora_protocols_listed_by_defillama': 9,
               'data_note': None,
               'sum_zora_defi_protocol_tvl_usd': 35501.44,
               'top_protocols': [{'rank': 1,
                                  'protocol': 'Uniswap V2',
                                  'slug': 'uniswap-v2',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#uniswap',
                                  'zora_tvl_usd': 18523.47,
                                  'share_of_zora_defi_pct': 52.18,
                                  'tvl_change_1d_pct': 2.83,
                                  'tvl_change_7d_pct': 8.43,
                                  'overlaps_underlying': False},
                                 {'rank': 2,
                                  'protocol': 'Mint Club V2',
                                  'slug': 'mint-club-v2',
                                  'category': 'Launchpad',
                                  'parent_protocol': 'parent#mint-club',
                                  'zora_tvl_usd': 11842.26,
                                  'share_of_zora_defi_pct': 33.36,
                                  'tvl_change_1d_pct': 2.8,
                                  'tvl_change_7d_pct': -1.47,
                                  'overlaps_underlying': False},
                                 {'rank': 3,
                                  'protocol': 'FeeFree',
                                  'slug': 'feefree',
                                  'category': 'Dexs',
                                  'parent_protocol': None,
                                  'zora_tvl_usd': 4701.4,
                                  'share_of_zora_defi_pct': 13.24,
                                  'tvl_change_1d_pct': 1.45,
                                  'tvl_change_7d_pct': 5.56,
                                  'overlaps_underlying': False},
                                 {'rank': 4,
                                  'protocol': 'Uniswap V4',
                                  'slug': 'uniswap-v4',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#uniswap',
                                  'zora_tvl_usd': 380.71,
                                  'share_of_zora_defi_pct': 1.07,
                                  'tvl_change_1d_pct': 3.42,
                                  'tvl_change_7d_pct': 5.3,
                                  'overlaps_underlying': False},
                                 {'rank': 5,
                                  'protocol': 'Archly V2',
                                  'slug': 'archly-v2',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#archly-finance',
                                  'zora_tvl_usd': 31.05,
                                  'share_of_zora_defi_pct': 0.09,
                                  'tvl_change_1d_pct': 1.0,
                                  'tvl_change_7d_pct': 2.71,
                                  'overlaps_underlying': False},
                                 {'rank': 6,
                                  'protocol': 'Hyperlane',
                                  'slug': 'hyperlane',
                                  'category': 'Cross Chain Bridge',
                                  'parent_protocol': None,
                                  'zora_tvl_usd': 22.06,
                                  'share_of_zora_defi_pct': 0.06,
                                  'tvl_change_1d_pct': 2.1,
                                  'tvl_change_7d_pct': 2.56,
                                  'overlaps_underlying': False},
                                 {'rank': 7,
                                  'protocol': 'GlueHook',
                                  'slug': 'gluehook',
                                  'category': 'Liquidity Automation',
                                  'parent_protocol': None,
                                  'zora_tvl_usd': 0.5,
                                  'share_of_zora_defi_pct': 0.0,
                                  'tvl_change_1d_pct': 2.87,
                                  'tvl_change_7d_pct': 9.83,
                                  'overlaps_underlying': False}],
               'concentration': {'hhi': 4011.6,
                                 'hhi_label': 'highly_concentrated',
                                 'top3_share_pct': 98.78,
                                 'leader': 'Uniswap V2',
                                 'leader_share_pct': 52.18,
                                 'basis': 'share of summed Zora TVL across DeFi protocols (excludes CEX/Bridge '
                                          'categories)'},
               'tvl_weighted_change_1d_pct': 2.64,
               'tvl_weighted_change_7d_pct': 4.71,
               'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                              'momentum proxy.',
               'category_breakdown': [{'category': 'Dexs', 'zora_tvl_usd': 23636.63, 'share_pct': 66.58},
                                      {'category': 'Launchpad', 'zora_tvl_usd': 11842.26, 'share_pct': 33.36},
                                      {'category': 'Cross Chain Bridge', 'zora_tvl_usd': 22.06, 'share_pct': 0.06},
                                      {'category': 'Liquidity Automation', 'zora_tvl_usd': 0.5, 'share_pct': 0.0}],
               'non_defi_context': []},
 'summary': 'Zora chain TVL is $35.5k, rank #208 of 426 chains (0.0% of all-chain DeFi TVL). Top Zora DeFi protocols: '
            'Uniswap V2 $18.5k, Mint Club V2 $11.8k, FeeFree $4.7k. Top-3 share 98.78%, HHI 4011.6 '
            '(highly_concentrated); TVL-weighted protocol change +2.64% 1d / +4.71% 7d.'}
_ZORA_YS_EXAMPLE: dict = {'as_of': '2026-12-24T15:29:54+00:00',
 'chain': 'Zora',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'zora_stablecoins': {'total_zora_stablecoin_supply_usd': 0.0,
                      'total_change_1d_pct': 0.0,
                      'total_change_7d_pct': 0.0,
                      'total_change_30d_pct': 0.0,
                      'net_flow_1d_usd': 0.0,
                      'net_flow_7d_usd': 0.0,
                      'net_flow_30d_usd': 0.0,
                      'usd_pegged_supply_usd': 0.0,
                      'stablecoins_tracked': 1,
                      'usde_dominance_pct': 0.0,
                      'usdc_dominance_pct': 0.0,
                      'usdt_dominance_pct': 100.0,
                      'dai_dominance_pct': 0.0,
                      'frax_dominance_pct': 0.0,
                      'usdg_dominance_pct': 0.0,
                      'pyusd_dominance_pct': 0.0,
                      'usdsc_dominance_pct': 0.0,
                      'dominance_note': 'Shares of total Zora stablecoin supply (USD value, incl. any non-USD pegs). '
                                        'USDC includes USDC.e (bridged) if listed separately; USDT includes USDT0 if '
                                        'listed separately.',
                      'zora_stablecoins_listed_by_defillama': 1,
                      'featured': {'USDT': {'symbol': 'USDT',
                                            'name': 'Tether',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.99897,
                                            'supply_usd': 0.0,
                                            'share_pct': 100.0,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': 0.0,
                                            'change_30d_pct': 0.0}},
                      'unpriced_stablecoins': [],
                      'no_price_stablecoins': [],
                      'depegged_stablecoins': [],
                      'priced_stablecoin_supply_usd': 0.0,
                      'data_quality_note': 'DefiLlama reports Zora circulating supply at peg value. Assets with '
                                           'price_usd null (if any) and deeply depegged assets (price < $0.90) are '
                                           'still counted at peg value in total_zora_stablecoin_supply_usd; '
                                           'priced_stablecoin_supply_usd excludes assets with no price.',
                      'top_stablecoins': [{'symbol': 'USDT',
                                           'name': 'Tether',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.99897,
                                           'supply_usd': 0.0,
                                           'share_pct': 100.0,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0}],
                      'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'zora_yields': {'min_pool_tvl_usd': 1000000.0,
                 'zora_pools_total': 0,
                 'zora_pools_above_min_tvl': 0,
                 'zora_pools_below_min_tvl': 0,
                 'data_note': "DefiLlama yields currently lists no Zora pools ('Zora' is not present in /pools, which "
                              'covers 101 chains), so pool rankings and the TVL-weighted stablecoin APY are empty.',
                 'below_min_tvl_note': None,
                 'largest_zora_pools_any_tvl': [],
                 'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= $1M; '
                                 'largest_zora_pools_any_tvl lists the biggest Zora pools regardless of size.',
                 'top_pools_by_tvl': [],
                 'top_stablecoin_pools_by_apy': [],
                 'tvl_weighted_stablecoin_apy_pct': None,
                 'best_stablecoin_pool': None,
                 'projects': []},
 'summary': 'Zora stablecoin supply $0 (+0.00% 1d, +0.00% 7d, +0.00% 30d; 7d net flow $0); USDC dominance 0.0%, USDT '
            'dominance 100.0%, DAI dominance 0.0%, FRAX dominance 0.0%. Featured: USDT $0. DefiLlama yields currently '
            "lists no Zora pools ('Zora' is not present in /pools, which covers 101 chains), so pool rankings and the "
            'TVL-weighted stablecoin APY are empty.'}
_ZORA_BR_EXAMPLE: dict = {'as_of': '2026-12-24T15:29:54+00:00',
 'chain': 'Zora',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'neutral',
                   'stablecoin_supply_usd': 0.0,
                   'stablecoin_change_1d_pct': 0.0,
                   'stablecoin_change_7d_pct': 0.0,
                   'stablecoin_change_30d_pct': 0.0,
                   'net_flow_7d_usd': 0.0,
                   'protocol_tvl_weighted_change_7d_pct': 4.71,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'zora_chain': {'zora_tvl_usd': 35500.95,
                'global_tvl_rank': 208,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60818784998.98,
                'share_of_all_defi_tvl_pct': 0.0,
                'chains_ranked_above': [{'chain': 'Lens', 'tvl_usd': 37009.46},
                                        {'chain': 'Eclipse', 'tvl_usd': 36152.74}],
                'chains_ranked_below': [{'chain': 'EnergyWeb', 'tvl_usd': 34122.68},
                                        {'chain': 'Chromia', 'tvl_usd': 32319.85}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33359252456.96},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4172084243.39},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4105541565.05},
                                {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3991719666.29},
                                {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3709353144.44}],
                'chains_with_positive_tvl': 276,
                'rank_note': None,
                'chain_key_note': 'DefiLlama chain key "Zora" verified live on /v2/chains, protocols chainTvls, and '
                                  'stablecoins chainCirculating; DefiLlama yields /pools currently lists no Zora '
                                  'chain.'},
 'top_protocols': {'leader': 'Uniswap V2',
                   'leader_share_pct': 52.18,
                   'top3_share_pct': 98.78,
                   'hhi': 4011.6,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'Uniswap V2',
                             'category': 'Dexs',
                             'zora_tvl_usd': 18523.47,
                             'share_of_zora_defi_pct': 52.18,
                             'tvl_change_1d_pct': 2.83,
                             'tvl_change_7d_pct': 8.43},
                            {'protocol': 'Mint Club V2',
                             'category': 'Launchpad',
                             'zora_tvl_usd': 11842.26,
                             'share_of_zora_defi_pct': 33.36,
                             'tvl_change_1d_pct': 2.8,
                             'tvl_change_7d_pct': -1.47},
                            {'protocol': 'FeeFree',
                             'category': 'Dexs',
                             'zora_tvl_usd': 4701.4,
                             'share_of_zora_defi_pct': 13.24,
                             'tvl_change_1d_pct': 1.45,
                             'tvl_change_7d_pct': 5.56},
                            {'protocol': 'Uniswap V4',
                             'category': 'Dexs',
                             'zora_tvl_usd': 380.71,
                             'share_of_zora_defi_pct': 1.07,
                             'tvl_change_1d_pct': 3.42,
                             'tvl_change_7d_pct': 5.3},
                            {'protocol': 'Archly V2',
                             'category': 'Dexs',
                             'zora_tvl_usd': 31.05,
                             'share_of_zora_defi_pct': 0.09,
                             'tvl_change_1d_pct': 1.0,
                             'tvl_change_7d_pct': 2.71}]},
 'stablecoins': {'total_zora_stablecoin_supply_usd': 0.0,
                 'total_change_1d_pct': 0.0,
                 'total_change_7d_pct': 0.0,
                 'total_change_30d_pct': 0.0,
                 'net_flow_7d_usd': 0.0,
                 'usdsc_dominance_pct': 0.0,
                 'usdc_dominance_pct': 0.0,
                 'usdt_dominance_pct': 100.0,
                 'dai_dominance_pct': 0.0,
                 'frax_dominance_pct': 0.0,
                 'featured': {'USDT': 0.0},
                 'unpriced_stablecoins': []},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [],
                'largest_zora_pools_any_tvl': []},
 'agent_brief': 'Zora holds $35.5k TVL, #208 among 426 chains (0.0% of all DeFi TVL). Zora stablecoin supply is $0 '
                '(+0.00% 1d, +0.00% 7d), signalling neutral; USDC dominance 0.0%, USDT dominance 100.0%. Uniswap V2 '
                'leads Zora DeFi with 52.18% share (top-3 98.78%, HHI 4011.6, highly_concentrated). DefiLlama yields '
                "currently lists no Zora pools ('Zora' is not present in /pools, which covers 101 chains), so pool "
                'rankings and the TVL-weighted stablecoin APY are empty. Informational only; not financial advice.'}

ZORA_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/zora-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Zora ecosystem size and structure: live Zora chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Zora DeFi protocols by Zora TVL (Uniswap V2, "
            "Mint Club V2, FeeFree, Uniswap V4, Archly V2, Hyperlane and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report "
            "upstream status, with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _ZORA_NO_PARAMS,
        "output_example": _ZORA_TVL_EXAMPLE,
        "tags": ["zora", "zora-network", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/zora-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Zora stablecoin flows and yields: live Zora stablecoin supply breakdown (USDT and "
            "any other DefiLlama-tracked stablecoins) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and "
            "USDC/USDT dominance; Zora DeFi yield pools (TVL >= $1M plus largest_zora_pools_any_tvl) by TVL and top "
            "stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups, with data-quality flags for "
            "unpriced or depegged stablecoins. No query parameters required"
        ),
        "input": {},
        "schema": _ZORA_NO_PARAMS,
        "output_example": _ZORA_YS_EXAMPLE,
        "tags": ["zora", "stablecoins", "yields", "apy", "usdc"],
    },
    "/v1/zora-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Zora ecosystem call: structured agent brief combining the Zora capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and Zora yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _ZORA_NO_PARAMS,
        "output_example": _ZORA_BR_EXAMPLE,
        "tags": ["zora", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**ALL_PRODUCTS, **ZORA_PRODUCTS}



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


@app.get("/v1/hl-dydx-funding-arb")
async def v1_hl_dydx_funding_arb() -> JSONResponse:
    return await _guard(hl_dydx_funding_arb())


@app.get("/v1/perp-dex-leaders")
async def v1_perp_dex_leaders() -> JSONResponse:
    return await _guard(perp_dex_leaders())


@app.get("/v1/perp-dex-brief")
async def v1_perp_dex_brief() -> JSONResponse:
    return await _guard(perp_dex_brief())


async def _run_hl(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/hyperliquid-tvl-protocols")
async def v1_hyperliquid_tvl_protocols() -> JSONResponse:
    return await _run_hl(hyperliquid_tvl_protocols())


@app.get("/v1/hyperliquid-yields-stablecoins")
async def v1_hyperliquid_yields_stablecoins() -> JSONResponse:
    return await _run_hl(hyperliquid_yields_stablecoins())


@app.get("/v1/hyperliquid-ecosystem-brief")
async def v1_hyperliquid_ecosystem_brief() -> JSONResponse:
    return await _run_hl(hyperliquid_ecosystem_brief())


async def _run_zora(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/zora-tvl-protocols")
async def v1_zora_tvl_protocols() -> JSONResponse:
    return await _run_zora(zora_tvl_protocols())


@app.get("/v1/zora-yields-stablecoins")
async def v1_zora_yields_stablecoins() -> JSONResponse:
    return await _run_zora(zora_yields_stablecoins())


@app.get("/v1/zora-ecosystem-brief")
async def v1_zora_ecosystem_brief() -> JSONResponse:
    return await _run_zora(zora_ecosystem_brief())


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
        "hyperliquid_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in HL_PRODUCTS.items()},
        "zora_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in ZORA_PRODUCTS.items()},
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
            "GET /v1/perp-dex-leaders": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/hl-dydx-funding-arb": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/perp-dex-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Hyperliquid Ecosystem Intel]" for path, p in HL_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Zora Ecosystem Intel]" for path, p in ZORA_PRODUCTS.items()},
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }

