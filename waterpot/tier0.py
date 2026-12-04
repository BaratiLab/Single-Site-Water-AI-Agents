"""Fail-closed static and mechanics evaluation for c35 candidates."""
from __future__ import annotations

import copy
import ctypes
import hashlib
import importlib
import json
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

from .optimization import OptimizationRegistry, SearchController, TIER_0_CHECKS, canonical_json, content_hash
from .store import Store, sha256_file
from .symbolic_execution import BYTECODE_VERSION, MAXIMUM_AST_NODES, compile_symbolic_form
from .runtime import symbolic_runtime_diagnostics


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "protocols/c35-tier0-v1.json"
KCAL_TO_KJ = 4.184


def load_tier0_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    if protocol.get("kind") != "c35-tier0-protocol" or protocol.get("name") != "c35-tier0-v1":
        raise ValueError("unsupported Tier 0 protocol")
    return protocol


def _load_lammps(root: Path):
    module = importlib.import_module("lammps")
    library = Path(root) / "build/lammps-install/lib/liblammps.so"
    if library.is_file():
        core = importlib.import_module("lammps.core")
        original = getattr(core, "_waterpot_original_cdll", core.CDLL)
        core._waterpot_original_cdll = original

        def project_cdll(path, *args, **kwargs):
            return original(str(library) if str(path) == "liblammps.so" else path, *args, **kwargs)

        core.CDLL = project_cdll
    return module


@dataclass(frozen=True)
class StaticState:
    energy_kj_mol: float
    forces_kj_mol_A: tuple[tuple[float, float, float], ...]
    pressure_bar: tuple[float, float, float, float, float, float]

    @property
    def maximum_force(self) -> float:
        return max((math.sqrt(sum(value * value for value in force)) for force in self.forces_kj_mol_A), default=0.0)


class ClusterProbe:
    """Reusable fixed-atom-count LAMMPS run-0 probe in a large orthogonal box."""
    def __init__(self, root: Path, profile: Mapping[str, object], positions: Sequence[Sequence[float]], box_A: float):
        self.root, self.count = Path(root), len(positions)
        module = _load_lammps(self.root)
        self.lmp = module.lammps(cmdargs=["-log", "none", "-screen", "none"])
        model, system, neighbor = profile["model"], profile["system"], profile["neighbor"]
        self.model = model
        commands = [
            f"units {system['units']}", f"atom_style {system['atom_style']}", "boundary p p p",
            "atom_modify map array sort 0 0.0", f"region probe block 0 {box_A} 0 {box_A} 0 {box_A}",
            "create_box 1 probe",
        ]
        for x, y, z in positions:
            commands.append(f"create_atoms 1 single {x:.17g} {y:.17g} {z:.17g} units box")
        commands += [f"plugin load {self.root / model['plugin']}", f"pair_style {model['pair_style']}",
                     f"pair_coeff * * {self.root / model['parameter_file']}",
                     f"mass 1 {system['mass_g_mol']}",
                     f"neighbor {neighbor['skin_A']} {neighbor['style']}",
                     f"neigh_modify every {neighbor['every']} delay {neighbor['delay']} check {'yes' if neighbor['check'] else 'no'}",
                     "thermo_style custom step pe pxx pyy pzz pxy pxz pyz", "run 0 post no"]
        for command in commands:
            self.lmp.command(command)

    def evaluate(self, positions: Sequence[Sequence[float]]) -> StaticState:
        if len(positions) != self.count:
            raise ValueError("probe atom count cannot change")
        flat = [float(value) for point in positions for value in point]
        values = (ctypes.c_double * len(flat))(*flat)
        self.lmp.scatter_atoms("x", 1, 3, values)
        self.lmp.command("run 0 post no")
        forces = self.lmp.gather_atoms("f", 1, 3)
        force_rows = tuple(tuple(float(forces[3 * atom + axis]) * KCAL_TO_KJ for axis in range(3))
                           for atom in range(self.count))
        pressure = tuple(float(self.lmp.get_thermo(name)) * 1.01325
                         for name in ("pxx", "pyy", "pzz", "pxy", "pxz", "pyz"))
        return StaticState(float(self.lmp.get_thermo("pe")) * KCAL_TO_KJ, force_rows, pressure)

    def close(self) -> None:
        self.lmp.close()

    def symbolic_diagnostics(self) -> dict | None:
        return symbolic_runtime_diagnostics(self.lmp, self.model)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _evaluate_data(root: Path, profile: Mapping[str, object], data_path: Path, scale: float) -> dict:
    module = _load_lammps(root)
    lmp = module.lammps(cmdargs=["-log", "none", "-screen", "none"])
    try:
        model, system, neighbor = profile["model"], profile["system"], profile["neighbor"]
        commands = [f"units {system['units']}", f"atom_style {system['atom_style']}", "boundary p p p",
                    "atom_modify map array sort 0 0.0", f"plugin load {root / model['plugin']}",
                    f"read_data {data_path}", f"pair_style {model['pair_style']}",
                    f"pair_coeff * * {root / model['parameter_file']}",
                    f"neighbor {neighbor['skin_A']} {neighbor['style']}",
                    f"neigh_modify every {neighbor['every']} delay {neighbor['delay']} check {'yes' if neighbor['check'] else 'no'}",
                    "thermo_style custom step pe pxx pyy pzz pxy pxz pyz"]
        if scale != 1.0:
            commands.append(f"change_box all x scale {scale:.17g} y scale {scale:.17g} z scale {scale:.17g} remap")
        commands.append("run 0 post no")
        for command in commands:
            lmp.command(command)
        forces = lmp.gather_atoms("f", 1, 3)
        count = int(lmp.get_natoms())
        force_values = [float(forces[index]) * KCAL_TO_KJ for index in range(3 * count)]
        pressure = tuple(float(lmp.get_thermo(name)) * 1.01325
                         for name in ("pxx", "pyy", "pzz", "pxy", "pxz", "pyz"))
        values = [float(lmp.get_thermo("pe")) * KCAL_TO_KJ, *force_values, *pressure]
        return {"finite": all(math.isfinite(value) for value in values), "energy_kj_mol": values[0],
                "maximum_force_kj_mol_A": max(abs(value) for value in force_values),
                "net_force_kj_mol_A": math.sqrt(sum(sum(force_values[axis::3]) ** 2 for axis in range(3))),
                "pressure_tensor_bar": pressure,
                "symbolic_runtime": symbolic_runtime_diagnostics(lmp, model)}
    finally:
        lmp.close()


def _radial(model: Mapping[str, object], radius: float) -> tuple[float, float]:
    knots = model["pair_knots_A"]
    columns = model["pair_coefficients_descending"]
    if radius >= knots[-1]:
        return 0.0, 0.0
    if radius < knots[0]:
        z = radius - knots[0]
        return columns[3][0] + columns[2][0] * z + 1e4 * z**4, columns[2][0] + 4e4 * z**3
    index = 0
    while index < len(knots) - 2 and radius > knots[index + 1]:
        index += 1
    z = radius - knots[index]
    a, b, c, d = (columns[degree][index] for degree in range(4))
    return ((a * z + b) * z + c) * z + d, (3 * a * z + 2 * b) * z + c


def _cluster() -> list[list[float]]:
    return [[15, 15, 15], [17.7, 15, 15], [14.1, 17.55, 15],
            [14.1, 14.1, 17.4], [16.8, 16.8, 16.8]]


def _transform(positions, matrix, translation=(0.0, 0.0, 0.0)):
    center = [sum(point[axis] for point in positions) / len(positions) for axis in range(3)]
    result = []
    for point in positions:
        relative = [point[axis] - center[axis] for axis in range(3)]
        result.append([center[axis] + translation[axis] + sum(matrix[axis][j] * relative[j] for j in range(3))
                       for axis in range(3)])
    return result


def _identity_artifacts(candidate_id: str, model: Mapping[str, object], profile: Mapping[str, object], root: Path,
                        artifacts: Mapping[str, Mapping[str, object]]) -> tuple[bool, dict]:
    details = {}
    for role in ("model-json", "parameter-file", "execution-profile"):
        item = artifacts.get(role, {})
        path = Path(str(item.get("path", "")))
        details[role] = path.is_file() and sha256_file(path) == item.get("sha256")
    details["candidate_id"] = model.get("c35_materialization", {}).get("candidate_id") == candidate_id == profile.get("candidate_id")
    details["profile_model_hash"] = profile.get("model", {}).get("model_sha256") == artifacts.get("model-json", {}).get("sha256")
    details["profile_parameter_hash"] = profile.get("model", {}).get("parameter_sha256") == artifacts.get("parameter-file", {}).get("sha256")
    profile_model = profile.get("model", {})
    for role, path_key, hash_key in (
            ("plugin", "plugin", "plugin_sha256"),
            ("plugin_source", "plugin_source", "plugin_source_sha256")):
        if profile_model.get("symbolic_backend") and hash_key in profile_model:
            path = Path(profile_model.get(path_key, ""))
            if not path.is_absolute():
                path = Path(root) / path
            details[role] = path.is_file() and sha256_file(path) == profile_model[hash_key]
    try:
        stored_model = json.loads(Path(artifacts["model-json"]["path"]).read_text())
        stored_profile = json.loads(Path(artifacts["execution-profile"]["path"]).read_text())
        details["model_content"] = stored_model == model
        details["profile_content"] = stored_profile == profile
    except (KeyError, OSError, json.JSONDecodeError):
        details["model_content"] = details["profile_content"] = False
    return all(details.values()), details


def _mechanics(root: Path, profile: Mapping[str, object], protocol: Mapping[str, object]) -> dict:
    positions = _cluster()
    fd = protocol["finite_difference"]
    with ClusterProbe(root, profile, positions, float(protocol["probe_box_A"])) as probe:
        base = probe.evaluate(positions)
        translated = probe.evaluate(_transform(positions, [[1, 0, 0], [0, 1, 0], [0, 0, 1]], (2, -1, .5)))
        rotated = probe.evaluate(_transform(positions, [[0, -1, 0], [1, 0, 0], [0, 0, 1]]))
        permuted = probe.evaluate(list(reversed(positions)))
        invariance_error = max(abs(base.energy_kj_mol - item.energy_kj_mol)
                               for item in (translated, rotated, permuted))
        step = float(fd["coordinate_step_A"])
        force_errors = []
        for atom in range(len(positions)):
            for axis in range(3):
                def central(delta):
                    plus, minus = copy.deepcopy(positions), copy.deepcopy(positions)
                    plus[atom][axis] += delta
                    minus[atom][axis] -= delta
                    return -(probe.evaluate(plus).energy_kj_mol - probe.evaluate(minus).energy_kj_mol) / (2 * delta)
                coarse, fine = central(step), central(step / 2)
                numeric = (4 * fine - coarse) / 3
                force_errors.append(abs(numeric - base.forces_kj_mol_A[atom][axis]))
        strain = float(fd["strain_step"])
        centered = [[value - sum(p[axis] for p in positions) / len(positions)
                     for axis, value in enumerate(point)] for point in positions]
        components = [(0, 0), (1, 1), (2, 2), (0, 1), (0, 2), (1, 2)]
        virial_errors = []
        for first, second in components:
            analytic = sum(centered[i][second] * base.forces_kj_mol_A[i][first] for i in range(len(positions)))
            if first != second:
                analytic = .5 * (analytic + sum(centered[i][first] * base.forces_kj_mol_A[i][second]
                                                   for i in range(len(positions))))
            def strained(sign):
                matrix = [[float(i == j) for j in range(3)] for i in range(3)]
                if first == second:
                    matrix[first][second] += sign * strain
                else:
                    matrix[first][second] += sign * strain / 2
                    matrix[second][first] += sign * strain / 2
                return _transform(positions, matrix)
            numeric = -(probe.evaluate(strained(1)).energy_kj_mol - probe.evaluate(strained(-1)).energy_kj_mol) / (2 * strain)
            virial_errors.append(abs(numeric - analytic))
        symbolic_runtime = probe.symbolic_diagnostics()
    return {"invariance_max_energy_error_kj_mol": invariance_error,
            "force_max_abs_error_kj_mol_A": max(force_errors),
            "virial_max_abs_error_kj_mol": max(virial_errors),
            "net_force_kj_mol_A": math.sqrt(sum(sum(force[axis] for force in base.forces_kj_mol_A) ** 2 for axis in range(3))),
            "symbolic_runtime": symbolic_runtime}


def _scan_states(root: Path, profile: Mapping[str, object], protocol: Mapping[str, object]) -> dict:
    scan, box = protocol["scan"], float(protocol["probe_box_A"])
    results = []
    pair_positions = [[13, 15, 15], [17, 15, 15]]
    with ClusterProbe(root, profile, pair_positions, box) as probe:
        for distance in scan["pair_distances_A"]:
            state = probe.evaluate([[15 - distance / 2, 15, 15], [15 + distance / 2, 15, 15]])
            results.append(("pair", distance, state))
    base = _cluster()
    with ClusterProbe(root, profile, base, box) as probe:
        for scale in scan["cluster_scales"]:
            state = probe.evaluate(_transform(base, [[scale, 0, 0], [0, scale, 0], [0, 0, scale]]))
            results.append(("cluster", scale, state))
    for count in scan["coordination_counts"]:
        points = [[15, 15, 15]]
        golden = math.pi * (3 - math.sqrt(5))
        for index in range(count):
            z = 1 - 2 * (index + .5) / count
            radius = math.sqrt(1 - z * z)
            points.append([15 + 2.8 * radius * math.cos(index * golden),
                           15 + 2.8 * radius * math.sin(index * golden), 15 + 2.8 * z])
        with ClusterProbe(root, profile, points, box) as probe:
            results.append(("coordination", count, probe.evaluate(points)))
    finite = all(math.isfinite(item.energy_kj_mol) and math.isfinite(item.maximum_force) for _, _, item in results)
    by_kind = {kind: [item for item_kind, _, item in results if item_kind == kind]
               for kind in ("pair", "cluster", "coordination")}
    max_energy = max(abs(item.energy_kj_mol) for _, _, item in results)
    max_force = max(item.maximum_force for _, _, item in results)
    return {"finite": finite, "maximum_absolute_energy_kj_mol": max_energy,
            "maximum_absolute_force_kj_mol_A": max_force,
            "categories": {kind: {
                "finite": all(math.isfinite(item.energy_kj_mol) and math.isfinite(item.maximum_force) for item in items),
                "maximum_absolute_energy_kj_mol": max(abs(item.energy_kj_mol) for item in items),
                "maximum_absolute_force_kj_mol_A": max(item.maximum_force for item in items),
            } for kind, items in by_kind.items()}}


def evaluate_tier0(candidate_id: str, candidate: Mapping[str, object], model: Mapping[str, object],
                   profile: Mapping[str, object], artifacts: Mapping[str, Mapping[str, object]],
                   *, root: Path, protocol: Mapping[str, object] | None = None) -> dict:
    protocol = dict(protocol or load_tier0_protocol())
    checks = {name: False for name in TIER_0_CHECKS}
    diagnostics = {}
    symbolic_form = candidate.get("symbolic_form")
    symbolic_execution = model.get("c35_materialization", {}).get("symbolic_execution")
    symbolic_schema_ok = symbolic_form == "c34"
    if isinstance(symbolic_form, dict) and isinstance(symbolic_execution, dict):
        symbolic_schema_ok = (
            symbolic_execution.get("scope") in {"radial", "coordination", "angular"}
            and symbolic_execution.get("md_backend_ready") is True
            and symbolic_execution.get("ast") == symbolic_form
            and symbolic_execution.get("bytecode_version") == BYTECODE_VERSION
            and symbolic_execution.get("runtime_guard", {}).get("fail_closed") is True)
    checks["schema_units_bounds"] = (model.get("units") == protocol["units"] and symbolic_schema_ok and
                                     model.get("c35_materialization", {}).get("candidate_id") == candidate_id)
    identity, diagnostics["content_identity"] = _identity_artifacts(candidate_id, model, profile, root, artifacts)
    checks["content_identity"] = identity
    embedding, under, angular = model["embedding"], model["undercoordination"], model["angular_polynomial"]
    bounded = (embedding["h4"] >= 0 and (embedding["K2"] >= 0 or embedding["h4"] > 0)
               and (embedding["h3"] == 0 or embedding["h4"] > 0)
               and under["nstar"] > 0 and under["A3"] >= 0 and under["A3"] + 2 * under["A4"] >= 0
               and angular["l0"] > 0 and angular["l2"] >= 0
               and (angular["l2"] != 0 or angular["l1"] == 0)
               and (angular["l2"] == 0 or angular["l1"] ** 2 < 4 * angular["l0"] * angular["l2"]))
    checks["lower_bounded_embedding"] = bounded
    complexity = protocol["complexity"]
    checks["operation_limit"] = (len(model["pair_knots_A"]) <= complexity["maximum_pair_knots"] and
                                  len(model["angular_weight"]["coefficients_ascending"]) - 1 <= complexity["maximum_angular_degree"] and
                                  model.get("c35_materialization", {}).get("mode_spec") == "c35-radial-modes-v1" and
                                  (symbolic_execution is None or
                                   symbolic_execution.get("node_count", MAXIMUM_AST_NODES + 1) <= MAXIMUM_AST_NODES))
    pair_cutoff = float(model["pair_knots_A"][-1])
    checks["cutoff_limit"] = (pair_cutoff <= complexity["maximum_pair_cutoff_A"] and
                               0 < model["angular_cutoff_A"] <= pair_cutoff and 0 < embedding["rd"] <= pair_cutoff)
    cutoff_left = math.nextafter(pair_cutoff, -math.inf)
    energy_cutoff, force_cutoff = _radial(model, cutoff_left)
    if symbolic_execution is not None and symbolic_execution.get("scope") == "radial":
        compiled = compile_symbolic_form(symbolic_form, parameters=set(candidate["coefficients"]))
        correction = compiled.evaluate_correction(
            r=cutoff_left, coordination=0.0, cos_theta=0.0,
            coefficients=candidate["coefficients"])
        energy_cutoff += correction.value
        force_cutoff += correction.derivative("r")
    angular_cutoff = float(model["angular_cutoff_A"])
    s = max(0.0, 1 - angular_cutoff**2 / angular_cutoff**2)
    angular_weight, angular_derivative = s**3, 0.0
    diagnostics["cutoff"] = {"radial_energy_kj_mol": energy_cutoff, "radial_force_kj_mol_A": force_cutoff,
                             "angular_weight": angular_weight, "angular_derivative": angular_derivative}
    checks["cutoff_continuity"] = (abs(energy_cutoff) <= protocol["cutoff"]["energy_max_abs_kJ_mol"] and
                                    abs(force_cutoff) <= protocol["cutoff"]["force_max_abs_kJ_mol_A"] and
                                    angular_weight == 0 and angular_derivative == 0)
    try:
        mechanics = _mechanics(root, profile, protocol)
        diagnostics["mechanics"] = mechanics
        checks["invariance"] = mechanics["invariance_max_energy_error_kj_mol"] <= protocol["invariance"]["energy_max_abs_error_kJ_mol"]
        checks["force_finite_difference"] = (mechanics["force_max_abs_error_kj_mol_A"] <= protocol["finite_difference"]["force_max_abs_error_kJ_mol_A"]
                                             and mechanics["net_force_kj_mol_A"] <= protocol["conservation"]["net_force_max_kJ_mol_A"])
        checks["six_component_virial"] = mechanics["virial_max_abs_error_kj_mol"] <= protocol["finite_difference"]["virial_max_abs_error_kJ_mol"]
    except Exception as exc:
        diagnostics["mechanics"] = {"error": str(exc), "failure_class": "mechanics-runtime-error"}
    try:
        scans = _scan_states(root, profile, protocol)
        diagnostics["scans"] = scans
        def category_passed(name):
            item = scans["categories"][name]
            return (item["finite"] and item["maximum_absolute_energy_kj_mol"] <= protocol["scan"]["maximum_absolute_energy_kJ_mol"]
                    and item["maximum_absolute_force_kj_mol_A"] <= protocol["scan"]["maximum_absolute_force_kJ_mol_A"])
        checks["pair_scan"] = category_passed("pair")
        checks["cluster_scan"] = category_passed("cluster")
        checks["coordination_scan"] = category_passed("coordination")
    except Exception as exc:
        diagnostics["scans"] = {"error": str(exc), "failure_class": "scan-runtime-error"}
    data_path = Path(root) / protocol["normal_configuration"]
    try:
        volume_states = [_evaluate_data(Path(root), profile, data_path, float(scale)) for scale in protocol["scan"]["volume_scales"]]
        diagnostics["volume_states"] = volume_states
        def safe_configuration(item):
            return (item["finite"]
                    and abs(item["energy_kj_mol"]) <= protocol["scan"]["maximum_absolute_energy_kJ_mol"]
                    and item["maximum_force_kj_mol_A"] <= protocol["scan"]["maximum_absolute_force_kJ_mol_A"]
                    and item["net_force_kj_mol_A"] <= protocol["conservation"]["net_force_max_kJ_mol_A"])
        checks["volume_scan"] = all(safe_configuration(item) for item in volume_states)
        normal = volume_states[protocol["scan"]["volume_scales"].index(1.0)]
        stressed = _evaluate_data(Path(root), profile, data_path, float(protocol["stressed_linear_scale"]))
        diagnostics["normal_configuration"] = normal
        diagnostics["stressed_configuration"] = stressed
        checks["normal_configuration"] = safe_configuration(normal)
        checks["stressed_configuration"] = safe_configuration(stressed)
    except Exception as exc:
        failure = {"error": str(exc), "failure_class": "configuration-runtime-error"}
        diagnostics["volume_states"] = diagnostics["normal_configuration"] = diagnostics["stressed_configuration"] = failure
    return {"schema_version": 1, "kind": "c35-tier0-evidence", "candidate_id": candidate_id,
            "protocol_sha256": content_hash(protocol), "checks": checks, "diagnostics": diagnostics,
            "status": "passed" if all(checks.values()) else "rejected",
            "failure_classes": sorted(name for name, passed in checks.items() if not passed)}


def run_tier0(controller: SearchController, evaluation_id: str, candidate: Mapping[str, object],
              model: Mapping[str, object], profile: Mapping[str, object],
              artifacts: Mapping[str, Mapping[str, object]], *, root: Path, store: Store) -> dict:
    evidence = evaluate_tier0(profile["candidate_id"], candidate, model, profile, artifacts, root=root)
    with tempfile.TemporaryDirectory(prefix="tier0-evidence-", dir=store.root) as temporary:
        path = Path(temporary) / "tier0-evidence.json"
        path.write_bytes(canonical_json(evidence) + b"\n")
        artifact = store.add_artifact(path)
    controller.registry.record_evaluation_artifact(evaluation_id, "tier-0-evidence", artifact)
    signed = controller.record_tier_0(evaluation_id, evidence["checks"], evaluator="c35-tier0-v1")
    return {"evidence": evidence, "artifact": artifact, "signed_metric": signed}
