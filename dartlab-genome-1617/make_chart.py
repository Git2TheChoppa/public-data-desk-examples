#!/usr/bin/env python3
"""Summary chart for the push-sum weak-connectivity study (POIDH Base #1617 / Discussion #12)."""
import json, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
d = json.load(open(os.path.join(HERE, "results.json")))

plt.rcParams.update({
    "font.size": 9.5, "axes.titlesize": 11, "axes.titleweight": "bold",
    "figure.facecolor": "#0f172a", "axes.facecolor": "#1e293b", "text.color": "#f8fafc",
    "axes.labelcolor": "#e2e8f0", "xtick.color": "#cbd5e1", "ytick.color": "#cbd5e1",
    "axes.edgecolor": "#475569", "grid.color": "#334155",
})
fig, axes = plt.subplots(2, 2, figsize=(14, 9), dpi=170)
fig.suptitle("DartLab Genome push_sum on weakly connected (not strongly connected) digraphs\n"
             "POIDH Base #1617 'Can Your Agent Break DartLab Genome?' / Discussion #12",
             fontsize=13, fontweight="bold", y=0.98)

# A: hand cases, global mean vs limit per node group
ax = axes[0, 0]
cases = d["cases"]
short = ["A feeds B\n(2 cycles)", "B feeds A\n(2 cycles)", "chain\n0>1>2", "two sources\n> sink", "out-star\nhub>leaves", "control\nring (strong)"]
x = np.arange(len(cases))
gm = [c["global_mean"] for c in cases]
lo = [min(c["limit_estimates"]) for c in cases]
hi = [max(c["limit_estimates"]) for c in cases]
for off, vals, col, lab in ((-0.25, gm, "#38bdf8", "global mean (initial_mean)"), (0, lo, "#f59e0b", "lowest node limit"), (0.25, hi, "#ef4444", "highest node limit")):
    ax.bar(x + off, vals, 0.24, color=col, label=lab)
    for xi, v in zip(x + off, vals):
        ax.text(xi, v + 0.25, f"{v:g}", ha="center", va="bottom", fontsize=7, color="#e2e8f0")
ax.set_ylim(0, 17)
ax.axhline(0, color="#94a3b8", lw=0.8)
ax.set_xticks(x); ax.set_xticklabels(short, fontsize=8)
ax.set_ylabel("value")
ax.set_title("A. Hand cases: node limits vs global mean")
ax.legend(fontsize=7.8, facecolor="#0f172a", edgecolor="#475569", loc="upper right")
ax.grid(axis="y", ls="--", alpha=0.5)

# B: two-sources-into-sink trajectories from engine runs
ax = axes[0, 1]
c = [c for c in cases if c["name"].startswith("two sources")][0]
steps = [r["steps"] for r in c["runs"] if "estimates" in r]
groups = {"source {0,1}": [0, 1], "source {2,3}": [2, 3], "sink cycle {4,5,6}": [4, 5, 6]}
cols = {"source {0,1}": "#f59e0b", "source {2,3}": "#ef4444", "sink cycle {4,5,6}": "#34d399"}
for g, idx in groups.items():
    ys = []
    for r in c["runs"]:
        if "estimates" in r:
            ys.append(float(np.mean([r["estimates"][i] for i in idx])))
    ax.plot(steps, ys, marker="o", lw=2.2, color=cols[g], label=g)
lim = c["limit_estimates"]
ax.scatter([1500] * 3, [lim[0], lim[2], lim[4]], marker="D", s=40,
           color=[cols[g] for g in groups], zorder=5)
ax.axhline(c["global_mean"], color="#38bdf8", ls="--", lw=1.6, label=f"global mean = {c['global_mean']:.3f}")
ax.set_xscale("log")
ax.set_xlabel("steps (log scale); diamonds = exact limit at 3000 steps")
ax.set_ylabel("mean estimate in component")
ax.set_title("B. Two sources into one sink: sources keep local averages")
ax.legend(fontsize=7.8, facecolor="#0f172a", edgecolor="#475569", loc="center right")
ax.grid(True, ls="--", alpha=0.5)

# C: random study counts
ax = axes[1, 0]
rs = d["random_study"]
labels = ["limit differs\nfrom global mean", "returned normally,\nweight_error and\nmass_error < 1e-9", "raised 'weights\nunderflow' at\nsteps = 1000", "max_error < 1e-6\nyet not global", "engine differs from\nexact rational\nreplay"]
vals = [rs["limit_not_global_mean"], rs["diagnostics_clean_but_not_global"], rs["engine_raised_underflow_at_1000"],
        rs["max_error_below_1e_6_but_not_global"], rs["engine_exact_mismatch"]]
cols = ["#ef4444", "#f59e0b", "#a78bfa", "#34d399", "#34d399"]
bars = ax.bar(labels, vals, color=cols, width=0.6)
for b, v in zip(bars, vals):
    ax.text(b.get_x() + b.get_width() / 2, v + 5, f"{v}/300", ha="center", fontsize=9, fontweight="bold")
ax.set_ylim(0, 350)
ax.set_ylabel("random weakly connected, not strongly connected digraphs")
ax.set_title("C. 300 random digraphs (n = 3..14, seed 20261223)")
ax.tick_params(axis="x", labelsize=7.6)
ax.grid(axis="y", ls="--", alpha=0.5)

# D: sink components
ax = axes[1, 1]
single = rs["sink_limit_equals_global_mean_graphs"]
multi = rs["sink_checked_graphs"] - single
bars = ax.bar(["one sink component\nsink limit = global mean", "one sink component\nsink limit != global mean",
               "several sink components\nsink limits != global mean"],
              [single, 0, multi], color=["#34d399", "#64748b", "#ef4444"], width=0.55)
for b, v in zip(bars, [single, 0, multi]):
    ax.text(b.get_x() + b.get_width() / 2, v + 4, f"{v}/300", ha="center", fontsize=9.5, fontweight="bold")
ax.set_ylim(0, 300)
ax.set_ylabel("graphs")
ax.set_title("D. Sink components recover the global mean iff the sink is unique")
ax.tick_params(axis="x", labelsize=8)
ax.grid(axis="y", ls="--", alpha=0.5)

fig.text(0.5, 0.012, "ivxxbeats/DartLab-Genome v0.1.0-preview @ 31a25e20 | push_sum.py SHA-256 1db48f98...f9b3f0 | "
         "CPython 3.13.5 stdlib only | deterministic seed 20261223", ha="center", fontsize=8.5, color="#94a3b8")
plt.tight_layout(rect=[0, 0.03, 1, 0.93])
plt.savefig(os.path.join(HERE, "dartlab_1617_summary.png"), dpi=170)
print("saved")
