"""Draw the liquid density figure (Fig. 5) from the frozen benchmark and lineage reports."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent/"reports"/"c35-benchmark-v2.json"

# Report key: (label, color, marker, filled). Colors and shapes match Fig. 4. Lineage models are in the SI.
MODELS = {
    "mW": ("mW", "#52514e", "^", True),
    "ML-mW": ("ML-mW", "#eda100", "D", True),
    "mlbop": ("ML-BOP", "#008300", "v", True),
    "886c4b43": ("LLM-mW", "#e34948", "s", True),
}
INK, MUTED = "#0b0b0b", "#8a8984"

plt.rcParams.update({
    "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": MUTED, "xtick.color": "#52514e", "ytick.color": "#52514e",
    "axes.labelcolor": INK, "pdf.fonttype": 42, "savefig.bbox": "tight",
})


def main():
    bench = json.loads(BENCH.read_text())
    models = bench["models"]
    refs = bench["references"]
    ref = refs["density_1bar_g_cm3"]
    tref = np.array(list(ref), dtype=float)

    fig, (curve, resid) = plt.subplots(2, 1, figsize=(3.4, 4.0), layout="constrained")

    curve.plot(tref, list(ref.values()), "o", ms=4, mfc="white", mec=INK, mew=.9, zorder=4)
    resid.axhline(0, color=INK, lw=.9)
    for i, (key, (label, color, marker, filled)) in enumerate(MODELS.items()):
        data = models[key]
        rho_t = data["rho_t"]
        t = np.array(list(rho_t), dtype=float)
        rho = np.array([r["mean"] for r in rho_t.values()])
        se = np.array([r["standard_error"] for r in rho_t.values()])
        fit = np.polyfit(t - 298.15, rho, 4, w=1/se)
        x = np.linspace(t[0], t[-1], 301)
        bold = label == "LLM-mW"
        mfc = color if filled else "white"
        curve.plot(x, np.polyval(fit, x - 298.15), color=color, lw=1.6 if bold else 1.0, zorder=3 if bold else 2)
        curve.plot(t, rho, marker, ms=3.5, color=color, mfc=mfc, mew=.9, zorder=3)

        keys = [k for k in ref if k in rho_t]
        dev = [1000*(rho_t[k]["mean"] - ref[k]) for k in keys]
        resid.errorbar(np.array(keys, dtype=float), dev, yerr=[1000*rho_t[k]["standard_error"] for k in keys],
                       color=color, marker=marker, ms=3.5, mfc=mfc, mew=.9, lw=1.6 if bold else 1.0, elinewidth=.8)


    # Inset: TMD of each model with one SE from the bootstrap. mW has no maximum above 253 K.
    tmd = resid.inset_axes([.07, .68, .42, .3])
    rows = [(k, v) for k, v in MODELS.items() if not models[k]["fit"]["tmd_below_range"]]
    tmd.axvline(277.1, color=INK, lw=.8)
    for y, (key, (label, color, marker, filled)) in enumerate(rows):
        t = models[key]["fit"]["tmd_K"]
        tmd.errorbar(t["point"], y, xerr=t["standard_error"], color=color, marker=marker, ms=3.5,
                     mfc=color if filled else "white", mew=.9, elinewidth=.9, capsize=0)
    tmd.set(ylim=(-.6, len(rows) - .4), xlim=(275, 283), yticks=[], xticks=[276, 278, 280, 282])
    tmd.text(277.0, len(rows) - .5, "water", fontsize=6, color=INK, ha="right", va="top")
    tmd.set_xlabel("TMD (K)", fontsize=6.5, labelpad=1)
    tmd.tick_params(labelsize=6, length=2, pad=1)
    tmd.spines["left"].set_visible(False)

    handles = [plt.Line2D([], [], color=c, marker=m, ms=3.5, mfc=c if f else "white", mew=.9, lw=1.0)
               for _, c, m, f in MODELS.values()]
    handles.append(plt.Line2D([], [], ls="none", marker="o", ms=4, mfc="white", mec=INK, mew=.9))
    leg = curve.legend(handles, [v[0] for v in MODELS.values()] + ["water"], ncol=2, fontsize=7, frameon=False,
                       loc="lower left", columnspacing=.8, handlelength=1.6, handletextpad=.4, borderaxespad=.2)
    for text in leg.get_texts():
        text.set_fontweight("bold" if text.get_text() == "LLM-mW" else "normal")
    curve.set(xlabel="Temperature (K)", ylabel=r"$\rho$ at 1 bar (g cm$^{-3}$)", xlim=(250, 337), ylim=(0.978, 1.0045),
              xticks=[260, 280, 300, 320, 340])
    curve.set_title("(a)", loc="left", fontsize=8, fontweight="bold")

    resid.set(xlabel="Temperature (K)", ylabel=r"$\rho-\rho_\mathrm{water}$ ($10^{-3}$ g cm$^{-3}$)",
              xlim=(250, 337), ylim=(-3.6, 10.5), yticks=[-2, 0, 2, 4, 6, 8, 10], xticks=[260, 280, 300, 320, 340])
    resid.set_title("(b)", loc="left", fontsize=8, fontweight="bold")


    out = HERE/"figures"/"density.pdf"
    fig.savefig(out)
    fig.savefig(out.with_suffix(".png"), dpi=200)
    print(out)


if __name__ == "__main__":
    main()
