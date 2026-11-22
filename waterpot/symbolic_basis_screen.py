"""Static design of a pressure-orthogonal coordination/angular correction.

The screen is read-only with respect to the locked Track-1 campaign.  It uses
the final 2 ns restart from each of the 27 parent runs and evaluates run-0
pressure responses for a complete degree-one-through-four polynomial basis.
"""
from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

from .bounded_symbolic import _read_parent, load_bounded_protocol
from .candidate_execution import candidate_execution_profile
from .candidate_model import materialize_candidate
from .optimization import canonical_candidate, canonical_json, content_hash
from .store import Store, sha256_file
from .symbolic_bound_audit import PIVOT
from .tier0 import _load_lammps, evaluate_tier0
from .track1_confirmation import NAMESPACE as PARENT_NAMESPACE, Track1ConfirmationSupervisor


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "protocols/c35-symbolic-basis-screen-v1.json"
REPORT_PATH = ROOT / "reports/c35-symbolic-basis-screen-v1.json"
TIER0_PATH = ROOT / "reports/c35-symbolic-basis-screen-tier0-v1.json"
PARAMETER = "pressure_orthogonal_angular_coupling"


def load_basis_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    basis, endpoints, handoff = protocol.get("basis", {}), protocol.get("locked_endpoints", {}), protocol.get("handoff", {})
    if (protocol.get("kind") != "c35-symbolic-basis-screen-protocol"
            or protocol.get("name") != "c35-symbolic-basis-screen-v1"
            or protocol.get("status") != "active"
            or protocol.get("purpose") != "locked-endpoint-pressure-orthogonal-symbolic-design"
            or protocol.get("parent", {}).get("new_md_authorized") is not False
            or endpoints.get("temperatures_K") != [288.15, 298.15, 308.15]
            or endpoints.get("densities_g_cm3") != [0.98, 0.99705, 1.015]
            or endpoints.get("replicas") != 3
            or basis.get("degrees") != [1, 2, 3, 4]
            or basis.get("coordination_pivot") != PIVOT
            or basis.get("coordination_scale") != 1.0
            or basis.get("family") != "complete-hermite-gaussian-envelope"
            or basis.get("coordination_domain") != [0.0, 16.0]
            or handoff.get("tier_a_automatic_launch") is not False
            or handoff.get("tier_b_authorized") is not False
            or handoff.get("production_authorized") is not False):
        raise ValueError("invalid symbolic basis screen protocol")
    return protocol


def _op(name: str, *args: object) -> dict:
    return {"op": name, "args": list(args)}


def _x_ast(scale: float = 1.0) -> dict:
    return _op("div", _op("sub", "coordination", PIVOT), float(scale))


def polynomial_ast(coefficients: Sequence[float], *, scale: float = 1.0) -> object:
    terms = []
    for degree, coefficient in enumerate(coefficients, start=1):
        if abs(float(coefficient)) > 0.0:
            terms.append(_op("mul", float(coefficient), _op("pow", _x_ast(scale), degree)))
    if not terms:
        raise ValueError("coordination polynomial cannot be identically zero")
    return terms[0] if len(terms) == 1 else _op("add", *terms)


def symbolic_form(coefficients: Sequence[float], *, scale: float = 1.0) -> dict:
    angular = _op("pow", _op("add", "cos_theta", 1.0 / 3.0), 2)
    envelope = _op("exp", _op("neg", _op("mul", 0.5, _op("pow", _x_ast(scale), 2))))
    return _op("add", "baseline", _op("mul", PARAMETER,
                                       polynomial_ast(coefficients, scale=scale), envelope, angular))


def screen_candidate(parent: Mapping[str, object], coefficients: Sequence[float], *, scale: float = 1.0) -> dict:
    return canonical_candidate({
        "parent_id": parent["id"],
        "coefficients": {**parent["coefficients"], PARAMETER: 1.0},
        "symbolic_form": symbolic_form(coefficients, scale=scale),
        "hypothesis": "pressure-orthogonal coordination/angular correction from locked endpoint responses",
        "bounds": {**parent["bounds"], PARAMETER: [-1.0, 1.0]},
    }, phase="symbolic")


def _materialize(root: Path, directory: Path, parent: Mapping[str, object], parent_profile: Mapping[str, object],
                 coefficients: Sequence[float]) -> tuple[dict, dict, dict, dict]:
    candidate = screen_candidate(parent, coefficients)
    baseline = json.loads((root / "frozen-c34.json").read_text())
    materialized = materialize_candidate(candidate, baseline)
    directory.mkdir(parents=True, exist_ok=True)
    model_path, parameter_path = directory / "model.json", directory / "model.params"
    model_path.write_bytes(materialized["model_bytes"])
    parameter_path.write_bytes(materialized["parameter_bytes"])
    model_artifact = {"path": str(model_path), "sha256": sha256_file(model_path), "bytes": model_path.stat().st_size}
    parameter_artifact = {"path": str(parameter_path), "sha256": sha256_file(parameter_path), "bytes": parameter_path.stat().st_size}
    profile = candidate_execution_profile(materialized["candidate_id"], materialized, model_artifact,
                                          parameter_artifact, parent_profile, root)
    profile_path = directory / "execution-profile.json"
    profile_path.write_bytes(canonical_json(profile) + b"\n")
    artifacts = {"model-json": model_artifact, "parameter-file": parameter_artifact,
                 "execution-profile": {"path": str(profile_path), "sha256": sha256_file(profile_path),
                                       "bytes": profile_path.stat().st_size}}
    return candidate, materialized, profile, artifacts


def _run0_pressure(root: Path, checkpoint: Path, profile: Mapping[str, object]) -> float:
    module = _load_lammps(root)
    lmp = module.lammps(cmdargs=["-log", "none", "-screen", "none"])
    try:
        model, system, neighbor = profile["model"], profile["system"], profile["neighbor"]
        commands = [f"units {system['units']}", f"atom_style {system['atom_style']}",
                    "boundary " + " ".join(system["boundary"]),
                    f"plugin load {root / model['plugin']}", f"read_restart {checkpoint}",
                    f"pair_style {model['pair_style']}",
                    "pair_coeff " + " ".join(str(root / value) if value == model.get("parameter_file") else str(value)
                                               for value in model["pair_coeff"]),
                    f"neighbor {neighbor['skin_A']} {neighbor['style']}",
                    f"neigh_modify every {neighbor['every']} delay {neighbor['delay']} check {'yes' if neighbor['check'] else 'no'}",
                    "thermo_style custom step temp pe press vol", "run 0 post no"]
        for command in commands:
            lmp.command(command)
        return float(lmp.get_thermo("press")) * 1.01325
    finally:
        lmp.close()


def _locked_runs(root: Path, protocol: Mapping[str, object], parent_id: str) -> list[dict]:
    store = Store.for_namespace(root / ".waterpot", PARENT_NAMESPACE)
    supervisor = Track1ConfirmationSupervisor(store, root=root)
    runs = [run for run in supervisor._latest_runs() if run.get("candidate_id") == parent_id]
    expected = {(temperature, density, replica) for temperature in protocol["locked_endpoints"]["temperatures_K"]
                for density in protocol["locked_endpoints"]["densities_g_cm3"] for replica in range(3)}
    actual = {(float(run["temperature_K"]), float(run["density_g_cm3"]), int(run["replica"])) for run in runs}
    if len(runs) != 27 or actual != expected or any(float(run["production_ps"]) != 2000.0 for run in runs):
        raise RuntimeError("locked parent endpoint matrix is incomplete or changed")
    result = []
    for run in runs:
        record = store.get_run(str(run["id"]))
        digest = record.get("checkpoint_sha256")
        matches = [item for item in store.artifacts_for_run(str(run["id"]), "checkpoint") if item["sha256"] == digest]
        if len(matches) != 1 or sha256_file(Path(matches[0]["path"])) != digest:
            raise RuntimeError(f"final checkpoint identity mismatch for {run['id']}")
        result.append({**run, "checkpoint": matches[0]})
    return sorted(result, key=lambda item: (float(item["temperature_K"]), float(item["density_g_cm3"]), int(item["replica"])))


def _state_means(rows: Sequence[Mapping[str, object]], values: np.ndarray) -> dict[tuple[float, float], np.ndarray]:
    grouped = {}
    for temperature in (288.15, 298.15, 308.15):
        for density in (0.98, 0.99705, 1.015):
            indices = [index for index, row in enumerate(rows)
                       if float(row["temperature_K"]) == temperature and float(row["density_g_cm3"]) == density]
            grouped[(temperature, density)] = values[indices].mean(axis=0)
    return grouped


def solve_pressure_orthogonal(rows: Sequence[Mapping[str, object]], responses: np.ndarray,
                              *, domain: tuple[float, float] = (0.0, 16.0), scale: float = 1.0) -> dict:
    means = _state_means(rows, responses)
    central = means[(298.15, 0.99705)]
    density_slope = (means[(298.15, 1.015)] - means[(298.15, 0.98)]) / (1.015 - 0.98)
    temperature_slope = (means[(308.15, 0.99705)] - means[(288.15, 0.99705)]) / 20.0
    constraints = np.vstack([central, density_slope])
    _, singular, vh = np.linalg.svd(constraints, full_matrices=True)
    tolerance = max(constraints.shape) * singular[0] * 1e-10 if singular.size and singular[0] else 0.0
    rank = int(np.sum(singular > tolerance))
    null = vh[rank:].T
    if null.shape[1] == 0:
        raise RuntimeError("basis has no pressure-orthogonal null space")
    direction = null @ (null.T @ temperature_slope)
    if np.linalg.norm(direction) <= 1e-14:
        raise RuntimeError("temperature objective is orthogonal to the feasible basis")
    if float(temperature_slope @ direction) < 0.0:
        direction *= -1.0
    grid = np.linspace(domain[0], domain[1], 65537)
    x = (grid - PIVOT) / scale
    shape = sum(direction[degree - 1] * x**degree for degree in range(1, 5)) * np.exp(-0.5 * x**2)
    direction /= float(np.max(np.abs(shape)))
    ambient = float(central @ direction)
    density = float(density_slope @ direction)
    thermal = float(temperature_slope @ direction)
    return {"coefficients_degree_1_to_4": direction.tolist(), "constraint_rank": rank,
            "null_space_dimension": int(null.shape[1]), "singular_values": singular.tolist(),
            "ambient_pressure_response_bar": ambient,
            "density_slope_response_bar_per_g_cm3": density,
            "temperature_slope_response_bar_per_K": thermal,
            "normalization_grid_points": int(grid.size),
            "maximum_absolute_coordination_shape": 1.0}


def run_basis_screen(*, root: Path = ROOT, report_path: Path = REPORT_PATH) -> dict:
    root, report_path = Path(root), Path(report_path)
    protocol = load_basis_protocol(root / "protocols/c35-symbolic-basis-screen-v1.json")
    bounded = load_bounded_protocol(root / "protocols/c35-bounded-symbolic-v2.json")
    parent, parent_model, parent_profile, _ = _read_parent(root, bounded)
    if parent["id"] != protocol["parent"]["candidate_id"]:
        raise RuntimeError("screen parent identity changed")
    runs = _locked_runs(root, protocol, parent["id"])
    with tempfile.TemporaryDirectory(prefix="symbolic-basis-screen-", dir=root / ".waterpot") as temporary:
        temporary = Path(temporary)
        basis_profiles = []
        for index in range(4):
            coefficients = [0.0] * 4
            coefficients[index] = 1.0
            basis_profiles.append(_materialize(root, temporary / f"degree-{index + 1}", parent,
                                                parent_profile, coefficients)[2])
        rows, response_rows = [], []
        for run in runs:
            checkpoint = Path(run["checkpoint"]["path"])
            baseline_pressure = _run0_pressure(root, checkpoint, parent_profile)
            pressures = [_run0_pressure(root, checkpoint, profile) for profile in basis_profiles]
            rows.append({"run_id": run["id"], "temperature_K": float(run["temperature_K"]),
                         "density_g_cm3": float(run["density_g_cm3"]), "replica": int(run["replica"]),
                         "checkpoint_sha256": run["checkpoint"]["sha256"],
                         "parent_pressure_bar": baseline_pressure,
                         "basis_pressure_response_bar": [value - baseline_pressure for value in pressures]})
            response_rows.append([value - baseline_pressure for value in pressures])
        design = solve_pressure_orthogonal(rows, np.asarray(response_rows, dtype=float))
        candidate, materialized, profile, artifacts = _materialize(
            root, temporary / "selected", parent, parent_profile, design["coefficients_degree_1_to_4"])
        selected_responses = []
        for run, row in zip(runs, rows):
            pressure = _run0_pressure(root, Path(run["checkpoint"]["path"]), profile)
            selected_responses.append(pressure - float(row["parent_pressure_bar"]))
        selected = np.asarray(selected_responses)
        verification = solve_pressure_orthogonal(rows, np.asarray(response_rows, dtype=float))
        predicted = np.asarray(response_rows) @ np.asarray(design["coefficients_degree_1_to_4"])
        max_linearity_error = float(np.max(np.abs(selected - predicted)))
        l0 = float(parent_model["angular_polynomial"]["l0"])
        grid = np.linspace(0.0, 16.0, 65537)
        x = (grid - PIVOT) / 1.0
        coefficients = np.asarray(design["coefficients_degree_1_to_4"])
        shape = sum(coefficients[degree - 1] * x**degree for degree in range(1, 5)) * np.exp(-0.5 * x**2)
        stiffness = l0 + shape
        qualification = {
            "linearity_max_abs_error_bar": max_linearity_error,
            "minimum_effective_angular_stiffness_kJ_mol": float(stiffness.min()),
            "maximum_effective_angular_stiffness_kJ_mol": float(stiffness.max()),
            "ambient_pressure_constraint_pass": abs(design["ambient_pressure_response_bar"]) <= 1e-8,
            "density_slope_constraint_pass": abs(design["density_slope_response_bar_per_g_cm3"]) <= 1e-6,
            "stiffness_guard_pass": float(stiffness.min()) > 0.0,
            "linearity_pass": max_linearity_error <= 1e-8,
        }
        report = {"schema_version": 1, "kind": "c35-symbolic-basis-screen-report",
                  "protocol_sha256": content_hash(protocol), "parent_candidate_id": parent["id"],
                  "locked_endpoint_count": len(rows), "basis_degrees": [1, 2, 3, 4],
                  "rows": rows, "design": design, "verification_design": verification,
                  "selected_candidate": {"id": materialized["candidate_id"], "candidate": candidate,
                                         "symbolic_form": candidate["symbolic_form"],
                                         "domain_validation": materialized["model"]["c35_materialization"]["symbolic_execution"]["domain_validation"]},
                  "qualification": qualification}
        report["status"] = "passed" if all(value for key, value in qualification.items() if key.endswith("_pass")) else "rejected"
        report["report_sha256"] = content_hash(report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def run_selected_tier0(*, root: Path = ROOT, screen_path: Path = REPORT_PATH,
                       report_path: Path = TIER0_PATH) -> dict:
    root = Path(root)
    screen = json.loads(Path(screen_path).read_text())
    if screen.get("status") != "passed" or screen.get("report_sha256") != content_hash({k: v for k, v in screen.items() if k != "report_sha256"}):
        raise RuntimeError("basis screen is missing, rejected, or noncanonical")
    bounded = load_bounded_protocol(root / "protocols/c35-bounded-symbolic-v2.json")
    parent, _, parent_profile, _ = _read_parent(root, bounded)
    coefficients = screen["design"]["coefficients_degree_1_to_4"]
    with tempfile.TemporaryDirectory(prefix="symbolic-basis-tier0-", dir=root / ".waterpot") as temporary:
        candidate, materialized, profile, artifacts = _materialize(root, Path(temporary), parent, parent_profile, coefficients)
        evidence = evaluate_tier0(materialized["candidate_id"], candidate, materialized["model"], profile,
                                  artifacts, root=root)
    report = {"schema_version": 1, "kind": "c35-symbolic-basis-screen-tier0",
              "screen_report_sha256": screen["report_sha256"], "candidate_id": materialized["candidate_id"],
              "evidence": evidence, "status": evidence["status"]}
    report["report_sha256"] = content_hash(report)
    Path(report_path).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report
