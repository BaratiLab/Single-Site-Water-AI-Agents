"""Draw the lineage figure (Fig. 3): each frozen model's benchmark errors on the path from mW to LLM-mW."""
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

HERE = Path(__file__).resolve().parent
LINEAGE = HERE.parent/"reports"/"c35-lineage-benchmark-v1.json"
INK, MUTED, FAINT = "#0b0b0b", "#52514e", "#8a8984"

# Report key: display name. mW-polynomial, c34 and c35 are checkpoints 1 to 3.
ROWS = {"mW": "mW", "mW-polynomial": "Checkpoint 1", "c34": "Checkpoint 2",
        "786c9e00": "Checkpoint 3", "886c4b43": "LLM-mW"}
# (label, getter, water value, error kind, tolerance, fitted from checkpoint 2 on). Tolerances follow the
# property score in the SI: the error at which a property is no longer useful.
WATER_TMD = 277.1
COLS = [
    (r"$\rho_{298}$", lambda m: m["ambient_density"], .99705, "rel", .01, True),
    (r"$\Delta H_\mathrm{vap}$", lambda m: m["cohesion"], 43.99, "rel", .10, True),
    (r"$\kappa_T$", lambda m: m["compressibility"]*1e6, 45.25, "rel", .50, True),
    (r"$\alpha_P$", lambda m: m["expansion"]*1e6, 257.3, "rel", .50, True),
    ("RDF RMSE", lambda m: m["rdf_rmse"], 0, "abs", .30, True),
    ("TMD", lambda m: None if m["tmd_below_range"] else m["tmd"]["point"], WATER_TMD, "abs", 15, False),
    (r"$\rho$ RMSE", lambda m: 1000*m["rho_rmse"]["rmse_g_cm3"], 0, "abs", 10, False),
    (r"$\rho_{1000}$", lambda m: m["density_1000bar"], 1.0379, "rel", .02, False),
    (r"$D_\infty$", lambda m: m["diffusion_inf"]*1e5, 2.30, "log", math.log(4), False),
]

plt.rcParams.update({
    "font.size": 8, "axes.edgecolor": FAINT, "xtick.color": MUTED, "ytick.color": MUTED,
    "axes.labelcolor": INK, "pdf.fonttype": 42, "savefig.bbox": "tight",
})


def mean(x):
    return x["mean"] if isinstance(x, dict) else x


def error(value, ref, kind):
    if value is None:  # no density maximum above 253 K
        return None
    if kind == "rel":
        return value/ref - 1
    if kind == "log":
        return math.log(value/ref)
    return value - ref


def text_for(label, err, kind, value):
    if value is None:
        return "none"
    if label == "TMD":
        return f"{err:+.1f} K".replace("-", "\u2212")
    if kind == "rel":
        return "0.0%" if abs(err) < 5e-4 else f"{100*err:+.1f}%".replace("-", "\u2212")
    if kind == "log":
        return f"{math.exp(err):.1f}$\\times$"
    return f"{value:.2f}" if label == "RDF RMSE" else f"{value:.1f}"


GAP = .35  # space between the fitted and held-out columns


def x0(c):
    return c + (GAP if not COLS[c][5] else 0)


def heat(ax, models):
    # One sequential hue that no model uses, so red keeps meaning LLM-mW in every figure.
    cmap = LinearSegmentedColormap.from_list("err", ["#ffffff", "#d9d0ee", "#8a6fc9", "#4b2f8f"])
    for r, (key, name) in enumerate(ROWS.items()):
        m = models[key]
        for c, (label, get, ref, kind, tol, fitted) in enumerate(COLS):
            value = get({k: mean(v) if k not in ("tmd", "rho_rmse") else v for k, v in m.items()})
            err = error(value, ref, kind)
            score = 1.0 if err is None else min(1.0, abs(err)/tol)
            ax.add_patch(plt.Rectangle((x0(c), r), 1, 1, fc=cmap(score), ec="white", lw=1.5))
            ink = "white" if score > .62 else INK
            ax.text(x0(c) + .5, r + .5, text_for(label, err, kind, value), ha="center", va="center",
                    fontsize=6.3, color=ink)
    n = len(COLS)
    ax.set(xlim=(0, n + GAP), ylim=(len(ROWS), -1.15))
    ax.set_xticks([])
    for c, col in enumerate(COLS):
        ax.text(x0(c) + .5, -.3, col[0], ha="center", va="center", fontsize=8, color=INK)
    nfit = sum(col[5] for col in COLS)
    for lo, hi, label in ((0, nfit, "fitted from checkpoint 2 onward"), (nfit + GAP, n + GAP, "held out for LLM-mW")):
        ax.plot([lo + .08, hi - .08], [-.68, -.68], color=FAINT, lw=.8, solid_capstyle="butt")
        ax.text((lo + hi)/2, -.8, label, ha="center", va="bottom", fontsize=7, color=MUTED)
    ax.tick_params(length=0, pad=2)
    ax.set_yticks([r + .5 for r in range(len(ROWS))], list(ROWS.values()))
    for tick in ax.get_yticklabels():
        tick.set_fontweight("bold" if tick.get_text() == "LLM-mW" else "normal")
    for side in ax.spines.values():
        side.set_visible(False)
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(0, 1))
    cb = plt.colorbar(sm, ax=ax, fraction=.025, pad=.015)
    cb.set_label("error / tolerance", fontsize=7)
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=6.5, length=2)


def main():
    models = json.loads(LINEAGE.read_text())["combined_models"]
    fig, ax = plt.subplots(figsize=(7.05, 2.1), layout="constrained")
    heat(ax, models)
    out = HERE/"figures"/"lineage.pdf"
    fig.savefig(out)
    fig.savefig(out.with_suffix(".png"), dpi=200)
    print(out)


if __name__ == "__main__":
    main()
