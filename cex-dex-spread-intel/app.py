"""Crypto Spot CEX vs DEX Spread & Arbitrage Scanner — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from soneiumeco import soneium_ecosystem_brief, soneium_tvl_protocols, soneium_yields_stablecoins
from polyeco import polygon_ecosystem_brief, polygon_tvl_protocols, polygon_yields_stablecoins
from scanner import cex_dex_spreads, cross_cex_arb, execution_venue_brief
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
DEFAULT_PUBLIC_BASE_URL = "https://cex-dex-spread-intel.onrender.com"
PORT = int(os.getenv("PORT", "8418"))

SERVICE_NAME = "Crypto Spot CEX vs DEX Spread & Arbitrage Scanner"
SERVICE_DESCRIPTION = (
    "x402-paid crypto spot market microstructure intelligence for agents, from free public APIs: CEX spot tickers from Coinbase, "
    "Kraken, OKX, Bitstamp and Gemini, and DEX prices from DexScreener (top-liquidity pool per token) with DeFiLlama fallback, "
    "across 15 liquid tokens (ETH, BTC/WBTC, SOL, LINK, UNI, AAVE, ARB, OP, LDO, CRV, SKY, PENDLE, AERO, SUI, AVAX). Returns live "
    "CEX-vs-DEX price dislocations in bps with direction, DEX venue and liquidity and net-of-fee arb signals; cross-CEX bid/ask "
    "spreads and executable arbitrage opportunities (buy-low venue, sell-high venue); and an execution-venue brief recommending the "
    "best venue to buy and sell (CEX vs DEX). No query parameters required. Pay per call in USDC on Base."
)

_SYM = {"type": "string", "description": "Optional token symbol, e.g. ETH, BTC, SOL, LINK (aliases WETH, WBTC, XBT, MKR->SKY). Omitted = all tracked tokens"}
_FILTER_SCHEMA = {
    "symbol": _SYM,
    "min_spread_bps": {"type": "number", "description": "Optional minimum absolute dislocation (CEX-DEX) or gross spread (cross-CEX) in bps"},
    "limit": {"type": "integer", "default": 20, "description": "Optional max rows (1-100, default 20)"},
}
_BRIEF_SCHEMA = {"symbol": {**_SYM, "description": "Optional token symbol. Omitted = market-wide execution venue brief across all tracked tokens"}}

_CD_EXAMPLE: dict = {'as_of': '2026-12-24T04:02:37+00:00',
 'cex_venues_ok': ['bitstamp', 'coinbase', 'gemini'],
 'dex_sources': {'dexscreener': 15, 'defillama': 0},
 'usdt_usd': 0.998755,
 'stale_cache': False,
 'upstream_errors': [],
 'excluded_venue_quotes': ['gemini OP: bid-ask 1110 bps too wide',
                           'gemini CRV: bid-ask 489 bps too wide',
                           'bitstamp SKY: bid-ask 6618 bps too wide'],
 'tokens_tracked': ['ETH', 'BTC', 'SOL'],
 'filters': {'symbol': None, 'min_spread_bps': 0.0, 'limit': 20},
 'count': 15,
 'matched': 15,
 'missing': [],
 'actionable_count': 1,
 'spreads': [{'symbol': 'PENDLE',
              'name': 'Pendle',
              'cex_median_mid': 0.9225,
              'cex_best_bid': 0.92225037,
              'cex_best_bid_venue': 'okx',
              'cex_best_ask': 0.92264987,
              'cex_best_ask_venue': 'okx',
              'cex_venues': 3,
              'cex_per_venue': {'coinbase': {'bid': 0.9217, 'ask': 0.9233, 'mid': 0.9225, 'quote': 'USD', 'spread_bps': 17.34},
                                'kraken': {'bid': 0.922, 'ask': 0.924, 'mid': 0.923, 'quote': 'USD', 'spread_bps': 21.67}},
              'dex': {'price_usd': 0.9272,
                      'source': 'dexscreener',
                      'chain': 'ethereum',
                      'dex': 'uniswap',
                      'pair': 'PENDLE/WETH',
                      'pair_address': '0x57aF956d3E2cCa3B86f3D8C6772C03ddca3eAacB',
                      'liquidity_usd': 416755.37,
                      'volume_24h_usd': 62245.4,
                      'price_change_24h_pct': 0.1,
                      'low_liquidity': False,
                      'url': 'https://dexscreener.com/ethereum/0x57af956d3e2cca3b86f3d8c6772c03ddca3eaacb'},
              'dislocation_bps': 50.95,
              'abs_dislocation_bps': 50.95,
              'direction': 'dex_premium',
              'dex_vs_best_bid_bps': 53.67,
              'dex_vs_best_ask_bps': 49.32,
              'arb': {'buy_venue': 'cex:okx',
                      'buy_price': 0.92264987,
                      'sell_venue': 'dex:uniswap',
                      'sell_price': 0.9272,
                      'buy_fee_bps': 10.0,
                      'sell_fee_bps': 30.0,
                      'gross_executable_bps': 49.32,
                      'net_of_fees_bps': 9.32,
                      'signal': 'actionable'},
              'rank': 1},
             {'symbol': 'SKY',
              'name': 'Sky (ex-Maker)',
              'cex_median_mid': 0.044105021,
              'cex_best_bid': 0.0441,
              'cex_best_bid_venue': 'coinbase',
              'cex_best_ask': 0.044115008,
              'cex_best_ask_venue': 'okx',
              'cex_venues': 3,
              'cex_per_venue': {'coinbase': {'bid': 0.0441, 'ask': 0.04412, 'mid': 0.04411, 'quote': 'USD', 'spread_bps': 4.53},
                                'kraken': {'bid': 0.04409, 'ask': 0.04412, 'mid': 0.044105, 'quote': 'USD', 'spread_bps': 6.8}},
              'dex': {'price_usd': 0.04429,
                      'source': 'dexscreener',
                      'chain': 'ethereum',
                      'dex': 'uniswap',
                      'pair': 'SKY/WETH',
                      'pair_address': '0x764510aB1d39CF300e7abe8F5B8977D18F290628',
                      'liquidity_usd': 1270204.65,
                      'volume_24h_usd': 1092668.45,
                      'price_change_24h_pct': 0.49,
                      'low_liquidity': False,
                      'url': 'https://dexscreener.com/ethereum/0x764510ab1d39cf300e7abe8f5b8977d18f290628'},
              'dislocation_bps': 41.94,
              'abs_dislocation_bps': 41.94,
              'direction': 'dex_premium',
              'dex_vs_best_bid_bps': 43.08,
              'dex_vs_best_ask_bps': 39.67,
              'arb': {'buy_venue': 'cex:okx',
                      'buy_price': 0.044115008,
                      'sell_venue': 'dex:uniswap',
                      'sell_price': 0.04429,
                      'buy_fee_bps': 10.0,
                      'sell_fee_bps': 30.0,
                      'gross_executable_bps': 39.67,
                      'net_of_fees_bps': -0.33,
                      'signal': 'watch'},
              'rank': 2},
             {'symbol': 'AERO',
              'name': 'Aerodrome (Base)',
              'cex_median_mid': 0.3793225,
              'cex_best_bid': 0.3793,
              'cex_best_bid_venue': 'kraken',
              'cex_best_ask': 0.37931,
              'cex_best_ask_venue': 'coinbase',
              'cex_venues': 4,
              'cex_per_venue': {'bitstamp': {'bid': 0.37878, 'ask': 0.38005, 'mid': 0.379415, 'quote': 'USD', 'spread_bps': 33.47},
                                'coinbase': {'bid': 0.37915, 'ask': 0.37931, 'mid': 0.37923, 'quote': 'USD', 'spread_bps': 4.22}},
              'dex': {'price_usd': 0.3802,
                      'source': 'dexscreener',
                      'chain': 'base',
                      'dex': 'aerodrome',
                      'pair': 'AERO/USDC',
                      'pair_address': '0x6cDcb1C4A4D1C3C6d054b27AC5B77e89eAFb971d',
                      'liquidity_usd': 2386726.6,
                      'volume_24h_usd': 138636.24,
                      'price_change_24h_pct': 0.82,
                      'low_liquidity': False,
                      'url': 'https://dexscreener.com/base/0x6cdcb1c4a4d1c3c6d054b27ac5b77e89eafb971d'},
              'dislocation_bps': 23.13,
              'abs_dislocation_bps': 23.13,
              'direction': 'dex_premium',
              'dex_vs_best_bid_bps': 23.73,
              'dex_vs_best_ask_bps': 23.46,
              'arb': {'buy_venue': 'cex:coinbase',
                      'buy_price': 0.37931,
                      'sell_venue': 'dex:aerodrome',
                      'sell_price': 0.3802,
                      'buy_fee_bps': 60.0,
                      'sell_fee_bps': 30.0,
                      'gross_executable_bps': 23.46,
                      'net_of_fees_bps': -66.54,
                      'signal': 'none'},
              'rank': 3}],
 'summary': '15 token(s) with CEX-vs-DEX data; largest dislocation PENDLE +50.95 bps (dex_premium), net-of-fee +9.32 bps; 1 actionable '
            'after assumed fees.',
 'fee_assumptions': 'Net-of-fee figures subtract assumed retail taker fees (bps): coinbase 60, kraken 40, okx 10, bitstamp 30, gemini 40, '
                    'DEX pool 30; DEX gas, price impact, withdrawal/transfer costs and latency are not included. Cross-venue arbs also '
                    'require pre-funded inventory on both venues.',
 'methodology': 'dislocation_bps = (DEX top-liquidity pool price / median CEX mid - 1) * 1e4; direction dex_premium = DEX above CEX. '
                'Executable arb uses the CEX best ask (buy on CEX, sell on DEX) or best bid (buy on DEX, sell on CEX). DEX price = '
                'DexScreener tokens/v1 top-liquidity pair for the canonical token on its home chain; DeFiLlama coins fallback.'}
_XC_EXAMPLE: dict = {'as_of': '2026-12-24T04:02:37+00:00',
 'cex_venues_ok': ['bitstamp', 'coinbase', 'gemini'],
 'dex_sources': {'dexscreener': 15, 'defillama': 0},
 'usdt_usd': 0.998755,
 'stale_cache': False,
 'upstream_errors': [],
 'excluded_venue_quotes': ['gemini OP: bid-ask 1110 bps too wide',
                           'gemini CRV: bid-ask 489 bps too wide',
                           'bitstamp SKY: bid-ask 6618 bps too wide'],
 'tokens_tracked': ['ETH', 'BTC', 'SOL'],
 'filters': {'symbol': None, 'min_spread_bps': 0.0, 'limit': 20},
 'count': 15,
 'matched': 15,
 'missing': [],
 'positive_executable_count': 4,
 'actionable_count': 0,
 'opportunities': [{'symbol': 'ARB',
                    'name': 'Arbitrum',
                    'venues': 5,
                    'highest_mid_venue': 'gemini',
                    'highest_mid': 0.10665,
                    'lowest_mid_venue': 'okx',
                    'lowest_mid': 0.10623757,
                    'gross_mid_spread_bps': 38.82,
                    'buy_low_venue': 'okx',
                    'buy_ask': 0.10624756,
                    'sell_high_venue': 'gemini',
                    'sell_bid': 0.1066,
                    'executable_spread_bps': 33.17,
                    'net_of_fees_bps': -16.83,
                    'signal': 'watch',
                    'per_venue': {'bitstamp': {'bid': 0.106212, 'ask': 0.106275, 'mid': 0.1062435, 'quote': 'USD', 'spread_bps': 5.93},
                                  'coinbase': {'bid': 0.10618, 'ask': 0.1063, 'mid': 0.10624, 'quote': 'USD', 'spread_bps': 11.3}},
                    'rank': 1},
                   {'symbol': 'ETH',
                    'name': 'Ether (WETH)',
                    'venues': 5,
                    'highest_mid_venue': 'kraken',
                    'highest_mid': 1528.145,
                    'lowest_mid_venue': 'coinbase',
                    'lowest_mid': 1527.84,
                    'gross_mid_spread_bps': 2.0,
                    'buy_low_venue': 'bitstamp',
                    'buy_ask': 1527.88,
                    'sell_high_venue': 'kraken',
                    'sell_bid': 1528.14,
                    'executable_spread_bps': 1.7,
                    'net_of_fees_bps': -68.3,
                    'signal': 'watch',
                    'per_venue': {'bitstamp': {'bid': 1527.87, 'ask': 1527.88, 'mid': 1527.875, 'quote': 'USD', 'spread_bps': 0.07},
                                  'coinbase': {'bid': 1527.76, 'ask': 1527.92, 'mid': 1527.84, 'quote': 'USD', 'spread_bps': 1.05}},
                    'rank': 2},
                   {'symbol': 'BTC',
                    'name': 'Bitcoin (WBTC)',
                    'venues': 5,
                    'highest_mid_venue': 'kraken',
                    'highest_mid': 47125.85,
                    'lowest_mid_venue': 'coinbase',
                    'lowest_mid': 47118.115,
                    'gross_mid_spread_bps': 1.64,
                    'buy_low_venue': 'coinbase',
                    'buy_ask': 47118.12,
                    'sell_high_venue': 'kraken',
                    'sell_bid': 47125.8,
                    'executable_spread_bps': 1.63,
                    'net_of_fees_bps': -98.37,
                    'signal': 'watch',
                    'per_venue': {'bitstamp': {'bid': 47119.73, 'ask': 47119.74, 'mid': 47119.735, 'quote': 'USD', 'spread_bps': 0.0},
                                  'coinbase': {'bid': 47118.11, 'ask': 47118.12, 'mid': 47118.115, 'quote': 'USD', 'spread_bps': 0.0}},
                    'rank': 3}],
 'summary': '15 token(s) quoted on 2+ CEXs; best executable cross-CEX spread ARB buy okx @ 0.10624756 / sell gemini @ 0.1066 = +33.17 bps '
            '(net -16.83); 4 with positive executable spread, 0 actionable after assumed fees.',
 'fee_assumptions': 'Net-of-fee figures subtract assumed retail taker fees (bps): coinbase 60, kraken 40, okx 10, bitstamp 30, gemini 40, '
                    'DEX pool 30; DEX gas, price impact, withdrawal/transfer costs and latency are not included. Cross-venue arbs also '
                    'require pre-funded inventory on both venues.',
 'methodology': 'gross_mid_spread_bps = highest venue mid / lowest venue mid - 1. executable_spread_bps = highest bid on one venue / '
                'lowest ask on a different venue - 1 (what a taker could actually capture before fees). OKX USDT pairs are converted to '
                'USD with USDT-USD.'}
_BRIEF_EXAMPLE: dict = {'as_of': '2026-12-24T04:02:37+00:00',
 'cex_venues_ok': ['bitstamp', 'coinbase', 'gemini'],
 'dex_sources': {'dexscreener': 15, 'defillama': 0},
 'usdt_usd': 0.998755,
 'stale_cache': False,
 'upstream_errors': [],
 'excluded_venue_quotes': ['gemini OP: bid-ask 1110 bps too wide',
                           'gemini CRV: bid-ask 489 bps too wide',
                           'bitstamp SKY: bid-ask 6618 bps too wide'],
 'tokens_tracked': ['ETH', 'BTC', 'SOL'],
 'scope': 'market-wide',
 'tokens': [{'symbol': 'ETH',
             'name': 'Ether (WETH)',
             'best_buy': {'venue': 'cex:bitstamp', 'price': 1527.88, 'venue_type': 'cex'},
             'best_sell': {'venue': 'dex:uniswap', 'price': 1528.58, 'venue_type': 'dex'},
             'best_buy_fee_adjusted': {'venue': 'cex:okx', 'effective_price_incl_fee': 1529.4533, 'savings_vs_next_bps': 19.68},
             'best_sell_fee_adjusted': {'venue': 'cex:okx', 'effective_price_incl_fee': 1526.3875, 'gain_vs_next_bps': 15.7},
             'cex_median_mid': 1527.92,
             'cex_venues': 5,
             'dex': {'price_usd': 1528.58,
                     'source': 'dexscreener',
                     'chain': 'ethereum',
                     'dex': 'uniswap',
                     'pair': 'WETH/USDC',
                     'pair_address': '0x88e6A0c2dDD26FEEb64F039a2c41296FcB3f5640',
                     'liquidity_usd': 57170393.3,
                     'volume_24h_usd': 24854903.24,
                     'price_change_24h_pct': 0.9,
                     'low_liquidity': False,
                     'url': 'https://dexscreener.com/ethereum/0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640'},
             'cex_dex_dislocation_bps': 4.32,
             'cex_dex_direction': 'dex_premium',
             'cex_dex_arb': {'buy_venue': 'cex:bitstamp',
                             'buy_price': 1527.88,
                             'sell_venue': 'dex:uniswap',
                             'sell_price': 1528.58,
                             'buy_fee_bps': 30.0,
                             'sell_fee_bps': 30.0,
                             'gross_executable_bps': 4.58,
                             'net_of_fees_bps': -55.42,
                             'signal': 'none'},
             'cross_cex': {'buy_low_venue': 'bitstamp',
                           'buy_ask': 1527.88,
                           'sell_high_venue': 'kraken',
                           'sell_bid': 1528.14,
                           'gross_mid_spread_bps': 2.0,
                           'executable_spread_bps': 1.7,
                           'net_of_fees_bps': -68.3,
                           'signal': 'watch'}},
            {'symbol': 'BTC',
             'name': 'Bitcoin (WBTC)',
             'best_buy': {'venue': 'cex:coinbase', 'price': 47118.12, 'venue_type': 'cex'},
             'best_sell': {'venue': 'dex:uniswap', 'price': 47159.88, 'venue_type': 'dex'},
             'best_buy_fee_adjusted': {'venue': 'cex:okx', 'effective_price_incl_fee': 47167.182, 'savings_vs_next_bps': 19.91},
             'best_sell_fee_adjusted': {'venue': 'cex:okx', 'effective_price_incl_fee': 47072.843, 'gain_vs_next_bps': 11.58},
             'cex_median_mid': 47120.012,
             'cex_venues': 5,
             'dex': {'price_usd': 47159.88,
                     'source': 'dexscreener',
                     'chain': 'ethereum',
                     'dex': 'uniswap',
                     'pair': 'WBTC/WETH',
                     'pair_address': '0x4585FE77225b41b697C938B018E2Ac67Ac5a20c0',
                     'liquidity_usd': 30417652.5,
                     'volume_24h_usd': 16342016.66,
                     'price_change_24h_pct': 0.36,
                     'low_liquidity': False,
                     'url': 'https://dexscreener.com/ethereum/0x4585fe77225b41b697c938b018e2ac67ac5a20c0'},
             'cex_dex_dislocation_bps': 8.46,
             'cex_dex_direction': 'dex_premium',
             'cex_dex_arb': {'buy_venue': 'cex:coinbase',
                             'buy_price': 47118.12,
                             'sell_venue': 'dex:uniswap',
                             'sell_price': 47159.88,
                             'buy_fee_bps': 60.0,
                             'sell_fee_bps': 30.0,
                             'gross_executable_bps': 8.86,
                             'net_of_fees_bps': -81.14,
                             'signal': 'none'},
             'cross_cex': {'buy_low_venue': 'coinbase',
                           'buy_ask': 47118.12,
                           'sell_high_venue': 'kraken',
                           'sell_bid': 47125.8,
                           'gross_mid_spread_bps': 1.64,
                           'executable_spread_bps': 1.63,
                           'net_of_fees_bps': -98.37,
                           'signal': 'watch'}},
            {'symbol': 'SOL',
             'name': 'Solana',
             'best_buy': {'venue': 'cex:coinbase', 'price': 59.02, 'venue_type': 'cex'},
             'best_sell': {'venue': 'dex:meteora', 'price': 59.033, 'venue_type': 'dex'},
             'best_buy_fee_adjusted': {'venue': 'cex:okx', 'effective_price_incl_fee': 59.085447, 'savings_vs_next_bps': 19.57},
             'best_sell_fee_adjusted': {'venue': 'cex:okx', 'effective_price_incl_fee': 58.957417, 'gain_vs_next_bps': 17.25},
             'cex_median_mid': 59.021427,
             'cex_venues': 5,
             'dex': {'price_usd': 59.033,
                     'source': 'dexscreener',
                     'chain': 'solana',
                     'dex': 'meteora',
                     'pair': 'SOL/USDC',
                     'pair_address': 'HTvjzsfX3yU6BUodCjZ5vZkUrAxMDTrBs3CJaq43ashR',
                     'liquidity_usd': 130296.75,
                     'volume_24h_usd': 3932170.86,
                     'price_change_24h_pct': 1.15,
                     'low_liquidity': False,
                     'url': 'https://dexscreener.com/solana/htvjzsfx3yu6buodcjz5vzkuraxmdtrbs3cjaq43ashr'},
             'cex_dex_dislocation_bps': 1.96,
             'cex_dex_direction': 'dex_premium',
             'cex_dex_arb': {'buy_venue': 'cex:coinbase',
                             'buy_price': 59.02,
                             'sell_venue': 'dex:meteora',
                             'sell_price': 59.033,
                             'buy_fee_bps': 60.0,
                             'sell_fee_bps': 30.0,
                             'gross_executable_bps': 2.2,
                             'net_of_fees_bps': -87.8,
                             'signal': 'none'},
             'cross_cex': {'buy_low_venue': 'coinbase',
                           'buy_ask': 59.02,
                           'sell_high_venue': 'gemini',
                           'sell_bid': 59.029,
                           'gross_mid_spread_bps': 2.54,
                           'executable_spread_bps': 1.52,
                           'net_of_fees_bps': -98.48,
                           'signal': 'watch'}}],
 'largest_cex_dex_dislocations': [{'symbol': 'PENDLE',
                                   'dislocation_bps': 50.95,
                                   'direction': 'dex_premium',
                                   'net_of_fees_bps': 9.32,
                                   'signal': 'actionable'},
                                  {'symbol': 'SKY',
                                   'dislocation_bps': 41.94,
                                   'direction': 'dex_premium',
                                   'net_of_fees_bps': -0.33,
                                   'signal': 'watch'},
                                  {'symbol': 'AERO',
                                   'dislocation_bps': 23.13,
                                   'direction': 'dex_premium',
                                   'net_of_fees_bps': -66.54,
                                   'signal': 'none'}],
 'actionable_symbols': ['PENDLE'],
 'venue_preference': {'dex_best_buy_count': 3, 'dex_best_sell_count': 11, 'tokens': 15},
 'agent_brief': 'Execution venue brief for 15 tracked tokens (5 CEX venues live: bitstamp, coinbase, gemini, kraken, okx). DEX beats every '
                'CEX ask as the cheapest buy venue for 3 token(s) and beats every CEX bid as the best sell venue for 11 token(s); CEX '
                'venues win the rest (before fees). Largest CEX-vs-DEX dislocations: PENDLE +50.95 bps (dex_premium, net +9.32); SKY '
                '+41.94 bps (dex_premium, net -0.33); AERO +23.13 bps (dex_premium, net -66.54). Best cross-CEX executable spreads: ARB '
                'buy okx / sell gemini +33.17 bps; ETH buy bitstamp / sell kraken +1.7 bps; BTC buy coinbase / sell kraken +1.63 bps. '
                'Actionable after assumed fees: PENDLE.',
 'fee_assumptions': 'Net-of-fee figures subtract assumed retail taker fees (bps): coinbase 60, kraken 40, okx 10, bitstamp 30, gemini 40, '
                    'DEX pool 30; DEX gas, price impact, withdrawal/transfer costs and latency are not included. Cross-venue arbs also '
                    'require pre-funded inventory on both venues.',
 'methodology': 'Best buy/sell venue = lowest ask (buy) / highest bid (sell) across CEXs compared with the DEX pool price; fee-adjusted '
                'variants add assumed taker / pool fees. Low-liquidity DEX pools (< $50k) are excluded from venue recommendations. '
                'Informational only, not trading advice.'}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/cex-dex-spreads": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live CEX vs DEX price dislocations: for 15 liquid tokens (ETH, BTC, SOL, LINK, UNI, AAVE, ARB, OP, "
            "LDO, CRV, SKY, PENDLE, AERO, SUI, AVAX) the CEX median mid, best bid / best ask and venue, per-venue CEX quotes, the "
            "top-liquidity DEX pool price, venue, chain and liquidity, dislocation in bps and direction (dex_premium / cex_premium), "
            "and an executable arbitrage leg with gross and net-of-fee bps and signal. Ranked by absolute dislocation. Optional "
            "symbol, min_spread_bps, limit. No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _FILTER_SCHEMA},
        "output_example": _CD_EXAMPLE,
        "tags": ["crypto", "cex", "dex", "spread", "arbitrage", "dexscreener"],
    },
    "/v1/cross-cex-arb": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live cross-exchange spot arbitrage: per token the bid/ask on Coinbase, Kraken, OKX, Bitstamp and "
            "Gemini, the buy-low venue (lowest ask) and sell-high venue (highest bid), gross mid spread in bps, executable "
            "bid-vs-ask spread in bps and net-of-fee bps with signal, ranked by executable spread. Optional symbol, min_spread_bps, "
            "limit. No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _FILTER_SCHEMA},
        "output_example": _XC_EXAMPLE,
        "tags": ["crypto", "cex", "arbitrage", "cross-exchange", "spread", "orderbook"],
    },
    "/v1/execution-venue-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need to choose where to execute a spot trade: best venue to buy and to sell (CEX vs DEX, before and after "
            "assumed fees) per token, CEX-vs-DEX dislocation and arb signal, cross-CEX opportunity, the largest dislocations and a "
            "structured agent brief. Optional symbol; omitted = market-wide brief across all tracked tokens. No query parameters required"
        ),
        "input": {},
        "schema": {"properties": _BRIEF_SCHEMA},
        "output_example": _BRIEF_EXAMPLE,
        "tags": ["crypto", "execution", "venue", "best-execution", "arbitrage", "brief"],
    },
}



# --- Milestone #32: Polygon Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped) so each Bazaar extension stays under PayAI's
# discovery size limit; the live paid responses are unchanged and return full lists.
_POLY_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_POLY_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T08:12:56+00:00',
 'chain': 'Polygon',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'polygon_chain': {'polygon_tvl_usd': 595967257.07,
                   'global_tvl_rank': 10,
                   'chains_ranked': 426,
                   'all_chains_tvl_usd': 60082828608.48,
                   'share_of_all_defi_tvl_pct': 0.992,
                   'chains_ranked_above': [{'chain': 'Robinhood Chain', 'tvl_usd': 989916002.41},
                                           {'chain': 'Monad', 'tvl_usd': 633498889.19}],
                   'chains_ranked_below': [{'chain': 'Arc', 'tvl_usd': 576659905.45},
                                           {'chain': 'Anubis', 'tvl_usd': 456221418.7}],
                   'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.41},
                                   {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492843.93},
                                   {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                                   {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                   {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'polygon_defi': {'polygon_defi_protocols_count': 468,
                  'sum_polygon_defi_protocol_tvl_usd': 626516580.1,
                  'top_protocols': [{'rank': 1,
                                     'protocol': 'Polymarket International',
                                     'slug': 'polymarket-international',
                                     'category': 'Prediction Market',
                                     'parent_protocol': 'parent#polymarket',
                                     'polygon_tvl_usd': 296921539.06,
                                     'share_of_polygon_defi_pct': 47.39,
                                     'tvl_change_1d_pct': 2.07,
                                     'tvl_change_7d_pct': 1.94,
                                     'overlaps_underlying': False},
                                    {'rank': 2,
                                     'protocol': 'Aave V3',
                                     'slug': 'aave-v3',
                                     'category': 'Lending',
                                     'parent_protocol': 'parent#aave',
                                     'polygon_tvl_usd': 87019009.27,
                                     'share_of_polygon_defi_pct': 13.89,
                                     'tvl_change_1d_pct': 1.0,
                                     'tvl_change_7d_pct': 6.3,
                                     'overlaps_underlying': False},
                                    {'rank': 3,
                                     'protocol': 'Polymarket Perps',
                                     'slug': 'polymarket-perps',
                                     'category': 'Derivatives',
                                     'parent_protocol': 'parent#polymarket',
                                     'polygon_tvl_usd': 69851987.84,
                                     'share_of_polygon_defi_pct': 11.15,
                                     'tvl_change_1d_pct': 0.06,
                                     'tvl_change_7d_pct': 0.92,
                                     'overlaps_underlying': False},
                                    {'rank': 4,
                                     'protocol': 'Quickswap Dex',
                                     'slug': 'quickswap-dex',
                                     'category': 'Dexs',
                                     'parent_protocol': 'parent#quickswap',
                                     'polygon_tvl_usd': 28071884.17,
                                     'share_of_polygon_defi_pct': 4.48,
                                     'tvl_change_1d_pct': -3.16,
                                     'tvl_change_7d_pct': -12.17,
                                     'overlaps_underlying': False},
                                    {'rank': 5,
                                     'protocol': 'RNT Lend',
                                     'slug': 'rnt-lend',
                                     'category': 'Lending',
                                     'parent_protocol': None,
                                     'polygon_tvl_usd': 20621369.57,
                                     'share_of_polygon_defi_pct': 3.29,
                                     'tvl_change_1d_pct': -0.41,
                                     'tvl_change_7d_pct': 0.67,
                                     'overlaps_underlying': False},
                                    {'rank': 6,
                                     'protocol': 'Uniswap V3',
                                     'slug': 'uniswap-v3',
                                     'category': 'Dexs',
                                     'parent_protocol': 'parent#uniswap',
                                     'polygon_tvl_usd': 16993109.03,
                                     'share_of_polygon_defi_pct': 2.71,
                                     'tvl_change_1d_pct': 0.74,
                                     'tvl_change_7d_pct': 7.17,
                                     'overlaps_underlying': False},
                                    {'rank': 7,
                                     'protocol': 'Uniswap V2',
                                     'slug': 'uniswap-v2',
                                     'category': 'Dexs',
                                     'parent_protocol': 'parent#uniswap',
                                     'polygon_tvl_usd': 15476554.07,
                                     'share_of_polygon_defi_pct': 2.47,
                                     'tvl_change_1d_pct': 1.42,
                                     'tvl_change_7d_pct': 7.46,
                                     'overlaps_underlying': False},
                                    {'rank': 8,
                                     'protocol': 'Uniswap V4',
                                     'slug': 'uniswap-v4',
                                     'category': 'Dexs',
                                     'parent_protocol': 'parent#uniswap',
                                     'polygon_tvl_usd': 12034725.12,
                                     'share_of_polygon_defi_pct': 1.92,
                                     'tvl_change_1d_pct': 0.91,
                                     'tvl_change_7d_pct': 3.81,
                                     'overlaps_underlying': False}],
                  'concentration': {'hhi': 2620.7,
                                    'hhi_label': 'highly_concentrated',
                                    'top3_share_pct': 72.43,
                                    'leader': 'Polymarket International',
                                    'leader_share_pct': 47.39,
                                    'basis': 'share of summed Polygon TVL across DeFi protocols (excludes CEX/Bridge '
                                             'categories)'},
                  'tvl_weighted_change_1d_pct': 1.1,
                  'tvl_weighted_change_7d_pct': 1.73,
                  'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                 'momentum proxy.',
                  'category_breakdown': [{'category': 'Prediction Market',
                                          'polygon_tvl_usd': 296962661.09,
                                          'share_pct': 47.4},
                                         {'category': 'Lending', 'polygon_tvl_usd': 126319166.89, 'share_pct': 20.16},
                                         {'category': 'Dexs', 'polygon_tvl_usd': 95249063.44, 'share_pct': 15.2},
                                         {'category': 'Derivatives',
                                          'polygon_tvl_usd': 70618202.83,
                                          'share_pct': 11.27},
                                         {'category': 'RWA', 'polygon_tvl_usd': 9261349.14, 'share_pct': 1.48},
                                         {'category': 'Yield', 'polygon_tvl_usd': 7340846.65, 'share_pct': 1.17}],
                  'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'polygon_tvl_usd': 60679496.65},
                                       {'protocol': 'Poloniex', 'category': 'CEX', 'polygon_tvl_usd': 56834884.14},
                                       {'protocol': 'Bybit', 'category': 'CEX', 'polygon_tvl_usd': 41087094.15}]},
 'summary': 'Polygon chain TVL is $596.0M, rank #10 of 426 chains (0.992% of all-chain DeFi TVL). Top Polygon DeFi '
            'protocols: Polymarket International $296.9M, Aave V3 $87.0M, Polymarket Perps $69.9M. Top-3 share 72.43%, '
            'HHI 2620.7 (highly_concentrated); TVL-weighted protocol change +1.10% 1d / +1.73% 7d.'}

_POLY_YS_EXAMPLE: dict = {'as_of': '2026-12-24T08:12:57+00:00',
 'chain': 'Polygon',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'polygon_stablecoins': {'total_polygon_stablecoin_supply_usd': 2942273609.89,
                         'total_change_1d_pct': -6.06,
                         'total_change_7d_pct': -7.76,
                         'total_change_30d_pct': -14.4,
                         'net_flow_1d_usd': -189709834.49,
                         'net_flow_7d_usd': -247696003.77,
                         'net_flow_30d_usd': -494774922.01,
                         'usd_pegged_supply_usd': 2933766084.01,
                         'stablecoins_tracked': 84,
                         'usdc_dominance_pct': 51.78,
                         'usdt_dominance_pct': 21.35,
                         'dominance_note': 'USDC includes USDC.e (bridged); USDT includes USDT0 if listed separately.',
                         'featured': {'USDC': 1523604774.73,
                                      'USDT': 628073883.33,
                                      'PUSD': 439578564.85,
                                      'DAI': 299042752.68,
                                      'USDS': 981186.1,
                                      'PYUSD': 11438429.45,
                                      'FRAX': 485641.4,
                                      'EURC': 4010.62,
                                      'BUSD': 867769.0,
                                      'TUSD': 180186.43,
                                      'MIM': 320.83},
                         'top_stablecoins': [{'symbol': 'USDC',
                                              'name': 'USD Coin',
                                              'peg_type': 'peggedUSD',
                                              'price_usd': 0.99981383675,
                                              'supply_usd': 1523604774.73,
                                              'share_pct': 51.78,
                                              'change_1d_pct': 0.13,
                                              'change_7d_pct': 0.12,
                                              'change_30d_pct': -6.28},
                                             {'symbol': 'USDT',
                                              'name': 'Tether',
                                              'peg_type': 'peggedUSD',
                                              'price_usd': 0.99884,
                                              'supply_usd': 628073883.33,
                                              'share_pct': 21.35,
                                              'change_1d_pct': -6.34,
                                              'change_7d_pct': -12.33,
                                              'change_30d_pct': -25.75},
                                             {'symbol': 'pUSD',
                                              'name': 'Polymarket USD',
                                              'peg_type': 'peggedUSD',
                                              'price_usd': 0.9994488092526203,
                                              'supply_usd': 439578564.85,
                                              'share_pct': 14.94,
                                              'change_1d_pct': 0.49,
                                              'change_7d_pct': -2.85,
                                              'change_30d_pct': -8.96},
                                             {'symbol': 'DAI',
                                              'name': 'Dai',
                                              'peg_type': 'peggedUSD',
                                              'price_usd': 1.0001622235818264,
                                              'supply_usd': 299042752.68,
                                              'share_pct': 10.16,
                                              'change_1d_pct': -33.59,
                                              'change_7d_pct': -33.06,
                                              'change_30d_pct': -30.73}],
                         'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'polygon_yields': {'min_pool_tvl_usd': 1000000.0,
                    'polygon_pools_total': 436,
                    'polygon_pools_above_min_tvl': 25,
                    'top_pools_by_tvl': [{'project': 'aave-v3',
                                          'symbol': 'WBTC',
                                          'pool_meta': None,
                                          'pool_id': '58d18059-f1d1-45ed-acd3-f386e98cc506',
                                          'tvl_usd': 36952751.0,
                                          'apy_pct': 0.008,
                                          'apy_base_pct': 0.008,
                                          'apy_reward_pct': None,
                                          'apy_mean_30d_pct': 0.012,
                                          'stablecoin': False,
                                          'il_risk': 'no'},
                                         {'project': 'aave-v3',
                                          'symbol': 'WETH',
                                          'pool_meta': None,
                                          'pool_id': '2b9bf1c6-a018-4e93-a32f-7cf6ccd311fc',
                                          'tvl_usd': 14576723.0,
                                          'apy_pct': 0.252,
                                          'apy_base_pct': 0.252,
                                          'apy_reward_pct': None,
                                          'apy_mean_30d_pct': 0.403,
                                          'stablecoin': False,
                                          'il_risk': 'no'},
                                         {'project': 'blackrock-buidl',
                                          'symbol': 'BUIDL',
                                          'pool_meta': None,
                                          'pool_id': '0715f02b-1803-417f-98ec-4e6e950ff498',
                                          'tvl_usd': 12838560.0,
                                          'apy_pct': 4.093,
                                          'apy_base_pct': 4.093,
                                          'apy_reward_pct': None,
                                          'apy_mean_30d_pct': 3.973,
                                          'stablecoin': False,
                                          'il_risk': 'no'},
                                         {'project': 'aave-v3',
                                          'symbol': 'USDT0',
                                          'pool_meta': None,
                                          'pool_id': '7e7821a2-3d20-4ae7-9c3d-04cd57904555',
                                          'tvl_usd': 11348466.0,
                                          'apy_pct': 2.132,
                                          'apy_base_pct': 2.132,
                                          'apy_reward_pct': None,
                                          'apy_mean_30d_pct': 2.714,
                                          'stablecoin': True,
                                          'il_risk': 'no'}],
                    'top_stablecoin_pools_by_apy': [{'project': 'spiko',
                                                     'symbol': 'EURSAFO',
                                                     'pool_meta': 'Secured Assets Fund (EUR)',
                                                     'pool_id': 'dec60d31-de22-5efb-b5f3-04c2a642756e',
                                                     'tvl_usd': 8087704.0,
                                                     'apy_pct': 2.816,
                                                     'apy_base_pct': 2.816,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 2.803,
                                                     'stablecoin': True,
                                                     'il_risk': 'no'},
                                                    {'project': 'aave-v3',
                                                     'symbol': 'USDT0',
                                                     'pool_meta': None,
                                                     'pool_id': '7e7821a2-3d20-4ae7-9c3d-04cd57904555',
                                                     'tvl_usd': 11348466.0,
                                                     'apy_pct': 2.132,
                                                     'apy_base_pct': 2.132,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 2.714,
                                                     'stablecoin': True,
                                                     'il_risk': 'no'},
                                                    {'project': 'aave-v3',
                                                     'symbol': 'USDC',
                                                     'pool_meta': None,
                                                     'pool_id': '1b8b4cdb-0728-42a8-bf13-2c8fea7427ee',
                                                     'tvl_usd': 10728697.0,
                                                     'apy_pct': 2.064,
                                                     'apy_base_pct': 2.064,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 2.47,
                                                     'stablecoin': True,
                                                     'il_risk': 'no'}],
                    'tvl_weighted_stablecoin_apy_pct': 2.03,
                    'best_stablecoin_pool': {'project': 'spiko',
                                             'symbol': 'EURSAFO',
                                             'pool_meta': 'Secured Assets Fund (EUR)',
                                             'pool_id': 'dec60d31-de22-5efb-b5f3-04c2a642756e',
                                             'tvl_usd': 8087704.0,
                                             'apy_pct': 2.816,
                                             'apy_base_pct': 2.816,
                                             'apy_reward_pct': None,
                                             'apy_mean_30d_pct': 2.803,
                                             'stablecoin': True,
                                             'il_risk': 'no'},
                    'projects': [{'project': 'aave-v3',
                                  'pools_above_min_tvl': 9,
                                  'tvl_usd': 85758502.0,
                                  'best_stable_apy_pct': 2.132},
                                 {'project': 'spiko',
                                  'pools_above_min_tvl': 3,
                                  'tvl_usd': 13611686.0,
                                  'best_stable_apy_pct': 2.816},
                                 {'project': 'blackrock-buidl',
                                  'pools_above_min_tvl': 1,
                                  'tvl_usd': 12838560.0,
                                  'best_stable_apy_pct': None}]},
 'summary': 'Polygon stablecoin supply $2.94B (-6.06% 1d, -7.76% 7d, -14.40% 30d; 7d net flow $-247.7M); USDC '
            'dominance 51.78%, USDT dominance 21.35%. Featured: USDC $1.52B, USDT $628.1M, PUSD $439.6M, DAI $299.0M, '
            'USDS $981.2k, PYUSD $11.4M, FRAX $485.6k, EURC $4.0k. 25 Polygon pools with TVL >= $1M; TVL-weighted '
            'stablecoin APY 2.03%; best stablecoin pool spiko EURSAFO at 2.816% APY ($8.1M).'}

_POLY_BR_EXAMPLE: dict = {'as_of': '2026-12-24T08:12:57+00:00',
 'chain': 'Polygon',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'outflows',
                   'stablecoin_supply_usd': 2942273609.89,
                   'stablecoin_change_1d_pct': -6.06,
                   'stablecoin_change_7d_pct': -7.76,
                   'stablecoin_change_30d_pct': -14.4,
                   'net_flow_7d_usd': -247696003.77,
                   'protocol_tvl_weighted_change_7d_pct': 1.73,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'polygon_chain': {'polygon_tvl_usd': 595967257.07,
                   'global_tvl_rank': 10,
                   'chains_ranked': 426,
                   'all_chains_tvl_usd': 60082828608.48,
                   'share_of_all_defi_tvl_pct': 0.992,
                   'chains_ranked_above': [{'chain': 'Robinhood Chain', 'tvl_usd': 989916002.41},
                                           {'chain': 'Monad', 'tvl_usd': 633498889.19}],
                   'chains_ranked_below': [{'chain': 'Arc', 'tvl_usd': 576659905.45},
                                           {'chain': 'Anubis', 'tvl_usd': 456221418.7}],
                   'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.41},
                                   {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492843.93},
                                   {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                                   {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                   {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'top_protocols': {'leader': 'Polymarket International',
                   'leader_share_pct': 47.39,
                   'top3_share_pct': 72.43,
                   'hhi': 2620.7,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'Polymarket International',
                             'category': 'Prediction Market',
                             'polygon_tvl_usd': 296921539.06,
                             'share_of_polygon_defi_pct': 47.39,
                             'tvl_change_1d_pct': 2.07,
                             'tvl_change_7d_pct': 1.94},
                            {'protocol': 'Aave V3',
                             'category': 'Lending',
                             'polygon_tvl_usd': 87019009.27,
                             'share_of_polygon_defi_pct': 13.89,
                             'tvl_change_1d_pct': 1.0,
                             'tvl_change_7d_pct': 6.3},
                            {'protocol': 'Polymarket Perps',
                             'category': 'Derivatives',
                             'polygon_tvl_usd': 69851987.84,
                             'share_of_polygon_defi_pct': 11.15,
                             'tvl_change_1d_pct': 0.06,
                             'tvl_change_7d_pct': 0.92},
                            {'protocol': 'Quickswap Dex',
                             'category': 'Dexs',
                             'polygon_tvl_usd': 28071884.17,
                             'share_of_polygon_defi_pct': 4.48,
                             'tvl_change_1d_pct': -3.16,
                             'tvl_change_7d_pct': -12.17},
                            {'protocol': 'RNT Lend',
                             'category': 'Lending',
                             'polygon_tvl_usd': 20621369.57,
                             'share_of_polygon_defi_pct': 3.29,
                             'tvl_change_1d_pct': -0.41,
                             'tvl_change_7d_pct': 0.67}]},
 'stablecoins': {'total_polygon_stablecoin_supply_usd': 2942273609.89,
                 'total_change_1d_pct': -6.06,
                 'total_change_7d_pct': -7.76,
                 'total_change_30d_pct': -14.4,
                 'net_flow_7d_usd': -247696003.77,
                 'usdc_dominance_pct': 51.78,
                 'usdt_dominance_pct': 21.35,
                 'featured': {'USDC': 1523604774.73,
                              'USDT': 628073883.33,
                              'PUSD': 439578564.85,
                              'DAI': 299042752.68,
                              'USDS': 981186.1,
                              'PYUSD': 11438429.45,
                              'FRAX': 485641.4,
                              'EURC': 4010.62,
                              'BUSD': 867769.0,
                              'TUSD': 180186.43,
                              'MIM': 320.83}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 2.03,
                'best_stablecoin_pool': {'project': 'spiko',
                                         'symbol': 'EURSAFO',
                                         'pool_meta': 'Secured Assets Fund (EUR)',
                                         'pool_id': 'dec60d31-de22-5efb-b5f3-04c2a642756e',
                                         'tvl_usd': 8087704.0,
                                         'apy_pct': 2.816,
                                         'apy_base_pct': 2.816,
                                         'apy_reward_pct': None,
                                         'apy_mean_30d_pct': 2.803,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'spiko',
                                                 'symbol': 'EURSAFO',
                                                 'pool_meta': 'Secured Assets Fund (EUR)',
                                                 'pool_id': 'dec60d31-de22-5efb-b5f3-04c2a642756e',
                                                 'tvl_usd': 8087704.0,
                                                 'apy_pct': 2.816,
                                                 'apy_base_pct': 2.816,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 2.803,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'aave-v3',
                                                 'symbol': 'USDT0',
                                                 'pool_meta': None,
                                                 'pool_id': '7e7821a2-3d20-4ae7-9c3d-04cd57904555',
                                                 'tvl_usd': 11348466.0,
                                                 'apy_pct': 2.132,
                                                 'apy_base_pct': 2.132,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 2.714,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'aave-v3',
                                      'symbol': 'WBTC',
                                      'pool_meta': None,
                                      'pool_id': '58d18059-f1d1-45ed-acd3-f386e98cc506',
                                      'tvl_usd': 36952751.0,
                                      'apy_pct': 0.008,
                                      'apy_base_pct': 0.008,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.012,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'aave-v3',
                                      'symbol': 'WETH',
                                      'pool_meta': None,
                                      'pool_id': '2b9bf1c6-a018-4e93-a32f-7cf6ccd311fc',
                                      'tvl_usd': 14576723.0,
                                      'apy_pct': 0.252,
                                      'apy_base_pct': 0.252,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 0.403,
                                      'stablecoin': False,
                                      'il_risk': 'no'}]},
 'agent_brief': 'Polygon holds $596.0M TVL, #10 among 426 chains (0.992% of all DeFi TVL). Polygon stablecoin supply '
                'is $2.94B (-6.06% 1d, -7.76% 7d), signalling outflows; USDC dominance 51.78%, USDT dominance 21.35%. '
                'Polymarket International leads Polygon DeFi with 47.39% share (top-3 72.43%, HHI 2620.7, '
                'highly_concentrated). TVL-weighted Polygon stablecoin APY is 2.03%, with spiko EURSAFO best at 2.816% '
                '($8.1M TVL). Informational only; not financial advice.'}

POLY_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/polygon-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Polygon PoS ecosystem size and structure: live Polygon chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Polygon DeFi protocols by Polygon TVL (Polymarket, Aave V3, "
            "QuickSwap, Uniswap and others) with category, 1d/7d growth and share; protocol concentration "
            "(HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, with "
            "stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _POLY_NO_PARAMS,
        "output_example": _POLY_TVL_EXAMPLE,
        "tags": ["polygon", "pol", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/polygon-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Polygon stablecoin flows and yields: live Polygon stablecoin supply breakdown (USDC, "
            "USDT, pUSD, DAI, PYUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT "
            "dominance; top Polygon DeFi yield pools (Aave V3, QuickSwap, Uniswap, BlackRock BUIDL, Spiko and others, "
            "TVL >= $1M) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _POLY_NO_PARAMS,
        "output_example": _POLY_YS_EXAMPLE,
        "tags": ["polygon", "pol", "stablecoins", "yields", "flows"],
    },
    "/v1/polygon-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Polygon ecosystem call: structured agent brief combining the Polygon capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT dominance, and top Polygon yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _POLY_NO_PARAMS,
        "output_example": _POLY_BR_EXAMPLE,
        "tags": ["polygon", "pol", "ecosystem", "brief", "agent"],
    },
}

# --- Milestone #61: Soneium Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows, verbose note fields
# omitted) to stay well under PayAI's 5KB output.example limit; live responses return the full lists and fields.
# DefiLlama yields /pools currently lists no Soneium pools, so yield lists are empty with a data_note.
_SONEIUM_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}
_SONEIUM_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T14:03:11+00:00',
 'chain': 'Soneium',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'soneium_chain': {'soneium_tvl_usd': 8730616.8,
                   'global_tvl_rank': 68,
                   'chains_ranked': 426,
                   'all_chains_tvl_usd': 60673465923.3,
                   'share_of_all_defi_tvl_pct': 0.014,
                   'chains_ranked_above': [{'chain': 'Kava', 'tvl_usd': 8943615.26},
                                           {'chain': 'MegaETH', 'tvl_usd': 8870243.12}],
                   'chains_ranked_below': [{'chain': 'ZKsync Era', 'tvl_usd': 8595395.17},
                                           {'chain': 'Ronin', 'tvl_usd': 7152851.56}],
                   'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33238044453.54},
                                   {'rank': 2, 'chain': 'Base', 'tvl_usd': 4161811830.91},
                                   {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108479564.33}],
                   'chains_with_positive_tvl': 275,
                   'rank_note': None,
                   'chain_key_note': 'DefiLlama chain key "Soneium"; verified live on DefiLlama /v2/chains, protocols '
                                     'and stablecoins (yields /pools lists no Soneium pools).'},
 'soneium_defi': {'soneium_defi_protocols_count': 31,
                  'soneium_protocols_listed_by_defillama': 37,
                  'data_note': None,
                  'sum_soneium_defi_protocol_tvl_usd': 9673349.06,
                  'top_protocols': [{'rank': 1,
                                     'protocol': 'Startale USD',
                                     'category': 'Stablecoin Wrapper',
                                     'soneium_tvl_usd': 4420147.1,
                                     'share_of_soneium_defi_pct': 45.69,
                                     'tvl_change_1d_pct': 0.01,
                                     'tvl_change_7d_pct': -2.94,
                                     'overlaps_underlying': False},
                                    {'rank': 2,
                                     'protocol': 'Uniswap V4',
                                     'category': 'Dexs',
                                     'soneium_tvl_usd': 2366573.67,
                                     'share_of_soneium_defi_pct': 24.46,
                                     'tvl_change_1d_pct': 3.42,
                                     'tvl_change_7d_pct': 5.3,
                                     'overlaps_underlying': False},
                                    {'rank': 3,
                                     'protocol': 'Startale Earn',
                                     'category': 'Yield',
                                     'soneium_tvl_usd': 849298.31,
                                     'share_of_soneium_defi_pct': 8.78,
                                     'tvl_change_1d_pct': -1.03,
                                     'tvl_change_7d_pct': -3.29,
                                     'overlaps_underlying': False},
                                    {'rank': 4,
                                     'protocol': 'ipUSD',
                                     'category': 'Stablecoin Wrapper',
                                     'soneium_tvl_usd': 750738.35,
                                     'share_of_soneium_defi_pct': 7.76,
                                     'tvl_change_1d_pct': 0.09,
                                     'tvl_change_7d_pct': -16.44,
                                     'overlaps_underlying': False},
                                    {'rank': 5,
                                     'protocol': 'Kyo Finance',
                                     'category': 'Dexs',
                                     'soneium_tvl_usd': 293865.82,
                                     'share_of_soneium_defi_pct': 3.04,
                                     'tvl_change_1d_pct': 0.62,
                                     'tvl_change_7d_pct': -0.02,
                                     'overlaps_underlying': False}],
                  'concentration': {'hhi': 2851.7,
                                    'hhi_label': 'highly_concentrated',
                                    'top3_share_pct': 78.94,
                                    'leader': 'Startale USD',
                                    'leader_share_pct': 45.69,
                                    'basis': 'share of summed Soneium TVL across DeFi protocols (excludes CEX/Bridge '
                                             'categories)'},
                  'tvl_weighted_change_1d_pct': 0.63,
                  'tvl_weighted_change_7d_pct': -1.74,
                  'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                 'momentum proxy.',
                  'category_breakdown': [{'category': 'Stablecoin Wrapper',
                                          'soneium_tvl_usd': 5170885.44,
                                          'share_pct': 53.45},
                                         {'category': 'Dexs', 'soneium_tvl_usd': 2845351.82, 'share_pct': 29.41},
                                         {'category': 'Yield', 'soneium_tvl_usd': 849298.31, 'share_pct': 8.78},
                                         {'category': 'Lending', 'soneium_tvl_usd': 417963.71, 'share_pct': 4.32}],
                  'non_defi_context': [{'protocol': 'LayerZero V2',
                                        'category': 'Bridge',
                                        'soneium_tvl_usd': 275843.06}]},
 'summary': 'Soneium chain TVL is $8.7M, rank #68 of 426 chains (0.014% of all-chain DeFi TVL). Top Soneium DeFi '
            'protocols: Startale USD $4.4M, Uniswap V4 $2.4M, Startale Earn $849.3k. Top-3 share 78.94%, HHI 2851.7 '
            '(highly_concentrated); TVL-weighted protocol change +0.63% 1d / -1.74% 7d.'}

_SONEIUM_YS_EXAMPLE: dict = {'as_of': '2026-12-24T14:03:12+00:00',
 'chain': 'Soneium',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'soneium_stablecoins': {'total_soneium_stablecoin_supply_usd': 6124767.69,
                         'total_change_1d_pct': -2.34,
                         'total_change_7d_pct': -4.28,
                         'total_change_30d_pct': -11.12,
                         'net_flow_1d_usd': -147069.83,
                         'net_flow_7d_usd': -274148.48,
                         'net_flow_30d_usd': -766421.62,
                         'usd_pegged_supply_usd': 6124767.69,
                         'stablecoins_tracked': 4,
                         'usde_dominance_pct': 0.0,
                         'usdc_dominance_pct': 25.99,
                         'usdt_dominance_pct': 1.64,
                         'dai_dominance_pct': 0.0,
                         'frax_dominance_pct': 0.0,
                         'usdg_dominance_pct': 0.0,
                         'pyusd_dominance_pct': 0.0,
                         'soneium_stablecoins_listed_by_defillama': 4,
                         'featured': {'USDSC': {'symbol': 'USDSC',
                                                'supply_usd': 4432603.52,
                                                'share_pct': 72.37,
                                                'change_7d_pct': -2.94},
                                      'USDC': {'symbol': 'USDC',
                                               'supply_usd': 1591732.62,
                                               'share_pct': 25.99,
                                               'change_7d_pct': -7.98},
                                      'USDT': {'symbol': 'USDT',
                                               'supply_usd': 100420.16,
                                               'share_pct': 1.64,
                                               'change_7d_pct': -1.84}},
                         'unpriced_stablecoins': [],
                         'no_price_stablecoins': [],
                         'depegged_stablecoins': [{'symbol': 'USR',
                                                   'price_usd': 0.034802180492947976,
                                                   'supply_usd_at_peg': 11.39}],
                         'priced_stablecoin_supply_usd': 6124767.69,
                         'top_stablecoins': [{'symbol': 'USDSC',
                                              'price_usd': 1.0028257371066762,
                                              'supply_usd': 4432603.52,
                                              'share_pct': 72.37,
                                              'change_1d_pct': -3.2,
                                              'change_7d_pct': -2.94,
                                              'change_30d_pct': 2.97},
                                             {'symbol': 'USDC',
                                              'price_usd': 0.9997691759999998,
                                              'supply_usd': 1591732.62,
                                              'share_pct': 25.99,
                                              'change_1d_pct': 0.0,
                                              'change_7d_pct': -7.98,
                                              'change_30d_pct': -35.92},
                                             {'symbol': 'USDT',
                                              'price_usd': 0.99898,
                                              'supply_usd': 100420.16,
                                              'share_pct': 1.64,
                                              'change_1d_pct': -0.33,
                                              'change_7d_pct': -1.84,
                                              'change_30d_pct': -2.06},
                                             {'symbol': 'USR',
                                              'price_usd': 0.034802180492947976,
                                              'supply_usd': 11.39,
                                              'share_pct': 0.0,
                                              'change_1d_pct': 0.0,
                                              'change_7d_pct': 0.0,
                                              'change_30d_pct': 35.08}],
                         'usdsc_dominance_pct': 72.37},
 'soneium_yields': {'min_pool_tvl_usd': 1000000.0,
                    'soneium_pools_total': 0,
                    'soneium_pools_above_min_tvl': 0,
                    'soneium_pools_below_min_tvl': 0,
                    'data_note': "DefiLlama yields currently lists no Soneium pools (chain 'Soneium' is absent from "
                                 '/pools, which covers 102 chains), so pool rankings and the TVL-weighted stablecoin '
                                 'APY are empty.',
                    'below_min_tvl_note': None,
                    'largest_soneium_pools_any_tvl': [],
                    'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= '
                                    '$1M; largest_soneium_pools_any_tvl lists the biggest Soneium pools regardless of '
                                    'size.',
                    'top_pools_by_tvl': [],
                    'top_stablecoin_pools_by_apy': [],
                    'tvl_weighted_stablecoin_apy_pct': None,
                    'best_stablecoin_pool': None,
                    'projects': []},
 'summary': 'Soneium stablecoin supply $6.1M (-2.34% 1d, -4.28% 7d, -11.12% 30d; 7d net flow $-274.1k); USDC dominance '
            '25.99%, USDT dominance 1.64%, DAI dominance 0.0%, FRAX dominance 0.0%. Featured: USDSC $4.4M, USDC $1.6M, '
            "USDT $100.4k. DefiLlama yields currently lists no Soneium pools (chain 'Soneium' is absent from /pools, "
            'which covers 102 chains), so pool rankings and the TVL-weighted stablecoin APY are empty.'}

_SONEIUM_BR_EXAMPLE: dict = {'as_of': '2026-12-24T14:03:12+00:00',
 'chain': 'Soneium',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'outflows',
                   'stablecoin_supply_usd': 6124767.69,
                   'stablecoin_change_1d_pct': -2.34,
                   'stablecoin_change_7d_pct': -4.28,
                   'stablecoin_change_30d_pct': -11.12,
                   'net_flow_7d_usd': -274148.48,
                   'protocol_tvl_weighted_change_7d_pct': -1.74,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'soneium_chain': {'soneium_tvl_usd': 8730616.8,
                   'global_tvl_rank': 68,
                   'chains_ranked': 426,
                   'all_chains_tvl_usd': 60673465923.3,
                   'share_of_all_defi_tvl_pct': 0.014,
                   'chains_ranked_above': [{'chain': 'Kava', 'tvl_usd': 8943615.26},
                                           {'chain': 'MegaETH', 'tvl_usd': 8870243.12}],
                   'chains_ranked_below': [{'chain': 'ZKsync Era', 'tvl_usd': 8595395.17},
                                           {'chain': 'Ronin', 'tvl_usd': 7152851.56}],
                   'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33238044453.54},
                                   {'rank': 2, 'chain': 'Base', 'tvl_usd': 4161811830.91},
                                   {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108479564.33}],
                   'chains_with_positive_tvl': 275,
                   'rank_note': None,
                   'chain_key_note': 'DefiLlama chain key "Soneium"; verified live on DefiLlama /v2/chains, protocols '
                                     'and stablecoins (yields /pools lists no Soneium pools).'},
 'top_protocols': {'leader': 'Startale USD',
                   'leader_share_pct': 45.69,
                   'top3_share_pct': 78.94,
                   'hhi': 2851.7,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'Startale USD',
                             'category': 'Stablecoin Wrapper',
                             'soneium_tvl_usd': 4420147.1,
                             'share_of_soneium_defi_pct': 45.69,
                             'tvl_change_1d_pct': 0.01,
                             'tvl_change_7d_pct': -2.94},
                            {'protocol': 'Uniswap V4',
                             'category': 'Dexs',
                             'soneium_tvl_usd': 2366573.67,
                             'share_of_soneium_defi_pct': 24.46,
                             'tvl_change_1d_pct': 3.42,
                             'tvl_change_7d_pct': 5.3},
                            {'protocol': 'Startale Earn',
                             'category': 'Yield',
                             'soneium_tvl_usd': 849298.31,
                             'share_of_soneium_defi_pct': 8.78,
                             'tvl_change_1d_pct': -1.03,
                             'tvl_change_7d_pct': -3.29}]},
 'stablecoins': {'total_soneium_stablecoin_supply_usd': 6124767.69,
                 'total_change_1d_pct': -2.34,
                 'total_change_7d_pct': -4.28,
                 'total_change_30d_pct': -11.12,
                 'net_flow_7d_usd': -274148.48,
                 'usdsc_dominance_pct': 72.37,
                 'usdc_dominance_pct': 25.99,
                 'usdt_dominance_pct': 1.64,
                 'dai_dominance_pct': 0.0,
                 'frax_dominance_pct': 0.0,
                 'featured': {'USDSC': 4432603.52, 'USDC': 1591732.62, 'USDT': 100420.16},
                 'unpriced_stablecoins': []},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [],
                'largest_soneium_pools_any_tvl': []},
 'agent_brief': 'Soneium holds $8.7M TVL, #68 among 426 chains (0.014% of all DeFi TVL). Soneium stablecoin supply is '
                '$6.1M (-2.34% 1d, -4.28% 7d), signalling outflows; USDSC (Startale USD) dominance 72.37%, USDC '
                'dominance 25.99%, USDT dominance 1.64%. Startale USD leads Soneium DeFi with 45.69% share (top-3 '
                '78.94%, HHI 2851.7, highly_concentrated). DefiLlama yields currently lists no Soneium pools (chain '
                "'Soneium' is absent from /pools, which covers 102 chains), so pool rankings and the TVL-weighted "
                'stablecoin APY are empty. Informational only; not financial advice.'}

SONEIUM_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/soneium-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Soneium ecosystem size and structure: live Soneium chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Soneium DeFi protocols by Soneium TVL (Startale USD, Uniswap V4, "
            "Startale Earn, ipUSD, Kyo Finance and others) with category, 1d/7d growth and share; protocol concentration "
            "(HHI + top-3 share) and category breakdown. DefiLlama chain key 'Soneium' verified live. "
            "sources_ok / upstream_errors report upstream status, with stale-cache fallback. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _SONEIUM_NO_PARAMS,
        "output_example": _SONEIUM_TVL_EXAMPLE,
        "tags": ["soneium", "sony-l2", "superchain", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/soneium-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Soneium stablecoin flows and yields: live Soneium stablecoin supply breakdown (USDSC, "
            "USDC, USDT, USR) with total supply, 1d/7d/30d change, 1d/7d/30d net flows "
            "and USDSC/USDC/USDT dominance; top Soneium DeFi yield pools (TVL >= $1M plus largest_soneium_pools_any_tvl) by "
            "TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups (empty with a "
            "data_note while DefiLlama lists no Soneium pools), with data-quality flags for unpriced or depegged "
            "stablecoins. No query parameters required"
        ),
        "input": {},
        "schema": _SONEIUM_NO_PARAMS,
        "output_example": _SONEIUM_YS_EXAMPLE,
        "tags": ["soneium", "stablecoins", "yields", "apy", "usdsc"],
    },
    "/v1/soneium-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Soneium ecosystem call: structured agent brief combining the Soneium capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and top Soneium yield pools, with a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _SONEIUM_NO_PARAMS,
        "output_example": _SONEIUM_BR_EXAMPLE,
        "tags": ["soneium", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **POLY_PRODUCTS, **SONEIUM_PRODUCTS}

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






@app.get("/v1/cex-dex-spreads")
async def v1_cex_dex_spreads(
    symbol: str | None = Query(None, description="Optional token symbol, e.g. ETH, BTC, SOL"),
    min_spread_bps: float | None = Query(None, description="Optional minimum absolute dislocation in bps"),
    limit: int | None = Query(None, description="Optional max rows (1-100, default 20)"),
) -> JSONResponse:
    return await _guard(cex_dex_spreads(symbol, min_spread_bps, limit))


@app.get("/v1/cross-cex-arb")
async def v1_cross_cex_arb(
    symbol: str | None = Query(None, description="Optional token symbol, e.g. ETH, BTC, SOL"),
    min_spread_bps: float | None = Query(None, description="Optional minimum gross cross-CEX spread in bps"),
    limit: int | None = Query(None, description="Optional max rows (1-100, default 20)"),
) -> JSONResponse:
    return await _guard(cross_cex_arb(symbol, min_spread_bps, limit))


@app.get("/v1/execution-venue-brief")
async def v1_execution_venue_brief(
    symbol: str | None = Query(None, description="Optional token symbol; omitted = market-wide brief"),
) -> JSONResponse:
    return await _guard(execution_venue_brief(symbol))


async def _run_poly(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/polygon-tvl-protocols")
async def v1_polygon_tvl_protocols() -> JSONResponse:
    return await _run_poly(polygon_tvl_protocols())


@app.get("/v1/polygon-yields-stablecoins")
async def v1_polygon_yields_stablecoins() -> JSONResponse:
    return await _run_poly(polygon_yields_stablecoins())


@app.get("/v1/polygon-ecosystem-brief")
async def v1_polygon_ecosystem_brief() -> JSONResponse:
    return await _run_poly(polygon_ecosystem_brief())



async def _run_soneium(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/soneium-tvl-protocols")
async def v1_soneium_tvl_protocols() -> JSONResponse:
    return await _run_soneium(soneium_tvl_protocols())


@app.get("/v1/soneium-yields-stablecoins")
async def v1_soneium_yields_stablecoins() -> JSONResponse:
    return await _run_soneium(soneium_yields_stablecoins())


@app.get("/v1/soneium-ecosystem-brief")
async def v1_soneium_ecosystem_brief() -> JSONResponse:
    return await _run_soneium(soneium_ecosystem_brief())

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
        "polygon_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in POLY_PRODUCTS.items()},
        "soneium_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in SONEIUM_PRODUCTS.items()},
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
            "GET /v1/cex-dex-spreads": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/cross-cex-arb": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/execution-venue-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Polygon Ecosystem Intel]" for path, p in POLY_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Soneium Ecosystem Intel]" for path, p in SONEIUM_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
