"""Direct handler tests against live upstreams (bypasses payment)."""
import asyncio, json, time
import scanner

async def main():
    t = time.time(); f = await scanner.funding_arb(limit=5); t1 = time.time() - t
    print("funding-arb", round(t1, 2), "s", json.dumps(f["venues"]), f["counts"], "pairs", len(f["arb_pairs"]))
    for p in f["arb_pairs"]:
        print("  ", p["symbol"], "short", p["short_venue"], p["short_funding_apr_pct"], "long", p["long_venue"], p["long_funding_apr_pct"], "spread_apr", p["spread_apr_pct"])
    assert f["arb_pairs"] and f["top_positive_funding"]
    t = time.time(); f2 = await scanner.funding_arb(limit=5); print("funding-arb cached", round(time.time() - t, 3), "s cache_hit", f2["cache_hit"])
    y = await scanner.defi_yields(chain="Base", min_tvl=1_000_000, stablecoin_only=False, limit=5)
    print("defi-yields matched", y["matched_pools"])
    for r in y["top_by_apy"]:
        print("  ", r["project"], r["symbol"], "apy", r["apy"], "base", r["apy_base"], "reward", r["apy_reward"], "tvl", r["tvl_usd"], "il", r["il_risk"])
    assert y["top_by_apy"]
    ys = await scanner.defi_yields(chain="Base", stablecoin_only=True, limit=3)
    print("defi-yields stablecoin_only", [(r["project"], r["symbol"], r["apy"], r["stablecoin"]) for r in ys["top_by_apy"]])
    s = await scanner.yield_arb_snapshot()
    print("snapshot stable yields", len(s["base_stablecoin_yields"]), "arb pairs", len(s["perp_funding_arb_pairs"]))
    print("  best carry:", json.dumps(s["delta_neutral_carry"]["best"])[:400])
    assert s["base_stablecoin_yields"] and s["perp_funding_arb_pairs"] and s["delta_neutral_carry"]["best"]
    for obj in (f, y, s):
        json.dumps(obj)
    print("HANDLERS OK")

asyncio.run(main())
