"""Draw the SI thermal-response figure: alpha_P against kappa_T for every benchmarked model except the off-scale spline model, and the final
coefficient change predicted by archive reweighting against the change measured by fresh MD."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
LINEAGE = HERE.parent/"reports"/"c35-lineage-benchmark-v1.json"
EVIDENCE = HERE/"evidence"/"reports"

# Report key: (label, color, marker, filled). Colors match the main-text figures.
MODELS = {
    "mW": ("mW", "#52514e", "^", True),
    "ML-mW": ("ML-mW", "#eda100", "D", True),
    "mlbop": ("ML-BOP", "#008300", "v", True),
    "mW-polynomial": ("Checkpoint 1", "#52514e", "^", False),
    "c34": ("Checkpoint 2", "#e34948", "o", False),
    "786c9e00": ("Checkpoint 3", "#e34948", "D", False),
    "886c4b43": ("LLM-mW", "#e34948", "s", True),
}
WATER = {"kappa": 45.25, "alpha": 257.3, "slope": 5.69}
INK, MUTED = "#0b0b0b", "#8a8984"

plt.rcParams.update({
    "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": MUTED, "xtick.color": "#52514e", "ytick.color": "#52514e",
    "axes.labelcolor": INK, "legend.frameon": False, "pdf.fonttype": 42, "savefig.bbox": "tight",
})


def main():
    models = json.loads(LINEAGE.read_text())["combined_models"]
    confirm = json.loads((EVIDENCE/"c35-k2-confirmation-v1.json").read_text())["differences"]["expansion"]
    design = json.loads((EVIDENCE/"c35-tail-restoring-k2-v1-design-deviation-1.json").read_text())
    replica_gains = np.array([r["free_energy"]["alpha_K_inverse"] for r in design["nominee"]["replicas"]]) - design["anchor"]["alpha"]
    archive_gain = replica_gains.mean()

    fig, (left, right) = plt.subplots(1, 2, figsize=(7.05, 2.75), gridspec_kw={"width_ratios": [1.5, 1]},
                                      layout="constrained")

    # (a) Lines through the origin hold (dP/dT)_rho fixed.
    kx = np.linspace(0, 60, 2)
    for slope, ls in ((4.0, (0, (3, 2))), (WATER["slope"], "-"), (11.0, (0, (3, 2)))):
        left.plot(kx, slope*kx, color=INK if slope == WATER["slope"] else MUTED, lw=.8, ls=ls, zorder=1)
        k = 280/slope if 280/slope < 56 else 55
        left.text(k - .6, slope*k, f"{slope:g}" + (" (water)" if slope == WATER["slope"] else ""),
                  fontsize=6.5, color=MUTED, ha="right", va="top")
    left.plot(WATER["kappa"], WATER["alpha"], "o", ms=6, mfc="white", mec=INK, mew=1.1, zorder=4)
    handles, labels = [], []
    for key, (label, color, marker, filled) in MODELS.items():
        m = models[key]
        k, a = m["compressibility"], m["expansion"]
        left.errorbar(k["mean"]*1e6, a["mean"]*1e6, xerr=k["standard_error"]*1e6,
                      yerr=a["standard_error"]*1e6, ls="none", color=color, elinewidth=.8, zorder=2)
        style = dict(ls="none", marker=marker, ms=5, color=color, mfc=color if filled else "white", mew=1.0)
        left.plot(k["mean"]*1e6, a["mean"]*1e6, zorder=3, **style)
        handles.append(plt.Line2D([], [], **style))
        labels.append(label)
    handles.append(plt.Line2D([], [], ls="none", marker="o", ms=5, mfc="white", mec=INK, mew=1.1))
    labels.append("water")
    left.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, -0.22), fontsize=6.5, ncol=4,
                handletextpad=.3, columnspacing=.8)
    left.set(xlim=(15, 58), ylim=(80, 330), xlabel=r"$\kappa_T$ ($10^{-6}$ bar$^{-1}$)",
             ylabel=r"$\alpha_P$ ($10^{-6}$ K$^{-1}$)")
    left.set_title("(a)", loc="left", fontsize=8, fontweight="bold")

    # (b) Change in alpha_P from checkpoint 3 to LLM-mW. Thick bar one SE, thin bar the 95% interval.
    right.axvline(0, color=MUTED, lw=.7)
    # Open diamonds are the three replica predictions, the filled diamond their mean.
    right.plot(replica_gains*1e6, [1]*len(replica_gains), "D", ls="none", mfc="white", mec=MUTED, ms=4)
    right.plot(archive_gain*1e6, 1, "D", color=MUTED, ms=5)
    d, se = confirm["difference"]*1e6, confirm["standard_error"]*1e6
    right.plot([confirm["lower_95"]*1e6, confirm["upper_95"]*1e6], [0, 0], color="#e34948", lw=.8)
    right.plot([d - se, d + se], [0, 0], color="#e34948", lw=2.4, solid_capstyle="butt")
    right.plot(d, 0, "s", color="#e34948", ms=5)
    right.set(yticks=[0, 1], yticklabels=["Fresh MD", "Archive\nreweighting"], ylim=(-.6, 1.6), xlim=(-25, 85),
              xlabel=r"$\Delta\alpha_P$, LLM-mW minus checkpoint 3 ($10^{-6}$ K$^{-1}$)")
    right.tick_params(axis="y", length=0)
    right.set_title("(b)", loc="left", fontsize=8, fontweight="bold")

    out = HERE/"figures"/"response-si.pdf"
    fig.savefig(out)
    fig.savefig(out.with_suffix(".png"), dpi=200)
    print(out)


if __name__ == "__main__":
    main()
