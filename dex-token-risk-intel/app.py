"""DEX Token Liquidity & Rug-Risk Scanner — x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from scanner import pair_due_diligence, token_security, trending_boosts
from scrolleco import scroll_ecosystem_brief, scroll_tvl_protocols, scroll_yields_stablecoins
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
DEFAULT_PUBLIC_BASE_URL = "https://dex-token-risk-intel.onrender.com"
PORT = int(os.getenv("PORT", "8411"))

SERVICE_NAME = "DEX Token Liquidity & Rug-Risk Scanner"
SERVICE_DESCRIPTION = (
    "x402-paid DEX token liquidity and rug-risk intelligence for agents, from DexScreener and GoPlus Security public "
    "APIs: token contract security flags (honeypot, buy/sell tax, mintable, proxy, hidden owner, blacklist, pausable, "
    "holder and LP concentration) with a 0-100 risk score; DexScreener trending boosted tokens enriched with live "
    "liquidity, volume, price change and buy/sell stats; and combined pair due-diligence reports with liquidity depth, "
    "pair age, DEX venues, FDV and a composite rug-risk verdict. Chains: Base, Ethereum, BSC, Arbitrum, Polygon, "
    "Optimism, Avalanche, Solana and more. Pay per call in USDC on Base."
)

_CHAIN_DESC = ("Chain: base, ethereum, bsc, arbitrum, polygon, optimism, avalanche, solana (names, aliases or EVM "
               "chain IDs like 8453); other DexScreener chain IDs accepted with DexScreener-only data")
_SEC_SCHEMA = {
    "chain": {"type": "string", "default": "base", "description": _CHAIN_DESC},
    "address": {"type": "string", "default": "0x4200000000000000000000000000000000000006",
                "description": "Token contract address (a pair address is resolved to its base token). Default: Base WETH"},
}
_TREND_SCHEMA = {
    "chain": {"type": "string", "description": "Optional chain filter, e.g. solana or base. Default: all chains"},
    "limit": {"type": "integer", "default": 15, "minimum": 1, "maximum": 30, "description": "Max tokens to return"},
}
_DD_SCHEMA = {
    "chain": {"type": "string", "default": "base", "description": _CHAIN_DESC},
    "address": {"type": "string", "default": "0x940181a94a35a4569e4529a3cdfb74e38fd98631",
                "description": "Token contract address (a pair address is resolved to its base token). Default: Base AERO"},
}

_SEC_EXAMPLE = {
    "chain": "base", "address": "0x4200000000000000000000000000000000000006",
    "token": {"name": "Wrapped Ether", "symbol": "WETH"},
    "goplus": {"available": True, "note": None},
    "risk_score": 10, "risk_level": "low",
    "summary": "WETH: risk score 10/100 (low); largest unlocked holder owns 33.11% (>= 20%).",
    "flags": [{"flag": "top_holder_concentrated", "severity": "medium", "points": 10, "detail": "largest unlocked holder owns 33.11% (>= 20%)"}],
    "positives": ["contract source verified"],
    "security": {"is_honeypot": False, "buy_tax_pct": None, "sell_tax_pct": None, "is_open_source": True, "is_proxy": False,
                 "is_mintable": False, "ownership_renounced": True, "hidden_owner": False, "transfer_pausable": False},
    "holders": {"holder_count": 5407373, "top1_unlocked_holder_pct": 33.11, "top10_unlocked_holders_pct": 60.2},
    "market": {"pairs_found": 30, "total_liquidity_usd": 92790022.44},
}
_TREND_EXAMPLE = {
    "chain_filter": None, "limit": 15, "count": 15,
    "boosted_tokens_by_chain": {"solana": 23, "ink": 1, "robinhood": 1},
    "tokens": [{"chain": "solana", "token_address": "8LLRMDqzLQ2QSJRLfhND349W5D6TWhsLgtvkZEhUpump", "symbol": "ICEFROG",
                "top_boost_rank": 2, "in_latest_boosts": False, "boost_total_amount": 100, "price_usd": 0.00012,
                "top_pair_liquidity_usd": 4824.73, "volume_24h_usd_sum_returned_pairs": 139191.69,
                "price_change_pct": {"h1": -12.1, "h24": -67.24}, "txns_24h": {"buys": 900, "sells": 700},
                "pair_age_days": 0.4, "dex": "pumpswap",
                "quick_warnings": ["thin liquidity (< $10k)", "pair younger than 1 day", "price down > 50% in 24h"]}],
}
_DD_EXAMPLE = {
    "chain": "base", "address": "0x940181a94a35a4569e4529a3cdfb74e38fd98631",
    "token_address": "0x940181a94a35a4569e4529a3cdfb74e38fd98631", "token": {"name": "Aerodrome", "symbol": "AERO"},
    "verdict": {"composite_risk_score": 33, "risk_level": "moderate",
                "verdict": "MODERATE RISK: some caution flags; verify liquidity locks and holders before trading.",
                "contract_risk_score": 45, "liquidity_risk_score": 15,
                "key_reasons": ["largest unlocked holder owns 90.23% (>= 50%)", "owner can mint new tokens"]},
    "liquidity": {"pairs_found": 30, "total_liquidity_usd": 5549546.19, "volume_24h_usd": 1307475.73,
                  "txns_24h": {"buys": 7342, "sells": 7685, "buy_sell_ratio": 0.955}, "oldest_pair_age_days": 1213.88,
                  "fdv_to_liquidity": 137.24, "venues_by_liquidity_usd": {"aerodrome": 3983019.37, "uniswap": 1223956.15},
                  "top_pairs": [{"pair_address": "0x6cDcb1C4A4D1C3C6d054b27AC5B77e89eAFb971d", "dex": "aerodrome",
                                 "liquidity_usd": 2382706.99, "pair_age_days": 1213.88}]},
    "contract_security": {"goplus_available": True, "risk_score": 45, "risk_level": "moderate",
                          "flags": [{"flag": "mintable", "severity": "high", "points": 15, "detail": "owner can mint new tokens"}]},
}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/token-security": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need a token rug-risk / honeypot check: GoPlus Security contract flags (honeypot, cannot sell "
            "all, buy/sell/transfer tax, open source, proxy, mintable, owner and renounced status, hidden owner, "
            "balance-changing owner, pausable, blacklist, modifiable tax), holder concentration, LP lock share, plus a "
            "computed 0-100 risk score, risk level and plain-English summary, with DexScreener liquidity context. "
            "Optional query: chain (default base), address (default Base WETH 0x4200...0006)"
        ),
        "input": {"chain": "base", "address": "0x4200000000000000000000000000000000000006"},
        "schema": {"properties": _SEC_SCHEMA},
        "output_example": _SEC_EXAMPLE,
        "tags": ["crypto", "dex", "token-security", "rug-risk", "honeypot", "goplus"],
    },
    "/v1/trending-boosts": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need currently trending DEX tokens: DexScreener top and latest boosted tokens merged and "
            "ranked, enriched with live price, top-pair and total liquidity, 24h volume, price change, 24h buys/sells, "
            "FDV, market cap, pair age, DEX venue and quick risk warnings (thin liquidity, very new pair, crash). "
            "Optional query: chain (filter), limit (default 15, max 30)"
        ),
        "input": {"limit": 15},
        "schema": {"properties": _TREND_SCHEMA},
        "output_example": _TREND_EXAMPLE,
        "tags": ["crypto", "dex", "trending", "boosts", "dexscreener", "liquidity"],
    },
    "/v1/pair-due-diligence": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a full token due-diligence report before trading: DexScreener liquidity across the top "
            "pairs (TVL, 24h volume, buys/sells, FDV, market cap, pair age, DEX venues, FDV/liquidity) plus GoPlus token "
            "security flags, combined into contract and liquidity risk scores and a composite rug-risk verdict with key "
            "reasons. Optional query: chain (default base), address (default Base AERO 0x9401...8631)"
        ),
        "input": {"chain": "base", "address": "0x940181a94a35a4569e4529a3cdfb74e38fd98631"},
        "schema": {"properties": _DD_SCHEMA},
        "output_example": _DD_EXAMPLE,
        "tags": ["crypto", "dex", "due-diligence", "liquidity", "rug-risk", "dexscreener", "goplus"],
    },
}


# --- Milestone #40: Scroll Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped, featured stablecoins as supply USD) so each Bazaar
# extension stays under PayAI's discovery size limit; the live paid responses are unchanged and return full lists.
_SCROLL_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_SCROLL_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T09:41:22+00:00',
 'chain': 'Scroll',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'scroll_chain': {'scroll_tvl_usd': 3749969.21,
                  'global_tvl_rank': 87,
                  'chains_ranked': 426,
                  'all_chains_tvl_usd': 60276006613.93,
                  'share_of_all_defi_tvl_pct': 0.006,
                  'chains_ranked_above': [{'chain': 'KUB', 'tvl_usd': 3842360.99},
                                          {'chain': 'Mayachain', 'tvl_usd': 3814634.58}],
                  'chains_ranked_below': [{'chain': 'BOB', 'tvl_usd': 3532593.86},
                                          {'chain': 'Conflux', 'tvl_usd': 3415460.03}],
                  'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33024809196.02},
                                  {'rank': 2, 'chain': 'Base', 'tvl_usd': 4101416114.11},
                                  {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4082950261.55},
                                  {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3983138030.31},
                                  {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3657517097.63}]},
 'scroll_defi': {'scroll_defi_protocols_count': 106,
                 'sum_scroll_defi_protocol_tvl_usd': 4092787.35,
                 'top_protocols': [{'rank': 1,
                                    'protocol': 'Aave V3',
                                    'slug': 'aave-v3',
                                    'category': 'Lending',
                                    'parent_protocol': 'parent#aave',
                                    'scroll_tvl_usd': 971436.92,
                                    'share_of_scroll_defi_pct': 23.74,
                                    'tvl_change_1d_pct': 1.44,
                                    'tvl_change_7d_pct': 6.63,
                                    'overlaps_underlying': False},
                                   {'rank': 2,
                                    'protocol': 'Ambient',
                                    'slug': 'ambient',
                                    'category': 'Dexs',
                                    'parent_protocol': None,
                                    'scroll_tvl_usd': 837740.17,
                                    'share_of_scroll_defi_pct': 20.47,
                                    'tvl_change_1d_pct': 0.73,
                                    'tvl_change_7d_pct': 3.98,
                                    'overlaps_underlying': False},
                                   {'rank': 3,
                                    'protocol': 'SyncSwap',
                                    'slug': 'syncswap',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#syncswap-protocol',
                                    'scroll_tvl_usd': 560016.63,
                                    'share_of_scroll_defi_pct': 13.68,
                                    'tvl_change_1d_pct': 0.94,
                                    'tvl_change_7d_pct': 4.91,
                                    'overlaps_underlying': False},
                                   {'rank': 4,
                                    'protocol': 'Tranchess Yield',
                                    'slug': 'tranchess-yield',
                                    'category': 'Yield',
                                    'parent_protocol': 'parent#tranchess',
                                    'scroll_tvl_usd': 235790.28,
                                    'share_of_scroll_defi_pct': 5.76,
                                    'tvl_change_1d_pct': 1.64,
                                    'tvl_change_7d_pct': 5.93,
                                    'overlaps_underlying': False},
                                   {'rank': 5,
                                    'protocol': 'USX.Capital',
                                    'slug': 'usx.capital',
                                    'category': 'Stablecoin Wrapper',
                                    'parent_protocol': None,
                                    'scroll_tvl_usd': 164708.8,
                                    'share_of_scroll_defi_pct': 4.02,
                                    'tvl_change_1d_pct': 0.01,
                                    'tvl_change_7d_pct': 0.01,
                                    'overlaps_underlying': False},
                                   {'rank': 6,
                                    'protocol': 'iZiSwap',
                                    'slug': 'iziswap',
                                    'category': 'Dexs',
                                    'parent_protocol': 'parent#izumi-finance',
                                    'scroll_tvl_usd': 154516.19,
                                    'share_of_scroll_defi_pct': 3.78,
                                    'tvl_change_1d_pct': 0.92,
                                    'tvl_change_7d_pct': 5.36,
                                    'overlaps_underlying': False},
                                   {'rank': 7,
                                    'protocol': 'Vessel Finance',
                                    'slug': 'vessel-finance',
                                    'category': 'Dexs',
                                    'parent_protocol': None,
                                    'scroll_tvl_usd': 147824.68,
                                    'share_of_scroll_defi_pct': 3.61,
                                    'tvl_change_1d_pct': 0.74,
                                    'tvl_change_7d_pct': 4.62,
                                    'overlaps_underlying': False},
                                   {'rank': 8,
                                    'protocol': 'Cog',
                                    'slug': 'cog',
                                    'category': 'Lending',
                                    'parent_protocol': None,
                                    'scroll_tvl_usd': 134587.65,
                                    'share_of_scroll_defi_pct': 3.29,
                                    'tvl_change_1d_pct': 0.5,
                                    'tvl_change_7d_pct': 6.36,
                                    'overlaps_underlying': False}],
                 'concentration': {'hhi': 1278.9,
                                   'hhi_label': 'unconcentrated',
                                   'top3_share_pct': 57.89,
                                   'leader': 'Aave V3',
                                   'leader_share_pct': 23.74,
                                   'basis': 'share of summed Scroll TVL across DeFi protocols (excludes CEX/Bridge '
                                            'categories)'},
                 'tvl_weighted_change_1d_pct': 0.86,
                 'tvl_weighted_change_7d_pct': 4.96,
                 'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                                'momentum proxy.',
                 'category_breakdown': [{'category': 'Dexs', 'scroll_tvl_usd': 2135857.15, 'share_pct': 52.19},
                                        {'category': 'Lending', 'scroll_tvl_usd': 1205584.35, 'share_pct': 29.46},
                                        {'category': 'Yield', 'scroll_tvl_usd': 235790.28, 'share_pct': 5.76},
                                        {'category': 'Stablecoin Wrapper',
                                         'scroll_tvl_usd': 164708.8,
                                         'share_pct': 4.02},
                                        {'category': 'Derivatives', 'scroll_tvl_usd': 85149.17, 'share_pct': 2.08},
                                        {'category': 'Cross Chain Bridge',
                                         'scroll_tvl_usd': 77174.13,
                                         'share_pct': 1.89}],
                 'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'scroll_tvl_usd': 5303850.05},
                                      {'protocol': 'Gate', 'category': 'CEX', 'scroll_tvl_usd': 375242.55},
                                      {'protocol': 'OKX', 'category': 'CEX', 'scroll_tvl_usd': 306733.63}]},
 'summary': 'Scroll chain TVL is $3.7M, rank #87 of 426 chains (0.006% of all-chain DeFi TVL). Top Scroll DeFi '
            'protocols: Aave V3 $971.4k, Ambient $837.7k, SyncSwap $560.0k. Top-3 share 57.89%, HHI 1278.9 '
            '(unconcentrated); TVL-weighted protocol change +0.86% 1d / +4.96% 7d.'}

_SCROLL_YS_EXAMPLE: dict = {'as_of': '2026-12-24T09:41:22+00:00',
 'chain': 'Scroll',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'scroll_stablecoins': {'total_scroll_stablecoin_supply_usd': 6400601.98,
                        'total_change_1d_pct': -0.02,
                        'total_change_7d_pct': -2.52,
                        'total_change_30d_pct': -16.59,
                        'net_flow_1d_usd': -1478.2,
                        'net_flow_7d_usd': -165501.3,
                        'net_flow_30d_usd': -1272938.94,
                        'usd_pegged_supply_usd': 6400601.98,
                        'stablecoins_tracked': 11,
                        'usdq_dominance_pct': 1.85,
                        'usdc_dominance_pct': 43.83,
                        'usdt_dominance_pct': 53.45,
                        'dominance_note': 'Shares of total Scroll stablecoin supply (USD value, incl. non-USD pegs). '
                                          'USDC includes USDC.e (bridged) if listed separately; USDT includes USDT0 if '
                                          'listed separately. USDQ is Quantoz USDQ.',
                        'featured': {'USDC': 2805691.17,
                                     'USDT': 3420938.94,
                                     'USDQ': 118458.22,
                                     'DAI': 52704.14,
                                     'USDE': 1953.34,
                                     'LUSD': 685.0,
                                     'FRXUSD': 104.93},
                        'top_stablecoins': [{'symbol': 'USDT',
                                             'name': 'Tether',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9989,
                                             'supply_usd': 3420938.94,
                                             'share_pct': 53.45,
                                             'change_1d_pct': -0.0,
                                             'change_7d_pct': -3.15,
                                             'change_30d_pct': -15.96},
                                            {'symbol': 'USDC',
                                             'name': 'USD Coin',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9998589024,
                                             'supply_usd': 2805691.17,
                                             'share_pct': 43.83,
                                             'change_1d_pct': -0.05,
                                             'change_7d_pct': -1.9,
                                             'change_30d_pct': -18.11},
                                            {'symbol': 'USDQ',
                                             'name': 'Quill USD',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': None,
                                             'supply_usd': 118458.22,
                                             'share_pct': 1.85,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': 0.05},
                                            {'symbol': 'DAI',
                                             'name': 'Dai',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 1.0001908150309193,
                                             'supply_usd': 52704.14,
                                             'share_pct': 0.82,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': -5.22},
                                            {'symbol': 'USDe',
                                             'name': 'Ethena USDe',
                                             'peg_type': 'peggedUSD',
                                             'price_usd': 0.9997789919999999,
                                             'supply_usd': 1953.34,
                                             'share_pct': 0.03,
                                             'change_1d_pct': 0.0,
                                             'change_7d_pct': 0.0,
                                             'change_30d_pct': 0.0}],
                        'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'scroll_yields': {'min_pool_tvl_usd': 1000000.0,
                   'scroll_pools_total': 5,
                   'scroll_pools_above_min_tvl': 0,
                   'scroll_pools_below_min_tvl': 5,
                   'largest_scroll_pools_any_tvl': [{'project': 'ether.fi-stake',
                                                     'symbol': 'WEETH',
                                                     'pool_meta': None,
                                                     'pool_id': '6cec9ad9-01c5-44dd-a081-1ab4e417590c',
                                                     'tvl_usd': 216899.0,
                                                     'apy_pct': 2.853,
                                                     'apy_base_pct': 2.853,
                                                     'apy_reward_pct': 0.0,
                                                     'apy_mean_30d_pct': 2.678,
                                                     'stablecoin': False,
                                                     'il_risk': 'no'},
                                                    {'project': 'compound-v3',
                                                     'symbol': 'USDC',
                                                     'pool_meta': None,
                                                     'pool_id': '9b255e6c-a36c-4bac-a93a-be70b6be90f5',
                                                     'tvl_usd': 34220.0,
                                                     'apy_pct': 0.0,
                                                     'apy_base_pct': 0.0,
                                                     'apy_reward_pct': 0.0,
                                                     'apy_mean_30d_pct': 0.0,
                                                     'stablecoin': True,
                                                     'il_risk': 'no'},
                                                    {'project': 'symbiosis',
                                                     'symbol': 'USDC',
                                                     'pool_meta': None,
                                                     'pool_id': '1afb2a00-f358-4759-87d7-f07eac2fd39c',
                                                     'tvl_usd': 22107.0,
                                                     'apy_pct': 0.15,
                                                     'apy_base_pct': 0.15,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 0.173,
                                                     'stablecoin': True,
                                                     'il_risk': 'no'},
                                                    {'project': 'symbiosis',
                                                     'symbol': 'WETH',
                                                     'pool_meta': None,
                                                     'pool_id': 'd208e715-bb11-49cb-8ff0-33985050c76a',
                                                     'tvl_usd': 15100.0,
                                                     'apy_pct': 2.272,
                                                     'apy_base_pct': 2.272,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 1.13,
                                                     'stablecoin': False,
                                                     'il_risk': 'no'},
                                                    {'project': 'compound-v3',
                                                     'symbol': 'WETH',
                                                     'pool_meta': 'USDC-pool',
                                                     'pool_id': '15c8e294-d3e3-4006-99d3-fd2ee46a4544',
                                                     'tvl_usd': 12602.0,
                                                     'apy_pct': 0.0,
                                                     'apy_base_pct': None,
                                                     'apy_reward_pct': None,
                                                     'apy_mean_30d_pct': 0.0,
                                                     'stablecoin': False,
                                                     'il_risk': 'no'}],
                   'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= '
                                   '$1M; largest_scroll_pools_any_tvl lists the biggest Scroll pools regardless of '
                                   'size.',
                   'top_pools_by_tvl': [],
                   'top_stablecoin_pools_by_apy': [],
                   'tvl_weighted_stablecoin_apy_pct': None,
                   'best_stablecoin_pool': None,
                   'projects': []},
 'summary': 'Scroll stablecoin supply $6.4M (-0.02% 1d, -2.52% 7d, -16.59% 30d; 7d net flow $-165.5k); USDQ dominance '
            '1.85%, USDC dominance 43.83%, USDT dominance 53.45%. Featured: USDC $2.8M, USDT $3.4M, USDQ $118.5k, DAI '
            '$52.7k, USDE $2.0k, LUSD $685.00, FRXUSD $104.93. 0 Scroll pools with TVL >= $1M; TVL-weighted stablecoin '
            'APY n/a.'}

_SCROLL_BR_EXAMPLE: dict = {'as_of': '2026-12-24T09:41:22+00:00',
 'chain': 'Scroll',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'outflows',
                   'stablecoin_supply_usd': 6400601.98,
                   'stablecoin_change_1d_pct': -0.02,
                   'stablecoin_change_7d_pct': -2.52,
                   'stablecoin_change_30d_pct': -16.59,
                   'net_flow_7d_usd': -165501.3,
                   'protocol_tvl_weighted_change_7d_pct': 4.96,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'scroll_chain': {'scroll_tvl_usd': 3749969.21,
                  'global_tvl_rank': 87,
                  'chains_ranked': 426,
                  'all_chains_tvl_usd': 60276006613.93,
                  'share_of_all_defi_tvl_pct': 0.006,
                  'chains_ranked_above': [{'chain': 'KUB', 'tvl_usd': 3842360.99},
                                          {'chain': 'Mayachain', 'tvl_usd': 3814634.58}],
                  'chains_ranked_below': [{'chain': 'BOB', 'tvl_usd': 3532593.86},
                                          {'chain': 'Conflux', 'tvl_usd': 3415460.03}],
                  'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33024809196.02},
                                  {'rank': 2, 'chain': 'Base', 'tvl_usd': 4101416114.11},
                                  {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4082950261.55},
                                  {'rank': 4, 'chain': 'Tron', 'tvl_usd': 3983138030.31},
                                  {'rank': 5, 'chain': 'BSC', 'tvl_usd': 3657517097.63}]},
 'top_protocols': {'leader': 'Aave V3',
                   'leader_share_pct': 23.74,
                   'top3_share_pct': 57.89,
                   'hhi': 1278.9,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'Aave V3',
                             'category': 'Lending',
                             'scroll_tvl_usd': 971436.92,
                             'share_of_scroll_defi_pct': 23.74,
                             'tvl_change_1d_pct': 1.44,
                             'tvl_change_7d_pct': 6.63},
                            {'protocol': 'Ambient',
                             'category': 'Dexs',
                             'scroll_tvl_usd': 837740.17,
                             'share_of_scroll_defi_pct': 20.47,
                             'tvl_change_1d_pct': 0.73,
                             'tvl_change_7d_pct': 3.98},
                            {'protocol': 'SyncSwap',
                             'category': 'Dexs',
                             'scroll_tvl_usd': 560016.63,
                             'share_of_scroll_defi_pct': 13.68,
                             'tvl_change_1d_pct': 0.94,
                             'tvl_change_7d_pct': 4.91},
                            {'protocol': 'Tranchess Yield',
                             'category': 'Yield',
                             'scroll_tvl_usd': 235790.28,
                             'share_of_scroll_defi_pct': 5.76,
                             'tvl_change_1d_pct': 1.64,
                             'tvl_change_7d_pct': 5.93},
                            {'protocol': 'USX.Capital',
                             'category': 'Stablecoin Wrapper',
                             'scroll_tvl_usd': 164708.8,
                             'share_of_scroll_defi_pct': 4.02,
                             'tvl_change_1d_pct': 0.01,
                             'tvl_change_7d_pct': 0.01}]},
 'stablecoins': {'total_scroll_stablecoin_supply_usd': 6400601.98,
                 'total_change_1d_pct': -0.02,
                 'total_change_7d_pct': -2.52,
                 'total_change_30d_pct': -16.59,
                 'net_flow_7d_usd': -165501.3,
                 'usdq_dominance_pct': 1.85,
                 'usdc_dominance_pct': 43.83,
                 'usdt_dominance_pct': 53.45,
                 'featured': {'USDC': 2805691.17,
                              'USDT': 3420938.94,
                              'USDQ': 118458.22,
                              'DAI': 52704.14,
                              'USDE': 1953.34,
                              'LUSD': 685.0,
                              'FRXUSD': 104.93}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [],
                'largest_scroll_pools_any_tvl': [{'project': 'ether.fi-stake',
                                                  'symbol': 'WEETH',
                                                  'pool_meta': None,
                                                  'pool_id': '6cec9ad9-01c5-44dd-a081-1ab4e417590c',
                                                  'tvl_usd': 216899.0,
                                                  'apy_pct': 2.853,
                                                  'apy_base_pct': 2.853,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 2.678,
                                                  'stablecoin': False,
                                                  'il_risk': 'no'},
                                                 {'project': 'compound-v3',
                                                  'symbol': 'USDC',
                                                  'pool_meta': None,
                                                  'pool_id': '9b255e6c-a36c-4bac-a93a-be70b6be90f5',
                                                  'tvl_usd': 34220.0,
                                                  'apy_pct': 0.0,
                                                  'apy_base_pct': 0.0,
                                                  'apy_reward_pct': 0.0,
                                                  'apy_mean_30d_pct': 0.0,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'symbiosis',
                                                  'symbol': 'USDC',
                                                  'pool_meta': None,
                                                  'pool_id': '1afb2a00-f358-4759-87d7-f07eac2fd39c',
                                                  'tvl_usd': 22107.0,
                                                  'apy_pct': 0.15,
                                                  'apy_base_pct': 0.15,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 0.173,
                                                  'stablecoin': True,
                                                  'il_risk': 'no'},
                                                 {'project': 'symbiosis',
                                                  'symbol': 'WETH',
                                                  'pool_meta': None,
                                                  'pool_id': 'd208e715-bb11-49cb-8ff0-33985050c76a',
                                                  'tvl_usd': 15100.0,
                                                  'apy_pct': 2.272,
                                                  'apy_base_pct': 2.272,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 1.13,
                                                  'stablecoin': False,
                                                  'il_risk': 'no'},
                                                 {'project': 'compound-v3',
                                                  'symbol': 'WETH',
                                                  'pool_meta': 'USDC-pool',
                                                  'pool_id': '15c8e294-d3e3-4006-99d3-fd2ee46a4544',
                                                  'tvl_usd': 12602.0,
                                                  'apy_pct': 0.0,
                                                  'apy_base_pct': None,
                                                  'apy_reward_pct': None,
                                                  'apy_mean_30d_pct': 0.0,
                                                  'stablecoin': False,
                                                  'il_risk': 'no'}]},
 'agent_brief': 'Scroll holds $3.7M TVL, #87 among 426 chains (0.006% of all DeFi TVL). Scroll stablecoin supply is '
                '$6.4M (-0.02% 1d, -2.52% 7d), signalling outflows; USDQ dominance 1.85%, USDC dominance 43.83%, USDT '
                'dominance 53.45%. Aave V3 leads Scroll DeFi with 23.74% share (top-3 57.89%, HHI 1278.9, '
                'unconcentrated). No Scroll stablecoin pools with TVL >= $1M and positive APY are currently listed. '
                'Informational only; not financial advice.'}


SCROLL_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/scroll-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Scroll ecosystem size and structure: live Scroll chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Scroll DeFi protocols by Scroll TVL (Aave V3, Ambient, "
            "SyncSwap, Tranchess Yield, iZiSwap and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, "
            "with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _SCROLL_NO_PARAMS,
        "output_example": _SCROLL_TVL_EXAMPLE,
        "tags": ["scroll", "tvl", "defi", "protocols", "concentration"],
    },
    "/v1/scroll-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Scroll stablecoin flows and yields: live Scroll stablecoin supply breakdown (USDT, "
            "USDC, USDQ, DAI, USDe and others) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT "
            "dominance; top Scroll DeFi yield pools (ether.fi, Compound V3, Symbiosis and others; "
            "TVL >= $1M plus the largest Scroll pools of any size) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _SCROLL_NO_PARAMS,
        "output_example": _SCROLL_YS_EXAMPLE,
        "tags": ["scroll", "stablecoins", "yields", "flows"],
    },
    "/v1/scroll-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Scroll ecosystem call: structured agent brief combining the Scroll capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDC/USDT dominance, and top Scroll yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _SCROLL_NO_PARAMS,
        "output_example": _SCROLL_BR_EXAMPLE,
        "tags": ["scroll", "ecosystem", "brief", "agent"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **SCROLL_PRODUCTS}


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


@app.get("/v1/token-security")
async def v1_token_security(
    chain: str = Query("base", description=_CHAIN_DESC),
    address: str | None = Query(None, description="Token address; default Base WETH 0x4200000000000000000000000000000000000006"),
) -> JSONResponse:
    return await _guard(token_security(chain, address))


@app.get("/v1/trending-boosts")
async def v1_trending_boosts(
    chain: str | None = Query(None, description="Optional chain filter, e.g. solana, base"),
    limit: int = Query(15, ge=1, le=30, description="Max tokens (1-30)"),
) -> JSONResponse:
    return await _guard(trending_boosts(chain, limit))


@app.get("/v1/pair-due-diligence")
async def v1_pair_due_diligence(
    chain: str = Query("base", description=_CHAIN_DESC),
    address: str | None = Query(None, description="Token address; default Base AERO 0x940181a94a35a4569e4529a3cdfb74e38fd98631"),
) -> JSONResponse:
    return await _guard(pair_due_diligence(chain, address))


async def _run_scroll(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/scroll-tvl-protocols")
async def v1_scroll_tvl_protocols() -> JSONResponse:
    return await _run_scroll(scroll_tvl_protocols())


@app.get("/v1/scroll-yields-stablecoins")
async def v1_scroll_yields_stablecoins() -> JSONResponse:
    return await _run_scroll(scroll_yields_stablecoins())


@app.get("/v1/scroll-ecosystem-brief")
async def v1_scroll_ecosystem_brief() -> JSONResponse:
    return await _run_scroll(scroll_ecosystem_brief())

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
        "scroll_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in SCROLL_PRODUCTS.items()},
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
            "GET /v1/token-security?chain=base&address=0x4200000000000000000000000000000000000006": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/trending-boosts?limit=15": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/pair-due-diligence?chain=base&address=0x940181a94a35a4569e4529a3cdfb74e38fd98631": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Scroll Ecosystem Intel]" for path, p in SCROLL_PRODUCTS.items()},
        },
        "discovery": f"{base}/.well-known/x402",
    }
