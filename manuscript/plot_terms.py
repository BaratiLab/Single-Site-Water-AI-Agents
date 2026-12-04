"""Draw the model-terms figure (Fig. 2): pair energy, coordination embedding and angular weight.

LLM-mW curves are evaluated from potential/c36.params with the same parameter parsing and the
same function definitions as potential/cg_moment.cpp, so they are exactly what the LAMMPS
plugin computes (the radial-tail correction is part of the cubic spline out to 6.0 A).

Angular normalisation. Both models write the three-body energy at bead i as
    L * sum_{j<k} g(r_ij) g(r_ik) (cos theta_jik + 1/3)^2.
For mW, L = lambda*epsilon = 599.464 kJ/mol and g(r) = exp(gamma*sigma/(r - a*sigma)).
For LLM-mW, L = l0 = 597.548 kJ/mol and g(r) = w(r). Panel (c) plots the dimensionless weight
g(r) * sqrt(L / L_mW), so that L_mW * g(r_ij) g(r_ik) is the angular prefactor in kJ/mol for
both models and the amplitude difference in l0 is kept in the curves.

Coordination ranges in panel (b) are frozen from final configurations of the v3 ice campaign
(.waterpot/ice-coexistence-v3/jobs): c36 bulk liquid at 295 and 300 K (4 x 2400 beads) and c36
ice Ih at 273.15 K and 1 bar (3 x 2400 beads). Run with --recompute to regenerate them.
"""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
PARAMS = HERE/"potential"/"c36.params"
JOBS = HERE.parent/".waterpot"/"ice-coexistence-v3"/"jobs"

MW_COLOR, LLM_COLOR = "#52514e", "#e34948"
INK, MUTED = "#0b0b0b", "#8a8984"
KCAL = 4.184

# mW (Molinero and Moore 2009), energies converted to kJ/mol.
EPS, SIG, A_CUT, LAM, GAM = 6.189*KCAL, 2.3925, 1.8, 23.15, 1.2
A_SW, B_SW = 7.049556277, 0.6022245584

# Frozen n_i statistics (5th, 50th, 95th percentile; mean) from --recompute.
LIQUID_N = (2.133, 2.552, 2.928, 2.543)
ICE_N = (1.942, 2.130, 2.322, 2.130)

plt.rcParams.update({
    "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": MUTED, "xtick.color": "#52514e", "ytick.color": "#52514e",
    "axes.labelcolor": INK, "pdf.fonttype": 42, "savefig.bbox": "tight",
})


def read_params(path):
    """Parse a parameter file in the order used by CGJoint::coeff."""
    t = [float(v) for v in path.read_text().split()]
    m = int(t[0])
    p = {"lam": t[1], "rc": t[2], "knots": np.array(t[3:3 + m])}
    i = 3 + m + 4*(m - 1)
    p["coef"] = np.array(t[3 + m:i]).reshape(m - 1, 4)
    p["K2"], p["K1"], p["n0"], p["rd"] = t[i:i + 4]
    p["A3"], p["A4"], p["nstar"], p["bcoord"], p["nref"] = t[i + 4:i + 9]
    deg = int(t[i + 9])
    p["q"] = np.array(t[i + 10:i + 11 + deg])
    j = i + 11 + deg
    p["angular_poly"], p["l0"], p["l1"], p["l2"], p["nrefpoly"], p["h3"], p["h4"] = t[j:j + 7]
    assert p["angular_poly"] == 1 and p["l1"] == 0 and p["l2"] == 0 and p["A3"] == 0 and p["h3"] == 0
    return p


def pair_llm(p, r):
    """CGJoint::radial: clamped cubic spline, quartic wall below the first knot, zero beyond the last."""
    k, c = p["knots"], p["coef"]
    out = np.zeros_like(r)
    for idx, x in enumerate(r):
        if x >= k[-1]:
            continue
        if x < k[0]:
            z = x - k[0]
            out[idx] = c[0, 3] + c[0, 2]*z + 1e4*z**4
            continue
        b = 0
        while b < len(k) - 2 and x > k[b + 1]:
            b += 1
        z = x - k[b]
        a = c[b]
        out[idx] = ((a[0]*z + a[1])*z + a[2])*z + a[3]
    return out


def weight_llm(p, r):
    s = np.clip(1 - r**2/p["rc"]**2, 0, None)
    return s**3*np.polyval(p["q"][::-1], s)**2


def embedding(p, n):
    d = n - p["n0"]
    under = np.clip(1 - n/p["nstar"], 0, None)
    return p["K1"]*d + p["K2"]*d**2 + p["h4"]*d**4 + p["A4"]*under**4


def pair_mw(r):
    out = np.zeros_like(r)
    m = r < A_CUT*SIG
    x = r[m]
    out[m] = A_SW*EPS*(B_SW*(SIG/x)**4 - 1)*np.exp(SIG/(x - A_CUT*SIG))
    return out


def weight_mw(r):
    out = np.zeros_like(r)
    m = r < A_CUT*SIG
    out[m] = np.exp(GAM*SIG/(r[m] - A_CUT*SIG))
    return out


def coordination(path, rd):
    d = np.load(path)
    x, box = d["positions"], d["box"]
    n = np.empty(len(x))
    for i in range(len(x)):
        dx = x - x[i]
        dx -= box*np.round(dx/box)
        r2 = (dx**2).sum(1)
        r2[i] = np.inf
        n[i] = (np.clip(1 - r2/rd**2, 0, None)**3).sum()
    return n


def recompute(p):
    sets = {"liquid 295-300 K": sorted(JOBS.glob("coexistence-c36-295-r*/liquid/final.npz"))
            + sorted(JOBS.glob("coexistence-c36-300-r*/liquid/final.npz")),
            "ice 273.15 K": sorted(JOBS.glob("density-c36-273.15-r*-solid/solid/final.npz"))}
    for name, files in sets.items():
        n = np.concatenate([coordination(f, p["rd"]) for f in files])
        q = np.percentile(n, [5, 50, 95])
        print(f"{name}: {len(files)} frames, {len(n)} beads, p5/p50/p95 = {q.round(3)}, mean = {n.mean():.3f}, "
              f"mean E = {embedding(p, n).mean():.3f} kJ/mol")


def main():
    p = read_params(PARAMS)
    if "--recompute" in sys.argv:
        recompute(p)
        return
    lam_mw = LAM*EPS
    assert abs(p["rc"] - A_CUT*SIG) < 1e-9

    fig, (pair, emb, ang) = plt.subplots(1, 3, figsize=(7.05, 2.3), layout="constrained")

    # (a) Pair energy.
    r = np.linspace(2.0, 6.2, 1401)
    pair.axhline(0, color=MUTED, lw=.6)
    pair.plot(r, pair_mw(r), color=MW_COLOR, lw=1.0, label="mW")
    pair.plot(r, pair_llm(p, r), color=LLM_COLOR, lw=1.6, label="LLM-mW")
    pair.set(xlabel="$r$ (Å)", ylabel=r"$\phi(r)$ (kJ mol$^{-1}$)", xlim=(2.0, 6.2), ylim=(-30, 20),
             xticks=[2, 3, 4, 5, 6])
    pair.axvline(A_CUT*SIG, color=MUTED, lw=.6, ls=":")
    pair.text(A_CUT*SIG - .05, -14, "mW cutoff", color=INK, fontsize=6.5, rotation=90, va="center", ha="right")
    pair.legend(frameon=False, fontsize=7, loc="lower right", handlelength=1.6)
    pair.set_title("(a)", loc="left", fontsize=8, fontweight="bold")
    tail = pair.inset_axes([.4, .64, .58, .35])
    rt = np.linspace(3.9, 6.2, 400)
    tail.axhline(0, color=MUTED, lw=.5)
    tail.plot(rt, pair_mw(rt), color=MW_COLOR, lw=.9)
    tail.plot(rt, pair_llm(p, rt), color=LLM_COLOR, lw=1.3)
    tail.axvline(A_CUT*SIG, color=MUTED, lw=.5, ls=":")
    tail.set_xlim(3.9, 6.2)
    tail.set_ylim(-.06, .03)
    tail.set_xticks([4, 5, 6])
    tail.set_yticks([-.05, 0])
    tail.tick_params(labelsize=6.5, length=2, pad=1)

    # (b) Embedding energy.
    n = np.linspace(0, 4.6, 600)
    lo, _, hi, _ = LIQUID_N
    ilo, _, ihi, _ = ICE_N
    emb.axvspan(lo, hi, color=LLM_COLOR, alpha=.12, lw=0)
    emb.axvspan(ilo, ihi, color="#3b6fb6", alpha=.12, lw=0)
    emb.axhline(0, color=MW_COLOR, lw=1.0, label="mW")
    no_pen = dict(p, A4=0.0)
    emb.plot(n, embedding(p, n), color=LLM_COLOR, lw=1.6, label="LLM-mW")
    emb.plot(n, embedding(no_pen, n), color=LLM_COLOR, lw=.8, ls=(0, (2, 1.5)), label="no penalty")
    emb.legend(frameon=False, fontsize=6.5, loc="upper left", handlelength=1.6, borderaxespad=.1,
               bbox_to_anchor=(.02, .9))
    for x, lab in ((p["n0"], r"$n_0$"), (p["nstar"], r"$n_*$")):
        emb.axvline(x, color=MUTED, lw=.6, ls=":")
        emb.text(x + .06, -8.6, lab, color=INK, fontsize=7, va="bottom")
    emb.text((lo + hi)/2 + .08, 1.1, "liquid", color=INK, fontsize=6.5, ha="left", va="bottom")
    emb.text((ilo + ihi)/2 - .05, 1.1, "ice", color=INK, fontsize=6.5, ha="right", va="bottom")
    emb.set(xlabel=r"Coordination $n_i$", ylabel=r"Embedding energy (kJ mol$^{-1}$)", xlim=(0, 4.6),
            ylim=(-9, 2.2), xticks=[0, 1, 2, 3, 4])
    emb.set_title("(b)", loc="left", fontsize=8, fontweight="bold")

    # (c) Angular weight, both scaled to the mW amplitude lambda*epsilon.
    ra = np.linspace(2.2, 4.6, 600)
    g_llm = weight_llm(p, ra)*np.sqrt(p["l0"]/lam_mw)
    ang.plot(ra, weight_mw(ra), color=MW_COLOR, lw=1.0)
    ang.plot(ra, g_llm, color=LLM_COLOR, lw=1.6, ls=(0, (4, 2)))
    ang.axvline(p["rc"], color=MUTED, lw=.6, ls=":")
    ang.text(p["rc"] - .04, .245, r"$r_c$", color=INK, fontsize=7, ha="right")
    ang.set(xlabel="$r$ (Å)", ylabel=r"Scaled angular weight $\tilde w(r)$", xlim=(2.2, 4.6), ylim=(0, .27),
            xticks=[2.5, 3, 3.5, 4, 4.5])
    ang.set_title("(c)", loc="left", fontsize=8, fontweight="bold")
    rel = ang.inset_axes([.55, .42, .42, .3])
    rr = np.linspace(2.2, 3.8, 300)
    rel.axhline(0, color=MUTED, lw=.5)
    rel.plot(rr, 100*(weight_llm(p, rr)*np.sqrt(p["l0"]/lam_mw)/weight_mw(rr) - 1), color=LLM_COLOR, lw=1.1)
    rel.set_ylim(-.5, .5)
    rel.set_xticks([2.5, 3.0, 3.5])
    rel.set_yticks([-.4, 0, .4])
    rel.set_ylabel(r"$\tilde w/\tilde w_\mathrm{mW}-1$ (%)", fontsize=6, labelpad=1)
    rel.tick_params(labelsize=6, length=2, pad=1)

    out = HERE/"figures"/"terms.pdf"
    fig.savefig(out)
    fig.savefig(out.with_suffix(".png"), dpi=200)
    print(out)


if __name__ == "__main__":
    main()
