"""Deterministic 512-site Tier A molecular-dynamics screen for c35."""
from __future__ import annotations

import ctypes
import hashlib
import io
import json
import math
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, Mapping

import numpy as np

from .optimization import SearchController, canonical_json, content_hash, tier_a_gate
from .store import Store
from .tier0 import _load_lammps
from .runtime import symbolic_runtime_diagnostics


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "protocols/c35-tier-a-v1.json"
BASELINE_MODEL_PATH = ROOT / "frozen-c34.json"
KCAL_TO_KJ = 4.184
ATM_TO_BAR = 1.01325
GAS_CONSTANT_KJ_MOL_K = 0.008314462618


def load_tier_a_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    if protocol.get("kind") != "c35-tier-a-protocol" or protocol.get("name") != "c35-tier-a-v1":
        raise ValueError("unsupported Tier A protocol")
    required = {"sites", "temperature_K", "densities_g_cm3", "central_density_g_cm3",
                "pressure_targets_bar", "equilibration_ps", "production_ps", "nve_ps", "limits"}
    if required - protocol.keys() or len(protocol["densities_g_cm3"]) != 3:
        raise ValueError("incomplete Tier A protocol")
    total = len(protocol["densities_g_cm3"]) * (protocol["equilibration_ps"] + protocol["production_ps"]) + protocol["nve_ps"]
    if total != SearchController.TIER_A_PS:
        raise ValueError("Tier A protocol does not match the controller reservation")
    return protocol


def tier_a_jobs(candidate_id: str, protocol: Mapping[str, object] | None = None) -> list[dict]:
    """Return the immutable logical jobs whose integrated time totals 95 ps."""
    p = dict(protocol or load_tier_a_protocol())
    jobs = []
    for density in p["densities_g_cm3"]:
        jobs.append({"kind": "nvt", "candidate_id": candidate_id, "sites": p["sites"],
                     "temperature_K": p["temperature_K"], "density_g_cm3": density,
                     "seed": p["seed"], "equilibration_ps": p["equilibration_ps"],
                     "production_ps": p["production_ps"]})
    jobs.append({"kind": "nve", "candidate_id": candidate_id, "sites": p["sites"],
                 "temperature_K": p["temperature_K"], "density_g_cm3": p["central_density_g_cm3"],
                 "seed": p["seed"], "production_ps": p["nve_ps"],
                 "starts_from": "central-nvt-final-state"})
    return jobs


def _rdf_target(root: Path, protocol: Mapping[str, object]) -> tuple[np.ndarray, np.ndarray]:
    spec = protocol["rdf"]
    archive = Path(root) / spec["archive"]
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != spec["archive_sha256"]:
        raise ValueError("RDF reference archive hash mismatch")
    with zipfile.ZipFile(archive) as source:
        with np.load(io.BytesIO(source.read(spec["member"]))) as data:
            radius = np.asarray(data[spec["radius_field"]], dtype=float)
            target = np.asarray(data[spec["target_field"]], dtype=float)
    if radius.shape != target.shape or not np.all(np.isfinite(target)):
        raise ValueError("invalid RDF reference")
    return radius, target


def _isolated_energy(model: Mapping[str, object]) -> float:
    embedding, under = model.get("embedding", {}), model.get("undercoordination", {})
    n0 = float(embedding.get("n0", 0.0))
    return (float(embedding.get("K2", 0.0)) * n0**2 - float(embedding.get("K1", 0.0)) * n0
            - float(embedding.get("h3", 0.0)) * n0**3 + float(embedding.get("h4", 0.0)) * n0**4
            + float(under.get("A3", 0.0)) + float(under.get("A4", 0.0)))


def _physics_model_hash(model: Mapping[str, object]) -> str:
    value = dict(model)
    value.pop("c35_materialization", None)
    return content_hash(value)


def _validate_baseline(baseline: Mapping[str, object], protocol: Mapping[str, object]) -> None:
    frozen = json.loads(BASELINE_MODEL_PATH.read_text())
    value = baseline.get("pressure_screen_rmse_bar")
    if (baseline.get("kind") != "c35-tier-a-baseline"
            or baseline.get("protocol_sha256") != content_hash(protocol)
            or baseline.get("physics_model_sha256") != _physics_model_hash(frozen)
            or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0
            or not isinstance(baseline.get("evidence_sha256"), str)
            or len(baseline["evidence_sha256"]) != 64):
        raise ValueError("matched c34 Tier A baseline is missing or incompatible")


def _minimum_distances(frames: list[np.ndarray], boxes: list[np.ndarray]) -> float:
    result = math.inf
    for frame, box in zip(frames, boxes):
        first, second = np.triu_indices(len(frame), 1)
        delta = frame[second] - frame[first]
        delta -= box * np.rint(delta / box)
        result = min(result, float(np.min(np.linalg.norm(delta, axis=1))))
    return result


def _structure(frames: list[np.ndarray], boxes: list[np.ndarray], root: Path,
               protocol: Mapping[str, object]) -> dict:
    radius, target = _rdf_target(root, protocol)
    width = float(protocol["rdf"]["bin_width_A"])
    edges = np.arange(0.0, float(radius[-1]) + width * 1.01, width)
    if len(edges) != len(radius) + 1 or not np.allclose((edges[1:] + edges[:-1]) / 2, radius):
        raise ValueError("RDF reference bins do not match the Tier A histogram")
    histogram = np.zeros(len(radius), dtype=float)
    coordination = []
    for frame, box in zip(frames, boxes):
        first, second = np.triu_indices(len(frame), 1)
        delta = frame[second] - frame[first]
        delta -= box * np.rint(delta / box)
        distances = np.linalg.norm(delta, axis=1)
        histogram += np.histogram(distances, edges)[0]
        coordination.append(2 * np.count_nonzero(distances <= protocol["coordination_cutoff_A"]) / len(frame))
    volume = float(np.prod(boxes[0]))
    pairs = len(frames[0]) * (len(frames[0]) - 1) / 2
    shells = 4 * math.pi / 3 * np.diff(edges**3)
    rdf = histogram / (len(frames) * pairs * shells / volume)
    mask = ((radius >= protocol["rdf"]["minimum_radius_A"])
            & (radius <= protocol["rdf"]["maximum_radius_A"]))
    return {"rdf_rmse": float(np.sqrt(np.mean((rdf[mask] - target[mask])**2))),
            "coordination": float(np.mean(coordination)), "rdf_frames": len(frames),
            "rdf_radius_A": radius.tolist(), "rdf_g": rdf.tolist()}


class TierARuntimeError(RuntimeError):
    """A state failure that preserves MD already consumed before the exception."""
    def __init__(self, message: str, integrated_ps: float):
        super().__init__(message)
        self.integrated_ps = float(integrated_ps)


class LammpsTierARunner:
    """Runs one state at a time using the candidate-specific execution profile."""
    def __init__(self, root: Path):
        self.root = Path(root)

    def __call__(self, profile: Mapping[str, object], density: float,
                 protocol: Mapping[str, object], *, central: bool) -> dict:
        module = _load_lammps(self.root)
        lmp = module.lammps(cmdargs=["-log", "none", "-screen", "none"])
        integrated_steps = 0
        try:
            model, system, neighbor = profile["model"], profile["system"], profile["neighbor"]
            parameter = Path(model["parameter_file"])
            if not parameter.is_absolute():
                parameter = self.root / parameter
            source = self.root / protocol["initial_configuration"]
            count = int(protocol["sites"])
            volume = count * float(protocol["mass_g_mol"]) / (float(density) * 6.02214076e23) * 1e24
            length = volume ** (1 / 3)
            commands = [f"units {system['units']}", f"atom_style {system['atom_style']}", "boundary p p p",
                        "atom_modify map array sort 0 0.0", f"plugin load {self.root / model['plugin']}",
                        f"read_data {source}", f"change_box all x final 0 {length:.17g} y final 0 {length:.17g} z final 0 {length:.17g} remap",
                        f"pair_style {model['pair_style']}", f"pair_coeff * * {parameter}",
                        f"mass 1 {protocol['mass_g_mol']}", f"neighbor {neighbor['skin_A']} {neighbor['style']}",
                        f"neigh_modify every {neighbor['every']} delay {neighbor['delay']} check {'yes' if neighbor['check'] else 'no'}",
                        f"timestep {protocol['timestep_fs']}",
                        f"velocity all create {protocol['temperature_K']} {protocol['seed']} mom yes rot no dist gaussian",
                        "fix integrate all nve",
                        f"fix thermostat all langevin {protocol['temperature_K']} {protocol['temperature_K']} {protocol['thermostat_damping_fs']} {protocol['seed'] + 17} zero yes",
                        "thermo_style custom step temp pe etotal press lx ly lz ndanger", "thermo 0"]
            for command in commands:
                lmp.command(command)
            equilibration_steps = round(float(protocol["equilibration_ps"]) * 1000 / float(protocol["timestep_fs"]))
            production_steps = round(float(protocol["production_ps"]) * 1000 / float(protocol["timestep_fs"]))
            lmp.command(f"run {equilibration_steps} post no")
            integrated_steps += equilibration_steps
            temperatures, pressures, potential = [], [], []
            frames, boxes = [], []
            interval = int(protocol["thermo_interval_steps"])
            structure_interval = int(protocol["structure_interval_steps"])
            for step in range(interval, production_steps + 1, interval):
                lmp.command(f"run {interval} post no")
                integrated_steps += interval
                temperatures.append(float(lmp.get_thermo("temp")))
                pressures.append(float(lmp.get_thermo("press")) * ATM_TO_BAR)
                potential.append(float(lmp.get_thermo("pe")) * KCAL_TO_KJ)
                if central and step % structure_interval == 0:
                    raw = lmp.gather_atoms("x", 1, 3)
                    frames.append(np.ctypeslib.as_array(
                        ctypes.cast(raw, ctypes.POINTER(ctypes.c_double)), shape=(count * 3,)).copy().reshape(count, 3))
                    boxes.append(np.array([float(lmp.get_thermo(name)) for name in ("lx", "ly", "lz")]))
            dangerous = int(lmp.get_thermo("ndanger"))
            nve = []
            if central:
                lmp.command("unfix thermostat")
                nve_steps = round(float(protocol["nve_ps"]) * 1000 / float(protocol["timestep_fs"]))
                nve_interval = int(protocol["nve_interval_steps"])
                for _ in range(nve_steps // nve_interval):
                    lmp.command(f"run {nve_interval} post no")
                    integrated_steps += nve_interval
                    nve.append(float(lmp.get_thermo("etotal")) * KCAL_TO_KJ)
                dangerous = max(dangerous, int(lmp.get_thermo("ndanger")))
            return {"density_g_cm3": float(density), "temperature_samples_K": temperatures,
                    "pressure_samples_bar": pressures, "potential_samples_kJ_mol": potential,
                    "frames_A": frames, "boxes_A": boxes, "nve_total_energy_kJ_mol": nve,
                    "dangerous_neighbor_builds": dangerous,
                    "symbolic_runtime": symbolic_runtime_diagnostics(lmp, model),
                    "integrated_ps": integrated_steps * float(protocol["timestep_fs"]) / 1000}
        except Exception as exc:
            used = integrated_steps * float(protocol["timestep_fs"]) / 1000
            raise TierARuntimeError(str(exc), used) from exc
        finally:
            lmp.close()


def _summarize(candidate_id: str, model: Mapping[str, object], states: list[dict], root: Path,
               protocol: Mapping[str, object], baseline: Mapping[str, object] | None,
               *, baseline_run: bool) -> dict:
    pressures = [float(np.mean(state["pressure_samples_bar"])) for state in states]
    temperatures = [value for state in states for value in state["temperature_samples_K"]]
    central_index = list(protocol["densities_g_cm3"]).index(protocol["central_density_g_cm3"])
    central = states[central_index]
    targets = np.asarray(protocol["pressure_targets_bar"], dtype=float)
    pressure_rmse = float(np.sqrt(np.mean((np.asarray(pressures) - targets)**2)))
    potential = float(np.mean(central["potential_samples_kJ_mol"]))
    cohesion = (_isolated_energy(model) - potential / float(protocol["sites"])
                + GAS_CONSTANT_KJ_MOL_K * float(np.mean(central["temperature_samples_K"])))
    structure = _structure(central["frames_A"], central["boxes_A"], root, protocol)
    all_frames = [frame for state in states for frame in state["frames_A"]]
    all_boxes = [box for state in states for box in state["boxes_A"]]
    nve = np.asarray(central["nve_total_energy_kJ_mol"], dtype=float)
    finite_arrays = [pressures, temperatures, [potential, cohesion], nve.tolist()]
    symbolic_states = [state.get("symbolic_runtime") for state in states]
    symbolic_expected = any(state is not None for state in symbolic_states)
    symbolic_minima = [item["minimum_effective_angular_stiffness_kJ_mol"]
                       for item in symbolic_states if item is not None
                       and item["minimum_effective_angular_stiffness_kJ_mol"] is not None]
    safety = (not all(math.isfinite(float(value)) for values in finite_arrays for value in values)
              or any(not 100 <= float(value) <= 700 for value in temperatures))
    ratio = 1.0 if baseline_run else math.nan
    if not baseline_run:
        if not baseline:
            raise ValueError("matched c34 Tier A baseline is missing or incompatible")
        _validate_baseline(baseline, protocol)
        ratio = pressure_rmse / float(baseline["pressure_screen_rmse_bar"])
    metrics = {"central_pressure_abs_error_bar": abs(pressures[central_index] - targets[central_index]),
               "pressure_screen_relative_to_c34": ratio,
               "cohesion_relative_error": abs(cohesion - protocol["cohesion_target_kJ_mol"]) / protocol["cohesion_target_kJ_mol"],
               "rdf_rmse": structure["rdf_rmse"],
               "nve_range_kj_mol_bead": float(np.ptp(nve)) / float(protocol["sites"]),
               "minimum_pair_distance_A": _minimum_distances(all_frames, all_boxes),
               "temperature_K": float(np.mean(temperatures)), "safety_failure": safety,
               "dangerous_neighbor_build": any(state["dangerous_neighbor_builds"] > protocol["limits"]["maximum_dangerous_neighbor_builds"] for state in states)}
    passed, failures = tier_a_gate(metrics)
    return {"schema_version": 1, "kind": "c35-tier-a-evidence", "candidate_id": candidate_id,
            "protocol_sha256": content_hash(protocol), "physics_model_sha256": _physics_model_hash(model),
            "status": "passed" if passed else "rejected",
            "metrics": metrics, "failure_classes": failures,
            "diagnostics": {"mean_pressure_bar": pressures, "pressure_targets_bar": targets.tolist(),
                            "pressure_screen_rmse_bar": pressure_rmse, "cohesion_proxy_kJ_mol": cohesion,
                            "coordination": structure["coordination"], "rdf_frames": structure["rdf_frames"],
                            "dangerous_neighbor_builds": [state["dangerous_neighbor_builds"] for state in states],
                            "symbolic_runtime": ({
                                "maximum_coordination": max(
                                    item["maximum_coordination"] for item in symbolic_states if item is not None),
                                "minimum_effective_angular_stiffness_kJ_mol": (
                                    min(symbolic_minima) if symbolic_minima else None),
                                "states": symbolic_states,
                                "guard_passed": True,
                            } if symbolic_expected else None)},
            "integrated_ps": float(sum(state["integrated_ps"] for state in states))}


def evaluate_tier_a(candidate_id: str, model: Mapping[str, object], profile: Mapping[str, object], *,
                    root: Path, baseline: Mapping[str, object] | None,
                    protocol: Mapping[str, object] | None = None,
                    runner: Callable | None = None, baseline_run: bool = False) -> dict:
    p = dict(protocol or load_tier_a_protocol())
    run = runner or LammpsTierARunner(root)
    states = []
    try:
        for density in p["densities_g_cm3"]:
            states.append(run(profile, float(density), p, central=density == p["central_density_g_cm3"]))
        return _summarize(candidate_id, model, states, Path(root), p, baseline, baseline_run=baseline_run)
    except Exception as exc:
        used = (sum(float(state.get("integrated_ps", 0.0)) for state in states)
                + float(getattr(exc, "integrated_ps", 0.0)))
        metrics = {name: math.nan for name in ("central_pressure_abs_error_bar", "pressure_screen_relative_to_c34",
                                                "cohesion_relative_error", "rdf_rmse", "nve_range_kj_mol_bead",
                                                "minimum_pair_distance_A", "temperature_K")}
        metrics.update({"safety_failure": True, "dangerous_neighbor_build": False})
        return {"schema_version": 1, "kind": "c35-tier-a-evidence", "candidate_id": candidate_id,
                "protocol_sha256": content_hash(p), "status": "rejected", "metrics": metrics,
                "failure_classes": ["runtime-or-reference-error"],
                "diagnostics": {"error": str(exc)}, "integrated_ps": used}


def tier_a_baseline(evidence: Mapping[str, object]) -> dict:
    if evidence.get("kind") != "c35-tier-a-evidence" or evidence.get("status") not in {"passed", "rejected"}:
        raise ValueError("invalid c34 Tier A evidence")
    value = evidence.get("diagnostics", {}).get("pressure_screen_rmse_bar")
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError("c34 baseline pressure screen is unavailable")
    frozen = json.loads(BASELINE_MODEL_PATH.read_text())
    if evidence.get("physics_model_sha256") != _physics_model_hash(frozen):
        raise ValueError("Tier A baseline evidence is not the exact c34 physics model")
    return {"schema_version": 1, "kind": "c35-tier-a-baseline", "candidate_id": evidence["candidate_id"],
            "protocol_sha256": evidence["protocol_sha256"], "pressure_screen_rmse_bar": float(value),
            "physics_model_sha256": evidence["physics_model_sha256"],
            "evidence_sha256": content_hash(evidence)}


def run_tier_a(controller: SearchController, evaluation_id: str, model: Mapping[str, object],
               profile: Mapping[str, object], baseline: Mapping[str, object], *, root: Path, store: Store,
               protocol: Mapping[str, object] | None = None, runner: Callable | None = None) -> dict:
    p = dict(protocol or load_tier_a_protocol())
    _validate_baseline(baseline, p)
    evidence = evaluate_tier_a(profile["candidate_id"], model, profile, root=root, baseline=baseline,
                               protocol=protocol, runner=runner)
    store.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tier-a-evidence-", dir=store.root) as temporary:
        path = Path(temporary) / "tier-a-evidence.json"
        path.write_bytes(canonical_json(evidence) + b"\n")
        artifact = store.add_artifact(path)
        baseline_path = Path(temporary) / "tier-a-baseline.json"
        baseline_path.write_bytes(canonical_json(baseline) + b"\n")
        baseline_artifact = store.add_artifact(baseline_path)
    controller.registry.record_evaluation_artifact(evaluation_id, "tier-a-evidence", artifact)
    controller.registry.record_evaluation_artifact(evaluation_id, "tier-a-baseline", baseline_artifact)
    signed = controller.record_tier_a(evaluation_id, evidence["metrics"],
                                      used_ps=evidence["integrated_ps"], evaluator="c35-tier-a-v1")
    return {"evidence": evidence, "artifact": artifact, "baseline_artifact": baseline_artifact,
            "signed_metric": signed}
