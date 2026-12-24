"""Direct handler tests against live upstreams (bypasses payment)."""
import asyncio, json, time
import scanner

def show_oi(f):
    print("  venues", json.dumps(f["venues"]))
    print("  venue_totals", json.dumps(f["venue_totals"]))
    for b in f["leaderboard"]:
        print(f"   #{b['rank']} {b['symbol']} OI=${b['total_open_interest_usd']:,.0f} vol=${b['total_volume_24h_usd']:,.0f} oi/vol={b['oi_to_volume_ratio']} basis={b['avg_mark_index_basis_bps']}bps venues={b['venues_listed']}")
        for v, r in b["per_venue"].items():
            print(f"      {v:12s} {r['market']:10s} OI=${(r['open_interest_usd'] or 0):,.0f} vol=${(r['volume_24h_usd'] or 0):,.0f} oi/vol={r['oi_to_volume_ratio']} basis={r['mark_index_basis_bps']} fund8h={r['funding_rate_8h']}")

def show_ob(o):
    print("  venues", json.dumps(o["venues"]))
    a = o["aggregate"]
    for k, d in a["depth"].items():
        print(f"   agg {k}: bid=${d['bid_depth_usd']:,.0f} ask=${d['ask_depth_usd']:,.0f} imb={d['imbalance']}")
    print("   avg spread bps", a["avg_spread_bps"], "divergence", json.dumps(a["mid_price_divergence"]))
    for v, m in o["per_venue"].items():
        print(f"      {v:12s} {m['market']:10s} mid={m['mid_price']} spread={m['spread_bps']}bps reach={m['book_reach_pct']} " +
              " ".join(f"{k}:b=${d['bid_depth_usd']:,.0f}/a=${d['ask_depth_usd']:,.0f}/i={d['imbalance']}/cov={d['book_covers_band']}" for k, d in m["depth"].items()))

async def main():
    t = time.time(); f = await scanner.oi_leaderboard(limit=5); print("oi-leaderboard", round(time.time()-t, 2), "s"); show_oi(f)
    assert f["leaderboard"] and len(f["venues"]) >= 4
    t = time.time(); f2 = await scanner.oi_leaderboard(symbols="BTC,ETH"); print("oi-leaderboard BTC,ETH cached", round(time.time()-t, 3), "s cache_hit", f2["cache_hit"]); show_oi(f2)
    assert {b["symbol"] for b in f2["leaderboard"]} == {"BTC", "ETH"}
    for sym in ("BTC", "ETH"):
        t = time.time(); o = await scanner.orderbook_imbalance(sym); print(f"orderbook-imbalance {sym}", round(time.time()-t, 2), "s"); show_ob(o)
        assert o["per_venue"] and o["aggregate"]["depth"]["1.0%"]["total_depth_usd"] > 0
    t = time.time(); o2 = await scanner.orderbook_imbalance("BTC"); print("orderbook BTC cached", round(time.time()-t, 3), "s cache_hit", o2["cache_hit"])
    for sym in ("BTC", "ETH"):
        m = await scanner.market_microstructure(sym)
        print(f"market-microstructure {sym}: signal", json.dumps(m["signal"]))
        print("   funding", json.dumps(m["funding"]))
        assert m["signal"]["total_open_interest_usd"] > 0 and m["orderbook"]["per_venue"]
    for obj in (f, f2, o, m):
        json.dumps(obj)
    print("HANDLERS OK")

asyncio.run(main())
