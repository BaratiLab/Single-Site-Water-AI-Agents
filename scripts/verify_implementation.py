"""Implementation verification for a frozen cg/joint model (read-only use of repo files).
Usage: python scripts/verify_implementation.py MODEL NVE_PS OUTDIR, e.g. c36 200 reports/implementation-check-v1
FD of forces on random components, volume FD of virial pressure, NVT(NH,100 fs) then NVE at 1 fs."""
import sys, json, math, ctypes, random, os
import numpy as np
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from waterpot.tier0 import _load_lammps
ROOT = Path(__file__).resolve().parents[1]
model, nve_ps, out = sys.argv[1], float(sys.argv[2]), Path(sys.argv[3])
KC = 4.184
NKTV2P = 68568.415  # real units: atm per (kcal/mol/A^3)
ATM2BAR = 1.01325
lmp = _load_lammps(ROOT).lammps(cmdargs=["-log", str(out / f"{model}.log"), "-screen", "none"])
for c in ["units real", "atom_style atomic", "boundary p p p", "atom_modify map array sort 0 0.0",
          f"plugin load {ROOT/'build/cg_joint_rebuilt.so'}", f"read_data {ROOT/'frozen_start512.data'}",
          "pair_style cg/joint", f"pair_coeff * * {ROOT/'manuscript/evidence/models'/(model+'.params')}",
          "mass 1 18.01528", "neighbor 1.0 bin", "neigh_modify every 1 delay 0 check yes",
          "timestep 1.0", "thermo_style custom step temp pe ke etotal press pxx pyy pzz", "thermo_modify norm no"]:
    lmp.command(c)
N = lmp.get_natoms()
# NVT equilibration (Nose-Hoover, 100 fs damping), 50 ps
lmp.command("velocity all create 298.15 4928459 mom yes rot no dist gaussian")
lmp.command("fix nvt all nvt temp 298.15 298.15 100.0")
lmp.command("thermo 1000"); lmp.command("run 50000"); lmp.command("unfix nvt")
vel = np.array(lmp.gather_atoms("v", 1, 3)[:]).copy()
x0 = np.array(lmp.gather_atoms("x", 1, 3)[:]).copy()
L0 = lmp.extract_box()[1][0] - lmp.extract_box()[0][0]
# static evaluations with zero velocities (press = virial only)
lmp.command("velocity all set 0 0 0")
def ev(x):
    lmp.scatter_atoms("x", 1, 3, (ctypes.c_double * len(x))(*x)); lmp.command("run 0 post no")
    return lmp.get_thermo("pe") * KC
e0 = ev(x0)
f0 = np.array(lmp.gather_atoms("f", 1, 3)[:]) * KC
p0 = [lmp.get_thermo(k) * ATM2BAR for k in ("press", "pxx", "pyy", "pzz")]
rng = random.Random(20261201); comps = rng.sample(range(3 * N), 300)
res = {}
for h in (1e-4, 1e-5):
    err, ana = [], []
    for k in comps:
        xp = x0.copy(); xp[k] += h; xm = x0.copy(); xm[k] -= h
        num = -(ev(xp) - ev(xm)) / (2 * h); err.append(num - f0[k]); ana.append(f0[k])
    err, ana = np.array(err), np.array(ana)
    res[f"h={h:g}"] = {"max_abs_kJ_mol_A": float(np.max(np.abs(err))), "rms_abs_kJ_mol_A": float(np.sqrt(np.mean(err**2))),
                      "rms_force_kJ_mol_A": float(np.sqrt(np.mean(ana**2))),
                      "rel_rms": float(np.sqrt(np.mean(err**2)) / np.sqrt(np.mean(ana**2))),
                      "max_rel_to_rms_force": float(np.max(np.abs(err)) / np.sqrt(np.mean(ana**2)))}
ev(x0)
# volume FD: isotropic and per-axis scaling (affine positions), eps on length
def scaled(sx, sy, sz):
    x = x0.reshape(-1, 3) * np.array([sx, sy, sz])
    lmp.command(f"change_box all x final 0 {L0*sx:.17g} y final 0 {L0*sy:.17g} z final 0 {L0*sz:.17g} units box")
    e = ev(x.ravel())
    lmp.command(f"change_box all x final 0 {L0:.17g} y final 0 {L0:.17g} z final 0 {L0:.17g} units box")
    return e
V0 = L0**3; vir = {}
for eps in (1e-5, 1e-6):
    d = {}
    ep, em = scaled(1+eps, 1+eps, 1+eps), scaled(1-eps, 1-eps, 1-eps)
    dV = ((1+eps)**3 - (1-eps)**3) * V0
    d["P_iso_bar"] = -(ep - em) / KC / dV * NKTV2P * ATM2BAR
    for i, n in enumerate(("pxx", "pyy", "pzz")):
        s = [1.0, 1.0, 1.0]; s[i] = 1 + eps; ep = scaled(*s); s[i] = 1 - eps; em = scaled(*s)
        d[n + "_bar"] = -(ep - em) / KC / (2 * eps * V0) * NKTV2P * ATM2BAR
    d["err_iso_bar"] = d["P_iso_bar"] - p0[0]
    d["max_err_diag_bar"] = max(abs(d[n + "_bar"] - p0[i + 1]) for i, n in enumerate(("pxx", "pyy", "pzz")))
    vir[f"eps={eps:g}"] = d
ev(x0)
# NVE at 1 fs from equilibrated state
lmp.scatter_atoms("v", 1, 3, (ctypes.c_double * len(vel))(*vel))
lmp.command("fix nve all nve"); lmp.command("thermo 100"); lmp.command("run 0")
steps = int(nve_ps * 1000); t, E, T = [], [], []
chunk = 100
for i in range(steps // chunk + 1):
    if i: lmp.command(f"run {chunk} pre no post no")
    t.append(i * chunk / 1000.0); E.append(lmp.get_thermo("etotal") * KC / N); T.append(lmp.get_thermo("temp"))
t, E = np.array(t), np.array(E)
slope = np.polyfit(t, E, 1)[0] * 1000.0  # kJ/mol/bead/ns
out_d = {"model": model, "natoms": int(N), "box_A": L0, "pe_kJ_mol": e0, "virial_pressure_bar": p0,
         "force_fd": res, "components": len(comps), "volume_fd": vir,
         "nve": {"ps": nve_ps, "dt_fs": 1.0, "drift_slope_kJ_mol_bead_ns": float(slope),
                 "end_minus_start_kJ_mol_bead": float(E[-1] - E[0]), "range_kJ_mol_bead": float(E.max() - E.min()),
                 "std_kJ_mol_bead": float(E.std()), "T_mean_K": float(np.mean(T)), "E0_kJ_mol_bead": float(E[0])}}
(out / f"{model}.json").write_text(json.dumps(out_d, indent=1)); print(json.dumps(out_d, indent=1))
