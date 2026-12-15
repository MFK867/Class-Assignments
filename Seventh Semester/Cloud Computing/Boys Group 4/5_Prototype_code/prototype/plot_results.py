"""Charts from results/*.json (palette matches the presentation)."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

R = Path(__file__).parent / "results"
NAVY, BLUE, TEAL, AMBER, RED, GREY = "#0B1F3A", "#1F4E79", "#0B7A80", "#F2A93B", "#C23B3B", "#5B6B7F"
plt.rcParams.update({"font.family": "DejaVu Sans", "axes.spines.top": False, "axes.spines.right": False})

b = json.load(open(R / "benchmark_results.json"))["transport_ms"]
fig, axs = plt.subplots(1, 2, figsize=(9, 3.6), sharey=False)
labels = ["Plain HTTP\n(no protection)", "TLS 1.3", "Mutual TLS\n(TLS 1.3 + client cert)"]
for ax, key, title in zip(axs, ("new_connection", "reused_connection"), ("New connection per request", "Reused connection (keep-alive)")):
    p50 = [b[m][key]["p50"] for m in ("plain", "tls", "mtls")]
    p95 = [b[m][key]["p95"] for m in ("plain", "tls", "mtls")]
    ax.bar(range(3), p50, color=[GREY, TEAL, BLUE], width=0.55)
    ax.scatter(range(3), p95, marker="_", s=900, color=NAVY, zorder=3, linewidths=2)
    for i, (a, c) in enumerate(zip(p50, p95)):
        ax.text(i, c + max(p95) * 0.04, f"{a:.2f} ms", ha="center", fontsize=9, color=NAVY)
    ax.set_xticks(range(3)); ax.set_xticklabels(labels, fontsize=8)
    ax.set_title(title, fontsize=10, color=NAVY, loc="left"); ax.set_ylim(0, max(p95) * 1.25)
    ax.set_ylabel("Latency per request (ms)", fontsize=8)
fig.suptitle("Cost of encryption in transit: 200 requests per target (bar = p50, tick = p95)", fontsize=10, color=NAVY, x=0.01, ha="left")
fig.tight_layout(); fig.savefig(R / "tls_latency_chart.png", dpi=170); plt.close(fig)

d = json.load(open(R / "dry_run_results.json"))
sev = ["Critical", "High", "Medium", "Low"]
fig, ax = plt.subplots(figsize=(6.4, 3.4))
x = range(len(sev))
bef = [d["scan_before"][s] for s in sev]; aft = [d["scan_after"][s] for s in sev]
ax.bar([i - 0.2 for i in x], bef, width=0.38, color=RED, label="Insecure stack")
ax.bar([i + 0.2 for i in x], aft, width=0.38, color=TEAL, label="Hardened baseline")
for i, (a, c) in enumerate(zip(bef, aft)):
    ax.text(i - 0.2, a + 0.2, str(a), ha="center", fontsize=9); ax.text(i + 0.2, c + 0.2, str(c), ha="center", fontsize=9)
ax.set_xticks(list(x)); ax.set_xticklabels(sev); ax.set_ylabel("Findings", fontsize=9)
ax.set_title("Policy-as-code scan: findings by severity", fontsize=10, color=NAVY, loc="left"); ax.legend(frameon=False, fontsize=8)
fig.tight_layout(); fig.savefig(R / "findings_chart.png", dpi=170); plt.close(fig)
print("charts written")
