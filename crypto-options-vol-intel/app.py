"""Crypto Options Volatility & Futures Basis Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from lineaeco import linea_ecosystem_brief, linea_tvl_protocols, linea_yields_stablecoins
from scanner import futures_basis, iv_surface, options_flow_summary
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
PORT = int(os.getenv("PORT", "8410"))

SERVICE_NAME = "Crypto Options Volatility & Futures Basis Intel"
SERVICE_DESCRIPTION = (
    "x402-paid live crypto options and futures intelligence for agents, from Deribit's public API (BTC and ETH): "
    "DVOL implied-volatility index, spot index price, ATM IV term structure across expiries and 25-delta / 10% OTM "
    "put-vs-call IV skew; dated futures and perpetual basis with exact days-to-expiry, raw and annualized basis, open "
    "interest and contango/backwardation curve shape; and options positioning with call vs put open interest and 24h "
    "volume, put/call ratios, top OI strikes and max pain. Pay per call in USDC on Base."
)

_CUR_SCHEMA = {"currency": {"type": "string", "enum": ["BTC", "ETH"], "default": "BTC", "description": "Deribit currency: BTC or ETH"}}

_IV_EXAMPLE = {
    "currency": "BTC", "index_price": 47112.81,
    "dvol": {"dvol": 63.9, "change_24h_points": -0.4, "high_24h": 64.5, "low_24h": 63.2},
    "iv_term_structure": {"shape": "contango (upward-sloping)", "front_expiry": {"expiry": "24DEC26", "atm_iv": 41.2},
                          "approx_30d_expiry": {"expiry": "29JAN27", "atm_iv": 52.0}, "back_expiry": {"expiry": "24SEP27", "atm_iv": 58.1}},
    "expiries": [{"expiry": "29JAN27", "days_to_expiry": 36.2, "forward_price": 47210.0, "atm_strike": 47000, "atm_iv": 52.0,
                  "call_25d_iv": 51.1, "put_25d_iv": 54.3, "skew_25d_put_minus_call": 3.2,
                  "otm_skew_10pct_put_minus_call": 4.1, "open_interest": {"calls": 12000.0, "puts": 9000.0, "put_call_ratio": 0.75}}],
}
_BASIS_EXAMPLE = {
    "currency": "BTC", "index_price": 47112.81,
    "perpetual": {"instrument": "BTC-PERPETUAL", "mark_price": 47121.45, "basis_pct": 0.018, "funding_8h": 0.0000123,
                  "funding_annualized_pct": 1.35, "open_interest_usd": 689112740},
    "dated_futures": [{"instrument": "BTC-26MAR27", "days_to_expiry": 92.25, "mark_price": 47464.72, "basis_pct": 0.7469,
                       "annualized_basis_apr_pct": 2.955, "open_interest_usd": 260578480}],
    "front_month": {"instrument": "BTC-25DEC26", "basis_pct": 0.016, "annualized_basis_apr_pct": 4.5},
    "curve": {"shape": "contango", "front_annualized_basis_apr_pct": 4.5, "back_annualized_basis_apr_pct": 3.6, "slope": "flattening/inverting"},
}
_FLOW_EXAMPLE = {
    "currency": "BTC", "index_price": 47112.81, "dvol": {"dvol": 63.9},
    "totals": {"call_open_interest": 250000.0, "put_open_interest": 160000.0, "put_call_oi_ratio": 0.64,
               "call_volume_24h": 15000.0, "put_volume_24h": 9000.0, "put_call_volume_ratio": 0.6, "positioning": "balanced"},
    "by_expiry": [{"expiry": "26MAR27", "call_open_interest": 60000.0, "put_open_interest": 40000.0, "max_pain_strike": 50000}],
    "top_oi_strikes_all_expiries": [{"strike": 100000, "call_open_interest": 20000.0, "put_open_interest": 5000.0, "total_open_interest": 25000.0}],
    "largest_oi_expiry_max_pain": {"expiry": "26MAR27", "max_pain_strike": 50000},
    "front_month_futures_basis": {"instrument": "BTC-25DEC26", "basis_pct": 0.016, "annualized_basis_apr_pct": 4.5},
    "combined_btc_eth": {"btc_eth_total_open_interest_usd": 30000000000, "btc_share_of_oi_usd_pct": 80.0},
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/iv-surface": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live crypto implied volatility: Deribit DVOL index with 24h/7d change and range, spot index "
            "price, ATM IV term structure across every listed expiry, 25-delta call/put IV and put-minus-call skew, 25-delta "
            "butterfly, 10% OTM put-vs-call skew, and per-expiry call/put open interest. Optional query: currency=BTC|ETH"
        ),
        "input": {"currency": "BTC"},
        "schema": {"properties": _CUR_SCHEMA},
        "output_example": _IV_EXAMPLE,
        "tags": ["crypto", "options", "implied-volatility", "dvol", "skew", "deribit"],
    },
    "/v1/futures-basis": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need the live crypto futures basis curve: Deribit dated futures with exact days-to-expiry, mark "
            "price, raw basis % vs index, annualized basis APR %, open interest USD and 24h volume; perpetual mark, basis "
            "and funding (8h and annualized); front-month basis, calendar spreads and contango/backwardation curve shape. "
            "Optional query: currency=BTC|ETH"
        ),
        "input": {"currency": "BTC"},
        "schema": {"properties": _CUR_SCHEMA},
        "output_example": _BASIS_EXAMPLE,
        "tags": ["crypto", "futures", "basis", "contango", "funding", "deribit"],
    },
    "/v1/options-flow-summary": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need crypto options positioning: total call vs put open interest and 24h volume, put/call OI and "
            "volume ratios, per-expiry breakdown with max pain, top OI strikes (gamma magnets), DVOL, IV term-structure "
            "shape, front-month futures basis, plus a combined BTC+ETH view and per-currency comparison. "
            "Optional query: currency=BTC|ETH"
        ),
        "input": {"currency": "BTC"},
        "schema": {"properties": _CUR_SCHEMA},
        "output_example": _FLOW_EXAMPLE,
        "tags": ["crypto", "options", "open-interest", "put-call-ratio", "max-pain", "deribit"],
    },
}


# --- Milestone #39: Linea Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped, featured stablecoins as supply USD) so each Bazaar
# extension stays under PayAI's discovery size limit; the live paid responses are unchanged and return full lists.
_LINEA_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_LINEA_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T09:32:27+00:00',
 'chain': 'Linea',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'linea_chain': {'linea_tvl_usd': 15422308.99,
                 'global_tvl_rank': 54,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60276006613.93,
                 'share_of_all_defi_tvl_pct': 0.026,
                 'chains_ranked_above': [{'chain': 'Hedera', 'tvl_usd': 17580651.43},
                                         {'chain': 'Elysium', 'tvl_usd': 16051223.74}],
                 'chains_ranked_below': [{'chain': 'Sei', 'tvl_usd': 14622789.81},
                                         {'chain': 'Canton', 'tvl_usd': 14522112.0}],
                 'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33024809196.02},
                                 {'rank': 2, 'chain': 'Base', 'tvl_usd': 4101416114.11},
                                 {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4082950261.55},
                                 {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3983138030.31},
                                 {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3657517097.63}]},
 'linea_defi': {'linea_defi_protocols_count': 116,
                'sum_linea_defi_protocol_tvl_usd': 27111459.44,
                'top_protocols': [{'rank': 1,
                                   'protocol': 'Renzo',
                                   'slug': 'renzo',
                                   'category': 'Liquid Restaking',
                                   'parent_protocol': None,
                                   'linea_tvl_usd': 10973112.17,
                                   'share_of_linea_defi_pct': 40.47,
                                   'tvl_change_1d_pct': 2.16,
                                   'tvl_change_7d_pct': 10.69,
                                   'overlaps_underlying': False},
                                  {'rank': 2,
                                   'protocol': 'Deri V4',
                                   'slug': 'deri-v4',
                                   'category': 'Options',
                                   'parent_protocol': 'parent#deri',
                                   'linea_tvl_usd': 5160319.58,
                                   'share_of_linea_defi_pct': 19.03,
                                   'tvl_change_1d_pct': 1.86,
                                   'tvl_change_7d_pct': 9.6,
                                   'overlaps_underlying': False},
                                  {'rank': 3,
                                   'protocol': 'Aave V3',
                                   'slug': 'aave-v3',
                                   'category': 'Lending',
                                   'parent_protocol': 'parent#aave',
                                   'linea_tvl_usd': 4093945.22,
                                   'share_of_linea_defi_pct': 15.1,
                                   'tvl_change_1d_pct': 1.44,
                                   'tvl_change_7d_pct': 6.63,
                                   'overlaps_underlying': False},
                                  {'rank': 4,
                                   'protocol': 'Uniswap V4',
                                   'slug': 'uniswap-v4',
                                   'category': 'Dexs',
                                   'parent_protocol': 'parent#uniswap',
                                   'linea_tvl_usd': 1033845.32,
                                   'share_of_linea_defi_pct': 3.81,
                                   'tvl_change_1d_pct': 0.91,
                                   'tvl_change_7d_pct': 3.81,
                                   'overlaps_underlying': False},
                                  {'rank': 5,
                                   'protocol': 'Stargate V1',
                                   'slug': 'stargate-v1',
                                   'category': 'Cross Chain Bridge',
                                   'parent_protocol': 'parent#stargate-finance',
                                   'linea_tvl_usd': 1000209.95,
                                   'share_of_linea_defi_pct': 3.69,
                                   'tvl_change_1d_pct': 0.56,
                                   'tvl_change_7d_pct': 1.99,
                                   'overlaps_underlying': False},
                                  {'rank': 6,
                                   'protocol': 'SyncSwap',
                                   'slug': 'syncswap',
                                   'category': 'Dexs',
                                   'parent_protocol': 'parent#syncswap-protocol',
                                   'linea_tvl_usd': 996140.84,
                                   'share_of_linea_defi_pct': 3.67,
                                   'tvl_change_1d_pct': 0.94,
                                   'tvl_change_7d_pct': 4.91,
                                   'overlaps_underlying': False},
                                  {'rank': 7,
                                   'protocol': 'Mendi Finance',
                                   'slug': 'mendi-finance',
                                   'category': 'Lending',
                                   'parent_protocol': None,
                                   'linea_tvl_usd': 719459.27,
                                   'share_of_linea_defi_pct': 2.65,
                                   'tvl_change_1d_pct': 1.46,
                                   'tvl_change_7d_pct': 5.02,
                                   'overlaps_underlying': False},
                                  {'rank': 8,
                                   'protocol': 'Etherex CL',
                                   'slug': 'etherex-cl',
                                   'category': 'Dexs',
                                   'parent_protocol': 'parent#etherex',
                                   'linea_tvl_usd': 444173.94,
                                   'share_of_linea_defi_pct': 1.64,
                                   'tvl_change_1d_pct': 1.26,
                                   'tvl_change_7d_pct': 4.32,
                                   'overlaps_underlying': False}],
                'concentration': {'hhi': 2284.0,
                                  'hhi_label': 'moderate',
                                  'top3_share_pct': 74.61,
                                  'leader': 'Renzo',
                                  'leader_share_pct': 40.47,
                                  'basis': 'share of summed Linea TVL across DeFi protocols (excludes CEX/Bridge '
                                           'categories)'},
                'tvl_weighted_change_1d_pct': 1.81,
                'tvl_weighted_change_7d_pct': 8.41,
                'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                               'momentum proxy.',
                'category_breakdown': [{'category': 'Liquid Restaking',
                                        'linea_tvl_usd': 10977727.67,
                                        'share_pct': 40.49},
                                       {'category': 'Options', 'linea_tvl_usd': 5160319.58, 'share_pct': 19.03},
                                       {'category': 'Lending', 'linea_tvl_usd': 5046622.98, 'share_pct': 18.61},
                                       {'category': 'Dexs', 'linea_tvl_usd': 3805442.23, 'share_pct': 14.04},
                                       {'category': 'Cross Chain Bridge',
                                        'linea_tvl_usd': 1189859.31,
                                        'share_pct': 4.39},
                                       {'category': 'Risk Curators', 'linea_tvl_usd': 264163.19, 'share_pct': 0.97}],
                'non_defi_context': [{'protocol': 'Gate', 'category': 'CEX', 'linea_tvl_usd': 6252676.19},
                                     {'protocol': 'Bybit', 'category': 'CEX', 'linea_tvl_usd': 4227531.99},
                                     {'protocol': 'zkLink Nova', 'category': 'Chain', 'linea_tvl_usd': 1012597.31}]},
 'summary': 'Linea chain TVL is $15.4M, rank #54 of 426 chains (0.026% of all-chain DeFi TVL). Top Linea DeFi '
            'protocols: Renzo $11.0M, Deri V4 $5.2M, Aave V3 $4.1M. Top-3 share 74.61%, HHI 2284.0 (moderate); '
            'TVL-weighted protocol change +1.81% 1d / +8.41% 7d.'}

_LINEA_YS_EXAMPLE: dict = {'as_of': '2026-12-24T09:32:28+00:00',
 'chain': 'Linea',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'linea_stablecoins': {'total_linea_stablecoin_supply_usd': 30704451.63,
                       'total_change_1d_pct': 0.22,
                       'total_change_7d_pct': 0.19,
                       'total_change_30d_pct': -16.99,
                       'net_flow_1d_usd': 68552.03,
                       'net_flow_7d_usd': 58332.52,
                       'net_flow_30d_usd': -6285556.62,
                       'usd_pegged_supply_usd': 30540957.29,
                       'stablecoins_tracked': 13,
                       'musd_dominance_pct': 16.44,
                       'usdc_dominance_pct': 60.96,
                       'usdt_dominance_pct': 21.6,
                       'dominance_note': 'Shares of total Linea stablecoin supply (USD value, incl. non-USD pegs). '
                                         'USDC includes USDC.e (bridged) if listed separately; USDT includes USDT0 if '
                                         'listed separately. MUSD is MetaMask USD.',
                       'featured': {'USDC': 18717334.69,
                                    'USDT': 6633534.71,
                                    'MUSD': 5048367.41,
                                    'DAI': 97025.91,
                                    'USDE': 6485.42,
                                    'USDL': 20063.82,
                                    'FRXUSD': 3356.78,
                                    'EURE': 163494.34,
                                    'RUSD': 3.06,
                                    'GRAI': 14723.51},
                       'top_stablecoins': [{'symbol': 'USDC',
                                            'name': 'USD Coin',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9998589024,
                                            'supply_usd': 18717334.69,
                                            'share_pct': 60.96,
                                            'change_1d_pct': 0.35,
                                            'change_7d_pct': 1.14,
                                            'change_30d_pct': -23.37},
                                           {'symbol': 'USDT',
                                            'name': 'Tether',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9989,
                                            'supply_usd': 6633534.71,
                                            'share_pct': 21.6,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': -0.69,
                                            'change_30d_pct': -2.24},
                                           {'symbol': 'MUSD',
                                            'name': 'Metamask USD',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 0.9991476799246811,
                                            'supply_usd': 5048367.41,
                                            'share_pct': 16.44,
                                            'change_1d_pct': 0.01,
                                            'change_7d_pct': -1.88,
                                            'change_30d_pct': -8.1},
                                           {'symbol': 'EURE',
                                            'name': 'Monerium EUR emoney',
                                            'peg_type': 'peggedEUR',
                                            'price_usd': 1.0673482949803295,
                                            'supply_usd': 163494.34,
                                            'share_pct': 0.53,
                                            'change_1d_pct': 2.24,
                                            'change_7d_pct': -5.91,
                                            'change_30d_pct': 15.05},
                                           {'symbol': 'DAI',
                                            'name': 'Dai',
                                            'peg_type': 'peggedUSD',
                                            'price_usd': 1.0001908150309193,
                                            'supply_usd': 97025.91,
                                            'share_pct': 0.32,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': 0.01,
                                            'change_30d_pct': -1.78}],
                       'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'linea_yields': {'min_pool_tvl_usd': 1000000.0,
                  'linea_pools_total': 36,
                  'linea_pools_above_min_tvl': 1,
                  'linea_pools_below_min_tvl': 35,
                  'largest_linea_pools_any_tvl': [{'project': 'ether.fi-stake',
                                                   'symbol': 'WEETH',
                                                   'pool_meta': None,
                                                   'pool_id': 'd13ce20b-9c18-466e-be47-31ae642b0754',
                                                   'tvl_usd': 115118209.0,
                                                   'apy_pct': 2.853,
                                                   'apy_base_pct': 2.853,
                                                   'apy_reward_pct': 0.0,
                                                   'apy_mean_30d_pct': 2.678,
                                                   'stablecoin': False,
                                                   'il_risk': 'no'},
                                                  {'project': 'aave-v3',
                                                   'symbol': 'WETH',
                                                   'pool_meta': None,
                                                   'pool_id': '40a5252b-305d-495a-9582-664a09ef2dc5',
                                                   'tvl_usd': 942226.0,
                                                   'apy_pct': 0.99,
                                                   'apy_base_pct': 0.99,
                                                   'apy_reward_pct': None,
                                                   'apy_mean_30d_pct': 1.046,
                                                   'stablecoin': False,
                                                   'il_risk': 'no'},
                                                  {'project': 'aave-v3',
                                                   'symbol': 'WRSETH',
                                                   'pool_meta': None,
                                                   'pool_id': 'b28d1092-cf89-4c77-ad3e-cdd6cc981a77',
                                                   'tvl_usd': 937031.0,
                                                   'apy_pct': 0.0,
                                                   'apy_base_pct': 0.0,
                                                   'apy_reward_pct': None,
                                                   'apy_mean_30d_pct': 0.0,
                                                   'stablecoin': False,
                                                   'il_risk': 'no'},
                                                  {'project': 'stargate-v1',
                                                   'symbol': 'SGETH',
                                                   'pool_meta': None,
                                                   'pool_id': 'bd5bf59d-c1ac-4fb6-bfcc-fa36e45e7285',
                                                   'tvl_usd': 625860.0,
                                                   'apy_pct': 0.0,
                                                   'apy_base_pct': None,
                                                   'apy_reward_pct': 0.0,
                                                   'apy_mean_30d_pct': 0.0,
                                                   'stablecoin': False,
                                                   'il_risk': 'no'},
                                                  {'project': 'aave-v3',
                                                   'symbol': 'EZETH',
                                                   'pool_meta': None,
                                                   'pool_id': '3fdb0a90-f40e-438e-896a-c0b25ee8d1ed',
                                                   'tvl_usd': 613297.0,
                                                   'apy_pct': 0.0,
                                                   'apy_base_pct': 0.0,
                                                   'apy_reward_pct': None,
                                                   'apy_mean_30d_pct': 0.0,
                                                   'stablecoin': False,
                                                   'il_risk': 'no'}],
                  'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= '
                                  '$1M; largest_linea_pools_any_tvl lists the biggest Linea pools regardless of size.',
                  'top_pools_by_tvl': [{'project': 'ether.fi-stake',
                                        'symbol': 'WEETH',
                                        'pool_meta': None,
                                        'pool_id': 'd13ce20b-9c18-466e-be47-31ae642b0754',
                                        'tvl_usd': 115118209.0,
                                        'apy_pct': 2.853,
                                        'apy_base_pct': 2.853,
                                        'apy_reward_pct': 0.0,
                                        'apy_mean_30d_pct': 2.678,
                                        'stablecoin': False,
                                        'il_risk': 'no'}],
                  'top_stablecoin_pools_by_apy': [],
                  'tvl_weighted_stablecoin_apy_pct': None,
                  'best_stablecoin_pool': None,
                  'projects': [{'project': 'ether.fi-stake',
                                'pools_above_min_tvl': 1,
                                'tvl_usd': 115118209.0,
                                'best_stable_apy_pct': None}]},
 'summary': 'Linea stablecoin supply $30.7M (+0.22% 1d, +0.19% 7d, -16.99% 30d; 7d net flow $58.3k); MUSD dominance '
            '16.44%, USDC dominance 60.96%, USDT dominance 21.6%. Featured: USDC $18.7M, USDT $6.6M, MUSD $5.0M, DAI '
            '$97.0k, USDE $6.5k, USDL $20.1k, FRXUSD $3.4k, EURE $163.5k, RUSD $3.06, GRAI $14.7k. 1 Linea pools with '
            'TVL >= $1M; TVL-weighted stablecoin APY n/a.'}

_LINEA_BR_EXAMPLE: dict = {'as_of': '2026-12-24T09:32:28+00:00',
 'chain': 'Linea',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'neutral',
                   'stablecoin_supply_usd': 30704451.63,
                   'stablecoin_change_1d_pct': 0.22,
                   'stablecoin_change_7d_pct': 0.19,
                   'stablecoin_change_30d_pct': -16.99,
                   'net_flow_7d_usd': 58332.52,
                   'protocol_tvl_weighted_change_7d_pct': 8.41,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'linea_chain': {'linea_tvl_usd': 15422308.99,
                 'global_tvl_rank': 54,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60276006613.93,
                 'share_of_all_defi_tvl_pct': 0.026,
                 'chains_ranked_above': [{'chain': 'Hedera', 'tvl_usd': 17580651.43},
                                         {'chain': 'Elysium', 'tvl_usd': 16051223.74}],
                 'chains_ranked_below': [{'chain': 'Sei', 'tvl_usd': 14622789.81},
                                         {'chain': 'Canton', 'tvl_usd': 14522112.0}],
                 'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33024809196.02},
                                 {'rank': 2, 'chain': 'Base', 'tvl_usd': 4101416114.11},
                                 {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4082950261.55},
                                 {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3983138030.31},
                                 {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3657517097.63}]},
 'top_protocols': {'leader': 'Renzo',
                   'leader_share_pct': 40.47,
                   'top3_share_pct': 74.61,
                   'hhi': 2284.0,
                   'hhi_label': 'moderate',
                   'top5': [{'protocol': 'Renzo',
                             'category': 'Liquid Restaking',
                             'linea_tvl_usd': 10973112.17,
                             'share_of_linea_defi_pct': 40.47,
                             'tvl_change_1d_pct': 2.16,
                             'tvl_change_7d_pct': 10.69},
                            {'protocol': 'Deri V4',
                             'category': 'Options',
                             'linea_tvl_usd': 5160319.58,
                             'share_of_linea_defi_pct': 19.03,
                             'tvl_change_1d_pct': 1.86,
                             'tvl_change_7d_pct': 9.6},
                            {'protocol': 'Aave V3',
                             'category': 'Lending',
                             'linea_tvl_usd': 4093945.22,
                             'share_of_linea_defi_pct': 15.1,
                             'tvl_change_1d_pct': 1.44,
                             'tvl_change_7d_pct': 6.63},
                            {'protocol': 'Uniswap V4',
                             'category': 'Dexs',
                             'linea_tvl_usd': 1033845.32,
                             'share_of_linea_defi_pct': 3.81,
                             'tvl_change_1d_pct': 0.91,
                             'tvl_change_7d_pct': 3.81},
                            {'protocol': 'Stargate V1',
                             'category': 'Cross Chain Bridge',
                             'linea_tvl_usd': 1000209.95,
                             'share_of_linea_defi_pct': 3.69,
                             'tvl_change_1d_pct': 0.56,
                             'tvl_change_7d_pct': 1.99}]},
 'stablecoins': {'total_linea_stablecoin_supply_usd': 30704451.63,
                 'total_change_1d_pct': 0.22,
                 'total_change_7d_pct': 0.19,
                 'total_change_30d_pct': -16.99,
                 'net_flow_7d_usd': 58332.52,
                 'musd_dominance_pct': 16.44,
                 'usdc_dominance_pct': 60.96,
                 'usdt_dominance_pct': 21.6,
                 'featured': {'USDC': 18717334.69,
                              'USDT': 6633534.71,
                              'MUSD': 5048367.41,
                              'DAI': 97025.91,
                              'USDE': 6485.42,
                              'USDL': 20063.82,
                              'FRXUSD': 3356.78,
                              'EURE': 163494.34,
                              'RUSD': 3.06,
                              'GRAI': 14723.51}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [{'project': 'ether.fi-stake',
                                      'symbol': 'WEETH',
                                      'pool_meta': None,
                                      'pool_id': 'd13ce20b-9c18-466e-be47-31ae642b0754',
                                      'tvl_usd': 115118209.0,
                                      'apy_pct': 2.853,
                                      'apy_base_pct': 2.853,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 2.678,
                                      'stablecoin': False,
                                      'il_risk': 'no'}],
                'largest_linea_pools_any_tvl': [{'project': 'ether.fi-stake',
                                                 'symbol': 'WEETH',
                                                 'pool_meta': None,
                                                 'pool_id': 'd13ce20b-9c18-466e-be47-31ae642b0754',
                                                 'tvl_usd': 115118209.0,
                                                 'apy_pct': 2.853,
                                                 'apy_base_pct': 2.853,
                                                 'apy_reward_pct': 0.0,
                                                 'apy_mean_30d_pct': 2.678,
                                                 'stablecoin': False,
                                                 'il_risk': 'no'},
                                                {'project': 'aave-v3',
                                                 'symbol': 'WETH',
                                                 'pool_meta': None,
                                                 'pool_id': '40a5252b-305d-495a-9582-664a09ef2dc5',
                                                 'tvl_usd': 942226.0,
                                                 'apy_pct': 0.99,
                                                 'apy_base_pct': 0.99,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 1.046,
                                                 'stablecoin': False,
                                                 'il_risk': 'no'},
                                                {'project': 'aave-v3',
                                                 'symbol': 'WRSETH',
                                                 'pool_meta': None,
                                                 'pool_id': 'b28d1092-cf89-4c77-ad3e-cdd6cc981a77',
                                                 'tvl_usd': 937031.0,
                                                 'apy_pct': 0.0,
                                                 'apy_base_pct': 0.0,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 0.0,
                                                 'stablecoin': False,
                                                 'il_risk': 'no'},
                                                {'project': 'stargate-v1',
                                                 'symbol': 'SGETH',
                                                 'pool_meta': None,
                                                 'pool_id': 'bd5bf59d-c1ac-4fb6-bfcc-fa36e45e7285',
                                                 'tvl_usd': 625860.0,
                                                 'apy_pct': 0.0,
                                                 'apy_base_pct': None,
                                                 'apy_reward_pct': 0.0,
                                                 'apy_mean_30d_pct': 0.0,
                                                 'stablecoin': False,
                                                 'il_risk': 'no'},
                                                {'project': 'aave-v3',
                                                 'symbol': 'EZETH',
                                                 'pool_meta': None,
                                                 'pool_id': '3fdb0a90-f40e-438e-896a-c0b25ee8d1ed',
                                                 'tvl_usd': 613297.0,
                                                 'apy_pct': 0.0,
                                                 'apy_base_pct': 0.0,
                                                 'apy_reward_pct': None,
                                                 'apy_mean_30d_pct': 0.0,
                                                 'stablecoin': False,
                                                 'il_risk': 'no'}]},
 'agent_brief': 'Linea holds $15.4M TVL, #54 among 426 chains (0.026% of all DeFi TVL). Linea stablecoin supply is '
                '$30.7M (+0.22% 1d, +0.19% 7d), signalling neutral; MUSD dominance 16.44%, USDC dominance 60.96%, USDT '
                'dominance 21.6%. Renzo leads Linea DeFi with 40.47% share (top-3 74.61%, HHI 2284.0, moderate). No '
                'Linea stablecoin pools with TVL >= $1M and positive APY are currently listed. Informational only; not '
                'financial advice.'}


LINEA_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/linea-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Linea ecosystem size and structure: live Linea chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Linea DeFi protocols by Linea TVL (Renzo, Deri V4, "
            "Aave V3, Uniswap V4, Stargate V1 and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, "
            "with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _LINEA_NO_PARAMS,
        "output_example": _LINEA_TVL_EXAMPLE,
        "tags": ["linea", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/linea-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Linea stablecoin flows and yields: live Linea stablecoin supply breakdown (USDC, "
            "USDT, MUSD, DAI, USDe, USDL and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT/MUSD "
            "dominance; top Linea DeFi yield pools (ether.fi, Aave V3, Etherex, Lynex, Stargate, Euler and others; "
            "TVL >= $1M plus the largest Linea pools of any size) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _LINEA_NO_PARAMS,
        "output_example": _LINEA_YS_EXAMPLE,
        "tags": ["linea", "stablecoins", "yields", "flows"],
    },
    "/v1/linea-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Linea ecosystem call: structured agent brief combining the Linea capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT/MUSD dominance, and top Linea yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _LINEA_NO_PARAMS,
        "output_example": _LINEA_BR_EXAMPLE,
        "tags": ["linea", "ecosystem", "brief", "agent"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **LINEA_PRODUCTS}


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


async def _run(coro):
    try:
        return JSONResponse(await coro)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


async def _currency_run(fn, currency: str):
    try:
        return JSONResponse(await fn(currency))
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/iv-surface")
async def v1_iv_surface(
    currency: str = Query("BTC", description="BTC or ETH"),
) -> JSONResponse:
    return await _currency_run(iv_surface, currency)


@app.get("/v1/futures-basis")
async def v1_futures_basis(
    currency: str = Query("BTC", description="BTC or ETH"),
) -> JSONResponse:
    return await _currency_run(futures_basis, currency)


@app.get("/v1/options-flow-summary")
async def v1_options_flow_summary(
    currency: str = Query("BTC", description="BTC or ETH"),
) -> JSONResponse:
    return await _currency_run(options_flow_summary, currency)


async def _run_linea(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/linea-tvl-protocols")
async def v1_linea_tvl_protocols() -> JSONResponse:
    return await _run_linea(linea_tvl_protocols())


@app.get("/v1/linea-yields-stablecoins")
async def v1_linea_yields_stablecoins() -> JSONResponse:
    return await _run_linea(linea_yields_stablecoins())


@app.get("/v1/linea-ecosystem-brief")
async def v1_linea_ecosystem_brief() -> JSONResponse:
    return await _run_linea(linea_ecosystem_brief())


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
        "linea_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in LINEA_PRODUCTS.items()},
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
            "GET /v1/iv-surface?currency=BTC": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/futures-basis?currency=BTC": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/options-flow-summary?currency=BTC": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Linea Ecosystem Intel]" for path, p in LINEA_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
