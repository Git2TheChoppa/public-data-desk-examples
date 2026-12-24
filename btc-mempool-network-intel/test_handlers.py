"""Direct handler tests against live public Bitcoin network APIs; bypasses payment."""
import asyncio, json, time
import network as N


async def main():
    N._cache.clear()
    t0 = time.time()
    snap = await N.snapshot()
    print(f"== cold snapshot ({time.time()-t0:.2f}s) sources_ok={snap['sources_ok']} errors={snap['upstream_errors']}")
    assert len(snap["sources_ok"]) >= 6

    t0 = time.time(); a = await N.mempool_fees(); json.dumps(a, allow_nan=False)
    f, m = a["fees_sat_vb"], a["mempool"]
    print(f"== mempool-fees ({time.time()-t0:.3f}s) fees={f} src={a['fees_source']} regime={a['fee_regime']} "
          f"count={m['tx_count']} vmb={m['vsize_vmb']} fee_btc={m['total_fee_btc']} blocks={m['estimated_blocks_to_clear']} "
          f"btc_usd={a['btc_price']} usd_fastest={a['fee_tiers_standard_segwit']['fastest']['tx_fee_usd_140vb']}")
    print("   summary:", a["summary"])
    assert f["fastestFee"] and m["tx_count"] > 0 and a["fee_tiers_standard_segwit"]["fastest"]["tx_fee_usd_140vb"]

    t0 = time.time(); b = await N.difficulty_hashrate(); json.dumps(b, allow_nan=False)
    d, h = b["difficulty_adjustment"], b["hashrate_30d"]
    print(f"== difficulty-hashrate ({time.time()-t0:.3f}s) tip={b['tip_height']} progress={d['progress_pct']} est={d['estimated_retarget_change_pct']} "
          f"remaining={d['remaining_blocks']} eta={d['estimated_retarget_at']} prev={d['previous_retarget_pct']} "
          f"hr_now={h['current_hashrate_eh_s']} 7d={h['avg_7d_eh_s']} 30d={h['avg_30d_eh_s']} chg30={h['change_30d_pct']} diffT={h['current_difficulty_t']} outlook={b['miner_outlook']}")
    print("   summary:", b["summary"])
    assert b["tip_height"] > 900000 and d["estimated_retarget_at"].endswith("+00:00") and h["current_hashrate_eh_s"] > 100

    t0 = time.time(); c = await N.btc_network_brief(); json.dumps(c, allow_nan=False)
    print(f"== btc-network-brief ({time.time()-t0:.3f}s) fee_regime={c['fee_regime']} miner={c['miner_pressure']} rec_tier={c['recommended_fee_tier']} ({c['recommended_fee_sat_vb']} sat/vB)")
    print("   brief:", c["agent_brief"])
    assert c["fee_regime"] in ("low", "normal", "elevated", "congested", "extreme")
    assert c["miner_pressure"] in ("easing", "neutral", "tightening") and c["agent_brief"]

    import app
    N._cache.clear()
    t0 = time.time()
    res = await asyncio.gather(app.v1_mempool_fees(), app.v1_difficulty_hashrate(), app.v1_btc_network_brief())
    print(f"== cold concurrent app handlers ({time.time()-t0:.2f}s) statuses={[r.status_code for r in res]}")
    assert all(r.status_code == 200 for r in res) and time.time() - t0 < 10

    orig = N._get_text

    # fallback: mempool.space fees/mempool/tip down -> blockstream; coinbase down -> coinpaprika
    N._cache.clear()
    async def no_primary(url):
        if url in (N.FEES_URL, N.MEMPOOL_URL, N.TIP_URL, N.CB_PRICE_URL):
            raise RuntimeError("simulated primary outage / 429")
        return await orig(url)
    N._get_text = no_primary
    a = await N.mempool_fees(); b = await N.difficulty_hashrate()
    print(f"== primary fees/mempool/tip/coinbase down -> fees_src={a['fees_source']} mempool_src={a['mempool']['source']} "
          f"price_src={a['btc_price']['source']} tip_src={b['tip_source']} errors={a['upstream_errors']} fees={a['fees_sat_vb']}")
    assert a["fees_source"] == "blockstream.info" and a["mempool"]["source"] == "blockstream.info"
    assert a["btc_price"]["source"] == "coinpaprika" and b["tip_source"] == "blockstream.info" and len(a["upstream_errors"]) == 4

    # partial: only difficulty + hashrate up
    N._cache.clear()
    async def only_dh(url):
        if url in (N.DIFF_URL, N.HASH_URL):
            return await orig(url)
        raise RuntimeError("simulated outage")
    N._get_text = only_dh
    b = await N.difficulty_hashrate(); c = await N.btc_network_brief()
    print(f"== only difficulty+hashrate up -> sources_ok={b['sources_ok']} outlook={b['miner_outlook']} brief_regime={c['fee_regime']} rec={c['recommended_fee_tier']}")
    assert c["fee_regime"] == "unknown" and c["agent_brief"]
    try:
        await N.mempool_fees(); print("   mempool_fees: unexpected success")
    except RuntimeError as e:
        print("   mempool_fees -> error (502):", str(e)[:120])

    # partial: only fees up
    N._cache.clear()
    async def only_fees(url):
        if url == N.FEES_URL:
            return await orig(url)
        raise RuntimeError("simulated outage")
    N._get_text = only_fees
    a = await N.mempool_fees(); c = await N.btc_network_brief()
    print(f"== only mempool.space fees up -> mempool={a['mempool']} price={a['btc_price']} regime={c['fee_regime']} miner={c['miner_pressure']}")
    assert a["mempool"] is None and a["btc_price"]["btc_usd"] is None
    try:
        await N.difficulty_hashrate(); print("   difficulty_hashrate: unexpected success")
    except RuntimeError as e:
        print("   difficulty_hashrate -> error (502):", str(e)[:120])
    N._get_text = orig

    # stale cache served when refresh fails
    N._cache.clear(); await N.mempool_fees()
    for k in list(N._cache):
        N._cache[k] = (0.0, N._cache[k][1])
    async def all_down(url):
        raise RuntimeError("simulated total outage")
    N._get_text = all_down
    a = await N.mempool_fees(); c = await N.btc_network_brief()
    print(f"== refresh fails -> stale_cache={a['stale_cache']} stale_sources={len(a.get('stale_sources', []))} brief_stale={c['stale_cache']}")
    assert a["stale_cache"] is True and c["stale_cache"] is True
    N._get_text = orig

    # cold cache + total outage -> error
    N._cache.clear(); N._get_text = all_down
    try:
        await N.btc_network_brief(); print("   cold total outage: unexpected success")
    except RuntimeError as e:
        print("   cold total outage -> error (502):", str(e)[:80])
    N._get_text = orig
    print("ALL HANDLER TESTS PASSED")


async def cold():
    import subprocess, sys
    code = ("import asyncio,time,network as N\n"
            "async def m():\n"
            "  t=time.time(); await asyncio.gather(N.mempool_fees(), N.difficulty_hashrate(), N.btc_network_brief()); print(round(time.time()-t,2))\n"
            "asyncio.run(m())")
    print("== true cold start (fresh process, all 3 handlers):", subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip(), "s")


async def run():
    await main()
    await cold()


asyncio.run(run())
