"""Benchmark v2: rho(T)/TMD, 1000 bar density, diffusion and finite size for five single-site models."""
from __future__ import annotations

import json
import math
import statistics
import tempfile
from pathlib import Path
from typing import Callable, Mapping, Sequence

import numpy as np

from . import published_baselines as pb
from .commands import render_ensemble
from .k2_confirmation import _runtime_job, nominee_profile
from .k2_confirmation import load_protocol as load_k2_protocol
from .optimization import canonical_json, content_hash
from .runtime import LammpsBackend, physical_cores
from .source_identity import benchmark_v2_implementation_manifest
from .store import Store, sha256_file
from .tier_b_analysis import _thermo_rows, analyze_tier_b_job
from .tier_b_execution import BENCHMARK_V2_EXECUTION_PROTOCOL, run_tier_b_job
from .track1_confirmation import _legacy_candidate_profile, confirmation_profiles
from .track1_confirmation import load_confirmation_protocol as load_track1_protocol


ROOT = Path(__file__).resolve().parents[1]
SCIENTIFIC_PATH = ROOT / "protocols/c35-benchmark-v2.json"
EXECUTION_PATH = ROOT / "protocols/c35-benchmark-v2-execution-v1.json"
SEEDS_PATH = ROOT / "protocols/c35-benchmark-v2-seeds-v1.json"
AUTHORIZATION_PATH = ROOT / "protocols/c35-benchmark-v2-active-v1.json"
REPORT_PATH = ROOT / "reports/c35-benchmark-v2.json"
MONITOR_PATH = ROOT / "reports/c35-benchmark-v2-monitor.json"
SMOKE_REPORT_PATH = ROOT / "reports/c35-benchmark-v2-smoke.json"
CAMPAIGN_ID = "c35-benchmark-v2"
SMOKE_CAMPAIGN_ID = "c35-benchmark-v2-smoke"
NAMESPACE = "benchmark-v2"
SMOKE_NAMESPACE = "benchmark-v2-smoke"
JOBS = 237
INTEGRATED_PS = 467400.0
MAXIMUM_WORKERS = 16
MODELS = ("786c9e00", "886c4b43", "mlbop", "mW", "ML-mW")
MSD_FILE = "msd.dat"
MSD_HEADER = "# Time-averaged data for fix msdout"
CM2_S_PER_A2_PS = 1e-4
AVOGADRO = 6.02214076e23


def _load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text())


def load_protocol(path: Path = SCIENTIFIC_PATH) -> dict:
    protocol = _load_json(path)
    boundary = protocol.get("resource_boundary", {})
    if (protocol.get("kind") != "c35-benchmark-v2-protocol"
            or protocol.get("name") != CAMPAIGN_ID
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("counts_toward_coefficient_tier_b") is not False
            or protocol.get("counts_toward_symbolic_unlock") is not False
            or protocol.get("may_modify_signed_evaluations") is not False
            or protocol.get("extension_ps") != 0.0
            or protocol.get("adaptive_extension_authorized") is not False
            or protocol.get("replicas") != 3
            or [model["label"] for model in protocol.get("models", [])] != list(MODELS)
            or boundary.get("jobs") != JOBS
            or boundary.get("maximum_integrated_ps") != INTEGRATED_PS
            or protocol.get("seed_manifest", {}).get("canonical_sha256")
            != content_hash(_load_json(SEEDS_PATH))):
        raise ValueError("invalid benchmark-v2 scientific protocol")
    return protocol


def load_execution(path: Path = EXECUTION_PATH) -> dict:
    protocol = _load_json(path)
    if (protocol.get("kind") != "c35-benchmark-v2-execution-protocol"
            or protocol.get("name") != BENCHMARK_V2_EXECUTION_PROTOCOL
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("scientific_protocol", {}).get("canonical_sha256")
            != content_hash(load_protocol())
            or protocol.get("maximum_concurrent_jobs") != MAXIMUM_WORKERS
            or set(protocol.get("maximum_wall_seconds_by_sites", {})) != {"512", "4096"}):
        raise ValueError("invalid benchmark-v2 execution protocol")
    return protocol


def load_authorization(path: Path = AUTHORIZATION_PATH) -> dict:
    """The launch authorization; it is written only after the user's explicit go."""
    authorization = _load_json(path)
    granted = authorization.get("authorization", {})
    hashes = authorization.get("protocols", {})
    if (authorization.get("kind") != "c35-benchmark-v2-authorization"
            or granted.get("explicit_user_permission") is not True
            or granted.get("automatic_extensions") is not False
            or granted.get("maximum_concurrent_jobs") != MAXIMUM_WORKERS
            or hashes.get("scientific_canonical_sha256") != content_hash(load_protocol())
            or hashes.get("execution_canonical_sha256") != content_hash(load_execution())
            or hashes.get("seed_manifest_canonical_sha256") != content_hash(_load_json(SEEDS_PATH))):
        raise ValueError("invalid benchmark-v2 authorization")
    return authorization


def model_profiles(protocol: Mapping[str, object] | None = None, *, root: Path = ROOT) -> dict[str, dict]:
    """The execution profiles every earlier campaign used for these five models, re-verified."""
    protocol = dict(protocol or load_protocol())
    track1 = load_track1_protocol()
    parent = next(model for model in track1["models"] if model["label"] == "786c9e00")
    mlbop = dict(confirmation_profiles(track1, root=root)["mlbop"])
    mlbop["candidate_id"] = "mlbop"
    published = pb.model_profiles(root=root)
    profiles = {"786c9e00": _legacy_candidate_profile(parent, Path(root)),
                "886c4b43": nominee_profile(load_k2_protocol(), root=root),
                "mlbop": mlbop, "mW": published["mW"], "ML-mW": published["ML-mW"]}
    for model in protocol["models"]:
        expected = model.get("execution_profile_sha256")
        if expected and profiles[model["label"]]["sha256"] != expected:
            raise RuntimeError(f"{model['label']} profile does not match the benchmark-v2 protocol")
        if model.get("parameter_sha256") and (
                profiles[model["label"]]["model"]["parameter_sha256"] != model["parameter_sha256"]):
            raise RuntimeError(f"{model['label']} parameters do not match the benchmark-v2 protocol")
    return profiles


# Matrix -----------------------------------------------------------------------------------------

def _production_ps(protocol: Mapping[str, object], assignment: Mapping[str, object]) -> float:
    block = assignment["block"]
    spec = protocol["blocks"][block]
    if block == "rho_t" and float(assignment["temperature_K"]) in spec["supercooled_temperatures_K"]:
        return float(spec["supercooled_production_ps"])
    if block == "diffusion":
        return float(spec["production_ps"][str(assignment["sites"])])
    return float(spec["production_ps"])


def _group_id(assignment: Mapping[str, object]) -> str:
    group = f"{assignment['block']}-N{assignment['sites']}-T{float(assignment['temperature_K']):.2f}"
    if assignment["block"] == "high_pressure":
        group += f"-P{float(assignment['pressure_bar']):g}"
    return group


def _logical(protocol, label, candidate_id, assignment, replica, seed) -> dict:
    block = assignment["block"]
    spec = protocol["blocks"][block]
    diffusion = block == "diffusion"
    group_id = _group_id(assignment)
    identity = {"campaign": CAMPAIGN_ID, "model_label": label, "group_id": group_id,
                "replica": replica, "scientific_protocol_sha256": content_hash(protocol)}
    production = _production_ps(protocol, assignment)
    return {
        "id": content_hash(identity), "candidate_id": candidate_id, "model_label": label,
        "protocol": protocol["name"], "group_id": group_id, "block": block,
        "purpose": "diffusion" if diffusion else "density", "ensemble": spec["ensemble"],
        "sites": int(assignment["sites"]), "temperature_K": float(assignment["temperature_K"]),
        "density_g_cm3": float(spec["density_g_cm3"][label]) if diffusion else None,
        "pressure_bar": None if diffusion else float(assignment["pressure_bar"]),
        "replica": replica, "covered_by_standard_reservation": False, "seed": int(seed),
        "equilibration_ps": float(spec["equilibration_ps"]), "production_ps": production,
        "extension_ps": 0.0, "maximum_production_ps": production,
        "observables": ["pressure" if diffusion else "density"],
    }


def logical_jobs(protocol: Mapping[str, object] | None = None,
                 profiles: Mapping[str, Mapping] | None = None) -> list[dict]:
    """All 237 jobs with fresh seeds, the most expensive (site-weighted) first."""
    protocol = dict(protocol or load_protocol())
    arms = _load_json(SEEDS_PATH)["arms"]
    candidates = {"786c9e00": "24426b7adf8aac74c1873f014146c0021ebccebba2bbd40beb4b02f19124c8ac",
                  "886c4b43": "886c4b43eb31cc522eb48dfd15c793edd2fbfd49d0272d8d9dd776c6afd5b2f1",
                  "mlbop": "mlbop", "mW": "mw", "ML-mW": "mlmw"}
    if profiles is not None:
        candidates = {label: str(profiles[label].get("candidate_id", candidates[label])) for label in MODELS}
    jobs = [_logical(protocol, label, candidates[label], assignment, replica, seed)
            for label in MODELS for assignment in arms[label]
            for replica, seed in enumerate(assignment["seeds"])]
    jobs.sort(key=lambda job: -(job["equilibration_ps"] + job["production_ps"]) * job["sites"] / 512)
    earlier = set()
    for path in (pb.SEEDS_PATH, pb.TRACK1_SEEDS_PATH, pb.K2_SEEDS_PATH):
        manifest = _load_json(path)
        for item in manifest.get("assignments", []):
            earlier.update(item["seeds"])
        for arm in manifest.get("arms", {}).values():
            for block in arm.values():
                for item in block:
                    earlier.update(item["seeds"])
    seeds = [job["seed"] for job in jobs]
    if (len(jobs) != JOBS or len({job["id"] for job in jobs}) != JOBS
            or len(set(seeds)) != JOBS or set(seeds) & earlier
            or sum(job["equilibration_ps"] + job["production_ps"] for job in jobs) != INTEGRATED_PS):
        raise ValueError("benchmark-v2 matrix is not 237 jobs with fresh seeds and the frozen budget")
    return jobs


def _runtime(logical, profile, scientific, execution, implementation, *, campaign_id, namespace) -> dict:
    job = _runtime_job(logical, profile, scientific, execution, implementation,
                       campaign_id=campaign_id, namespace=namespace)
    sites = str(logical["sites"])
    job.update({"purpose": logical["purpose"], "block": logical["block"],
                "ensemble": logical["ensemble"], "target_pressure_bar": logical["pressure_bar"],
                "observables": list(logical["observables"]),
                "initial_configuration": {**job["initial_configuration"],
                                          "replication_factors": list(scientific["replication_factors"][sites])},
                "maximum_wall_seconds": int(execution["maximum_wall_seconds_by_sites"][sites])})
    if logical["purpose"] == "diffusion":
        job["equilibration_ensemble"] = scientific["blocks"]["diffusion"]["equilibration_ensemble"]
    return job


def _plan(kind, campaign_id, namespace, jobs, implementation, scientific, execution) -> dict:
    plan = {"schema_version": 1, "kind": kind, "campaign_id": campaign_id,
            "campaign_namespace": namespace,
            "scientific_protocol_sha256": content_hash(scientific),
            "execution_protocol_sha256": content_hash(execution),
            "implementation": implementation, "maximum_concurrent_jobs": MAXIMUM_WORKERS,
            "integrated_ps": sum(job["equilibration_ps"] + job["production_ps"] for job in jobs),
            "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def benchmark_plan(*, root: Path = ROOT, profiles: Mapping[str, Mapping] | None = None) -> dict:
    scientific, execution = load_protocol(), load_execution()
    profiles = dict(profiles or model_profiles(scientific, root=root))
    implementation = benchmark_v2_implementation_manifest(root)
    jobs = [_runtime(job, profiles[job["model_label"]], scientific, execution, implementation,
                     campaign_id=CAMPAIGN_ID, namespace=NAMESPACE)
            for job in logical_jobs(scientific, profiles)]
    return _plan("c35-benchmark-v2-execution-plan", CAMPAIGN_ID, NAMESPACE, jobs,
                 implementation, scientific, execution)


def smoke_plan(*, root: Path = ROOT, profiles: Mapping[str, Mapping] | None = None) -> dict:
    """Throwaway 20 ps check: replica 0 of one job per model and block type, both sizes."""
    scientific, execution = load_protocol(), load_execution()
    profiles = dict(profiles or model_profiles(scientific, root=root))
    implementation = benchmark_v2_implementation_manifest(root)
    chosen = {}
    for logical in logical_jobs(scientific, profiles):
        if logical["replica"] != 0:
            continue
        if logical["block"] == "rho_t" and logical["temperature_K"] != 298.15:
            continue
        if logical["block"] == "finite_size" and logical["temperature_K"] != 298.15:
            continue
        chosen.setdefault((logical["model_label"], logical["block"], logical["sites"]), logical)
    runtime = []
    for logical in chosen.values():
        short = {**logical, "equilibration_ps": 5.0, "production_ps": 15.0, "maximum_production_ps": 15.0}
        runtime.append(_runtime(short, profiles[logical["model_label"]], scientific, execution,
                                implementation, campaign_id=SMOKE_CAMPAIGN_ID, namespace=SMOKE_NAMESPACE))
    return _plan("c35-benchmark-v2-smoke-plan", SMOKE_CAMPAIGN_ID, SMOKE_NAMESPACE, runtime,
                 implementation, scientific, execution)


def register_plan(store: Store, plan: Mapping[str, object]) -> dict:
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    namespace = plan.get("campaign_namespace")
    count = JOBS if namespace == NAMESPACE else len(plan.get("jobs", []))
    if (store.namespace != namespace or namespace not in {NAMESPACE, SMOKE_NAMESPACE}
            or plan.get("plan_sha256") != expected
            or len(plan.get("jobs", [])) != count
            or any(job.get("purpose") not in {"density", "diffusion"}
                   or job.get("protocol") != BENCHMARK_V2_EXECUTION_PROTOCOL
                   or job.get("campaign_namespace") != namespace
                   or job.get("counts_toward_coefficient_tier_b") is not False
                   or job.get("counts_toward_symbolic_unlock") is not False
                   for job in plan["jobs"])):
        raise ValueError("invalid benchmark-v2 plan")
    digest, reused = store.import_plan(dict(plan), path=f"<{plan['campaign_id']}>")
    return {"plan_sha256": digest, "reused": reused, "jobs": count,
            "integrated_ps": sum(float(job["equilibration_ps"]) + float(job["production_ps"])
                                 for job in plan["jobs"])}


# Execution --------------------------------------------------------------------------------------

class BenchmarkV2Backend(LammpsBackend):
    """The shared backend, plus NVT equilibration and an MSD record for NVE diffusion jobs."""

    def run(self, job: dict, *, checkpoint: Path | None = None) -> dict:
        self._diffusion_job = job if job.get("purpose") == "diffusion" else None
        if self._diffusion_job is not None and checkpoint is not None:
            raise RuntimeError("diffusion jobs do not resume: the MSD origin would be lost")
        return super().run(job, checkpoint=checkpoint)

    def commands(self, commands: list[str]) -> None:
        job = getattr(self, "_diffusion_job", None)
        if job is not None:
            commands = diffusion_commands(job, commands, self.work / MSD_FILE)
        super().commands(commands)


def diffusion_commands(job: Mapping[str, object], commands: Sequence[str], msd_path: Path) -> list[str]:
    """Swap the NVE equilibration for NVT and start the MSD at the first NVE production step."""
    interval = int(job["thermo_interval_steps"])
    output = []
    for command in commands:
        if command == "fix equilibration all nve":
            output += render_ensemble({**job, "ensemble": job["equilibration_ensemble"]},
                                      fix_id="equilibration")
        elif command == "fix integrator all nve":
            output += [command, "compute msd all msd com yes",
                       f"fix msdout all ave/time {interval} 1 {interval} c_msd[4] file {msd_path}"]
        else:
            output.append(command)
    return output


def _analysis_record(store: Store, run_id: str) -> dict:
    matches = []
    for artifact in store.artifacts_for_run(run_id, "tier-b-analysis"):
        path = Path(artifact["path"])
        if not path.is_file() or sha256_file(path) != artifact["sha256"]:
            raise RuntimeError("benchmark-v2 analysis artifact is missing or corrupt")
        value = json.loads(path.read_text())
        if value.get("run_id") == run_id:
            matches.append(value)
    if len(matches) != 1:
        raise RuntimeError(f"run {run_id} does not have exactly one analysis record")
    return matches[0]


def _msd_rows(store: Store, run_id: str) -> tuple[np.ndarray, np.ndarray, str]:
    for artifact in store.artifacts_for_run(run_id, "raw-evidence"):
        path = Path(artifact["path"])
        with path.open() as stream:
            if not stream.readline().startswith(MSD_HEADER):
                continue
            rows = [line.split() for line in stream if line.strip() and not line.startswith("#")]
        data = np.array([[float(step), float(value)] for step, value in rows])
        return data[:, 0], data[:, 1], artifact["sha256"]
    raise RuntimeError(f"run {run_id} has no MSD record")


def msd_diffusion(steps: np.ndarray, msd_A2: np.ndarray, *, timestep_fs: float,
                  window_ps: tuple[float, float]) -> float:
    """D in cm^2/s from a least-squares line to MSD(t) inside the window."""
    time_ps = np.asarray(steps, dtype=float) * timestep_fs / 1000.0
    mask = (time_ps >= window_ps[0]) & (time_ps <= window_ps[1])
    if mask.sum() < 3:
        raise ValueError("MSD window holds fewer than three samples")
    slope = np.polyfit(time_ps[mask], np.asarray(msd_A2)[mask], 1)[0]
    return float(slope / 6.0 * CM2_S_PER_A2_PS)


def fit_window(production_ps: float) -> tuple[float, float]:
    """The frozen 20-200 ps window; throwaway smoke jobs use their last two thirds."""
    return (20.0, 200.0) if production_ps >= 200.0 else (production_ps / 3.0, production_ps)


def analyze_diffusion_job(store: Store, run_id: str, root: Path, *,
                          scientific_protocol: Mapping[str, object]) -> dict:
    job = store.get_run(run_id)
    if job.get("purpose") != "diffusion" or job.get("status") != "complete":
        raise ValueError("diffusion analysis requires a complete diffusion job")
    implementation = benchmark_v2_implementation_manifest(Path(root))
    if (job.get("implementation_sha256") != implementation["sha256"]
            or job.get("scientific_protocol_sha256") != content_hash(scientific_protocol)):
        raise RuntimeError("benchmark-v2 implementation or protocol changed after planning")
    rows, thermo_hashes = _thermo_rows(store, run_id, job)
    steps, msd, msd_hash = _msd_rows(store, run_id)
    window = fit_window(float(job["production_ps"]))
    temperatures = [float(row["temperature_K"]) for row in rows]
    volume = float(np.mean([float(row["volume_A3"]) for row in rows]))
    record = {"schema_version": 1, "kind": "c35-benchmark-v2-diffusion-analysis", "run_id": run_id,
              "scientific_protocol_sha256": content_hash(scientific_protocol),
              "implementation_sha256": implementation["sha256"], "group_id": job["group_id"],
              "purpose": "diffusion", "replica": job["replica"], "sites": job["sites"],
              "production_ps": float(job["production_ps"]),
              "integrated_ps": float(job["equilibration_ps"]) + float(job["production_ps"]),
              "fit_window_ps": list(window),
              "observables": {
                  "diffusion_cm2_s": msd_diffusion(steps, msd, timestep_fs=float(job["timestep_fs"]),
                                                   window_ps=window),
                  "temperature_K": float(np.mean(temperatures)),
                  "box_length_A": volume ** (1.0 / 3.0)},
              "input_artifact_sha256": sorted(thermo_hashes + [msd_hash])}
    record["analysis_sha256"] = content_hash(record)
    with tempfile.TemporaryDirectory(prefix="benchmark-v2-analysis-", dir=store.root) as temporary:
        path = Path(temporary) / "analysis.json"
        path.write_bytes(canonical_json(record) + b"\n")
        artifact = store.add_artifact(path)
    store.attach_artifact(run_id, artifact["sha256"], "tier-b-analysis")
    return {"analysis": record, "artifact": artifact}


def analyze_job(store: Store, run_id: str, root: Path, *, scientific_protocol: Mapping[str, object]) -> dict:
    if store.get_run(run_id).get("purpose") == "diffusion":
        return analyze_diffusion_job(store, run_id, root, scientific_protocol=scientific_protocol)
    return analyze_tier_b_job(store, run_id, root, scientific_protocol=scientific_protocol)


class BenchmarkV2Supervisor(pb.PublishedBaselinesSupervisor):
    """The published-baselines core-pool scheduler with this campaign's boundary; never extends."""

    def __init__(self, store: Store, plan: Mapping[str, object], *, root: Path = ROOT,
                 maximum_workers: int = MAXIMUM_WORKERS,
                 job_executor: Callable[..., dict] = run_tier_b_job,
                 analyzer: Callable[..., dict] = analyze_job,
                 core_provider: Callable[[], list[int]] = physical_cores,
                 monitor_path: Path | None = None):
        if (store.namespace != plan.get("campaign_namespace")
                or store.namespace not in {NAMESPACE, SMOKE_NAMESPACE}
                or not 1 <= maximum_workers <= MAXIMUM_WORKERS):
            raise ValueError("invalid benchmark-v2 supervisor boundary")
        self.store, self.plan, self.root = store, dict(plan), Path(root)
        self.maximum_workers = int(maximum_workers)
        self.job_executor, self.analyzer = job_executor, analyzer
        self.core_provider, self.monitor_path = core_provider, monitor_path
        self.scientific = load_protocol()
        import threading
        self._lock = threading.Lock()

    def run(self) -> dict:
        preparation = register_plan(self.store, self.plan)
        for cycle in range(1, 10):
            analyzed = self._analyze()
            runs = self._runs()
            failures = [str(run["id"]) for run in runs
                        if run["status"] == "failed" and not self._resumable(run)]
            if failures:
                raise RuntimeError(f"benchmark-v2 jobs failed terminally: {failures}")
            if all(run["status"] == "complete" and self._analyzed(str(run["id"])) for run in runs):
                self._monitor()
                return {"status": "complete", "preparation": preparation, "cycles": cycle,
                        "jobs": len(runs),
                        "speeds_ps_per_s": {str(run["id"]): pb._speed(self.store, str(run["id"]))
                                            for run in runs}}
            if not self._pass() and not analyzed:
                raise RuntimeError("benchmark-v2 supervisor made no progress")
        raise RuntimeError("benchmark-v2 supervisor exceeded its cycle limit")


# Analysis ---------------------------------------------------------------------------------------

def crystallization_flag(densities: Sequence[float], energies_kJ_per_site: Sequence[float]) -> bool:
    """Pre-registered guard: a density shift > 0.01 g/cm3 or a PE drop > 1 kJ/mol between halves."""
    half = len(densities) // 2
    density_shift = abs(float(np.mean(densities[half:])) - float(np.mean(densities[:half])))
    energy_drop = float(np.mean(energies_kJ_per_site[:half])) - float(np.mean(energies_kJ_per_site[half:]))
    return density_shift > 0.01 or energy_drop > 1.0


def _replica_density(store: Store, run: Mapping[str, object]) -> dict:
    rows, _ = _thermo_rows(store, str(run["id"]), run)
    sites, mass = int(run["sites"]), float(run["mass_g_mol"])
    densities = [sites * mass / AVOGADRO / (float(row["volume_A3"]) * 1e-24) for row in rows]
    energies = [float(row["potential_energy_kcal_mol"]) * 4.184 / sites for row in rows]
    value = _analysis_record(store, str(run["id"]))["observables"]["density"]
    return {"replica": run["replica"], "density": float(value["mean"]),
            "flagged": crystallization_flag(densities, energies)}


def _state(replicas: Sequence[Mapping[str, object]]) -> dict:
    kept = [item["density"] for item in replicas if not item["flagged"]]
    output = {"replicas": list(replicas), "kept": len(kept)}
    if len(kept) >= 2:
        output.update({"mean": float(np.mean(kept)),
                       "standard_error": float(np.std(kept, ddof=1) / math.sqrt(len(kept)))})
    return output


def tmd_fit(temperatures: Sequence[float], means: Sequence[float], errors: Sequence[float], *,
            draws: int = 10000, seed: int = 35899999, lower: float = 253.15, upper: float = 333.15) -> dict:
    """Weighted quartic rho(T); TMD, rho_max and alpha(T) with parametric-bootstrap percentiles."""
    t = np.asarray(temperatures, dtype=float)
    y = np.asarray(means, dtype=float)
    e = np.asarray(errors, dtype=float)
    grid = np.linspace(lower, upper, 8001)
    centre = 298.15

    def solve(values):
        coefficients = np.polyfit(t - centre, values, 4, w=1.0 / e)
        curve = np.polyval(coefficients, grid - centre)
        index = int(np.argmax(curve))
        derivative = np.polyder(coefficients)
        alpha = {f"{x:.2f}": float(-np.polyval(derivative, x - centre) / np.polyval(coefficients, x - centre))
                 for x in (273.15, 298.15, 323.15)}
        finite = {f"{x:.2f}": float(np.polyval(coefficients, x - centre)) for x in (288.15, 298.15, 308.15)}
        return grid[index], curve[index], alpha, finite

    rng = np.random.default_rng(seed)
    point = solve(y)
    samples = [solve(rng.normal(y, e)) for _ in range(draws)]
    tmd = np.array([s[0] for s in samples])
    rho = np.array([s[1] for s in samples])

    def summary(values, centre_value):
        low, mid, high = np.percentile(values, [2.5, 50, 97.5])
        return {"point": float(centre_value), "median": float(mid), "lower_95": float(low),
                "upper_95": float(high), "standard_error": float(np.std(values, ddof=1))}

    alpha = {key: summary([s[2][key] for s in samples], point[2][key]) for key in point[2]}
    npt = [-(s[3]["308.15"] - s[3]["288.15"]) / (20.0 * s[3]["298.15"]) for s in samples]
    npt_point = -(point[3]["308.15"] - point[3]["288.15"]) / (20.0 * point[3]["298.15"])
    return {"tmd_K": summary(tmd, point[0]), "rho_max_g_cm3": summary(rho, point[1]),
            "tmd_below_range": bool(point[0] <= lower + 0.5),
            "alpha_K_inverse": alpha, "alpha_npt_288_308": summary(npt, npt_point),
            "fitted_density": point[3]}


def held_out_rmse(curve: Mapping[float, Mapping[str, float]], references: Mapping[str, float]) -> dict:
    deviations = {key: curve[float(key)]["mean"] - float(value) for key, value in references.items()
                  if float(key) in curve and "mean" in curve[float(key)]}
    return {"rmse_g_cm3": float(math.sqrt(np.mean([d * d for d in deviations.values()]))),
            "deviation_g_cm3": deviations, "points": len(deviations)}


def extrapolate_diffusion(small: Mapping[str, float], large: Mapping[str, float]) -> dict:
    """D(L) = D_inf - c/L through the 512- and 4096-site means; SE in quadrature."""
    l1, l2 = small["box_length_A"], large["box_length_A"]
    weight1, weight2 = -l1 / (l2 - l1), l2 / (l2 - l1)
    mean = weight1 * small["mean"] + weight2 * large["mean"]
    error = math.hypot(weight1 * small["standard_error"], weight2 * large["standard_error"])
    return {"mean": float(mean), "standard_error": float(error)}


def reproduction(values: Mapping[str, Mapping[str, float]], protocol: Mapping[str, object]) -> list[dict]:
    output = []
    for check in protocol["reproduction_checks"]:
        measured = float(values[check["model"]][check["property"]])
        published = float(check["published"])
        tolerance = (float(check["absolute_tolerance"]) if "absolute_tolerance" in check
                     else abs(published) * float(check["relative_tolerance"]))
        output.append({**check, "measured": measured, "deviation": measured - published,
                       "reproduced": abs(measured - published) <= tolerance})
    return output


def _group_runs(store: Store, plan: Mapping[str, object], label: str) -> dict[str, list[dict]]:
    groups = {}
    for job in plan["jobs"]:
        if job["model_label"] == label:
            groups.setdefault(job["group_id"], []).append(store.get_run(str(job["id"])))
    return groups


def model_summary(store: Store, plan: Mapping[str, object], label: str,
                  protocol: Mapping[str, object]) -> dict:
    groups = _group_runs(store, plan, label)
    references = protocol["references"]
    curve, sizes, diffusion = {}, {}, {}
    for group_id, runs in groups.items():
        block, temperature = runs[0]["block"], float(runs[0]["temperature_K"])
        if block in {"rho_t", "finite_size", "high_pressure"}:
            state = _state([_replica_density(store, run) for run in runs])
            if block == "rho_t":
                curve[temperature] = state
            elif block == "finite_size":
                sizes[temperature] = state
            else:
                high_pressure = state
        else:
            values = [_analysis_record(store, str(run["id"]))["observables"] for run in runs]
            d = [value["diffusion_cm2_s"] for value in values]
            diffusion[int(runs[0]["sites"])] = {
                "mean": float(np.mean(d)), "standard_error": float(np.std(d, ddof=1) / math.sqrt(len(d))),
                "temperature_K": float(np.mean([value["temperature_K"] for value in values])),
                "box_length_A": float(np.mean([value["box_length_A"] for value in values])),
                "replicas": d}
    usable = sorted(t for t, state in curve.items() if "mean" in state)
    fit = tmd_fit(usable, [curve[t]["mean"] for t in usable], [curve[t]["standard_error"] for t in usable])
    output = {"rho_t": {f"{t:.2f}": curve[t] for t in sorted(curve)}, "fit": fit,
              "held_out": held_out_rmse(curve, references["density_1bar_g_cm3"]),
              "high_pressure": high_pressure, "diffusion": {str(k): v for k, v in sorted(diffusion.items())},
              "finite_size": {}}
    ambient = curve[298.15]
    if "mean" in high_pressure and "mean" in ambient:
        output["high_pressure"]["secant_compressibility_bar_inverse"] = float(
            math.log(high_pressure["mean"] / ambient["mean"]) / 999.0)
    if {512, 4096} <= set(diffusion):
        output["diffusion"]["inf"] = extrapolate_diffusion(diffusion[512], diffusion[4096])
    for temperature, state in sorted(sizes.items()):
        if "mean" not in state:
            continue
        small = fit["fitted_density"][f"{temperature:.2f}"] if temperature != 298.15 else ambient["mean"]
        small_error = ambient["standard_error"] if temperature == 298.15 else None
        entry = {"rho_4096": state["mean"], "rho_4096_se": state["standard_error"], "rho_512": small,
                 "difference": state["mean"] - small}
        if small_error is not None:
            entry["difference_se"] = math.hypot(state["standard_error"], small_error)
            entry["flagged"] = abs(entry["difference"]) > 2 * entry["difference_se"]
        output["finite_size"][f"{temperature:.2f}"] = entry
    if {288.15, 298.15, 308.15} <= set(t for t, s in sizes.items() if "mean" in s):
        large = -(sizes[308.15]["mean"] - sizes[288.15]["mean"]) / (20.0 * sizes[298.15]["mean"])
        large_se = math.hypot(sizes[308.15]["standard_error"], sizes[288.15]["standard_error"]) / (
            20.0 * sizes[298.15]["mean"])
        small = fit["alpha_npt_288_308"]
        difference_se = math.hypot(large_se, small["standard_error"])
        output["finite_size"]["alpha_npt"] = {
            "alpha_4096": large, "alpha_4096_se": large_se, "alpha_512": small["point"],
            "alpha_512_se": small["standard_error"], "difference": large - small["point"],
            "difference_se": difference_se,
            "flagged": abs(large - small["point"]) > 2 * difference_se}
    return output


def reproduction_values(summaries: Mapping[str, Mapping[str, object]]) -> dict:
    values = {}
    for label, summary in summaries.items():
        entry = {"tmd_K": summary["fit"]["tmd_K"]["point"],
                 "rho_max_g_cm3": summary["fit"]["rho_max_g_cm3"]["point"]}
        if "inf" in summary["diffusion"]:
            entry["diffusion_inf_cm2_s"] = summary["diffusion"]["inf"]["mean"]
        values[label] = entry
    return values


def smoke_verdict(results: Sequence[Mapping[str, object]], expected_jobs: int) -> dict:
    """Every smoke job finished with a finite observable and a measured speed."""
    finite = [item for item in results
              if item.get("speed") is not None and math.isfinite(float(item["value"]))]
    by_key = {}
    for item in finite:
        by_key.setdefault(f"{item['model_label']}/N{item['sites']}", []).append(float(item["speed"]))
    return {"passed": len(finite) == expected_jobs == len(results), "completed": len(finite),
            "median_speed_ps_per_s": {key: statistics.median(speeds) for key, speeds in sorted(by_key.items())}}
