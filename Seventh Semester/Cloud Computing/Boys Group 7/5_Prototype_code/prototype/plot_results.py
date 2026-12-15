"""Draw the benchmark results as PNG charts for the report, slides and video."""
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

r = json.load(open("results/benchmark_results.json"))
INK, TEAL, AMBER, GRID = "#0F1B2D", "#0E7C74", "#C2611A", "#CBD3CF"
plt.rcParams.update({"font.size": 13, "axes.edgecolor": GRID, "axes.labelcolor": INK,
                     "xtick.color": INK, "ytick.color": INK})

# 1. Latency by target (p50 bar + p95 whisker)
labels = ["Edge device\n(in-process ONNX)", "Campus edge server\n(HTTP, LAN)", "Cloud endpoint\n(HTTP, simulated WAN)"]
p50 = [t["p50_ms"] for t in r["timing"]]
p95 = [t["p95_ms"] for t in r["timing"]]
fig, ax = plt.subplots(figsize=(10, 5.2), dpi=160)
bars = ax.barh(labels[::-1], p50[::-1], color=[AMBER, TEAL, TEAL][::-1], height=0.55)
ax.errorbar(p95[::-1], range(3), xerr=0, fmt="|", color=INK, markersize=18, mew=2)
for i, (a, b) in enumerate(zip(p50[::-1], p95[::-1])):
    fmt = (lambda x: f"{x:.3f}") if b < 1 else (lambda x: f"{x:.1f}")
    ax.text(max(a, b) + 1.5, i, f"p50 {fmt(a)} ms · p95 {fmt(b)} ms", va="center", color=INK)
ax.set_xlim(0, max(p95) * 1.6)
ax.set_xlabel("Latency per request (ms)")
ax.set_title("Running the model on campus avoids the network round trip", loc="left", color=INK, fontsize=15, weight="bold")
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="x", color=GRID, linewidth=0.8)
ax.set_axisbelow(True)
fig.text(0.01, 0.01, "200 requests per target, same risk model. Cloud = local server behind a proxy adding ~40 ms RTT (simulation).",
         fontsize=10, color="#46536A")
fig.tight_layout(rect=(0, 0.04, 1, 1))
fig.savefig("results/latency_chart.png")

# 2. Version comparison on the new-term holdout
v = r["versions"]
fig, ax = plt.subplots(figsize=(8, 4.6), dpi=160)
names = ["risk-v1 (term-1 data)", "risk-v2 (retrained, term-2 data)"]
vals = [v["risk-v2"]["champion_auc_on_this_holdout"], v["risk-v2"]["auc"]]
ax.plot([0, 1], vals, color=GRID, linewidth=2, zorder=1)
ax.scatter([0, 1], vals, s=[160, 220], color=["#8A9590", TEAL], zorder=2)
for i, val in enumerate(vals):
    ax.text(i, val + 0.006, f"AUC {val:.3f}", ha="center", color=INK, weight="bold")
ax.set_xlim(-0.5, 1.5)
ax.set_xticks([0, 1], names)
ax.axhline(0.80, color=AMBER, linestyle="--", linewidth=1.5)
ax.text(1.45, 0.802, "quality gate 0.80", color=AMBER, fontsize=11, ha="right", va="bottom")
ax.set_ylim(0.75, 0.9)
ax.set_ylabel("ROC AUC on term-2 holdout")
ax.set_title("Retraining after drift lifts AUC on new-term data", loc="left", color=INK, fontsize=15, weight="bold")
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout()
fig.savefig("results/version_chart.png")
print("charts written to results/")
