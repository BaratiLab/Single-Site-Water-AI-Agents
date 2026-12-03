"""Draw the thermal-response figure (Fig. 4) for the mW family and LLM-mW from the frozen benchmark."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
LINEAGE = HERE.parent/"reports"/"c35-lineage-benchmark-v1.json"

# Report key (LLM-mW appears under its hash): (label, color, marker). Colors match Figs. 5 and 6.
MODELS = {
    "mW": ("mW", "#52514e", "^"),
    "ML-mW": ("ML-mW", "#eda100", "D"),
    "mlbop": ("ML-BOP", "#008300", "v"),
    "886c4b43": ("LLM-mW", "#e34948", "s"),
}
WATER = {"kappa": 45.25, "alpha": 257.3, "slope": 5.69}
INK, MUTED = "#0b0b0b", "#8a8984"

plt.rcParams.update({
    "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": MUTED, "xtick.color": "#52514e", "ytick.color": "#52514e",
    "axes.labelcolor": INK, "legend.frameon": False, "pdf.fonttype": 42,
    "savefig.bbox": "tight",
})


def main():
    models = json.loads(LINEAGE.read_text())["combined_models"]
    fig, left = plt.subplots(figsize=(3.4, 2.6), layout="constrained")

    # (a) alpha_P = kappa_T x (dP/dT)_rho. The line through the origin holds water's (dP/dT)_rho fixed, so a
    # model on it has water's thermal pressure and any model below it has too little.
    kx = np.linspace(0, 60, 2)
    left.plot(kx, WATER["slope"]*kx, color=INK, lw=.9, zorder=1)
    left.plot(WATER["kappa"], WATER["alpha"], "o", ms=6, mfc="white", mec=INK, mew=1.1, zorder=4)
    for key, (label, color, marker) in MODELS.items():
        m = models[key]
        k, a = m["compressibility"], m["expansion"]
        bold = label == "LLM-mW"
        left.errorbar(k["mean"]*1e6, a["mean"]*1e6, xerr=k["standard_error"]*1e6, yerr=a["standard_error"]*1e6,
                      ls="none", color=color, elinewidth=.9, zorder=2)
        left.plot(k["mean"]*1e6, a["mean"]*1e6, marker, ms=6 if bold else 5, color=color, zorder=3)
    left.set(xlim=(15, 58), ylim=(80, 300), xlabel=r"$\kappa_T$ ($10^{-6}$ bar$^{-1}$)",
             ylabel=r"$\alpha_P$ ($10^{-6}$ K$^{-1}$)")
    fig.canvas.draw()
    p0, p1 = left.transData.transform([(20, WATER["slope"]*20), (40, WATER["slope"]*40)])
    left.text(24, WATER["slope"]*24 + 5, r"$(\partial P/\partial T)_\rho$ of water", color=INK, fontsize=7,
              rotation=np.degrees(np.arctan2(p1[1] - p0[1], p1[0] - p0[0])), rotation_mode="anchor",
              ha="left", va="bottom")

    handles = [plt.Line2D([], [], ls="none", marker=m, ms=5, color=c) for _, c, m in MODELS.values()]
    handles.append(plt.Line2D([], [], ls="none", marker="o", ms=5, mfc="white", mec=INK, mew=1.1))
    leg = left.legend(handles, [v[0] for v in MODELS.values()] + ["water"], loc="lower right", fontsize=7,
                      handletextpad=.3, borderaxespad=.2)
    for text in leg.get_texts():
        text.set_fontweight("bold" if text.get_text() == "LLM-mW" else "normal")


    out = HERE/"figures"/"diagnosis.pdf"
    fig.savefig(out)
    fig.savefig(out.with_suffix(".png"), dpi=200)
    print(out)


if __name__ == "__main__":
    main()
