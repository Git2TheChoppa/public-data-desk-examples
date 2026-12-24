"""Direct handler tests against live DefiLlama APIs (bypasses payment)."""
import asyncio, json, time
import scanner


def m(x):
    return format(x or 0, ",.0f")


async def main():
    t = time.time(); p = await scanner.protocol_revenue(); print("protocol-revenue", round(time.time()-t, 2), "s")
    print("  source", json.dumps(p["source"]))
    print("  summary", json.dumps({k: v for k, v in p["summary"].items() if k != "top_categories_by_fees_24h"}))
    print("  top cats", [(c["category"], c["share_pct"]) for c in p["summary"]["top_categories_by_fees_24h"][:6]])
    for r in p["protocols"][:10]:
        print("   #%s %s [%s] fees24h=$%s rev24h=$%s take30d=%s rev7dchg=%s%% mom=%s" % (r["rank"], r["name"], r["category"], m(r["fees_usd"]["24h"]), m(r["revenue_usd"]["24h"]), r["revenue_to_fee_take_rate"]["30d"], r["revenue_change_pct"]["7d_vs_prior_7d"], r["momentum_7d"]["label"]))
    assert p["protocols"] and p["summary"]["fees"]["total_24h_usd"] > 0 and p["summary"]["revenue"]["total_24h_usd"] > 0
    assert any(r["revenue_to_fee_take_rate"]["30d"] is not None for r in p["protocols"])
    pb = await scanner.protocol_revenue(chain="base", category="Dexs", limit=5); print("  base+Dexs", pb["filters"], [(r["name"], r["fees_usd"]["24h"]) for r in pb["protocols"]])
    assert pb["protocols"] and pb["filters"]["chain"] == "Base"
    p2 = await scanner.protocol_revenue(); print("  cached call cache_hit", p2["cache_hit"]); assert p2["cache_hit"]
    for bad in (dict(chain="notachain"), dict(category="notacat")):
        try:
            await scanner.protocol_revenue(**bad); raise SystemExit("expected LookupError")
        except LookupError as e:
            print("  404 path ok:", str(e)[:60])

    t = time.time(); d = await scanner.dex_volume_leaders(); print("dex-volume-leaders", round(time.time()-t, 2), "s")
    print("  summary", json.dumps(d["summary"]))
    for r in d["dexs"][:10]:
        print("   #%s %s vol24h=$%s 7d=$%s share=%s%% 1d=%s%% 7d=%s%% %s" % (r["rank"], r["name"], m(r["volume_usd"]["24h"]), m(r["volume_usd"]["7d"]), r["market_share_pct"]["24h"], r["change_pct"]["1d"], r["change_pct"]["7d"], r["momentum"]["label"]))
    print("  parents", [(x["name"], m(x["volume_24h_usd"]), x["market_share_24h_pct"]) for x in d["by_parent_protocol"][:6]])
    print("  top chains", [(x["chain"], m(x["volume_24h_usd"]), x["share_pct"]) for x in d["top_chains_by_volume_24h"][:8]])
    print("  gainers", d["top_gainers_1d_min_1m_volume"])
    assert d["dexs"] and d["summary"]["total_24h_usd"] > 0 and d["top_chains_by_volume_24h"]
    db = await scanner.dex_volume_leaders(chain="Base", limit=5); print("  Base", db["filters"], db["summary"]["total_24h_usd"], [(r["name"], r["volume_usd"]["24h"]) for r in db["dexs"]])
    assert db["dexs"] and db["summary"]["total_24h_usd"] > 0

    t = time.time(); e = await scanner.fee_efficiency_screen(); print("fee-efficiency-screen", round(time.time()-t, 2), "s cache", e["cache_hit"])
    print("  summary", json.dumps(e["summary"]))
    for r in e["by_fees_to_tvl_yield"][:12]:
        print("   #%s %s [%s] tvl=$%s annFees=$%s feeYield=%s%% revYield=%s%% mcap=$%s(%s) P/F=%s P/S=%s %s" % (r["rank"], r["name"], r["category"], m(r["tvl_usd"]), m(r["annualized_fees_usd"]), r["fees_to_tvl_yield_pct"], r["revenue_to_tvl_yield_pct"], m(r["mcap_usd"]), r["mcap_scope"], r["pf_ratio"], r["ps_ratio"], r["momentum_7d"]["label"]))
    print("  lowest P/F", [(x["name"], x["pf_ratio"], x["mcap_scope"]) for x in e["lowest_pf"][:8]])
    print("  lowest P/S", [(x["name"], x["ps_ratio"], x["mcap_scope"]) for x in e["lowest_ps"][:8]])
    print("  top rev/TVL", [(x["name"], x["revenue_to_tvl_yield_pct"]) for x in e["by_revenue_to_tvl_yield"][:6]])
    assert e["by_fees_to_tvl_yield"] and e["summary"]["protocols_screened"] > 20 and e["lowest_pf"]
    for obj in (p, d, e):
        json.dumps(obj)
    import resource; print("  peak rss MB", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024))
    print("HANDLERS OK")

asyncio.run(main())
