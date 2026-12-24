"""Macro Treasury Yields & Crypto Regime Intel — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from scanner import crypto_spot_breadth, macro_regime_snapshot, treasury_yield_curve
from troneco import tron_ecosystem_brief, tron_tvl_protocols, tron_yields_stablecoins
from injectiveeco import injective_ecosystem_brief, injective_tvl_protocols, injective_yields_stablecoins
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
DEFAULT_PUBLIC_BASE_URL = "https://macro-crypto-regime-intel.onrender.com"
PORT = int(os.getenv("PORT", "8412"))

SERVICE_NAME = "Macro Treasury Yields & Crypto Regime Intel"
SERVICE_DESCRIPTION = (
    "x402-paid macro and crypto regime intelligence for agents, from US Treasury and public crypto exchange APIs: "
    "the live US Treasury daily par yield curve (1M-30Y) with 1d/1w/1m/1y changes in bp, 10Y-2Y and 10Y-3M slopes, "
    "inversion and curve shape, TIPS real yields and breakeven inflation, Fiscal Data average interest rates on bills, "
    "notes, bonds, TIPS and FRNs with MoM/YoY changes, and total public debt; live crypto spot breadth across 19 majors "
    "(BTC, ETH, SOL, XRP, DOGE, LINK, AAVE, SUI, AVAX, ...) from Coinbase, Kraken and Hyperliquid with 24h returns, "
    "advance/decline, median return, dispersion, BTC vs alts leadership, volume leaders and Hyperliquid funding/OI; and "
    "a unified macro-crypto regime snapshot (risk-on / neutral / risk-off) with yield-pressure and breadth scores, key "
    "drivers and an agent summary. No query parameters required. Pay per call in USDC on Base."
)

_NO_INPUT_SCHEMA: dict[str, Any] = {}

_TYC_EXAMPLE = {
    "record_date": "2026-12-23",
    "par_yield_curve_pct": {
        "3m": {"yield_pct": 4.46, "change_bp": {"1d": 1.0, "1w": 6.0, "1m": 7.0, "1y": 80.0}},
        "2y": {"yield_pct": 4.86, "change_bp": {"1d": 1.0, "1w": 15.0, "1m": 23.0, "1y": 130.0}},
        "10y": {"yield_pct": 5.03, "change_bp": {"1d": 1.0, "1w": 13.0, "1m": 11.0, "1y": 85.0}},
        "30y": {"yield_pct": 5.42, "change_bp": {"1d": 1.0, "1w": 12.0, "1m": 13.0, "1y": 60.0}},
    },
    "slopes_bp": {"10y_minus_2y": 17.0, "10y_minus_3m": 57.0, "30y_minus_5y": 55.0, "butterfly_2s5s10s": -15.0},
    "inversion": {"10y_2y_inverted": False, "10y_3m_inverted": False, "curve_shape": "flat"},
    "ten_year": {"yield_pct": 5.03, "percentile_in_trailing_year": 88.1, "trailing_year_low": 3.97, "trailing_year_high": 5.31},
    "real_yields_tips": {"record_date": "2026-12-23", "tips_real_yields": {"10y": {"real_yield_pct": 2.86, "change_bp_1m": 8.0}},
                         "breakeven_inflation_pct": {"10y": 2.17}},
    "fiscal_data_average_rates": {"record_date": "2026-11-30", "average_interest_rates_on_treasury_securities": {
        "bills": {"avg_rate_pct": 4.101, "change_bp_mom": 8.7, "change_bp_yoy": 11.8},
        "notes": {"avg_rate_pct": 3.451, "change_bp_mom": 5.2, "change_bp_yoy": 31.8},
        "bonds": {"avg_rate_pct": 3.495, "change_bp_mom": 1.2, "change_bp_yoy": 14.9},
        "tips": {"avg_rate_pct": 1.243, "change_bp_mom": 1.6, "change_bp_yoy": 27.1},
        "frn": {"avg_rate_pct": 4.293, "change_bp_mom": 12.3, "change_bp_yoy": 32.8}}},
    "total_public_debt": {"record_date": "2026-12-22", "total_public_debt_usd": 40865066749677.99},
    "yield_pressure": {"yield_pressure_score": 83.2, "level": "high"},
    "summary": "US Treasury par curve 2026-12-23: 3M 4.46%, 2Y 4.86%, 10Y 5.03%, 30Y 5.42%; 10Y-2Y 17.0 bp, 10Y-3M 57.0 bp (flat). Yield pressure 83.2/100 (high).",
}
_CSB_EXAMPLE = {
    "breadth": {
        "assets_covered": 19, "advancing": 18, "declining": 1, "advancing_pct": 94.7, "advance_decline_ratio": 18.0,
        "mean_return_pct_24h": 1.317, "median_return_pct_24h": 1.11, "dispersion_stdev_pct": 1.143,
        "btc_vs_alts": {"btc_return_pct_24h": -0.508, "alt_median_return_pct_24h": 1.16, "alts_outperforming_btc": 18, "leadership": "alts_leading"},
        "top_gainers": [{"symbol": "UNI", "change_pct_24h": 4.022}],
        "spot_volume_leaders": [{"symbol": "BTC", "spot_volume_24h_usd": 179357469.11}],
        "breadth_score": 81.3, "breadth_label": "strong_advance",
    },
    "assets": [{"symbol": "BTC", "price_usd": 47161.9, "change_pct_24h": -0.508, "change_source": "coinbase_24h",
                "spot_volume_24h_usd": 179357469.11,
                "hyperliquid_perp": {"funding_annualized_pct": 10.95, "open_interest_usd": 2307755799.94}}],
    "hyperliquid_posture": {"median_major_funding_annualized_pct": 10.95, "positioning_posture": "neutral",
                            "share_of_all_perps_positive_funding_pct": 82.5},
    "summary": "18/19 majors advancing over 24h (94.7%), median 1.11%, BTC -0.508% vs alt median 1.16% (alts_leading); breadth score 81.3/100 (strong_advance).",
}
_MRS_EXAMPLE = {
    "regime": {"classification": "neutral", "regime_score": 58.0, "confidence": "low",
               "component_scores": {"crypto_breadth": 81.3, "rates_support": 16.8, "perp_positioning": 61.6}},
    "key_drivers": ["Crypto breadth 81.3/100: 18/19 majors up, median 24h 1.11%",
                    "Yield pressure 83.2/100 (high): 10Y yield 5.03% is at the 88.1th percentile of its trailing year"],
    "treasury": {"record_date": "2026-12-23", "yields_pct": {"3m": 4.46, "2y": 4.86, "10y": 5.03, "30y": 5.42}, "curve_shape": "flat",
                 "yield_pressure": {"yield_pressure_score": 83.2, "level": "high"}},
    "crypto_breadth": {"breadth_score": 81.3, "advancing_pct": 94.7, "median_return_pct_24h": 1.11},
    "hyperliquid_posture": {"median_major_funding_annualized_pct": 10.95, "positioning_posture": "neutral"},
    "agent_summary": "Macro-crypto regime: neutral (score 58.0/100, confidence low). Crypto breadth 81.3/100: 18/19 majors up, median 24h 1.11%. Yield pressure 83.2/100 (high).",
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/treasury-yield-curve": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live US Treasury rates and yield-curve analytics: daily par yield curve (1M, 3M, 6M, 1Y, "
            "2Y, 5Y, 10Y, 20Y, 30Y) with latest record date and 1d/1w/1m/1y changes in bp, 10Y-2Y / 10Y-3M / 30Y-5Y "
            "slopes, inversion flags and curve shape, 10Y percentile vs trailing year, TIPS real yields and breakeven "
            "inflation, US Treasury Fiscal Data average interest rates on bills, notes, bonds, TIPS and FRNs with "
            "MoM/YoY changes, total public debt, and a 0-100 yield-pressure score. No query parameters"
        ),
        "input": {},
        "schema": {"properties": _NO_INPUT_SCHEMA},
        "output_example": _TYC_EXAMPLE,
        "tags": ["macro", "treasury", "yield-curve", "interest-rates", "tips", "bonds"],
    },
    "/v1/crypto-spot-breadth": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live crypto market breadth across 19 majors (BTC, ETH, SOL, XRP, DOGE, LINK, AAVE, SUI, "
            "AVAX, BNB, ADA, LTC, DOT, HYPE, TRX, UNI, NEAR, APT, BCH) from Coinbase, Kraken and Hyperliquid: price and "
            "24h % change per asset, advancing vs declining %, advance/decline ratio, mean/median return, dispersion, "
            "BTC vs alts leadership, top gainers/losers, spot and perp volume leaders, a 0-100 breadth score, and "
            "Hyperliquid funding/open-interest posture. No query parameters"
        ),
        "input": {},
        "schema": {"properties": _NO_INPUT_SCHEMA},
        "output_example": _CSB_EXAMPLE,
        "tags": ["crypto", "breadth", "spot", "market-regime", "hyperliquid", "funding"],
    },
    "/v1/macro-regime-snapshot": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a unified macro-crypto regime read: US Treasury yields/curve and yield pressure combined "
            "with crypto spot breadth and Hyperliquid funding/OI posture into a risk-on / neutral / risk-off "
            "classification with a 0-100 regime score, confidence, component scores, key drivers and a structured agent "
            "summary. No query parameters"
        ),
        "input": {},
        "schema": {"properties": _NO_INPUT_SCHEMA},
        "output_example": _MRS_EXAMPLE,
        "tags": ["macro", "crypto", "regime", "risk-on", "risk-off", "treasury", "breadth"],
    },
}


# --- Milestone #35: Tron Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped) so each Bazaar extension stays under PayAI's
# discovery size limit; the live paid responses are unchanged and return full lists.
_TRON_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_TRON_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T08:44:36+00:00',
 'chain': 'Tron',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'tron_chain': {'tron_tvl_usd': 3985936793.88,
                'global_tvl_rank': 4,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60082828898.76,
                'share_of_all_defi_tvl_pct': 6.634,
                'chains_ranked_above': [{'chain': 'Base', 'tvl_usd': 4092492732.58},
                                        {'chain': 'Solana', 'tvl_usd': 4074078112.05}],
                'chains_ranked_below': [{'chain': 'BSC', 'tvl_usd': 3642316313.66},
                                        {'chain': 'Hyperliquid L1', 'tvl_usd': 2323600472.28}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.46},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492732.58},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                                {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'tron_defi': {'tron_defi_protocols_count': 35,
               'sum_tron_defi_protocol_tvl_usd': 6825844859.88,
               'top_protocols': [{'rank': 1,
                                  'protocol': 'JustLend sTRX',
                                  'slug': 'justlend-strx',
                                  'category': 'Liquid Staking',
                                  'parent_protocol': 'parent#justlend',
                                  'tron_tvl_usd': 2828327483.67,
                                  'share_of_tron_defi_pct': 41.44,
                                  'tvl_change_1d_pct': 0.58,
                                  'tvl_change_7d_pct': 2.27,
                                  'overlaps_underlying': False},
                                 {'rank': 2,
                                  'protocol': 'JustLend V1',
                                  'slug': 'justlend-v1',
                                  'category': 'Lending',
                                  'parent_protocol': 'parent#justlend',
                                  'tron_tvl_usd': 2600353228.25,
                                  'share_of_tron_defi_pct': 38.1,
                                  'tvl_change_1d_pct': -0.19,
                                  'tvl_change_7d_pct': 3.43,
                                  'overlaps_underlying': False},
                                 {'rank': 3,
                                  'protocol': 'USDD',
                                  'slug': 'usdd',
                                  'category': 'CDP',
                                  'parent_protocol': None,
                                  'tron_tvl_usd': 881589170.72,
                                  'share_of_tron_defi_pct': 12.92,
                                  'tvl_change_1d_pct': -0.18,
                                  'tvl_change_7d_pct': 1.53,
                                  'overlaps_underlying': False},
                                 {'rank': 4,
                                  'protocol': 'SUNSwap V2',
                                  'slug': 'sunswap-v2',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#sun',
                                  'tron_tvl_usd': 232795640.74,
                                  'share_of_tron_defi_pct': 3.41,
                                  'tvl_change_1d_pct': 1.59,
                                  'tvl_change_7d_pct': 0.86,
                                  'overlaps_underlying': False},
                                 {'rank': 5,
                                  'protocol': 'SunSwap V4',
                                  'slug': 'sunswap-v4',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#sun',
                                  'tron_tvl_usd': 149027416.88,
                                  'share_of_tron_defi_pct': 2.18,
                                  'tvl_change_1d_pct': 0.1,
                                  'tvl_change_7d_pct': 0.48,
                                  'overlaps_underlying': False},
                                 {'rank': 6,
                                  'protocol': 'SUNSwap V3',
                                  'slug': 'sunswap-v3',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#sun',
                                  'tron_tvl_usd': 69090938.09,
                                  'share_of_tron_defi_pct': 1.01,
                                  'tvl_change_1d_pct': 0.03,
                                  'tvl_change_7d_pct': 0.52,
                                  'overlaps_underlying': False},
                                 {'rank': 7,
                                  'protocol': 'SUNSwap V1',
                                  'slug': 'sunswap-v1',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#sun',
                                  'tron_tvl_usd': 42677392.69,
                                  'share_of_tron_defi_pct': 0.63,
                                  'tvl_change_1d_pct': 1.7,
                                  'tvl_change_7d_pct': 1.03,
                                  'overlaps_underlying': False},
                                 {'rank': 8,
                                  'protocol': 'CatFee Staking Vault',
                                  'slug': 'catfee-staking-vault',
                                  'category': 'Staking Pool',
                                  'parent_protocol': None,
                                  'tron_tvl_usd': 8993422.23,
                                  'share_of_tron_defi_pct': 0.13,
                                  'tvl_change_1d_pct': 0.81,
                                  'tvl_change_7d_pct': 2.52,
                                  'overlaps_underlying': False}],
               'concentration': {'hhi': 3352.8,
                                 'hhi_label': 'highly_concentrated',
                                 'top3_share_pct': 92.45,
                                 'leader': 'JustLend sTRX',
                                 'leader_share_pct': 41.44,
                                 'basis': 'share of summed Tron TVL across DeFi protocols (excludes CEX/Bridge '
                                          'categories)'},
               'tvl_weighted_change_1d_pct': 0.21,
               'tvl_weighted_change_7d_pct': 2.5,
               'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                              'momentum proxy.',
               'category_breakdown': [{'category': 'Liquid Staking', 'tron_tvl_usd': 2828342550.72, 'share_pct': 41.44},
                                      {'category': 'Lending', 'tron_tvl_usd': 2602419227.79, 'share_pct': 38.13},
                                      {'category': 'CDP', 'tron_tvl_usd': 881589170.72, 'share_pct': 12.92},
                                      {'category': 'Dexs', 'tron_tvl_usd': 498187255.47, 'share_pct': 7.3},
                                      {'category': 'Staking Pool', 'tron_tvl_usd': 9010073.15, 'share_pct': 0.13},
                                      {'category': 'RWA', 'tron_tvl_usd': 2551718.1, 'share_pct': 0.04}],
               'non_defi_context': [{'protocol': 'HTX', 'category': 'CEX', 'tron_tvl_usd': 2537803688.24},
                                    {'protocol': 'Binance CEX', 'category': 'CEX', 'tron_tvl_usd': 2180435702.29},
                                    {'protocol': 'JustCryptos', 'category': 'Bridge', 'tron_tvl_usd': 1597761083.1}]},
 'summary': 'Tron chain TVL is $3.99B, rank #4 of 426 chains (6.634% of all-chain DeFi TVL). Top Tron DeFi protocols: '
            'JustLend sTRX $2.83B, JustLend V1 $2.60B, USDD $881.6M. Top-3 share 92.45%, HHI 3352.8 '
            '(highly_concentrated); TVL-weighted protocol change +0.21% 1d / +2.50% 7d.'}

_TRON_YS_EXAMPLE: dict = {'as_of': '2026-12-24T08:44:37+00:00',
 'chain': 'Tron',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'tron_stablecoins': {'total_tron_stablecoin_supply_usd': 90199755137.82,
                      'total_change_1d_pct': -0.01,
                      'total_change_7d_pct': -1.31,
                      'total_change_30d_pct': -3.01,
                      'net_flow_1d_usd': -12246275.36,
                      'net_flow_7d_usd': -1194256285.18,
                      'net_flow_30d_usd': -2802660524.43,
                      'usd_pegged_supply_usd': 90199419737.35,
                      'stablecoins_tracked': 16,
                      'usdc_dominance_pct': 0.03,
                      'usdt_dominance_pct': 98.4,
                      'dominance_note': 'USDC includes USDC.e (bridged) if listed separately; USDT includes USDT0 if '
                                        'listed separately.',
                      'featured': {'USDT': 88752646153.86,
                                   'USDC': 27924551.37,
                                   'USDD': 1133121835.21,
                                   'TUSD': 168247283.07,
                                   'USDJ': 234301.94,
                                   'USD1': 10048518.25,
                                   'USDE': 3.7,
                                   'PYUSD': 23.0},
                      'top_stablecoins': [{'symbol': 'USDT',
                                           'name': 'Tether',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.99884,
                                           'supply_usd': 88752646153.86,
                                           'share_pct': 98.4,
                                           'change_1d_pct': -0.0,
                                           'change_7d_pct': -1.34,
                                           'change_30d_pct': -3.04},
                                          {'symbol': 'USDD',
                                           'name': 'USDD',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9954154434965062,
                                           'supply_usd': 1133121835.21,
                                           'share_pct': 1.26,
                                           'change_1d_pct': -1.07,
                                           'change_7d_pct': 0.79,
                                           'change_30d_pct': -1.68},
                                          {'symbol': 'TUSD',
                                           'name': 'TrueUSD',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9984204758749999,
                                           'supply_usd': 168247283.07,
                                           'share_pct': 0.19,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0},
                                          {'symbol': 'U',
                                           'name': 'United Stables',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 1.00000541689914,
                                           'supply_usd': 55000497.93,
                                           'share_pct': 0.06,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': 0.0}],
                      'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'tron_yields': {'min_pool_tvl_usd': 1000000.0,
                 'tron_pools_total': 25,
                 'tron_pools_above_min_tvl': 16,
                 'top_pools_by_tvl': [{'project': 'justlend-strx',
                                       'symbol': 'STRX',
                                       'pool_meta': None,
                                       'pool_id': '9c268e8f-da01-5a7b-95df-fb2ac994c655',
                                       'tvl_usd': 2817955079.0,
                                       'apy_pct': 4.101,
                                       'apy_base_pct': 4.101,
                                       'apy_reward_pct': None,
                                       'apy_mean_30d_pct': 4.124,
                                       'stablecoin': False,
                                       'il_risk': 'no'},
                                      {'project': 'justlend-v1',
                                       'symbol': 'ETH',
                                       'pool_meta': None,
                                       'pool_id': 'ae255d3e-5f02-4edd-aab3-ba43eead3a06',
                                       'tvl_usd': 741960907.0,
                                       'apy_pct': 0.001,
                                       'apy_base_pct': 0.001,
                                       'apy_reward_pct': 0.0,
                                       'apy_mean_30d_pct': 0.001,
                                       'stablecoin': False,
                                       'il_risk': 'no'},
                                      {'project': 'justlend-v1',
                                       'symbol': 'STRX',
                                       'pool_meta': None,
                                       'pool_id': '31e2bebc-85e6-4974-b2e3-7f24675095cf',
                                       'tvl_usd': 671073589.0,
                                       'apy_pct': 0.002,
                                       'apy_base_pct': 0.002,
                                       'apy_reward_pct': 0.0,
                                       'apy_mean_30d_pct': 0.002,
                                       'stablecoin': False,
                                       'il_risk': 'no'},
                                      {'project': 'justlend-v1',
                                       'symbol': 'TRX',
                                       'pool_meta': None,
                                       'pool_id': '90d3f42a-8700-4b9f-baa8-090a3c4322c9',
                                       'tvl_usd': 450987217.0,
                                       'apy_pct': 0.377,
                                       'apy_base_pct': 0.377,
                                       'apy_reward_pct': 0.0,
                                       'apy_mean_30d_pct': 0.398,
                                       'stablecoin': False,
                                       'il_risk': 'no'}],
                 'top_stablecoin_pools_by_apy': [{'project': 'justlend-v1',
                                                  'symbol': 'USDD',
                                                  'pool_meta': None,
                                                  'pool_id': 'f179ea6c-3345-432f-b727-9e68e7881105',
                                                  'tvl_usd': 392011687.0,
                                                  'apy_pct': 4.163,
                                                  'apy_base_pct': 0.001,
                                                  'apy_reward_pct': 4.162,
                                                  'apy_mean_30d_pct': 4.014,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'justlend-v1',
                                                  'symbol': 'USDT',
                                                  'pool_meta': None,
                                                  'pool_id': 'dac406f6-5600-437e-849d-f03daa383864',
                                                  'tvl_usd': 88501809.0,
                                                  'apy_pct': 1.946,
                                                  'apy_base_pct': 1.946,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 2.008,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'justlend-v1',
                                                  'symbol': 'TUSD',
                                                  'pool_meta': None,
                                                  'pool_id': '535daca1-b457-48be-b93f-82b7a7fa1e0a',
                                                  'tvl_usd': 1313603.0,
                                                  'apy_pct': 0.838,
                                                  'apy_base_pct': 0.838,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 1.204,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'}],
                 'tvl_weighted_stablecoin_apy_pct': 3.721,
                 'best_stablecoin_pool': {'project': 'justlend-v1',
                                          'symbol': 'USDD',
                                          'pool_meta': None,
                                          'pool_id': 'f179ea6c-3345-432f-b727-9e68e7881105',
                                          'tvl_usd': 392011687.0,
                                          'apy_pct': 4.163,
                                          'apy_base_pct': 0.001,
                                          'apy_reward_pct': 4.162,
                                          'apy_mean_30d_pct': 4.014,
                                          'stablecoin': True,
                                          'il_risk': 'no'},
                 'projects': [{'project': 'justlend-strx',
                               'pools_above_min_tvl': 1,
                               'tvl_usd': 2817955079.0,
                               'best_stable_apy_pct': None},
                              {'project': 'justlend-v1',
                               'pools_above_min_tvl': 13,
                               'tvl_usd': 2671181539.0,
                               'best_stable_apy_pct': 4.163},
                              {'project': 'tr-energy',
                               'pools_above_min_tvl': 1,
                               'tvl_usd': 76625894.0,
                               'best_stable_apy_pct': None}]},
 'summary': 'Tron stablecoin supply $90.20B (-0.01% 1d, -1.31% 7d, -3.01% 30d; 7d net flow $-1.19B); USDC dominance '
            '0.03%, USDT dominance 98.4%. Featured: USDT $88.75B, USDC $27.9M, USDD $1.13B, TUSD $168.2M, USDJ '
            '$234.3k, USD1 $10.0M, USDE $3.70, PYUSD $23.00. 16 Tron pools with TVL >= $1M; TVL-weighted stablecoin '
            'APY 3.721%; best stablecoin pool justlend-v1 USDD at 4.163% APY ($392.0M).'}

_TRON_BR_EXAMPLE: dict = {'as_of': '2026-12-24T08:44:37+00:00',
 'chain': 'Tron',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'outflows',
                   'stablecoin_supply_usd': 90199755137.82,
                   'stablecoin_change_1d_pct': -0.01,
                   'stablecoin_change_7d_pct': -1.31,
                   'stablecoin_change_30d_pct': -3.01,
                   'net_flow_7d_usd': -1194256285.18,
                   'protocol_tvl_weighted_change_7d_pct': 2.5,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'tron_chain': {'tron_tvl_usd': 3985936793.88,
                'global_tvl_rank': 4,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60082828898.76,
                'share_of_all_defi_tvl_pct': 6.634,
                'chains_ranked_above': [{'chain': 'Base', 'tvl_usd': 4092492732.58},
                                        {'chain': 'Solana', 'tvl_usd': 4074078112.05}],
                'chains_ranked_below': [{'chain': 'BSC', 'tvl_usd': 3642316313.66},
                                        {'chain': 'Hyperliquid L1', 'tvl_usd': 2323600472.28}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 32870574607.46},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4092492732.58},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4074078112.05},
                                {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3985936793.88},
                                {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3642316313.66}]},
 'top_protocols': {'leader': 'JustLend sTRX',
                   'leader_share_pct': 41.44,
                   'top3_share_pct': 92.45,
                   'hhi': 3352.8,
                   'hhi_label': 'highly_concentrated',
                   'top5': [{'protocol': 'JustLend sTRX',
                             'category': 'Liquid Staking',
                             'tron_tvl_usd': 2828327483.67,
                             'share_of_tron_defi_pct': 41.44,
                             'tvl_change_1d_pct': 0.58,
                             'tvl_change_7d_pct': 2.27},
                            {'protocol': 'JustLend V1',
                             'category': 'Lending',
                             'tron_tvl_usd': 2600353228.25,
                             'share_of_tron_defi_pct': 38.1,
                             'tvl_change_1d_pct': -0.19,
                             'tvl_change_7d_pct': 3.43},
                            {'protocol': 'USDD',
                             'category': 'CDP',
                             'tron_tvl_usd': 881589170.72,
                             'share_of_tron_defi_pct': 12.92,
                             'tvl_change_1d_pct': -0.18,
                             'tvl_change_7d_pct': 1.53},
                            {'protocol': 'SUNSwap V2',
                             'category': 'Dexs',
                             'tron_tvl_usd': 232795640.74,
                             'share_of_tron_defi_pct': 3.41,
                             'tvl_change_1d_pct': 1.59,
                             'tvl_change_7d_pct': 0.86},
                            {'protocol': 'SunSwap V4',
                             'category': 'Dexs',
                             'tron_tvl_usd': 149027416.88,
                             'share_of_tron_defi_pct': 2.18,
                             'tvl_change_1d_pct': 0.1,
                             'tvl_change_7d_pct': 0.48}]},
 'stablecoins': {'total_tron_stablecoin_supply_usd': 90199755137.82,
                 'total_change_1d_pct': -0.01,
                 'total_change_7d_pct': -1.31,
                 'total_change_30d_pct': -3.01,
                 'net_flow_7d_usd': -1194256285.18,
                 'usdc_dominance_pct': 0.03,
                 'usdt_dominance_pct': 98.4,
                 'featured': {'USDT': 88752646153.86,
                              'USDC': 27924551.37,
                              'USDD': 1133121835.21,
                              'TUSD': 168247283.07,
                              'USDJ': 234301.94,
                              'USD1': 10048518.25,
                              'USDE': 3.7,
                              'PYUSD': 23.0}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 3.721,
                'best_stablecoin_pool': {'project': 'justlend-v1',
                                         'symbol': 'USDD',
                                         'pool_meta': None,
                                         'pool_id': 'f179ea6c-3345-432f-b727-9e68e7881105',
                                         'tvl_usd': 392011687.0,
                                         'apy_pct': 4.163,
                                         'apy_base_pct': 0.001,
                                         'apy_reward_pct': 4.162,
                                         'apy_mean_30d_pct': 4.014,
                                         'stablecoin': True,
                                         'il_risk': 'no'},
                'top_stablecoin_pools_by_apy': [{'project': 'justlend-v1',
                                                 'symbol': 'USDD',
                                                 'pool_meta': None,
                                                 'pool_id': 'f179ea6c-3345-432f-b727-9e68e7881105',
                                                 'tvl_usd': 392011687.0,
                                                 'apy_pct': 4.163,
                                                 'apy_base_pct': 0.001,
                                                 'apy_reward_pct': 4.162,
                                                 'apy_mean_30d_pct': 4.014,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'},
                                                {'project': 'justlend-v1',
                                                 'symbol': 'USDT',
                                                 'pool_meta': None,
                                                 'pool_id': 'dac406f6-5600-437e-849d-f03daa383864',
                                                 'tvl_usd': 88501809.0,
                                                 'apy_pct': 1.946,
                                                 'apy_base_pct': 1.946,
                                                 'apy_reward_pct': 0.0,
                                                 'apy_mean_30d_pct': 2.008,
                                                 'stablecoin': True,
                                                 'il_risk': 'no'}],
                'top_pools_by_tvl': [{'project': 'justlend-strx',
                                      'symbol': 'STRX',
                                      'pool_meta': None,
                                      'pool_id': '9c268e8f-da01-5a7b-95df-fb2ac994c655',
                                      'tvl_usd': 2817955079.0,
                                      'apy_pct': 4.101,
                                      'apy_base_pct': 4.101,
                                      'apy_reward_pct': None,
                                      'apy_mean_30d_pct': 4.124,
                                      'stablecoin': False,
                                      'il_risk': 'no'},
                                     {'project': 'justlend-v1',
                                      'symbol': 'ETH',
                                      'pool_meta': None,
                                      'pool_id': 'ae255d3e-5f02-4edd-aab3-ba43eead3a06',
                                      'tvl_usd': 741960907.0,
                                      'apy_pct': 0.001,
                                      'apy_base_pct': 0.001,
                                      'apy_reward_pct': 0.0,
                                      'apy_mean_30d_pct': 0.001,
                                      'stablecoin': False,
                                      'il_risk': 'no'}]},
 'agent_brief': 'Tron holds $3.99B TVL, #4 among 426 chains (6.634% of all DeFi TVL). Tron stablecoin supply is '
                '$90.20B (-0.01% 1d, -1.31% 7d), signalling outflows; USDC dominance 0.03%, USDT dominance 98.4%. '
                'JustLend sTRX leads Tron DeFi with 41.44% share (top-3 92.45%, HHI 3352.8, highly_concentrated). '
                'TVL-weighted Tron stablecoin APY is 3.721%, with justlend-v1 USDD best at 4.163% ($392.0M TVL). '
                'Informational only; not financial advice.'}


TRON_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/tron-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Tron ecosystem size and structure: live Tron chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Tron DeFi protocols by Tron TVL (JustLend sTRX, "
            "JustLend V1, USDD, SUNSwap V2/V3/V4, stUSDT, SUN.io and others) with category, 1d/7d growth and share; protocol "
            "concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, with "
            "stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _TRON_NO_PARAMS,
        "output_example": _TRON_TVL_EXAMPLE,
        "tags": ["tron", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/tron-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Tron stablecoin flows and yields: live Tron stablecoin supply breakdown (USDT, "
            "USDD, TUSD, USDJ, USD1, USDC and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDT/USDC "
            "dominance; top Tron DeFi yield pools (JustLend, stUSDT, TR Energy and others, "
            "TVL >= $1M) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _TRON_NO_PARAMS,
        "output_example": _TRON_YS_EXAMPLE,
        "tags": ["tron", "stablecoins", "yields", "flows"],
    },
    "/v1/tron-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Tron ecosystem call: structured agent brief combining the Tron capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDT/USDC dominance, and top Tron yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _TRON_NO_PARAMS,
        "output_example": _TRON_BR_EXAMPLE,
        "tags": ["tron", "ecosystem", "brief", "agent"],
    },
}

# --- Milestone #55: Injective Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows) to stay well
# under PayAI's 5KB output.example limit; live responses return the full lists.
_INJECTIVE_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_INJECTIVE_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T13:07:50+00:00',
 'chain': 'Injective',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'injective_chain': {'injective_tvl_usd': 12534353.81,
                     'global_tvl_rank': 60,
                     'chains_ranked': 426,
                     'all_chains_tvl_usd': 60568321749.44,
                     'share_of_all_defi_tvl_pct': 0.021,
                     'chains_ranked_above': [{'chain': 'Etherlink', 'tvl_usd': 12857607.64},
                                             {'chain': 'Strato Chain', 'tvl_usd': 12815376.22}],
                     'chains_ranked_below': [{'chain': 'Celo', 'tvl_usd': 11089871.31},
                                             {'chain': 'Immutable zkEVM', 'tvl_usd': 10709154.67}],
                     'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33179283190.86},
                                     {'rank': 2, 'chain': 'Base', 'tvl_usd': 4147166833.84},
                                     {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108492189.18},
                                     {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3993674152.48},
                                     {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3675794692.24}],
                     'chains_with_positive_tvl': 273,
                     'rank_note': None},
 'injective_defi': {'injective_defi_protocols_count': 24,
                    'injective_protocols_listed_by_defillama': 38,
                    'data_note': None,
                    'sum_injective_defi_protocol_tvl_usd': 16834974.28,
                    'top_protocols': [{'rank': 1,
                                       'protocol': 'Hydro LST',
                                       'slug': 'hydro-lst',
                                       'category': 'Liquid Staking',
                                       'parent_protocol': 'parent#hydro-protocol',
                                       'injective_tvl_usd': 5889540.35,
                                       'share_of_injective_defi_pct': 34.98,
                                       'tvl_change_1d_pct': 7.01,
                                       'tvl_change_7d_pct': 8.69,
                                       'overlaps_underlying': False},
                                      {'rank': 2,
                                       'protocol': 'Hydro Lending',
                                       'slug': 'hydro-lending',
                                       'category': 'Lending',
                                       'parent_protocol': 'parent#hydro-protocol',
                                       'injective_tvl_usd': 3198020.12,
                                       'share_of_injective_defi_pct': 19.0,
                                       'tvl_change_1d_pct': 7.61,
                                       'tvl_change_7d_pct': 7.46,
                                       'overlaps_underlying': False},
                                      {'rank': 3,
                                       'protocol': 'Injective Perps',
                                       'slug': 'injective-perps',
                                       'category': 'Derivatives',
                                       'parent_protocol': 'parent#injective-orderbook',
                                       'injective_tvl_usd': 3063797.05,
                                       'share_of_injective_defi_pct': 18.2,
                                       'tvl_change_1d_pct': 3.53,
                                       'tvl_change_7d_pct': 4.58,
                                       'overlaps_underlying': False},
                                      {'rank': 4,
                                       'protocol': 'Neptune Finance',
                                       'slug': 'neptune-finance',
                                       'category': 'Lending',
                                       'parent_protocol': None,
                                       'injective_tvl_usd': 1995180.69,
                                       'share_of_injective_defi_pct': 11.85,
                                       'tvl_change_1d_pct': 5.8,
                                       'tvl_change_7d_pct': 5.88,
                                       'overlaps_underlying': False},
                                      {'rank': 5,
                                       'protocol': 'TruStake',
                                       'slug': 'trustake',
                                       'category': 'Liquid Staking',
                                       'parent_protocol': 'parent#trufin-protocol',
                                       'injective_tvl_usd': 796902.85,
                                       'share_of_injective_defi_pct': 4.73,
                                       'tvl_change_1d_pct': -43.26,
                                       'tvl_change_7d_pct': -43.07,
                                       'overlaps_underlying': False}],
                    'concentration': {'hhi': 2096.9,
                                      'hhi_label': 'moderate',
                                      'top3_share_pct': 72.18,
                                      'leader': 'Hydro LST',
                                      'leader_share_pct': 34.98,
                                      'basis': 'share of summed Injective TVL across DeFi protocols (excludes '
                                               'CEX/Bridge categories)'},
                    'tvl_weighted_change_1d_pct': 3.59,
                    'tvl_weighted_change_7d_pct': 4.47,
                    'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                   'momentum proxy.',
                    'category_breakdown': [{'category': 'Liquid Staking',
                                            'injective_tvl_usd': 6841651.17,
                                            'share_pct': 40.64},
                                           {'category': 'Lending', 'injective_tvl_usd': 5245804.0, 'share_pct': 31.16},
                                           {'category': 'Derivatives',
                                            'injective_tvl_usd': 3063812.75,
                                            'share_pct': 18.2},
                                           {'category': 'Dexs', 'injective_tvl_usd': 788402.86, 'share_pct': 4.68},
                                           {'category': 'Yield', 'injective_tvl_usd': 414680.4, 'share_pct': 2.46}],
                    'non_defi_context': [{'protocol': 'KuCoin', 'category': 'CEX', 'injective_tvl_usd': 3833602.79},
                                         {'protocol': 'Gate', 'category': 'CEX', 'injective_tvl_usd': 2817845.61},
                                         {'protocol': 'Bitstamp', 'category': 'CEX', 'injective_tvl_usd': 965037.58}]},
 'summary': 'Injective chain TVL is $12.5M, rank #60 of 426 chains (0.021% of all-chain DeFi TVL). Top Injective DeFi '
            'protocols: Hydro LST $5.9M, Hydro Lending $3.2M, Injective Perps $3.1M. Top-3 share 72.18%, HHI 2096.9 '
            '(moderate); TVL-weighted protocol change +3.59% 1d / +4.47% 7d.',
 'example_note': 'Discovery example trimmed: top 5 protocols, top 5 categories. Live responses include full lists.'}

_INJECTIVE_YS_EXAMPLE: dict = {'as_of': '2026-12-24T13:07:51+00:00',
 'chain': 'Injective',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'injective_stablecoins': {'total_injective_stablecoin_supply_usd': 71206525.91,
                           'total_change_1d_pct': 0.31,
                           'total_change_7d_pct': 3.18,
                           'total_change_30d_pct': -11.0,
                           'net_flow_1d_usd': 216553.59,
                           'net_flow_7d_usd': 2192410.08,
                           'net_flow_30d_usd': -8796857.27,
                           'usd_pegged_supply_usd': 71206525.91,
                           'stablecoins_tracked': 3,
                           'usde_dominance_pct': 0.0,
                           'usdc_dominance_pct': 94.9,
                           'usdt_dominance_pct': 5.1,
                           'dai_dominance_pct': 0.0,
                           'ausd_dominance_pct': 0.0,
                           'bnusd_dominance_pct': 0.0,
                           'dominance_note': 'Shares of total Injective stablecoin supply (USD value, incl. any '
                                             'non-USD pegs). USDC includes USDC.e (bridged) if listed separately; USDT '
                                             'includes USDT0 if listed separately.',
                           'injective_stablecoins_listed_by_defillama': 3,
                           'featured': {'USDT': {'symbol': 'USDT',
                                                 'name': 'Tether',
                                                 'peg_type': 'peggedUSD',
                                                 'price_usd': 0.99898,
                                                 'supply_usd': 3631548.09,
                                                 'share_pct': 5.1,
                                                 'change_1d_pct': 0.0,
                                                 'change_7d_pct': -0.78,
                                                 'change_30d_pct': -6.06},
                                        'USDC': {'symbol': 'USDC',
                                                 'name': 'USD Coin',
                                                 'peg_type': 'peggedUSD',
                                                 'price_usd': 0.9997691759999998,
                                                 'supply_usd': 67574874.78,
                                                 'share_pct': 94.9,
                                                 'change_1d_pct': 0.32,
                                                 'change_7d_pct': 3.4,
                                                 'change_30d_pct': -11.25},
                                        'BNUSD': {'symbol': 'BNUSD',
                                                  'name': 'Balanced Dollars',
                                                  'peg_type': 'peggedUSD',
                                                  'price_usd': None,
                                                  'supply_usd': 103.04,
                                                  'share_pct': 0.0,
                                                  'change_1d_pct': 0.0,
                                                  'change_7d_pct': 0.0,
                                                  'change_30d_pct': 0.0}},
                           'unpriced_stablecoins': [],
                           'top_stablecoins': [{'symbol': 'USDC',
                                                'name': 'USD Coin',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.9997691759999998,
                                                'supply_usd': 67574874.78,
                                                'share_pct': 94.9,
                                                'change_1d_pct': 0.32,
                                                'change_7d_pct': 3.4,
                                                'change_30d_pct': -11.25},
                                               {'symbol': 'USDT',
                                                'name': 'Tether',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': 0.99898,
                                                'supply_usd': 3631548.09,
                                                'share_pct': 5.1,
                                                'change_1d_pct': 0.0,
                                                'change_7d_pct': -0.78,
                                                'change_30d_pct': -6.06},
                                               {'symbol': 'BNUSD',
                                                'name': 'Balanced Dollars',
                                                'peg_type': 'peggedUSD',
                                                'price_usd': None,
                                                'supply_usd': 103.04,
                                                'share_pct': 0.0,
                                                'change_1d_pct': 0.0,
                                                'change_7d_pct': 0.0,
                                                'change_30d_pct': 0.0}],
                           'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'injective_yields': {'min_pool_tvl_usd': 1000000.0,
                      'injective_pools_total': 0,
                      'injective_pools_above_min_tvl': 0,
                      'injective_pools_below_min_tvl': 0,
                      'data_note': "DefiLlama yields currently lists no Injective pools (chain 'Injective' is absent "
                                   'from /pools, which covers 102 chains), so pool rankings and the TVL-weighted '
                                   'stablecoin APY are empty.',
                      'below_min_tvl_note': None,
                      'largest_injective_pools_any_tvl': [],
                      'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= '
                                      '$1M; largest_injective_pools_any_tvl lists the biggest Injective pools '
                                      'regardless of size.',
                      'top_pools_by_tvl': [],
                      'top_stablecoin_pools_by_apy': [],
                      'tvl_weighted_stablecoin_apy_pct': None,
                      'best_stablecoin_pool': None,
                      'projects': []},
 'summary': 'Injective stablecoin supply $71.2M (+0.31% 1d, +3.18% 7d, -11.00% 30d; 7d net flow $2.2M); USDC dominance '
            '94.9%, USDT dominance 5.1%, AUSD dominance 0.0%, BNUSD dominance 0.0%. Featured: USDT $3.6M, USDC $67.6M, '
            "BNUSD $103.04. DefiLlama yields currently lists no Injective pools (chain 'Injective' is absent from "
            '/pools, which covers 102 chains), so pool rankings and the TVL-weighted stablecoin APY are empty.',
 'example_note': 'Discovery example trimmed: featured stables limited to top entries. Live responses include full '
                 'lists.'}

_INJECTIVE_BR_EXAMPLE: dict = {'as_of': '2026-12-24T13:07:51+00:00',
 'chain': 'Injective',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'inflows',
                   'stablecoin_supply_usd': 71206525.91,
                   'stablecoin_change_1d_pct': 0.31,
                   'stablecoin_change_7d_pct': 3.18,
                   'stablecoin_change_30d_pct': -11.0,
                   'net_flow_7d_usd': 2192410.08,
                   'protocol_tvl_weighted_change_7d_pct': 4.47,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'injective_chain': {'injective_tvl_usd': 12534353.81,
                     'global_tvl_rank': 60,
                     'chains_ranked': 426,
                     'all_chains_tvl_usd': 60568321749.44,
                     'share_of_all_defi_tvl_pct': 0.021,
                     'chains_ranked_above': [{'chain': 'Etherlink', 'tvl_usd': 12857607.64},
                                             {'chain': 'Strato Chain', 'tvl_usd': 12815376.22}],
                     'chains_ranked_below': [{'chain': 'Celo', 'tvl_usd': 11089871.31},
                                             {'chain': 'Immutable zkEVM', 'tvl_usd': 10709154.67}],
                     'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33179283190.86},
                                     {'rank': 2, 'chain': 'Base', 'tvl_usd': 4147166833.84},
                                     {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4108492189.18},
                                     {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3993674152.48},
                                     {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3675794692.24}],
                     'chains_with_positive_tvl': 273,
                     'rank_note': None},
 'top_protocols': {'leader': 'Hydro LST',
                   'leader_share_pct': 34.98,
                   'top3_share_pct': 72.18,
                   'hhi': 2096.9,
                   'hhi_label': 'moderate',
                   'top5': [{'protocol': 'Hydro LST',
                             'category': 'Liquid Staking',
                             'injective_tvl_usd': 5889540.35,
                             'share_of_injective_defi_pct': 34.98,
                             'tvl_change_1d_pct': 7.01,
                             'tvl_change_7d_pct': 8.69},
                            {'protocol': 'Hydro Lending',
                             'category': 'Lending',
                             'injective_tvl_usd': 3198020.12,
                             'share_of_injective_defi_pct': 19.0,
                             'tvl_change_1d_pct': 7.61,
                             'tvl_change_7d_pct': 7.46},
                            {'protocol': 'Injective Perps',
                             'category': 'Derivatives',
                             'injective_tvl_usd': 3063797.05,
                             'share_of_injective_defi_pct': 18.2,
                             'tvl_change_1d_pct': 3.53,
                             'tvl_change_7d_pct': 4.58}]},
 'stablecoins': {'total_injective_stablecoin_supply_usd': 71206525.91,
                 'total_change_1d_pct': 0.31,
                 'total_change_7d_pct': 3.18,
                 'total_change_30d_pct': -11.0,
                 'net_flow_7d_usd': 2192410.08,
                 'usdc_dominance_pct': 94.9,
                 'usdt_dominance_pct': 5.1,
                 'ausd_dominance_pct': 0.0,
                 'bnusd_dominance_pct': 0.0,
                 'featured': {'USDT': 3631548.09, 'USDC': 67574874.78, 'BNUSD': 103.04},
                 'unpriced_stablecoins': []},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [],
                'largest_injective_pools_any_tvl': []},
 'agent_brief': 'Injective holds $12.5M TVL, #60 among 426 chains (0.021% of all DeFi TVL). Injective stablecoin '
                'supply is $71.2M (+0.31% 1d, +3.18% 7d), signalling inflows; USDC dominance 94.9%, USDT dominance '
                '5.1%, AUSD dominance 0.0%, BNUSD dominance 0.0%. Hydro LST leads Injective DeFi with 34.98% share '
                '(top-3 72.18%, HHI 2096.9, moderate). DefiLlama yields currently lists no Injective pools (chain '
                "'Injective' is absent from /pools, which covers 102 chains), so pool rankings and the TVL-weighted "
                'stablecoin APY are empty. Informational only; not financial advice.',
 'example_note': 'Discovery example trimmed: top 3 protocols per list. Live responses include full lists.'}

INJECTIVE_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/injective-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Injective ecosystem size and structure: live Injective chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Injective DeFi protocols by Injective TVL (Hydro LST, "
            "Hydro Lending, Injective Perps, Neptune Finance, TruStake, Black Panther, Dojoswap AMM and others) with "
            "category, 1d/7d growth and share; protocol concentration (HHI + top-3 share) and category breakdown. "
            "sources_ok / upstream_errors report upstream status, with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _INJECTIVE_NO_PARAMS,
        "output_example": _INJECTIVE_TVL_EXAMPLE,
        "tags": ["injective", "inj", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/injective-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Injective stablecoin flows and yields: live Injective stablecoin supply breakdown (USDC, "
            "USDT, BNUSD, AUSD and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and dominance; top "
            "Injective DeFi yield pools (TVL >= $1M plus the largest Injective pools of any size) by TVL and top "
            "stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups (DefiLlama yields currently "
            "lists no Injective pools, reported with a data_note). No query parameters required"
        ),
        "input": {},
        "schema": _INJECTIVE_NO_PARAMS,
        "output_example": _INJECTIVE_YS_EXAMPLE,
        "tags": ["injective", "inj", "stablecoins", "yields", "apy", "usdc"],
    },
    "/v1/injective-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need an Injective ecosystem call: structured agent brief combining the Injective capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and top Injective yield pools, with a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _INJECTIVE_NO_PARAMS,
        "output_example": _INJECTIVE_BR_EXAMPLE,
        "tags": ["injective", "inj", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **TRON_PRODUCTS, **INJECTIVE_PRODUCTS}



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


@app.get("/v1/treasury-yield-curve")
async def v1_treasury_yield_curve() -> JSONResponse:
    return await _guard(treasury_yield_curve())


@app.get("/v1/crypto-spot-breadth")
async def v1_crypto_spot_breadth() -> JSONResponse:
    return await _guard(crypto_spot_breadth())


@app.get("/v1/macro-regime-snapshot")
async def v1_macro_regime_snapshot() -> JSONResponse:
    return await _guard(macro_regime_snapshot())


async def _run_tron(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/tron-tvl-protocols")
async def v1_tron_tvl_protocols() -> JSONResponse:
    return await _run_tron(tron_tvl_protocols())


@app.get("/v1/tron-yields-stablecoins")
async def v1_tron_yields_stablecoins() -> JSONResponse:
    return await _run_tron(tron_yields_stablecoins())


@app.get("/v1/tron-ecosystem-brief")
async def v1_tron_ecosystem_brief() -> JSONResponse:
    return await _run_tron(tron_ecosystem_brief())


async def _run_injective(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/injective-tvl-protocols")
async def v1_injective_tvl_protocols() -> JSONResponse:
    return await _run_injective(injective_tvl_protocols())


@app.get("/v1/injective-yields-stablecoins")
async def v1_injective_yields_stablecoins() -> JSONResponse:
    return await _run_injective(injective_yields_stablecoins())


@app.get("/v1/injective-ecosystem-brief")
async def v1_injective_ecosystem_brief() -> JSONResponse:
    return await _run_injective(injective_ecosystem_brief())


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
        "tron_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in TRON_PRODUCTS.items()},
        "injective_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in INJECTIVE_PRODUCTS.items()},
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
            "GET /v1/treasury-yield-curve": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/crypto-spot-breadth": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/macro-regime-snapshot": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Tron Ecosystem Intel]" for path, p in TRON_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Injective Ecosystem Intel]" for path, p in INJECTIVE_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
