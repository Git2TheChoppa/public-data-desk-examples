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
        "endpoints": {
            "GET /health": "free",
            "GET /.well-known/x402": "free discovery catalog",
            "GET /openapi.json": "free OpenAPI",
            "GET /v1/cex-dex-spreads": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/cross-cex-arb": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/execution-venue-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "discovery": f"{base}/.well-known/x402",
    }
