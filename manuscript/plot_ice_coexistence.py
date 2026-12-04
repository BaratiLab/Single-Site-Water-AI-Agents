"""Draw the ice coexistence figure (SI Fig. S1) from the ice v3 report with deviation 2."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
ICE = HERE.parent/"reports"/"ice-coexistence-v3-deviation-2.json"

# Report key: (label, color, marker). Colors match Fig. 4.
MODELS = {
    "mW": ("mW", "#52514e", "^"),
    "ML-mW": ("ML-mW", "#eda100", "D"),
    "ML-BOP": ("ML-BOP", "#008300", "v"),
    "c36": ("LLM-mW", "#e34948", "s"),
}
TM_WATER, TM_MW = 273.15, 274.6
INK, MUTED = "#0b0b0b", "#8a8984"

plt.rcParams.update({
    "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": MUTED, "xtick.color": "#52514e", "ytick.color": "#52514e",
    "axes.labelcolor": INK, "pdf.fonttype": 42, "savefig.bbox": "tight",
})


def main():
    report = json.loads(ICE.read_text())
    results, votes = report["results_by_model"], report["replica_votes"]
    fig, bottom = plt.subplots(figsize=(3.4, 1.9), layout="constrained")

    # Coexistence outcome of each replica. Filled grows, open melts, a cross is undecided.
    rows = {"mW": 1.3, "c36": 0}
    bottom.axvline(TM_WATER, color=INK, lw=.9)
    bottom.text(TM_WATER + .4, -.5, "water $T_m$", fontsize=6.5, color=INK, va="center", ha="left")
    for key, y in rows.items():
        label, color, marker = MODELS[key]
        lo, hi = results[key]["Tm_interval_K"]
        bottom.add_patch(plt.Rectangle((lo, y - .38), hi - lo, .76, fc=color, alpha=.12, lw=0))
        # Bracket under the replicas: T_m lies between the highest growth and the lowest melting temperature.
        yb = y - .5
        bottom.plot([lo, lo, hi, hi], [yb + .07, yb, yb, yb + .07], color=color, lw=.9)
        bottom.text(hi + .5, yb, f"$T_m$ {lo:g}$-${hi:g} K", fontsize=6.5, color=INK, va="center")
        for t, entry in votes[key].items():
            for r, outcome in entry["replicas"].items():
                yy = y + .22 - .22*int(r)
                if outcome == "unresolved":
                    bottom.plot(float(t), yy, "x", ms=4.5, mew=1.1, color=color)
                else:
                    bottom.plot(float(t), yy, "o", ms=4.5, mew=1.1, color=color,
                                mfc=color if outcome == "growth" else "white")
    bottom.plot(TM_MW, 1.8, "v", ms=4, color=MODELS["mW"][1])
    bottom.text(TM_MW + .5, 1.8, "published mW $T_m$", fontsize=6.5, color="#52514e", va="center")
    handles = [plt.Line2D([], [], ls="none", marker=m, ms=4.5, mew=1.1, color="#52514e", mfc=mfc)
               for m, mfc in (("o", "#52514e"), ("o", "white"), ("x", None))]
    bottom.legend(handles, ["ice grows", "ice melts", "undecided"], ncol=3, fontsize=6.5, frameon=False,
                  loc="lower center", bbox_to_anchor=(0.5, 1.0), handletextpad=.2, columnspacing=1.0)
    bottom.set_yticks(list(rows.values()), [MODELS[k][0] for k in rows])
    for tick in bottom.get_yticklabels():
        tick.set_fontweight("bold" if tick.get_text() == "LLM-mW" else "normal")
    bottom.tick_params(axis="y", length=0)
    bottom.set(xlim=(267, 308), ylim=(-.65, 2.3), xlabel="Temperature (K)")

    out = HERE/"figures"/"ice-coexistence.pdf"
    fig.savefig(out)
    fig.savefig(out.with_suffix(".png"), dpi=200)
    print(out)


if __name__ == "__main__":
    main()
