import asyncio, json
from intel import token_check, wallet_profile, gas_and_pools
U = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"
W = "0xe079a87621f74467a4b3b8411cee3a1c536245da"
async def main():
    t = await token_check(U)
    print("TOKEN", json.dumps({k: t[k] for k in ("is_contract","bytecode_size","proxy_implementation","token","verification","risk","sources_ok")}))
    print("  market", json.dumps({k: t["market"][k] for k in ("pair_count","total_liquidity_usd","total_volume_h24_usd","oldest_pair_created_at")}), "top:", (t["market"]["top_pair"] or {}).get("dex"))
    w = await wallet_profile(W)
    print("WALLET", json.dumps(w))
    g = await gas_and_pools()
    print("GAS", json.dumps({k: g[k] for k in ("block_number","gas","weth_usd_spread")}), "pools:", len(g["weth_stable_pools"]), json.dumps(g["weth_stable_pools"][:3]))
asyncio.run(main())
