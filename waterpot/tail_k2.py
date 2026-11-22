"""Compressibility-held radial_tail + l0 + K2 move: archive design, Tier 0 and Tier A.

The energy change of a step (d_tail, d_l0, d_K2) is linear in the step:
d_tail * sum_pairs tail_mode(r) + d_l0 * sum_i A_i + d_K2 * sum_i (n_i - n0)^2.
"""
from __future__ import annotations

import fcntl
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
from scipy.optimize import root
from scipy.spatial import cKDTree
from scipy.special import softmax

from .bounded_symbolic import _block_estimates, _passed, _read_parent, load_bounded_protocol
from .candidate_model import materialize_candidate
from .coordination_response import DENSITIES, ROOT, RT, TEMPS, VOLUMES, checkpoint_records, estimate, save
from .coordination_response_tier_a import materialize, run_state, verified
from .coordination_virial_check import pressure_response
from .optimization import canonical_candidate, content_hash
from .sensitivity_workflow import evaluate_sensitivity, load_sensitivity_protocol
from .shell_angle_screen import SCALE_STEP, _lammps_frame, angular_parameters, correction_pressure, load_anchor, site_terms
from .store import sha256_file
from .tail_restoring import CENTRAL, KNOTS, in_gates, pair_distances, rdf_edges, rdf_histogram, rdf_rmse, tail_mode
from .tier0 import _load_lammps, evaluate_tier0

NAME = "c35-tail-restoring-k2-v1"
WORK = ROOT / ".waterpot/namespaces" / NAME
COEFFICIENTS = ("radial_tail", "l0", "K2")


def frame_basis(coordinates, box, q, rc, rd, n0):
    """Box basis [sum tail_mode, sum A_i, sum (n_i-n0)^2] and its d/d ln(lambda), kJ/mol per unit coefficient."""
    r = pair_distances(coordinates, box, KNOTS[-1]*1.001)
    edges = cKDTree(coordinates % box, boxsize=box).query_pairs(rd*1.001, output_type="ndarray")
    d = coordinates[edges[:, 1]] - coordinates[edges[:, 0]]
    d -= box*np.rint(d/box)
    r_embed = np.linalg.norm(d, axis=1)
    values = {}
    for sign in (-1, 0, 1):
        scale = np.exp(sign*SCALE_STEP)
        s = r_embed*scale
        weight = np.where(s < rd, (1 - s*s/(rd*rd))**3, 0.0)
        n = np.bincount(edges.ravel(), np.repeat(weight, 2), len(coordinates))
        values[sign] = np.array([tail_mode(r*scale).sum(), site_terms(coordinates, box, q, rc, scale)[1].sum(),
                                 ((n - n0)**2).sum()])
    return values[0], (values[1] - values[-1])/(2*SCALE_STEP)


def _embedding(model):
    return float(model["embedding"]["rd"]), float(model["embedding"]["n0"])


def _run_features(args):
    records, profile_model, parameter_file, rd, n0 = args
    q, rc, _ = angular_parameters(parameter_file)
    edges = rdf_edges()[0]
    module = _load_lammps(ROOT)
    rows = []
    for t, rho, rep, path, digest in records:
        if sha256_file(Path(path)) != digest:
            raise ValueError(f"archive checksum mismatch for {path}")
        step, x, box, [(pe, pv)] = _lammps_frame(module, path, profile_model, [ROOT/parameter_file])
        if not np.isclose(box.prod(), VOLUMES[list(DENSITIES).index(rho)], rtol=1e-6) or step % 25000:
            raise ValueError("unexpected archive frame")
        b, db = frame_basis(x, box, q, rc, rd, n0)
        central = (t, rho) == (TEMPS[CENTRAL[0]], DENSITIES[CENTRAL[1]])
        rows.append((t, rho, rep, step, pe, pv, b, db, rdf_histogram(x, box, edges) if central else None))
    return rows


def archive_features(protocol, model, profile, workers=27):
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
    jobs = [(group, profile["model"], profile["model"]["parameter_file"], *_embedding(model)) for group in groups.values()]
    nbins = len(rdf_edges()[0]) - 1
    u, p = np.full((3, 3, 3, 80), np.nan), np.full((3, 3, 3, 80), np.nan)
    b, db = np.full((3, 3, 3, 80, 3), np.nan), np.full((3, 3, 3, 80, 3), np.nan)
    h = np.full((3, 80, nbins), np.nan)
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


def move_candidate(parent, step):
    coefficients = {**parent["coefficients"], **{k: parent["coefficients"][k] + float(d) for k, d in zip(COEFFICIENTS, step)}}
    return canonical_candidate({"parent_id": parent["parent_id"], "coefficients": coefficients, "symbolic_form": "c34",
                                "hypothesis": f"compressibility-held pressure-neutral radial_tail + l0 + K2 move ({NAME})",
                                "bounds": parent["bounds"]})


def _baseline():
    return json.loads((ROOT/"frozen-c34.json").read_text())


def validate_implementation(protocol, parent, model, profile):
    spec = protocol["implementation_validation"]
    probe = np.array([spec["probe"][f"d_{k}"] for k in COEFFICIENTS])
    materialized = materialize_candidate(move_candidate(parent, probe), _baseline())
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
        b, db = frame_basis(x, box, q, rc, *_embedding(model))
        lammps_energy, lammps_pressure = np.subtract(samples[1], samples[0])
        rows.append({"temperature_K": t, "density_g_cm3": rho, "checkpoint_sha256": digest,
                     "energy_error_kJ_mol_box": float(abs(lammps_energy - probe @ b)),
                     "pressure_error_bar": float(abs(lammps_pressure - correction_pressure(probe @ db, box.prod())))})
    passed = (len(rows) == 9 and max(r["energy_error_kJ_mol_box"] for r in rows) <= spec["energy_tolerance_kJ_mol_box"]
              and max(r["pressure_error_bar"] for r in rows) <= spec["pressure_tolerance_bar"])
    report = {"protocol_sha256": content_hash(protocol), "probe_parameter_sha256": sha256_file(probe_parameters),
              "frames": rows, "status": "passed" if passed else "failed"}
    report["report_sha256"] = content_hash(report)
    save(ROOT/f"reports/{NAME}-validation.json", report)
    return report


def free_energy(features, step, replica, anchor):
    return estimate(features["b"][:, :, replica] @ step, anchor)


def virial(features, step, replica, anchor):
    du = features["b"][:, :, replica] @ step
    dp = correction_pressure(features["db"][:, :, replica] @ step, VOLUMES[None, :, None])
    return pressure_response(np.stack([features["p"][:, :, replica], dp, du], axis=-1), anchor)


def central_structure(features, step, replica, anchor, n0):
    """Reweighted cohesion (including the isolated-site K2 term) and RDF RMSE, offset onto the locked parent."""
    t, rho = CENTRAL
    du = features["b"][t, rho, replica] @ step
    u, h = features["u"][t, rho, replica], features["h"][replica]
    weights = softmax(-du/RT[t])
    edges, target, mask = rdf_edges()
    uniform = np.full(len(du), 1/len(du))
    cohesion_change = step[2]*n0**2 - (weights @ (u + du) - u.mean())/512
    rdf_change = (rdf_rmse(h, weights, edges, target, mask, VOLUMES[rho])
                  - rdf_rmse(h, uniform, edges, target, mask, VOLUMES[rho]))
    return {"cohesion_kJ_mol": float(anchor["cohesion"] + cohesion_change), "rdf_rmse": float(anchor["rdf"] + rdf_change)}


def design(features, protocol, anchor, n0, kappa_gate="per-replica"):
    replicas, gates = protocol["design"]["replicas"], protocol["gates"]
    pressure_only = {**gates, "compressibility_relative_tolerance": np.inf}
    bounds = protocol["family"]["bounds"]
    increase = protocol["design"]["slope_increase_bar_K"]
    attempts = []
    while increase >= 0.8 - 1e-9:
        def residual(step):
            results = [free_energy(features, step, r, anchor) for r in replicas]
            return [np.mean([e["pressure_bar"] for e in results]) - anchor["pressure"],
                    np.mean([e["slope_bar_K"] for e in results]) - anchor["slope"] - increase,
                    1e6*(np.mean([e["kappa_bar_inverse"] for e in results]) - anchor["kappa"])]
        jacobian = np.column_stack([np.subtract(residual(h*unit), residual(-h*unit))/(2*h)
                                    for unit, h in zip(np.eye(3), (1e-3, 1e-2, 1e-3))])
        start = np.linalg.solve(jacobian, [0.0, increase, 0.0])
        solution = root(residual, start, method="hybr", options={"xtol": 1e-12})
        step = solution.x
        rows = []
        for r in replicas:
            fe = free_energy(features, step, r, anchor)
            rows.append({"replica": r, "free_energy": fe, "virial": virial(features, step, r, anchor),
                         **central_structure(features, step, r, anchor, n0)})
        coefficients = {k: anchor["parent_coefficients"][k] + float(d) for k, d in zip(COEFFICIENTS, step)}
        passed = (bool(solution.success)
                  and all(row["free_energy"]["minimum_ess_fraction"] >= gates["minimum_state_weight_ess_fraction"]
                          and in_gates(row["free_energy"], gates if kappa_gate == "per-replica" else pressure_only)
                          and abs(row["cohesion_kJ_mol"] - gates["cohesion_target_kJ_mol"]) <= gates["cohesion_absolute_tolerance_kJ_mol"]
                          and row["rdf_rmse"] <= gates["rdf_rmse_maximum"] for row in rows)
                  and all(bounds[k][0] <= v <= bounds[k][1] for k, v in coefficients.items()))
        mean_kappa = float(np.mean([row["free_energy"]["kappa_bar_inverse"] for row in rows]))
        if kappa_gate == "replica-mean":
            passed = passed and abs(mean_kappa/gates["compressibility_target_bar_inverse"] - 1) <= gates["compressibility_relative_tolerance"]
        attempts.append({"replica_mean_kappa_bar_inverse": mean_kappa, "slope_increase_bar_K": round(increase, 10), "step": step.tolist(), "start": start.tolist(),
                         "solver_success": bool(solution.success), "residual": list(map(float, solution.fun)),
                         "coefficients": coefficients, "replicas": rows, "passed": bool(passed)})
        if passed:
            return attempts, attempts[-1]
        increase -= 0.1
    return attempts, None


DEVIATION = ROOT/f"protocols/{NAME}-deviation-1.json"


def run_design(deviation=False):
    protocol = json.loads((ROOT/f"protocols/{NAME}.json").read_text())
    amendment = json.loads(DEVIATION.read_text()) if deviation else None
    parent, model, profile, _ = _read_parent(ROOT, load_bounded_protocol())
    if protocol["parent_id"] != parent["id"]:
        raise ValueError("wrong parent")
    validation = validate_implementation(protocol, parent, model, profile)
    if validation["status"] != "passed":
        raise RuntimeError("numpy implementation failed LAMMPS parity")
    anchor, track_sha = load_anchor()
    track = json.loads((ROOT/"reports/c35-track1-terminal-comparison-v1.json").read_text())["mandatory_properties"]
    anchor.update(cohesion=track["cohesion_kJ_mol"]["786c9e00"]["mean"], rdf=track["rdf_rmse"]["786c9e00"]["mean"],
                  parent_coefficients={k: parent["coefficients"][k] for k in COEFFICIENTS})
    features, manifest = archive_features(protocol, model, profile)
    attempts, nominee = design(features, protocol, anchor, _embedding(model)[1],
                               kappa_gate="replica-mean" if deviation else "per-replica")
    if nominee is not None:
        candidate = move_candidate(parent, nominee["step"])
        nominee = {**nominee, "candidate": candidate,
                   "candidate_id": materialize_candidate(candidate, _baseline())["candidate_id"]}
    record = {"protocol_sha256": content_hash(protocol), "archive_sha256": manifest, "parent_report_sha256": track_sha,
              "validation_sha256": validation["report_sha256"], "anchor": anchor, "attempts": attempts,
              "nominee": nominee, "status": "nominee-frozen" if nominee else "no-nominee"}
    if amendment:
        record["deviation_sha256"] = content_hash(amendment)
    record["design_sha256"] = content_hash(record)
    save(ROOT/(amendment["outputs"]["design_record"] if amendment else f"reports/{NAME}-design.json"), record)
    return record


def run_tier_a():
    """Tier 0 then the five-state Tier A of the frozen nominee against the matched zero control; then pause."""
    reports = ROOT/"reports"
    protocol = json.loads((ROOT/f"protocols/{NAME}.json").read_text())
    amendment = json.loads(DEVIATION.read_text())
    record = verified(ROOT/amendment["outputs"]["design_record"], "design_sha256")
    if (record["status"] != "nominee-frozen" or record["protocol_sha256"] != content_hash(protocol)
            or record.get("deviation_sha256") != content_hash(amendment)):
        raise ValueError("no frozen nominee for this protocol")
    candidate = record["nominee"]["candidate"]
    _, _, parent_profile, baseline = _read_parent(ROOT, load_bounded_protocol())
    control_report = verified(reports/"c35-bounded-symbolic-tier-a-checkpoint-v2.json", "checkpoint_sha256")
    control = control_report["tier_a"]["0.0"]
    p = load_sensitivity_protocol()
    if (control["protocol_sha256"] != content_hash(p) or control["design"]["matched_seed"] != p["seed"]
            or not control_report["zero_coupling_parity"]["passed"]
            or control_report["parent"]["candidate_id"] != protocol["parent_id"]
            or p["total_md_ps_per_candidate"] != protocol["tier_a"]["new_md_cap_ps"]):
        raise ValueError("incompatible control or budget")
    directory = WORK/record["nominee"]["candidate_id"]
    directory.mkdir(parents=True, exist_ok=True)
    monitor = reports/f"{NAME}-monitor.json"
    with (directory/"campaign.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        m, profile, artifacts = materialize(directory, candidate, parent_profile)
        if m["candidate_id"] != record["nominee"]["candidate_id"]:
            raise ValueError("materialized candidate identity changed")
        tier0 = evaluate_tier0(m["candidate_id"], candidate, m["model"], profile, artifacts, root=ROOT)
        save(reports/f"{NAME}-tier0.json", tier0)
        if tier0["status"] != "passed":
            save(monitor, {"candidate_id": m["candidate_id"], "status": "tier0-failed-paused"})
            raise RuntimeError("Tier 0 failed")
        completed = {}

        def progress(status):
            save(monitor, {"candidate_id": m["candidate_id"], "status": status,
                           "completed_states": sorted(completed), "total_states": len(p["states"])})
        progress("running")
        try:
            with ProcessPoolExecutor(max_workers=5) as pool:
                for future in as_completed([pool.submit(run_state, directory, profile, s, p) for s in p["states"]]):
                    key, digest = future.result()
                    completed[key] = digest
                    progress("running")
        except BaseException:
            progress("interrupted")
            raise
        states = {}
        for state in p["states"]:
            data = verified(directory/(state["purpose"] + ".json"), "sha256")["state"]
            for field in ("frames_A", "boxes_A"):
                data[field] = [np.array(v) for v in data[field]]
            states[(state["temperature_K"], state["density_g_cm3"])] = data

        def replay(profile, density, state_protocol, *, central):
            return states[(state_protocol["temperature_K"], density)]
        result = evaluate_sensitivity(m["candidate_id"], m["model"], profile, baseline, root=ROOT, protocol=p,
                                      runner=replay, design_record={"design_sha256": record["design_sha256"],
                                                                    "coefficients": record["nominee"]["coefficients"]})
        if result["tier_a"] is None or result["integrated_ps"] != protocol["tier_a"]["new_md_cap_ps"]:
            raise RuntimeError(f"incomplete evaluation: {result.get('failure')}")
        blocks = _block_estimates(list(states.values()), 10)
        diffs = np.array([b["expansion_K_inverse"] - c["expansion_K_inverse"]
                          for b, c in zip(blocks, control["uncertainty_blocks"], strict=True)])
        s, old = result["sensitivity"], control["sensitivity"]
        gates = load_bounded_protocol()["selection"]["regression_gates"]
        checks = {"tier_a_status": result["status"] == "passed",
                  "no_dangerous_neighbor_builds": all(v["dangerous_neighbor_builds"] == 0 for v in states.values()),
                  "cohesion": _passed(s["cohesion"], gates["cohesion"]),
                  "rdf": _passed(s["rdf"], gates["rdf"]),
                  "no_gross_pressure_change": abs(s["pressure"] - old["pressure"]) <= 150.0,
                  "no_gross_compressibility_change": 0.5 <= s["compressibility"]/old["compressibility"] <= 1.5}
        checkpoint = {"status": "tier-a-complete-paused", "candidate_id": m["candidate_id"],
                      "design_sha256": record["design_sha256"], "control_sha256": control_report["checkpoint_sha256"],
                      "tier0_sha256": content_hash(tier0), "state_hashes": completed,
                      "new_integrated_ps": result["integrated_ps"], "control": old, "evidence": result,
                      "uncertainty_blocks": blocks,
                      "paired_expansion_difference": float(s["expansion"] - old["expansion"]),
                      "paired_expansion_half_width_95": float(1.96*diffs.std(ddof=1)/np.sqrt(len(diffs))),
                      "checks": checks, "passed": all(checks.values()), "artifacts": artifacts,
                      "confirmation_started": False}
        checkpoint["checkpoint_sha256"] = content_hash(checkpoint)
        save(reports/f"{NAME}-checkpoint.json", checkpoint)
        progress("tier-a-complete-paused")
        return {k: checkpoint[k] for k in ("status", "passed", "checks", "paired_expansion_difference",
                                           "paired_expansion_half_width_95")}


if __name__ == "__main__":
    import sys
    command = sys.argv[1:]
    result = (run_tier_a() if command == ["tier-a"] else run_design(deviation=command == ["design-deviation-1"]))
    print(json.dumps(result, indent=2, default=float))
