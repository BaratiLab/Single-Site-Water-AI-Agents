"""Archive design and holdout check of a pressure-neutral radial_tail + l0 move.

Both coefficients already exist in c35, so the energy change of a move is
d_tail * sum_pairs tail_mode(r) + d_l0 * sum_i A_i, linear in the two steps.
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.optimize import root
from scipy.special import softmax
from scipy.spatial import cKDTree

from .bounded_symbolic import _read_parent, load_bounded_protocol
from .candidate_model import materialize_candidate
from .coordination_response import (DENSITIES, ROOT, RT, TEMPS, VOLUMES, checkpoint_records,
                                    estimate, save)
from .coordination_virial_check import pressure_response
from .optimization import canonical_candidate, content_hash
from .shell_angle_screen import (SCALE_STEP, _lammps_frame, angular_parameters, correction_pressure,
                                 load_anchor, site_terms)
from .store import sha256_file
from .tier0 import _load_lammps
from .tier_a import _rdf_target, load_tier_a_protocol

NAME = "c35-tail-restoring-v1"
WORK = ROOT / ".waterpot/namespaces" / NAME
CENTRAL = (1, 1)  # 298.15 K, 0.99705 g/cm3
KNOTS = json.loads((ROOT/"frozen-c34.json").read_text())["pair_knots_A"]
TAIL_LOBES = json.loads((ROOT/"protocols/c35-radial-modes-v1.json").read_text())["modes"]["radial_tail"]["lobes"]


def tail_mode(r):
    """The radial_tail mode of c35-radial-modes-v1 (piecewise smoothstep lobes on frozen knots)."""
    total = np.zeros_like(r)
    for lobe in TAIL_LOBES:
        a, b, c = (KNOTS[int(lobe[key])] for key in ("left_knot", "peak_knot", "right_knot"))
        t = np.where(r <= b, np.clip((r - a)/(b - a), 0, 1), np.clip((c - r)/(c - b), 0, 1))
        total += float(lobe["sign"]) * (3*t*t - 2*t**3) * ((r > a) & (r < c))
    return total


def pair_distances(coordinates, box, cutoff):
    edges = cKDTree(coordinates % box, boxsize=box).query_pairs(cutoff, output_type="ndarray")
    d = coordinates[edges[:, 1]] - coordinates[edges[:, 0]]
    d -= box*np.rint(d/box)
    return np.linalg.norm(d, axis=1)


def frame_basis(coordinates, box, q, rc):
    """Box basis [sum tail_mode, sum A_i] and its d/d ln(lambda), kJ/mol per unit coefficient."""
    r = pair_distances(coordinates, box, KNOTS[-1]*1.001)
    values = {}
    for sign in (-1, 0, 1):
        scale = np.exp(sign*SCALE_STEP)
        values[sign] = np.array([tail_mode(r*scale).sum(), site_terms(coordinates, box, q, rc, scale)[1].sum()])
    return values[0], (values[1] - values[-1])/(2*SCALE_STEP)


def rdf_histogram(coordinates, box, edges):
    first, second = np.triu_indices(len(coordinates), 1)
    d = coordinates[second] - coordinates[first]
    d -= box*np.rint(d/box)
    return np.histogram(np.linalg.norm(d, axis=1), edges)[0]


def rdf_edges():
    protocol = load_tier_a_protocol()
    radius, target = _rdf_target(ROOT, protocol)
    width = float(protocol["rdf"]["bin_width_A"])
    edges = np.arange(0.0, float(radius[-1]) + width*1.01, width)
    mask = (radius >= protocol["rdf"]["minimum_radius_A"]) & (radius <= protocol["rdf"]["maximum_radius_A"])
    return edges, target, mask


def rdf_rmse(histogram, weights, edges, target, mask, volume, sites=512):
    """RMSE of the weighted-average RDF against the Tier A reference."""
    shells = 4*np.pi/3*np.diff(edges**3)
    g = (weights @ histogram) / (sites*(sites - 1)/2 * shells/volume)
    return float(np.sqrt(np.mean((g[mask] - target[mask])**2)))


def _run_features(args):
    records, model, parameter_file = args
    q, rc, _ = angular_parameters(parameter_file)
    edges = rdf_edges()[0]
    module = _load_lammps(ROOT)
    rows = []
    for t, rho, rep, path, digest in records:
        if sha256_file(Path(path)) != digest:
            raise ValueError(f"archive checksum mismatch for {path}")
        step, x, box, [(pe, pv)] = _lammps_frame(module, path, model, [ROOT/parameter_file])
        if not np.isclose(box.prod(), VOLUMES[list(DENSITIES).index(rho)], rtol=1e-6) or step % 25000:
            raise ValueError("unexpected archive frame")
        b, db = frame_basis(x, box, q, rc)
        central = (t, rho) == (TEMPS[CENTRAL[0]], DENSITIES[CENTRAL[1]])
        rows.append((t, rho, rep, step, pe, pv, b, db, rdf_histogram(x, box, edges) if central else None))
    return rows


def archive_features(protocol, profile, workers=27):
    """Parent energy, virial pressure, basis and scaling derivative on every frame; central RDF histograms."""
    cache = WORK/"features.npz"
    records = checkpoint_records(protocol["parent_id"])
    manifest = content_hash(sorted([r[0], r[1], r[2], r[4]] for r in records))
    if cache.exists():
        data = np.load(cache)
        if str(data["manifest"]) == manifest and str(data["protocol"]) == content_hash(protocol):
            return {k: data[k] for k in ("u", "p", "b", "db", "h")}, manifest
    groups = {}
    for record in records:
        groups.setdefault(tuple(record[:3]), []).append(record)
    jobs = [(group, profile["model"], profile["model"]["parameter_file"]) for group in groups.values()]
    edges = rdf_edges()[0]
    u, p = np.full((3, 3, 3, 80), np.nan), np.full((3, 3, 3, 80), np.nan)
    b, db = np.full((3, 3, 3, 80, 2), np.nan), np.full((3, 3, 3, 80, 2), np.nan)
    h = np.full((3, 80, len(edges) - 1), np.nan)
    with ProcessPoolExecutor(min(workers, len(jobs))) as pool:
        for rows in pool.map(_run_features, jobs):
            for t, rho, rep, step, pe, pv, bb, dbb, hist in rows:
                ix = (list(TEMPS).index(t), list(DENSITIES).index(rho), rep, step//25000 - 1)
                if np.isfinite(p[ix]):
                    raise ValueError("duplicate restart step")
                u[ix], p[ix], b[ix], db[ix] = pe, pv, bb, dbb
                if hist is not None:
                    h[rep, ix[3]] = hist
    if not all(np.isfinite(a).all() for a in (u, p, b, db, h)):
        raise RuntimeError("incomplete parent archive")
    WORK.mkdir(parents=True, exist_ok=True)
    np.savez(cache, u=u, p=p, b=b, db=db, h=h, manifest=manifest, protocol=content_hash(protocol))
    return {"u": u, "p": p, "b": b, "db": db, "h": h}, manifest


def move_candidate(parent, d_tail, d_l0):
    coefficients = {**parent["coefficients"], "radial_tail": parent["coefficients"]["radial_tail"] + d_tail,
                    "l0": parent["coefficients"]["l0"] + d_l0}
    return canonical_candidate({"parent_id": parent["parent_id"], "coefficients": coefficients, "symbolic_form": "c34",
                                "hypothesis": f"pressure-neutral radial_tail + l0 move ({NAME})",
                                "bounds": parent["bounds"]})


def validate_implementation(protocol, parent, profile):
    """LAMMPS parity of the numpy energy change and scaling pressure for a materialized probe move."""
    spec = protocol["implementation_validation"]
    probe = np.array([spec["probe"]["d_radial_tail"], spec["probe"]["d_l0"]])
    materialized = materialize_candidate(move_candidate(parent, *probe), json.loads((ROOT/"frozen-c34.json").read_text()))
    WORK.mkdir(parents=True, exist_ok=True)
    probe_parameters = WORK/"probe.params"
    probe_parameters.write_bytes(materialized["parameter_bytes"])
    parent_parameters = ROOT/profile["model"]["parameter_file"]
    q, rc, _ = angular_parameters(parent_parameters)
    module = _load_lammps(ROOT)
    rows, seen = [], set()
    for t, rho, rep, path, digest in checkpoint_records(protocol["parent_id"]):
        if rep != 0 or (t, rho) in seen:
            continue
        seen.add((t, rho))
        _, x, box, samples = _lammps_frame(module, path, profile["model"], [parent_parameters, probe_parameters])
        b, db = frame_basis(x, box, q, rc)
        lammps_energy, lammps_pressure = np.subtract(samples[1], samples[0])
        rows.append({"temperature_K": t, "density_g_cm3": rho, "checkpoint_sha256": digest,
                     "energy_error_kJ_mol_box": float(abs(lammps_energy - probe @ b)),
                     "pressure_error_bar": float(abs(lammps_pressure - correction_pressure(probe @ db, box.prod()))),
                     "lammps_pressure_difference_bar": float(lammps_pressure)})
    passed = (len(rows) == 9 and max(r["energy_error_kJ_mol_box"] for r in rows) <= spec["energy_tolerance_kJ_mol_box"]
              and max(r["pressure_error_bar"] for r in rows) <= spec["pressure_tolerance_bar"])
    report = {"protocol_sha256": content_hash(protocol), "probe_parameter_sha256": sha256_file(probe_parameters),
              "frames": rows, "status": "passed" if passed else "failed"}
    report["report_sha256"] = content_hash(report)
    save(ROOT/f"reports/{NAME}-validation.json", report)
    return report


def free_energy(features, step, replica, anchor, frames=None):
    du = features["b"][:, :, replica] @ step
    if frames is not None:
        du = np.take_along_axis(du, frames, axis=-1)
    return estimate(du, anchor)


def virial(features, step, replica, anchor, frames=None):
    du = features["b"][:, :, replica] @ step
    dp = correction_pressure(features["db"][:, :, replica] @ step, VOLUMES[None, :, None])
    data = np.stack([features["p"][:, :, replica], dp, du], axis=-1)
    if frames is not None:
        data = np.take_along_axis(data, frames[..., None], axis=2)
    return pressure_response(data, anchor)


def in_gates(estimate_, gates):
    lo, hi = gates["pressure_gate_bar"]
    kappa = estimate_["kappa_bar_inverse"]/gates["compressibility_target_bar_inverse"] - 1
    return lo <= estimate_["pressure_bar"] <= hi and abs(kappa) <= gates["compressibility_relative_tolerance"]


def design(features, protocol, anchor):
    """Solve mean fit pressure = parent pressure and mean fit slope = parent slope + increase."""
    fit, gates = protocol["design"]["fit_replicas"], protocol["gates"]
    increase = protocol["design"]["slope_increase_bar_K"]
    attempts = []
    while increase >= 0.8 - 1e-9:
        def residual(step):
            results = [free_energy(features, step, r, anchor) for r in fit]
            return [np.mean([e["pressure_bar"] for e in results]) - anchor["pressure"],
                    np.mean([e["slope_bar_K"] for e in results]) - anchor["slope"] - increase]
        # Linear-response start from tiny symmetric steps.
        jacobian = np.column_stack([(np.subtract(residual(h*unit), residual(-h*unit)))/(2*h)
                                    for unit, h in ((np.array([1., 0.]), 1e-3), (np.array([0., 1.]), 1e-2))])
        start = np.linalg.solve(jacobian, [0.0, increase])
        solution = root(residual, start, method="hybr", options={"xtol": 1e-12})
        step = solution.x
        fits = [free_energy(features, step, r, anchor) for r in fit]
        bounds = protocol["family"]["bounds"]
        coefficients = {"radial_tail": anchor["parent_coefficients"]["radial_tail"] + step[0],
                        "l0": anchor["parent_coefficients"]["l0"] + step[1]}
        passed = (bool(solution.success)
                  and all(e["minimum_ess_fraction"] >= gates["minimum_state_weight_ess_fraction"] and in_gates(e, gates)
                          for e in fits)
                  and all(bounds[k][0] <= v <= bounds[k][1] for k, v in coefficients.items()))
        attempts.append({"slope_increase_bar_K": round(increase, 10), "step": step.tolist(), "start": start.tolist(),
                         "solver_success": bool(solution.success), "residual": list(map(float, solution.fun)),
                         "coefficients": coefficients, "fit": fits, "passed": passed})
        if passed:
            return attempts, attempts[-1]
        increase -= 0.1
    return attempts, None


def central_structure(features, step, replica, anchor_cohesion, anchor_rdf, frames=None):
    """Cohesion and RDF RMSE at the central state from reweighting, offset onto the locked parent values."""
    t, rho = CENTRAL
    du = features["b"][t, rho, replica] @ step
    u, h = features["u"][t, rho, replica], features["h"][replica]
    if frames is not None:
        index = frames[t, rho]
        du, u, h = du[index], u[index], h[index]
    weights = softmax(-du/RT[t])
    edges, target, mask = rdf_edges()
    uniform = np.full(len(du), 1/len(du))
    volume = VOLUMES[rho]
    cohesion_change = -(weights @ (u + du) - u.mean())/512
    rdf_change = rdf_rmse(h, weights, edges, target, mask, volume) - rdf_rmse(h, uniform, edges, target, mask, volume)
    return {"cohesion_kJ_mol": float(anchor_cohesion + cohesion_change), "cohesion_change_kJ_mol": float(cohesion_change),
            "rdf_rmse": float(anchor_rdf + rdf_change), "rdf_rmse_change": float(rdf_change)}


def holdout(features, protocol, anchor, nominee):
    gates, replica = protocol["gates"], protocol["holdout"]["replica"]
    step = np.asarray(nominee["step"])
    fe, vir = free_energy(features, step, replica, anchor), virial(features, step, replica, anchor)
    structure = central_structure(features, step, replica, anchor["cohesion"], anchor["rdf"])
    lo, hi = gates["pressure_gate_bar"]
    checks = {"overlap": fe["minimum_ess_fraction"] >= gates["minimum_state_weight_ess_fraction"],
              "free_energy_pressure_compressibility": in_gates(fe, gates),
              "free_energy_improvement_reaches_band": fe["expansion_improvement"] >= 36.71e-6,
              "virial_pressure": lo <= vir["pressure_bar"] <= hi,
              "cohesion": abs(structure["cohesion_kJ_mol"] - gates["cohesion_target_kJ_mol"]) <= gates["cohesion_absolute_tolerance_kJ_mol"],
              "rdf": structure["rdf_rmse"] <= gates["rdf_rmse_maximum"]}
    rng = np.random.default_rng(8843)
    draws = {"free_energy": [], "virial": [], "cohesion": [], "rdf": []}
    for _ in range(1000):
        frames = ((rng.integers(80, size=(3, 3, 20, 1)) + np.arange(4)) % 80).reshape(3, 3, 80)
        draws["free_energy"].append(free_energy(features, step, replica, anchor, frames)["expansion_improvement"])
        draws["virial"].append(virial(features, step, replica, anchor, frames)["expansion_improvement"])
        s = central_structure(features, step, replica, anchor["cohesion"], anchor["rdf"], frames)
        draws["cohesion"].append(s["cohesion_kJ_mol"])
        draws["rdf"].append(s["rdf_rmse"])
    return {"free_energy": fe, "virial": vir, "structure": structure,
            "checks": {k: bool(v) for k, v in checks.items()}, "passed": bool(all(checks.values())),
            "percentile_95": {k: np.quantile(v, [.025, .975]).tolist() for k, v in draws.items()}}


def run():
    protocol = json.loads((ROOT/f"protocols/{NAME}.json").read_text())
    parent, model, profile, _ = _read_parent(ROOT, load_bounded_protocol())
    if protocol["parent_id"] != parent["id"]:
        raise ValueError("wrong parent")
    validation = validate_implementation(protocol, parent, profile)
    if validation["status"] != "passed":
        raise RuntimeError("numpy implementation failed LAMMPS parity")
    anchor, track_sha = load_anchor()
    track = json.loads((ROOT/"reports/c35-track1-terminal-comparison-v1.json").read_text())["mandatory_properties"]
    anchor.update(cohesion=track["cohesion_kJ_mol"]["786c9e00"]["mean"], rdf=track["rdf_rmse"]["786c9e00"]["mean"],
                  parent_coefficients={k: parent["coefficients"][k] for k in ("radial_tail", "l0")})
    features, manifest = archive_features(protocol, profile)
    attempts, nominee = design(features, protocol, anchor)
    if nominee is not None:
        nominee = {**nominee, "candidate": move_candidate(parent, *nominee["step"])}
        nominee["candidate_id"] = materialize_candidate(
            nominee["candidate"], json.loads((ROOT/"frozen-c34.json").read_text()))["candidate_id"]
    freeze = {"protocol_sha256": content_hash(protocol), "archive_sha256": manifest, "parent_report_sha256": track_sha,
              "validation_sha256": validation["report_sha256"], "anchor": anchor, "attempts": attempts,
              "nominee": nominee}
    freeze["freeze_sha256"] = content_hash(freeze)
    save(ROOT/f"reports/{NAME}-design.json", freeze)
    result = {"design_sha256": freeze["freeze_sha256"], "nominee": nominee,
              "holdout": holdout(features, protocol, anchor, nominee) if nominee else None}
    result["status"] = ("no-nominee" if nominee is None else
                        "holdout-passed-paused" if result["holdout"]["passed"] else "holdout-failed-paused")
    result["report_sha256"] = content_hash(result)
    save(ROOT/f"reports/{NAME}-holdout.json", result)
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=float))
