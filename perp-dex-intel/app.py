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


@app.get("/v1/hl-dydx-funding-arb")
async def v1_hl_dydx_funding_arb() -> JSONResponse:
    return await _guard(hl_dydx_funding_arb())


@app.get("/v1/perp-dex-leaders")
async def v1_perp_dex_leaders() -> JSONResponse:
    return await _guard(perp_dex_leaders())


@app.get("/v1/perp-dex-brief")
async def v1_perp_dex_brief() -> JSONResponse:
    return await _guard(perp_dex_brief())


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
            "GET /v1/perp-dex-leaders": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/hl-dydx-funding-arb": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/perp-dex-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }

