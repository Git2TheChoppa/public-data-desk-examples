"""Direct handler tests against live public DefiLlama / FRED / Treasury APIs; bypasses payment."""
import asyncio, json, subprocess, sys, time
import rwa as R


def expire_cache():
    for k in list(R._cache):
        R._cache[k] = (0.0, R._cache[k][1])


async def main():
    R._cache.clear()
    t0 = time.time()
    a = await R.rwa_tvl_leaders(); json.dumps(a, allow_nan=False)
    tp = a["tokenized_rwa_platforms"]; dp = a["defi_rwa_protocols"]
    print(f"== rwa-tvl-leaders cold ({time.time()-t0:.2f}s) sources_ok={a['sources_ok']} errors={a['upstream_errors']}")
    print(f"   total active AUM USD {tp['total_active_aum_usd']:,} 1d={tp['total_change_1d_pct']}% 7d={tp['total_change_7d_pct']}% "
          f"30d={tp['total_change_30d_pct']}% platforms={tp['platforms_count']}")
    for p in tp["leaders"][:10]:
        print(f"   {p['platform']:30s} aum=USD {p['active_aum_usd']:>14,} share={p['market_share_pct']}% 1d={p['change_1d_pct']}% "
              f"7d={p['change_7d_pct']}% chains={list(p['chains'])[:4]}")
    print("   featured:", {k: v["active_aum_usd"] for k, v in tp["featured_assets"].items()})
    print("   categories:", [(c["category"], c["share_pct"]) for c in tp["category_breakdown"][:5]])
    print(f"   defi RWA protocols total USD {dp['total_tvl_usd']:,} n={dp['protocols_count']} "
          f"top={[(p['protocol'], p['tvl_usd'], p['change_7d_pct']) for p in dp['leaders'][:5]]}")
    print("   summary:", a["summary"])
    assert tp["total_active_aum_usd"] > 1e9 and len(tp["leaders"]) >= 10
    assert {"BUIDL", "BENJI", "USDY", "PAXG", "XAUT"} <= set(tp["featured_assets"])
    assert dp["leaders"] and dp["leaders"][0]["category_share_pct"]

    t0 = time.time()
    b = await R.tokenized_gold_tbills(); json.dumps(b, allow_nan=False)
    g = b["gold"]
    print(f"== tokenized-gold-tbills ({time.time()-t0:.2f}s) sources_ok={b['sources_ok']} errors={b['upstream_errors']}")
    print(f"   PAXG={g['paxg']['price_usd']} XAUT={g['xaut']['price_usd']} spread_usd={g['spread_usd_paxg_minus_xaut']} "
          f"spread_bps={g['spread_bps_paxg_vs_xaut']} arb_watch={g['arb_watch']}")
    print(f"   USDY={b['tbill_tokens']['usdy']['price_usd']} OUSG={b['tbill_tokens']['ousg']['price_usd']}")
    print("   treasury:", b["treasury_benchmark"])
    for y in b["rwa_yields"]:
        print(f"   {y['product']:26s} {y['bucket']:11s} apy={y['apy_pct']}% 30d={y['apy_mean_30d_pct']}% tvl=USD {y['tvl_usd']:,} "
              f"vs3M={y['spread_vs_ust_3m_bps']}bps")
    print("   comparison:", b["yield_comparison"])
    print("   summary:", b["summary"])
    assert g["paxg"]["price_usd"] > 500 and g["xaut"]["price_usd"] > 500 and abs(g["spread_bps_paxg_vs_xaut"]) < 500
    assert 0.9 < b["tbill_tokens"]["usdy"]["price_usd"] < 2 and b["tbill_tokens"]["ousg"]["price_usd"] > 50
    assert b["treasury_benchmark"]["ust_3m"]["source"].startswith("fred")
    assert len([y for y in b["rwa_yields"] if y["bucket"] == "tbill"]) >= 6
    assert b["yield_comparison"]["tokenized_tbill_vs_ust_3m_bps"] is not None

    t0 = time.time()
    c = await R.rwa_allocation_brief(); json.dumps(c, allow_nan=False)
    print(f"== rwa-allocation-brief ({time.time()-t0:.3f}s) signal={c['allocation_signal']} flow={c['rwa_flow_trend_7d']}")
    print("   brief:", c["agent_brief"])
    assert c["allocation_signal"] in ("gold_peg_arb_watch", "defi_stable_yield_premium", "tokenized_tbill_premium", "neutral")
    assert c["agent_brief"] and c["rwa_totals"]

    import app
    R._cache.clear()
    t0 = time.time()
    res = await asyncio.gather(app.v1_rwa_tvl_leaders(), app.v1_tokenized_gold_tbills(), app.v1_rwa_allocation_brief())
    print(f"== cold concurrent app handlers ({time.time()-t0:.2f}s) statuses={[x.status_code for x in res]}")
    assert all(x.status_code == 200 for x in res) and time.time() - t0 < 30

    orig_text, orig_json = R._get_text, R._get_json

    # FRED down -> Treasury.gov CSV fallback
    R._cache.clear()
    async def no_fred(url):
        if "fred.stlouisfed.org" in url:
            raise RuntimeError("simulated FRED outage")
        return await orig_text(url)
    R._get_text = no_fred
    b = await R.tokenized_gold_tbills()
    print(f"== FRED down -> treasury={b['treasury_benchmark']} errors={b['upstream_errors']}")
    assert b["treasury_benchmark"]["ust_3m"]["source"].startswith("treasury.gov") and b["upstream_errors"]
    R._get_text = orig_text

    # FRED + Treasury.gov down (cold) -> yields still served, benchmark null
    R._cache.clear()
    async def no_bench(url):
        if "fred.stlouisfed.org" in url or "home.treasury.gov" in url:
            raise RuntimeError("simulated benchmark outage")
        return await orig_text(url)
    R._get_text = no_bench
    b = await R.tokenized_gold_tbills(); c = await R.rwa_allocation_brief()
    print(f"== all benchmarks down -> treasury={b['treasury_benchmark']} spread={b['yield_comparison']['tokenized_tbill_vs_ust_3m_bps']} "
          f"brief_ok={bool(c['agent_brief'])} errors={b['upstream_errors']}")
    assert b["treasury_benchmark"]["ust_3m"] is None and b["rwa_yields"] and c["agent_brief"]
    R._get_text = orig_text

    # RWA dashboard down -> leaders fall back to /protocols RWA list; brief degrades
    R._cache.clear()
    async def no_dash(url):
        if url == R.RWA_PAGE_URL:
            raise RuntimeError("simulated RWA dashboard outage")
        return await orig_text(url)
    R._get_text = no_dash
    a = await R.rwa_tvl_leaders(); c = await R.rwa_allocation_brief()
    print(f"== RWA dashboard down -> platforms={a['tokenized_rwa_platforms']} defi_leaders={len(a['defi_rwa_protocols']['leaders'])} "
          f"brief_totals={c['rwa_totals']} errors={a['upstream_errors']}")
    assert a["tokenized_rwa_platforms"] is None and a["defi_rwa_protocols"]["leaders"] and c["agent_brief"]
    R._get_text = orig_text

    # dashboard + protocols down (cold) -> leaders error (502), brief still served from prices/yields
    R._cache.clear()
    async def no_leaders_text(url):
        if url == R.RWA_PAGE_URL:
            raise RuntimeError("simulated RWA dashboard outage")
        return await orig_text(url)
    async def no_protocols(url):
        if url == R.PROTOCOLS_URL:
            raise RuntimeError("simulated protocols outage")
        return await orig_json(url)
    R._get_text = no_leaders_text; R._get_json = no_protocols
    try:
        await R.rwa_tvl_leaders(); print("   leaders: unexpected success"); raise AssertionError
    except RuntimeError as ex:
        print("== dashboard + protocols down -> rwa_tvl_leaders error (502):", str(ex)[:90])
    c = await R.rwa_allocation_brief()
    print(f"   brief leaders={c['rwa_leaders']} signal={c['allocation_signal']} brief_ok={bool(c['agent_brief'])}")
    assert c["rwa_leaders"] is None and c["agent_brief"]
    R._get_text = orig_text; R._get_json = orig_json

    # prices down -> gold null, yields still served; brief degrades
    R._cache.clear()
    async def no_prices(url):
        if url.startswith("https://coins.llama.fi"):
            raise RuntimeError("simulated llama coins outage")
        return await orig_json(url)
    R._get_json = no_prices
    b = await R.tokenized_gold_tbills(); c = await R.rwa_allocation_brief()
    print(f"== prices down -> gold spread={b['gold']['spread_bps_paxg_vs_xaut']} yields={len(b['rwa_yields'])} brief_ok={bool(c['agent_brief'])}")
    assert b["gold"]["spread_bps_paxg_vs_xaut"] is None and b["rwa_yields"] and c["agent_brief"]
    # prices + yields down (cold) -> gold/tbills error (502)
    async def no_prices_yields(url):
        if url.startswith("https://coins.llama.fi") or url == R.YIELDS_URL:
            raise RuntimeError("simulated coins+yields outage")
        return await orig_json(url)
    R._cache.clear(); R._get_json = no_prices_yields
    try:
        await R.tokenized_gold_tbills(); print("   gold/tbills: unexpected success"); raise AssertionError
    except RuntimeError as ex:
        print("== prices + yields down -> tokenized_gold_tbills error (502):", str(ex)[:90])
    R._get_json = orig_json

    # yields down -> gold spread still served, yields empty
    R._cache.clear()
    async def no_yields(url):
        if url == R.YIELDS_URL:
            raise RuntimeError("simulated yields outage")
        return await orig_json(url)
    R._get_json = no_yields
    b = await R.tokenized_gold_tbills()
    print(f"== yields down -> spread_bps={b['gold']['spread_bps_paxg_vs_xaut']} rwa_yields={b['rwa_yields']} errors={b['upstream_errors']}")
    assert b["gold"]["spread_bps_paxg_vs_xaut"] is not None and b["rwa_yields"] == []
    R._get_json = orig_json

    # stale cache served when refresh fails
    R._cache.clear()
    await asyncio.gather(R.rwa_tvl_leaders(), R.tokenized_gold_tbills())
    expire_cache()
    async def all_down(*args, **kw):
        raise RuntimeError("simulated total outage")
    R._get_text = all_down; R._get_json = all_down
    a = await R.rwa_tvl_leaders(); b = await R.tokenized_gold_tbills(); c = await R.rwa_allocation_brief()
    print(f"== refresh fails -> stale leaders={a['stale_cache']} {a['stale_sources']} gold={b['stale_cache']} {b['stale_sources']} "
          f"brief={c['stale_cache']}")
    assert a["stale_cache"] and b["stale_cache"] and c["stale_cache"]

    # cold cache + total outage -> error
    R._cache.clear()
    for fn in (R.rwa_tvl_leaders, R.tokenized_gold_tbills, R.rwa_allocation_brief):
        try:
            await fn(); print(f"   cold total outage {fn.__name__}: unexpected success"); raise AssertionError
        except RuntimeError as ex:
            print(f"   cold total outage {fn.__name__} -> error (502):", str(ex)[:80])
    R._get_text = orig_text; R._get_json = orig_json
    print("ALL HANDLER TESTS PASSED")


def cold():
    code = ("import asyncio,time,rwa as R\n"
            "async def m():\n"
            "  t=time.time(); await asyncio.gather(R.rwa_tvl_leaders(), R.tokenized_gold_tbills(), R.rwa_allocation_brief()); print(round(time.time()-t,2))\n"
            "asyncio.run(m())")
    print("== true cold start (fresh process, all 3 handlers):", subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip(), "s")


asyncio.run(main())
cold()
