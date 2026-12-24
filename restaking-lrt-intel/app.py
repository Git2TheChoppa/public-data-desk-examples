"""DeFi Restaking, LRT Pegs & Yield Intel - x402-native Base USDC micro-API.

Paid routes return HTTP 402 with a PAYMENT-REQUIRED header (x402 v2, exact scheme,
Base USDC eip155:8453). Buyers sign EIP-3009 transferWithAuthorization; the
facilitator (PayAI) verifies + settles to PAY_TO. The seller needs no private key.
"""


from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from celoeco import celo_ecosystem_brief, celo_tvl_protocols, celo_yields_stablecoins
from taikoeco import taiko_ecosystem_brief, taiko_tvl_protocols, taiko_yields_stablecoins
from restaking import lrt_pegs_yields, restaking_risk_brief, restaking_tvl_share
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
DEFAULT_PUBLIC_BASE_URL = "https://restaking-lrt-intel.onrender.com"
PORT = int(os.getenv("PORT", "8421"))

SERVICE_NAME = "DeFi Restaking, LRT Pegs & Yield Intel"
SERVICE_DESCRIPTION = (
    "x402-paid DeFi restaking intelligence for agents, from free public APIs: DefiLlama protocols (TVL, 1d/7d change, chain "
    "breakdown and market share for base restaking EigenLayer, Symbiotic, Karak and liquid restaking Ether.fi, Kelp DAO, Renzo, "
    "Puffer, Swell, Mellow, Bedrock), DefiLlama coins prices for ETH and the LRTs weETH, ezETH, rsETH, pufETH and rswETH, canonical "
    "on-chain redemption rates read via eth_call on free Ethereum mainnet RPCs (weETH getRate, pufETH convertToAssets, rswETH "
    "getRate, Kelp LRTOracle rsETHPrice, Renzo RestakeManager calculateTVLs / ezETH supply), and DefiLlama yields (LRT APYs and "
    "Lido stETH benchmark). Returns HHI concentration and top-3 share per layer, market ratio vs ETH and secondary-market "
    "discount/premium vs canonical rate in bps, LRT yield spreads vs base ETH staking, and a structured restaking risk brief. "
    "No query parameters required. Pay per call in USDC on Base."
)

DATA_SOURCES = [
    "DefiLlama protocols: https://api.llama.fi/protocols (restaking / LRT TVL, 1d/7d change, chain breakdown)",
    "DefiLlama coins: https://coins.llama.fi/prices/current/... (ETH, stETH + LRT USD prices)",
    "Ethereum mainnet JSON-RPC eth_call: https://ethereum-rpc.publicnode.com (fallback https://cloudflare-eth.com)",
    "DefiLlama yields: https://yields.llama.fi/pools (LRT APYs, Lido stETH benchmark)",
    "Coinbase: https://api.coinbase.com/v2/prices/ETH-USD/spot (ETH/USD fallback)",
]

_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T05:30:28+00:00',
 'sources_ok': ['protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'base_restaking': {'protocols': [{'protocol': 'EigenLayer (EigenCloud)',
                                   'slug': 'eigencloud',
                                   'defillama_name': 'EigenCloud',
                                   'defillama_category': 'Restaking',
                                   'layer': 'base_restaking',
                                   'tvl_usd': 3207063150.0,
                                   'tvl_change_1d_pct': 0.66,
                                   'tvl_change_7d_pct': 9.56,
                                   'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 3207063150.0, 'pct': 100.0}],
                                   'market_share_pct': 94.28},
                                  {'protocol': 'Symbiotic',
                                   'slug': 'symbiotic',
                                   'defillama_name': 'Symbiotic',
                                   'defillama_category': 'Collateral Markets',
                                   'layer': 'base_restaking',
                                   'tvl_usd': 191049003.0,
                                   'tvl_change_1d_pct': 1.37,
                                   'tvl_change_7d_pct': 12.56,
                                   'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 191049003.0, 'pct': 100.0}],
                                   'market_share_pct': 5.62},
                                  {'protocol': 'Karak (OpenGDP Shared Security)',
                                   'slug': 'opengdp-shared-security',
                                   'defillama_name': 'OpenGDP Shared Security',
                                   'defillama_category': 'Restaking',
                                   'layer': 'base_restaking',
                                   'tvl_usd': 3566065.0,
                                   'tvl_change_1d_pct': 0.6,
                                   'tvl_change_7d_pct': 5.02,
                                   'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 2809187.0, 'pct': 78.78},
                                                       {'chain': 'Arbitrum', 'tvl_usd': 467718.0, 'pct': 13.12},
                                                       {'chain': 'Mantle', 'tvl_usd': 257950.0, 'pct': 7.23},
                                                       {'chain': 'Binance', 'tvl_usd': 30667.0, 'pct': 0.86},
                                                       {'chain': 'Fraxtal', 'tvl_usd': 544.0, 'pct': 0.02}],
                                   'market_share_pct': 0.1}],
                    'total_tvl_usd': 3401678218.0,
                    'tvl_weighted_change_1d_pct': 0.7,
                    'tvl_weighted_change_7d_pct': 9.72,
                    'leader': 'EigenLayer (EigenCloud)',
                    'leader_share_pct': 94.28,
                    'top3_share_pct': 100.0,
                    'hhi': 8920.0,
                    'hhi_label': 'highly_concentrated',
                    'missing_protocols': []},
 'liquid_restaking': {'protocols': [{'protocol': 'Ether.fi',
                                     'slug': 'ether.fi-stake',
                                     'defillama_name': 'ether.fi Stake',
                                     'defillama_category': 'Liquid Staking',
                                     'layer': 'liquid_restaking',
                                     'tvl_usd': 3024843330.0,
                                     'tvl_change_1d_pct': 0.62,
                                     'tvl_change_7d_pct': 10.21,
                                     'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 3019488204.0, 'pct': 99.82},
                                                         {'chain': 'Base', 'tvl_usd': 4543895.0, 'pct': 0.15},
                                                         {'chain': 'Arbitrum', 'tvl_usd': 783562.0, 'pct': 0.03},
                                                         {'chain': 'Berachain', 'tvl_usd': 27668.0, 'pct': 0.0}],
                                     'market_share_pct': 84.74},
                                    {'protocol': 'Kelp DAO',
                                     'slug': 'kelp',
                                     'defillama_name': 'Kelp',
                                     'defillama_category': 'Liquid Restaking',
                                     'layer': 'liquid_restaking',
                                     'tvl_usd': 424027345.0,
                                     'tvl_change_1d_pct': 0.1,
                                     'tvl_change_7d_pct': 8.27,
                                     'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 424027345.0, 'pct': 100.0}],
                                     'market_share_pct': 11.88},
                                    {'protocol': 'Renzo',
                                     'slug': 'renzo',
                                     'defillama_name': 'Renzo',
                                     'defillama_category': 'Liquid Restaking',
                                     'layer': 'liquid_restaking',
                                     'tvl_usd': 67053133.0,
                                     'tvl_change_1d_pct': 0.93,
                                     'tvl_change_7d_pct': 9.11,
                                     'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 49453447.0, 'pct': 73.75},
                                                         {'chain': 'Linea', 'tvl_usd': 10821714.0, 'pct': 16.14},
                                                         {'chain': 'Arbitrum', 'tvl_usd': 2362397.0, 'pct': 3.52},
                                                         {'chain': 'Solana', 'tvl_usd': 1972627.0, 'pct': 2.94},
                                                         {'chain': 'Zircuit', 'tvl_usd': 1269690.0, 'pct': 1.89},
                                                         {'chain': 'Base', 'tvl_usd': 395703.0, 'pct': 0.59},
                                                         {'chain': 'Mode', 'tvl_usd': 337633.0, 'pct': 0.5},
                                                         {'chain': 'Optimism', 'tvl_usd': 203345.0, 'pct': 0.3}],
                                     'market_share_pct': 1.88},
                                    {'protocol': 'Swell',
                                     'slug': 'swell-liquid-restaking',
                                     'defillama_name': 'Swell Liquid Restaking',
                                     'defillama_category': 'Liquid Restaking',
                                     'layer': 'liquid_restaking',
                                     'tvl_usd': 16795745.0,
                                     'tvl_change_1d_pct': 0.65,
                                     'tvl_change_7d_pct': 9.1,
                                     'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 16795745.0, 'pct': 100.0}],
                                     'market_share_pct': 0.47},
                                    {'protocol': 'Bedrock',
                                     'slug': 'bedrock-unieth',
                                     'defillama_name': 'Bedrock uniETH',
                                     'defillama_category': 'Liquid Restaking',
                                     'layer': 'liquid_restaking',
                                     'tvl_usd': 15615035.0,
                                     'tvl_change_1d_pct': 0.39,
                                     'tvl_change_7d_pct': 9.78,
                                     'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 15615035.0, 'pct': 100.0}],
                                     'market_share_pct': 0.44},
                                    {'protocol': 'Puffer',
                                     'slug': 'puffer-stake',
                                     'defillama_name': 'Puffer Stake',
                                     'defillama_category': 'Liquid Restaking',
                                     'layer': 'liquid_restaking',
                                     'tvl_usd': 12287433.0,
                                     'tvl_change_1d_pct': 0.61,
                                     'tvl_change_7d_pct': 9.79,
                                     'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 12287433.0, 'pct': 100.0}],
                                     'market_share_pct': 0.34},
                                    {'protocol': 'Mellow',
                                     'slug': 'mellow-restaking',
                                     'defillama_name': 'Mellow Restaking',
                                     'defillama_category': 'Liquid Restaking',
                                     'layer': 'liquid_restaking',
                                     'tvl_usd': 8728580.0,
                                     'tvl_change_1d_pct': 1.52,
                                     'tvl_change_7d_pct': 5.34,
                                     'chain_breakdown': [{'chain': 'Ethereum', 'tvl_usd': 8722331.0, 'pct': 99.93},
                                                         {'chain': 'Binance', 'tvl_usd': 6220.0, 'pct': 0.07},
                                                         {'chain': 'Fraxtal', 'tvl_usd': 29.0, 'pct': 0.0}],
                                     'market_share_pct': 0.24}],
                      'total_tvl_usd': 3569350601.0,
                      'tvl_weighted_change_1d_pct': 0.57,
                      'tvl_weighted_change_7d_pct': 9.94,
                      'leader': 'Ether.fi',
                      'leader_share_pct': 84.74,
                      'top3_share_pct': 98.5,
                      'hhi': 7326.0,
                      'hhi_label': 'highly_concentrated',
                      'missing_protocols': []},
 'notes': ['TVL, 1d/7d change and chain breakdown come from DefiLlama /protocols (USD; changes include ETH/USD price '
           'moves).',
           'Market share is within each layer (base restaking vs liquid restaking). LRT deposits are largely restaked '
           'into base layers such as EigenLayer, so the two layers overlap and must not be summed.',
           "EigenLayer is tracked via DefiLlama slug 'eigencloud' (EigenCloud); Karak via 'opengdp-shared-security' "
           '(OpenGDP Shared Security, formerly Karak).',
           'HHI = sum of squared market-share percentages (0-10000): <1500 unconcentrated, 1500-2500 moderate, >2500 '
           'highly concentrated.'],
 'summary': 'Base restaking TVL $3,401,678,218 (7d 9.72%); leader EigenLayer (EigenCloud) 94.28%, HHI 8920 '
            '(highly_concentrated). LRT TVL $3,569,350,601 (7d 9.94%); leader Ether.fi 84.74%, top-3 98.5%, HHI 7326 '
            '(highly_concentrated).'}

_PY_EXAMPLE: dict = {'as_of': '2026-12-24T05:30:28+00:00',
 'sources_ok': ['coinbase_eth', 'onchain_rates', 'prices', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'eth_price_usd': 1540.1351,
 'eth_price_source': 'defillama_coins',
 'steth_price_usd': 1537.648,
 'steth_market_ratio_vs_eth': 0.998385,
 'onchain_rate_rpcs': ['eth_rpc_publicnode'],
 'onchain_rate_details': {'ezETH': {'protocol_total_tvl_eth': 42445.9046, 'ezeth_total_supply': 38857.0341}},
 'tokens': [{'token': 'weETH',
             'issuer': 'ether.fi',
             'address': '0xCd5fE23C85820F7B72D0926FC9b05b43E359b7ee',
             'price_usd': 1703.6972,
             'market_ratio_vs_eth': 1.1062,
             'market_premium_vs_1_eth_bps': 1062.0,
             'canonical_redemption_rate_eth': 1.111317,
             'canonical_rate_method': 'weETH.getRate()',
             'discount_premium_vs_redemption_bps': -46.04,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'discount_depeg_watch',
             'apy_pct': 2.854,
             'apy_base_pct': 2.854,
             'apy_reward_pct': 0.0,
             'apy_mean_30d_pct': 2.675,
             'apy_spread_vs_lido_steth_bps': 54.0,
             'apy_source_pool': {'project': 'ether.fi-stake',
                                 'symbol': 'WEETH',
                                 'pool_id': '46bd2bdf-6d92-4066-b482-e885ee172264'}},
            {'token': 'ezETH',
             'issuer': 'Renzo',
             'address': '0xbf5495Efe5DB9ce00f80364C8B423567e58d2110',
             'price_usd': 1664.332,
             'market_ratio_vs_eth': 1.08064,
             'market_premium_vs_1_eth_bps': 806.4,
             'canonical_redemption_rate_eth': 1.092361,
             'canonical_rate_method': 'Renzo RestakeManager.calculateTVLs() totalTVL / ezETH.totalSupply()',
             'discount_premium_vs_redemption_bps': -107.3,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'discount_depeg_watch',
             'apy_pct': 2.835,
             'apy_base_pct': 2.835,
             'apy_reward_pct': None,
             'apy_mean_30d_pct': 2.302,
             'apy_spread_vs_lido_steth_bps': 52.1,
             'apy_source_pool': {'project': 'renzo',
                                 'symbol': 'EZETH',
                                 'pool_id': 'e28e32b5-e356-41d9-8dc7-a376ece56619'}},
            {'token': 'rsETH',
             'issuer': 'Kelp DAO',
             'address': '0xA1290d69c65A6Fe4DF752f95823fae25cB99e5A7',
             'price_usd': 1661.2703,
             'market_ratio_vs_eth': 1.078652,
             'market_premium_vs_1_eth_bps': 786.52,
             'canonical_redemption_rate_eth': 1.087552,
             'canonical_rate_method': 'Kelp LRTOracle.rsETHPrice()',
             'discount_premium_vs_redemption_bps': -81.83,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'discount_depeg_watch',
             'apy_pct': 3.59,
             'apy_base_pct': 3.59,
             'apy_reward_pct': None,
             'apy_mean_30d_pct': 2.698,
             'apy_spread_vs_lido_steth_bps': 127.6,
             'apy_source_pool': {'project': 'kelp',
                                 'symbol': 'RSETH',
                                 'pool_id': '33c732f6-a78d-41da-af5b-ccd9fa5e52d5'}},
            {'token': 'pufETH',
             'issuer': 'Puffer',
             'address': '0xD9A442856C234a39a81a089C06451EBAa4306a72',
             'price_usd': 1672.0101,
             'market_ratio_vs_eth': 1.085626,
             'market_premium_vs_1_eth_bps': 856.26,
             'canonical_redemption_rate_eth': 1.08993,
             'canonical_rate_method': 'pufETH.convertToAssets(1e18)',
             'discount_premium_vs_redemption_bps': -39.49,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'discount_depeg_watch',
             'apy_pct': 2.597,
             'apy_base_pct': 2.513,
             'apy_reward_pct': 0.084,
             'apy_mean_30d_pct': 2.381,
             'apy_spread_vs_lido_steth_bps': 28.3,
             'apy_source_pool': {'project': 'puffer-stake',
                                 'symbol': 'PUFETH',
                                 'pool_id': 'bac6982a-f344-42f7-9af4-a9882f4a77f0'}},
            {'token': 'rswETH',
             'issuer': 'Swell',
             'address': '0xFAe103DC9cf190eD75350761e95403b7b8aFa6c0',
             'price_usd': 1664.127,
             'market_ratio_vs_eth': 1.080507,
             'market_premium_vs_1_eth_bps': 805.07,
             'canonical_redemption_rate_eth': 1.085144,
             'canonical_rate_method': 'rswETH.getRate()',
             'discount_premium_vs_redemption_bps': -42.73,
             'peg_basis': 'market ratio vs canonical on-chain redemption rate',
             'flag': 'discount_depeg_watch',
             'apy_pct': 1.859,
             'apy_base_pct': 1.859,
             'apy_reward_pct': None,
             'apy_mean_30d_pct': 1.115,
             'apy_spread_vs_lido_steth_bps': -45.5,
             'apy_source_pool': {'project': 'swell-liquid-restaking',
                                 'symbol': 'RSWETH',
                                 'pool_id': 'eff9b43c-a80d-4bfc-9f9e-55e02a8ef619'}}],
 'lido_steth_benchmark': {'apy_pct': 2.314,
                          'apy_mean_30d_pct': 2.792,
                          'pool_id': '747c1d2a-c668-4682-b9f9-296708a3dd90'},
 'yield_summary': {'leader': 'rsETH',
                   'leader_apy_pct': 3.59,
                   'lowest': 'rswETH',
                   'lowest_apy_pct': 1.859,
                   'spread_bps': 173.1,
                   'leader_spread_vs_lido_steth_bps': 127.6},
 'largest_discount': {'token': 'ezETH', 'bps': -107.3},
 'largest_deviation': {'token': 'ezETH', 'bps': -107.3},
 'depeg_watch_threshold_bps': 20.0,
 'notes': ['LRTs are exchange-rate accruing: their market ratio vs ETH is normally above 1.0, so the peg measure is '
           'market ratio / canonical on-chain redemption rate, in bps.',
           'discount_premium_vs_redemption_bps < 0 means the secondary market trades below the protocol '
           'redemption/exchange rate.',
           'ezETH canonical rate is derived as Renzo RestakeManager total TVL (ETH) / ezETH total supply.',
           'Prices are DefiLlama aggregated prices (not executable quotes); small deviations can reflect aggregation '
           'lag.',
           'APY spread vs Lido stETH is in bps of APY (1 percentage point = 100 bps).'],
 'summary': 'LRT market vs canonical redemption: weETH -46.0 bps, ezETH -107.3 bps, rsETH -81.8 bps, pufETH -39.5 bps, '
            'rswETH -42.7 bps. Yield leader rsETH at 3.59% (+127.6 bps vs Lido stETH). Depeg watch (>±20 bps): weETH, '
            'ezETH, rsETH, pufETH, rswETH.'}

_BR_EXAMPLE: dict = {'as_of': '2026-12-24T05:30:28+00:00',
 'sources_ok': ['coinbase_eth', 'onchain_rates', 'prices', 'protocols', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'regime': 'lrt_discount_stress',
 'concentration_risk': 'elevated',
 'depeg_opportunities': [{'token': 'ezETH',
                          'issuer': 'Renzo',
                          'discount_premium_vs_redemption_bps': -107.3,
                          'market_ratio_vs_eth': 1.08064,
                          'canonical_redemption_rate_eth': 1.092361,
                          'flag': 'discount_depeg_watch',
                          'idea': 'secondary-market discount vs canonical rate: buy on DEX/CEX, redeem via protocol or '
                                  'hold to repeg (check withdrawal queues/fees)'},
                         {'token': 'rsETH',
                          'issuer': 'Kelp DAO',
                          'discount_premium_vs_redemption_bps': -81.83,
                          'market_ratio_vs_eth': 1.078652,
                          'canonical_redemption_rate_eth': 1.087552,
                          'flag': 'discount_depeg_watch',
                          'idea': 'secondary-market discount vs canonical rate: buy on DEX/CEX, redeem via protocol or '
                                  'hold to repeg (check withdrawal queues/fees)'},
                         {'token': 'weETH',
                          'issuer': 'ether.fi',
                          'discount_premium_vs_redemption_bps': -46.04,
                          'market_ratio_vs_eth': 1.1062,
                          'canonical_redemption_rate_eth': 1.111317,
                          'flag': 'discount_depeg_watch',
                          'idea': 'secondary-market discount vs canonical rate: buy on DEX/CEX, redeem via protocol or '
                                  'hold to repeg (check withdrawal queues/fees)'},
                         {'token': 'rswETH',
                          'issuer': 'Swell',
                          'discount_premium_vs_redemption_bps': -42.73,
                          'market_ratio_vs_eth': 1.080507,
                          'canonical_redemption_rate_eth': 1.085144,
                          'flag': 'discount_depeg_watch',
                          'idea': 'secondary-market discount vs canonical rate: buy on DEX/CEX, redeem via protocol or '
                                  'hold to repeg (check withdrawal queues/fees)'},
                         {'token': 'pufETH',
                          'issuer': 'Puffer',
                          'discount_premium_vs_redemption_bps': -39.49,
                          'market_ratio_vs_eth': 1.085626,
                          'canonical_redemption_rate_eth': 1.08993,
                          'flag': 'discount_depeg_watch',
                          'idea': 'secondary-market discount vs canonical rate: buy on DEX/CEX, redeem via protocol or '
                                  'hold to repeg (check withdrawal queues/fees)'}],
 'depeg_watch_threshold_bps': 20.0,
 'yield_spreads_vs_lido_steth': [{'token': 'rsETH', 'apy_pct': 3.59, 'spread_vs_lido_steth_bps': 127.6},
                                 {'token': 'weETH', 'apy_pct': 2.854, 'spread_vs_lido_steth_bps': 54.0},
                                 {'token': 'ezETH', 'apy_pct': 2.835, 'spread_vs_lido_steth_bps': 52.1},
                                 {'token': 'pufETH', 'apy_pct': 2.597, 'spread_vs_lido_steth_bps': 28.3},
                                 {'token': 'rswETH', 'apy_pct': 1.859, 'spread_vs_lido_steth_bps': -45.5}],
 'lido_steth_benchmark': {'apy_pct': 2.314,
                          'apy_mean_30d_pct': 2.792,
                          'pool_id': '747c1d2a-c668-4682-b9f9-296708a3dd90'},
 'yield_summary': {'leader': 'rsETH',
                   'leader_apy_pct': 3.59,
                   'lowest': 'rswETH',
                   'lowest_apy_pct': 1.859,
                   'spread_bps': 173.1,
                   'leader_spread_vs_lido_steth_bps': 127.6},
 'concentration': {'base_restaking': {'leader': 'EigenLayer (EigenCloud)',
                                      'leader_share_pct': 94.28,
                                      'top3_share_pct': 100.0,
                                      'hhi': 8920.0,
                                      'hhi_label': 'highly_concentrated',
                                      'risk': 'elevated',
                                      'total_tvl_usd': 3401678218.0,
                                      'tvl_weighted_change_7d_pct': 9.72},
                   'liquid_restaking': {'leader': 'Ether.fi',
                                        'leader_share_pct': 84.74,
                                        'top3_share_pct': 98.5,
                                        'hhi': 7326.0,
                                        'hhi_label': 'highly_concentrated',
                                        'risk': 'elevated',
                                        'total_tvl_usd': 3569350601.0,
                                        'tvl_weighted_change_7d_pct': 9.94}},
 'lrt_pegs': [{'token': 'weETH',
               'issuer': 'ether.fi',
               'address': '0xCd5fE23C85820F7B72D0926FC9b05b43E359b7ee',
               'price_usd': 1703.6972,
               'market_ratio_vs_eth': 1.1062,
               'market_premium_vs_1_eth_bps': 1062.0,
               'canonical_redemption_rate_eth': 1.111317,
               'canonical_rate_method': 'weETH.getRate()',
               'discount_premium_vs_redemption_bps': -46.04,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'discount_depeg_watch',
               'apy_pct': 2.854,
               'apy_base_pct': 2.854,
               'apy_reward_pct': 0.0,
               'apy_mean_30d_pct': 2.675,
               'apy_spread_vs_lido_steth_bps': 54.0,
               'apy_source_pool': {'project': 'ether.fi-stake',
                                   'symbol': 'WEETH',
                                   'pool_id': '46bd2bdf-6d92-4066-b482-e885ee172264'}},
              {'token': 'ezETH',
               'issuer': 'Renzo',
               'address': '0xbf5495Efe5DB9ce00f80364C8B423567e58d2110',
               'price_usd': 1664.332,
               'market_ratio_vs_eth': 1.08064,
               'market_premium_vs_1_eth_bps': 806.4,
               'canonical_redemption_rate_eth': 1.092361,
               'canonical_rate_method': 'Renzo RestakeManager.calculateTVLs() totalTVL / ezETH.totalSupply()',
               'discount_premium_vs_redemption_bps': -107.3,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'discount_depeg_watch',
               'apy_pct': 2.835,
               'apy_base_pct': 2.835,
               'apy_reward_pct': None,
               'apy_mean_30d_pct': 2.302,
               'apy_spread_vs_lido_steth_bps': 52.1,
               'apy_source_pool': {'project': 'renzo',
                                   'symbol': 'EZETH',
                                   'pool_id': 'e28e32b5-e356-41d9-8dc7-a376ece56619'}},
              {'token': 'rsETH',
               'issuer': 'Kelp DAO',
               'address': '0xA1290d69c65A6Fe4DF752f95823fae25cB99e5A7',
               'price_usd': 1661.2703,
               'market_ratio_vs_eth': 1.078652,
               'market_premium_vs_1_eth_bps': 786.52,
               'canonical_redemption_rate_eth': 1.087552,
               'canonical_rate_method': 'Kelp LRTOracle.rsETHPrice()',
               'discount_premium_vs_redemption_bps': -81.83,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'discount_depeg_watch',
               'apy_pct': 3.59,
               'apy_base_pct': 3.59,
               'apy_reward_pct': None,
               'apy_mean_30d_pct': 2.698,
               'apy_spread_vs_lido_steth_bps': 127.6,
               'apy_source_pool': {'project': 'kelp',
                                   'symbol': 'RSETH',
                                   'pool_id': '33c732f6-a78d-41da-af5b-ccd9fa5e52d5'}},
              {'token': 'pufETH',
               'issuer': 'Puffer',
               'address': '0xD9A442856C234a39a81a089C06451EBAa4306a72',
               'price_usd': 1672.0101,
               'market_ratio_vs_eth': 1.085626,
               'market_premium_vs_1_eth_bps': 856.26,
               'canonical_redemption_rate_eth': 1.08993,
               'canonical_rate_method': 'pufETH.convertToAssets(1e18)',
               'discount_premium_vs_redemption_bps': -39.49,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'discount_depeg_watch',
               'apy_pct': 2.597,
               'apy_base_pct': 2.513,
               'apy_reward_pct': 0.084,
               'apy_mean_30d_pct': 2.381,
               'apy_spread_vs_lido_steth_bps': 28.3,
               'apy_source_pool': {'project': 'puffer-stake',
                                   'symbol': 'PUFETH',
                                   'pool_id': 'bac6982a-f344-42f7-9af4-a9882f4a77f0'}},
              {'token': 'rswETH',
               'issuer': 'Swell',
               'address': '0xFAe103DC9cf190eD75350761e95403b7b8aFa6c0',
               'price_usd': 1664.127,
               'market_ratio_vs_eth': 1.080507,
               'market_premium_vs_1_eth_bps': 805.07,
               'canonical_redemption_rate_eth': 1.085144,
               'canonical_rate_method': 'rswETH.getRate()',
               'discount_premium_vs_redemption_bps': -42.73,
               'peg_basis': 'market ratio vs canonical on-chain redemption rate',
               'flag': 'discount_depeg_watch',
               'apy_pct': 1.859,
               'apy_base_pct': 1.859,
               'apy_reward_pct': None,
               'apy_mean_30d_pct': 1.115,
               'apy_spread_vs_lido_steth_bps': -45.5,
               'apy_source_pool': {'project': 'swell-liquid-restaking',
                                   'symbol': 'RSWETH',
                                   'pool_id': 'eff9b43c-a80d-4bfc-9f9e-55e02a8ef619'}}],
 'base_restaking_shares': [{'protocol': 'EigenLayer (EigenCloud)',
                            'market_share_pct': 94.28,
                            'tvl_usd': 3207063150.0,
                            'tvl_change_7d_pct': 9.56},
                           {'protocol': 'Symbiotic',
                            'market_share_pct': 5.62,
                            'tvl_usd': 191049003.0,
                            'tvl_change_7d_pct': 12.56},
                           {'protocol': 'Karak (OpenGDP Shared Security)',
                            'market_share_pct': 0.1,
                            'tvl_usd': 3566065.0,
                            'tvl_change_7d_pct': 5.02}],
 'liquid_restaking_shares': [{'protocol': 'Ether.fi',
                              'market_share_pct': 84.74,
                              'tvl_usd': 3024843330.0,
                              'tvl_change_7d_pct': 10.21},
                             {'protocol': 'Kelp DAO',
                              'market_share_pct': 11.88,
                              'tvl_usd': 424027345.0,
                              'tvl_change_7d_pct': 8.27},
                             {'protocol': 'Renzo',
                              'market_share_pct': 1.88,
                              'tvl_usd': 67053133.0,
                              'tvl_change_7d_pct': 9.11},
                             {'protocol': 'Swell',
                              'market_share_pct': 0.47,
                              'tvl_usd': 16795745.0,
                              'tvl_change_7d_pct': 9.1},
                             {'protocol': 'Bedrock',
                              'market_share_pct': 0.44,
                              'tvl_usd': 15615035.0,
                              'tvl_change_7d_pct': 9.78},
                             {'protocol': 'Puffer',
                              'market_share_pct': 0.34,
                              'tvl_usd': 12287433.0,
                              'tvl_change_7d_pct': 9.79},
                             {'protocol': 'Mellow',
                              'market_share_pct': 0.24,
                              'tvl_usd': 8728580.0,
                              'tvl_change_7d_pct': 5.34}],
 'eth_price_usd': 1540.1351,
 'agent_brief': 'Largest LRT deviation vs canonical redemption is ezETH at -107.3 bps. 5 LRT(s) exceed the ±20 bps '
                'depeg-watch band: ezETH (-107.3 bps), rsETH (-81.8 bps), weETH (-46.0 bps), rswETH (-42.7 bps), '
                'pufETH (-39.5 bps). LRT yield spread vs Lido stETH (2.314% APY) ranges from rswETH -45.5 bps to rsETH '
                '+127.6 bps. Base restaking: EigenLayer (EigenCloud) leads with 94.28% share, HHI 8920 '
                '(highly_concentrated), concentration risk elevated. Liquid restaking: Ether.fi leads with 84.74% '
                'share, HHI 7326 (highly_concentrated), concentration risk elevated. Informational only; not financial '
                'advice.'}

PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/restaking-tvl-share": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need DeFi restaking market structure: live TVL (USD), 1d/7d growth, chain breakdown and market share "
            "for base restaking protocols (EigenLayer, Symbiotic, Karak) and top liquid restaking protocols (Ether.fi, Kelp DAO, "
            "Renzo, Puffer, Swell, Mellow, Bedrock) from DefiLlama, with HHI concentration, leader share and top-3 share computed "
            "per layer. sources_ok / upstream_errors report fallbacks. No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _TVL_EXAMPLE,
        "tags": ["ethereum", "restaking", "lrt", "tvl", "market-share"],
    },
    "/v1/lrt-pegs-yields": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need live LRT pegs and yields: USD prices and market ratio vs ETH for weETH, ezETH, rsETH, pufETH and "
            "rswETH; canonical on-chain redemption rates (eth_call); secondary-market discount/premium vs the canonical rate in "
            "bps with depeg-watch flags (>20 bps); LRT pool APYs and spread vs the Lido stETH base staking benchmark. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _PY_EXAMPLE,
        "tags": ["ethereum", "restaking", "lrt", "pegs", "yields"],
    },
    "/v1/restaking-risk-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a restaking risk call: structured agent brief flagging LRT depeg opportunities (discount/premium "
            "> 20 bps vs canonical redemption rate), LRT yield spreads vs base ETH staking (Lido stETH), base restaking and LRT "
            "concentration risk (HHI + leader share), a regime label, and a concise agent_brief paragraph. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _NO_PARAMS,
        "output_example": _BR_EXAMPLE,
        "tags": ["ethereum", "restaking", "lrt", "risk", "brief", "agent"],
    },
}


# --- Milestone #45: Celo Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples below are trimmed snapshots (lists capped, featured stablecoins as supply USD, pool rows slimmed)
# so each Bazaar extension stays under PayAI's discovery size limit; the live paid responses are unchanged and return full lists.
_CELO_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}

_CELO_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T10:28:33+00:00',
 'chain': 'Celo',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'celo_chain': {'celo_tvl_usd': 11002979.66,
                'global_tvl_rank': 61,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60540401154.04,
                'share_of_all_defi_tvl_pct': 0.018,
                'chains_ranked_above': [{'chain': 'Strato Chain', 'tvl_usd': 12817399.3},
                                        {'chain': 'Injective', 'tvl_usd': 12442274.07}],
                'chains_ranked_below': [{'chain': 'Immutable zkEVM', 'tvl_usd': 10705998.8},
                                        {'chain': 'MultiversX', 'tvl_usd': 9995451.05}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33187380988.56},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4130404226.48},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4091521061.37}]},
 'celo_defi': {'celo_defi_protocols_count': 44,
               'sum_celo_defi_protocol_tvl_usd': 12950005.88,
               'top_protocols': [{'rank': 1,
                                  'protocol': 'Uniswap V3',
                                  'slug': 'uniswap-v3',
                                  'category': 'Dexs',
                                  'parent_protocol': 'parent#uniswap',
                                  'celo_tvl_usd': 3145012.21,
                                  'share_of_celo_defi_pct': 24.29,
                                  'tvl_change_1d_pct': 0.74,
                                  'tvl_change_7d_pct': 7.17,
                                  'overlaps_underlying': False},
                                 {'rank': 2,
                                  'protocol': 'Aave V3',
                                  'slug': 'aave-v3',
                                  'category': 'Lending',
                                  'parent_protocol': 'parent#aave',
                                  'celo_tvl_usd': 2306344.28,
                                  'share_of_celo_defi_pct': 17.81,
                                  'tvl_change_1d_pct': 2.09,
                                  'tvl_change_7d_pct': 7.51,
                                  'overlaps_underlying': False},
                                 {'rank': 3,
                                  'protocol': 'Mento V2',
                                  'slug': 'mento-v2',
                                  'category': 'Algo-Stables',
                                  'parent_protocol': 'parent#mento',
                                  'celo_tvl_usd': 916691.65,
                                  'share_of_celo_defi_pct': 7.08,
                                  'tvl_change_1d_pct': 100.97,
                                  'tvl_change_7d_pct': 96.38,
                                  'overlaps_underlying': False},
                                 {'rank': 4,
                                  'protocol': 'Textile FX',
                                  'slug': 'textile-fx',
                                  'category': 'Dexs',
                                  'parent_protocol': None,
                                  'celo_tvl_usd': 861970.18,
                                  'share_of_celo_defi_pct': 6.66,
                                  'tvl_change_1d_pct': 1.1,
                                  'tvl_change_7d_pct': 7.39,
                                  'overlaps_underlying': False}],
               'concentration': {'hhi': 1180.0,
                                 'hhi_label': 'unconcentrated',
                                 'top3_share_pct': 49.17,
                                 'leader': 'Uniswap V3',
                                 'leader_share_pct': 24.29,
                                 'basis': 'share of summed Celo TVL across DeFi protocols (excludes CEX/Bridge '
                                          'categories)'},
               'tvl_weighted_change_1d_pct': 8.29,
               'tvl_weighted_change_7d_pct': 10.8,
               'change_note': 'DefiLlama change_1d/change_7d are protocol-wide (% across all chains), used as a '
                              'momentum proxy.',
               'category_breakdown': [{'category': 'Dexs', 'celo_tvl_usd': 6541629.83, 'share_pct': 50.51},
                                      {'category': 'Lending', 'celo_tvl_usd': 3477288.84, 'share_pct': 26.85},
                                      {'category': 'Algo-Stables', 'celo_tvl_usd': 916691.65, 'share_pct': 7.08},
                                      {'category': 'Liquid Staking', 'celo_tvl_usd': 799473.12, 'share_pct': 6.17}],
               'non_defi_context': [{'protocol': 'Binance CEX', 'category': 'CEX', 'celo_tvl_usd': 47852793.3},
                                    {'protocol': 'Bybit', 'category': 'CEX', 'celo_tvl_usd': 4514307.92},
                                    {'protocol': 'Gate', 'category': 'CEX', 'celo_tvl_usd': 594973.04}]},
 'summary': 'Celo chain TVL is $11.0M, rank #61 of 426 chains (0.018% of all-chain DeFi TVL). Top Celo DeFi protocols: '
            'Uniswap V3 $3.1M, Aave V3 $2.3M, Mento V2 $916.7k. Top-3 share 49.17%, HHI 1180.0 (unconcentrated); '
            'TVL-weighted protocol change +8.29% 1d / +10.80% 7d.'}

_CELO_YS_EXAMPLE: dict = {'as_of': '2026-12-24T10:28:34+00:00',
 'chain': 'Celo',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'celo_stablecoins': {'total_celo_stablecoin_supply_usd': 119235835.83,
                      'total_change_1d_pct': 0.17,
                      'total_change_7d_pct': -0.45,
                      'total_change_30d_pct': -3.51,
                      'net_flow_1d_usd': 203474.43,
                      'net_flow_7d_usd': -543127.48,
                      'net_flow_30d_usd': -4334691.38,
                      'usd_pegged_supply_usd': 105497751.95,
                      'stablecoins_tracked': 22,
                      'usdm_cusd_dominance_pct': 10.66,
                      'eurm_ceur_dominance_pct': 1.39,
                      'usdc_dominance_pct': 11.58,
                      'usdt_dominance_pct': 66.12,
                      'brla_dominance_pct': 9.73,
                      'dominance_note': 'Shares of total Celo stablecoin supply (USD value, incl. non-USD pegs such as '
                                        'Mento FX stables and BRLA). USDC includes USDC.e (bridged) if listed '
                                        'separately; USDT includes USDT0 if listed separately. Mento Dollar (cUSD) is '
                                        'listed as USDm and Mento Euro (cEUR) as EURm by DefiLlama.',
                      'featured': {'USDT': 78839768.81,
                                   'USDC': 13804085.45,
                                   'USDM': 12714612.14,
                                   'EURM': 1658876.82,
                                   'BRLA': 11598603.81,
                                   'WBRL': 115468.16},
                      'top_stablecoins': [{'symbol': 'USDT',
                                           'name': 'Tether',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.99894,
                                           'supply_usd': 78839768.81,
                                           'share_pct': 66.12,
                                           'change_1d_pct': 0.0,
                                           'change_7d_pct': 0.0,
                                           'change_30d_pct': -5.96},
                                          {'symbol': 'USDC',
                                           'name': 'USD Coin',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9998240325,
                                           'supply_usd': 13804085.45,
                                           'share_pct': 11.58,
                                           'change_1d_pct': -0.09,
                                           'change_7d_pct': -9.69,
                                           'change_30d_pct': -15.5},
                                          {'symbol': 'USDm',
                                           'name': 'Mento Dollar',
                                           'peg_type': 'peggedUSD',
                                           'price_usd': 0.9976893987109486,
                                           'supply_usd': 12714612.14,
                                           'share_pct': 10.66,
                                           'change_1d_pct': -0.06,
                                           'change_7d_pct': -0.37,
                                           'change_30d_pct': -3.15},
                                          {'symbol': 'BRLA',
                                           'name': 'BRLA Digital',
                                           'peg_type': 'peggedREAL',
                                           'price_usd': 0.17517497438068463,
                                           'supply_usd': 11598603.81,
                                           'share_pct': 9.73,
                                           'change_1d_pct': 0.94,
                                           'change_7d_pct': 5.22,
                                           'change_30d_pct': 40.2}],
                      'valuation_note': 'Non-USD pegs converted to USD with DefiLlama stablecoin prices.'},
 'celo_yields': {'min_pool_tvl_usd': 1000000.0,
                 'celo_pools_total': 54,
                 'celo_pools_above_min_tvl': 2,
                 'celo_pools_below_min_tvl': 52,
                 'largest_celo_pools_any_tvl': [{'project': 'frax',
                                                 'symbol': 'SFRXUSD',
                                                 'pool_meta': None,
                                                 'tvl_usd': 2958594.0,
                                                 'apy_pct': 4.9,
                                                 'apy_mean_30d_pct': 4.9,
                                                 'stablecoin': True},
                                                {'project': 'aave-v3',
                                                 'symbol': 'USD₮',
                                                 'pool_meta': None,
                                                 'tvl_usd': 1087804.0,
                                                 'apy_pct': 7.62,
                                                 'apy_mean_30d_pct': 5.307,
                                                 'stablecoin': True},
                                                {'project': 'aave-v3',
                                                 'symbol': 'WETH',
                                                 'pool_meta': None,
                                                 'tvl_usd': 988872.0,
                                                 'apy_pct': 2.847,
                                                 'apy_mean_30d_pct': 2.086,
                                                 'stablecoin': False}],
                 'min_tvl_note': 'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects use pools with TVL >= $1M; '
                                 'largest_celo_pools_any_tvl lists the biggest Celo pools regardless of size.',
                 'top_pools_by_tvl': [{'project': 'frax',
                                       'symbol': 'SFRXUSD',
                                       'pool_meta': None,
                                       'tvl_usd': 2958594.0,
                                       'apy_pct': 4.9,
                                       'apy_mean_30d_pct': 4.9,
                                       'stablecoin': True},
                                      {'project': 'aave-v3',
                                       'symbol': 'USD₮',
                                       'pool_meta': None,
                                       'tvl_usd': 1087804.0,
                                       'apy_pct': 7.62,
                                       'apy_mean_30d_pct': 5.307,
                                       'stablecoin': True}],
                 'top_stablecoin_pools_by_apy': [{'project': 'aave-v3',
                                                  'symbol': 'USD₮',
                                                  'pool_meta': None,
                                                  'tvl_usd': 1087804.0,
                                                  'apy_pct': 7.62,
                                                  'apy_mean_30d_pct': 5.307,
                                                  'stablecoin': True},
                                                 {'project': 'frax',
                                                  'symbol': 'SFRXUSD',
                                                  'pool_meta': None,
                                                  'tvl_usd': 2958594.0,
                                                  'apy_pct': 4.9,
                                                  'apy_mean_30d_pct': 4.9,
                                                  'stablecoin': True}],
                 'tvl_weighted_stablecoin_apy_pct': 5.631,
                 'best_stablecoin_pool': {'project': 'aave-v3',
                                          'symbol': 'USD₮',
                                          'pool_meta': None,
                                          'tvl_usd': 1087804.0,
                                          'apy_pct': 7.62,
                                          'apy_mean_30d_pct': 5.307,
                                          'stablecoin': True},
                 'projects': [{'project': 'frax',
                               'pools_above_min_tvl': 1,
                               'tvl_usd': 2958594.0,
                               'best_stable_apy_pct': 4.9},
                              {'project': 'aave-v3',
                               'pools_above_min_tvl': 1,
                               'tvl_usd': 1087804.0,
                               'best_stable_apy_pct': 7.62}]},
 'summary': 'Celo stablecoin supply $119.2M (+0.17% 1d, -0.45% 7d, -3.51% 30d; 7d net flow $-543.1k); USDT dominance '
            '66.12%, USDC dominance 11.58%, USDm (cUSD) dominance 10.66%, EURm (cEUR) dominance 1.39%, BRLA dominance '
            '9.73%. Featured: USDT $78.8M, USDC $13.8M, USDM $12.7M, EURM $1.7M, BRLA $11.6M, WBRL $115.5k, GBPM '
            '$121.0k, VGBP $187.8k, USDGLO $119.0k, SBC $20.3k, VCHF $18.3k, CNGN $264.00, KESM $517.77. 2 Celo pools '
            'with TVL >= $1M; TVL-weighted stablecoin APY 5.631%; best stablecoin pool aave-v3 USD₮ at 7.62% APY '
            '($1.1M).'}

_CELO_BR_EXAMPLE: dict = {'as_of': '2026-12-24T10:28:34+00:00',
 'chain': 'Celo',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'neutral',
                   'stablecoin_supply_usd': 119235835.83,
                   'stablecoin_change_1d_pct': 0.17,
                   'stablecoin_change_7d_pct': -0.45,
                   'stablecoin_change_30d_pct': -3.51,
                   'net_flow_7d_usd': -543127.48,
                   'protocol_tvl_weighted_change_7d_pct': 10.8,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'celo_chain': {'celo_tvl_usd': 11002979.66,
                'global_tvl_rank': 61,
                'chains_ranked': 426,
                'all_chains_tvl_usd': 60540401154.04,
                'share_of_all_defi_tvl_pct': 0.018,
                'chains_ranked_above': [{'chain': 'Strato Chain', 'tvl_usd': 12817399.3},
                                        {'chain': 'Injective', 'tvl_usd': 12442274.07}],
                'chains_ranked_below': [{'chain': 'Immutable zkEVM', 'tvl_usd': 10705998.8},
                                        {'chain': 'MultiversX', 'tvl_usd': 9995451.05}],
                'top5_chains': [{'rank': 1, 'chain': 'Ethereum', 'tvl_usd': 33187380988.56},
                                {'rank': 2, 'chain': 'Base', 'tvl_usd': 4130404226.48},
                                {'rank': 3, 'chain': 'Solana', 'tvl_usd': 4091521061.37}]},
 'top_protocols': {'leader': 'Uniswap V3',
                   'leader_share_pct': 24.29,
                   'top3_share_pct': 49.17,
                   'hhi': 1180.0,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'Uniswap V3',
                             'category': 'Dexs',
                             'celo_tvl_usd': 3145012.21,
                             'share_of_celo_defi_pct': 24.29,
                             'tvl_change_1d_pct': 0.74,
                             'tvl_change_7d_pct': 7.17},
                            {'protocol': 'Aave V3',
                             'category': 'Lending',
                             'celo_tvl_usd': 2306344.28,
                             'share_of_celo_defi_pct': 17.81,
                             'tvl_change_1d_pct': 2.09,
                             'tvl_change_7d_pct': 7.51},
                            {'protocol': 'Mento V2',
                             'category': 'Algo-Stables',
                             'celo_tvl_usd': 916691.65,
                             'share_of_celo_defi_pct': 7.08,
                             'tvl_change_1d_pct': 100.97,
                             'tvl_change_7d_pct': 96.38}]},
 'stablecoins': {'total_celo_stablecoin_supply_usd': 119235835.83,
                 'total_change_1d_pct': 0.17,
                 'total_change_7d_pct': -0.45,
                 'total_change_30d_pct': -3.51,
                 'net_flow_7d_usd': -543127.48,
                 'usdt_dominance_pct': 66.12,
                 'usdc_dominance_pct': 11.58,
                 'usdm_cusd_dominance_pct': 10.66,
                 'eurm_ceur_dominance_pct': 1.39,
                 'brla_dominance_pct': 9.73,
                 'featured': {'USDT': 78839768.81,
                              'USDC': 13804085.45,
                              'USDM': 12714612.14,
                              'EURM': 1658876.82,
                              'BRLA': 11598603.81,
                              'WBRL': 115468.16}},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': 5.631,
                'best_stablecoin_pool': {'project': 'aave-v3',
                                         'symbol': 'USD₮',
                                         'pool_meta': None,
                                         'tvl_usd': 1087804.0,
                                         'apy_pct': 7.62,
                                         'apy_mean_30d_pct': 5.307,
                                         'stablecoin': True},
                'top_stablecoin_pools_by_apy': [{'project': 'aave-v3',
                                                 'symbol': 'USD₮',
                                                 'pool_meta': None,
                                                 'tvl_usd': 1087804.0,
                                                 'apy_pct': 7.62,
                                                 'apy_mean_30d_pct': 5.307,
                                                 'stablecoin': True},
                                                {'project': 'frax',
                                                 'symbol': 'SFRXUSD',
                                                 'pool_meta': None,
                                                 'tvl_usd': 2958594.0,
                                                 'apy_pct': 4.9,
                                                 'apy_mean_30d_pct': 4.9,
                                                 'stablecoin': True}],
                'top_pools_by_tvl': [{'project': 'frax',
                                      'symbol': 'SFRXUSD',
                                      'pool_meta': None,
                                      'tvl_usd': 2958594.0,
                                      'apy_pct': 4.9,
                                      'apy_mean_30d_pct': 4.9,
                                      'stablecoin': True},
                                     {'project': 'aave-v3',
                                      'symbol': 'USD₮',
                                      'pool_meta': None,
                                      'tvl_usd': 1087804.0,
                                      'apy_pct': 7.62,
                                      'apy_mean_30d_pct': 5.307,
                                      'stablecoin': True}],
                'largest_celo_pools_any_tvl': [{'project': 'frax',
                                                'symbol': 'SFRXUSD',
                                                'pool_meta': None,
                                                'tvl_usd': 2958594.0,
                                                'apy_pct': 4.9,
                                                'apy_mean_30d_pct': 4.9,
                                                'stablecoin': True},
                                               {'project': 'aave-v3',
                                                'symbol': 'USD₮',
                                                'pool_meta': None,
                                                'tvl_usd': 1087804.0,
                                                'apy_pct': 7.62,
                                                'apy_mean_30d_pct': 5.307,
                                                'stablecoin': True}]},
 'agent_brief': 'Celo holds $11.0M TVL, #61 among 426 chains (0.018% of all DeFi TVL). Celo stablecoin supply is '
                '$119.2M (+0.17% 1d, -0.45% 7d), signalling neutral; USDT dominance 66.12%, USDC dominance 11.58%, '
                'USDm (cUSD) dominance 10.66%, EURm (cEUR) dominance 1.39%. Uniswap V3 leads Celo DeFi with 24.29% '
                'share (top-3 49.17%, HHI 1180.0, unconcentrated). TVL-weighted Celo stablecoin APY is 5.631%, with '
                'aave-v3 USD₮ best at 7.62% ($1.1M TVL). Informational only; not financial advice.'}


CELO_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/celo-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Celo ecosystem size and structure: live Celo chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Celo DeFi protocols by Celo TVL (Uniswap V3, Aave V3, "
            "Mento V2, Textile FX, stCELO and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report upstream status, "
            "with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _CELO_NO_PARAMS,
        "output_example": _CELO_TVL_EXAMPLE,
        "tags": ["celo", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/celo-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Celo stablecoin flows and yields: live Celo stablecoin supply breakdown (USDT, USDC, "
            "USDm/cUSD, EURm/cEUR, BRLA and Mento FX stables) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and "
            "USDT/USDC/cUSD/cEUR dominance; top Celo DeFi yield pools (Frax, Aave V3, Uniswap V3, Moola and others; "
            "TVL >= $1M plus the largest Celo pools of any size) by TVL and top stablecoin pools by APY, TVL-weighted stablecoin APY and per-project rollups. "
            "No query parameters required"
        ),
        "input": {},
        "schema": _CELO_NO_PARAMS,
        "output_example": _CELO_YS_EXAMPLE,
        "tags": ["celo", "stablecoins", "yields", "apy", "cusd", "mento"],
    },
    "/v1/celo-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Celo ecosystem call: structured agent brief combining the Celo capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply and "
            "USDT/USDC/cUSD/cEUR dominance, and top Celo yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _CELO_NO_PARAMS,
        "output_example": _CELO_BR_EXAMPLE,
        "tags": ["celo", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**PRODUCTS, **CELO_PRODUCTS}

# --- Milestone #65: Taiko Ecosystem TVL, Stablecoin Flows & Yield Intel (mounted on this service) ---
# Discovery examples are live snapshots taken 2026-12-24, trimmed (fewer list rows, verbose note fields
# omitted) to stay well under PayAI's 5KB output.example limit; live responses return the full lists and fields.
# DefiLlama chain key is "Taiko" on all 4 sources (/v2/chains, protocols chainTvls, stablecoins, yields).
# DefiLlama yields /pools lists only small Taiko pools (below the $1M min TVL), so largest_taiko_pools_any_tvl is used.
_TAIKO_NO_PARAMS = {"properties": {}, "description": "No query parameters required"}
_TAIKO_TVL_EXAMPLE: dict = {'as_of': '2026-12-24T14:44:05+00:00',
 'chain': 'Taiko',
 'sources_ok': ['chains', 'protocols'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'taiko_chain': {'taiko_tvl_usd': 130000.97,
                 'global_tvl_rank': 167,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60678444387.86,
                 'share_of_all_defi_tvl_pct': 0.0,
                 'chains_ranked_above': [{'chain': 'Oasis Sapphire', 'tvl_usd': 151948.63},
                                         {'chain': 'VeChain', 'tvl_usd': 142574.42}],
                 'chains_ranked_below': [{'chain': 'Oasys', 'tvl_usd': 128394.74},
                                         {'chain': 'XO', 'tvl_usd': 126545.91}],
                 'chains_with_positive_tvl': 276,
                 'rank_note': None},
 'taiko_defi': {'taiko_defi_protocols_count': 35,
                'taiko_protocols_listed_by_defillama': 48,
                'data_note': None,
                'sum_taiko_defi_protocol_tvl_usd': 130375.81,
                'top_protocols': [{'rank': 1,
                                   'protocol': 'iZiSwap',
                                   'category': 'Dexs',
                                   'taiko_tvl_usd': 37825.95,
                                   'share_of_taiko_defi_pct': 29.01,
                                   'tvl_change_1d_pct': 2.38,
                                   'tvl_change_7d_pct': 4.91},
                                  {'rank': 2,
                                   'protocol': 'Taiko Swap',
                                   'category': 'Dexs',
                                   'taiko_tvl_usd': 17332.58,
                                   'share_of_taiko_defi_pct': 13.29,
                                   'tvl_change_1d_pct': 0.92,
                                   'tvl_change_7d_pct': 1.31},
                                  {'rank': 3,
                                   'protocol': 'Ritsu Protocol',
                                   'category': 'Dexs',
                                   'taiko_tvl_usd': 14038.52,
                                   'share_of_taiko_defi_pct': 10.77,
                                   'tvl_change_1d_pct': 0.85,
                                   'tvl_change_7d_pct': 1.3},
                                  {'rank': 4,
                                   'protocol': 'Symbiosis',
                                   'category': 'Cross Chain Bridge',
                                   'taiko_tvl_usd': 14036.23,
                                   'share_of_taiko_defi_pct': 10.77,
                                   'tvl_change_1d_pct': -1.11,
                                   'tvl_change_7d_pct': -2.42},
                                  {'rank': 5,
                                   'protocol': 'Hana Finance',
                                   'category': 'Lending',
                                   'taiko_tvl_usd': 12579.74,
                                   'share_of_taiko_defi_pct': 9.65,
                                   'tvl_change_1d_pct': 0.0,
                                   'tvl_change_7d_pct': 1.53}],
                'concentration': {'hhi': 1452.1,
                                  'hhi_label': 'unconcentrated',
                                  'top3_share_pct': 53.08,
                                  'leader': 'iZiSwap',
                                  'leader_share_pct': 29.01,
                                  'basis': 'share of summed Taiko TVL across DeFi protocols (excludes '
                                           'CEX/Bridge categories)'},
                'tvl_weighted_change_1d_pct': 1.38,
                'tvl_weighted_change_7d_pct': 4.02,
                'category_breakdown': [{'category': 'Dexs', 'taiko_tvl_usd': 96802.29, 'share_pct': 74.25},
                                       {'category': 'Cross Chain Bridge',
                                        'taiko_tvl_usd': 17994.05,
                                        'share_pct': 13.8},
                                       {'category': 'Lending', 'taiko_tvl_usd': 14983.93, 'share_pct': 11.49},
                                       {'category': 'Liquidity Manager',
                                        'taiko_tvl_usd': 348.85,
                                        'share_pct': 0.27}],
                'non_defi_context': [{'protocol': 'Gate', 'category': 'CEX', 'taiko_tvl_usd': 83555.58},
                                     {'protocol': 'Bybit', 'category': 'CEX', 'taiko_tvl_usd': 72400.89},
                                     {'protocol': 'KuCoin', 'category': 'CEX', 'taiko_tvl_usd': 8476.35}]},
 'summary': 'Taiko chain TVL is $130.0k, rank #167 of 426 chains (0.0% of all-chain DeFi TVL). Top Taiko '
            'DeFi protocols: iZiSwap $37.8k, Taiko Swap $17.3k, Ritsu Protocol $14.0k. Top-3 share 53.08%, '
            'HHI 1452.1 (unconcentrated); TVL-weighted protocol change +1.38% 1d / +4.02% 7d.'}

_TAIKO_YS_EXAMPLE: dict = {'as_of': '2026-12-24T14:44:06+00:00',
 'chain': 'Taiko',
 'sources_ok': ['stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'taiko_stablecoins': {'total_taiko_stablecoin_supply_usd': 763325.8,
                       'total_change_1d_pct': 0.0,
                       'total_change_7d_pct': -0.75,
                       'total_change_30d_pct': -3.24,
                       'net_flow_1d_usd': 0.0,
                       'net_flow_7d_usd': -5765.67,
                       'net_flow_30d_usd': -25543.7,
                       'usd_pegged_supply_usd': 763325.8,
                       'stablecoins_tracked': 5,
                       'usde_dominance_pct': 0.0,
                       'usdc_dominance_pct': 25.7,
                       'usdt_dominance_pct': 4.38,
                       'dai_dominance_pct': 0.0,
                       'frax_dominance_pct': 0.0,
                       'usdg_dominance_pct': 0.0,
                       'pyusd_dominance_pct': 0.0,
                       'usdsc_dominance_pct': 0.0,
                       'taiko_stablecoins_listed_by_defillama': 5,
                       'featured': {'USDA': {'supply_usd': 533333.57, 'change_7d_pct': 0.0},
                                    'USDC': {'supply_usd': 196138.72, 'change_7d_pct': -2.83},
                                    'USDT': {'supply_usd': 33418.25, 'change_7d_pct': -0.15},
                                    'DAI': {'supply_usd': 27.23, 'change_7d_pct': 0.0}},
                       'unpriced_stablecoins': [],
                       'no_price_stablecoins': [{'symbol': 'USDA',
                                                 'supply_usd_at_peg': 533333.57,
                                                 'share_pct': 69.87}],
                       'depegged_stablecoins': [],
                       'priced_stablecoin_supply_usd': 229992.23,
                       'top_stablecoins': [{'symbol': 'USDA',
                                            'price_usd': None,
                                            'supply_usd': 533333.57,
                                            'share_pct': 69.87,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': 0.0,
                                            'change_30d_pct': 0.0},
                                           {'symbol': 'USDC',
                                            'price_usd': 0.9997391705,
                                            'supply_usd': 196138.72,
                                            'share_pct': 25.7,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': -2.83,
                                            'change_30d_pct': -11.37},
                                           {'symbol': 'USDT',
                                            'price_usd': 0.99895,
                                            'supply_usd': 33418.25,
                                            'share_pct': 4.38,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': -0.15,
                                            'change_30d_pct': -1.1},
                                           {'symbol': 'crvUSD',
                                            'price_usd': 0.9966749767596373,
                                            'supply_usd': 408.03,
                                            'share_pct': 0.05,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': 0.0,
                                            'change_30d_pct': -1.72},
                                           {'symbol': 'DAI',
                                            'price_usd': 1.000116494881642,
                                            'supply_usd': 27.23,
                                            'share_pct': 0.0,
                                            'change_1d_pct': 0.0,
                                            'change_7d_pct': 0.0,
                                            'change_30d_pct': 0.0}]},
 'taiko_yields': {'min_pool_tvl_usd': 1000000.0,
                  'taiko_pools_total': 1,
                  'taiko_pools_above_min_tvl': 0,
                  'taiko_pools_below_min_tvl': 1,
                  'data_note': None,
                  'below_min_tvl_note': 'None of the 1 Taiko pools listed by DefiLlama currently has TVL >= '
                                        '$1M, so top_pools_by_tvl / top_stablecoin_pools_by_apy / projects '
                                        'are empty; see largest_taiko_pools_any_tvl.',
                  'largest_taiko_pools_any_tvl': [{'project': 'symbiosis',
                                                   'symbol': 'WETH',
                                                   'tvl_usd': 14001.0,
                                                   'apy_pct': 0.104,
                                                   'apy_base_pct': 0.104,
                                                   'apy_mean_30d_pct': 0.073,
                                                   'stablecoin': False}],
                  'top_pools_by_tvl': [],
                  'top_stablecoin_pools_by_apy': [],
                  'tvl_weighted_stablecoin_apy_pct': None,
                  'best_stablecoin_pool': None,
                  'projects': []},
 'summary': 'Taiko stablecoin supply $763.3k (+0.00% 1d, -0.75% 7d, -3.24% 30d; 7d net flow $-5.8k); USDC '
            'dominance 25.7%, USDT dominance 4.38%, DAI dominance 0.0%, FRAX dominance 0.0%. Featured: USDA '
            '$533.3k, USDC $196.1k, USDT $33.4k, DAI $27.23. 0 Taiko pools with TVL >= $1M; TVL-weighted '
            'stablecoin APY n/a. None of the 1 Taiko pools listed by DefiLlama currently has TVL >= $1M, so '
            'top_pools_by_tvl / top_stablecoin_pools_by_apy / projects are empty; see '
            'largest_taiko_pools_any_tvl. Largest: symbiosis WETH $14.0k TVL, 0.104% APY.'}

_TAIKO_BR_EXAMPLE: dict = {'as_of': '2026-12-24T14:44:06+00:00',
 'chain': 'Taiko',
 'sources_ok': ['chains', 'protocols', 'stablecoins', 'yields'],
 'upstream_errors': [],
 'stale_cache': False,
 'stale_sources': [],
 'capital_flows': {'signal': 'neutral',
                   'stablecoin_supply_usd': 763325.8,
                   'stablecoin_change_1d_pct': 0.0,
                   'stablecoin_change_7d_pct': -0.75,
                   'stablecoin_change_30d_pct': -3.24,
                   'net_flow_7d_usd': -5765.67,
                   'protocol_tvl_weighted_change_7d_pct': 4.02,
                   'rule': 'inflows if 7d stablecoin supply change > +1%, outflows if < -1%, else neutral'},
 'taiko_chain': {'taiko_tvl_usd': 130000.97,
                 'global_tvl_rank': 167,
                 'chains_ranked': 426,
                 'all_chains_tvl_usd': 60678444387.86,
                 'share_of_all_defi_tvl_pct': 0.0,
                 'chains_ranked_above': [{'chain': 'Oasis Sapphire', 'tvl_usd': 151948.63},
                                         {'chain': 'VeChain', 'tvl_usd': 142574.42}],
                 'chains_ranked_below': [{'chain': 'Oasys', 'tvl_usd': 128394.74},
                                         {'chain': 'XO', 'tvl_usd': 126545.91}],
                 'chains_with_positive_tvl': 276,
                 'rank_note': None},
 'top_protocols': {'leader': 'iZiSwap',
                   'leader_share_pct': 29.01,
                   'top3_share_pct': 53.08,
                   'hhi': 1452.1,
                   'hhi_label': 'unconcentrated',
                   'top5': [{'protocol': 'iZiSwap',
                             'category': 'Dexs',
                             'taiko_tvl_usd': 37825.95,
                             'share_of_taiko_defi_pct': 29.01,
                             'tvl_change_1d_pct': 2.38,
                             'tvl_change_7d_pct': 4.91},
                            {'protocol': 'Taiko Swap',
                             'category': 'Dexs',
                             'taiko_tvl_usd': 17332.58,
                             'share_of_taiko_defi_pct': 13.29,
                             'tvl_change_1d_pct': 0.92,
                             'tvl_change_7d_pct': 1.31},
                            {'protocol': 'Ritsu Protocol',
                             'category': 'Dexs',
                             'taiko_tvl_usd': 14038.52,
                             'share_of_taiko_defi_pct': 10.77,
                             'tvl_change_1d_pct': 0.85,
                             'tvl_change_7d_pct': 1.3},
                            {'protocol': 'Symbiosis',
                             'category': 'Cross Chain Bridge',
                             'taiko_tvl_usd': 14036.23,
                             'share_of_taiko_defi_pct': 10.77,
                             'tvl_change_1d_pct': -1.11,
                             'tvl_change_7d_pct': -2.42},
                            {'protocol': 'Hana Finance',
                             'category': 'Lending',
                             'taiko_tvl_usd': 12579.74,
                             'share_of_taiko_defi_pct': 9.65,
                             'tvl_change_1d_pct': 0.0,
                             'tvl_change_7d_pct': 1.53}]},
 'stablecoins': {'total_taiko_stablecoin_supply_usd': 763325.8,
                 'total_change_1d_pct': 0.0,
                 'total_change_7d_pct': -0.75,
                 'total_change_30d_pct': -3.24,
                 'net_flow_7d_usd': -5765.67,
                 'usdsc_dominance_pct': 0.0,
                 'usdc_dominance_pct': 25.7,
                 'usdt_dominance_pct': 4.38,
                 'dai_dominance_pct': 0.0,
                 'frax_dominance_pct': 0.0,
                 'featured': {'USDA': 533333.57, 'USDC': 196138.72, 'USDT': 33418.25, 'DAI': 27.23},
                 'unpriced_stablecoins': []},
 'top_yields': {'tvl_weighted_stablecoin_apy_pct': None,
                'best_stablecoin_pool': None,
                'top_stablecoin_pools_by_apy': [],
                'top_pools_by_tvl': [],
                'largest_taiko_pools_any_tvl': [{'project': 'symbiosis',
                                                 'symbol': 'WETH',
                                                 'tvl_usd': 14001.0,
                                                 'apy_pct': 0.104,
                                                 'stablecoin': False}]},
 'agent_brief': 'Taiko holds $130.0k TVL, #167 among 426 chains (0.0% of all DeFi TVL). Taiko stablecoin '
                'supply is $763.3k (+0.00% 1d, -0.75% 7d), signalling neutral; USDC dominance 25.7%, USDT '
                'dominance 4.38%. iZiSwap leads Taiko DeFi with 29.01% share (top-3 53.08%, HHI 1452.1, '
                'unconcentrated). No Taiko stablecoin pools with TVL >= $1M and positive APY are currently '
                'listed. Informational only; not financial advice.'}

TAIKO_PRODUCTS: dict[str, dict[str, Any]] = {
    "/v1/taiko-tvl-protocols": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Taiko ecosystem size and structure: live Taiko chain TVL, global TVL rank and "
            "share of all DeFi TVL (DefiLlama chains); top Taiko DeFi protocols by Taiko TVL (iZiSwap, Taiko Swap, "
            "Ritsu Protocol, Symbiosis, Hana Finance, Panko Finance and others) with category, 1d/7d growth and share; "
            "protocol concentration (HHI + top-3 share) and category breakdown. sources_ok / upstream_errors report "
            "upstream status, with stale-cache fallback. No query parameters required"
        ),
        "input": {},
        "schema": _TAIKO_NO_PARAMS,
        "output_example": _TAIKO_TVL_EXAMPLE,
        "tags": ["taiko", "taiko-chain", "tvl", "defi", "protocols", "ecosystem"],
    },
    "/v1/taiko-yields-stablecoins": {
        "amount": "10000",
        "usd": "0.01",
        "desc": (
            "Use when you need Taiko stablecoin flows and yields: live Taiko stablecoin supply breakdown (USDA, "
            "USDC, USDT, crvUSD, DAI) with total supply, 1d/7d/30d change, 1d/7d/30d net flows and USDC/USDT/DAI "
            "dominance; Taiko DeFi yield pools (TVL >= $1M plus largest_taiko_pools_any_tvl) by TVL and top stablecoin "
            "pools by APY, TVL-weighted stablecoin APY and per-project rollups, with data-quality flags for unpriced or "
            "depegged stablecoins. No query parameters required"
        ),
        "input": {},
        "schema": _TAIKO_NO_PARAMS,
        "output_example": _TAIKO_YS_EXAMPLE,
        "tags": ["taiko", "stablecoins", "yields", "apy", "usdc"],
    },
    "/v1/taiko-ecosystem-brief": {
        "amount": "20000",
        "usd": "0.02",
        "desc": (
            "Use when you need a Taiko ecosystem call: structured agent brief combining the Taiko capital-flow "
            "signal (inflows / outflows / neutral), TVL rank, top protocols and concentration (HHI), stablecoin supply "
            "and dominance, and Taiko yield pools, with a concise agent_brief paragraph. No query parameters required"
        ),
        "input": {},
        "schema": _TAIKO_NO_PARAMS,
        "output_example": _TAIKO_BR_EXAMPLE,
        "tags": ["taiko", "ecosystem", "brief", "capital-flows"],
    },
}

ALL_PRODUCTS = {**ALL_PRODUCTS, **TAIKO_PRODUCTS}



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


@app.get("/v1/lrt-pegs-yields")
async def v1_lrt_pegs_yields() -> JSONResponse:
    return await _guard(lrt_pegs_yields())


@app.get("/v1/restaking-tvl-share")
async def v1_restaking_tvl_share() -> JSONResponse:
    return await _guard(restaking_tvl_share())


@app.get("/v1/restaking-risk-brief")
async def v1_restaking_risk_brief() -> JSONResponse:
    return await _guard(restaking_risk_brief())


async def _run_celo(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/celo-tvl-protocols")
async def v1_celo_tvl_protocols() -> JSONResponse:
    return await _run_celo(celo_tvl_protocols())


@app.get("/v1/celo-yields-stablecoins")
async def v1_celo_yields_stablecoins() -> JSONResponse:
    return await _run_celo(celo_yields_stablecoins())


@app.get("/v1/celo-ecosystem-brief")
async def v1_celo_ecosystem_brief() -> JSONResponse:
    return await _run_celo(celo_ecosystem_brief())


async def _run_taiko(coro):
    try:
        return JSONResponse(await coro)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"upstream failure: {exc}") from exc


@app.get("/v1/taiko-tvl-protocols")
async def v1_taiko_tvl_protocols() -> JSONResponse:
    return await _run_taiko(taiko_tvl_protocols())


@app.get("/v1/taiko-yields-stablecoins")
async def v1_taiko_yields_stablecoins() -> JSONResponse:
    return await _run_taiko(taiko_yields_stablecoins())


@app.get("/v1/taiko-ecosystem-brief")
async def v1_taiko_ecosystem_brief() -> JSONResponse:
    return await _run_taiko(taiko_ecosystem_brief())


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
        "celo_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in CELO_PRODUCTS.items()},
        "taiko_ecosystem_prices": {k: {"usd": v["usd"], "atomic": v["amount"]} for k, v in TAIKO_PRODUCTS.items()},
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
            "GET /v1/lrt-pegs-yields": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/restaking-tvl-share": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/restaking-risk-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Celo Ecosystem Intel]" for path, p in CELO_PRODUCTS.items()},
            **{f"GET {path}": f"HTTP 402 -> pay {p['usd']} USDC ({p['amount']} atomic) [Taiko Ecosystem Intel]" for path, p in TAIKO_PRODUCTS.items()},
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }

