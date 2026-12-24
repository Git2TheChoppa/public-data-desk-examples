"""Crypto Fear, Dominance & Market Sentiment Regime Intel - x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from sentiment import market_regime_brief, sector_rotation, sentiment_dominance
from aptoseco import aptos_ecosystem_brief, aptos_tvl_protocols, aptos_yields_stablecoins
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
DEFAULT_PUBLIC_BASE_URL = "https://crypto-sentiment-regime-intel.onrender.com"
PORT = int(os.getenv("PORT", "8421"))

SERVICE_NAME = "Crypto Fear, Dominance & Market Sentiment Regime Intel"
SERVICE_DESCRIPTION = (
    "x402-paid crypto market sentiment and regime intelligence for agents, from free public APIs: Alternative.me Fear & Greed "
    "Index (current, 7d/30d trend), CoinGecko and CoinPaprika global market cap and BTC/ETH dominance, DeFiLlama stablecoin supply "
    "and DeFi TVL momentum, and CoinGecko sector baskets (CoinPaprika fallback). Returns live sentiment & dominance, 24h/7d sector "
    "rotation across L1, L2, DeFi, AI, Meme, RWA and Stablecoins with leader/laggard, and a structured market-regime brief "
    "classifying risk-on, risk-off, btc-dominance-squeeze, alt-rotation or neutral-chop with regime score, confidence and "
    "positioning signals. No query parameters required. Pay per call in USDC on Base."
)

DATA_SOURCES = [
    "Alternative.me Fear & Greed Index: https://api.alternative.me/fng/?limit=31",
    "CoinGecko: /api/v3/global, /api/v3/coins/categories, /api/v3/coins/markets (24h + 7d)",
    "CoinPaprika: /v1/global, /v1/tickers (fallbacks)",
    "DeFiLlama: https://stablecoins.llama.fi/stablecoins?includePrices=true, https://api.llama.fi/v2/historicalChainTvl",
]

_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_SD_EXAMPLE: dict = {'as_of': '2026-12-24T04:13:54+00:00',
 'sources_ok': ['coingecko_categories',
                'coingecko_global',
                'coingecko_markets',
                'coinpaprika_global',
                'coinpaprika_tickers',
                'defillama_stablecoins',
                'defillama_tvl',
                'fear_greed'],
 'upstream_errors': [],
 'stale_cache': False,
 'fear_greed': {'value': 13,
                'classification': 'Extreme Fear',
                'value_7d_ago': 8,
                'delta_7d': 5,
                'trend_7d': 'improving',
                'avg_7d': 12.0,
                'value_30d_ago': 11,
                'delta_30d': 2,
                'trend_30d': 'stable',
                'avg_30d': 9.6,
                'min_30d': 5,
                'max_30d': 19,
                'history_7d': [13, 10, 12, 14, 13, 12, 10, 8],
                'as_of': '2026-12-24',
                'source': 'alternative.me'},
 'dominance': {'btc_dominance_pct': 53.76,
               'eth_dominance_pct': 10.6,
               'stablecoin_dominance_pct': 15.91,
               'btc_dominance_state': 'balanced',
               'sources': {'btc': 'coingecko', 'eth': 'coingecko', 'stablecoins': 'defillama_supply/total_market_cap'}},
 'market': {'total_market_cap_usd': 1760609291106.0,
            'market_cap_change_24h_pct': -2.44,
            'total_volume_24h_usd': 55145674557.0,
            'primary_source': 'coingecko',
            'coingecko': {'total_market_cap_usd': 1760609291106.35,
                          'total_volume_24h_usd': 55145674556.66,
                          'market_cap_change_24h_pct': -2.44,
                          'btc_dominance_pct': 53.76,
                          'eth_dominance_pct': 10.6,
                          'source': 'coingecko'},
            'coinpaprika': {'total_market_cap_usd': 1821394348934.0,
                            'total_volume_24h_usd': 56530524012.0,
                            'market_cap_change_24h_pct': 0.27,
                            'volume_change_24h_pct': -32.17,
                            'btc_dominance_pct': 52.04,
                            'cryptocurrencies': 11727,
                            'source': 'coinpaprika'}},
 'stablecoins': {'total_usd_pegged_supply_usd': 280139426947.0,
                 'supply_change_24h_pct': 0.161,
                 'supply_change_7d_pct': -0.341,
                 'supply_change_30d_pct': -1.125,
                 'supply_change_7d_usd': -958863634.0,
                 'top_stablecoins': [{'symbol': 'USDT', 'supply_usd': 169475209090.0, 'change_7d_pct': -1.18},
                                     {'symbol': 'USDC', 'supply_usd': 68664701112.0, 'change_7d_pct': -0.76},
                                     {'symbol': 'USDe', 'supply_usd': 5004419451.0, 'change_7d_pct': 6.38}],
                 'source': 'defillama'},
 'defi_tvl': {'total_defi_tvl_usd': 59621623132,
              'tvl_change_24h_pct': -0.06,
              'tvl_change_7d_pct': 5.57,
              'tvl_change_30d_pct': -13.62,
              'as_of': '2026-12-24',
              'source': 'defillama'},
 'summary': 'Fear & Greed 13 (Extreme Fear), +5 vs 7d ago (improving), +2 vs 30d ago (stable). BTC dominance 53.76%, ETH 10.60%, '
            'stablecoins 15.91% (balanced). total market cap $1.761T, -2.44% 24h. stablecoin supply -0.34% 7d. DeFi TVL +5.57% '
            '7d.',
 'methodology': 'Fear & Greed from Alternative.me (daily; deltas vs the value 7 and 30 days earlier; trend '
                'improving/deteriorating if |delta| >= 5). Dominance: CoinGecko /global (CoinPaprika /global fallback for BTC). '
                'Stablecoin dominance = DeFiLlama USD-pegged circulating supply / total market cap. DeFi TVL momentum from '
                'DeFiLlama historicalChainTvl. Informational only, not trading advice.'}

_SR_EXAMPLE: dict = {'as_of': '2026-12-24T04:13:54+00:00',
 'sources_ok': ['coingecko_categories',
                'coingecko_global',
                'coingecko_markets',
                'coinpaprika_global',
                'coinpaprika_tickers',
                'defillama_stablecoins',
                'defillama_tvl',
                'fear_greed'],
 'upstream_errors': [],
 'stale_cache': False,
 'sectors': [{'sector': 'DeFi',
              'basket_market_cap_usd': 7997947933.0,
              'change_24h_pct': 2.81,
              'change_7d_pct': 10.35,
              'constituents': 8,
              'breadth_24h_positive': 6,
              'breadth_7d_positive': 8,
              'best_7d': {'symbol': 'ENA', 'change_7d_pct': 19.82},
              'worst_7d': {'symbol': 'AAVE', 'change_7d_pct': 2.94},
              'category': {'category_id': 'decentralized-finance-defi',
                           'market_cap_usd': 50696552811.0,
                           'market_cap_change_24h_pct': 2.26,
                           'volume_24h_usd': 3282023106.0},
              'sources': {'coingecko': 8},
              'members': [{'symbol': 'UNI',
                           'price_usd': 4.39,
                           'market_cap_usd': 2656662302.0,
                           'change_24h_pct': 3.14,
                           'change_7d_pct': 12.05,
                           'source': 'coingecko'},
                          {'symbol': 'AAVE',
                           'price_usd': 91.57,
                           'market_cap_usd': 1414434472.0,
                           'change_24h_pct': 1.73,
                           'change_7d_pct': 2.94,
                           'source': 'coingecko'}],
              'rank_24h': 2,
              'rank_7d': 1},
             {'sector': 'Meme',
              'basket_market_cap_usd': 11801278782.0,
              'change_24h_pct': 1.03,
              'change_7d_pct': 9.14,
              'constituents': 6,
              'breadth_24h_positive': 6,
              'breadth_7d_positive': 6,
              'best_7d': {'symbol': 'DOGE', 'change_7d_pct': 11.96},
              'worst_7d': {'symbol': 'FLOKI', 'change_7d_pct': 0.25},
              'category': {'category_id': 'meme-token',
                           'market_cap_usd': 17732115219.0,
                           'market_cap_change_24h_pct': 0.79,
                           'volume_24h_usd': 1029494974.0},
              'sources': {'coingecko': 6},
              'members': [{'symbol': 'DOGE',
                           'price_usd': 0.04998647,
                           'market_cap_usd': 7858100935.0,
                           'change_24h_pct': 1.24,
                           'change_7d_pct': 11.96,
                           'source': 'coingecko'},
                          {'symbol': 'SHIB',
                           'price_usd': 3.18e-06,
                           'market_cap_usd': 1874901251.0,
                           'change_24h_pct': 0.33,
                           'change_7d_pct': 2.53,
                           'source': 'coingecko'}],
              'rank_24h': 4,
              'rank_7d': 2},
             {'sector': 'L2',
              'basket_market_cap_usd': 2640518959.0,
              'change_24h_pct': 0.73,
              'change_7d_pct': 7.48,
              'constituents': 6,
              'breadth_24h_positive': 4,
              'breadth_7d_positive': 3,
              'best_7d': {'symbol': 'STRK', 'change_7d_pct': 41.77},
              'worst_7d': {'symbol': 'POL', 'change_7d_pct': -3.15},
              'category': {'category_id': 'layer-2',
                           'market_cap_usd': 6417939651.0,
                           'market_cap_change_24h_pct': 0.67,
                           'volume_24h_usd': 511171758.0},
              'sources': {'coingecko': 6},
              'members': [{'symbol': 'ARB',
                           'price_usd': 0.106429,
                           'market_cap_usd': 766840211.0,
                           'change_24h_pct': 1.88,
                           'change_7d_pct': 6.08,
                           'source': 'coingecko'},
                          {'symbol': 'OP',
                           'price_usd': 0.064147,
                           'market_cap_usd': 146947010.0,
                           'change_24h_pct': 3.47,
                           'change_7d_pct': 0.77,
                           'source': 'coingecko'}],
              'rank_24h': 5,
              'rank_7d': 3},
             {'sector': 'L1',
              'basket_market_cap_usd': 1269570054758.0,
              'change_24h_pct': 0.36,
              'change_7d_pct': 5.97,
              'constituents': 9,
              'breadth_24h_positive': 9,
              'breadth_7d_positive': 8,
              'best_7d': {'symbol': 'ETH', 'change_7d_pct': 9.95},
              'worst_7d': {'symbol': 'NEAR', 'change_7d_pct': -3.23},
              'category': {'category_id': 'layer-1',
                           'market_cap_usd': 1391073116796.0,
                           'market_cap_change_24h_pct': 0.45,
                           'volume_24h_usd': 37966844783.0},
              'sources': {'coingecko': 9},
              'members': [{'symbol': 'BTC',
                           'price_usd': 47115.0,
                           'market_cap_usd': 948160154809.0,
                           'change_24h_pct': 0.22,
                           'change_7d_pct': 5.4,
                           'source': 'coingecko'},
                          {'symbol': 'ETH',
                           'price_usd': 1527.56,
                           'market_cap_usd': 186869921766.0,
                           'change_24h_pct': 0.65,
                           'change_7d_pct': 9.95,
                           'source': 'coingecko'}],
              'rank_24h': 6,
              'rank_7d': 4},
             {'sector': 'RWA',
              'basket_market_cap_usd': 6911011741.0,
              'change_24h_pct': 1.75,
              'change_7d_pct': 5.33,
              'constituents': 4,
              'breadth_24h_positive': 4,
              'breadth_7d_positive': 3,
              'best_7d': {'symbol': 'PLUME', 'change_7d_pct': 10.04},
              'worst_7d': {'symbol': 'ONDO', 'change_7d_pct': -18.87},
              'category': {'category_id': 'real-world-assets-rwa',
                           'market_cap_usd': 70246409662.0,
                           'market_cap_change_24h_pct': 0.52,
                           'volume_24h_usd': 2618385170.0},
              'sources': {'coingecko': 4},
              'members': [{'symbol': 'ONDO',
                           'price_usd': 0.165489,
                           'market_cap_usd': 805819529.0,
                           'change_24h_pct': 7.3,
                           'change_7d_pct': -18.87,
                           'source': 'coingecko'},
                          {'symbol': 'LINK',
                           'price_usd': 7.73,
                           'market_cap_usd': 6014988831.0,
                           'change_24h_pct': 0.95,
                           'change_7d_pct': 8.53,
                           'source': 'coingecko'}],
              'rank_24h': 3,
              'rank_7d': 5},
             {'sector': 'AI',
              'basket_market_cap_usd': 6648364836.0,
              'change_24h_pct': 3.11,
              'change_7d_pct': 3.21,
              'constituents': 6,
              'breadth_24h_positive': 4,
              'breadth_7d_positive': 4,
              'best_7d': {'symbol': 'VIRTUAL', 'change_7d_pct': 20.42},
              'worst_7d': {'symbol': 'NEAR', 'change_7d_pct': -3.23},
              'category': {'category_id': 'artificial-intelligence',
                           'market_cap_usd': 14926257431.0,
                           'market_cap_change_24h_pct': 3.53,
                           'volume_24h_usd': 986675019.0},
              'sources': {'coingecko': 6},
              'members': [{'symbol': 'TAO',
                           'price_usd': 170.57,
                           'market_cap_usd': 2001256943.0,
                           'change_24h_pct': 6.83,
                           'change_7d_pct': 10.89,
                           'source': 'coingecko'},
                          {'symbol': 'RENDER',
                           'price_usd': 1.029,
                           'market_cap_usd': 572622818.0,
                           'change_24h_pct': 2.84,
                           'change_7d_pct': 4.18,
                           'source': 'coingecko'}],
              'rank_24h': 1,
              'rank_7d': 6},
             {'sector': 'Stablecoins',
              'basket_market_cap_usd': 280139426947.0,
              'change_24h_pct': 0.161,
              'change_7d_pct': -0.341,
              'metric': 'USD-pegged stablecoin circulating supply change (DeFiLlama)',
              'category': {'category_id': 'stablecoins',
                           'market_cap_usd': 276669823521.0,
                           'market_cap_change_24h_pct': 0.01,
                           'volume_24h_usd': 47382812468.0},
              'sources': {'defillama': 1},
              'rank_24h': 7,
              'rank_7d': 7}],
 'ranking_24h': ['AI', 'DeFi', 'RWA', 'Meme', 'L2', 'L1', 'Stablecoins'],
 'ranking_7d': ['DeFi', 'Meme', 'L2', 'L1', 'RWA', 'AI', 'Stablecoins'],
 'leader_24h': 'AI',
 'laggard_24h': 'L1',
 'leader_7d': 'DeFi',
 'laggard_7d': 'AI',
 'top_bottom_spread_24h_pct': 2.95,
 'top_bottom_spread_7d_pct': 10.69,
 'benchmarks': {'btc_change_24h_pct': 0.22,
                'btc_change_7d_pct': 5.4,
                'alt_sectors_avg_change_24h_pct': 1.89,
                'alt_sectors_avg_change_7d_pct': 7.1,
                'alts_minus_btc_7d_pct': 1.7,
                'alts_minus_btc_24h_pct': 1.67},
 'stablecoin_flow': {'supply_change_24h_pct': 0.161, 'supply_change_7d_pct': -0.341, 'supply_change_7d_usd': -958863634.0},
 'rotation': 'mixed_rotation',
 'summary': '7d ranking: DeFi +10.35% > Meme +9.14% > L2 +7.48% > L1 +5.97% > RWA +5.33% > AI +3.21% > Stablecoins -0.34%. 24h '
            'ranking: AI +3.11% > DeFi +2.81% > RWA +1.75% > Meme +1.03% > L2 +0.73% > L1 +0.36% > Stablecoins +0.16%. 7d '
            'rotation leader DeFi, laggard AI; top-bottom spread 10.69 pct pts (7d), 2.95 pct pts (24h). alt sectors vs BTC 7d: '
            '+1.70 pct pts -> mixed_rotation.',
 'methodology': 'Sector performance = market-cap-weighted 24h/7d price change of curated liquid bellwether baskets (CoinGecko '
                '/coins/markets, CoinPaprika /tickers fallback per coin). CoinGecko category market caps and 24h category change '
                'are attached as context. Stablecoins sector = DeFiLlama USD-pegged supply change. Leader/laggard are chosen '
                'among risk sectors (Stablecoins excluded from leader/laggard). Informational only, not trading advice.'}

_BR_EXAMPLE: dict = {'as_of': '2026-12-24T04:13:54+00:00',
 'sources_ok': ['coingecko_categories',
                'coingecko_global',
                'coingecko_markets',
                'coinpaprika_global',
                'coinpaprika_tickers',
                'defillama_stablecoins',
                'defillama_tvl',
                'fear_greed'],
 'upstream_errors': [],
 'stale_cache': False,
 'regime': 'risk-off',
 'regime_score': -23.8,
 'score_range': '-100 (max risk-off) .. +100 (max risk-on)',
 'confidence': 0.74,
 'score_components': {'fear_greed': -29.6,
                      'market_cap_24h': -9.76,
                      'btc_7d': 8.1,
                      'defi_tvl_7d': 8.36,
                      'stablecoin_supply_7d': -3.41,
                      'alt_vs_btc_7d': 2.55},
 'signals': [{'signal': 'fear_greed', 'value': 13, 'reading': 'extreme_fear'},
             {'signal': 'total_market_cap_24h_pct', 'value': -2.44, 'reading': 'down'},
             {'signal': 'btc_7d_pct', 'value': 5.4, 'reading': 'up'},
             {'signal': 'defi_tvl_7d_pct', 'value': 5.57, 'reading': 'inflows'},
             {'signal': 'stablecoin_supply_7d_pct', 'value': -0.341, 'reading': 'redemptions_liquidity_out'},
             {'signal': 'alt_sectors_minus_btc_7d_pct', 'value': 1.7, 'reading': 'in_line'},
             {'signal': 'btc_dominance_pct', 'value': 53.76, 'reading': 'balanced'}],
 'positioning_signals': ['Defensive stance: favour stablecoins / reduced gross exposure; avoid leverage and thin alt liquidity.',
                         'Extreme fear with improving 7d trend: watch for capitulation-reversal setups; scale in gradually.',
                         'Sector tilt (7d): overweight DeFi, underweight AI.',
                         'Stablecoin supply contracting (liquidity leaving the system).'],
 'agent_brief': 'RISK-OFF regime (score -23.8, confidence 0.74). Fear & Greed 13 (Extreme Fear), +5 vs 7d ago (improving), +2 vs '
                '30d ago (stable). BTC dominance 53.76%, ETH 10.60%, stablecoins 15.91% (balanced). total market cap $1.761T, '
                '-2.44% 24h. stablecoin supply -0.34% 7d. DeFi TVL +5.57% 7d. 7d ranking: DeFi +10.35% > Meme +9.14% > L2 +7.48% '
                '> L1 +5.97% > RWA +5.33% > AI +3.21% > Stablecoins -0.34%. 24h ranking: AI +3.11% > DeFi +2.81% > RWA +1.75% > '
                'Meme +1.03% > L2 +0.73% > L1 +0.36% > Stablecoins +0.16%. 7d rotation leader DeFi, laggard AI; top-bottom '
                'spread 10.69 pct pts (7d), 2.95 pct pts (24h). alt sectors vs BTC 7d: +1.70 pct pts -> mixed_rotation. '
                'Positioning: Defensive stance: favour stablecoins / reduced gross exposure; avoid leverage and thin alt '
                'liquidity. Extreme fear with improving 7d trend: watch for capitulation-reversal setups; scale in gradually. '
                'Sector tilt (7d): overweight DeFi, underweight AI. Stablecoin supply contracting (liquidity leaving the '
                'system).',
 'sentiment': {'fear_greed': {'value': 13,
                              'classification': 'Extreme Fear',
                              'value_7d_ago': 8,
                              'delta_7d': 5,
                              'trend_7d': 'improving',
                              'avg_7d': 12.0,
                              'value_30d_ago': 11,
                              'delta_30d': 2,
                              'trend_30d': 'stable',
                              'avg_30d': 9.6,
                              'min_30d': 5,
                              'max_30d': 19,
                              'history_7d': [13, 10, 12, 14, 13, 12, 10, 8],
                              'as_of': '2026-12-24',
                              'source': 'alternative.me'},
               'dominance': {'btc_dominance_pct': 53.76,
                             'eth_dominance_pct': 10.6,
                             'stablecoin_dominance_pct': 15.91,
                             'btc_dominance_state': 'balanced',
                             'sources': {'btc': 'coingecko',
                                         'eth': 'coingecko',
                                         'stablecoins': 'defillama_supply/total_market_cap'}},
               'total_market_cap_usd': 1760609291106.0,
               'market_cap_change_24h_pct': -2.44},
 'sector_rotation': {'rotation': 'mixed_rotation',
                     'leader_7d': 'DeFi',
                     'laggard_7d': 'AI',
                     'leader_24h': 'AI',
                     'laggard_24h': 'L1',
                     'top_bottom_spread_7d_pct': 10.69,
                     'ranking_7d': ['DeFi', 'Meme', 'L2', 'L1', 'RWA', 'AI', 'Stablecoins'],
                     'ranking_24h': ['AI', 'DeFi', 'RWA', 'Meme', 'L2', 'L1', 'Stablecoins'],
                     'benchmarks': {'btc_change_24h_pct': 0.22,
                                    'btc_change_7d_pct': 5.4,
                                    'alt_sectors_avg_change_24h_pct': 1.89,
                                    'alt_sectors_avg_change_7d_pct': 7.1,
                                    'alts_minus_btc_7d_pct': 1.7,
                                    'alts_minus_btc_24h_pct': 1.67},
                     'sectors': [{'sector': 'DeFi', 'change_24h_pct': 2.81, 'change_7d_pct': 10.35, 'rank_24h': 2, 'rank_7d': 1},
                                 {'sector': 'Meme', 'change_24h_pct': 1.03, 'change_7d_pct': 9.14, 'rank_24h': 4, 'rank_7d': 2},
                                 {'sector': 'L2', 'change_24h_pct': 0.73, 'change_7d_pct': 7.48, 'rank_24h': 5, 'rank_7d': 3},
                                 {'sector': 'L1', 'change_24h_pct': 0.36, 'change_7d_pct': 5.97, 'rank_24h': 6, 'rank_7d': 4},
                                 {'sector': 'RWA', 'change_24h_pct': 1.75, 'change_7d_pct': 5.33, 'rank_24h': 3, 'rank_7d': 5},
                                 {'sector': 'AI', 'change_24h_pct': 3.11, 'change_7d_pct': 3.21, 'rank_24h': 1, 'rank_7d': 6},
                                 {'sector': 'Stablecoins',
                                  'change_24h_pct': 0.161,
                                  'change_7d_pct': -0.341,
                                  'rank_24h': 7,
                                  'rank_7d': 7}]},
 'liquidity': {'stablecoins': {'total_usd_pegged_supply_usd': 280139426947.0,
                               'supply_change_24h_pct': 0.161,
                               'supply_change_7d_pct': -0.341,
                               'supply_change_30d_pct': -1.125},
               'defi_tvl': {'total_defi_tvl_usd': 59621623132,
                            'tvl_change_24h_pct': -0.06,
                            'tvl_change_7d_pct': 5.57,
                            'tvl_change_30d_pct': -13.62,
                            'as_of': '2026-12-24',
                            'source': 'defillama'}},
 'regime_definitions': {'risk-on': 'positive composite score with greed-side sentiment',
                        'risk-off': 'composite score <= -20, or extreme fear (<=25) with negative score and no strong 24h '
                                    'rebound',
                        'btc-dominance-squeeze': 'BTC dominance >= 55% while alt sectors lag BTC by >= 1.5 pct pts over 7d',
                        'alt-rotation': 'alt sectors (L2, DeFi, AI, Meme, RWA) beat BTC by >= 3 pct pts over 7d',
                        'neutral-chop': 'none of the above'},
 'disclaimer': 'Informational market analytics only; not financial or trading advice.'}


PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/sentiment-dominance": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live crypto sentiment and dominance: Fear & Greed index (current value, classification, 7d and 30d "
            "deltas and trend, 7d/30d averages, 30d min/max), BTC, ETH and stablecoin dominance, total crypto market cap and 24h "
            "momentum, stablecoin supply momentum (24h/7d/30d) and DeFi TVL momentum. sources_ok / upstream_errors report fallbacks. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _SD_EXAMPLE,
        "tags": ["crypto", "sentiment", "fear-and-greed", "dominance", "market-cap"],
    },
    "/v1/sector-rotation": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need crypto sector rotation: market-cap-weighted 24h and 7d performance of L1, L2, DeFi, AI, Meme and RWA "
            "bellwether baskets plus Stablecoins (supply change), 24h/7d rankings, rotation leader and laggard, top-bottom spread, "
            "breadth, best/worst constituents, category market caps, and alt sectors vs BTC relative strength. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _SR_EXAMPLE,
        "tags": ["crypto", "sectors", "rotation", "altcoins", "narratives"],
    },
    "/v1/market-regime-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a crypto market regime call: structured agent brief combining sentiment, dominance, sector rotation and "
            "stablecoin/TVL liquidity momentum, classifying the regime as risk-on, risk-off, btc-dominance-squeeze, alt-rotation or "
            "neutral-chop with numeric regime score, confidence, component signals and actionable positioning signals. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _BR_EXAMPLE,
        "tags": ["crypto", "regime", "risk-on", "risk-off", "brief", "agent"],
    },
}




# --- Milestone #34: Aptos Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped) so each Bazaar extension stays under PayAI's
# discovery size limit; the live paid responses are unchanged and return full lists.
_APTOS_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_APTOS_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T08:36:08+00:00',
 'chain': 'Aptos',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'aptos_chain': {'aptos_tvl_usd': 26677673.6,
                 'global_tvl_rank': 43,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60082828898.76,
                 'share_of_all_defi_tvl_pct': 0.044,
                 'chains_ranked_above': [{'chain': 'TON', 'tvl_usd': 30261368.64},
                                         {'chain': 'Vaulta', 'tvl_usd': 27879316.02}],
                 'chains_ranked_below': [{'chain': 'XRPL', 'tvl_usd': 25381281.29},
                                         {'chain': 'THORChain', 'tvl_usd': 24787703.35}],
                 'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.46},
                                 {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492732.58},
                                 {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                                 {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                 {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'aptos_defi': {'aptos_defi_protocols_count': 55,
                'sum_aptos_defi_protocol_tvl_usd': 35952377.64,
                'top_protocols': [{'rank': 1,
                                   'protocol': 'Decibel',
                                   'slug': 'decibel',
                                   'category': 'Derivatives',
                                   'parent_protocol': None,
                                   'aptos_tvl_usd': 19319228.17,
                                   'share_of_aptos_defi_pct': 53.74,
                                   'tvl_change_1d_pct': -0.02,
                                   'tvl_change_7d_pct': 0.04,
                                   'overlaps_underlying': False},
                                  {'rank': 2,
                                   'protocol': 'KAIO',
                                   'slug': 'kaio',
                                   'category': 'RWA',
                                   'parent_protocol': None,
                                   'aptos_tvl_usd': 5260326.77,
                                   'share_of_aptos_defi_pct': 14.63,
                                   'tvl_change_1d_pct': 0.0,
                                   'tvl_change_7d_pct': 0.0,
                                   'overlaps_underlying': False},
                                  {'rank': 3,
                                   'protocol': 'Echelon Market',
                                   'slug': 'echelon-market',
                                   'category': 'Lending',
                                   'parent_protocol': None,
                                   'aptos_tvl_usd': 2953080.38,
                                   'share_of_aptos_defi_pct': 8.21,
                                   'tvl_change_1d_pct': 0.17,
                                   'tvl_change_7d_pct': -3.31,
                                   'overlaps_underlying': False},
                                  {'rank': 4,
                                   'protocol': 'Amnis Finance',
                                   'slug': 'amnis-finance',
                                   'category': 'Liquid Staking',
                                   'parent_protocol': None,
                                   'aptos_tvl_usd': 1641696.67,
                                   'share_of_aptos_defi_pct': 4.57,
                                   'tvl_change_1d_pct': 1.56,
                                   'tvl_change_7d_pct': 4.65,
                                   'overlaps_underlying': False},
                                  {'rank': 5,
                                   'protocol': 'Propbase',
                                   'slug': 'propbase',
                                   'category': 'RWA',
                                   'parent_protocol': None,
                                   'aptos_tvl_usd': 1373357.41,
                                   'share_of_aptos_defi_pct': 3.82,
                                   'tvl_change_1d_pct': -0.08,
                                   'tvl_change_7d_pct': 0.11,
                                   'overlaps_underlying': False},
                                  {'rank': 6,
                                   'protocol': 'PancakeSwap AMM',
                                   'slug': 'pancakeswap-amm',
                                   'category': 'Dexs',
                                   'parent_protocol': 'parent#pancakeswap',
                                   'aptos_tvl_usd': 779913.28,
                                   'share_of_aptos_defi_pct': 2.17,
                                   'tvl_change_1d_pct': 1.12,
                                   'tvl_change_7d_pct': 2.32,
                                   'overlaps_underlying': False},
                                  {'rank': 7,
                                   'protocol': 'Hyperion',
                                   'slug': 'hyperion',
                                   'category': 'Dexs',
                                   'parent_protocol': None,
                                   'aptos_tvl_usd': 656905.25,
                                   'share_of_aptos_defi_pct': 1.83,
                                   'tvl_change_1d_pct': 0.72,
                                   'tvl_change_7d_pct': 1.87,
                                   'overlaps_underlying': False},
                                  {'rank': 8,
                                   'protocol': 'LiquidSwap',
                                   'slug': 'liquidswap',
                                   'category': 'Dexs',
                                   'parent_protocol': None,
                                   'aptos_tvl_usd': 562339.74,
                                   'share_of_aptos_defi_pct': 1.56,
                                   'tvl_change_1d_pct': 0.17,
                                   'tvl_change_7d_pct': 1.05,
                                   'overlaps_underlying': False}],
                'concentration': {'hhi': 3222.0,
                                  'hhi_label': 'highly_concentrated',
                                  'top3_share_pct': 76.58,
                                  'leader': 'Decibel',
                                  'leader_share_pct': 53.74,
                                  'basis': 'share of summed Aptos TVL across DeFi protocols (excludes '
                                           'CEX/Bridge categories)'},
                'tvl_weighted_change_1d_pct': -0.06,
                'tvl_weighted_change_7d_pct': -1.22,
                'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used '
                               'as a momentum proxy.',
                'category_breakdown': [{'category': 'Derivatives',
                                        'aptos_tvl_usd': 19329637.18,
                                        'share_pct': 53.76},
                                       {'category': 'RWA', 'aptos_tvl_usd': 6691453.84, 'share_pct': 18.61},
                                       {'category': 'Lending', 'aptos_tvl_usd': 3570535.6, 'share_pct': 9.93},
                                       {'category': 'Dexs', 'aptos_tvl_usd': 3342657.12, 'share_pct': 9.3},
                                       {'category': 'Liquid Staking',
                                        'aptos_tvl_usd': 2041936.05,
                                        'share_pct': 5.68},
                                       {'category': 'CDP', 'aptos_tvl_usd': 389337.21, 'share_pct': 1.08}],
                'non_defi_context': [{'protocol': 'Binance CEX',
                                      'category': 'CEX',
                                      'aptos_tvl_usd': 347698327.04},
                                     {'protocol': 'Bybit', 'category': 'CEX', 'aptos_tvl_usd': 53296088.4},
                                     {'protocol': 'OKX', 'category': 'CEX', 'aptos_tvl_usd': 23995962.17}]},
 'summary': 'Aptos chain TVL is $26.7M, rank #43 of 426 chains (0.044% of all-chain DeFi TVL). Top Aptos '
            'DeFi protocols: Decibel $19.3M, KAIO $5.3M, Echelon Market $3.0M. Top-3 share 76.58%, HHI '
            '3222.0 (highly_concentrated); TVL-weighted protocol change -0.06% 1d / -1.22% 7d.'}

_APTOS_YS_EXAMPLE: dict = {'as_of': '2026-12-24T08:36:09+00:00',
 'chain': 'Aptos',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'aptos_stablecoins': {'total_aptos_stablecoin_supply_usd': 671684612.9,
                       'total_change_1d_pct': -0.69,
                       'total_change_7d_pct': 4.99,
                       'total_change_30d_pct': -29.83,
                       'net_flow_1d_usd': -4689909.56,
                       'net_flow_7d_usd': 31949403.71,
                       'net_flow_30d_usd': -285601338.06,
                       'usd_pegged_supply_usd': 671684612.9,
                       'stablecoins_tracked': 6,
                       'usdc_dominance_pct': 26.43,
                       'usdt_dominance_pct': 68.4,
                       'dominance_note': 'USDC includes USDC.e (bridged) if listed separately; USDT includes '
                                         'USDT0 if listed separately.',
                       'featured': {'USDT': {'symbol': 'USDT',
                                             'name': 'Tether',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.99884,
                                             'supply_usd': 459416663.25,
                                             'share_pct': 68.4,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': -1.08},
                                    'USDC': {'symbol': 'USDC',
                                             'name': 'USD Coin',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.99981383675,
                                             'supply_usd': 177497236.2,
                                             'share_pct': 26.43,
                                             'change_1d_pct': -2.55,
                                             'change_7d_pct': 22.14,
                                             'change_30d_pct': -60.38},
                                    'USD1': {'symbol': 'USD1',
                                             'name': 'World Liberty Financial USD',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9986,
                                             'supply_usd': 17532385.08,
                                             'share_pct': 2.61,
                                             'change_1d_pct': -0.25,
                                             'change_7d_pct': -1.25,
                                             'change_30d_pct': -8.21},
                                    'FRXUSD': {'symbol': 'FRXUSD',
                                               'name': 'Frax USD',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': 0.9997414315143625,
                                               'supply_usd': 0.02,
                                               'share_pct': 0.0,
                                               'change_1d_pct': 0.0,
                                               'change_7d_pct': 0.0,
                                               'change_30d_pct': 0.0},
                                    'USDCBL': {'symbol': 'USDCBL',
                                               'name': 'Decibel Dollar',
                                               'peg_type': 'peggedUSD',
                                               'price_usd': None,
                                               'supply_usd': 17234481.02,
                                               'share_pct': 2.57,
                                               'change_1d_pct': 0.0,
                                               'change_7d_pct': 0.0,
                                               'change_30d_pct': -33.22},
                                    'MOD': {'symbol': 'MOD',
                                            'name': 'Move Dollar',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9965687424324414,
                                            'supply_usd': 3847.33,
                                            'share_pct': 0.0,
                                            'change_1d_pct': -43.0,
                                            'change_7d_pct': -43.0,
                                            'change_30d_pct': -67.8}},
                       'top_stablecoins': [{'symbol': 'USDT',
                                            'name': 'Tether',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.99884,
                                            'supply_usd': 459416663.25,
                                            'share_pct': 68.4,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': 0.0,
                                            'change_30d_pct': -1.08},
                                           {'symbol': 'USDC',
                                            'name': 'USD Coin',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.99981383675,
                                            'supply_usd': 177497236.2,
                                            'share_pct': 26.43,
                                            'change_1d_pct': -2.55,
                                            'change_7d_pct': 22.14,
                                            'change_30d_pct': -60.38},
                                           {'symbol': 'USD1',
                                            'name': 'World Liberty Financial USD',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9986,
                                            'supply_usd': 17532385.08,
                                            'share_pct': 2.61,
                                            'change_1d_pct': -0.25,
                                            'change_7d_pct': -1.25,
                                            'change_30d_pct': -8.21},
                                           {'symbol': 'USDCBL',
                                            'name': 'Decibel Dollar',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': None,
                                            'supply_usd': 17234481.02,
                                            'share_pct': 2.57,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': 0.0,
                                            'change_30d_pct': -33.22}],
                       'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'aptos_yields': {'min_pool_tvl_usd': 1000000.0,
                  'aptos_pools_total': 47,
                  'aptos_pools_above_min_tvl': 4,
                  'top_pools_by_tvl': [{'project': 'blackrock-buidl',
                                        'symbol': 'BUIDL',
                                        'pool_meta': None,
                                        'pool_id': 'bd0f5a2a-5d74-40bd-a7db-bf1538b314a2',
                                        'tvl_usd': 48708809.0,
                                        'apy_pct': 4.093,
                                        'apy_base_pct': 4.093,
                                        'apy_reward_pct': None,
                                        'apy_mean_30d_pct': 3.973,
                                        'stablecoin': False,
                                        'il_risk': 'no'},
                                       {'project': 'amnis-finance',
                                        'symbol': 'APT',
                                        'pool_meta': None,
                                        'pool_id': '490006e3-284b-4107-9bb9-99906b7880b2',
                                        'tvl_usd': 1515145.0,
                                        'apy_pct': 2.371,
                                        'apy_base_pct': 2.371,
                                        'apy_reward_pct': None,
                                        'apy_mean_30d_pct': 2.361,
                                        'stablecoin': False,
                                        'il_risk': 'no'},
                                       {'project': 'echelon-market',
                                        'symbol': 'APT',
                                        'pool_meta': None,
                                        'pool_id': 'cf6fa110-1204-486e-9cfe-6e83bace42b0',
                                        'tvl_usd': 1339047.0,
                                        'apy_pct': 0.085,
                                        'apy_base_pct': 0.085,
                                        'apy_reward_pct': 0.0,
                                        'apy_mean_30d_pct': 0.099,
                                        'stablecoin': False,
                                        'il_risk': 'no'}],
                  'top_stablecoin_pools_by_apy': [{'project': 'echelon-market',
                                                   'symbol': 'USDC',
                                                   'pool_meta': None,
                                                   'pool_id': '5a97dc57-ea99-4d8b-aac9-b1b8b80c6b60',
                                                   'tvl_usd': 1068603.0,
                                                   'apy_pct': 3.294,
                                                   'apy_base_pct': 2.27,
                                                   'apy_reward_pct': 1.024,
                                                   'apy_mean_30d_pct': 3.531,
                                                   'stablecoin': True,
                                                   'il_risk': 'no'}],
                  'tvl_weighted_stablecoin_apy_pct': 3.294,
                  'best_stablecoin_pool': {'project': 'echelon-market',
                                           'symbol': 'USDC',
                                           'pool_meta': None,
                                           'pool_id': '5a97dc57-ea99-4d8b-aac9-b1b8b80c6b60',
                                           'tvl_usd': 1068603.0,
                                           'apy_pct': 3.294,
                                           'apy_base_pct': 2.27,
                                           'apy_reward_pct': 1.024,
                                           'apy_mean_30d_pct': 3.531,
                                           'stablecoin': True,
                                           'il_risk': 'no'},
                  'projects': [{'project': 'blackrock-buidl',
                                'pools_above_min_tvl': 1,
                                'tvl_usd': 48708809.0,
                                'best_stable_apy_pct': None},
                               {'project': 'echelon-market',
                                'pools_above_min_tvl': 2,
                                'tvl_usd': 2407650.0,
                                'best_stable_apy_pct': 3.294}]},
 'summary': 'Aptos stablecoin supply $671.7M (-0.69% 1d, +4.99% 7d, -29.83% 30d; 7d net flow $31.9M); USDC '
            'dominance 26.43%, USDT dominance 68.4%. Featured: USDT $459.4M, USDC $177.5M, USD1 $17.5M, '
            'FRXUSD $0.02, USDCBL $17.2M, MOD $3.8k. 4 Aptos pools with TVL >= $1M; TVL-weighted stablecoin '
            'APY 3.294%; best stablecoin pool echelon-market USDC at 3.294% APY ($1.1M).'}

_APTOS_BR_EXAMPLE: dict = {'as_of': '2026-12-24T08:36:09+00:00',
 'chain': 'Aptos',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 671684612.9,
                   'stablecoin_change_1d_pct': -0.69,
                   'stablecoin_change_7d_pct': 4.99,
                   'stablecoin_change_30d_pct': -29.83,
                   'net_flow_7d_usd': 31949403.71,
                   'protocol_tvl_weighted_change_7d_pct': -1.22,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'aptos_chain': {'aptos_tvl_usd': 26677673.6,
                 'global_tvl_rank': 43,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60082828898.76,
                 'share_of_all_defi_tvl_pct': 0.044,
                 'chains_ranked_above': [{'chain': 'TON', 'tvl_usd': 30261368.64},
                                         {'chain': 'Vaulta', 'tvl_usd': 27879316.02}],
                 'chains_ranked_below': [{'chain': 'XRPL', 'tvl_usd': 25381281.29},
                                         {'chain': 'THORChain', 'tvl_usd': 24787703.35}],
                 'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.46},
                                 {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492732.58},
                                 {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                                 {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                 {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'top_protocols': {'leader': 'Decibel',
                   'leader_share_pct': 53.74,
                   'top3_share_pct': 76.58,
                   'hhi': 3222.0,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'Decibel',
                             'category': 'Derivatives',
                             'aptos_tvl_usd': 19319228.17,
                             'share_of_aptos_defi_pct': 53.74,
                             'tvl_change_1d_pct': -0.02,
                             'tvl_change_7d_pct': 0.04},
                            {'protocol': 'KAIO',
                             'category': 'RWA',
                             'aptos_tvl_usd': 5260326.77,
                             'share_of_aptos_defi_pct': 14.63,
                             'tvl_change_1d_pct': 0.0,
                             'tvl_change_7d_pct': 0.0},
                            {'protocol': 'Echelon Market',
                             'category': 'Lending',
                             'aptos_tvl_usd': 2953080.38,
                             'share_of_aptos_defi_pct': 8.21,
                             'tvl_change_1d_pct': 0.17,
                             'tvl_change_7d_pct': -3.31},
                            {'protocol': 'Amnis Finance',
                             'category': 'Liquid Staking',
                             'aptos_tvl_usd': 1641696.67,
                             'share_of_aptos_defi_pct': 4.57,
                             'tvl_change_1d_pct': 1.56,
                             'tvl_change_7d_pct': 4.65},
                            {'protocol': 'Propbase',
                             'category': 'RWA',
                             'aptos_tvl_usd': 1373357.41,
                             'share_of_aptos_defi_pct': 3.82,
                             'tvl_change_1d_pct': -0.08,
                             'tvl_change_7d_pct': 0.11}]},
 'stablecoins': {'total_aptos_stablecoin_supply_usd': 671684612.9,
                 'total_change_1d_pct': -0.69,
                 'total_change_7d_pct': 4.99,
                 'total_change_30d_pct': -29.83,
                 'net_flow_7d_usd': 31949403.71,
                 'usdc_dominance_pct': 26.43,
                 'usdt_dominance_pct': 68.4,
                 'featured': {'USDT': 459416663.25,
                              'USDC': 177497236.2,
                              'USD1': 17532385.08,
                              'FRXUSD': 0.02,
                              'USDCBL': 17234481.02,
                              'MOD': 3847.33}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 3.294,
                'best_stablecoin_pool': {'project': 'echelon-market',
                                         'symbol': 'USDC',
                                         'pool_meta': None,
                                         'pool_id': '5a97dc57-ea99-4d8b-aac9-b1b8b80c6b60',
                                         'tvl_usd': 1068603.0,
                                         'apy_pct': 3.294,
                                         'apy_base_pct': 2.27,
                                         'apy_reward_pct': 1.024,
                                         'apy_mean_30d_pct': 3.531,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'echelon-market',
                                                 'symbol': 'USDC',
                                                 'pool_meta': None,
                                                 'pool_id': '5a97dc57-ea99-4d8b-aac9-b1b8b80c6b60',
                                                 'tvl_usd': 1068603.0,
                                                 'apy_pct': 3.294,
                                                 'apy_base_pct': 2.27,
                                                 'apy_reward_pct': 1.024,
                                                 'apy_mean_30d_pct': 3.531,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'blackrock-buidl',
                                      'symbol': 'BUIDL',
                                      'pool_meta': None,
                                      'pool_id': 'bd0f5a2a-5d74-40bd-a7db-bf1538b314a2',
                                      'tvl_usd': 48708809.0,
                                      'apy_pct': 4.093,
                                      'apy_base_pct': 4.093,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 3.973,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'amnis-finance',
                                      'symbol': 'APT',
                                      'pool_meta': None,
                                      'pool_id': '490006e3-284b-4107-9bb9-99906b7880b2',
                                      'tvl_usd': 1515145.0,
                                      'apy_pct': 2.371,
                                      'apy_base_pct': 2.371,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 2.361,
                                      'stablecoin': False,
                                      'il_risk': 'no'}]},
 'agent_brief': 'Aptos holds $26.7M TVL, #43 among 426 chains (0.044% of all DeFi TVL). Aptos stablecoin '
                'supply is $671.7M (-0.69% 1d, +4.99% 7d), signalling inflows; USDC dominance 26.43%, USDT '
                'dominance 68.4%. Decibel leads Aptos DeFi with 53.74% share (top-3 76.58%, HHI 3222.0, '
                'highly_concentrated). TVL-weighted Aptos stablecoin APY is 3.294%, with echelon-market USDC '
                'best at 3.294% ($1.1M TVL). Informational only; not financial advice.'}


APTOS_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/aptos-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Aptos ecosystem size and structure: live Aptos chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Aptos DeFi protocols by Aptos TVL (Decibel, KAIO, "
            "Echelon Market, Amnis Finance, Hyperion, Thala and others) with category, 1d/7d growth and share; protocol "
            "concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, with "
            "stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _APTOS_NO_PARAMS,
        "output_example": _APTOS_TVL_EXAMPLE,
        "tags": ["aptos", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/aptos-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Aptos stablecoin flows and yields: live Aptos stablecoin supply breakdown (USDT, "
            "USDC, USD1, USDCBL, MOD, frxUSD) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT "
            "dominance; top Aptos DeFi yield pools (Aries Markets, Amnis Finance, Thala, Echelon, Hyperion, Merkle Trade and others, "
            "TVL >= $1M) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _APTOS_NO_PARAMS,
        "output_example": _APTOS_YS_EXAMPLE,
        "tags": ["aptos", "stablecoins", "yields", "flows"],
    },
    "/v1/aptos-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need an Aptos ecosystem call: structured agent brief combining the Aptos capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT dominance, and top Aptos yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _APTOS_NO_PARAMS,
        "output_example": _APTOS_BR_EXAMPLE,
        "tags": ["aptos", "ecosystem", "brief", "agent"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **APTOS_PRODUCTS}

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


@app.get("/v1/sentiment-dominance")
async def v1_sentiment_dominance() -> JSONResponse:
    return await _guard(sentiment_dominance())


@app.get("/v1/sector-rotation")
async def v1_sector_rotation() -> JSONResponse:
    return await _guard(sector_rotation())


@app.get("/v1/market-regime-brief")
async def v1_market_regime_brief() -> JSONResponse:
    return await _guard(market_regime_brief())


async def _run_aptos(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/aptos-tvl-protocols")
async def v1_aptos_tvl_protocols() -> JSONResponse:
    return await _run_aptos(aptos_tvl_protocols())


@app.get("/v1/aptos-yields-stablecoins")
async def v1_aptos_yields_stablecoins() -> JSONResponse:
    return await _run_aptos(aptos_yields_stablecoins())


@app.get("/v1/aptos-ecosystem-brief")
async def v1_aptos_ecosystem_brief() -> JSONResponse:
    return await _run_aptos(aptos_ecosystem_brief())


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
        "aptos_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in APTOS_PRODUCTS.items()},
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
            "GET /v1/sentiment-dominance": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/sector-rotation": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/market-regime-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Aptos Ecosystem Intel]" for path, p in APTOS_PRODUCTS.items()},
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }
