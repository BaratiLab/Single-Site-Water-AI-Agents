"""Fresh-seed nine-state EOS confirmation of K2 nominee 886c4b43 against the locked parent."""
from __future__ import annotations

import copy
import json
import math
import sqlite3
import statistics
import threading
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping, Sequence

import numpy as np

from .mlbop_extension import _analysis_result
from .optimization import content_hash
from .runtime import physical_cores
from .source_identity import k2_confirmation_implementation_manifest
from .store import Store, sha256_file
from .tier_b_analysis import analyze_tier_b_job
from .tier_b_execution import K2_CONFIRMATION_EXECUTION_PROTOCOL, _resolved_profile, run_tier_b_job
from .track1_confirmation import load_confirmation_protocol as load_track1_protocol
from .track1_confirmation import model_assessment


ROOT = Path(__file__).resolve().parents[1]
SCIENTIFIC_PATH = ROOT / "protocols/c35-k2-confirmation-v1.json"
EXECUTION_PATH = ROOT / "protocols/c35-k2-confirmation-execution-v1.json"
SEEDS_PATH = ROOT / "protocols/c35-k2-confirmation-seeds-v1.json"
AUTHORIZATION_PATH = ROOT / "protocols/c35-k2-confirmation-active-v1.json"
TRACK1_SEEDS_PATH = ROOT / "protocols/c35-track1-confirmation-seeds-v1.json"
REPORT_PATH = ROOT / "reports/c35-k2-confirmation-v1.json"
MONITOR_PATH = ROOT / "reports/c35-k2-confirmation-v1-monitor.json"
CAMPAIGN_ID = "c35-k2-confirmation-v1"
SMOKE_CAMPAIGN_ID = "c35-k2-confirmation-smoke"
NAMESPACE = "k2-confirmation"
SMOKE_NAMESPACE = "k2-confirmation-smoke"
JOBS = 27
INTEGRATED_PS = 56700.0
GAS_CONSTANT_KJ_MOL_K = 0.00831446261815324
PARENT_SPEED_PS_PER_S = 0.73
EOS_PROPERTIES = {"pressure": "pressure_bar", "compressibility": "compressibility_bar_inverse",
                  "expansion": "expansion_K_inverse",
                  "pressure_temperature_slope": "pressure_temperature_slope_bar_K"}


def _load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text())


def load_protocol(path: Path = SCIENTIFIC_PATH) -> dict:
    protocol = _load_json(path)
    boundary = protocol.get("resource_boundary", {})
    if (protocol.get("kind") != "c35-k2-eos-confirmation-protocol"
            or protocol.get("name") != CAMPAIGN_ID
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("counts_toward_coefficient_tier_b") is not False
            or protocol.get("counts_toward_symbolic_unlock") is not False
            or protocol.get("may_modify_signed_evaluations") is not False
            or protocol.get("initial_production_ps") != 2000.0
            or protocol.get("maximum_production_ps") != 2000.0
            or protocol.get("extension_ps") != 0.0
            or protocol.get("adaptive_extension_authorized") is not False
            or protocol.get("replicas") != 3
            or boundary.get("jobs") != JOBS
            or boundary.get("maximum_integrated_ps") != INTEGRATED_PS
            or protocol.get("seed_manifest", {}).get("canonical_sha256")
            != content_hash(_load_json(SEEDS_PATH))):
        raise ValueError("invalid K2 confirmation scientific protocol")
    return protocol


def load_execution(path: Path = EXECUTION_PATH) -> dict:
    protocol = _load_json(path)
    if (protocol.get("kind") != "c35-k2-confirmation-execution-protocol"
            or protocol.get("name") != K2_CONFIRMATION_EXECUTION_PROTOCOL
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("scientific_protocol", {}).get("canonical_sha256")
            != content_hash(load_protocol())
            or protocol.get("maximum_concurrent_jobs") != 16
            or protocol.get("coordinate_source_sha256")
            != "b81053ebf22244febe05d9a57cc8b358eff4cc362d8a1668d3bc99e274d51cc5"):
        raise ValueError("invalid K2 confirmation execution protocol")
    return protocol


def load_authorization() -> dict:
    authorization = _load_json(AUTHORIZATION_PATH)
    granted = authorization.get("authorization", {})
    hashes = authorization.get("protocols", {})
    constraints = authorization.get("constraints", {})
    if (authorization.get("kind") != "c35-k2-confirmation-authorization"
            or granted.get("explicit_user_permission") is not True
            or granted.get("automatic_initial_launch") is not True
            or granted.get("automatic_extensions") is not False
            or granted.get("additional_replica_batches") is not False
            or granted.get("maximum_concurrent_jobs") != 16
            or hashes.get("scientific_canonical_sha256") != content_hash(load_protocol())
            or hashes.get("execution_canonical_sha256") != content_hash(load_execution())
            or hashes.get("seed_manifest_canonical_sha256") != content_hash(_load_json(SEEDS_PATH))
            or constraints.get("registry_namespace") != NAMESPACE
            or constraints.get("smoke_namespace") != SMOKE_NAMESPACE
            or constraints.get("eos_only") is not True
            or constraints.get("pause_after_report") is not True):
        raise ValueError("invalid K2 confirmation authorization")
    return authorization


def nominee_profile(protocol: Mapping[str, object] | None = None, *, root: Path = ROOT) -> dict:
    """The Tier A materialized profile of the frozen nominee, verified against the protocol."""
    model = dict((protocol or load_protocol())["model"])
    profile = _resolved_profile(_load_json(Path(root) / model["execution_profile_path"]))
    if (profile["sha256"] != model["execution_profile_sha256"]
            or profile.get("candidate_id") != model["candidate_id"]
            or profile["model"]["name"] != model["model_name"]
            or profile["model"]["model_sha256"] != model["model_sha256"]
            or profile["model"]["parameter_sha256"] != model["parameter_sha256"]):
        raise RuntimeError("K2 nominee execution profile does not match the frozen protocol")
    return profile


def logical_jobs(protocol: Mapping[str, object] | None = None) -> list[dict]:
    protocol = dict(protocol or load_protocol())
    model = protocol["model"]
    jobs = []
    for assignment in _load_json(SEEDS_PATH)["assignments"]:
        temperature = float(assignment["temperature_K"])
        density = float(assignment["density_g_cm3"])
        group_id = f"eos-T{temperature:.2f}-rho{density:.5f}"
        for replica, seed in enumerate(assignment["seeds"]):
            identity = {"campaign": CAMPAIGN_ID, "model_label": model["label"], "group_id": group_id,
                        "replica": replica, "scientific_protocol_sha256": content_hash(protocol)}
            jobs.append({
                "id": content_hash(identity), "candidate_id": model["candidate_id"],
                "model_label": model["label"], "protocol": protocol["name"],
                "group_id": group_id, "purpose": "eos", "ensemble": "nvt",
                "sites": int(protocol["sites"]), "temperature_K": temperature,
                "density_g_cm3": density, "pressure_bar": None, "replica": replica,
                "covered_by_standard_reservation": False, "seed": int(seed),
                "equilibration_ps": float(protocol["equilibration_ps"]),
                "production_ps": float(protocol["initial_production_ps"]),
                "extension_ps": float(protocol["extension_ps"]),
                "maximum_production_ps": float(protocol["maximum_production_ps"]),
                "observables": ["pressure"],
            })
    track1 = {seed for item in _load_json(TRACK1_SEEDS_PATH)["assignments"] for seed in item["seeds"]}
    if (len(jobs) != JOBS or len({job["id"] for job in jobs}) != JOBS
            or len({job["seed"] for job in jobs}) != JOBS
            or {job["seed"] for job in jobs} & (track1 | {351001})):
        raise ValueError("K2 logical matrix is not 27 EOS jobs with fresh seeds")
    return jobs


def _runtime_job(logical: Mapping[str, object], profile: Mapping[str, object],
                 scientific: Mapping[str, object], execution: Mapping[str, object],
                 implementation: Mapping[str, object], *, campaign_id: str = CAMPAIGN_ID,
                 namespace: str = NAMESPACE) -> dict:
    identity = {"logical_job_id": logical["id"], "campaign": campaign_id,
                "execution_protocol_sha256": content_hash(execution),
                "execution_profile_sha256": profile["sha256"],
                "implementation_sha256": implementation["sha256"]}
    return {
        "id": content_hash(identity), "logical_job_id": logical["id"],
        "campaign_id": campaign_id, "campaign_namespace": namespace,
        "evaluation_id": f"{campaign_id}-{logical['model_label']}",
        "candidate_id": logical["candidate_id"], "model_label": logical["model_label"],
        "counts_toward_coefficient_tier_b": False, "counts_toward_symbolic_unlock": False,
        "group_id": logical["group_id"], "purpose": "eos",
        "protocol": execution["name"], "scientific_protocol": scientific["name"],
        "scientific_protocol_sha256": content_hash(scientific),
        "execution_protocol_sha256": content_hash(execution),
        "execution_profile": copy.deepcopy(dict(profile)),
        "execution_profile_sha256": profile["sha256"],
        "implementation_sha256": implementation["sha256"],
        "implementation_files": copy.deepcopy(implementation["files"]),
        "model": profile["model"]["name"], "ensemble": "nvt",
        "sites": logical["sites"], "temperature_K": logical["temperature_K"],
        "density_g_cm3": logical["density_g_cm3"], "target_pressure_bar": None,
        "replica": logical["replica"], "seed": logical["seed"],
        "equilibration_ps": logical["equilibration_ps"],
        "production_ps": logical["production_ps"],
        "maximum_production_ps": logical["maximum_production_ps"],
        "extension_ps": logical["extension_ps"], "observables": ["pressure"],
        "initial_configuration": {
            "source": scientific["initial_configuration"], "replication_factors": [1, 1, 1],
            "coordinate_source_sha256": execution["coordinate_source_sha256"]},
        "mass_g_mol": profile["system"]["mass_g_mol"],
        "timestep_fs": execution["timestep_fs"],
        "thermostat_damping_fs": execution["thermostat_damping_fs"],
        "barostat_damping_fs": execution["barostat_damping_fs"],
        "thermo_interval_steps": execution["thermo_interval_steps"],
        "structure_interval_steps": execution["structure_interval_steps"],
        "checkpoint_interval_steps": execution["checkpoint_interval_steps"],
        "maximum_wall_seconds": execution["maximum_wall_seconds"],
        "estimated_artifact_bytes": execution["estimated_artifact_bytes_per_job"],
        "maximum_concurrent_jobs": execution["maximum_concurrent_jobs"],
        "safety_limits": copy.deepcopy(execution["limits"]), "purposes": [],
        "logical_job": copy.deepcopy(dict(logical)), "status": "planned",
    }


def confirmation_plan(*, root: Path = ROOT, profile: Mapping[str, object] | None = None) -> dict:
    scientific, execution = load_protocol(), load_execution()
    authorization = load_authorization()
    profile = dict(profile or nominee_profile(scientific, root=root))
    implementation = k2_confirmation_implementation_manifest(root)
    jobs = [_runtime_job(job, profile, scientific, execution, implementation)
            for job in logical_jobs(scientific)]
    plan = {"schema_version": 1, "kind": "c35-k2-confirmation-execution-plan",
            "campaign_id": CAMPAIGN_ID, "campaign_namespace": NAMESPACE,
            "scientific_protocol_sha256": content_hash(scientific),
            "execution_protocol_sha256": content_hash(execution),
            "authorization_sha256": content_hash(authorization),
            "implementation": implementation, "maximum_concurrent_jobs": 16,
            "integrated_ps": sum(job["equilibration_ps"] + job["production_ps"] for job in jobs),
            "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def smoke_plan(*, root: Path = ROOT, profile: Mapping[str, object] | None = None,
               jobs: int = 16) -> dict:
    """Throwaway 20 ps scaling check (5 ps equilibration + 15 ps production) of the first jobs."""
    scientific, execution = load_protocol(), load_execution()
    profile = dict(profile or nominee_profile(scientific, root=root))
    implementation = k2_confirmation_implementation_manifest(root)
    runtime = []
    for logical in logical_jobs(scientific)[:jobs]:
        short = {**logical, "equilibration_ps": 5.0, "production_ps": 15.0,
                 "maximum_production_ps": 15.0}
        runtime.append(_runtime_job(short, profile, scientific, execution, implementation,
                                    campaign_id=SMOKE_CAMPAIGN_ID, namespace=SMOKE_NAMESPACE))
    plan = {"schema_version": 1, "kind": "c35-k2-confirmation-smoke-plan",
            "campaign_id": SMOKE_CAMPAIGN_ID, "campaign_namespace": SMOKE_NAMESPACE,
            "implementation": implementation, "jobs": runtime}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def register_plan(store: Store, plan: Mapping[str, object]) -> dict:
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    namespace = plan.get("campaign_namespace")
    count = JOBS if namespace == NAMESPACE else len(plan.get("jobs", []))
    if (store.namespace != namespace or namespace not in {NAMESPACE, SMOKE_NAMESPACE}
            or plan.get("plan_sha256") != expected
            or len(plan.get("jobs", [])) != count
            or any(job.get("purpose") != "eos"
                   or job.get("protocol") != K2_CONFIRMATION_EXECUTION_PROTOCOL
                   or job.get("campaign_namespace") != namespace
                   or job.get("counts_toward_coefficient_tier_b") is not False
                   or job.get("counts_toward_symbolic_unlock") is not False
                   for job in plan["jobs"])):
        raise ValueError("invalid K2 confirmation plan")
    digest, reused = store.import_plan(dict(plan), path=f"<{plan['campaign_id']}>")
    return {"plan_sha256": digest, "reused": reused, "jobs": count,
            "integrated_ps": sum(float(job["equilibration_ps"]) + float(job["production_ps"])
                                 for job in plan["jobs"])}


def _speed(store: Store, run_id: str) -> float | None:
    """Integrated ps per wall second of the terminal attempt."""
    attempts = store.attempts_for_run(run_id)
    if not attempts or attempts[-1]["status"] != "complete" or not attempts[-1]["finished_at"]:
        return None
    details, job = attempts[-1]["details"], store.get_run(run_id)
    seconds = (datetime.fromisoformat(attempts[-1]["finished_at"])
               - datetime.fromisoformat(attempts[-1]["started_at"])).total_seconds()
    start = int(details["start_step"])
    ps = ((int(details["steps"]) - start) * float(job["timestep_fs"]) / 1000.0
          + (float(job["equilibration_ps"]) if start == 0 else 0.0))
    return ps / seconds if seconds > 0 else None


class K2ConfirmationSupervisor:
    """Run the registered matrix once to completion and analyze it; never extends."""

    def __init__(self, store: Store, plan: Mapping[str, object], *, root: Path = ROOT,
                 maximum_workers: int = 16,
                 job_executor: Callable[..., dict] = run_tier_b_job,
                 analyzer: Callable[..., dict] = analyze_tier_b_job,
                 core_provider: Callable[[], list[int]] = physical_cores,
                 monitor_path: Path | None = None):
        if (store.namespace != plan.get("campaign_namespace")
                or store.namespace not in {NAMESPACE, SMOKE_NAMESPACE}
                or not 1 <= maximum_workers <= 16):
            raise ValueError("invalid K2 confirmation supervisor boundary")
        self.store, self.plan, self.root = store, dict(plan), Path(root)
        self.maximum_workers = int(maximum_workers)
        self.job_executor, self.analyzer = job_executor, analyzer
        self.core_provider, self.monitor_path = core_provider, monitor_path
        self.scientific = load_protocol()
        self._lock = threading.Lock()

    def prepare(self) -> dict:
        return register_plan(self.store, self.plan)

    def _runs(self) -> list[dict]:
        return [self.store.get_run(str(job["id"])) for job in self.plan["jobs"]]

    def _analyzed(self, run_id: str) -> bool:
        return bool(self.store.artifacts_for_run(run_id, "tier-b-analysis"))

    def _resumable(self, run: Mapping[str, object]) -> bool:
        attempts = self.store.attempts_for_run(str(run["id"]))
        return bool(run["status"] == "failed" and attempts
                    and attempts[-1]["details"].get("resume_allowed") and len(attempts) < 3)

    def _monitor(self) -> None:
        if self.monitor_path is None:
            return
        with self._lock:
            runs = self._runs()
            status = {}
            for run in runs:
                status[run["status"]] = status.get(run["status"], 0) + 1
            speeds = [s for s in (_speed(self.store, str(run["id"])) for run in runs) if s]
            payload = {"campaign_id": self.plan["campaign_id"], "updated_at": datetime.now().isoformat(),
                       "jobs": len(runs), "status_counts": status,
                       "analyzed": sum(self._analyzed(str(run["id"])) for run in runs),
                       "median_speed_ps_per_s": statistics.median(speeds) if speeds else None}
            Path(self.monitor_path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")

    def _execute(self, run_id: str, core: int) -> dict:
        try:
            return self.job_executor(self.store, run_id, self.root, core=core)
        finally:
            self._monitor()

    def _run_wave(self) -> int:
        eligible = [run for run in self._runs()
                    if run["status"] in {"planned", "interrupted"} or self._resumable(run)]
        eligible = eligible[:self.maximum_workers]
        if not eligible:
            return 0
        cores = self.core_provider()
        if len(cores) < len(eligible):
            raise RuntimeError("K2 supervisor lacks distinct physical cores")
        offset = 4 if len(cores) >= len(eligible) + 4 else 0
        with ThreadPoolExecutor(max_workers=len(eligible), thread_name_prefix="k2") as pool:
            futures = [pool.submit(self._execute, str(run["id"]), cores[offset + index])
                       for index, run in enumerate(eligible)]
            for future in futures:
                future.result()
        return len(eligible)

    def _analyze(self) -> int:
        count = 0
        for run in self._runs():
            if run["status"] == "complete" and not self._analyzed(str(run["id"])):
                self.analyzer(self.store, str(run["id"]), self.root,
                              scientific_protocol=self.scientific)
                count += 1
        return count

    def run(self) -> dict:
        preparation = self.prepare()
        for cycle in range(1, 100):
            analyzed = self._analyze()
            runs = self._runs()
            failures = [str(run["id"]) for run in runs
                        if run["status"] == "failed" and not self._resumable(run)]
            if failures:
                raise RuntimeError(f"K2 confirmation jobs failed terminally: {failures}")
            if all(run["status"] == "complete" and self._analyzed(str(run["id"])) for run in runs):
                self._monitor()
                speeds = [_speed(self.store, str(run["id"])) for run in runs]
                return {"status": "complete", "preparation": preparation, "cycles": cycle,
                        "jobs": len(runs), "speeds_ps_per_s": speeds,
                        "attempts": sum(len(self.store.attempts_for_run(str(run["id"])))
                                        for run in runs)}
            if not self._run_wave() and not analyzed:
                raise RuntimeError("K2 supervisor made no progress")
        raise RuntimeError("K2 supervisor exceeded its cycle limit")


def smoke_verdict(speeds: Sequence[float | None], pressures: Sequence[float], *,
                  expected_jobs: int = 16) -> dict:
    finite = [s for s in speeds if s is not None and math.isfinite(s)]
    median = statistics.median(finite) if finite else None
    passed = (len(finite) == expected_jobs and len(pressures) == expected_jobs
              and all(math.isfinite(p) for p in pressures)
              and median is not None and median >= 0.7 * PARENT_SPEED_PS_PER_S)
    return {"passed": passed, "workers": 16 if passed else 8, "median_speed_ps_per_s": median,
            "threshold_ps_per_s": 0.7 * PARENT_SPEED_PS_PER_S, "completed": len(finite)}


def candidate_assessment(store: Store, plan: Mapping[str, object]) -> dict:
    runs = [store.get_run(str(job["id"])) for job in plan["jobs"]]
    results = {str(run["logical_job_id"]): _analysis_result(store, run) for run in runs}
    return model_assessment([run["logical_job"] for run in runs], results, load_protocol())


def parent_recomputation(root: Path = ROOT, label: str = "786c9e00") -> dict:
    """The Track 1 estimator re-applied to the parent's stored terminal analyses (parity check)."""
    store = Store.for_namespace(Path(root) / ".waterpot", "track1-confirmation")
    latest = {}
    for run in store.list_runs():
        if run.get("campaign_id") != "c35-track1-confirmation-v1" or run.get("model_label") != label:
            continue
        key = str(run["logical_job_id"])
        rank = (float(run["production_ps"]), int(run.get("extension_round", 0)), run["id"])
        if key not in latest or rank > latest[key][0]:
            latest[key] = (rank, run)
    runs = [run for _, run in latest.values()]
    if len(runs) != JOBS:
        raise RuntimeError("parent Track 1 archive does not have 27 logical jobs")
    results = {str(run["logical_job_id"]): _analysis_result(store, run) for run in runs}
    return model_assessment([run["logical_job"] for run in runs], results, load_track1_protocol())


def parent_arm(protocol: Mapping[str, object] | None = None, *, root: Path = ROOT) -> dict:
    spec = dict((protocol or load_protocol())["parent_arm"])
    path = Path(root) / spec["source"]
    report = _load_json(path)
    if sha256_file(path) != spec["raw_sha256"] or report.get("report_sha256") != spec["report_sha256"]:
        raise RuntimeError("parent Track 1 terminal report changed")
    properties = report["mandatory_properties"]
    return {name: {"mean": float(properties[key][spec["label"]]["mean"]),
                   "standard_error": float(properties[key][spec["label"]]["standard_error"])}
            for name, key in EOS_PROPERTIES.items()}


def ambient_density(properties: Mapping[str, Mapping[str, float]], rho0: float = 0.99705) -> dict:
    """Density where the global-linear EOS gives 1 bar at 298.15 K (covariance neglected)."""
    p0, se_p = properties["pressure"]["mean"], properties["pressure"]["standard_error"]
    kappa, se_k = properties["compressibility"]["mean"], properties["compressibility"]["standard_error"]
    mean = rho0 + (1.0 - p0) * rho0 * kappa
    se = rho0 * math.hypot(kappa * se_p, (1.0 - p0) * se_k)
    return {"mean": mean, "standard_error": se}


def difference(candidate: Mapping[str, float], parent: Mapping[str, float]) -> dict:
    delta = float(candidate["mean"]) - float(parent["mean"])
    se = math.hypot(float(candidate["standard_error"]), float(parent["standard_error"]))
    return {"difference": delta, "standard_error": se, "lower_95": delta - 1.96 * se,
            "upper_95": delta + 1.96 * se}


def gates(values: Mapping[str, Mapping[str, float]], protocol: Mapping[str, object]) -> dict[str, bool]:
    spec = protocol["mandatory_properties"]

    def within(name):
        target = float(spec[name]["target"])
        tolerance = (float(spec[name]["absolute_tolerance"]) if "absolute_tolerance" in spec[name]
                     else abs(target) * float(spec[name]["relative_tolerance"]))
        return abs(float(values[name]["mean"]) - target) <= tolerance

    output = {name: within(name) for name in ("pressure", "compressibility", "expansion",
                                               "pressure_temperature_slope", "ambient_density",
                                               "cohesion")}
    output["rdf_rmse"] = float(values["rdf_rmse"]["mean"]) <= float(spec["rdf_rmse"]["maximum"])
    return output


PROTECTED = ("pressure", "compressibility", "ambient_density", "cohesion", "rdf_rmse")


def classify(candidate: Mapping[str, Mapping[str, float]], parent: Mapping[str, Mapping[str, float]],
             protocol: Mapping[str, object], *, candidate_rejected: bool = False) -> dict:
    candidate_gates, parent_gates = gates(candidate, protocol), gates(parent, protocol)
    expansion = difference(candidate["expansion"], parent["expansion"])
    regressions = [name for name in PROTECTED if parent_gates[name] and not candidate_gates[name]]
    if candidate_rejected or regressions:
        outcome = "regression"
    elif all(candidate_gates.values()) and expansion["lower_95"] > 0:
        outcome = "confirmed"
    elif expansion["lower_95"] > 0:
        outcome = "improved-not-confirmed"
    else:
        outcome = "unresolved"
    return {"outcome": outcome, "candidate_gates": candidate_gates, "parent_gates": parent_gates,
            "regressions": regressions, "candidate_rejected": candidate_rejected,
            "expansion_difference": expansion}


def checkpoint_records(namespace: str, campaign_id: str, candidate_id: str,
                       temperature: float, density: float, root: Path = ROOT) -> list[tuple]:
    store = Path(root) / ".waterpot/namespaces" / namespace
    with sqlite3.connect(f"file:{store}/index.sqlite3?mode=ro", uri=True) as db:
        return db.execute("""
            SELECT DISTINCT json_extract(r.record_json,'$.replica'),a.path,a.sha256
            FROM runs r JOIN run_artifacts ra ON r.id=ra.run_id JOIN artifacts a ON ra.sha256=a.sha256
            WHERE ra.role='checkpoint' AND r.status='complete'
            AND json_extract(r.record_json,'$.candidate_id')=?
            AND json_extract(r.record_json,'$.campaign_id')=?
            AND json_extract(r.record_json,'$.temperature_K')=?
            AND json_extract(r.record_json,'$.density_g_cm3')=?
            ORDER BY 1,3""", (candidate_id, campaign_id, temperature, density)).fetchall()


def _replica_structure(args) -> dict:
    from .shell_angle_screen import _lammps_frame
    from .tail_restoring import rdf_edges, rdf_histogram, rdf_rmse
    from .tier0 import _load_lammps
    from .coordination_response import VOLUMES
    records, model, parameter_file, isolated, temperature, frames = args
    edges, target, mask = rdf_edges()
    module = _load_lammps(ROOT)
    by_step = {}
    for path, digest in records:
        if sha256_file(Path(path)) != digest:
            raise ValueError(f"checkpoint checksum mismatch for {path}")
        step, x, box, [(pe, _)] = _lammps_frame(module, path, model, [ROOT / parameter_file])
        if step % 25000 or not 0 < step <= 25000 * frames:
            continue
        if not np.isclose(box.prod(), VOLUMES[1], rtol=1e-6):
            raise ValueError("central checkpoint has an unexpected volume")
        by_step.setdefault(step, (pe, rdf_histogram(x, box, edges)))
    if len(by_step) != frames:
        raise RuntimeError(f"expected {frames} production checkpoints, found {len(by_step)}")
    energies = np.array([by_step[step][0] for step in sorted(by_step)])
    histograms = np.array([by_step[step][1] for step in sorted(by_step)])
    uniform = np.full(frames, 1.0 / frames)
    return {"cohesion_kJ_mol": float(isolated - energies.mean() / 512 + GAS_CONSTANT_KJ_MOL_K * temperature),
            "rdf_rmse": float(rdf_rmse(histograms, uniform, edges, target, mask, VOLUMES[1])),
            "frames": frames}


def central_structure(arms: Mapping[str, Mapping[str, object]], *, root: Path = ROOT,
                      temperature: float = 298.15, density: float = 0.99705, frames: int = 80) -> dict:
    """Cohesion and RDF RMSE from `run 0` on each arm's central-state production checkpoints."""
    from .tier_a import _isolated_energy
    jobs, keys = [], []
    for label, arm in arms.items():
        profile = arm["profile"]
        model = _load_json(Path(root) / profile["model"]["model_file"])
        records = checkpoint_records(arm["namespace"], arm["campaign_id"], profile["candidate_id"],
                                     temperature, density, root)
        replicas = sorted({row[0] for row in records})
        if replicas != [0, 1, 2]:
            raise RuntimeError(f"{label}: central-state replicas are {replicas}")
        for replica in replicas:
            rows = [(path, digest) for rep, path, digest in records if rep == replica]
            jobs.append((rows, profile["model"], profile["model"]["parameter_file"],
                         _isolated_energy(model), temperature, frames))
            keys.append((label, replica))
    with ProcessPoolExecutor(len(jobs)) as pool:
        values = list(pool.map(_replica_structure, jobs))
    output = {}
    for label in arms:
        replicas = [value for key, value in zip(keys, values) if key[0] == label]
        output[label] = {"replicas": replicas}
        for name in ("cohesion_kJ_mol", "rdf_rmse"):
            means = [item[name] for item in replicas]
            output[label][name] = {"mean": float(np.mean(means)),
                                   "standard_error": float(np.std(means, ddof=1) / math.sqrt(len(means)))}
    return output
