#!/usr/bin/env python3
import json
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

with open("/workspace/poidh-dartlab-1618/results.json") as f:
    data = json.load(f)

plt.rcParams.update({
    "font.size": 9.5,
    "axes.titlesize": 11,
    "axes.titleweight": "bold",
    "figure.facecolor": "#0f172a",
    "axes.facecolor": "#1e293b",
    "text.color": "#f8fafc",
    "axes.labelcolor": "#e2e8f0",
    "xtick.color": "#cbd5e1",
    "ytick.color": "#cbd5e1",
    "axes.edgecolor": "#475569",
    "grid.color": "#334155",
})

fig, axes = plt.subplots(2, 2, figsize=(13.5, 8.8), dpi=180)
fig.suptitle(
    "DartLab Genome v0.1.0-preview — Agent Research Laboratory Study (POIDH Base #1618 / Discussion #8)",
    fontsize=13, fontweight="bold", color="#f8fafc", y=0.97
)

# Panel A: Matched Baseline (60 tasks)
ax = axes[0, 0]
fam = data["pillar1_matched_baseline"]["by_family"]
labels = ["Ramsey\nWitness", "Conn->PS\nGate", "Push-Sum\nConv.", "M/M/1\nP95 SLA", "Regret\nCert.", "Causal\nID"]
keys = ["ramsey_witness", "connectivity_pushsum_gate", "push_sum_convergence", "queue_mm1_p95_sla", "regret_matching_cert", "causal_identification"]
no_g = [fam[k]["no_genome"] for k in keys]
raw_g = [fam[k]["raw_genome"] for k in keys]
grd_g = [fam[k]["guarded_genome"] for k in keys]
x = np.arange(len(labels))
w = 0.25
ax.bar(x - w, no_g, w, label="No-Genome (32/60 = 53.3%)", color="#64748b")
ax.bar(x, raw_g, w, label="Raw Genome (41/60 = 68.3%)", color="#38bdf8")
ax.bar(x + w, grd_g, w, label="Guarded Genome (60/60 = 100%)", color="#34d399")
ax.set_xticks(x)
ax.set_xticklabels(labels, fontsize=8.5)
ax.set_ylim(0, 13.4)
ax.set_ylabel("Tasks Passed (out of 10)")
ax.set_title("A. Matched-Baseline Benchmark (60 Tasks)")
ax.grid(axis="y", linestyle="--", alpha=0.5)
ax.legend(loc="upper center", ncol=1, fontsize=7.6, facecolor="#0f172a", edgecolor="#475569")

# Panel B: Hazard 1 (connectivity -> push_sum failure breakdown on 1,000 digraphs)
ax = axes[0, 1]
h1 = data["pillar2_integration_hazards"]["hazard1_conn_to_pushsum"]
cats = ["Passed\nconnectivity.graph\n(LCF = 1.0)", "Not Strongly\nConnected", "Silent Push-Sum\nFailure (err > 0.1)", "Strongly Conn.\n& Converged"]
vals = [
    h1["graphs_passing_connectivity_1_0"],
    h1["not_strongly_connected"],
    h1["push_sum_wrong_mean_gt_0_1"],
    h1["graphs_passing_connectivity_1_0"] - h1["push_sum_wrong_mean_gt_0_1"],
]
colors = ["#38bdf8", "#f59e0b", "#ef4444", "#34d399"]
bars = ax.bar(cats, vals, color=colors, width=0.55)
for b, v in zip(bars, vals):
    ax.text(b.get_x() + b.get_width()/2, v + 22, f"{v}\n({v/10:.1f}%)", ha="center", va="bottom", fontsize=8.5, fontweight="bold")
ax.set_ylim(0, 1160)
ax.set_ylabel("Directed Graphs (n = 8, p = 0.22)")
ax.set_title("B. Hazard 1: Undirected Gate -> Directed Push-Sum")
ax.grid(axis="y", linestyle="--", alpha=0.5)

# Panel C: Hazard 2 (causal.estimate RMSE explosion while |estimate - ipw| == 0.0)
ax = axes[1, 0]
sweep = data["pillar2_integration_hazards"]["hazard2_causal_est_eq_ipw"]["imbalance_sweep"]
props = [s["propensity_stratum1"] for s in sweep]
rmses = [s["rmse_vs_true_ate_2"] for s in sweep]
diffs = [s["max_abs_est_minus_ipw"] for s in sweep]
x_labels = [f"{int(p*100)}%" for p in props]
ax.plot(x_labels, rmses, marker="o", linewidth=2.4, color="#f43f5e", label="Empirical RMSE vs True ATE (4.0x rise)")
ax.plot(x_labels, diffs, marker="s", linewidth=2.2, linestyle="--", color="#34d399", label="max |estimate - ipw| = 0.0 (300/300 bit-identical)")
for i, r in enumerate(rmses):
    ax.annotate(f"{r:.2f}", (x_labels[i], r), textcoords="offset points", xytext=(0, 7), ha="center", fontsize=8.5, color="#fda4af")
ax.set_xlabel("Minority-Arm Propensity in Stratum Z=1")
ax.set_ylabel("Error / Divergence")
ax.set_ylim(-0.2, 3.25)
ax.set_title("C. Hazard 2: Causal estimate == ipw Illusion (n=300)")
ax.grid(True, linestyle="--", alpha=0.5)
ax.legend(loc="upper left", fontsize=8, facecolor="#0f172a", edgecolor="#475569")

# Panel D: 6-Engine Pipeline Topology Comparison (Ramsey C5 vs Star S5 vs Path P5)
ax = axes[1, 1]
p3 = data["pillar3_six_engine_pipeline"]
t_names = ["Ramsey C5\n(Engine 1)", "Star S5", "Path P5"]
worst_lcf = [p3["connectivity"]["Ramsey_C5"]["worst_single_node_lcf"], p3["connectivity"]["Star_S5"]["worst_single_node_lcf"], p3["connectivity"]["Path_P5"]["worst_single_node_lcf"]]
util = [p3["queue_mm1"]["Ramsey_C5"]["utilization"], p3["queue_mm1"]["Star_S5"]["utilization"], p3["queue_mm1"]["Path_P5"]["utilization"]]
x2 = np.arange(len(t_names))
b1 = ax.bar(x2 - 0.18, worst_lcf, 0.34, label="Worst-Node Surviving LCF (higher=better)", color="#38bdf8")
b2 = ax.bar(x2 + 0.18, util, 0.34, label="Post-Failure M/M/1 Utilization rho (<1 stable)", color="#f59e0b")
ax.axhline(1.0, color="#ef4444", linestyle="--", linewidth=1.6, label="M/M/1 Stability Cliff (rho = 1.0)")
for b, v in zip(b1, worst_lcf):
    ax.text(b.get_x()+b.get_width()/2, v+0.06, f"{v:.2f}", ha="center", fontsize=8.5, fontweight="bold")
for b, v in zip(b2, util):
    lbl = f"{v:.1f} (OK)" if v < 1 else f"{v:.1f} (BLOWUP)"
    ax.text(b.get_x()+b.get_width()/2, v+0.06, lbl, ha="center", fontsize=8, fontweight="bold", color="#34d399" if v < 1 else "#fca5a5")
ax.set_xticks(x2)
ax.set_xticklabels(t_names)
ax.set_ylim(0, 3.35)
ax.set_ylabel("Metric Value")
ax.set_title("D. 6-Engine Pipeline: Ramsey C5 Wins Minimax (99.99%)")
ax.grid(axis="y", linestyle="--", alpha=0.5)
ax.legend(loc="upper left", fontsize=7.8, facecolor="#0f172a", edgecolor="#475569")

fig.text(
    0.5, 0.012,
    f"Commit 31a25e20 (v0.1.0-preview) | Deterministic Seed 20261223 | Replay SHA-256: {data['sha256_deterministic_payload'][:24]}... | Python 3.13 stdlib-only",
    ha="center", fontsize=8.5, color="#94a3b8"
)
plt.tight_layout(rect=[0, 0.03, 1, 0.94])
plt.savefig("/workspace/poidh-dartlab-1618/dartlab_1618_summary.png", dpi=180)
print("SAVED PNG OK")
