"""Draw the oxygen-oxygen RDF figure at 298.15 K and 0.99705 g/cm3 against the Skinner et al. (2013) x-ray g_OO.

Model curves come from the same archived central-state NVT production checkpoints (3 replicas x 80 frames,
512 sites) that produced the RDF RMSE row of Table III (reports/c35-published-baselines-v1.json, `structure`).
Histograms are computed once from those checkpoints and cached in generated/rdf-298K.npz; pass --recompute to
rebuild the cache (needs the repository's LAMMPS build and .waterpot archives, no new MD).
"""
import argparse
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = HERE/"generated"/"rdf-298K.npz"
SKINNER = HERE/"evidence"/"reference"/"Skinner2013_gOO_295p15K.npz"
TARGET = HERE/"evidence"/"reference"/"rdf_target_and_screen.npz"
REPORT = ROOT/"reports"/"c35-published-baselines-v1.json"

# Report key: (label, color). Colors match Figs. 4-6.
MODELS = {
    "mW": ("mW", "#52514e"),
    "ML-mW": ("ML-mW", "#eda100"),
    "mlbop": ("ML-BOP", "#008300"),
    "886c4b43": ("LLM-mW", "#e34948"),
}
INK, MUTED = "#0b0b0b", "#8a8984"
WIDTH, R_MAX, FRAMES, SITES = 0.05, 10.0, 80, 512
RMSE_RANGE = (2.4, 5.8)  # protocols/c35-tier-a-v1.json "rdf"

plt.rcParams.update({
    "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": MUTED, "xtick.color": "#52514e", "ytick.color": "#52514e",
    "axes.labelcolor": INK, "pdf.fonttype": 42, "savefig.bbox": "tight",
})


def _replica(args):
    """Histogram of one replica's 80 production checkpoints, as in published_baselines._replica_structure."""
    rows, profile = args
    from waterpot.coordination_response import VOLUMES
    from waterpot.published_baselines import _frame
    from waterpot.store import sha256_file
    from waterpot.tail_restoring import rdf_histogram
    from waterpot.tier0 import _load_lammps
    edges = np.arange(0.0, R_MAX + WIDTH/2, WIDTH)
    module = _load_lammps(ROOT)
    by_step = {}
    for path, digest in rows:
        if sha256_file(Path(path)) != digest:
            raise ValueError(f"checkpoint checksum mismatch for {path}")
        step, x, box, _ = _frame(module, Path(path), profile, ROOT)
        if step % 25000 or not 0 < step <= 25000*FRAMES:
            continue
        if not np.isclose(box.prod(), VOLUMES[1], rtol=1e-6):
            raise ValueError("central checkpoint has an unexpected volume")
        by_step.setdefault(step, rdf_histogram(x, box, edges))
    if len(by_step) != FRAMES:
        raise RuntimeError(f"expected {FRAMES} checkpoints, found {len(by_step)}")
    return np.mean([by_step[s] for s in sorted(by_step)], axis=0), float(VOLUMES[1])


def recompute():
    sys.path[:0] = [str(ROOT), str(ROOT/"scripts")]
    from run_c35_published_baselines import structure_arms
    from waterpot.k2_confirmation import checkpoint_records
    arms = structure_arms()
    jobs, keys = [], []
    for key in MODELS:
        arm = arms[key]
        records = checkpoint_records(arm["namespace"], arm["campaign_id"], arm["profile"]["candidate_id"],
                                     298.15, 0.99705, ROOT)
        for replica in (0, 1, 2):
            jobs.append(([(p, d) for rep, p, d in records if rep == replica], arm["profile"]))
            keys.append(key)
    with ProcessPoolExecutor(len(jobs)) as pool:
        results = list(pool.map(_replica, jobs))
    edges = np.arange(0.0, R_MAX + WIDTH/2, WIDTH)
    shells = 4*np.pi/3*np.diff(edges**3)
    out = {"edges": edges}
    for key in MODELS:
        out[key] = np.array([h/(SITES*(SITES - 1)/2*shells/v) for (h, v), k in zip(results, keys) if k == key])
    CACHE.parent.mkdir(exist_ok=True)
    np.savez_compressed(CACHE, **out)


def check_rmse(data):
    """Per-replica RMSE on the analysis grid (0.05 A bins, 2.4-5.8 A), mean and SE, vs the Table III source."""
    ref = np.load(TARGET)
    target, r_t = ref["target"], ref["r_A"]
    mask = (r_t >= RMSE_RANGE[0]) & (r_t <= RMSE_RANGE[1])
    table = json.loads(REPORT.read_text())["structure"]
    for key, (label, _) in MODELS.items():
        g = data[key][:, :len(target)]
        rmse = np.sqrt(np.mean((g[:, mask] - target[mask])**2, axis=1))
        print(f"{label:7s} RMSE {rmse.mean():.4f} +/- {rmse.std(ddof=1)/math.sqrt(len(rmse)):.4f}"
              f"   report {table[key]['rdf_rmse']['mean']:.4f}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--recompute", action="store_true", help="rebuild the histogram cache from checkpoints")
    if parser.parse_args().recompute or not CACHE.exists():
        recompute()
    data = np.load(CACHE)
    check_rmse(data)
    edges = data["edges"]
    r = 0.5*(edges[1:] + edges[:-1])
    exp = np.load(SKINNER)
    r_x, g_x = exp["r_A"], exp["g"]

    fig, (top, diff) = plt.subplots(2, 1, figsize=(3.4, 3.0), sharex=True, layout="constrained",
                                    gridspec_kw={"height_ratios": [1.6, 1]})
    # Experiment as a dashed black line so it cannot be read as the solid grey mW line.
    top.plot(r_x, g_x, color=INK, lw=1.0, ls=(0, (4, 2)), zorder=5)
    diff.axvspan(2.4, 5.8, color="#ecebe8", lw=0, zorder=0)
    diff.text(5.75, .97, "RMSE range", transform=diff.get_xaxis_transform(), ha="right", va="top", fontsize=6.5,
              color="#52514e")
    diff.axhline(0, color=INK, lw=.8)
    g_exp = np.interp(r, r_x, g_x)
    for key, (label, color) in MODELS.items():
        bold = label == "LLM-mW"
        g = data[key].mean(axis=0)
        se = data[key].std(axis=0, ddof=1)/math.sqrt(len(data[key]))
        top.plot(r, g, color=color, lw=1.5 if bold else .9, zorder=4 if bold else 3)
        diff.fill_between(r, g - g_exp - se, g - g_exp + se, color=color, alpha=.25, lw=0)
        diff.plot(r, g - g_exp, color=color, lw=1.5 if bold else .9, zorder=4 if bold else 3)

    handles = [plt.Line2D([], [], color=c, lw=1.5 if l == "LLM-mW" else .9) for l, c in MODELS.values()]
    handles.append(plt.Line2D([], [], color=INK, lw=1.0, ls=(0, (4, 2))))
    leg = top.legend(handles, [v[0] for v in MODELS.values()] + ["X-ray (295 K)"], fontsize=7, frameon=False,
                     loc="upper right", handlelength=1.6, handletextpad=.4, borderaxespad=.2, labelcolor=INK)
    for text in leg.get_texts():
        text.set_fontweight("bold" if text.get_text() == "LLM-mW" else "normal")
    top.set(ylabel=r"$g_\mathrm{OO}(r)$", xlim=(2.0, 8.0), ylim=(0, None))
    top.set_title("(a)", loc="left", fontsize=8, fontweight="bold")
    diff.set(xlabel=r"$r$ ($\mathrm{\AA}$)", ylabel=r"$g_\mathrm{OO}-g_\mathrm{OO}^\mathrm{exp}$")
    diff.set_title("(b)", loc="left", fontsize=8, fontweight="bold")

    out = HERE/"figures"/"rdf.pdf"
    fig.savefig(out)
    fig.savefig(out.with_suffix(".png"), dpi=200)
    print(out)


if __name__ == "__main__":
    main()
