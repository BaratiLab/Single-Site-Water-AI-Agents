"""Implementation checks of a frozen cg/joint model outside the ambient liquid.
Usage: python scripts/verify_edge_cases.py MODEL OUTDIR, e.g. c36 reports/implementation-check-v1
Cases: a liquid with pairs pushed onto the short-range wall, a thermalized ice Ih cell, an isolated bead
(energy against the analytic E0), dimers on either side of each cutoff and a perturbed pentamer.
Forces are compared with central differences of the energy, and pressures with box-scaling differences."""
import sys, json, ctypes, random, tempfile
import numpy as np
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from waterpot.tier0 import _load_lammps
from scripts.run_ice_coexistence import ideal_ice, write_data
ROOT = Path(__file__).resolve().parents[1]
model, out = sys.argv[1], Path(sys.argv[2])
KC, NKTV2P, ATM2BAR, H, EPS = 4.184, 68568.415, 1.01325, 1e-4, 1e-5
PARAMS = ROOT/"manuscript/evidence/models"/(model + ".params")
TMP = Path(tempfile.mkdtemp())
lammps = _load_lammps(ROOT).lammps


def start(data):
    lmp = lammps(cmdargs=["-log", "none", "-screen", "none"])
    for c in ["units real", "atom_style atomic", "boundary p p p", "atom_modify map array sort 0 0.0",
              f"plugin load {ROOT/'build/cg_joint_rebuilt.so'}", f"read_data {data}", "pair_style cg/joint",
              f"pair_coeff * * {PARAMS}", "mass 1 18.01528", "neighbor 1.0 bin", "neigh_modify every 1 delay 0 check yes",
              "timestep 1.0", "thermo_style custom step pe press pxx pyy pzz", "thermo_modify norm no"]:
        lmp.command(c)
    return lmp


def positions(lmp):
    return np.array(lmp.gather_atoms("x", 1, 3)[:]).copy()


def energy(lmp, x):
    lmp.scatter_atoms("x", 1, 3, (ctypes.c_double*len(x))(*x))
    lmp.command("run 0 post no")
    return lmp.get_thermo("pe")*KC


def thermalize(lmp, temperature, ps, seed):
    lmp.command(f"velocity all create {temperature} {seed} mom yes rot no dist gaussian")
    lmp.command(f"fix nvt all nvt temp {temperature} {temperature} 100.0")
    lmp.command(f"run {int(ps*1000)}")
    lmp.command("unfix nvt")
    lmp.command("velocity all set 0 0 0")


def force_check(lmp, x0, comps):
    energy(lmp, x0)
    f0 = np.array(lmp.gather_atoms("f", 1, 3)[:])*KC
    err, ana = [], []
    for k in comps:
        xp, xm = x0.copy(), x0.copy()
        xp[k] += H
        xm[k] -= H
        err.append(-(energy(lmp, xp) - energy(lmp, xm))/(2*H) - f0[k])
        ana.append(f0[k])
    energy(lmp, x0)
    err, ana = np.array(err), np.array(ana)
    rms_force = float(np.sqrt(np.mean(ana**2)))
    return {"components": len(comps), "max_abs_kJ_mol_A": float(np.abs(err).max()),
            "rms_force_kJ_mol_A": rms_force, "max_abs_force_kJ_mol_A": float(np.abs(ana).max()),
            "rel_rms": float(np.sqrt(np.mean(err**2))/rms_force) if rms_force > 0 else None}


def pressure_check(lmp, x0):
    energy(lmp, x0)
    p0 = [lmp.get_thermo(k)*ATM2BAR for k in ("press", "pxx", "pyy", "pzz")]
    lo, hi = lmp.extract_box()[:2]
    box = np.array(hi) - np.array(lo)
    volume = box.prod()

    def scaled(s):
        s = np.array(s)
        lmp.command("change_box all " + " ".join(f"{a} final {lo[i]:.17g} {lo[i] + box[i]*s[i]:.17g}"
                                                  for i, a in enumerate("xyz")) + " units box")
        e = energy(lmp, ((x0.reshape(-1, 3) - lo)*s + lo).ravel())
        lmp.command("change_box all " + " ".join(f"{a} final {lo[i]:.17g} {hi[i]:.17g}" for i, a in enumerate("xyz"))
                    + " units box")
        return e

    iso = -(scaled([1+EPS]*3) - scaled([1-EPS]*3))/KC/(((1+EPS)**3 - (1-EPS)**3)*volume)*NKTV2P*ATM2BAR
    diag = []
    for i in range(3):
        sp, sm = [1.0]*3, [1.0]*3
        sp[i], sm[i] = 1+EPS, 1-EPS
        diag.append(-(scaled(sp) - scaled(sm))/KC/(2*EPS*volume)*NKTV2P*ATM2BAR)
    energy(lmp, x0)
    return {"pressure_bar": p0[0], "err_iso_bar": iso - p0[0],
            "max_err_diag_bar": max(abs(d - p) for d, p in zip(diag, p0[1:]))}


def min_distance(x, box):
    x = x.reshape(-1, 3)
    d = x[:, None] - x[None]
    d -= box*np.round(d/box)
    r = np.sqrt((d**2).sum(-1))
    np.fill_diagonal(r, np.inf)
    return float(r.min())


def cluster(points, box=60.0):
    path = TMP/f"cluster{len(points)}.data"
    write_data(path, np.asarray(points) + box/2, np.array([box]*3))
    return start(path)


results = {"model": model, "h_A": H, "eps": EPS}
rng = random.Random(20261201)

# Liquid with 16 beads moved toward their nearest neighbor, to 1.45-1.75 A, below the first spline knot at 1.8 A.
lmp = start(ROOT/"frozen_start512.data")
thermalize(lmp, 298.15, 5, 4928459)
x = positions(lmp).reshape(-1, 3)
box = np.array(lmp.extract_box()[1]) - np.array(lmp.extract_box()[0])
moved = set()
for i in rng.sample(range(len(x)), 16):
    d = x - x[i]
    d -= box*np.round(d/box)
    r = np.sqrt((d**2).sum(1))
    r[i] = np.inf
    j = int(r.argmin())
    x[i] = x[j] - d[j]/r[j]*rng.uniform(1.45, 1.75)
    moved |= {i, j}
x = x.ravel()
comps = [3*i + a for i in sorted(moved) for a in range(3)]
results["compressed"] = {"min_distance_A": min_distance(x, box), **force_check(lmp, x, comps),
                         **pressure_check(lmp, x)}
lmp.close()

# Ice Ih, 192 beads at the ideal lattice spacing, thermalized for 5 ps at 273.15 K in a fixed box.
positions_ice, box_ice = ideal_ice((4, 3, 2))
write_data(TMP/"ice.data", positions_ice, box_ice)
lmp = start(TMP/"ice.data")
thermalize(lmp, 273.15, 5, 7712)
x = positions(lmp)
results["ice"] = {"beads": len(positions_ice), **force_check(lmp, x, rng.sample(range(len(x)), 300)),
                  **pressure_check(lmp, x)}
lmp.close()

# Isolated bead against E0 = -K1 n0 + K2 n0^2 + h4 n0^4 + A4.
spec = json.loads((ROOT/"manuscript/evidence/models"/(model + ".json")).read_text())
emb, a4 = spec["embedding"], spec["undercoordination"]["A4"]
e0 = -emb["K1"]*emb["n0"] + emb["K2"]*emb["n0"]**2 + emb.get("h4", 0.0)*emb["n0"]**4 + a4
lmp = cluster([[0, 0, 0]])
results["monomer"] = {"energy_kJ_mol": energy(lmp, positions(lmp)), "E0_kJ_mol": e0}
results["monomer"]["difference_kJ_mol"] = results["monomer"]["energy_kJ_mol"] - e0
lmp.close()

# Dimers on the wall, 0.5 mA on either side of the first spline knot, and 1 mA on either side of the angular,
# coordination and pair cutoffs. Points off the knot keep the difference step from straddling it.
rc, rd = spec["angular_cutoff_A"], emb["rd"]
dimers = {}
for r in (1.6, 1.8 - 5e-4, 1.8 + 5e-4, 2.8, rc - 1e-3, rc + 1e-3, rd - 1e-3, rd + 1e-3, 6.0 - 1e-3, 6.0 + 1e-3):
    lmp = cluster([[0, 0, 0], [r*0.6, r*0.48, r*0.64]])
    x = positions(lmp)
    dimers[f"{r:.4f}"] = {"energy_kJ_mol": energy(lmp, x), **force_check(lmp, x, range(6))}
    lmp.close()
results["dimers"] = dimers

# Tetrahedral pentamer at 2.8 A with 0.15 A random displacements, so every angular term is active.
tetra = np.array([[0, 0, 0], [1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]], float)
tetra[1:] *= 2.8/np.sqrt(3)
noise = np.random.default_rng(7).normal(scale=0.15, size=tetra.shape)
lmp = cluster(tetra + noise)
x = positions(lmp)
results["pentamer"] = force_check(lmp, x, range(15))
lmp.close()

# Trimers with one arm at 2.8 A and the other 1 mA on either side of the angular cutoff, so the three-body
# term switches on across the cutoff. The radial force on the outer bead times the step should match the energy change.
u = np.array([np.cos(np.radians(100)), np.sin(np.radians(100)), 0.1])
u /= np.linalg.norm(u)
trimers = {}
for r in (rc - 1e-3, rc + 1e-3):
    lmp = cluster([[0, 0, 0], [2.8, 0, 0], list(r*u)])
    x = positions(lmp)
    trimers[f"{r:.4f}"] = {"energy_kJ_mol": energy(lmp, x), **force_check(lmp, x, range(9)),
                           "radial_force_outer_kJ_mol_A": float(np.array(lmp.gather_atoms("f", 1, 3)[6:9])@u*KC)}
    lmp.close()
results["trimers"] = trimers

(out/f"{model}-edge.json").write_text(json.dumps(results, indent=1))
print(json.dumps(results, indent=1))
