"""Direct handler tests against live DeFiLlama emissions dataset + CoinGecko/CoinPaprika (bypasses payment)."""
import asyncio, json, time, resource
import scanner


async def main():
    t0 = time.time()
    a = await scanner.upcoming_unlocks()
    json.dumps(a, allow_nan=False)
    print(f"== upcoming-unlocks default ({time.time()-t0:.2f}s) coverage={a['coverage']} totals={a['totals']} errors={a['upstream_errors']}")
    for x in a["unlocks_ranked_by_usd_value"][:8]:
        print(f"   {x['rank_by_usd_value']:>2} {x['symbol']} {x['unlock_type']} {x['unlock_date']} d={x['days_to_unlock']} amt={x['token_amount']} usd={x['usd_value']} pct={x['pct_of_circulating_supply']} src={x['market_data_source']}")
    print("   by pct:", [(x['symbol'], x['unlock_type'], x['pct_of_circulating_supply'], x['usd_value']) for x in a['unlocks_ranked_by_pct_of_circulating_supply'][:6]])
    print("   tokens:", [(x['symbol'], x['usd_value'], x['pct_of_circulating_supply'], x['unlock_usd_to_24h_volume']) for x in a['tokens_ranked_by_total_unlock_usd'][:8]])
    print("   summary:", a["summary"])
    for d in (7, 90):
        t1 = time.time(); b = await scanner.upcoming_unlocks(days=d, limit=5)
        print(f"   days={d} ({time.time()-t1:.3f}s) events={b['coverage']['unlock_events']} tokens={b['coverage']['tokens_with_unlocks_in_window']} total={b['totals']} n={len(b['unlocks_ranked_by_usd_value'])}")
        assert len(b["unlocks_ranked_by_usd_value"]) <= 5
    try:
        await scanner.upcoming_unlocks(days=120); print("   days=120: NO ERROR?!")
    except LookupError as e:
        print("   days=120 -> LookupError (400):", e)

    t0 = time.time()
    s = await scanner.fdv_overhang_screener()
    json.dumps(s, allow_nan=False)
    print(f"== fdv-overhang-screener default ({time.time()-t0:.2f}s) coverage={s['coverage']}")
    for x in s["tokens_ranked_by_fdv_overhang"][:8]:
        print(f"   {x['rank']:>2} {x['symbol']} mcap={x['market_cap_usd']} fdv={x['fdv_usd']} ratio={x['fdv_to_mcap_ratio']} locked%={x['locked_uncirculated_pct_of_supply']} infl365={x['annual_inflation_pct_of_circulating']} {x['emission_pressure']}")
    print("   by inflation:", [(x['symbol'], x['annual_inflation_pct_of_circulating'], x['emission_pressure']) for x in s['tokens_ranked_by_emission_inflation'][:6]])
    print("   summary:", s["summary"])
    s2 = await scanner.fdv_overhang_screener(min_mcap_usd=1e9, limit=5)
    print("   min_mcap=1e9:", [(x['symbol'], x['market_cap_usd'], x['fdv_to_mcap_ratio']) for x in s2['tokens_ranked_by_fdv_overhang']])
    assert all(x["market_cap_usd"] >= 1e9 for x in s2["tokens_ranked_by_fdv_overhang"])

    for kw in ({}, {"symbol": "ARB"}, {"token": "sui"}, {"token": "aptos"}, {"symbol": "TIA"}, {"token": "worldcoin"}):
        t0 = time.time()
        b = await scanner.unlock_shock_brief(**kw)
        json.dumps(b, allow_nan=False)
        print(f"== unlock-shock-brief {kw} ({time.time()-t0:.2f}s)")
        if kw:
            sh = b["shock"]
            print("   ", {k: sh[k] for k in ("unlock_usd_in_window", "unlock_pct_of_circulating_supply", "days_of_volume_to_absorb", "fdv_to_mcap_ratio", "shock_score", "shock_level")}, "flags", b["risk_flags"], "cliffs90", len(b["upcoming_cliffs_90d"]))
        else:
            print("   totals", b["totals"], "top", [(x['symbol'], x['shock_score'], x['shock_level']) for x in b['top_supply_shocks'][:6]])
        print("   brief:", b["agent_brief"])
        assert b["agent_brief"]
    try:
        await scanner.unlock_shock_brief(token="notatokenxyz"); print("   unknown: NO ERROR?!")
    except LookupError as e:
        print("   unknown token -> LookupError (400):", e)

    # graceful degradation
    orig_cg, orig_pap, orig_em = scanner._load_coingecko, scanner._load_paprika, scanner._load_emissions
    async def boom_cg(_ids): raise RuntimeError("simulated coingecko outage")
    async def boom_pap(): raise RuntimeError("simulated paprika outage")
    async def boom_em(): raise RuntimeError("simulated llama outage")
    scanner._load_coingecko = boom_cg
    scanner._cache["market"] = (0.0, scanner._cache["market"][1])  # expire, keep stale
    s = await scanner.fdv_overhang_screener(limit=5)
    print("== coingecko down: screener", s["coverage"], s["upstream_errors"], [(x['symbol'], x['market_data_source'], x['fdv_to_mcap_ratio']) for x in s['tokens_ranked_by_fdv_overhang']])
    b = await scanner.unlock_shock_brief(symbol="ARB"); print("   brief ARB:", b["agent_brief"][:200])
    scanner._load_paprika = boom_pap
    scanner._cache["market"] = (0.0, scanner._cache["market"][1])  # expire, keep stale
    s = await scanner.fdv_overhang_screener(limit=3); print("== both market sources down, stale cache served:", s["coverage"], s["upstream_errors"])
    scanner._cache.clear()
    try:
        await scanner.upcoming_unlocks(); print("   all market down: NO ERROR?!")
    except RuntimeError as e:
        print("   both market sources down, no cache -> RuntimeError (502):", str(e)[:150])
    scanner._load_coingecko, scanner._load_paprika = orig_cg, orig_pap
    scanner._load_emissions = boom_em
    scanner._cache.clear()
    try:
        await scanner.upcoming_unlocks(); print("   llama down: NO ERROR?!")
    except RuntimeError as e:
        print("   llama down -> RuntimeError (502):", str(e)[:150])
    scanner._load_emissions = orig_em
    print("peak rss MB", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    print("HANDLERS OK")

asyncio.run(main())
