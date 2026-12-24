"""Direct handler tests against live public DefiLlama / Base RPC / PayAI APIs; bypasses payment."""
import asyncio, json, subprocess, sys, time
import baseeco as B


async def main():
    B._cache.clear()
    t0 = time.time()
    a = await B.base_tvl_protocols(); json.dumps(a, allow_nan=False)
    c, d, g = a["base_chain"], a["base_defi"], a["base_network"]
    print(f"== base-tvl-protocols cold ({time.time()-t0:.2f}s) sources_ok={a['sources_ok']} errors={a['upstream_errors']}")
    print(f"   chain tvl={c['base_tvl_usd']:,.0f} rank={c['global_tvl_rank']}/{c['chains_ranked']} share={c['share_of_all_defi_tvl_pct']}%")
    print(f"   defi protocols={d['base_defi_protocols_count']} HHI={d['concentration']['hhi']} ({d['concentration']['hhi_label']}) "
          f"top3={d['concentration']['top3_share_pct']}% w1d={d['tvl_weighted_change_1d_pct']}% w7d={d['tvl_weighted_change_7d_pct']}%")
    for p in d["top_protocols"][:8]:
        print(f"     {p['rank']:2d} {p['protocol']:28s} {p['category']:22s} tvl={p['base_tvl_usd']:>15,.0f} share={p['share_of_base_defi_pct']}% "
              f"1d={p['tvl_change_1d_pct']}% 7d={p['tvl_change_7d_pct']}%")
    print(f"   categories: {[(x['category'], x['share_pct']) for x in d['category_breakdown'][:6]]}")
    print(f"   network: block={g['block_number']} gas={g['gas_price_gwei']} gwei erc20_usd={g['erc20_transfer_cost_usd']} rpc={g['rpc']} eth={g['eth_price_usd']}")
    print("   summary:", a["summary"])
    assert c["base_tvl_usd"] > 0 and c["global_tvl_rank"] >= 1 and 0 < c["share_of_all_defi_tvl_pct"] < 100
    assert d["top_protocols"] and d["concentration"]["hhi"] > 0 and d["concentration"]["top3_share_pct"]
    assert all(p["category"] not in B.NON_DEFI_CATEGORIES for p in d["top_protocols"])
    assert g["block_number"] > 0 and g["gas_price_gwei"] > 0

    t0 = time.time()
    b = await B.base_yields_stablecoins(); json.dumps(b, allow_nan=False)
    s, y = b["base_stablecoins"], b["base_yields"]
    print(f"== base-yields-stablecoins ({time.time()-t0:.2f}s) sources_ok={b['sources_ok']} errors={b['upstream_errors']}")
    print(f"   stables total={s['total_base_stablecoin_supply_usd']:,.0f} 1d={s['total_change_1d_pct']}% 7d={s['total_change_7d_pct']}% "
          f"30d={s['total_change_30d_pct']}% usdc_dom={s['usdc_dominance_pct']}% tracked={s['stablecoins_tracked']}")
    for k, v in s["featured"].items():
        print(f"     featured {k:6s} {v.get('supply_usd'):>16,.0f} {v.get('note', '')}")
    print("   top stables:", [(x["symbol"], round(x["supply_usd"] / 1e6, 1)) for x in s["top_stablecoins"][:8]])
    print(f"   pools base_total={y['base_pools_total']} >=1M={y['base_pools_above_min_tvl']} w_stable_apy={y['tvl_weighted_stablecoin_apy_pct']}%")
    for p in y["top_pools_by_tvl"][:6]:
        print(f"     {p['project']:22s} {p['symbol']:18s} tvl={p['tvl_usd']:>15,.0f} apy={p['apy_pct']}% stable={p['stablecoin']}")
    print("   top stable APY:", [(p["project"], p["symbol"], p["apy_pct"], round(p["tvl_usd"] / 1e6, 1)) for p in y["top_stablecoin_pools_by_apy"][:5]])
    print("   projects:", [(p["project"], p["pools_above_min_tvl"]) for p in y["projects"]])
    print("   summary:", b["summary"])
    assert s["total_base_stablecoin_supply_usd"] > 0 and s["featured"]["USDC"]["supply_usd"] > 0
    assert all(p["tvl_usd"] >= 1e6 for p in y["top_pools_by_tvl"])

    t0 = time.time()
    e = await B.base_ecosystem_brief(); json.dumps(e, allow_nan=False)
    print(f"== base-ecosystem-brief ({time.time()-t0:.3f}s) flows={e['capital_flows']['signal']} x402={e['x402_agent_economy']}")
    print("   brief:", e["agent_brief"])
    assert e["agent_brief"] and e["x402_agent_economy"]["payai_bazaar_indexed_resources"] > 0

    import app
    B._cache.clear()
    t0 = time.time()
    res = await asyncio.gather(app.v1_base_tvl_protocols(), app.v1_base_yields_stablecoins(), app.v1_base_ecosystem_brief())
    print(f"== cold concurrent app handlers ({time.time()-t0:.2f}s) statuses={[x.status_code for x in res]}")
    assert all(x.status_code == 200 for x in res) and time.time() - t0 < 30

    orig_rpc, orig_get = B._rpc, B._get_json

    # Base RPC fallback: mainnet.base.org down -> publicnode
    B._cache.clear()
    async def no_baseorg(url, batch):
        if "mainnet.base.org" in url:
            raise RuntimeError("simulated mainnet.base.org outage")
        return await orig_rpc(url, batch)
    B._rpc = no_baseorg
    a = await B.base_tvl_protocols()
    print(f"== mainnet.base.org down -> rpc={a['base_network']['rpc']} block={a['base_network']['block_number']} errors={a['upstream_errors']}")
    assert a["base_network"]["rpc"] == "base_rpc_publicnode" and a["upstream_errors"]
    B._rpc = orig_rpc

    # all Base RPC down -> network null, TVL still served
    B._cache.clear()
    async def rpc_down(url, batch):
        raise RuntimeError("simulated all Base RPC down")
    B._rpc = rpc_down
    a = await B.base_tvl_protocols(); e = await B.base_ecosystem_brief()
    print(f"== all Base RPC down -> network={a['base_network']} brief_network={e['base_network']} errors={len(a['upstream_errors'])} brief_ok={bool(e['agent_brief'])}")
    assert a["base_network"] is None and a["base_chain"] and e["agent_brief"]
    B._rpc = orig_rpc

    # ETH price: llama coins down -> Coinbase
    B._cache.clear()
    async def no_llama_coins(url):
        if url == B.ETH_PRICE_URL:
            raise RuntimeError("simulated llama coins outage")
        return await orig_get(url)
    B._get_json = no_llama_coins
    a = await B.base_tvl_protocols()
    print(f"== llama coins down -> eth source={a['base_network']['eth_price_source']} usd={a['base_network']['erc20_transfer_cost_usd']} errors={a['upstream_errors']}")
    assert a["base_network"]["eth_price_source"] == "coinbase"
    B._get_json = orig_get

    # protocols down (cold) -> chain TVL still served; brief degrades
    B._cache.clear()
    async def no_protocols(url):
        if url == B.PROTOCOLS_URL:
            raise RuntimeError("simulated protocols outage")
        return await orig_get(url)
    B._get_json = no_protocols
    a = await B.base_tvl_protocols(); e = await B.base_ecosystem_brief()
    print(f"== protocols down -> base_defi={a['base_defi']} chain_rank={a['base_chain']['global_tvl_rank']} brief top_protocols={e['top_protocols']} errors={a['upstream_errors']}")
    assert a["base_defi"] is None and a["base_chain"] and e["top_protocols"] is None and e["agent_brief"]
    B._get_json = orig_get

    # yields down -> stables served, yields null; brief degrades
    B._cache.clear()
    async def no_yields(url):
        if url == B.YIELDS_URL:
            raise RuntimeError("simulated yields outage")
        return await orig_get(url)
    B._get_json = no_yields
    b = await B.base_yields_stablecoins(); e = await B.base_ecosystem_brief()
    print(f"== yields down -> yields={b['base_yields']} stables_total={b['base_stablecoins']['total_base_stablecoin_supply_usd']:,.0f} brief top_yields={e['top_yields']}")
    assert b["base_yields"] is None and b["base_stablecoins"] and e["top_yields"] is None and e["agent_brief"]
    B._get_json = orig_get

    # stables down (cold) -> yields served; if both down -> 502
    B._cache.clear()
    async def no_stables(url):
        if url in (B.STABLES_URL, B.YIELDS_URL):
            raise RuntimeError("simulated stables/yields outage")
        return await orig_get(url)
    async def no_stables_only(url):
        if url == B.STABLES_URL:
            raise RuntimeError("simulated stables outage")
        return await orig_get(url)
    B._get_json = no_stables_only
    b = await B.base_yields_stablecoins()
    print(f"== stables down -> stables={b['base_stablecoins']} pools={b['base_yields']['base_pools_above_min_tvl']} errors={b['upstream_errors']}")
    assert b["base_stablecoins"] is None and b["base_yields"]
    B._cache.clear()
    B._get_json = no_stables
    try:
        await B.base_yields_stablecoins(); print("   unexpected success"); raise AssertionError
    except RuntimeError as ex:
        print("== stables+yields down (cold) -> error (502):", str(ex)[:90])
    B._get_json = orig_get

    # PayAI bazaar down -> brief still served, x402 stats null
    B._cache.clear()
    async def no_bazaar(url):
        if url == B.BAZAAR_URL:
            raise RuntimeError("simulated PayAI discovery outage")
        return await orig_get(url)
    B._get_json = no_bazaar
    e = await B.base_ecosystem_brief()
    print(f"== PayAI discovery down -> x402={e['x402_agent_economy']} errors={e['upstream_errors']} brief_ok={bool(e['agent_brief'])}")
    assert e["x402_agent_economy"] is None and e["agent_brief"]
    B._get_json = orig_get

    # chains + protocols down (cold) -> tvl route 502
    B._cache.clear()
    async def no_chain_protos(url):
        if url in (B.CHAINS_URL, B.PROTOCOLS_URL):
            raise RuntimeError("simulated chains/protocols outage")
        return await orig_get(url)
    B._get_json = no_chain_protos
    try:
        await B.base_tvl_protocols(); print("   unexpected success"); raise AssertionError
    except RuntimeError as ex:
        print("== chains+protocols down (cold) -> error (502):", str(ex)[:90])
    B._get_json = orig_get

    # stale cache served when refresh fails
    B._cache.clear()
    await asyncio.gather(B.base_tvl_protocols(), B.base_yields_stablecoins(), B.base_ecosystem_brief())
    for k in list(B._cache):
        B._cache[k] = (0.0, B._cache[k][1])
    async def all_down(*args, **kw):
        raise RuntimeError("simulated total outage")
    B._rpc = all_down; B._get_json = all_down
    a = await B.base_tvl_protocols(); b = await B.base_yields_stablecoins(); e = await B.base_ecosystem_brief()
    print(f"== refresh fails -> stale tvl={a['stale_cache']} {a['stale_sources']} yields={b['stale_cache']} {b['stale_sources']} brief={e['stale_cache']} {e['stale_sources']}")
    assert a["stale_cache"] and b["stale_cache"] and e["stale_cache"]

    # cold cache + total outage -> error
    B._cache.clear()
    for fn in (B.base_tvl_protocols, B.base_yields_stablecoins, B.base_ecosystem_brief):
        try:
            await fn(); print(f"   cold total outage {fn.__name__}: unexpected success"); raise AssertionError
        except RuntimeError as ex:
            print(f"   cold total outage {fn.__name__} -> error (502):", str(ex)[:80])
    B._rpc = orig_rpc; B._get_json = orig_get
    print("ALL HANDLER TESTS PASSED")


def cold():
    code = ("import asyncio,time,baseeco as B\n"
            "async def m():\n"
            "  t=time.time(); await asyncio.gather(B.base_tvl_protocols(), B.base_yields_stablecoins(), B.base_ecosystem_brief()); print(round(time.time()-t,2))\n"
            "asyncio.run(m())")
    print("== true cold start (fresh process, all 3 handlers):", subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip(), "s")


asyncio.run(main())
cold()
