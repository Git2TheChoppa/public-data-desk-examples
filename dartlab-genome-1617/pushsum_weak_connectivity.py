#!/usr/bin/env python3
"""Push-sum on weakly connected (not strongly connected) directed graphs.

Target: ivxxbeats/DartLab-Genome tag v0.1.0-preview, commit 31a25e2038fe7c1e89965b9f1e69ca21f9af3a29,
engines/six-engine-preview/push_sum.py.

Question: the API notes say "disconnected graphs need not converge". On a graph that is weakly
connected but not strongly connected (mass flows one way between strongly connected components),
every node still converges, but generally not to the global mean. What does each node converge to,
and do the returned diagnostics (max_error, weight_error, mass_error) reveal that the global mean
was not reached?

References: exact rational (fractions.Fraction) re-implementation of the documented update for
steps <= 1000 (engine comparison); double-precision re-implementation with renormalisation for
long-run limits. Standard library only. Deterministic (seed 20261223).
"""
import json, os, random, sys, platform
from fractions import Fraction as F

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE_DIR = os.environ.get('DARTLAB_ENGINES_DIR', os.path.join(HERE, '..', 'repo', 'engines', 'six-engine-preview'))
if not os.path.isfile(os.path.join(ENGINE_DIR, 'push_sum.py')):
    sys.exit('push_sum.py not found in %s. Clone https://github.com/ivxxbeats/DartLab-Genome at tag '
             'v0.1.0-preview and set DARTLAB_ENGINES_DIR=<clone>/engines/six-engine-preview' % ENGINE_DIR)
sys.path.insert(0, ENGINE_DIR)
import push_sum  # noqa: E402


def out_sets(n, edges):
    out = [{i} for i in range(n)]
    for a, b in edges:
        out[a].add(b)
    return out


def exact_run(n, edges, init, steps):
    out = out_sets(n, edges)
    x = [F(v) for v in init]
    w = [F(1)] * n
    for _ in range(steps):
        y = [F(0)] * n
        v = [F(0)] * n
        for i in range(n):
            d = len(out[i])
            for j in sorted(out[i]):
                y[j] += x[i] / d
                v[j] += w[i] / d
        x, w = y, v
    return [a / b for a, b in zip(x, w)]


def exact_limit(n, edges, init, steps=3000):
    """Exact rational iteration. Returns floats of the exact ratios."""
    out = out_sets(n, edges)
    x = [F(v) for v in init]
    w = [F(1)] * n
    for _ in range(steps):
        y = [F(0)] * n
        v = [F(0)] * n
        for i in range(n):
            d = len(out[i])
            for j in sorted(out[i]):
                y[j] += x[i] / d
                v[j] += w[i] / d
        x, w = y, v
    return [float(a / b) for a, b in zip(x, w)]


def float_limit(n, edges, init, steps):
    out = out_sets(n, edges)
    x = [float(v) for v in init]
    w = [1.0] * n
    last_valid = list(x)
    for _ in range(steps):
        y = [0.0] * n
        v = [0.0] * n
        for i in range(n):
            d = len(out[i])
            for j in sorted(out[i]):
                y[j] += x[i] / d
                v[j] += w[i] / d
        mv = max(v)
        if min(v) < 1e-200 or mv > 1e200:
            v = [a / mv for a in v]
            y = [a / mv for a in y]
        x, w = y, v
        for i in range(n):
            if w[i] > 0:
                last_valid[i] = x[i] / w[i]
    res = []
    for i in range(n):
        if w[i] > 0:
            res.append(x[i] / w[i])
        else:
            res.append(last_valid[i])
    return res


def sccs(n, edges):
    adj = [[] for _ in range(n)]
    for a, b in edges:
        if a != b:
            adj[a].append(b)
    index = [None] * n
    low = [0] * n
    on = [False] * n
    stack = []
    comps = []
    counter = [0]

    def strong(v0):
        work = [(v0, 0)]
        while work:
            v, pi = work[-1]
            if pi == 0:
                index[v] = low[v] = counter[0]
                counter[0] += 1
                stack.append(v)
                on[v] = True
            recurse = False
            for k in range(pi, len(adj[v])):
                u = adj[v][k]
                if index[u] is None:
                    work[-1] = (v, k + 1)
                    work.append((u, 0))
                    recurse = True
                    break
                elif on[u]:
                    low[v] = min(low[v], index[u])
            if recurse:
                continue
            if low[v] == index[v]:
                comp = []
                while True:
                    u = stack.pop()
                    on[u] = False
                    comp.append(u)
                    if u == v:
                        break
                comps.append(comp)
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])

    for v in range(n):
        if index[v] is None:
            strong(v)
    comp_of = [0] * n
    for ci, comp in enumerate(comps):
        for v in comp:
            comp_of[v] = ci
    return comps, comp_of


def stationary_push(nodes, out):
    """Stationary distribution of the push chain restricted to a closed SCC (floats)."""
    S = set(nodes)
    pi = {v: 1.0 / len(nodes) for v in nodes}
    for _ in range(200000):
        new = {v: 0.0 for v in nodes}
        for i in nodes:
            d = len(out[i])
            for j in out[i]:
                if j in S:
                    new[j] += pi[i] / d
        tot = sum(new.values())
        new = {v: a / tot for v, a in new.items()}
        if max(abs(new[v] - pi[v]) for v in nodes) < 1e-15:
            return new
        pi = new
    return pi


def classify(n, edges):
    comps, comp_of = sccs(n, edges)
    k = len(comps)
    incoming = [set() for _ in range(k)]
    for a, b in edges:
        if comp_of[a] != comp_of[b]:
            incoming[comp_of[b]].add(comp_of[a])
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in edges:
        parent[find(a)] = find(b)
    weak = len({find(v) for v in range(n)}) == 1
    sources = [c for c in range(k) if not incoming[c]]
    return comps, comp_of, incoming, weak, sources


def engine(n, edges, init, steps):
    try:
        return push_sum.push_sum(dict(initial=list(init), edges=[list(e) for e in edges], steps=steps))
    except ValueError as ex:
        if 'underflow' in str(ex):
            return None
        raise


def source_predictions_ok(n, edges, init, limit, tol=1e-9):
    comps, comp_of, incoming, weak, sources = classify(n, edges)
    out = out_sets(n, edges)
    for c in sources:
        pi = stationary_push(comps[c], out)
        pred = sum(pi[v] * init[v] for v in comps[c]) / sum(pi.values())
        if any(abs(limit[v] - pred) > tol for v in comps[c]):
            return False
    return True


def case(name, n, edges, init, steps_list=(10, 50, 200, 1000)):
    comps, comp_of, incoming, weak, sources = classify(n, edges)
    gm = sum(init) / n
    limit = exact_limit(n, edges, init, 3000)
    rows = []
    for s in steps_list:
        e = engine(n, edges, init, s)
        if e is None:
            rows.append(dict(steps=s, engine='ValueError: Consensus weights underflow'))
            continue
        ex = exact_run(n, edges, init, s)
        num_err = max(abs(float(F(a) - b)) for a, b in zip(e['estimates'], ex))
        rows.append(dict(steps=s, estimates=[round(v, 9) for v in e['estimates']],
                         max_error=e['max_error'], weight_error=e['weight_error'], mass_error=e['mass_error'],
                         engine_vs_exact_max_abs_diff=num_err))
    return dict(name=name, n=n, edges=edges, initial=init, scc_count=len(comps),
                sccs=[sorted(c) for c in comps], weakly_connected=weak, strongly_connected=len(comps) == 1,
                source_sccs=[sorted(comps[c]) for c in sources],
                global_mean=gm, limit_estimates=limit,
                limit_equals_global_mean=all(abs(l - gm) < 1e-9 for l in limit),
                source_scc_limit_equals_stationary_weighted_internal_average=source_predictions_ok(n, edges, init, limit),
                runs=rows)


def random_weak_graph(rng, n):
    g = rng.randint(2, min(4, n - 1))
    perm = list(range(n))
    rng.shuffle(perm)
    cuts = sorted(rng.sample(range(1, n), g - 1))
    groups = []
    prev = 0
    for c in cuts + [n]:
        groups.append(perm[prev:c])
        prev = c
    edges = []
    for grp in groups:
        if len(grp) > 1:
            for i in range(len(grp)):
                edges.append([grp[i], grp[(i + 1) % len(grp)]])
            for _ in range(rng.randint(0, len(grp))):
                edges.append([rng.choice(grp), rng.choice(grp)])
    for gi in range(len(groups)):
        for gj in range(gi + 1, len(groups)):
            if rng.random() < 0.5:
                edges.append([rng.choice(groups[gi]), rng.choice(groups[gj])])
    return edges


def main():
    results = {'target': 'ivxxbeats/DartLab-Genome v0.1.0-preview @ 31a25e2038fe7c1e89965b9f1e69ca21f9af3a29',
               'python': sys.version, 'platform': platform.platform(), 'cases': []}
    hand = [
        ('A feeds B (two 3-cycles, bridge 2->3)', 6, [[0, 1], [1, 2], [2, 0], [2, 3], [3, 4], [4, 5], [5, 3]], [0, 0, 0, 9, 9, 9]),
        ('B feeds A (two 3-cycles, bridge 3->2)', 6, [[0, 1], [1, 2], [2, 0], [3, 2], [3, 4], [4, 5], [5, 3]], [0, 0, 0, 9, 9, 9]),
        ('one-way chain 0->1->2', 3, [[0, 1], [1, 2]], [3, 6, 12]),
        ('two sources into one sink cycle', 7, [[0, 1], [1, 0], [2, 3], [3, 2], [1, 4], [3, 4], [4, 5], [5, 6], [6, 4]], [2, 4, 10, 20, 0, 0, 0]),
        ('directed star, hub 0 -> leaves', 5, [[0, 1], [0, 2], [0, 3], [0, 4]], [10, 0, 0, 0, 0]),
        ('control: strongly connected directed ring n=6', 6, [[i, (i + 1) % 6] for i in range(6)], [0, 1, 2, 3, 4, 5]),
    ]
    for h in hand:
        results['cases'].append(case(*h))

    rng = random.Random(20261223)
    stats = dict(trials=0, engine_raised_underflow_at_1000=0, engine_exact_mismatch=0,
                 limit_not_global_mean=0, diagnostics_clean_but_not_global=0,
                 max_error_below_1e_6_but_not_global=0, source_prediction_failures=0)
    examples = []
    sink_ok = 0
    sink_graphs = 0
    while stats['trials'] < 300:
        n = rng.randint(3, 14)
        edges = random_weak_graph(rng, n)
        comps, comp_of, incoming, weak, sources = classify(n, edges)
        if not weak or len(comps) == 1:
            continue
        init = [rng.randint(-20, 20) for _ in range(n)]
        stats['trials'] += 1
        limit = exact_limit(n, edges, init, 3000)
        gm = sum(init) / n
        not_global = not all(abs(l - gm) < 1e-9 for l in limit)
        if not_global:
            stats['limit_not_global_mean'] += 1
        if not source_predictions_ok(n, edges, init, limit):
            stats['source_prediction_failures'] += 1
        outdeg = [set() for _ in range(len(comps))]
        for a, b in edges:
            if comp_of[a] != comp_of[b]:
                outdeg[comp_of[a]].add(comp_of[b])
        sinks = [c for c in range(len(comps)) if not outdeg[c]]
        sink_graphs += 1
        if all(abs(limit[v] - gm) < 1e-6 for c in sinks for v in comps[c]):
            sink_ok += 1
        e = engine(n, edges, init, 1000)
        if e is None:
            stats['engine_raised_underflow_at_1000'] += 1
            continue
        ex = exact_run(n, edges, init, 1000)
        if max(abs(float(F(a) - b)) for a, b in zip(e['estimates'], ex)) > 1e-9:
            stats['engine_exact_mismatch'] += 1
        if not_global and e['weight_error'] < 1e-9 and e['mass_error'] < 1e-9:
            stats['diagnostics_clean_but_not_global'] += 1
        if not_global and e['max_error'] < 1e-6:
            stats['max_error_below_1e_6_but_not_global'] += 1
        if len(examples) < 6:
            examples.append(dict(n=n, edges=edges, initial=init, sccs=[sorted(c) for c in comps],
                                 global_mean=gm, limit=[round(l, 6) for l in limit],
                                 max_error_at_1000=e['max_error'], weight_error=e['weight_error'],
                                 mass_error=e['mass_error']))
    stats['sink_limit_equals_global_mean_graphs'] = sink_ok
    stats['sink_checked_graphs'] = sink_graphs
    results['random_study'] = stats
    results['random_examples'] = examples
    with open(os.path.join(HERE, 'results.json'), 'w') as f:
        json.dump(results, f, indent=1)
    for c in results['cases']:
        ok = [r for r in c['runs'] if 'estimates' in r]
        last = ok[-1] if ok else None
        underflow = [r['steps'] for r in c['runs'] if 'engine' in r]
        print(f"{c['name']}: weak={c['weakly_connected']} strong={c['strongly_connected']} mean={c['global_mean']} "
              f"limit={[round(v, 6) for v in c['limit_estimates']]} global_reached={c['limit_equals_global_mean']} "
              f"src_pred_ok={c['source_scc_limit_equals_stationary_weighted_internal_average']} "
              + (f"last-ok step {last['steps']} max_error={last['max_error']:.6g} weight_error={last['weight_error']:.3g} "
                 f"mass_error={last['mass_error']:.3g} " if last else '')
              + f"num_diff={max((r['engine_vs_exact_max_abs_diff'] for r in ok), default=0):.3g} underflow_steps={underflow}")
    print(json.dumps(stats))


if __name__ == '__main__':
    main()
