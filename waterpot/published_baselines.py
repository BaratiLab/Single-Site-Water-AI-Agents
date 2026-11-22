"""Matched benchmark of published single-site water models (mW, ML-mW) plus K2 NPT density."""
from __future__ import annotations

import json
import math
import queue
import statistics
import threading
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping, Sequence

import numpy as np

from .eos import fit
from .k2_confirmation import (GAS_CONSTANT_KJ_MOL_K, _runtime_job, _speed, checkpoint_records,
                              difference, nominee_profile)
from .k2_confirmation import load_protocol as load_k2_protocol
from .mlbop_extension import _analysis_result
from .optimization import content_hash
from .profile import lammps_energy_to_kcal_mol
from .runtime import physical_cores
from .source_identity import published_baselines_implementation_manifest
from .store import Store, sha256_file
from .tier_b import _state_groups
from .tier_b_analysis import analyze_tier_b_job
from .tier_b_execution import PUBLISHED_BASELINES_EXECUTION_PROTOCOL, _resolved_profile, run_tier_b_job
from .track1_confirmation import load_confirmation_protocol as load_track1_protocol
from .track1_confirmation import model_assessment


ROOT = Path(__file__).resolve().parents[1]
SCIENTIFIC_PATH = ROOT / "protocols/c35-published-baselines-v1.json"
EXECUTION_PATH = ROOT / "protocols/c35-published-baselines-execution-v1.json"
SEEDS_PATH = ROOT / "protocols/c35-published-baselines-seeds-v1.json"
AUTHORIZATION_PATH = ROOT / "protocols/c35-published-baselines-active-v1.json"
TRACK1_SEEDS_PATH = ROOT / "protocols/c35-track1-confirmation-seeds-v1.json"
K2_SEEDS_PATH = ROOT / "protocols/c35-k2-confirmation-seeds-v1.json"
REPORT_PATH = ROOT / "reports/c35-published-baselines-v1.json"
MONITOR_PATH = ROOT / "reports/c35-published-baselines-v1-monitor.json"
CAMPAIGN_ID = "c35-published-baselines-v1"
SMOKE_CAMPAIGN_ID = "c35-published-baselines-smoke"
NAMESPACE = "published-baselines"
SMOKE_NAMESPACE = "published-baselines-smoke"
EOS_JOBS, DENSITY_JOBS = 54, 21
JOBS = EOS_JOBS + DENSITY_JOBS
INTEGRATED_PS = 140700.0
MAXIMUM_WORKERS = 16


def _load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text())


def load_protocol(path: Path = SCIENTIFIC_PATH) -> dict:
    protocol = _load_json(path)
    boundary = protocol.get("resource_boundary", {})
    if (protocol.get("kind") != "c35-published-baselines-protocol"
            or protocol.get("name") != CAMPAIGN_ID
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("counts_toward_coefficient_tier_b") is not False
            or protocol.get("counts_toward_symbolic_unlock") is not False
            or protocol.get("may_modify_signed_evaluations") is not False
            or protocol.get("extension_ps") != 0.0
            or protocol.get("adaptive_extension_authorized") is not False
            or protocol.get("replicas") != 3
            or boundary.get("jobs") != JOBS
            or boundary.get("maximum_integrated_ps") != INTEGRATED_PS
            or protocol.get("seed_manifest", {}).get("canonical_sha256")
            != content_hash(_load_json(SEEDS_PATH))):
        raise ValueError("invalid published-baselines scientific protocol")
    return protocol


def load_execution(path: Path = EXECUTION_PATH) -> dict:
    protocol = _load_json(path)
    if (protocol.get("kind") != "c35-published-baselines-execution-protocol"
            or protocol.get("name") != PUBLISHED_BASELINES_EXECUTION_PROTOCOL
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("scientific_protocol", {}).get("canonical_sha256")
            != content_hash(load_protocol())
            or protocol.get("maximum_concurrent_jobs") != MAXIMUM_WORKERS):
        raise ValueError("invalid published-baselines execution protocol")
    return protocol


def load_authorization(path: Path = AUTHORIZATION_PATH) -> dict:
    """The launch authorization; it is written only after the user's explicit go."""
    authorization = _load_json(path)
    granted = authorization.get("authorization", {})
    hashes = authorization.get("protocols", {})
    if (authorization.get("kind") != "c35-published-baselines-authorization"
            or granted.get("explicit_user_permission") is not True
            or granted.get("automatic_extensions") is not False
            or granted.get("maximum_concurrent_jobs") != MAXIMUM_WORKERS
            or hashes.get("scientific_canonical_sha256") != content_hash(load_protocol())
            or hashes.get("execution_canonical_sha256") != content_hash(load_execution())
            or hashes.get("seed_manifest_canonical_sha256") != content_hash(_load_json(SEEDS_PATH))):
        raise ValueError("invalid published-baselines authorization")
    return authorization


def model_profiles(protocol: Mapping[str, object] | None = None, *, root: Path = ROOT) -> dict[str, dict]:
    """Execution profiles of the benchmarked arms, verified against the frozen protocol."""
    protocol = dict(protocol or load_protocol())
    profiles = {}
    for model in protocol["models"]:
        if model["label"] == "886c4b43":
            profile = nominee_profile(load_k2_protocol(), root=root)
            if profile["sha256"] != model["execution_profile_sha256"]:
                raise RuntimeError("K2 profile does not match the published-baselines protocol")
        else:
            profile = _resolved_profile(_load_json(Path(root) / model["execution_profile_path"]))
            spec = profile["model"]
            if (spec["parameter_file"] != model["parameter_file"]
                    or spec["parameter_sha256"] != model["parameter_sha256"]
                    or sha256_file(Path(root) / spec["parameter_file"]) != model["parameter_sha256"]):
                raise RuntimeError(f"{model['label']} parameter file does not match the protocol")
            profile["candidate_id"] = model["candidate_id"]
        profiles[model["label"]] = profile
    return profiles


def _logical(protocol, model, block, group_id, assignment, replica, seed) -> dict:
    density = block == "density"
    identity = {"campaign": CAMPAIGN_ID, "model_label": model["label"], "group_id": group_id,
                "replica": replica, "scientific_protocol_sha256": content_hash(protocol)}
    production = float(protocol["density_production_ps" if density else "initial_production_ps"])
    return {
        "id": content_hash(identity), "candidate_id": model["candidate_id"],
        "model_label": model["label"], "protocol": protocol["name"], "group_id": group_id,
        "purpose": block, "ensemble": "npt" if density else "nvt",
        "sites": int(protocol["sites"]), "temperature_K": float(assignment["temperature_K"]),
        "density_g_cm3": None if density else float(assignment["density_g_cm3"]),
        "pressure_bar": float(assignment["pressure_bar"]) if density else None,
        "replica": replica, "covered_by_standard_reservation": False, "seed": int(seed),
        "equilibration_ps": float(protocol["equilibration_ps"]), "production_ps": production,
        "extension_ps": 0.0, "maximum_production_ps": production,
        "observables": ["density" if density else "pressure"],
    }


def logical_jobs(protocol: Mapping[str, object] | None = None) -> list[dict]:
    """EOS jobs first (longest), then NPT density jobs, all with fresh seeds."""
    protocol = dict(protocol or load_protocol())
    arms = _load_json(SEEDS_PATH)["arms"]
    eos, density = [], []
    for model in protocol["models"]:
        for block, output in (("eos", eos), ("density", density)):
            for assignment in arms[model["label"]][block]:
                temperature = float(assignment["temperature_K"])
                group_id = (f"eos-T{temperature:.2f}-rho{float(assignment['density_g_cm3']):.5f}"
                            if block == "eos" else f"density-T{temperature:.2f}")
                for replica, seed in enumerate(assignment["seeds"]):
                    output.append(_logical(protocol, model, block, group_id, assignment, replica, seed))
    jobs = eos + density
    used = ({seed for item in _load_json(TRACK1_SEEDS_PATH)["assignments"] for seed in item["seeds"]}
            | {seed for item in _load_json(K2_SEEDS_PATH)["assignments"] for seed in item["seeds"]}
            | {351001})
    seeds = [job["seed"] for job in jobs]
    if (len(eos) != EOS_JOBS or len(density) != DENSITY_JOBS
            or len({job["id"] for job in jobs}) != JOBS or len(set(seeds)) != JOBS
            or set(seeds) & used):
        raise ValueError("published-baselines matrix is not 54 EOS + 21 density jobs with fresh seeds")
    return jobs


def _runtime(logical, profile, scientific, execution, implementation, *, campaign_id, namespace) -> dict:
    job = _runtime_job(logical, profile, scientific, execution, implementation,
                       campaign_id=campaign_id, namespace=namespace)
    job.update({"purpose": logical["purpose"], "ensemble": logical["ensemble"],
                "target_pressure_bar": logical["pressure_bar"],
                "observables": list(logical["observables"])})
    return job


def benchmark_plan(*, root: Path = ROOT, profiles: Mapping[str, Mapping] | None = None) -> dict:
    scientific, execution = load_protocol(), load_execution()
    profiles = dict(profiles or model_profiles(scientific, root=root))
    implementation = published_baselines_implementation_manifest(root)
    jobs = [_runtime(job, profiles[job["model_label"]], scientific, execution, implementation,
                     campaign_id=CAMPAIGN_ID, namespace=NAMESPACE)
            for job in logical_jobs(scientific)]
    plan = {"schema_version": 1, "kind": "c35-published-baselines-execution-plan",
            "campaign_id": CAMPAIGN_ID, "campaign_namespace": NAMESPACE,
            "scientific_protocol_sha256": content_hash(scientific),
            "execution_protocol_sha256": content_hash(execution),
            "implementation": implementation, "maximum_concurrent_jobs": MAXIMUM_WORKERS,
            "integrated_ps": sum(job["equilibration_ps"] + job["production_ps"] for job in jobs),
            "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def smoke_plan(*, root: Path = ROOT, profiles: Mapping[str, Mapping] | None = None) -> dict:
    """Throwaway 20 ps check: replica 0 of every EOS state per SW model and of every density group."""
    scientific, execution = load_protocol(), load_execution()
    profiles = dict(profiles or model_profiles(scientific, root=root))
    implementation = published_baselines_implementation_manifest(root)
    runtime = []
    for logical in logical_jobs(scientific):
        if logical["replica"] != 0 or (logical["purpose"] == "density"
                                       and logical["temperature_K"] != 298.15):
            continue
        short = {**logical, "equilibration_ps": 5.0, "production_ps": 15.0, "maximum_production_ps": 15.0}
        runtime.append(_runtime(short, profiles[logical["model_label"]], scientific, execution,
                                implementation, campaign_id=SMOKE_CAMPAIGN_ID, namespace=SMOKE_NAMESPACE))
    plan = {"schema_version": 1, "kind": "c35-published-baselines-smoke-plan",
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
            or any(job.get("purpose") not in {"eos", "density"}
                   or job.get("protocol") != PUBLISHED_BASELINES_EXECUTION_PROTOCOL
                   or job.get("campaign_namespace") != namespace
                   or job.get("counts_toward_coefficient_tier_b") is not False
                   or job.get("counts_toward_symbolic_unlock") is not False
                   for job in plan["jobs"])):
        raise ValueError("invalid published-baselines plan")
    digest, reused = store.import_plan(dict(plan), path=f"<{plan['campaign_id']}>")
    return {"plan_sha256": digest, "reused": reused, "jobs": count,
            "integrated_ps": sum(float(job["equilibration_ps"]) + float(job["production_ps"])
                                 for job in plan["jobs"])}


class PublishedBaselinesSupervisor:
    """Run the registered matrix once with a continuously refilled core pool; never extends."""

    def __init__(self, store: Store, plan: Mapping[str, object], *, root: Path = ROOT,
                 maximum_workers: int = MAXIMUM_WORKERS,
                 job_executor: Callable[..., dict] = run_tier_b_job,
                 analyzer: Callable[..., dict] = analyze_tier_b_job,
                 core_provider: Callable[[], list[int]] = physical_cores,
                 monitor_path: Path | None = None):
        if (store.namespace != plan.get("campaign_namespace")
                or store.namespace not in {NAMESPACE, SMOKE_NAMESPACE}
                or not 1 <= maximum_workers <= MAXIMUM_WORKERS):
            raise ValueError("invalid published-baselines supervisor boundary")
        self.store, self.plan, self.root = store, dict(plan), Path(root)
        self.maximum_workers = int(maximum_workers)
        self.job_executor, self.analyzer = job_executor, analyzer
        self.core_provider, self.monitor_path = core_provider, monitor_path
        self.scientific = load_protocol()
        self._lock = threading.Lock()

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

    def _pass(self) -> int:
        """Execute every eligible run once, keeping up to maximum_workers cores busy."""
        eligible = [str(run["id"]) for run in self._runs()
                    if run["status"] in {"planned", "interrupted"} or self._resumable(run)]
        if not eligible:
            return 0
        cores = self.core_provider()
        workers = min(self.maximum_workers, len(eligible))
        if len(cores) < workers:
            raise RuntimeError("published-baselines supervisor lacks distinct physical cores")
        offset = 4 if len(cores) >= workers + 4 else 0
        free = queue.Queue()
        for core in cores[offset:offset + workers]:
            free.put(core)

        def execute(run_id: str) -> dict:
            core = free.get()
            try:
                return self.job_executor(self.store, run_id, self.root, core=core)
            finally:
                free.put(core)
                self._monitor()

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="baselines") as pool:
            for future in [pool.submit(execute, run_id) for run_id in eligible]:
                future.result()
        return len(eligible)

    def _analyze(self) -> int:
        count = 0
        for run in self._runs():
            if run["status"] == "complete" and not self._analyzed(str(run["id"])):
                self.analyzer(self.store, str(run["id"]), self.root, scientific_protocol=self.scientific)
                count += 1
        return count

    def run(self) -> dict:
        preparation = register_plan(self.store, self.plan)
        for cycle in range(1, 10):
            analyzed = self._analyze()
            runs = self._runs()
            failures = [str(run["id"]) for run in runs
                        if run["status"] == "failed" and not self._resumable(run)]
            if failures:
                raise RuntimeError(f"published-baselines jobs failed terminally: {failures}")
            if all(run["status"] == "complete" and self._analyzed(str(run["id"])) for run in runs):
                self._monitor()
                return {"status": "complete", "preparation": preparation, "cycles": cycle,
                        "jobs": len(runs),
                        "speeds_ps_per_s": {str(run["id"]): _speed(self.store, str(run["id"]))
                                            for run in runs},
                        "attempts": sum(len(self.store.attempts_for_run(str(run["id"])))
                                        for run in runs)}
            if not self._pass() and not analyzed:
                raise RuntimeError("published-baselines supervisor made no progress")
        raise RuntimeError("published-baselines supervisor exceeded its cycle limit")


def smoke_verdict(results: Sequence[Mapping[str, object]], expected_jobs: int) -> dict:
    """Every smoke job completed with a finite observable and a measured speed."""
    finite = [item for item in results
              if item.get("speed") is not None and math.isfinite(float(item["value"]))]
    by_model = {}
    for item in finite:
        by_model.setdefault(item["model_label"], []).append(float(item["speed"]))
    return {"passed": len(finite) == expected_jobs == len(results), "completed": len(finite),
            "median_speed_ps_per_s": {label: statistics.median(speeds)
                                      for label, speeds in sorted(by_model.items())}}


# Comparison -------------------------------------------------------------------------------------

def _latest_runs(store: Store, campaign_id: str, label: str) -> list[dict]:
    latest = {}
    for run in store.list_runs():
        if run.get("campaign_id") != campaign_id or run.get("model_label") != label:
            continue
        key = str(run["logical_job_id"])
        rank = (float(run["production_ps"]), int(run.get("extension_round", 0)), run["id"])
        if key not in latest or rank > latest[key][0]:
            latest[key] = (rank, run)
    return [run for _, run in latest.values()]


def eos_inputs(namespace: str, campaign_id: str, label: str, root: Path = ROOT) -> tuple[list, dict]:
    store = Store.for_namespace(Path(root) / ".waterpot", namespace)
    runs = [run for run in _latest_runs(store, campaign_id, label) if run["purpose"] == "eos"]
    if len(runs) != 27:
        raise RuntimeError(f"{label}: expected 27 EOS runs in {namespace}, found {len(runs)}")
    return ([run["logical_job"] for run in runs],
            {str(run["logical_job_id"]): _analysis_result(store, run) for run in runs})


def eos_summary(jobs: Sequence[Mapping], results: Mapping[str, Mapping],
                protocol: Mapping[str, object]) -> dict:
    """Frozen estimator plus the reporting additions from the pre-freeze checks."""
    assessment = model_assessment(jobs, results, protocol)
    multiplier = protocol["precision"]["confidence_multiplier"]
    states = _state_groups(jobs, results, "eos", "pressure", multiplier)
    central = next(state for state in states if state["temperature_K"] == 298.15
                   and abs(state["density_g_cm3"] - 0.99705) < 1e-9)
    values = [{"temperature_K": s["temperature_K"], "density_g_cm3": s["density_g_cm3"],
               "pressure_bar": s["estimate"]["mean"]} for s in states]
    quadratic = fit(values, "quadratic")
    properties = {name: {"mean": float(value["mean"]), "standard_error": float(value["standard_error"])}
                  for name, value in assessment["properties"].items()}
    return {"disposition": assessment["disposition"], "properties": properties,
            "central_pressure_direct": {"mean": float(central["estimate"]["mean"]),
                                        "standard_error": float(central["estimate"]["standard_error"])},
            "quadratic": {"pressure": quadratic.intercept_bar, "compressibility": quadratic.kappa_bar_inverse,
                          "expansion": quadratic.alpha_K_inverse},
            "states": [{"temperature_K": s["temperature_K"], "density_g_cm3": s["density_g_cm3"],
                        "pressure_bar": s["estimate"]["mean"],
                        "standard_error": s["estimate"]["standard_error"]} for s in states]}


def density_summary(store: Store, plan: Mapping[str, object], label: str,
                    protocol: Mapping[str, object]) -> dict:
    runs = [store.get_run(str(job["id"])) for job in plan["jobs"]
            if job["model_label"] == label and job["purpose"] == "density"]
    jobs = [run["logical_job"] for run in runs]
    results = {str(run["logical_job_id"]): _analysis_result(store, run) for run in runs}
    states = _state_groups(jobs, results, "density", "density",
                           protocol["precision"]["confidence_multiplier"])
    by_t = {float(s["temperature_K"]): {"mean": float(s["estimate"]["mean"]),
                                        "standard_error": float(s["estimate"]["standard_error"])}
            for s in states}
    output = {"curve": by_t, "ambient_density": by_t[298.15]}
    if {288.15, 308.15} <= set(by_t):
        rho = by_t[298.15]["mean"]
        output["npt_expansion"] = {
            "mean": -(by_t[308.15]["mean"] - by_t[288.15]["mean"]) / (20.0 * rho),
            "standard_error": math.hypot(by_t[308.15]["standard_error"],
                                         by_t[288.15]["standard_error"]) / (20.0 * rho)}
    return output


def _frame(module, path: Path, profile: Mapping[str, object], root: Path):
    """Potential energy (kJ/mol, total) and coordinates of one restart under the arm's own model."""
    model, units = profile["model"], profile["system"]["units"]
    lmp = module.lammps(cmdargs=["-screen", "none", "-log", "none"])
    try:
        commands = [f"units {units}", "atom_style atomic"]
        if model.get("plugin"):
            commands.append(f"plugin load {Path(root) / model['plugin']}")
        pair_coeff = " ".join(str(Path(root) / value) if value == model.get("parameter_file") else str(value)
                              for value in model.get("pair_coeff", ["*", "*", model["parameter_file"]]))
        commands += [f"read_restart {path}", f"pair_style {model['pair_style']}", f"pair_coeff {pair_coeff}",
                     "neighbor 1.0 bin", "thermo_style custom step pe", "run 0 post no"]
        lmp.commands_list(commands)
        lo, hi, xy, yz, xz, *_ = lmp.extract_box()
        if any((xy, yz, xz)) or lmp.get_natoms() != 512:
            raise ValueError("unexpected archive configuration")
        x = np.ctypeslib.as_array(lmp.gather_atoms("x", 1, 3), shape=(1536,)).reshape(512, 3).copy()
        energy = lammps_energy_to_kcal_mol(lmp.get_thermo("pe"), units) * 4.184
        return int(lmp.extract_global("ntimestep")), x, np.subtract(hi, lo), energy
    finally:
        lmp.close()


def _replica_structure(args) -> dict:
    from .coordination_response import VOLUMES
    from .tail_restoring import rdf_edges, rdf_histogram, rdf_rmse
    from .tier0 import _load_lammps
    records, profile, isolated, temperature, frames, root = args
    edges, target, mask = rdf_edges()
    module = _load_lammps(Path(root))
    by_step = {}
    for path, digest in records:
        if sha256_file(Path(path)) != digest:
            raise ValueError(f"checkpoint checksum mismatch for {path}")
        step, x, box, energy = _frame(module, Path(path), profile, Path(root))
        if step % 25000 or not 0 < step <= 25000 * frames:
            continue
        if not np.isclose(box.prod(), VOLUMES[1], rtol=1e-6):
            raise ValueError("central checkpoint has an unexpected volume")
        by_step.setdefault(step, (energy, rdf_histogram(x, box, edges)))
    if len(by_step) != frames:
        raise RuntimeError(f"expected {frames} production checkpoints, found {len(by_step)}")
    energies = np.array([by_step[step][0] for step in sorted(by_step)])
    histograms = np.array([by_step[step][1] for step in sorted(by_step)])
    uniform = np.full(frames, 1.0 / frames)
    return {"cohesion_kJ_mol": float(isolated - energies.mean() / 512 + GAS_CONSTANT_KJ_MOL_K * temperature),
            "rdf_rmse": float(rdf_rmse(histograms, uniform, edges, target, mask, VOLUMES[1])),
            "frames": frames}


def isolated_energy(profile: Mapping[str, object], root: Path = ROOT) -> float:
    if "isolated_site_energy_kJ_mol" in profile["model"]:
        return float(profile["model"]["isolated_site_energy_kJ_mol"])
    from .tier_a import _isolated_energy
    return _isolated_energy(_load_json(Path(root) / profile["model"]["model_file"]))


def central_structure(arms: Mapping[str, Mapping[str, object]], *, root: Path = ROOT,
                      temperature: float = 298.15, density: float = 0.99705, frames: int = 80) -> dict:
    """Cohesion and RDF RMSE from `run 0` on each arm's central-state production checkpoints."""
    jobs, keys = [], []
    for label, arm in arms.items():
        profile = arm["profile"]
        records = checkpoint_records(arm["namespace"], arm["campaign_id"], profile["candidate_id"],
                                     temperature, density, root)
        replicas = sorted({row[0] for row in records})
        if replicas != [0, 1, 2]:
            raise RuntimeError(f"{label}: central-state replicas are {replicas}")
        for replica in replicas:
            rows = [(path, digest) for rep, path, digest in records if rep == replica]
            jobs.append((rows, profile, isolated_energy(profile, root), temperature, frames, str(root)))
            keys.append((label, replica))
    with ProcessPoolExecutor(min(len(jobs), MAXIMUM_WORKERS)) as pool:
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


def frozen_density(label: str, protocol: Mapping[str, object], root: Path = ROOT) -> dict:
    """Track 1 frozen NPT ambient density (95% half-width converted back to an SE)."""
    spec = protocol["comparison_arms"][label]
    path = Path(root) / spec["source"]
    report = _load_json(path)
    if sha256_file(path) != spec["raw_sha256"] or report.get("report_sha256") != spec["report_sha256"]:
        raise RuntimeError(f"{label}: comparison source changed")
    value = report["mandatory_properties"]["ambient_density_g_cm3"][label]
    return {"mean": float(value["mean"]), "standard_error": float(value["half_width"]) / 1.96}


def gates(values: Mapping[str, Mapping[str, float]], protocol: Mapping[str, object]) -> dict[str, bool]:
    spec = protocol["mandatory_properties"]
    output = {}
    for name in ("pressure", "compressibility", "expansion", "pressure_temperature_slope",
                 "ambient_density", "cohesion"):
        target = float(spec[name]["target"])
        tolerance = (float(spec[name]["absolute_tolerance"]) if "absolute_tolerance" in spec[name]
                     else abs(target) * float(spec[name]["relative_tolerance"]))
        output[name] = abs(float(values[name]["mean"]) - target) <= tolerance
    output["rdf_rmse"] = float(values["rdf_rmse"]["mean"]) <= float(spec["rdf_rmse"]["maximum"])
    return output


def tradeoff_score(values: Mapping[str, Mapping[str, float]], protocol: Mapping[str, object]) -> float:
    """Track 1 descriptive score: mean absolute central error divided by each tolerance."""
    spec = protocol["mandatory_properties"]
    terms = []
    for name in ("pressure", "compressibility", "expansion", "pressure_temperature_slope",
                 "ambient_density", "cohesion"):
        target = float(spec[name]["target"])
        tolerance = (float(spec[name]["absolute_tolerance"]) if "absolute_tolerance" in spec[name]
                     else abs(target) * float(spec[name]["relative_tolerance"]))
        terms.append(abs(float(values[name]["mean"]) - target) / tolerance)
    terms.append(float(values["rdf_rmse"]["mean"]) / float(spec["rdf_rmse"]["maximum"]))
    return float(np.mean(terms))


def reproduction(arms: Mapping[str, Mapping[str, Mapping[str, float]]],
                 protocol: Mapping[str, object]) -> list[dict]:
    output = []
    for check in protocol["reproduction_checks"]:
        measured = float(arms[check["model"]][check["property"]]["mean"])
        published = float(check["published"])
        tolerance = (float(check["absolute_tolerance"]) if "absolute_tolerance" in check
                     else abs(published) * float(check["relative_tolerance"]))
        output.append({**check, "measured": measured, "deviation": measured - published,
                       "reproduced": abs(measured - published) <= tolerance})
    return output


def interpretation(arms: Mapping[str, Mapping[str, Mapping[str, float]]],
                   protocol: Mapping[str, object]) -> dict:
    """The pre-registered descriptive rule on the expansion-compressibility plane."""
    flags = {label: {key: gates(values, protocol)[key] for key in ("expansion", "compressibility")}
             for label, values in arms.items()}
    both = [label for label, flag in flags.items() if all(flag.values())]
    tradeoff = all(not (flag["expansion"] and flag["compressibility"]) for flag in flags.values())
    return {"gates": flags, "models_meeting_both": both,
            "fixed_potential_tradeoff": tradeoff and not both,
            "rule": protocol["interpretation_rule"]}
