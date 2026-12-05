"""Charts for the technical report: python deck/report/make_figs.py -> deck/report/fig/*.svg
Data: outputs/tabpfn_robustness.json (scripts/tabpfn_robustness.py), outputs/features_pred.csv,
the public leaderboard history, and the refusal tracing from the EDA."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("svg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parents[2]
FIG = Path(__file__).resolve().parent / "fig"
FIG.mkdir(exist_ok=True)
for f in ("D:/claude_tmp/fonts/Inter.ttf",):
    if Path(f).exists():
        font_manager.fontManager.addfont(f)
INK, INK2, SOFT, LINE = "#16181D", "#3D4350", "#5D636E", "#E6E1D6"
PFN, GB, RED, TEAL, GREEN = "#A86A12", "#9AA0AA", "#D52B1E", "#0D7680", "#1F8A4C"
plt.rcParams.update({"font.family": "Inter", "font.size": 8.5, "text.color": INK2, "axes.labelcolor": SOFT,
                     "xtick.color": SOFT, "ytick.color": SOFT, "axes.edgecolor": "#C9C3B6", "axes.linewidth": 0.7,
                     "svg.fonttype": "path", "axes.spines.top": False, "axes.spines.right": False})
ROB = json.loads((ROOT / "outputs" / "tabpfn_robustness.json").read_text())


def grid(ax):
    ax.yaxis.grid(True, color=LINE, lw=0.6)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def save(fig, name):
    fig.savefig(FIG / name, transparent=True, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)
    print(FIG / name)


# 1. refusal reasons (first fact explaining each of the 232 refused training invoices)
R = [["Missing mandatory field", 58], ["Vendor UID not on file", 38], ["Already paid (duplicate)", 31],
     ["IBAN of another vendor", 19], ["VAT does not add up", 18], ["IBAN differs from master", 15],
     ["Blacklisted name", 13], ["Blacklisted UID", 13], ["Blacklisted IBAN", 11], ["Total shifted by a decimal", 8],
     ["Invalid IBAN checksum", 8]][::-1]
fig, ax = plt.subplots(figsize=(3.35, 2.55))
ax.barh([r[0] for r in R], [r[1] for r in R], color=RED, height=0.62)
for i, (_, v) in enumerate(R):
    ax.text(v + 0.8, i, str(v), va="center", fontsize=7.5, color=INK)
ax.spines["bottom"].set_visible(False)
ax.set_xticks([])
ax.tick_params(length=0, labelsize=7.5)
save(fig, "refusals.svg")

# 2. learning curve: accuracy and share sent to review vs number of labelled invoices in context
sizes = list(ROB["curve"]["tabpfn"])
fig, axs = plt.subplots(1, 2, figsize=(6.9, 2.1))
for ax, key, title, fmt in [(axs[0], "acc", "Accuracy on held-out invoices", "{:.0f} %"),
                            (axs[1], "auto_wrong", "Wrong and decided automatically", "{:.1f} %")]:
    for kind, col, lab in [("tabpfn", PFN, "TabPFN v2, in context"), ("lgbm", GB, "LightGBM, trained")]:
        v = [ROB["curve"][kind][n][key] * 100 for n in sizes]
        ax.plot(range(len(sizes)), v, color=col, lw=2, marker="o", ms=4, label=lab)
    ax.set_xticks(range(len(sizes)), sizes)
    ax.set_xlabel("labelled invoices given to the model")
    ax.set_title(title, loc="left", fontsize=8.5, color=INK, fontweight="normal")
    grid(ax)
axs[0].set_ylim(60, 101)
axs[0].yaxis.set_major_formatter(lambda x, _: f"{x:.0f} %")
axs[1].yaxis.set_major_formatter(lambda x, _: f"{x:.0f} %")
axs[0].legend(frameon=False, fontsize=7.5, loc="lower right")
fig.tight_layout(w_pad=2.5)
save(fig, "curve.svg")

# 3. missing reads: wrong automatic decisions and share sent to a person
B = list(ROB["blank"]["tabpfn"])
lab = [f"{float(b) * 100:.0f} %" for b in B]
fig, axs = plt.subplots(1, 2, figsize=(6.9, 2.1))
for ax, key, title in [(axs[0], "auto_wrong", "Wrong and decided automatically"),
                       (axs[1], "review", "Sent to a person (0.15 < P < 0.85)")]:
    for kind, col, name in [("tabpfn", PFN, "TabPFN v2"), ("lgbm", GB, "LightGBM")]:
        v = [ROB["blank"][kind][b][key] * 100 for b in B]
        ax.plot(range(len(B)), v, color=col, lw=2, marker="o", ms=4, label=name)
        ax.annotate(f"{v[2]:.1f} %", (2, v[2]), textcoords="offset points", xytext=(6, -2 if kind == "tabpfn" else 4),
                    fontsize=7.5, color=col if kind == "tabpfn" else SOFT, fontweight="normal")
    ax.set_xticks(range(len(B)), lab)
    ax.set_xlabel("share of audit facts blanked on the held-out invoices")
    ax.set_title(title, loc="left", fontsize=8.5, color=INK, fontweight="normal")
    ax.yaxis.set_major_formatter(lambda x, _: f"{x:.0f} %")
    grid(ax)
axs[0].legend(frameon=False, fontsize=7.5, loc="upper left")
fig.tight_layout(w_pad=2.5)
save(fig, "blank.svg")

# 4. every public submission
SUB = [("Baseline", .777, "b"), ("Rules v1", .886, "h"), ("Rules v3", .905, "h"), ("Rules v2", .908, "h"),
       ("Final draft 1", .912, "f"), ("Rules v4", .922, "h"), ("Rules v5", .925, "h"), ("Classifier rerun", .939, "c"),
       ("Final draft 2", .947, "f"), ("Classifier v1", .950, "c"), ("Classifier v2", .951, "c"),
       ("Final v1", .98426, "f"), ("Final v2", .99884, "f"), ("Final v3", 1.0, "f")]
col = {"b": GB, "h": SOFT, "c": PFN, "f": TEAL}
fig, ax = plt.subplots(figsize=(3.6, 2.1))
ax.bar(range(len(SUB)), [s[1] - .75 for s in SUB], bottom=.75, color=[col[s[2]] for s in SUB], width=0.72)
for i, s in enumerate(SUB):
    if i in (0, 6, 10, 11, 12, 13):
        ax.text(i, s[1] + 0.004, f"{s[1]:.3f}".lstrip("0") if s[1] < 1 else "1.000", ha="center", fontsize=6.5, color=INK)
ax.set_ylim(.75, 1.02)
ax.set_xticks(range(len(SUB)), [str(i + 1) for i in range(len(SUB))], fontsize=7)
ax.set_xlabel("public submissions in order of score")
grid(ax)
from matplotlib.patches import Patch
ax.legend(handles=[Patch(color=col[k], label=n) for k, n in [("b", "Baseline"), ("h", "Hand rules"), ("c", "Classifier"), ("f", "Final pipeline")]],
          frameon=False, fontsize=7, loc="upper left", ncol=2)
save(fig, "progress.svg")
