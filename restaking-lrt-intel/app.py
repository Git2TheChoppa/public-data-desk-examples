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


@app.get("/v1/lrt-pegs-yields")
async def v1_lrt_pegs_yields() -> JSONResponse:
    return await _guard(lrt_pegs_yields())


@app.get("/v1/restaking-tvl-share")
async def v1_restaking_tvl_share() -> JSONResponse:
    return await _guard(restaking_tvl_share())


@app.get("/v1/restaking-risk-brief")
async def v1_restaking_risk_brief() -> JSONResponse:
    return await _guard(restaking_risk_brief())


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
            "GET /v1/lrt-pegs-yields": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/restaking-tvl-share": "HTTP 402 -> pay 0.01 USDC (10000 atomic)",
            "GET /v1/restaking-risk-brief": "HTTP 402 -> pay 0.02 USDC (20000 atomic)",
        },
        "pricing": {k: {"usd": v["usd"], "atomic_usdc": v["amount"]} for k, v in PRODUCTS.items()},
        "discovery": f"{base}/.well-known/x402",
    }

