"""Direct handler tests against live public DefiLlama / Ethereum RPC / beacon APIs; bypasses payment."""
import asyncio, json, subprocess, sys, time
import staking as S


async def main():
    S._cache.clear()
    t0 = time.time()
    a = await S.lst_pegs_yields(); json.dumps(a, allow_nan=False)
    print(f"== lst-pegs-yields cold ({time.time()-t0:.2f}s) eth_usd={a['eth_price_usd']} ({a['eth_price_source']}) "
          f"rate_rpcs={a['onchain_rate_rpcs']} sources_ok={a['sources_ok']} errors={a['upstream_errors']}")
    for r in a["tokens"]:
        print(f"   {r['token']:8s} {r['type']:8s} px={r['price_usd']} mkt/ETH={r['market_ratio_vs_eth']} "
              f"redemption={r['canonical_redemption_rate_eth']} ({r['canonical_rate_method']}) "
              f"disc={r['discount_premium_vs_redemption_bps']} bps flag={r['flag']} apy={r['apy_pct']}% (30d {r['apy_mean_30d_pct']}%)")
    print("   yield_summary:", a["yield_summary"], "largest_discount:", a["largest_discount"])
    print("   summary:", a["summary"])
    assert len(a["tokens"]) == 7 and all(r["market_ratio_vs_eth"] for r in a["tokens"])
    assert all(r["canonical_redemption_rate_eth"] for r in a["tokens"]), "all canonical rates expected live"
    assert all(r["apy_pct"] for r in a["tokens"]), "all APYs expected live"
    assert 0.95 < a["tokens"][0]["market_ratio_vs_eth"] < 1.05

    t0 = time.time()
    b = await S.staking_share_flows(); json.dumps(b, allow_nan=False)
    print(f"== staking-share-flows ({time.time()-t0:.2f}s) sources_ok={b['sources_ok']} errors={b['upstream_errors']}")
    for p in b["protocols"]:
        print(f"   {p['protocol']:28s} tvl=USD {p['tvl_usd']:,.0f} eth={p['eth_staked_estimate']} share={p['market_share_pct']}% "
              f"usd7d={p['tvl_usd_change_7d_pct']}% usd30d={p['tvl_usd_change_30d_pct']}% "
              f"eth7d={p['eth_staked_change_7d_pct']}% eth30d={p['eth_staked_change_30d_pct']}% 1d={p['tvl_usd_change_1d_pct']}%")
    print("   totals:", b["totals"])
    print("   concentration:", b["concentration"])
    print("   flows_7d:", b["flows_7d"])
    print("   beacon:", b["beacon_chain"])
    print("   summary:", b["summary"])
    names = {p["protocol"] for p in b["protocols"]}
    assert {"Lido", "ether.fi", "Rocket Pool", "Coinbase Wrapped Staked ETH", "Mantle Staked ETH", "Frax Ether",
            "Binance Staked ETH"} <= names
    assert b["concentration"]["hhi"] and b["concentration"]["lido_share_pct"] and b["beacon_chain"]["available"]
    assert abs(sum(p["market_share_pct"] for p in b["protocols"]) - 100) < 0.1
    assert all(p["tvl_usd_change_30d_pct"] is not None for p in b["protocols"])

    t0 = time.time()
    c = await S.eth_staking_brief(); json.dumps(c, allow_nan=False)
    print(f"== eth-staking-brief ({time.time()-t0:.3f}s) regime={c['regime']} concentration_risk={c['concentration_risk']}")
    print("   dislocations:", [(w["token"], w["discount_premium_vs_redemption_bps"]) for w in c["peg_dislocations"]])
    print("   brief:", c["agent_brief"])
    assert c["regime"] in ("peg_stable", "peg_dislocation", "lst_discount_stress") and c["agent_brief"]

    import app
    S._cache.clear()
    t0 = time.time()
    res = await asyncio.gather(app.v1_lst_pegs_yields(), app.v1_staking_share_flows(), app.v1_eth_staking_brief())
    print(f"== cold concurrent app handlers ({time.time()-t0:.2f}s) statuses={[x.status_code for x in res]}")
    assert all(x.status_code == 200 for x in res) and time.time() - t0 < 30

    orig_rpc, orig_get = S._rpc_call, S._get_json

    # RPC fallback: publicnode down -> cloudflare
    S._cache.clear()
    async def no_publicnode(url, method, params):
        if "publicnode" in url:
            raise RuntimeError("simulated publicnode outage")
        return await orig_rpc(url, method, params)
    S._rpc_call = no_publicnode
    a = await S.lst_pegs_yields()
    print(f"== publicnode RPC down -> rate_rpcs={a['onchain_rate_rpcs']} errors={len(a['upstream_errors'])}")
    assert a["onchain_rate_rpcs"] == ["eth_rpc_cloudflare"]
    S._rpc_call = orig_rpc

    # all eth_call down -> canonical rate unavailable for accruing LSTs, market ratio still reported
    S._cache.clear()
    async def rpc_down(url, method, params):
        raise RuntimeError("simulated all ETH RPC down")
    S._rpc_call = rpc_down
    a = await S.lst_pegs_yields(); c = await S.eth_staking_brief()
    acc = [r for r in a["tokens"] if r["type"] == "accruing"]
    print(f"== all ETH RPC down -> accruing canonical={[r['canonical_redemption_rate_eth'] for r in acc]} "
          f"flags={[r['flag'] for r in acc]} stETH_disc={a['tokens'][0]['discount_premium_vs_redemption_bps']} "
          f"errors={a['upstream_errors']} brief_ok={bool(c['agent_brief'])}")
    assert all(r["canonical_redemption_rate_eth"] is None and r["market_ratio_vs_eth"] for r in acc)
    assert "onchain_rates" not in a["sources_ok"] and c["agent_brief"]
    S._rpc_call = orig_rpc

    # yields down -> pegs still served, APYs null
    S._cache.clear()
    async def no_yields(url):
        if url == S.YIELDS_URL:
            raise RuntimeError("simulated yields outage")
        return await orig_get(url)
    S._get_json = no_yields
    a = await S.lst_pegs_yields()
    print(f"== yields down -> apys={[r['apy_pct'] for r in a['tokens']]} leader={a['yield_summary']['leader']} errors={a['upstream_errors']}")
    assert all(r["apy_pct"] is None for r in a["tokens"]) and a["tokens"][1]["canonical_redemption_rate_eth"]
    S._get_json = orig_get

    # protocol history down -> share served from /protocols, 30d change null
    S._cache.clear()
    async def no_hist(url):
        if url.startswith(S.PROTO_HIST_URL) and url != S.PROTOCOLS_URL:
            raise RuntimeError("simulated protocol history outage")
        return await orig_get(url)
    S._get_json = no_hist
    b = await S.staking_share_flows()
    print(f"== protocol history down -> protocols={len(b['protocols'])} lido_share={b['concentration']['lido_share_pct']} "
          f"30d={[p['tvl_usd_change_30d_pct'] for p in b['protocols']][:3]} errors={b['upstream_errors']}")
    assert b["protocols"] and b["concentration"]["lido_share_pct"]
    S._get_json = orig_get

    # all beacon sources down -> graceful
    S._cache.clear()
    async def no_beacon(url):
        if "beacon" in url or "lodestar" in url:
            raise RuntimeError("simulated beacon outage")
        return await orig_get(url)
    S._get_json = no_beacon
    b = await S.staking_share_flows(); c = await S.eth_staking_brief()
    print(f"== beacon down -> beacon={b['beacon_chain']} brief_ok={bool(c['agent_brief'])}")
    assert b["beacon_chain"]["available"] is False and c["agent_brief"]
    S._get_json = orig_get

    # prices down (cold) -> pegs 502, share still served via coinbase ETH price, brief degrades
    S._cache.clear()
    async def no_prices(url):
        if url.startswith("https://coins.llama.fi"):
            raise RuntimeError("simulated llama coins outage")
        return await orig_get(url)
    S._get_json = no_prices
    try:
        await S.lst_pegs_yields(); print("   prices down: unexpected success")
        raise AssertionError
    except RuntimeError as ex:
        print("== prices down -> lst_pegs_yields error (502):", str(ex)[:90])
    b = await S.staking_share_flows(); c = await S.eth_staking_brief()
    print(f"   share eth_usd={b['eth_price_usd']} src={b['eth_price_source']} brief regime={c['regime']} pegs={c['lst_pegs']}")
    assert b["eth_price_source"] == "coinbase" and c["lst_pegs"] is None and c["agent_brief"]
    S._get_json = orig_get

    # stale cache served when refresh fails
    S._cache.clear()
    await asyncio.gather(S.lst_pegs_yields(), S.staking_share_flows())
    for k in list(S._cache):
        S._cache[k] = (0.0, S._cache[k][1])
    async def all_down(*args, **kw):
        raise RuntimeError("simulated total outage")
    S._rpc_call = all_down; S._get_json = all_down
    a = await S.lst_pegs_yields(); b = await S.staking_share_flows(); c = await S.eth_staking_brief()
    print(f"== refresh fails -> stale pegs={a['stale_cache']} {a['stale_sources']} share={b['stale_cache']} brief={c['stale_cache']}")
    assert a["stale_cache"] and b["stale_cache"] and c["stale_cache"]

    # cold cache + total outage -> error
    S._cache.clear()
    for fn in (S.lst_pegs_yields, S.staking_share_flows, S.eth_staking_brief):
        try:
            await fn(); print(f"   cold total outage {fn.__name__}: unexpected success"); raise AssertionError
        except RuntimeError as ex:
            print(f"   cold total outage {fn.__name__} -> error (502):", str(ex)[:80])
    S._rpc_call = orig_rpc; S._get_json = orig_get
    print("ALL HANDLER TESTS PASSED")


def cold():
    code = ("import asyncio,time,staking as S\n"
            "async def m():\n"
            "  t=time.time(); await asyncio.gather(S.lst_pegs_yields(), S.staking_share_flows(), S.eth_staking_brief()); print(round(time.time()-t,2))\n"
            "asyncio.run(m())")
    print("== true cold start (fresh process, all 3 handlers):", subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip(), "s")


asyncio.run(main())
cold()
