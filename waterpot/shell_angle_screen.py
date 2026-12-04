"""Archive-only screen of shell-occupancy and shell-angle site energies.

The shell count m_i counts neighbors in the gap between the first and second
coordination shells.  Three arms are linear in their amplitude, so each frame
needs only the box basis energies and their isotropic scaling derivatives.
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from .bounded_symbolic import _read_parent, load_bounded_protocol
from .coordination_response import (BAR, DENSITIES, ROOT, TEMPS, VOLUMES, checkpoint_records,
                                    estimate, save)
from .coordination_virial_check import pressure_response
from .optimization import content_hash
from .store import sha256_file
from .tier0 import _load_lammps

NAME = "c35-shell-angle-screen-v1"
ARMS = ("shell_linear", "shell_saturating", "shell_angle")
SCALE_STEP = 1e-5  # lambda = exp(+/-SCALE_STEP), so d ln(lambda) = 2*SCALE_STEP
WORK = ROOT / ".waterpot/namespaces" / NAME


def smootherstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t**3 * (10 - 15*t + 6*t*t)


def shell_window(r, lo=3.2, hi=3.7, ramp=0.1):
    return smootherstep((r - lo)/ramp) * smootherstep((hi - r)/ramp)


def angular_weight(r, q, rc):
    t = np.clip(1 - r*r/(rc*rc), 0.0, None)
    return t**3 * np.polyval(q[::-1], t)**2


def site_terms(coordinates, box, q, rc, scale=1.0):
    """Per-site shell count m_i and parent angular invariant A_i at uniformly scaled geometry."""
    box = np.asarray(box, float)
    edges = cKDTree(coordinates % box, boxsize=box).query_pairs(rc*1.001, output_type="ndarray")
    i, j = np.concatenate([edges[:, 0], edges[:, 1]]), np.concatenate([edges[:, 1], edges[:, 0]])
    d = coordinates[j] - coordinates[i]
    d -= box * np.rint(d / box)
    d *= scale
    r = np.linalg.norm(d, axis=1)
    u = d / r[:, None]
    n = len(coordinates)
    m = np.bincount(i, weights=shell_window(r), minlength=n)
    w = angular_weight(r, q, rc)
    nn, w2 = np.bincount(i, w, n), np.bincount(i, w*w, n)
    p = np.stack([np.bincount(i, w*u[:, a], n) for a in range(3)], axis=1)
    Q = np.stack([np.bincount(i, w*u[:, a]*u[:, b], n) for a in range(3) for b in range(3)], axis=1)
    A = .5*((Q*Q).sum(axis=1) + 2*(p*p).sum(axis=1)/3 + nn*nn/9 - 16*w2/9)
    return m, A


def basis(m, A, m_c):
    """Box energy per unit amplitude for each arm, kJ/mol."""
    return np.array([m.sum(), (m_c*np.tanh(m/m_c)).sum(), (m*A).sum()])


def frame_basis(coordinates, box, q, rc, m_c):
    """Basis energies, their d/d ln(lambda), and the parent angular sum with its derivative."""
    values = {}
    for sign in (-1, 0, 1):
        m, A = site_terms(coordinates, box, q, rc, np.exp(sign*SCALE_STEP))
        values[sign] = (basis(m, A, m_c), A.sum())
    derivative = lambda k: (values[1][k] - values[-1][k]) / (2*SCALE_STEP)
    return values[0][0], derivative(0), values[0][1], derivative(1)


def correction_pressure(scaling_derivative, volume):
    """Pressure (bar) from an energy whose isotropic scaling derivative is given in kJ/mol."""
    return -BAR * np.asarray(scaling_derivative) / (3*volume)


def angular_parameters(parameter_file):
    lines = Path(parameter_file).read_text().split("\n")
    rc = float(lines[0].split()[2])
    q = np.array([float(v) for v in lines[5].split()[1:]])
    if int(lines[5].split()[0]) != len(q) - 1 or not lines[6].startswith("1 "):
        raise ValueError("unexpected parent parameter layout")
    return q, rc, float(lines[6].split()[1])


def _perturbed_parameters(parameter_file, delta, path):
    lines = Path(parameter_file).read_text().split("\n")
    fields = lines[6].split()
    fields[1] = repr(float(fields[1]) + delta)
    lines[6] = " ".join(fields)
    path.write_text("\n".join(lines))
    return path


def _lammps_frame(module, path, model, parameter_files):
    lmp = module.lammps(cmdargs=["-screen", "none", "-log", "none"])
    try:
        lmp.commands_list(["units real", "atom_style atomic", f"plugin load {ROOT/model['plugin']}",
                           f"read_restart {path}", "compute pv all pressure NULL virial",
                           "thermo_style custom step pe c_pv", "neighbor 1.0 bin"])
        step = int(lmp.extract_global("ntimestep"))
        lo, hi, xy, yz, xz, *_ = lmp.extract_box()
        x = np.ctypeslib.as_array(lmp.gather_atoms("x", 1, 3), shape=(1536,)).reshape(512, 3).copy()
        samples = []
        for parameters in parameter_files:
            lmp.commands_list([f"pair_style {model['pair_style']}", f"pair_coeff * * {parameters}", "run 0 post no"])
            samples.append((lmp.get_thermo("pe")*4.184, lmp.extract_compute("pv", 0, 0)*1.01325))
        if any((xy, yz, xz)) or lmp.get_natoms() != 512:
            raise ValueError("unexpected archive configuration")
        return step, x, np.subtract(hi, lo), samples
    finally:
        lmp.close()


def _run_features(args):
    records, model, parameter_file, m_c = args
    q, rc, _ = angular_parameters(parameter_file)
    module = _load_lammps(ROOT)
    rows = []
    for t, rho, rep, path, digest in records:
        if sha256_file(Path(path)) != digest:
            raise ValueError(f"archive checksum mismatch for {path}")
        step, x, box, [(pe, pv)] = _lammps_frame(module, path, model, [ROOT/parameter_file])
        if not np.isclose(box.prod(), VOLUMES[list(DENSITIES).index(rho)], rtol=1e-6) or step % 25000:
            raise ValueError("unexpected archive frame")
        b, db, *_ = frame_basis(x, box, q, rc, m_c)
        rows.append((t, rho, rep, step, digest, pe, pv, b.tolist(), db.tolist()))
    return rows


def archive_features(protocol, model_profile, workers=27):
    """Parent virial pressure, basis energies and scaling derivatives on every archived frame."""
    cache = WORK / "features.npz"
    records = checkpoint_records(protocol["parent_id"])
    manifest = content_hash(sorted([r[0], r[1], r[2], r[4]] for r in records))
    if cache.exists():
        data = np.load(cache)
        if str(data["manifest"]) == manifest and str(data["protocol"]) == content_hash(protocol):
            return {k: data[k] for k in ("p", "b", "db")}, manifest
    groups = {}
    for record in records:
        groups.setdefault(tuple(record[:3]), []).append(record)
    m_c = protocol["arms"]["shell_saturating"]["m_c"]
    jobs = [(group, model_profile["model"], model_profile["model"]["parameter_file"], m_c)
            for group in groups.values()]
    p, b, db = np.full((3, 3, 3, 80), np.nan), np.full((3, 3, 3, 80, 3), np.nan), np.full((3, 3, 3, 80, 3), np.nan)
    with ProcessPoolExecutor(min(workers, len(jobs))) as pool:
        for rows in pool.map(_run_features, jobs):
            for t, rho, rep, step, _, _, pv, bb, dbb in rows:
                ix = (list(TEMPS).index(t), list(DENSITIES).index(rho), rep, step//25000 - 1)
                if np.isfinite(p[ix]):
                    raise ValueError("duplicate restart step")
                p[ix], b[ix], db[ix] = pv, bb, dbb
    if not (np.isfinite(p).all() and np.isfinite(b).all() and np.isfinite(db).all()):
        raise RuntimeError("incomplete parent archive")
    WORK.mkdir(parents=True, exist_ok=True)
    np.savez(cache, p=p, b=b, db=db, manifest=manifest, protocol=content_hash(protocol))
    return {"p": p, "b": b, "db": db}, manifest


def validate_implementation(protocol, model_profile):
    """LAMMPS parity for the numpy angular invariant and its scaling pressure."""
    spec = protocol["implementation_validation"]
    parameter_file = ROOT / model_profile["model"]["parameter_file"]
    q, rc, _ = angular_parameters(parameter_file)
    delta = 10.0
    WORK.mkdir(parents=True, exist_ok=True)
    perturbed = _perturbed_parameters(parameter_file, delta, WORK / "perturbed-l0.params")
    module = _load_lammps(ROOT)
    rows, seen = [], set()
    for t, rho, rep, path, digest in checkpoint_records(protocol["parent_id"]):
        if rep != 0 or (t, rho) in seen:
            continue
        seen.add((t, rho))
        _, x, box, samples = _lammps_frame(module, path, model_profile["model"], [parameter_file, perturbed])
        _, _, angular, angular_derivative = frame_basis(x, box, q, rc, 2.0)
        lammps_energy, lammps_pressure = np.subtract(samples[1], samples[0])
        numpy_pressure = float(correction_pressure(delta*angular_derivative, box.prod()))
        rows.append({"temperature_K": t, "density_g_cm3": rho, "checkpoint_sha256": digest,
                     "energy_error_kJ_mol_box": abs(lammps_energy - delta*angular),
                     "pressure_error_bar": abs(lammps_pressure - numpy_pressure),
                     "lammps_pressure_difference_bar": lammps_pressure})
    passed = (len(rows) == 9 and max(r["energy_error_kJ_mol_box"] for r in rows) <= spec["energy_tolerance_kJ_mol_box"]
              and max(r["pressure_error_bar"] for r in rows) <= spec["pressure_tolerance_bar"])
    report = {"protocol_sha256": content_hash(protocol), "l0_perturbation_kJ_mol": delta, "frames": rows,
              "status": "passed" if passed else "failed"}
    report["report_sha256"] = content_hash(report)
    save(ROOT / f"reports/{NAME}-validation.json", report)
    return report


def amplitudes(protocol):
    return [s*a for a in protocol["amplitude_magnitudes"] for s in protocol["amplitude_signs"]]


def arm_guard(protocol, arm, amplitude, l0):
    return arm != "shell_angle" or l0 + 8*amplitude >= .5*l0


def evaluate(features, k, amplitude, replica, anchor, frames=None):
    """Both estimators for arm k at one amplitude on one replica, optionally on resampled frames."""
    du = amplitude * features["b"][:, :, replica, :, k]
    dp = correction_pressure(amplitude * features["db"][:, :, replica, :, k], VOLUMES[None, :, None])
    data = np.stack([features["p"][:, :, replica], dp, du], axis=-1)
    if frames is not None:
        du = np.take_along_axis(du, frames, axis=-1)
        data = np.take_along_axis(data, frames[..., None], axis=2)
    return {"free_energy": estimate(du, anchor), "virial": pressure_response(data, anchor)}


def gates(result, anchor, selection):
    lo, hi = selection["pressure_gate_bar"]
    target, tolerance = selection["compressibility_target_bar_inverse"], selection["compressibility_relative_tolerance"]
    in_gate = lambda e: lo <= e["pressure_bar"] <= hi and abs(e["kappa_bar_inverse"]/target - 1) <= tolerance
    fe, vir = result["free_energy"], result["virial"]
    return {"overlap": bool(fe["minimum_ess_fraction"] >= selection["minimum_state_weight_ess_fraction"]),
            "pressure_compressibility": bool(in_gate(fe) and in_gate(vir)),
            "slope_increases": bool(fe["slope_bar_K"] > anchor["slope"] and vir["slope_bar_K"] > anchor["slope"]),
            "expansion_sign_agrees": bool(np.sign(fe["alpha_K_inverse"] - anchor["alpha"])
                                          == np.sign(vir["alpha_K_inverse"] - anchor["alpha"]))}


def load_anchor():
    track = json.loads((ROOT/"reports/c35-track1-terminal-comparison-v1.json").read_text())
    if track["report_sha256"] != content_hash({k: v for k, v in track.items() if k != "report_sha256"}):
        raise ValueError("parent report checksum mismatch")
    props = track["mandatory_properties"]
    anchor = {key: props[name]["786c9e00"]["mean"] for key, name in [
        ("pressure", "pressure_bar"), ("alpha", "expansion_K_inverse"),
        ("slope", "pressure_temperature_slope_bar_K"), ("kappa", "compressibility_bar_inverse")]}
    anchor["target"] = props["expansion_K_inverse"]["target"]
    return anchor, track["report_sha256"]


def select(features, protocol, anchor, l0):
    selection = protocol["selection"]
    trials = []
    for k, arm in enumerate(ARMS):
        for a in amplitudes(protocol):
            fits = [evaluate(features, k, a, r, anchor) for r in selection["fit_replicas"]]
            checks = [gates(f, anchor, selection) for f in fits]
            eligible = arm_guard(protocol, arm, a, l0) and all(all(c.values()) for c in checks)
            score = min(f[e]["expansion_improvement"] for f in fits for e in f)
            trials.append({"arm": arm, "amplitude": a, "fit": fits, "checks": checks,
                           "guard": arm_guard(protocol, arm, a, l0), "eligible": bool(eligible), "score": score})
    eligible = [t for t in trials if t["eligible"]]
    best = {arm: max((t for t in eligible if t["arm"] == arm), key=lambda t: t["score"], default=None) for arm in ARMS}
    qualified = [t for t in eligible if t["score"] >= selection["worth_confirming_minimum_K_inverse"]]
    return trials, best, max(qualified, key=lambda t: t["score"], default=None)


def holdout(features, protocol, anchor, nominee):
    selection, replica = protocol["selection"], protocol["selection"]["holdout_replica"]
    k = ARMS.index(nominee["arm"])
    result = evaluate(features, k, nominee["amplitude"], replica, anchor)
    rng = np.random.default_rng(8843)
    draws = {"free_energy": [], "virial": []}
    for _ in range(1000):
        frames = ((rng.integers(80, size=(3, 3, 20, 1)) + np.arange(4)) % 80).reshape(3, 3, 80)
        sample = evaluate(features, k, nominee["amplitude"], replica, anchor, frames)
        for estimator in draws:
            draws[estimator].append(sample[estimator]["expansion_improvement"])
    checks = gates(result, anchor, selection)
    checks["improvement_reaches_band"] = all(result[e]["expansion_improvement"] >= 36.71e-6 for e in result)
    del checks["slope_increases"], checks["expansion_sign_agrees"]
    return {"estimates": result, "checks": checks, "passed": all(checks.values()),
            "improvement_95_percentile": {e: np.quantile(v, [.025, .975]).tolist() for e, v in draws.items()}}


def screen():
    protocol = json.loads((ROOT/f"protocols/{NAME}.json").read_text())
    parent, model, profile, _ = _read_parent(ROOT, load_bounded_protocol())
    if protocol["parent_id"] != parent["id"]:
        raise ValueError("wrong parent")
    validation = validate_implementation(protocol, profile)
    if validation["status"] != "passed":
        raise RuntimeError("numpy implementation failed LAMMPS parity")
    anchor, track_sha = load_anchor()
    features, manifest = archive_features(protocol, profile)
    l0 = angular_parameters(ROOT/profile["model"]["parameter_file"])[2]
    trials, best, nominee = select(features, protocol, anchor, l0)
    freeze = {"protocol_sha256": content_hash(protocol), "archive_sha256": manifest,
              "parent_report_sha256": track_sha, "validation_sha256": validation["report_sha256"],
              "anchor": anchor, "trials": trials, "best_per_arm": best, "nominee": nominee}
    freeze["freeze_sha256"] = content_hash(freeze)
    save(ROOT/f"reports/{NAME}-selection.json", freeze)
    result = {"selection_sha256": freeze["freeze_sha256"], "nominee": nominee,
              "holdout": holdout(features, protocol, anchor, nominee) if nominee else None}
    result["status"] = ("no-nominee" if nominee is None else
                        "holdout-confirmed-paused" if result["holdout"]["passed"] else "holdout-rejected-paused")
    result["report_sha256"] = content_hash(result)
    save(ROOT/f"reports/{NAME}-screen.json", result)
    return result


if __name__ == "__main__":
    print(json.dumps(screen(), indent=2))
