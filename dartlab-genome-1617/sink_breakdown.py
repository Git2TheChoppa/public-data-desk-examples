#!/usr/bin/env python3
"""Follow-up: split the 300 seeded random graphs by number of sink SCCs.

Replays the same graph and initial-value sequence as pushsum_weak_connectivity.py
(seed 20261223) and computes limits with the renormalised double-precision
iteration (float_limit, 20000 steps) instead of exact rationals, which is fast.
Standard library only. Set DARTLAB_ENGINES_DIR as for pushsum_weak_connectivity.py.
"""
import random
import pushsum_weak_connectivity as P

rng = random.Random(20261223)
trials = 0
single = single_global = multi = multi_not_global = 0
while trials < 300:
    n = rng.randint(3, 14)
    edges = P.random_weak_graph(rng, n)
    comps, comp_of, incoming, weak, sources = P.classify(n, edges)
    if not weak or len(comps) == 1:
        continue
    init = [rng.randint(-20, 20) for _ in range(n)]
    trials += 1
    limit = P.float_limit(n, edges, init, 20000)
    gm = sum(init) / n
    outdeg = [set() for _ in comps]
    for a, b in edges:
        if comp_of[a] != comp_of[b]:
            outdeg[comp_of[a]].add(comp_of[b])
    sinks = [c for c in range(len(comps)) if not outdeg[c]]
    sink_global = all(abs(limit[v] - gm) < 1e-6 for c in sinks for v in comps[c])
    if len(sinks) == 1:
        single += 1
        single_global += sink_global
    else:
        multi += 1
        multi_not_global += not sink_global

print(f"graphs={trials}")
print(f"one_sink_scc={single} one_sink_scc_limit_equals_global_mean={single_global}")
print(f"several_sink_sccs={multi} several_sink_sccs_some_sink_not_global_mean={multi_not_global}")
