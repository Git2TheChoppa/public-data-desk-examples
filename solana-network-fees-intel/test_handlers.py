"""Direct handler tests against live public Solana / Jito / price APIs; bypasses payment."""
import asyncio, json, time
import network as N

MAINNET = "https://api.mainnet-beta.solana.com"


def fee_line(x):
    if not x:
        return None
    return {k: x[k] for k in ("p25", "p50", "p75", "p90", "p99", "max", "non_zero_count", "sample_size")}


async def main():
    N._cache.clear()
    t0 = time.time()
    snap = await N.snapshot()
    print(f"== cold snapshot ({time.time()-t0:.2f}s) sources_ok={snap['sources_ok']} errors={snap['upstream_errors']}")
    assert len(snap["sources_ok"]) >= 7

    t0 = time.time(); a = await N.priority_fees_jito(); json.dumps(a, allow_nan=False)
    r, o, j = a["prioritization_fees_rpc"], a["observed_priority_fees_recent_block"], a["jito_tip_floor"]
    print(f"== priority-fees-jito ({time.time()-t0:.3f}s) rpc={fee_line(r)} rpc_src={r['rpc']}")
    print(f"   observed block={o['block_slot']} {fee_line(o)} src={o['rpc']}")
    print(f"   observed p75 cost 200k CU: {o['estimated_cost_standard_swap_200k_cu']['p75']}")
    print(f"   jito={ {k: (v['sol'], v['usd']) for k, v in j['tips'].items()} } sol={a['sol_price']}")
    print("   summary:", a["summary"])
    assert r["sample_size"] > 0 and o["sample_size"] > 0 and j["available"] and a["sol_price"]["sol_usd"] > 0

    t0 = time.time(); b = await N.epoch_tps_health(); json.dumps(b, allow_nan=False)
    e, p, i = b["epoch_info"], b["performance"], b["inflation"]
    print(f"== epoch-tps-health ({time.time()-t0:.3f}s) epoch={e['epoch']} progress={e['progress_pct']}% slot={e['absolute_slot']} "
          f"height={e['block_height']} remaining={e['slots_remaining']} ({e['estimated_time_remaining_human']}, end {e['estimated_epoch_end_at']})")
    print(f"   perf samples={p['samples']} total_tps={p['avg_total_tps']} nonvote_tps={p['avg_non_vote_tps']} vote_share={p['avg_vote_share_pct']} "
          f"slot_ms={p['avg_slot_time_ms']} health={b['network_health']} inflation={i}")
    print("   summary:", b["summary"])
    assert e["epoch"] > 500 and e["absolute_slot"] > 100_000_000 and p["samples"] == 10 and i["total"] > 0

    t0 = time.time(); c = await N.solana_execution_brief(); json.dumps(c, allow_nan=False)
    rec = c["recommendations"]
    print(f"== solana-execution-brief ({time.time()-t0:.3f}s) regime={c['congestion_regime']} basis={c['congestion_basis']} health={c['network_health']}")
    for k, v in rec.items():
        print(f"   {k}: fee={v['priority_fee_micro_lamports_per_cu']} tip={v['jito_tip']}")
    print("   brief:", c["agent_brief"])
    assert c["congestion_regime"] in ("low", "normal", "elevated", "congested", "extreme") and c["agent_brief"]
    assert rec["standard_landing"]["priority_fee_micro_lamports_per_cu"] is not None

    import app
    N._cache.clear()
    t0 = time.time()
    res = await asyncio.gather(app.v1_priority_fees_jito(), app.v1_epoch_tps_health(), app.v1_solana_execution_brief())
    print(f"== cold concurrent app handlers ({time.time()-t0:.2f}s) statuses={[x.status_code for x in res]}")
    assert all(x.status_code == 200 for x in res) and time.time() - t0 < 15

    orig_rpc, orig_get = N._rpc_call, N._get_text

    # fallback: primary mainnet RPC down -> publicnode
    N._cache.clear()
    async def no_mainnet(url, method, params=None):
        if url == MAINNET:
            raise RuntimeError("simulated mainnet-beta 429")
        return await orig_rpc(url, method, params)
    N._rpc_call = no_mainnet
    a = await N.priority_fees_jito(); b = await N.epoch_tps_health()
    print(f"== mainnet-beta down -> prio_rpc={a['prioritization_fees_rpc']['rpc']} observed_rpc={a['observed_priority_fees_recent_block']['rpc']} "
          f"epoch_rpc={b['epoch_info']['rpc']} errors={len(a['upstream_errors'])} {a['upstream_errors'][:2]}")
    assert a["prioritization_fees_rpc"]["rpc"] == "solana_rpc_publicnode" and b["epoch_info"]["rpc"] == "solana_rpc_publicnode"
    assert a["observed_priority_fees_recent_block"]["rpc"] == "solana_rpc_publicnode" and a["upstream_errors"]

    # coinbase down -> coinpaprika
    N._cache.clear()
    async def no_cb(url):
        if url == N.CB_PRICE_URL:
            raise RuntimeError("simulated coinbase outage")
        return await orig_get(url)
    N._get_text = no_cb
    a = await N.priority_fees_jito()
    print(f"== coinbase down -> price={a['sol_price']} errors={a['upstream_errors']}")
    assert a["sol_price"]["source"] == "coinpaprika"

    # jito down -> graceful
    N._cache.clear()
    async def no_jito(url):
        if url == N.JITO_URL:
            raise RuntimeError("simulated jito outage")
        return await orig_get(url)
    N._get_text = no_jito
    a = await N.priority_fees_jito(); c = await N.solana_execution_brief()
    print(f"== jito down -> available={a['jito_tip_floor']['available']} std_tip={c['recommendations']['standard_landing']['jito_tip']} regime={c['congestion_regime']}")
    assert a["jito_tip_floor"]["available"] is False and c["agent_brief"]

    # block sampling down -> RPC prio fees used as basis
    N._cache.clear()
    async def no_block(url, method, params=None):
        if method in ("getBlock", "getSlot"):
            raise RuntimeError("simulated getBlock failure")
        return await orig_rpc(url, method, params)
    N._rpc_call = no_block; N._get_text = orig_get
    a = await N.priority_fees_jito(); c = await N.solana_execution_brief()
    print(f"== getBlock down -> observed={a['observed_priority_fees_recent_block']} basis={c['congestion_basis']} regime={c['congestion_regime']} errors={a['upstream_errors']}")
    assert a["observed_priority_fees_recent_block"] is None and c["congestion_basis"] == "prioritization_fees_rpc"

    # all RPC down, jito + price up
    N._cache.clear()
    async def rpc_down(url, method, params=None):
        raise RuntimeError("simulated all RPC down")
    N._rpc_call = rpc_down
    a = await N.priority_fees_jito(); c = await N.solana_execution_brief()
    print(f"== all RPC down -> jito={a['jito_tip_floor']['available']} regime={c['congestion_regime']} sources_ok={a['sources_ok']}")
    assert a["jito_tip_floor"]["available"] and c["congestion_regime"] == "unknown"
    try:
        await N.epoch_tps_health(); print("   epoch_tps_health: unexpected success")
    except RuntimeError as ex:
        print("   epoch_tps_health -> error (502):", str(ex)[:100])
    N._rpc_call = orig_rpc

    # stale cache served when refresh fails
    N._cache.clear(); await N.priority_fees_jito()
    for k in list(N._cache):
        N._cache[k] = (0.0, N._cache[k][1])
    async def all_down(*args, **kw):
        raise RuntimeError("simulated total outage")
    N._rpc_call = all_down; N._get_text = all_down
    a = await N.priority_fees_jito(); b = await N.epoch_tps_health(); c = await N.solana_execution_brief()
    print(f"== refresh fails -> stale_cache={a['stale_cache']} stale_sources={len(a.get('stale_sources', []))} epoch_stale={b['stale_cache']} brief_stale={c['stale_cache']}")
    assert a["stale_cache"] is True and b["stale_cache"] is True and c["stale_cache"] is True

    # cold cache + total outage -> error
    N._cache.clear()
    try:
        await N.solana_execution_brief(); print("   cold total outage: unexpected success")
    except RuntimeError as ex:
        print("   cold total outage -> error (502):", str(ex)[:80])
    N._rpc_call = orig_rpc; N._get_text = orig_get
    print("ALL HANDLER TESTS PASSED")


async def cold():
    import subprocess, sys
    code = ("import asyncio,time,network as N\n"
            "async def m():\n"
            "  t=time.time(); await asyncio.gather(N.priority_fees_jito(), N.epoch_tps_health(), N.solana_execution_brief()); print(round(time.time()-t,2))\n"
            "asyncio.run(m())")
    print("== true cold start (fresh process, all 3 handlers):", subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip(), "s")


async def run():
    await main()
    await cold()


asyncio.run(run())
