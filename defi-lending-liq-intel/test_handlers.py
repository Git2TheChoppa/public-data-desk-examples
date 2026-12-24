"""Direct handler tests against live DeFiLlama poolsBorrow (+ Morpho / DeFiLlama pools fallbacks); bypasses payment."""
import asyncio, json, resource, time
import scanner


async def main():
    t0 = time.time()
    a = await scanner.lending_rates_top()
    json.dumps(a, allow_nan=False)
    print(f"== lending-rates-top default ({time.time()-t0:.2f}s) coverage={a['coverage']}")
    print("   market:", a["market_summary"])
    for k in ("top_supply_apy", "top_borrow_apy", "cheapest_borrow_apy", "top_net_spread"):
        print(f"   {k}:", [(x["protocol"], x["symbol"], x["chain"], x["supply_apy"], x["borrow_apy_net"], x["net_spread_apy"]) for x in a[k][:4]])
    print("   summary:", a["summary"])
    for kw in ({"chain": "base"}, {"protocol": "aave"}, {"symbol": "USDC", "chain": "arbitrum"}, {"chain": "optimism", "protocol": "morpho"}):
        b = await scanner.lending_rates_top(**kw)
        print(f"   {kw}: pools={b['coverage']['pools_above_min_tvl']} chains={sorted({x['chain'] for x in b['largest_by_supplied']})} "
              f"protocols={sorted({x['protocol'] for x in b['largest_by_supplied']})}")
    for kw in ({"chain": "atlantis"}, {"protocol": "notaprotocol"}, {"symbol": "ZZZZZ"}):
        try:
            await scanner.lending_rates_top(**kw); print(f"   {kw}: NO ERROR?!")
        except LookupError as e:
            print(f"   {kw} -> LookupError (400): {e}")

    t0 = time.time()
    u = await scanner.utilization_spikes()
    json.dumps(u, allow_nan=False)
    print(f"== utilization-spikes default ({time.time()-t0:.3f}s) coverage={u['coverage']} zones={ {k: v['pools'] for k, v in u['utilization_zones'].items()} }")
    for x in u["ranked_by_utilization"][:6]:
        print(f"   {x['rank']:>2} {x['protocol']} {x['symbol']} {x['chain']} util={x['utilization_pct']} {x['utilization_zone']} borrow={x['borrow_apy_net']} stress={x['borrow_stress_score']} {x['borrow_stress_level']}")
    print("   by stress:", [(x["protocol"], x["symbol"], x["utilization_pct"], x["borrow_stress_score"]) for x in u["ranked_by_borrow_stress"][:5]])
    print("   summary:", u["summary"])
    assert all(x["utilization_pct"] >= 80 for x in u["ranked_by_utilization"])
    u2 = await scanner.utilization_spikes(min_utilization_pct=95, min_tvl_usd=5_000_000, limit=5)
    print("   min_util=95 min_tvl=5m:", [(x["protocol"], x["symbol"], x["utilization_pct"]) for x in u2["ranked_by_utilization"]])
    assert all(x["utilization_pct"] >= 95 and (x["total_supplied_usd"] or x["tvl_usd"]) >= 5e6 for x in u2["ranked_by_utilization"])

    for kw in ({}, {"chain": "base"}, {"protocol": "morpho"}, {"protocol": "aave-v3", "chain": "ethereum"}, {"chain": "solana"}):
        t0 = time.time()
        b = await scanner.borrow_stress_brief(**kw)
        json.dumps(b, allow_nan=False)
        print(f"== borrow-stress-brief {kw} ({time.time()-t0:.3f}s) stress={b['stress']}")
        print("   totals:", {k: b["totals"][k] for k in ("aggregate_utilization_pct", "kink_zone_pools", "kink_zone_borrowed_usd", "critical_utilization_pools", "borrow_cost_spike_pools")})
        print("   brief:", b["agent_brief"])
        assert b["agent_brief"]
    try:
        await scanner.borrow_stress_brief(protocol="notaprotocol"); print("   unknown: NO ERROR?!")
    except LookupError as e:
        print("   unknown protocol -> LookupError (400):", e)

    # graceful degradation
    orig = (scanner._load_llama_borrow, scanner._load_morpho, scanner._load_llama_pools)
    async def boom(): raise RuntimeError("simulated outage")
    scanner._load_llama_borrow = boom
    scanner._cache["lending"] = (0.0, scanner._cache["lending"][1])
    s = await scanner.lending_rates_top(limit=2)
    print("== primary down, stale cache served:", s["coverage"]["source"], s["coverage"]["upstream_errors"])
    scanner._cache.clear()
    s = await scanner.lending_rates_top(limit=3)
    print("== primary down, no cache -> Morpho fallback:", s["coverage"])
    scanner._load_morpho = boom
    scanner._cache.clear()
    s = await scanner.lending_rates_top(limit=3)
    b = await scanner.borrow_stress_brief()
    print("== primary+Morpho down -> pools fallback:", s["coverage"], "| brief stress:", b["stress"]["stress_score"])
    scanner._load_llama_pools = boom
    scanner._cache.clear()
    try:
        await scanner.lending_rates_top(); print("   all down: NO ERROR?!")
    except RuntimeError as e:
        print("   all sources down, no cache -> RuntimeError (502):", str(e)[:160])
    scanner._load_llama_borrow, scanner._load_morpho, scanner._load_llama_pools = orig
    print("peak rss MB", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    print("HANDLERS OK")

asyncio.run(main())
