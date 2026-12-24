"""Ethereum Beacon Staking, LST Pegs & Yield Intel - x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""


from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from staking import eth_staking_brief, lst_pegs_yields, staking_share_flows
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
DEFAULT_PUBLIC_BASE_URL = "https://eth-staking-lst-intel.onrender.com"
PORT = int(os.getenv("PORT", "8421"))

SERVICE_NAME = "Ethereum Beacon Staking, LST Pegs & Yield Intel"
SERVICE_DESCRIPTION = (
    "x402-paid Ethereum staking intelligence for agents, from free public APIs: DefiLlama coins prices for ETH and the LSTs "
    "stETH, wstETH, rETH, cbETH, weETH, mETH and sfrxETH, canonical on-chain redemption rates read via eth_call on free Ethereum "
    "mainnet RPCs (wstETH stEthPerToken, rETH getExchangeRate, cbETH exchangeRate, weETH getRate, mETH mETHToETH, sfrxETH "
    "pricePerShare), DefiLlama yields (staking APYs), DefiLlama protocols (TVL, market share, 7d/30d history), and beacon chain "
    "epoch/finality stats (beaconcha.in with public Beacon API fallback). Returns market ratio vs ETH and secondary-market "
    "discount/premium vs redemption in bps, APYs, protocol TVL and ETH staked with 7d/30d flows, HHI concentration and Lido share "
    "vs the 33.3% threshold, and a structured staking brief. No query parameters required. Pay per call in USDC on Base."
)

DATA_SOURCES = [
    "DefiLlama coins: https://coins.llama.fi/prices/current/... (ETH + LST USD prices)",
    "Ethereum mainnet JSON-RPC eth_call: https://ethereum-rpc.publicnode.com (fallback https://cloudflare-eth.com)",
    "DefiLlama yields: https://yields.llama.fi/pools (LST staking APYs)",
    "DefiLlama protocols: https://api.llama.fi/protocols and https://api.llama.fi/protocol/{slug} (TVL, history)",
    "Beacon chain: https://beaconcha.in/api/v1/epoch/latest (fallback https://ethereum-beacon-api.publicnode.com, https://lodestar-mainnet.chainsafe.io)",
    "Coinbase: https://api.coinbase.com/v2/prices/ETH-USD/spot (ETH/USD fallback)",
]

_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_PY_EXAMPLE: dict = {'as_of': '2026-12-24T04:58:46+00:00',
 'sources_ok': ['coinbase_eth', 'onchain_rates', 'prices', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'eth_price_usd': 1531.3009,
 'eth_price_source': 'defillama_coins',
 'onchain_rate_rpcs': ['eth_rpc_publicnode'],
 'tokens': [{'token': 'stETH',
             'issuer': 'Lido',
             'address': '0xae7ab96520DE3A18E5e111B5EaAb095312D7fE84',
             'type': 'rebasing',
             'price_usd': 1528.7639,
             'market_ratio_vs_eth': 0.998343,
             'market_premium_vs_1_eth_bps': -16.57,
             'canonical_redemption_rate_eth': 1.0,
             'canonical_rate_method': '1.0 by design (rebasing)',
             'discount_premium_vs_redemption_bps': -16.57,
             'peg_basis': 'market price vs 1.0 ETH (rebasing token)',
             'flag': 'discount_arb_watch',
             'apy_pct': 2.314,
             'apy_mean_30d_pct': 2.792,
             'apy_source_pool': {'project': 'lido', 'symbol': 'STETH'}},
            {'token': 'wstETH',
             'issuer': 'Lido',
             'address': '0x7f39C581F595B53c5cb19bD0b3f8dA6c935E2Ca0',
             'type': 'accruing',
             'price_usd': 1915.9252,
             'market_ratio_vs_eth': 1.251175,
             'market_premium_vs_1_eth_bps': 2511.75,
             'canonical_redemption_rate_eth': 1.252827,
             'canonical_rate_method': 'stEthPerToken()',
             'discount_premium_vs_redemption_bps': -13.19,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'near_peg',
             'apy_pct': 2.314,
             'apy_mean_30d_pct': 2.792,
             'apy_source_pool': {'project': 'lido', 'symbol': 'STETH'}},
            {'token': 'rETH',
             'issuer': 'Rocket Pool',
             'address': '0xae78736Cd615f374D3085123A210448E74Fc6393',
             'type': 'accruing',
             'price_usd': 1785.2026,
             'market_ratio_vs_eth': 1.165808,
             'market_premium_vs_1_eth_bps': 1658.08,
             'canonical_redemption_rate_eth': 1.178355,
             'canonical_rate_method': 'getExchangeRate()',
             'discount_premium_vs_redemption_bps': -106.48,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'discount_arb_watch',
             'apy_pct': 2.092,
             'apy_mean_30d_pct': 2.108,
             'apy_source_pool': {'project': 'rocket-pool', 'symbol': 'RETH'}},
            {'token': 'cbETH',
             'issuer': 'Coinbase',
             'address': '0xBe9895146f7AF43049ca1c1AE358B0541Ea49704',
             'type': 'accruing',
             'price_usd': 1751.0845,
             'market_ratio_vs_eth': 1.143527,
             'market_premium_vs_1_eth_bps': 1435.27,
             'canonical_redemption_rate_eth': 1.147306,
             'canonical_rate_method': 'exchangeRate()',
             'discount_premium_vs_redemption_bps': -32.94,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'discount_arb_watch',
             'apy_pct': 2.482,
             'apy_mean_30d_pct': 2.662,
             'apy_source_pool': {'project': 'coinbase-wrapped-staked-eth', 'symbol': 'CBETH'}},
            {'token': 'weETH',
             'issuer': 'ether.fi',
             'address': '0xCd5fE23C85820F7B72D0926FC9b05b43E359b7ee',
             'type': 'accruing',
             'price_usd': 1699.7452,
             'market_ratio_vs_eth': 1.110001,
             'market_premium_vs_1_eth_bps': 1100.01,
             'canonical_redemption_rate_eth': 1.111317,
             'canonical_rate_method': 'getRate()',
             'discount_premium_vs_redemption_bps': -11.84,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'near_peg',
             'apy_pct': 2.854,
             'apy_mean_30d_pct': 2.675,
             'apy_source_pool': {'project': 'ether.fi-stake', 'symbol': 'WEETH'}},
            {'token': 'mETH',
             'issuer': 'Mantle',
             'address': '0xd5F7838F5C461fefF7FE49ea5ebaF7728bB0ADfa',
             'type': 'accruing',
             'price_usd': 1690.5306,
             'market_ratio_vs_eth': 1.103983,
             'market_premium_vs_1_eth_bps': 1039.83,
             'canonical_redemption_rate_eth': 1.10545,
             'canonical_rate_method': 'mETHToETH(uint256) on Mantle staking contract',
             'discount_premium_vs_redemption_bps': -13.27,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'near_peg',
             'apy_pct': 2.786,
             'apy_mean_30d_pct': 2.294,
             'apy_source_pool': {'project': 'meth-protocol', 'symbol': 'METH'}},
            {'token': 'sfrxETH',
             'issuer': 'Frax',
             'address': '0xac3E018457B222d93114458476f3E3416Abbe38F',
             'type': 'accruing',
             'price_usd': 1795.4848,
             'market_ratio_vs_eth': 1.172522,
             'market_premium_vs_1_eth_bps': 1725.22,
             'canonical_redemption_rate_eth': 1.177855,
             'canonical_rate_method': 'pricePerShare()',
             'discount_premium_vs_redemption_bps': -45.27,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'discount_arb_watch',
             'apy_pct': 2.845,
             'apy_mean_30d_pct': 2.771,
             'apy_source_pool': {'project': 'frax-ether', 'symbol': 'SFRXETH'}}],
 'yield_summary': {'leader': 'weETH',
                   'leader_apy_pct': 2.854,
                   'lowest': 'rETH',
                   'lowest_apy_pct': 2.092,
                   'spread_bps': 76.2},
 'largest_discount': {'token': 'rETH', 'bps': -106.48},
 'arb_watch_threshold_bps': 15.0,
 'notes': ['stETH is rebasing and targets 1 stETH = 1 ETH; other tokens are exchange-rate accruing, so their market '
           'ratio vs ETH is normally above 1.0 and the meaningful peg measure is market ratio / canonical on-chain '
           'redemption rate.',
           'discount_premium_vs_redemption_bps < 0 means the secondary market trades below the protocol redemption '
           'rate.',
           'Prices are DefiLlama aggregated prices (not executable quotes); small deviations can reflect '
           'oracle/aggregation lag.'],
 'summary': 'LST peg vs redemption: stETH -16.6 bps, wstETH -13.2 bps, rETH -106.5 bps, cbETH -32.9 bps, weETH -11.8 '
            'bps, mETH -13.3 bps, sfrxETH -45.3 bps. Yield leader weETH at 2.854%, spread 76.2 bps vs rETH. Arb watch '
            '(>±15 bps): stETH, rETH, cbETH, sfrxETH.'}

_SF_EXAMPLE: dict = {'as_of': '2026-12-24T04:58:47+00:00',
 'sources_ok': ['beacon', 'coinbase_eth', 'prices', 'protocol_history', 'protocols'],
 'upstream_errors': ["beacon fallback: beaconcha.in: HTTPStatusError: Client error '401 Unauthorized' for url "
                     "'https://beaconcha.in/api/v1/epoch/latest' For more informat"],
 'stale_cache': False,
 'stale_sources': [],
 'eth_price_usd': 1531.3009,
 'eth_price_source': 'defillama_coins',
 'protocols': [{'protocol': 'Lido',
                'slug': 'lido-liquid-staking',
                'category': 'liquid_staking',
                'tvl_usd': 14705583897.0,
                'eth_staked_estimate': 9628826.9,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 0.68,
                'tvl_usd_change_7d_pct': 11.15,
                'tvl_usd_change_30d_pct': -11.53,
                'eth_staked_change_7d_pct': -0.28,
                'eth_staked_change_30d_pct': -1.33,
                'market_share_pct': 56.07},
               {'protocol': 'Binance Staked ETH',
                'slug': 'binance-staked-eth',
                'category': 'liquid_staking',
                'tvl_usd': 5621420513.0,
                'eth_staked_estimate': 3680849.9,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 0.68,
                'tvl_usd_change_7d_pct': 11.52,
                'tvl_usd_change_30d_pct': -10.42,
                'eth_staked_change_7d_pct': 0.05,
                'eth_staked_change_30d_pct': 0.2,
                'market_share_pct': 21.43},
               {'protocol': 'ether.fi',
                'slug': 'ether.fi-stake',
                'category': 'liquid_restaking',
                'tvl_usd': 3018564643.0,
                'eth_staked_estimate': 1977616.9,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 1.7,
                'tvl_usd_change_7d_pct': 12.67,
                'tvl_usd_change_30d_pct': -8.21,
                'eth_staked_change_7d_pct': 1.22,
                'eth_staked_change_30d_pct': 3.05,
                'market_share_pct': 11.51},
               {'protocol': 'Rocket Pool',
                'slug': 'rocket-pool',
                'category': 'liquid_staking',
                'tvl_usd': 719854968.0,
                'eth_staked_estimate': 471568.3,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 0.53,
                'tvl_usd_change_7d_pct': 10.37,
                'tvl_usd_change_30d_pct': -11.71,
                'eth_staked_change_7d_pct': -1.09,
                'eth_staked_change_30d_pct': -1.63,
                'market_share_pct': 2.74},
               {'protocol': 'StakeWise V3',
                'slug': 'stakewise-v3',
                'category': 'liquid_staking',
                'tvl_usd': 520855345.0,
                'eth_staked_estimate': 341050.9,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 0.74,
                'tvl_usd_change_7d_pct': 11.21,
                'tvl_usd_change_30d_pct': -17.39,
                'eth_staked_change_7d_pct': -0.23,
                'eth_staked_change_30d_pct': -7.87,
                'market_share_pct': 1.99},
               {'protocol': 'Kelp',
                'slug': 'kelp',
                'category': 'liquid_restaking',
                'tvl_usd': 424027345.0,
                'eth_staked_estimate': 264387.9,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 0.1,
                'tvl_usd_change_7d_pct': 9.11,
                'tvl_usd_change_30d_pct': -30.65,
                'eth_staked_change_7d_pct': 0.1,
                'eth_staked_change_30d_pct': -16.64,
                'market_share_pct': 1.62},
               {'protocol': 'Liquid Collective',
                'slug': 'liquid-collective',
                'category': 'liquid_staking',
                'tvl_usd': 368255538.0,
                'eth_staked_estimate': 241239.8,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': -12.53,
                'tvl_usd_change_7d_pct': -3.05,
                'tvl_usd_change_30d_pct': -23.53,
                'eth_staked_change_7d_pct': -12.99,
                'eth_staked_change_30d_pct': -14.57,
                'market_share_pct': 1.4},
               {'protocol': 'Mantle Staked ETH',
                'slug': 'meth-protocol',
                'category': 'liquid_staking',
                'tvl_usd': 342351663.0,
                'eth_staked_estimate': 224168.4,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 0.7,
                'tvl_usd_change_7d_pct': 8.7,
                'tvl_usd_change_30d_pct': -13.73,
                'eth_staked_change_7d_pct': -2.48,
                'eth_staked_change_30d_pct': -3.79,
                'market_share_pct': 1.31},
               {'protocol': 'Coinbase Wrapped Staked ETH',
                'slug': 'coinbase-wrapped-staked-eth',
                'category': 'liquid_staking',
                'tvl_usd': 301324433.0,
                'eth_staked_estimate': 197304.2,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 0.7,
                'tvl_usd_change_7d_pct': 11.97,
                'tvl_usd_change_30d_pct': -13.37,
                'eth_staked_change_7d_pct': 0.45,
                'eth_staked_change_30d_pct': -3.26,
                'market_share_pct': 1.15},
               {'protocol': 'Frax Ether',
                'slug': 'frax-ether',
                'category': 'liquid_staking',
                'tvl_usd': 74393762.0,
                'eth_staked_estimate': 48638.8,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 1.23,
                'tvl_usd_change_7d_pct': 12.59,
                'tvl_usd_change_30d_pct': -10.65,
                'eth_staked_change_7d_pct': -0.32,
                'eth_staked_change_30d_pct': -0.36,
                'market_share_pct': 0.28},
               {'protocol': 'Stader',
                'slug': 'stader',
                'category': 'liquid_staking',
                'tvl_usd': 60278783.0,
                'eth_staked_estimate': 38479.3,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': -2.42,
                'tvl_usd_change_7d_pct': 0.99,
                'tvl_usd_change_30d_pct': -46.07,
                'eth_staked_change_7d_pct': -9.31,
                'eth_staked_change_30d_pct': -41.36,
                'market_share_pct': 0.23},
               {'protocol': 'stake.link',
                'slug': 'stake.link-liquid',
                'category': 'liquid_staking',
                'tvl_usd': 54418829.0,
                'eth_staked_estimate': 35537.6,
                'eth_staked_source': 'tvl_usd / eth_usd',
                'tvl_usd_change_1d_pct': 1.28,
                'tvl_usd_change_7d_pct': 10.75,
                'tvl_usd_change_30d_pct': -18.18,
                'eth_staked_change_7d_pct': None,
                'eth_staked_change_30d_pct': None,
                'market_share_pct': 0.21},
               {'protocol': 'Swell',
                'slug': 'swell-liquid-staking',
                'category': 'liquid_staking',
                'tvl_usd': 15348556.0,
                'eth_staked_estimate': 10054.7,
                'eth_staked_source': 'defillama Ethereum token breakdown (ETH + WETH + STETH)',
                'tvl_usd_change_1d_pct': 0.56,
                'tvl_usd_change_7d_pct': 10.1,
                'tvl_usd_change_30d_pct': -14.78,
                'eth_staked_change_7d_pct': -1.18,
                'eth_staked_change_30d_pct': -4.68,
                'market_share_pct': 0.06}],
 'totals': {'tracked_protocols': 13,
            'tracked_tvl_usd': 26226678275.0,
            'tracked_eth_staked_estimate': 17159723.6,
            'eth_lst_lrt_universe_tvl_usd': 26446431529.0},
 'concentration': {'hhi': 3755.0,
                   'hhi_scale': '0-10000 over tracked protocol market shares (sum of squared share %)',
                   'hhi_label': 'highly_concentrated',
                   'top3_share_pct': 89.01,
                   'lido_share_pct': 56.07,
                   'lido_share_of_universe_pct': 55.61,
                   'consensus_threshold_pct': 33.3,
                   'lido_vs_threshold': 'above',
                   'lido_distance_to_threshold_pp': 22.77},
 'flows_7d': {'largest_eth_inflow': {'protocol': 'ether.fi', 'eth_staked_change_7d_pct': 1.22},
              'largest_eth_outflow': {'protocol': 'Liquid Collective', 'eth_staked_change_7d_pct': -12.99},
              'note': 'eth_staked_change removes ETH price moves; tvl_usd_change includes ETH/USD price change.'},
 'beacon_chain': {'source': 'beacon_api_publicnode',
                  'slot': 15938691,
                  'epoch': 498084,
                  'slot_in_epoch': 3,
                  'epoch_progress_pct': 12.5,
                  'finalized_epoch': 498082,
                  'current_justified_epoch': 498083,
                  'finalized': True,
                  'available': True},
 'notes': ['TVL is DefiLlama Ethereum-chain TVL per protocol; market shares are over the tracked protocols listed '
           'here.',
           'Lido share is also shown against all Ethereum Liquid Staking + Liquid Restaking TVL tracked by DefiLlama '
           '(universe).',
           'beaconcha.in requires an API key (HTTP 401), so beacon stats fall back to the public Ethereum Beacon API.'],
 'summary': 'Top ETH staking protocols by TVL: Lido 56.07%, Binance Staked ETH 21.43%, ether.fi 11.51%. HHI 3755 '
            '(highly_concentrated). Lido share 56.07% is above the 33.3% consensus threshold (+22.77 pp).'}

_BR_EXAMPLE: dict = {'as_of': '2026-12-24T04:58:47+00:00',
 'sources_ok': ['beacon', 'coinbase_eth', 'onchain_rates', 'prices', 'protocol_history', 'protocols', 'yields'],
 'upstream_errors': ["beacon fallback: beaconcha.in: HTTPStatusError: Client error '401 Unauthorized' for url "
                     "'https://beaconcha.in/api/v1/epoch/latest' For more informat"],
 'stale_cache': False,
 'stale_sources': [],
 'regime': 'lst_discount_stress',
 'concentration_risk': 'elevated',
 'peg_dislocations': [{'token': 'rETH',
                       'discount_premium_vs_redemption_bps': -106.48,
                       'flag': 'discount_arb_watch',
                       'idea': 'secondary-market discount vs redemption rate: buy on market / redeem or hold to repeg'},
                      {'token': 'sfrxETH',
                       'discount_premium_vs_redemption_bps': -45.27,
                       'flag': 'discount_arb_watch',
                       'idea': 'secondary-market discount vs redemption rate: buy on market / redeem or hold to repeg'},
                      {'token': 'cbETH',
                       'discount_premium_vs_redemption_bps': -32.94,
                       'flag': 'discount_arb_watch',
                       'idea': 'secondary-market discount vs redemption rate: buy on market / redeem or hold to repeg'},
                      {'token': 'stETH',
                       'discount_premium_vs_redemption_bps': -16.57,
                       'flag': 'discount_arb_watch',
                       'idea': 'secondary-market discount vs redemption rate: buy on market / redeem or hold to '
                               'repeg'}],
 'arb_watch_threshold_bps': 15.0,
 'yields': {'leader': 'weETH', 'leader_apy_pct': 2.854, 'lowest': 'rETH', 'lowest_apy_pct': 2.092, 'spread_bps': 76.2},
 'yield_table': [{'token': 'weETH', 'apy_pct': 2.854, 'apy_mean_30d_pct': 2.675},
                 {'token': 'sfrxETH', 'apy_pct': 2.845, 'apy_mean_30d_pct': 2.771},
                 {'token': 'mETH', 'apy_pct': 2.786, 'apy_mean_30d_pct': 2.294},
                 {'token': 'cbETH', 'apy_pct': 2.482, 'apy_mean_30d_pct': 2.662},
                 {'token': 'stETH', 'apy_pct': 2.314, 'apy_mean_30d_pct': 2.792},
                 {'token': 'wstETH', 'apy_pct': 2.314, 'apy_mean_30d_pct': 2.792},
                 {'token': 'rETH', 'apy_pct': 2.092, 'apy_mean_30d_pct': 2.108}],
 'concentration': {'hhi': 3755.0,
                   'hhi_scale': '0-10000 over tracked protocol market shares (sum of squared share %)',
                   'hhi_label': 'highly_concentrated',
                   'top3_share_pct': 89.01,
                   'lido_share_pct': 56.07,
                   'lido_share_of_universe_pct': 55.61,
                   'consensus_threshold_pct': 33.3,
                   'lido_vs_threshold': 'above',
                   'lido_distance_to_threshold_pp': 22.77},
 'flows_7d': {'largest_eth_inflow': {'protocol': 'ether.fi', 'eth_staked_change_7d_pct': 1.22},
              'largest_eth_outflow': {'protocol': 'Liquid Collective', 'eth_staked_change_7d_pct': -12.99},
              'note': 'eth_staked_change removes ETH price moves; tvl_usd_change includes ETH/USD price change.'},
 'beacon_chain': {'source': 'beacon_api_publicnode',
                  'slot': 15938691,
                  'epoch': 498084,
                  'slot_in_epoch': 3,
                  'epoch_progress_pct': 12.5,
                  'finalized_epoch': 498082,
                  'current_justified_epoch': 498083,
                  'finalized': True,
                  'available': True},
 'lst_pegs': [{'token': 'stETH',
               'issuer': 'Lido',
               'address': '0xae7ab96520DE3A18E5e111B5EaAb095312D7fE84',
               'type': 'rebasing',
               'price_usd': 1528.7639,
               'market_ratio_vs_eth': 0.998343,
               'market_premium_vs_1_eth_bps': -16.57,
               'canonical_redemption_rate_eth': 1.0,
               'canonical_rate_method': '1.0 by design (rebasing)',
               'discount_premium_vs_redemption_bps': -16.57,
               'peg_basis': 'market price vs 1.0 ETH (rebasing token)',
               'flag': 'discount_arb_watch',
               'apy_pct': 2.314,
               'apy_mean_30d_pct': 2.792,
               'apy_source_pool': {'project': 'lido', 'symbol': 'STETH'}},
              {'token': 'wstETH',
               'issuer': 'Lido',
               'address': '0x7f39C581F595B53c5cb19bD0b3f8dA6c935E2Ca0',
               'type': 'accruing',
               'price_usd': 1915.9252,
               'market_ratio_vs_eth': 1.251175,
               'market_premium_vs_1_eth_bps': 2511.75,
               'canonical_redemption_rate_eth': 1.252827,
               'canonical_rate_method': 'stEthPerToken()',
               'discount_premium_vs_redemption_bps': -13.19,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'near_peg',
               'apy_pct': 2.314,
               'apy_mean_30d_pct': 2.792,
               'apy_source_pool': {'project': 'lido', 'symbol': 'STETH'}},
              {'token': 'rETH',
               'issuer': 'Rocket Pool',
               'address': '0xae78736Cd615f374D3085123A210448E74Fc6393',
               'type': 'accruing',
               'price_usd': 1785.2026,
               'market_ratio_vs_eth': 1.165808,
               'market_premium_vs_1_eth_bps': 1658.08,
               'canonical_redemption_rate_eth': 1.178355,
               'canonical_rate_method': 'getExchangeRate()',
               'discount_premium_vs_redemption_bps': -106.48,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'discount_arb_watch',
               'apy_pct': 2.092,
               'apy_mean_30d_pct': 2.108,
               'apy_source_pool': {'project': 'rocket-pool', 'symbol': 'RETH'}},
              {'token': 'cbETH',
               'issuer': 'Coinbase',
               'address': '0xBe9895146f7AF43049ca1c1AE358B0541Ea49704',
               'type': 'accruing',
               'price_usd': 1751.0845,
               'market_ratio_vs_eth': 1.143527,
               'market_premium_vs_1_eth_bps': 1435.27,
               'canonical_redemption_rate_eth': 1.147306,
               'canonical_rate_method': 'exchangeRate()',
               'discount_premium_vs_redemption_bps': -32.94,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'discount_arb_watch',
               'apy_pct': 2.482,
               'apy_mean_30d_pct': 2.662,
               'apy_source_pool': {'project': 'coinbase-wrapped-staked-eth', 'symbol': 'CBETH'}},
              {'token': 'weETH',
               'issuer': 'ether.fi',
               'address': '0xCd5fE23C85820F7B72D0926FC9b05b43E359b7ee',
               'type': 'accruing',
               'price_usd': 1699.7452,
               'market_ratio_vs_eth': 1.110001,
               'market_premium_vs_1_eth_bps': 1100.01,
               'canonical_redemption_rate_eth': 1.111317,
               'canonical_rate_method': 'getRate()',
               'discount_premium_vs_redemption_bps': -11.84,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'near_peg',
               'apy_pct': 2.854,
               'apy_mean_30d_pct': 2.675,
               'apy_source_pool': {'project': 'ether.fi-stake', 'symbol': 'WEETH'}},
              {'token': 'mETH',
               'issuer': 'Mantle',
               'address': '0xd5F7838F5C461fefF7FE49ea5ebaF7728bB0ADfa',
               'type': 'accruing',
               'price_usd': 1690.5306,
               'market_ratio_vs_eth': 1.103983,
               'market_premium_vs_1_eth_bps': 1039.83,
               'canonical_redemption_rate_eth': 1.10545,
               'canonical_rate_method': 'mETHToETH(uint256) on Mantle staking contract',
               'discount_premium_vs_redemption_bps': -13.27,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'near_peg',
               'apy_pct': 2.786,
               'apy_mean_30d_pct': 2.294,
               'apy_source_pool': {'project': 'meth-protocol', 'symbol': 'METH'}},
              {'token': 'sfrxETH',
               'issuer': 'Frax',
               'address': '0xac3E018457B222d93114458476f3E3416Abbe38F',
               'type': 'accruing',
               'price_usd': 1795.4848,
               'market_ratio_vs_eth': 1.172522,
               'market_premium_vs_1_eth_bps': 1725.22,
               'canonical_redemption_rate_eth': 1.177855,
               'canonical_rate_method': 'pricePerShare()',
               'discount_premium_vs_redemption_bps': -45.27,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'discount_arb_watch',
               'apy_pct': 2.845,
               'apy_mean_30d_pct': 2.771,
               'apy_source_pool': {'project': 'frax-ether', 'symbol': 'SFRXETH'}}],
 'protocol_shares': [{'protocol': 'Lido',
                      'market_share_pct': 56.07,
                      'tvl_usd': 14705583897.0,
                      'eth_staked_change_7d_pct': -0.28},
                     {'protocol': 'Binance Staked ETH',
                      'market_share_pct': 21.43,
                      'tvl_usd': 5621420513.0,
                      'eth_staked_change_7d_pct': 0.05},
                     {'protocol': 'ether.fi',
                      'market_share_pct': 11.51,
                      'tvl_usd': 3018564643.0,
                      'eth_staked_change_7d_pct': 1.22},
                     {'protocol': 'Rocket Pool',
                      'market_share_pct': 2.74,
                      'tvl_usd': 719854968.0,
                      'eth_staked_change_7d_pct': -1.09},
                     {'protocol': 'StakeWise V3',
                      'market_share_pct': 1.99,
                      'tvl_usd': 520855345.0,
                      'eth_staked_change_7d_pct': -0.23},
                     {'protocol': 'Kelp',
                      'market_share_pct': 1.62,
                      'tvl_usd': 424027345.0,
                      'eth_staked_change_7d_pct': 0.1},
                     {'protocol': 'Liquid Collective',
                      'market_share_pct': 1.4,
                      'tvl_usd': 368255538.0,
                      'eth_staked_change_7d_pct': -12.99},
                     {'protocol': 'Mantle Staked ETH',
                      'market_share_pct': 1.31,
                      'tvl_usd': 342351663.0,
                      'eth_staked_change_7d_pct': -2.48},
                     {'protocol': 'Coinbase Wrapped Staked ETH',
                      'market_share_pct': 1.15,
                      'tvl_usd': 301324433.0,
                      'eth_staked_change_7d_pct': 0.45},
                     {'protocol': 'Frax Ether',
                      'market_share_pct': 0.28,
                      'tvl_usd': 74393762.0,
                      'eth_staked_change_7d_pct': -0.32},
                     {'protocol': 'Stader',
                      'market_share_pct': 0.23,
                      'tvl_usd': 60278783.0,
                      'eth_staked_change_7d_pct': -9.31},
                     {'protocol': 'stake.link',
                      'market_share_pct': 0.21,
                      'tvl_usd': 54418829.0,
                      'eth_staked_change_7d_pct': None},
                     {'protocol': 'Swell',
                      'market_share_pct': 0.06,
                      'tvl_usd': 15348556.0,
                      'eth_staked_change_7d_pct': -1.18}],
 'eth_price_usd': 1531.3009,
 'agent_brief': 'Largest LST deviation vs redemption is rETH at -106.5 bps. 4 LST(s) exceed the ±15 bps arb-watch '
                'band: rETH (-106.5 bps), sfrxETH (-45.3 bps), cbETH (-32.9 bps), stETH (-16.6 bps). Yield leader is '
                'weETH at 2.854% APY vs rETH at 2.092% (spread 76.2 bps). Lido holds 56.07% of tracked ETH liquid '
                'staking/restaking TVL, above the 33.3% threshold; HHI 3755 (highly_concentrated), concentration risk '
                'elevated. Over 7d (ETH terms) strongest inflow: ether.fi +1.22%, weakest: Liquid Collective -12.99%. '
                'Informational only; not financial advice.'}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/lst-pegs-yields": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live Ethereum LST pegs and staking yields: USD prices and market ratio vs ETH for stETH, wstETH, rETH, "
            "cbETH, weETH, mETH and sfrxETH; canonical on-chain redemption rates (eth_call) for exchange-rate-accruing LSTs; "
            "secondary-market discount/premium vs redemption rate in bps with arb-watch flags (>15 bps); and current + 30d mean "
            "staking APY per LST from DefiLlama yields, with yield leader and spread. sources_ok / upstream_errors report fallbacks. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _PY_EXAMPLE,
        "tags": ["ethereum", "staking", "lst", "pegs", "yields"],
    },
    "/v1/staking-share-flows": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Ethereum liquid staking / restaking market structure: TVL (USD) and estimated ETH staked, 1d/7d/30d TVL "
            "change and 7d/30d ETH-denominated flows, and market share across Lido, Binance Staked ETH, ether.fi, Rocket Pool, "
            "StakeWise, Kelp, Mantle, Coinbase, Frax and others; HHI concentration index, top-3 share, Lido share vs the 33.3% "
            "consensus threshold, and beacon chain epoch / finality stats. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _SF_EXAMPLE,
        "tags": ["ethereum", "staking", "tvl", "market-share", "beacon-chain"],
    },
    "/v1/eth-staking-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need an Ethereum staking call: structured agent brief combining LST peg dislocations (secondary-market "
            "discount/premium > 15 bps flagged as arb watch), yield leader and spread across LSTs, protocol concentration risk "
            "(HHI, Lido vs 33.3%), 7d staking flows, beacon epoch stats, a regime label, and a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _BR_EXAMPLE,
        "tags": ["ethereum", "staking", "lst", "brief", "agent"],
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


@app.get("/v1/lst-pegs-yields")
async def v1_lst_pegs_yields() -> JSONResponse:
    return await _guard(lst_pegs_yields())


@app.get("/v1/staking-share-flows")
async def v1_staking_share_flows() -> JSONResponse:
    return await _guard(staking_share_flows())


@app.get("/v1/eth-staking-brief")
async def v1_eth_staking_brief() -> JSONResponse:
    return await _guard(eth_staking_brief())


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
            "GET /v1/lst-pegs-yields": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/staking-share-flows": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/eth-staking-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }

