"""Direct handler tests against live public sentiment / market APIs; bypasses payment."""
import asyncio, json, time
import sentiment as S


async def down(*a, **k):
    raise RuntimeError("simulated upstream outage / 429")


async def main():
    S._cache.clear()
    t0 = time.time()
    snap = await S.snapshot()
    print(f"== cold snapshot ({time.time()-t0:.2f}s) sources_ok={snap['sources_ok']} errors={snap['upstream_errors']}")
    assert len(snap["sources_ok"]) >= 6

    t0 = time.time(); a = await S.sentiment_dominance(); json.dumps(a, allow_nan=False)
    f, d, m = a["fear_greed"], a["dominance"], a["market"]
    print(f"== sentiment-dominance ({time.time()-t0:.3f}s) F&G={f['value']} {f['classification']} d7={f['delta_7d']} d30={f['delta_30d']} "
          f"btc_dom={d['btc_dominance_pct']} eth_dom={d['eth_dominance_pct']} stable_dom={d['stablecoin_dominance_pct']} "
          f"mcap={m['total_market_cap_usd']} chg24={m['market_cap_change_24h_pct']}")
    print("   summary:", a["summary"])
    assert 0 <= f["value"] <= 100 and d["btc_dominance_pct"] and m["total_market_cap_usd"] > 1e11

    t0 = time.time(); b = await S.sector_rotation(); json.dumps(b, allow_nan=False)
    print(f"== sector-rotation ({time.time()-t0:.3f}s) sectors={len(b['sectors'])} leader7d={b['leader_7d']} laggard7d={b['laggard_7d']} rotation={b['rotation']}")
    for r in b["sectors"]:
        print(f"   {r['sector']:<12} 24h={r['change_24h_pct']!s:>7} 7d={r['change_7d_pct']!s:>7} rank24={r.get('rank_24h')} rank7d={r.get('rank_7d')} n={r.get('constituents')} src={r['sources']}")
    print("   summary:", b["summary"])
    assert {r["sector"] for r in b["sectors"]} == set(S.SECTORS)

    t0 = time.time(); c = await S.market_regime_brief(); json.dumps(c, allow_nan=False)
    print(f"== market-regime-brief ({time.time()-t0:.3f}s) regime={c['regime']} score={c['regime_score']} confidence={c['confidence']}")
    print("   brief:", c["agent_brief"])
    assert c["regime"] in ("risk-on", "risk-off", "btc-dominance-squeeze", "alt-rotation", "neutral-chop") and c["agent_brief"]

    # cold HTTP-path timing through the app handlers
    import app
    S._cache.clear()
    t0 = time.time()
    res = await asyncio.gather(app.v1_sentiment_dominance(), app.v1_sector_rotation(), app.v1_market_regime_brief())
    print(f"== cold concurrent app handlers ({time.time()-t0:.2f}s) statuses={[r.status_code for r in res]}")
    assert all(r.status_code == 200 for r in res) and time.time() - t0 < 10

    # fallback: CoinGecko down -> CoinPaprika
    S._cache.clear()
    orig = S._get_json
    async def no_cg(url):
        if "coingecko.com" in url:
            raise RuntimeError("simulated coingecko 429")
        return await orig(url)
    S._get_json = no_cg
    a = await S.sentiment_dominance(); b = await S.sector_rotation(); c = await S.market_regime_brief()
    print(f"== coingecko down -> sources_ok={a['sources_ok']} errors={len(a['upstream_errors'])} btc_dom_src={a['dominance']['sources']['btc']} "
          f"sector_src={[r['sources'] for r in b['sectors']]} regime={c['regime']}")
    assert a["dominance"]["sources"]["btc"] == "coinpaprika" and len(a["upstream_errors"]) == 3
    assert all("coinpaprika" in r["sources"] for r in b["sectors"] if r["sector"] != "Stablecoins")
    assert {r["sector"] for r in b["sectors"]} == set(S.SECTORS)

    # fallback: everything except Fear & Greed + DeFiLlama down
    S._cache.clear()
    async def only_few(url):
        if "alternative.me" in url or "llama" in url:
            return await orig(url)
        raise RuntimeError("simulated outage")
    S._get_json = only_few
    a = await S.sentiment_dominance(); c = await S.market_regime_brief()
    print(f"== only fng+llama up -> sources_ok={a['sources_ok']} regime={c['regime']} sector_available={c['sector_rotation']['available']}")
    assert c["sector_rotation"]["available"] is False and c["agent_brief"]
    try:
        await S.sector_rotation(); print("   sector_rotation: unexpected success")
    except RuntimeError as e:
        print("   sector_rotation -> error (502):", e)
    S._get_json = orig

    # stale cache served when refresh fails
    S._cache.clear(); await S.sentiment_dominance()
    for k in list(S._cache):
        S._cache[k] = (0.0, S._cache[k][1])
    async def all_down(url):
        raise RuntimeError("simulated total outage")
    S._get_json = all_down
    a = await S.sentiment_dominance()
    print(f"== refresh fails -> stale_cache={a['stale_cache']}")
    assert a["stale_cache"] is True
    S._get_json = orig
    print("ALL HANDLER TESTS PASSED")


async def cold():
    import subprocess, sys
    code = ("import asyncio,time,sentiment as S\n"
            "async def m():\n"
            "  t=time.time(); await asyncio.gather(S.sentiment_dominance(), S.sector_rotation(), S.market_regime_brief()); print(round(time.time()-t,2))\n"
            "asyncio.run(m())")
    print("== true cold start (fresh process, all 3 handlers):", subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip(), "s")


async def run():
    await main()
    await cold()


asyncio.run(run())
