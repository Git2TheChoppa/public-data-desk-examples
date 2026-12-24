"""Direct handler tests against live DefiLlama APIs (bypasses payment)."""
import asyncio, json, time
import scanner


def m(x):
    return format(x or 0, ",.0f")


async def main():
    t = time.time(); p = await scanner.stablecoin_peg_risk(); print("stablecoin-peg-risk", round(time.time()-t, 2), "s")
    print("  source", json.dumps(p["source"]))
    print("  summary", json.dumps(p["summary"]))
    for s in p["stablecoins"][:10]:
        print("   #%s %s %s px=%s dev=%sbps %s mcap=$%s chg=%s %s risk=%s %s" % (s["rank"], s["symbol"], s["peg_currency"], s["price_usd"], s["peg_deviation_bps"], s["peg_status"], m(s["circulating_mcap_usd"]), s["supply_change_pct"], s["peg_mechanism"], s["risk_score"], s["risk_level"]))
    print("  alerts:")
    for a in p["depeg_risk_alerts"][:10]:
        print("   #%s %s risk=%s %s dev=%s mcap=$%s %s" % (a["rank"], a["symbol"], a["risk_score"], a["risk_level"], a["peg_deviation_bps"], m(a["circulating_mcap_usd"]), a["reasons"]))
    assert p["stablecoins"] and p["summary"]["total_circulating_mcap_usd"] > 1e11
    assert any(s["peg_deviation_bps"] is not None for s in p["stablecoins"])
    eur = [s for s in (await scanner.stablecoin_peg_risk(min_mcap_usd=1_000_000, limit=200))["stablecoins"] if s["peg_currency"] == "EUR"]
    print("  EUR-pegged sample:", [(s["symbol"], s["price_usd"], s["peg_reference_usd"], s["peg_deviation_bps"]) for s in eur[:3]])
    p2 = await scanner.stablecoin_peg_risk(); print("  cached call cache_hit", p2["cache_hit"])

    t = time.time(); b = await scanner.bridge_flows(); print("bridge-flows", round(time.time()-t, 2), "s")
    print("  source", json.dumps(b["source"]))
    print("  totals", json.dumps(b["totals"]), "bridges_tracked", b["bridges_tracked"])
    for r in b["bridges"][:8]:
        print("   #%s %s 24h=$%s 7d=$%s 30d=$%s %s" % (r["rank"], r["name"], m(r["volume_24h_usd"]), m(r["volume_7d_usd"]), m(r["volume_30d_usd"]), r.get("momentum", {}).get("label")))
    for c in b["chain_breakdown"][:8]:
        print("   chain #%s %s vol24h=$%s in=$%s out=$%s net=$%s %s" % (c["rank"], c["chain"], m(c["bridge_volume_24h_usd"]), m(c["incoming_24h_usd"]), m(c["outgoing_24h_usd"]), m(c["net_flow_24h_usd"]), c["flow_direction_24h"]))
    print("  top inflows", [(c["chain"], c["net_flow_24h_usd"]) for c in b["net_flow_momentum"]["top_inflows_24h"][:5]])
    print("  top outflows", [(c["chain"], c["net_flow_24h_usd"]) for c in b["net_flow_momentum"]["top_outflows_24h"][:5]])
    assert b["bridges"] and b["totals"]["volume_24h_usd"] > 0 and b["chain_breakdown"]

    t = time.time(); r = await scanner.chain_capital_rotation(); print("chain-capital-rotation", round(time.time()-t, 2), "s cache", r["cache_hit"])
    print("  summary", json.dumps(r["summary"]))
    for c in r["chains"][:12]:
        print("   #%s %s tvl=$%s stables=$%s st7d=%s%% bridgeNet24h=%s score=%s %s" % (c["rank"], c["chain"], m(c["tvl_usd"]), m(c["stablecoin_mcap_usd"]), c["stablecoin_supply_change_pct"]["7d"], c["bridge_net_flow_24h_usd"], c["rotation_score"], c["rotation_label"]))
    print("  top inflows", [(c["chain"], c["rotation_score"]) for c in r["top_inflows"][:5]])
    print("  top outflows", [(c["chain"], c["rotation_score"]) for c in r["top_outflows"][:5]])
    print("  spotlight", dict((k, (v or {}).get("rotation_label")) for k, v in r["spotlight"].items()))
    assert r["chains"] and r["summary"]["total_chain_tvl_usd"] > 0
    names = set(c["chain"] for c in r["chains"])
    assert set(["Base", "Ethereum", "Arbitrum", "Solana"]) <= names, names
    for obj in (p, b, r):
        json.dumps(obj)
    print("HANDLERS OK")

asyncio.run(main())
