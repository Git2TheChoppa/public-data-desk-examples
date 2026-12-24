"""Direct handler tests against live public DefiLlama / Ethereum RPC APIs; bypasses payment."""
import asyncio, json, subprocess, sys, time
import restaking as R


async def main():
    R._cache.clear()
    t0 = time.time()
    a = await R.restaking_tvl_share(); json.dumps(a, allow_nan=False)
    print(f"== restaking-tvl-share cold ({time.time()-t0:.2f}s) sources_ok={a['sources_ok']} errors={a['upstream_errors']}")
    for key in ("base_restaking", "liquid_restaking"):
        L = a[key]
        print(f"   [{key}] total=USD {L['total_tvl_usd']:,.0f} w1d={L['tvl_weighted_change_1d_pct']}% w7d={L['tvl_weighted_change_7d_pct']}% "
              f"leader={L['leader']} {L['leader_share_pct']}% top3={L['top3_share_pct']}% HHI={L['hhi']} ({L['hhi_label']}) missing={L['missing_protocols']}")
        for p in L["protocols"]:
            print(f"     {p['protocol']:32s} tvl={p['tvl_usd']:>15,.0f} share={p['market_share_pct']:6}% 1d={p['tvl_change_1d_pct']}% "
                  f"7d={p['tvl_change_7d_pct']}% chains={[(c['chain'], c['pct']) for c in p['chain_breakdown'][:4]]}")
        assert not L["missing_protocols"]
        assert abs(sum(p["market_share_pct"] for p in L["protocols"]) - 100) < 0.1
        assert L["hhi"] and L["top3_share_pct"]
    print("   summary:", a["summary"])
    assert {p["protocol"] for p in a["base_restaking"]["protocols"]} == {"EigenLayer (EigenCloud)", "Symbiotic", "Karak (OpenGDP Shared Security)"}
    assert {p["protocol"] for p in a["liquid_restaking"]["protocols"]} == {"Ether.fi", "Kelp DAO", "Renzo", "Puffer", "Swell", "Mellow", "Bedrock"}

    t0 = time.time()
    b = await R.lrt_pegs_yields(); json.dumps(b, allow_nan=False)
    print(f"== lrt-pegs-yields ({time.time()-t0:.2f}s) eth_usd={b['eth_price_usd']} ({b['eth_price_source']}) "
          f"rate_rpcs={b['onchain_rate_rpcs']} sources_ok={b['sources_ok']} errors={b['upstream_errors']}")
    for r in b["tokens"]:
        print(f"   {r['token']:7s} px={r['price_usd']} mkt/ETH={r['market_ratio_vs_eth']} redemption={r['canonical_redemption_rate_eth']} "
              f"({r['canonical_rate_method']}) disc={r['discount_premium_vs_redemption_bps']} bps flag={r['flag']} "
              f"apy={r['apy_pct']}% spread_vs_lido={r['apy_spread_vs_lido_steth_bps']} bps")
    print("   lido benchmark:", b["lido_steth_benchmark"], "yield_summary:", b["yield_summary"], "ezETH details:", b["onchain_rate_details"])
    print("   summary:", b["summary"])
    assert [r["token"] for r in b["tokens"]] == ["weETH", "ezETH", "rsETH", "pufETH", "rswETH"]
    assert all(r["market_ratio_vs_eth"] for r in b["tokens"])
    assert all(r["canonical_redemption_rate_eth"] for r in b["tokens"]), "all canonical rates expected live"
    assert all(1.0 < r["canonical_redemption_rate_eth"] < 1.3 for r in b["tokens"])
    assert all(r["apy_pct"] is not None for r in b["tokens"]), "all LRT APYs expected live"
    assert b["lido_steth_benchmark"] and b["lido_steth_benchmark"]["apy_pct"]

    t0 = time.time()
    c = await R.restaking_risk_brief(); json.dumps(c, allow_nan=False)
    print(f"== restaking-risk-brief ({time.time()-t0:.3f}s) regime={c['regime']} concentration_risk={c['concentration_risk']}")
    print("   depeg:", [(w["token"], w["discount_premium_vs_redemption_bps"], w["flag"]) for w in c["depeg_opportunities"]])
    print("   spreads:", c["yield_spreads_vs_lido_steth"])
    print("   concentration:", c["concentration"])
    print("   brief:", c["agent_brief"])
    assert c["regime"] in ("lrt_pegs_stable", "lrt_peg_dislocation", "lrt_discount_stress") and c["agent_brief"]
    assert c["concentration"]["base_restaking"]["hhi"] and c["concentration"]["liquid_restaking"]["hhi"]

    import app
    R._cache.clear()
    t0 = time.time()
    res = await asyncio.gather(app.v1_restaking_tvl_share(), app.v1_lrt_pegs_yields(), app.v1_restaking_risk_brief())
    print(f"== cold concurrent app handlers ({time.time()-t0:.2f}s) statuses={[x.status_code for x in res]}")
    assert all(x.status_code == 200 for x in res) and time.time() - t0 < 30

    orig_rpc, orig_get = R._rpc_call, R._get_json

    # RPC fallback: publicnode down -> cloudflare
    R._cache.clear()
    async def no_publicnode(url, method, params):
        if "publicnode" in url:
            raise RuntimeError("simulated publicnode outage")
        return await orig_rpc(url, method, params)
    R._rpc_call = no_publicnode
    b = await R.lrt_pegs_yields()
    print(f"== publicnode RPC down -> rate_rpcs={b['onchain_rate_rpcs']} rates={[r['canonical_redemption_rate_eth'] for r in b['tokens']]} errors={len(b['upstream_errors'])}")
    assert b["onchain_rate_rpcs"] == ["eth_rpc_cloudflare"] and all(r["canonical_redemption_rate_eth"] for r in b["tokens"])
    R._rpc_call = orig_rpc

    # all eth_call down -> canonical rates unavailable, market ratio still reported, flag unknown
    R._cache.clear()
    async def rpc_down(url, method, params):
        raise RuntimeError("simulated all ETH RPC down")
    R._rpc_call = rpc_down
    b = await R.lrt_pegs_yields(); c = await R.restaking_risk_brief()
    print(f"== all ETH RPC down -> canonical={[r['canonical_redemption_rate_eth'] for r in b['tokens']]} flags={[r['flag'] for r in b['tokens']]} "
          f"mkt={[r['market_ratio_vs_eth'] for r in b['tokens']]} sources_ok={b['sources_ok']} brief_ok={bool(c['agent_brief'])}")
    assert all(r["canonical_redemption_rate_eth"] is None and r["market_ratio_vs_eth"] and r["flag"] == "unknown" for r in b["tokens"])
    assert "onchain_rates" not in b["sources_ok"] and c["agent_brief"]
    R._rpc_call = orig_rpc

    # one selector fails (Kelp oracle) -> only rsETH falls back to market ratio
    R._cache.clear()
    async def no_kelp(url, method, params):
        if params and params[0].get("to", "").lower() == R.KELP_ORACLE.lower():
            raise RuntimeError("simulated Kelp oracle failure")
        return await orig_rpc(url, method, params)
    R._rpc_call = no_kelp
    b = await R.lrt_pegs_yields()
    rs = next(r for r in b["tokens"] if r["token"] == "rsETH")
    print(f"== Kelp oracle down -> rsETH canonical={rs['canonical_redemption_rate_eth']} flag={rs['flag']} "
          f"others={[r['canonical_redemption_rate_eth'] for r in b['tokens'] if r['token'] != 'rsETH']} errors={b['upstream_errors']}")
    assert rs["canonical_redemption_rate_eth"] is None and all(r["canonical_redemption_rate_eth"] for r in b["tokens"] if r["token"] != "rsETH")
    R._rpc_call = orig_rpc

    # yields down -> pegs still served, APYs null
    R._cache.clear()
    async def no_yields(url):
        if url == R.YIELDS_URL:
            raise RuntimeError("simulated yields outage")
        return await orig_get(url)
    R._get_json = no_yields
    b = await R.lrt_pegs_yields(); c = await R.restaking_risk_brief()
    print(f"== yields down -> apys={[r['apy_pct'] for r in b['tokens']]} leader={b['yield_summary']['leader']} spreads={c['yield_spreads_vs_lido_steth']} errors={b['upstream_errors']}")
    assert all(r["apy_pct"] is None for r in b["tokens"]) and b["tokens"][0]["canonical_redemption_rate_eth"] and c["agent_brief"]
    R._get_json = orig_get

    # llama coins down (cold) -> pegs 502; tvl served; brief degrades
    R._cache.clear()
    async def no_prices(url):
        if url.startswith("https://coins.llama.fi"):
            raise RuntimeError("simulated llama coins outage")
        return await orig_get(url)
    R._get_json = no_prices
    try:
        await R.lrt_pegs_yields(); print("   llama coins down: unexpected success")
        raise AssertionError
    except RuntimeError as ex:
        print("== llama coins down (cold) -> lrt_pegs_yields error (502):", str(ex)[:90])
    a = await R.restaking_tvl_share(); c = await R.restaking_risk_brief()
    print(f"   tvl still served leader={a['base_restaking']['leader']} brief regime={c['regime']} lrt_pegs={c['lrt_pegs']}")
    assert a["base_restaking"]["leader"] and c["lrt_pegs"] is None and c["agent_brief"]
    R._get_json = orig_get

    # ETH price fallback to Coinbase when coins lacks ETH
    assert R._eth_usd({"data": {"prices": {"tokens": {}}, "coinbase_eth": 1500.0}}) == (1500.0, "coinbase")

    # protocols down (cold) -> tvl 502, pegs served, brief degrades
    R._cache.clear()
    async def no_protocols(url):
        if url == R.PROTOCOLS_URL:
            raise RuntimeError("simulated protocols outage")
        return await orig_get(url)
    R._get_json = no_protocols
    try:
        await R.restaking_tvl_share(); print("   protocols down: unexpected success")
        raise AssertionError
    except RuntimeError as ex:
        print("== protocols down -> restaking_tvl_share error (502):", str(ex)[:90])
    b = await R.lrt_pegs_yields(); c = await R.restaking_risk_brief()
    print(f"   pegs served, brief concentration={c['concentration']} brief_ok={bool(c['agent_brief'])}")
    assert b["tokens"] and c["concentration"] is None and c["agent_brief"]
    R._get_json = orig_get

    # stale cache served when refresh fails
    R._cache.clear()
    await asyncio.gather(R.restaking_tvl_share(), R.lrt_pegs_yields())
    for k in list(R._cache):
        R._cache[k] = (0.0, R._cache[k][1])
    async def all_down(*args, **kw):
        raise RuntimeError("simulated total outage")
    R._rpc_call = all_down; R._get_json = all_down
    a = await R.restaking_tvl_share(); b = await R.lrt_pegs_yields(); c = await R.restaking_risk_brief()
    print(f"== refresh fails -> stale tvl={a['stale_cache']} {a['stale_sources']} pegs={b['stale_cache']} {b['stale_sources']} brief={c['stale_cache']}")
    assert a["stale_cache"] and b["stale_cache"] and c["stale_cache"]

    # cold cache + total outage -> error
    R._cache.clear()
    for fn in (R.restaking_tvl_share, R.lrt_pegs_yields, R.restaking_risk_brief):
        try:
            await fn(); print(f"   cold total outage {fn.__name__}: unexpected success"); raise AssertionError
        except RuntimeError as ex:
            print(f"   cold total outage {fn.__name__} -> error (502):", str(ex)[:80])
    R._rpc_call = orig_rpc; R._get_json = orig_get
    print("ALL HANDLER TESTS PASSED")


def cold():
    code = ("import asyncio,time,restaking as R\n"
            "async def m():\n"
            "  t=time.time(); await asyncio.gather(R.restaking_tvl_share(), R.lrt_pegs_yields(), R.restaking_risk_brief()); print(round(time.time()-t,2))\n"
            "asyncio.run(m())")
    print("== true cold start (fresh process, all 3 handlers):", subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip(), "s")


asyncio.run(main())
cold()
