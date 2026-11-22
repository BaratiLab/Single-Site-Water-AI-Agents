"""Restartable execution planning for c35 Tier B replica jobs."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import multiprocessing as mp
import os
import resource
import shutil
import traceback
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .environment import doctor
from .optimization import canonical_json, content_hash
from .runtime import LammpsBackend, estimated_artifact_bytes, verify_job_inputs
from .source_identity import (benchmark_v2_implementation_manifest,
                              mlbop_active_implementation_manifest,
                              mlbop_automatic_adaptive_implementation_manifest,
                              mlbop_extension_implementation_manifest,
                              mlbop_extension_round2_implementation_manifest,
                              k2_confirmation_implementation_manifest,
                              published_baselines_implementation_manifest,
                              track1_confirmation_implementation_manifest,
                              tier_b_implementation_manifest)
from .store import Store, sha256_file
from .tier_b import load_tier_b_protocol, tier_b_jobs


ROOT = Path(__file__).resolve().parents[1]
EXECUTION_PROTOCOL_PATH = ROOT / "protocols/c35-tier-b-execution-v2.json"
SUPPORTED_EXECUTION_PROTOCOLS = {
    "c35-tier-b-execution-v1",
    "c35-tier-b-execution-v2",
    "c35-mlbop-execution-v3",
    "c35-mlbop-execution-v4",
    "c35-mlbop-execution-v5",
    "c35-mlbop-execution-v6",
    "c35-track1-confirmation-execution-v1",
    "c35-k2-confirmation-execution-v1",
    "c35-published-baselines-execution-v1",
    "c35-benchmark-v2-execution-v1",
}
MLBOP_ACTIVE_EXECUTION_PROTOCOL = "c35-mlbop-execution-v3"
MLBOP_EXTENSION_EXECUTION_PROTOCOL = "c35-mlbop-execution-v4"
MLBOP_EXTENSION_ROUND2_EXECUTION_PROTOCOL = "c35-mlbop-execution-v5"
MLBOP_AUTOMATIC_ADAPTIVE_EXECUTION_PROTOCOL = "c35-mlbop-execution-v6"
TRACK1_CONFIRMATION_EXECUTION_PROTOCOL = "c35-track1-confirmation-execution-v1"
K2_CONFIRMATION_EXECUTION_PROTOCOL = "c35-k2-confirmation-execution-v1"
K2_CONFIRMATION_NAMESPACES = {"k2-confirmation", "k2-confirmation-smoke"}
PUBLISHED_BASELINES_EXECUTION_PROTOCOL = "c35-published-baselines-execution-v1"
PUBLISHED_BASELINES_NAMESPACES = {"published-baselines", "published-baselines-smoke"}
BENCHMARK_V2_EXECUTION_PROTOCOL = "c35-benchmark-v2-execution-v1"
BENCHMARK_V2_NAMESPACES = {"benchmark-v2", "benchmark-v2-smoke"}


def implementation_for_job(job: Mapping[str, object], root: Path) -> dict:
    """Resolve the immutable implementation identity for a registered job."""
    protocol = job.get("protocol")
    if protocol == MLBOP_ACTIVE_EXECUTION_PROTOCOL:
        if job.get("campaign_namespace") != "benchmark":
            raise ValueError("active ML-BOP job escaped the benchmark namespace")
        return mlbop_active_implementation_manifest(ROOT)
    if protocol == MLBOP_EXTENSION_EXECUTION_PROTOCOL:
        if job.get("campaign_namespace") != "benchmark" or job.get("extension_round") != 1:
            raise ValueError("ML-BOP extension job escaped its authorized boundary")
        return mlbop_extension_implementation_manifest(ROOT)
    if protocol == MLBOP_EXTENSION_ROUND2_EXECUTION_PROTOCOL:
        if (job.get("campaign_namespace") != "benchmark" or job.get("extension_round") != 2
                or job.get("purpose") == "structure"):
            raise ValueError("ML-BOP round-2 job escaped its authorized boundary")
        return mlbop_extension_round2_implementation_manifest(ROOT)
    if protocol == MLBOP_AUTOMATIC_ADAPTIVE_EXECUTION_PROTOCOL:
        if (job.get("campaign_namespace") != "benchmark"
                or not 3 <= int(job.get("extension_round", -1)) <= 9
                or job.get("purpose") not in {"eos", "density"}
                or float(job.get("production_ps", 0)) > 2000.0):
            raise ValueError("automatic ML-BOP job escaped its authorized boundary")
        return mlbop_automatic_adaptive_implementation_manifest(ROOT)
    if protocol == TRACK1_CONFIRMATION_EXECUTION_PROTOCOL:
        if (job.get("campaign_namespace") != "track1-confirmation"
                or job.get("purpose") != "eos"
                or job.get("counts_toward_coefficient_tier_b") is not False
                or job.get("counts_toward_symbolic_unlock") is not False
                or float(job.get("production_ps", 0)) > 2000.0):
            raise ValueError("Track 1 job escaped its authorized boundary")
        return track1_confirmation_implementation_manifest(ROOT)
    if protocol == K2_CONFIRMATION_EXECUTION_PROTOCOL:
        smoke = job.get("campaign_namespace") == "k2-confirmation-smoke"
        if (job.get("campaign_namespace") not in K2_CONFIRMATION_NAMESPACES
                or job.get("purpose") != "eos"
                or job.get("counts_toward_coefficient_tier_b") is not False
                or job.get("counts_toward_symbolic_unlock") is not False
                or float(job.get("production_ps", 0)) > (15.0 if smoke else 2000.0)):
            raise ValueError("K2 confirmation job escaped its authorized boundary")
        return k2_confirmation_implementation_manifest(ROOT)
    if protocol == PUBLISHED_BASELINES_EXECUTION_PROTOCOL:
        smoke = job.get("campaign_namespace") == "published-baselines-smoke"
        if (job.get("campaign_namespace") not in PUBLISHED_BASELINES_NAMESPACES
                or job.get("purpose") not in {"eos", "density"}
                or job.get("counts_toward_coefficient_tier_b") is not False
                or job.get("counts_toward_symbolic_unlock") is not False
                or float(job.get("production_ps", 0)) > (15.0 if smoke else 2000.0)):
            raise ValueError("published-baselines job escaped its authorized boundary")
        return published_baselines_implementation_manifest(ROOT)
    if protocol == BENCHMARK_V2_EXECUTION_PROTOCOL:
        smoke = job.get("campaign_namespace") == "benchmark-v2-smoke"
        if (job.get("campaign_namespace") not in BENCHMARK_V2_NAMESPACES
                or job.get("purpose") not in {"density", "diffusion"}
                or job.get("counts_toward_coefficient_tier_b") is not False
                or job.get("counts_toward_symbolic_unlock") is not False
                or float(job.get("production_ps", 0)) > (15.0 if smoke else 4000.0)):
            raise ValueError("benchmark-v2 job escaped its authorized boundary")
        return benchmark_v2_implementation_manifest(ROOT)
    implementation_root = ROOT if protocol == "c35-tier-b-execution-v2" else Path(root)
    return tier_b_implementation_manifest(implementation_root)


def _resolved_profile(profile: Mapping[str, object]) -> dict:
    """Return a profile whose identity is derived from its canonical content."""
    resolved = copy.deepcopy(dict(profile))
    claimed = resolved.pop("sha256", None)
    digest = content_hash(resolved)
    if claimed is not None and claimed != digest:
        raise ValueError("execution profile hash mismatch")
    resolved["sha256"] = digest
    return resolved


def load_tier_b_execution_protocol(path: Path = EXECUTION_PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    if (protocol.get("kind") != "c35-tier-b-execution-protocol"
            or protocol.get("name") not in SUPPORTED_EXECUTION_PROTOCOLS):
        raise ValueError("unsupported Tier B execution protocol")
    expected_workers = 8 if protocol["name"] == "c35-tier-b-execution-v2" else 4
    workers = protocol.setdefault("maximum_concurrent_jobs", expected_workers)
    if workers != expected_workers:
        raise ValueError("invalid Tier B execution concurrency")
    required = {"mass_g_mol", "timestep_fs", "thermostat_damping_fs",
                "barostat_damping_fs", "thermo_interval_steps",
                "structure_interval_steps", "checkpoint_interval_steps",
                "maximum_wall_seconds", "estimated_artifact_bytes_per_job",
                "coordinate_source_sha256", "limits"}
    if required - protocol.keys():
        raise ValueError("incomplete Tier B execution protocol")
    positive = required - {"limits", "coordinate_source_sha256"}
    if any(not isinstance(protocol[name], (int, float)) or protocol[name] <= 0 for name in positive):
        raise ValueError("Tier B execution settings must be positive")
    if int(protocol["checkpoint_interval_steps"]) % int(protocol["thermo_interval_steps"]):
        raise ValueError("Tier B checkpoint interval must align with sampling")
    coordinate_hash = protocol["coordinate_source_sha256"]
    if (not isinstance(coordinate_hash, str) or len(coordinate_hash) != 64
            or any(character not in "0123456789abcdef" for character in coordinate_hash)):
        raise ValueError("invalid Tier B coordinate-source hash")
    limits = protocol["limits"]
    if (set(limits) != {"temperature_minimum_K", "temperature_maximum_K",
                        "maximum_dangerous_neighbor_builds"}
            or limits["temperature_minimum_K"] >= limits["temperature_maximum_K"]
            or limits["maximum_dangerous_neighbor_builds"] != 0):
        raise ValueError("invalid Tier B execution safety limits")
    return protocol


def _runtime_job(logical: Mapping[str, object], profile: Mapping[str, object],
                 scientific: Mapping[str, object], execution: Mapping[str, object],
                 evaluation_id: str) -> dict:
    logical_id = str(logical["id"])
    identity = {
        "logical_job_id": logical_id,
        "evaluation_id": evaluation_id,
        "scientific_protocol_sha256": content_hash(scientific),
        "execution_protocol_sha256": content_hash(execution),
        "execution_profile_sha256": str(profile["sha256"]),
    }
    run_id = content_hash(identity)
    purpose = str(logical["purpose"])
    job = {
        "id": run_id,
        "logical_job_id": logical_id,
        "evaluation_id": evaluation_id,
        "candidate_id": logical["candidate_id"],
        "group_id": logical["group_id"],
        "purpose": purpose,
        "protocol": execution["name"],
        "maximum_concurrent_jobs": int(execution["maximum_concurrent_jobs"]),
        "scientific_protocol": scientific["name"],
        "scientific_protocol_sha256": content_hash(scientific),
        "execution_profile": copy.deepcopy(dict(profile)),
        "model": profile["model"]["name"],
        "ensemble": logical["ensemble"],
        "sites": logical["sites"],
        "temperature_K": logical["temperature_K"],
        "density_g_cm3": logical["density_g_cm3"],
        "target_pressure_bar": logical["pressure_bar"],
        "replica": logical["replica"],
        "seed": logical["seed"],
        "equilibration_ps": logical["equilibration_ps"],
        "production_ps": logical["production_ps"],
        "maximum_production_ps": logical["maximum_production_ps"],
        "extension_ps": logical["extension_ps"],
        "observables": list(logical["observables"]),
        "initial_configuration": {
            "source": scientific["initial_configuration"],
            "replication_factors": [1, 1, 1],
            "coordinate_source_sha256": execution.get("coordinate_source_sha256"),
        },
        "mass_g_mol": execution["mass_g_mol"],
        "timestep_fs": execution["timestep_fs"],
        "thermostat_damping_fs": execution["thermostat_damping_fs"],
        "barostat_damping_fs": execution["barostat_damping_fs"],
        "thermo_interval_steps": execution["thermo_interval_steps"],
        "structure_interval_steps": execution["structure_interval_steps"],
        "checkpoint_interval_steps": execution["checkpoint_interval_steps"],
        "maximum_wall_seconds": execution["maximum_wall_seconds"],
        "estimated_artifact_bytes": execution["estimated_artifact_bytes_per_job"],
        "safety_limits": copy.deepcopy(execution["limits"]),
        "purposes": ["rdf-295.15K"] if purpose == "structure" else [],
        "logical_job": copy.deepcopy(dict(logical)),
        "execution_protocol_sha256": content_hash(execution),
        "execution_profile_sha256": profile["sha256"],
        "status": "planned",
    }
    return job


def tier_b_execution_plan(evaluation_id: str, candidate_id: str,
                          profile: Mapping[str, object], *,
                          scientific_protocol: Mapping[str, object] | None = None,
                          execution_protocol: Mapping[str, object] | None = None,
                          jobs: Sequence[Mapping[str, object]] | None = None) -> dict:
    profile = _resolved_profile(profile)
    scientific = dict(scientific_protocol or load_tier_b_protocol())
    execution = dict(execution_protocol or load_tier_b_execution_protocol())
    implementation = tier_b_implementation_manifest(ROOT)
    if float(scientific["timestep_fs"]) != float(execution["timestep_fs"]):
        raise ValueError("scientific and execution timesteps disagree")
    expected_jobs = tier_b_jobs(candidate_id, scientific)
    logical_jobs = list(jobs or expected_jobs)
    if not logical_jobs or any(item.get("candidate_id") != candidate_id for item in logical_jobs):
        raise ValueError("Tier B logical jobs do not match the candidate")
    if logical_jobs != expected_jobs:
        raise ValueError("Tier B logical jobs differ from the frozen scientific protocol")
    runtime_jobs = [_runtime_job(item, profile, scientific, execution, evaluation_id)
                    for item in logical_jobs]
    for job in runtime_jobs:
        job["implementation_sha256"] = implementation["sha256"]
        job["implementation_files"] = copy.deepcopy(implementation["files"])
        job["id"] = content_hash({
            "logical_job_id": job["logical_job_id"],
            "evaluation_id": evaluation_id,
            "scientific_protocol_sha256": job["scientific_protocol_sha256"],
            "execution_protocol_sha256": job["execution_protocol_sha256"],
            "execution_profile_sha256": job["execution_profile_sha256"],
            "implementation_sha256": implementation["sha256"],
        })
    if len({item["id"] for item in runtime_jobs}) != len(runtime_jobs):
        raise ValueError("Tier B runtime job identities are not unique")
    plan = {
        "schema_version": 1,
        "kind": "c35-tier-b-execution-plan",
        "evaluation_id": evaluation_id,
        "candidate_id": candidate_id,
        "scientific_protocol_sha256": content_hash(scientific),
        "execution_protocol_sha256": content_hash(execution),
        "execution_profile_sha256": profile["sha256"],
        "implementation": implementation,
        "maximum_concurrent_jobs": int(execution["maximum_concurrent_jobs"]),
        "jobs": runtime_jobs,
    }
    plan["plan_sha256"] = content_hash(plan)
    return plan


def register_tier_b_execution_plan(store: Store, plan: Mapping[str, object]) -> dict:
    if plan.get("kind") != "c35-tier-b-execution-plan":
        raise ValueError("invalid Tier B execution plan")
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    if plan.get("plan_sha256") != expected:
        raise ValueError("Tier B execution plan hash mismatch")
    digest, reused = store.import_plan(dict(plan), path="<tier-b-controller>")
    return {"plan_sha256": digest, "reused": reused,
            "jobs": len(plan["jobs"]), "candidate_id": plan["candidate_id"],
            "evaluation_id": plan["evaluation_id"]}


def tier_b_extension_plan(evaluation_id: str, candidate_id: str,
                          current_runs: Mapping[str, Mapping[str, object]],
                          actions: Sequence[Mapping[str, object]]) -> dict:
    """Create immutable continuation jobs from a precision assessment."""
    if not actions:
        raise ValueError("Tier B extension plan requires at least one action")
    jobs = []
    for action in sorted(actions, key=lambda item: str(item["job_id"])):
        if action.get("action") != "extend":
            raise ValueError("Tier B extension plan accepts only extension actions")
        logical_id = str(action["job_id"])
        parent = current_runs.get(logical_id)
        if parent is None or parent.get("candidate_id") != candidate_id:
            raise ValueError("Tier B extension action has no matching current run")
        start = float(action["from_production_ps"])
        target = float(action["target_production_ps"])
        increment = float(action["production_ps"])
        if (float(parent["production_ps"]) != start or target != start + increment
                or increment != float(parent["extension_ps"])
                or target > float(parent["maximum_production_ps"])):
            raise ValueError("Tier B extension action disagrees with the frozen schedule")
        identity = {"evaluation_id": evaluation_id, "logical_job_id": logical_id,
                    "parent_run_id": parent["id"], "target_production_ps": target,
                    "scientific_protocol_sha256": parent["scientific_protocol_sha256"],
                    "execution_protocol_sha256": parent["execution_protocol_sha256"],
                    "execution_profile_sha256": parent["execution_profile_sha256"]}
        excluded = {"id", "kind", "schema_version", "status", "failure", "plan_sha256",
                    "checkpoint_sha256", "parent_run_id", "requires",
                    "required_dependency_status", "extension_round"}
        job = {key: copy.deepcopy(value) for key, value in parent.items() if key not in excluded}
        job.update({"id": content_hash(identity), "status": "planned",
                    "parent_run_id": parent["id"], "requires": [parent["id"]],
                    "required_dependency_status": "complete",
                    "production_ps": target, "extension_round": int(parent.get("extension_round", 0)) + 1,
                    "extension_request": copy.deepcopy(dict(action))})
        jobs.append(job)
    if len({job["logical_job_id"] for job in jobs}) != len(jobs):
        raise ValueError("Tier B extension actions contain duplicate logical jobs")
    concurrency = {int(run.get("maximum_concurrent_jobs", 4))
                   for run in current_runs.values()}
    if len(concurrency) != 1:
        raise ValueError("Tier B continuation jobs disagree on concurrency")
    plan = {"schema_version": 1, "kind": "c35-tier-b-extension-execution-plan",
            "evaluation_id": evaluation_id, "candidate_id": candidate_id,
            "additional_reservation_ps": sum(float(item["reserve_ps"]) for item in actions),
            "maximum_concurrent_jobs": concurrency.pop(), "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def register_tier_b_extension_plan(store: Store, plan: Mapping[str, object]) -> dict:
    if plan.get("kind") != "c35-tier-b-extension-execution-plan":
        raise ValueError("invalid Tier B extension execution plan")
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    if plan.get("plan_sha256") != expected:
        raise ValueError("Tier B extension plan hash mismatch")
    digest, reused = store.import_plan(dict(plan), path="<tier-b-adaptive-controller>")
    return {"plan_sha256": digest, "reused": reused, "jobs": len(plan["jobs"]),
            "additional_reservation_ps": float(plan["additional_reservation_ps"])}


def _target_steps(job: Mapping[str, object]) -> int:
    return int(round(float(job["production_ps"]) * 1000.0 / float(job["timestep_fs"])))


def _artifact_role(path: Path, result_path: Path) -> str:
    if path == result_path:
        return "result"
    if path.suffix == ".restart":
        return "checkpoint"
    if path.name.startswith("thermo-") and path.suffix == ".jsonl":
        return "thermo-chunk"
    if path.name.startswith("coordinates-") and path.suffix == ".lammpstrj":
        return "trajectory-frame"
    if path.name == "lammps.log":
        return "lammps-log"
    if path.name == "environment.json":
        return "environment"
    return "raw-evidence"


def _checkpoint_step(path: Path) -> int:
    try:
        return int(path.stem.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        return -1


def _safe_staged_path(value: object, staging: Path) -> Path | None:
    if not value:
        return None
    path = Path(str(value)).resolve()
    try:
        path.relative_to(staging.resolve())
    except ValueError:
        return None
    return path


def _validate_thermo(staging: Path, *, start_step: int, target_step: int,
                     interval: int) -> str | None:
    paths = sorted(staging.glob("thermo-*.jsonl"))
    if len(paths) != 1:
        return "missing-or-ambiguous-thermo-stream"
    rows = []
    try:
        with paths[0].open() as stream:
            rows = [json.loads(line) for line in stream if line.strip()]
    except (OSError, json.JSONDecodeError):
        return "invalid-thermo-stream"
    expected = math.ceil(max(0, target_step - start_step) / interval)
    if len(rows) != expected or not rows:
        return "incomplete-thermo-stream"
    steps = [row.get("step") for row in rows]
    if (any(not isinstance(step, int) for step in steps)
            or steps != sorted(set(steps)) or steps[-1] != target_step
            or steps[0] <= start_step):
        return "invalid-thermo-steps"
    fields = ("temperature_K", "pressure_bar", "potential_energy_kcal_mol", "volume_A3")
    if any(not all(isinstance(row.get(name), (int, float)) and math.isfinite(float(row[name]))
                   for name in fields) for row in rows):
        return "nonfinite-thermo-stream"
    return None


def _validate_result(job: Mapping[str, object], details: Mapping[str, object],
                     staging: Path) -> str | None:
    if not details.get("finite_state"):
        return "nonfinite-state"
    if details.get("dangerous_neighbor_builds") not in {None, 0}:
        return "dangerous-neighbor-build"
    guard = job.get("execution_profile", {}).get("model", {}).get("symbolic_runtime_guard")
    if guard is not None:
        symbolic = details.get("symbolic_runtime")
        if not isinstance(symbolic, Mapping) or symbolic.get("guard_passed") is not True:
            return "missing-symbolic-runtime-diagnostics"
        maximum = symbolic.get("maximum_coordination")
        if (guard.get("coordination_guard")
                and (not isinstance(maximum, (int, float)) or not math.isfinite(float(maximum))
                     or float(maximum) > float(guard["maximum_coordination"]) + 1e-12)):
            return "symbolic-coordination-domain-exceeded"
        minimum = symbolic.get("minimum_effective_angular_stiffness_kJ_mol")
        if (guard.get("effective_angular_stiffness_guard")
                and (not isinstance(minimum, (int, float)) or not math.isfinite(float(minimum))
                     or float(minimum) <= float(guard["minimum_effective_angular_stiffness_kJ_mol"]))):
            return "symbolic-stiffness-floor-crossed"
    temperature = details.get("temperature_K")
    limits = job["safety_limits"]
    if (not isinstance(temperature, (int, float)) or not math.isfinite(float(temperature))
            or not float(limits["temperature_minimum_K"]) <= float(temperature)
            <= float(limits["temperature_maximum_K"])):
        return "unsafe-temperature"
    target = _target_steps(job)
    start = details.get("start_step")
    if not isinstance(start, int) or start < 0 or start >= target or details.get("steps") != target:
        return "invalid-step-accounting"
    checkpoint = _safe_staged_path(details.get("checkpoint"), staging)
    if checkpoint is None or not checkpoint.is_file() or _checkpoint_step(checkpoint) != target:
        return "missing-final-checkpoint"
    thermo_failure = _validate_thermo(
        staging, start_step=start, target_step=target,
        interval=int(job["thermo_interval_steps"]))
    if thermo_failure:
        return thermo_failure
    if not (staging / "lammps.log").is_file():
        return "missing-lammps-log"
    if job["purpose"] == "structure":
        interval = int(job["structure_interval_steps"])
        expected = sum(1 for step in range(start + 1, target + 1)
                       if step % interval == 0)
        if len(list(staging.glob("coordinates-*.lammpstrj"))) != expected:
            return "incomplete-structure-frames"
    accounting = details.get("md_accounting")
    timestep = float(job["timestep_fs"])
    expected_attempt_production = (target - start) * timestep / 1000.0
    expected_attempt_equilibration = 0.0 if start else float(job["equilibration_ps"])
    if not isinstance(accounting, Mapping) or any(
            not math.isclose(float(accounting.get(name, math.nan)), expected, abs_tol=1e-12)
            for name, expected in (
                ("attempt_equilibration_ps", expected_attempt_equilibration),
                ("attempt_production_ps", expected_attempt_production),
                ("cumulative_production_ps", float(job["production_ps"])),
                ("requested_total_ps", float(job["equilibration_ps"]) + float(job["production_ps"])),
            )):
        return "invalid-md-accounting"
    return None


def _latest_staged_checkpoint(staging: Path) -> Path | None:
    paths = [path for path in staging.glob("checkpoint-*.restart") if path.is_file()]
    return max(paths, key=_checkpoint_step) if paths else None


def _attach_staged_artifacts(store: Store, run_id: str, staging: Path,
                             result_path: Path, reservation: str) -> dict:
    attached = {}
    for path in sorted(staging.iterdir()):
        if not path.is_file():
            continue
        artifact = store.add_artifact(path, reservation_id=reservation)
        role = _artifact_role(path, result_path)
        store.attach_artifact(run_id, artifact["sha256"], role)
        attached.setdefault(role, []).append(artifact["sha256"])
    return attached


def _latest_checkpoint(store: Store, run_id: str) -> Path | None:
    for attempt in reversed(store.attempts_for_run(run_id)):
        if not attempt["details"].get("resume_allowed"):
            continue
        digest = attempt["details"].get("checkpoint_sha256")
        if not digest:
            continue
        with store.connect() as db:
            row = db.execute("SELECT path FROM artifacts WHERE sha256=?", (digest,)).fetchone()
        if row is None:
            raise RuntimeError(f"missing checkpoint artifact for {run_id}")
        path = Path(row[0])
        if sha256_file(path) != digest:
            raise RuntimeError(f"corrupt checkpoint artifact for {run_id}")
        return path
    return None


def _parent_checkpoint(store: Store, job: Mapping[str, object]) -> Path | None:
    parent_id = job.get("parent_run_id")
    if not parent_id:
        return None
    parent = store.get_run(str(parent_id))
    digest = parent.get("checkpoint_sha256")
    if parent.get("status") != "complete" or not digest:
        raise RuntimeError("Tier B extension parent is not checkpoint-complete")
    with store.connect() as db:
        row = db.execute("SELECT path FROM artifacts WHERE sha256=?", (digest,)).fetchone()
    if row is None:
        raise RuntimeError("Tier B extension parent checkpoint is missing")
    path = Path(row[0])
    if sha256_file(path) != digest:
        raise RuntimeError("Tier B extension parent checkpoint is corrupt")
    return path


def _tier_b_child(job: dict, root: str, staging: str, result_path: str, core: int,
                  checkpoint: str | None, backend_factory=LammpsBackend) -> None:
    output = Path(result_path)
    try:
        if hasattr(os, "sched_setaffinity"):
            os.sched_setaffinity(0, {core})
        backend = backend_factory(Path(root), Path(staging))
        try:
            result = backend.run(job, checkpoint=Path(checkpoint) if checkpoint else None)
        finally:
            backend.close()
        target = _target_steps(job)
        start = int(result.get("start_step", 0))
        timestep = float(job["timestep_fs"])
        result["md_accounting"] = {
            "attempt_equilibration_ps": 0.0 if checkpoint else float(job["equilibration_ps"]),
            "attempt_production_ps": (target - start) * timestep / 1000.0,
            "cumulative_production_ps": target * timestep / 1000.0,
            "requested_total_ps": float(job["equilibration_ps"]) + float(job["production_ps"]),
        }
        usage = resource.getrusage(resource.RUSAGE_SELF)
        result.update({"job_id": job["id"],
                       "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
                       "peak_rss_bytes": int(usage.ru_maxrss * 1024)})
        output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    except BaseException as exc:
        output.write_text(json.dumps({"failure_class": "runtime-error", "error": str(exc),
                                      "traceback": traceback.format_exc()}, sort_keys=True) + "\n")
        raise


def _record_failed_attempt(store: Store, run_id: str, attempt: int, staging: Path,
                           result_path: Path, reservation: str, failure: str,
                           details: dict, exit_code: int | None,
                           reservation_bytes: int) -> dict:
    job = store.get_run(run_id)
    checkpoint = _latest_staged_checkpoint(staging)
    resumable_failure = failure in {"wall-timeout", "runtime-error", "child-process-failure",
                                    "controller-interrupted"}
    if checkpoint is not None:
        details["checkpoint_step"] = _checkpoint_step(checkpoint)
        details["checkpoint_sha256"] = sha256_file(checkpoint)
    details["resume_allowed"] = bool(
        resumable_failure and checkpoint is not None
        and 0 < details["checkpoint_step"] < _target_steps(job))
    staged_bytes = sum(path.stat().st_size for path in staging.iterdir() if path.is_file())
    details["staged_bytes"] = staged_bytes
    result_path.write_text(json.dumps(details, indent=2, sort_keys=True) + "\n")
    staged_bytes = sum(path.stat().st_size for path in staging.iterdir() if path.is_file())
    details["staged_bytes"] = staged_bytes
    details["evidence_retained"] = "content-addressed" if staged_bytes <= reservation_bytes else "staging"
    result_path.write_text(json.dumps(details, indent=2, sort_keys=True) + "\n")
    if staged_bytes <= reservation_bytes:
        _attach_staged_artifacts(store, run_id, staging, result_path, reservation)
    store.finish_attempt(run_id, attempt, "failed", exit_code=exit_code,
                         failure_class=failure, details=details)
    if staged_bytes <= reservation_bytes:
        shutil.rmtree(staging, ignore_errors=True)
    return {"job_id": run_id, "status": "failed", "attempt": attempt,
            "failure_class": failure, "checkpoint_step": details.get("checkpoint_step")}


def _release_orphaned_reservations(store: Store, run_id: str) -> None:
    with store.connect() as db:
        identifiers = [row[0] for row in db.execute(
            "SELECT id FROM reservations WHERE run_id=? AND released_at IS NULL", (run_id,))]
    for identifier in identifiers:
        store.release_reservation(identifier)


def _recover_interrupted_attempt(store: Store, job: Mapping[str, object]) -> dict | None:
    """Commit finished staging, or preserve a partial checkpoint, after controller loss."""
    attempts = store.attempts_for_run(str(job["id"]))
    interrupted = next((item for item in reversed(attempts) if item["status"] == "interrupted"), None)
    if interrupted is None:
        return None
    staging = Path(interrupted["staging_path"])
    if not staging.is_dir():
        return None
    result_path = staging / "result.json"
    try:
        details = json.loads(result_path.read_text()) if result_path.is_file() else {}
    except json.JSONDecodeError:
        details = {}
    estimate = max(int(job["estimated_artifact_bytes"]), estimated_artifact_bytes(dict(job)))
    reservation = store.reserve(str(job["id"]), estimate)
    try:
        failure = _validate_result(job, details, staging) if details else "missing-result"
        staged_bytes = sum(path.stat().st_size for path in staging.iterdir() if path.is_file())
        if failure is None and staged_bytes <= estimate:
            checkpoint_path = Path(str(details["checkpoint"]))
            details["checkpoint_sha256"] = sha256_file(checkpoint_path)
            details["recovered_after_controller_interruption"] = True
            result_path.write_text(json.dumps(details, indent=2, sort_keys=True) + "\n")
            attached = _attach_staged_artifacts(
                store, str(job["id"]), staging, result_path, reservation)
            store.finish_attempt(str(job["id"]), int(interrupted["attempt"]), "complete",
                                 exit_code=0, details=details)
            store.update_run(str(job["id"]), "complete",
                             checkpoint_sha256=details["checkpoint_sha256"])
            shutil.rmtree(staging)
            return {"job_id": job["id"], "status": "complete",
                    "attempt": interrupted["attempt"], "recovered": True,
                    "md_accounting": details["md_accounting"],
                    "artifacts": {role: len(values) for role, values in attached.items()}}
        failure_class = ("artifact-reservation-exceeded" if staged_bytes > estimate
                         else "controller-interrupted")
        return _record_failed_attempt(
            store, str(job["id"]), int(interrupted["attempt"]), staging, result_path,
            reservation, failure_class, details, interrupted.get("exit_code"), estimate)
    finally:
        store.release_reservation(reservation)


def run_tier_b_job(store: Store, run_id: str, root: Path, *, core: int,
                   backend_factory=None,
                   preflight: Callable[..., dict] = verify_job_inputs,
                   environment_provider: Callable[[Path], dict] = doctor) -> dict:
    """Execute or resume one registered Tier B job and atomically retain its evidence."""
    root = Path(root)
    store.recover_expired_leases()
    job = store.get_run(run_id)
    if job["status"] == "complete":
        return {"job_id": run_id, "status": "complete", "reused": True}
    if job.get("protocol") not in SUPPORTED_EXECUTION_PROTOCOLS:
        raise ValueError("run is not a c35 Tier B execution job")
    if (job.get("protocol") in {MLBOP_ACTIVE_EXECUTION_PROTOCOL,
                                MLBOP_EXTENSION_EXECUTION_PROTOCOL,
                                MLBOP_EXTENSION_ROUND2_EXECUTION_PROTOCOL,
                                MLBOP_AUTOMATIC_ADAPTIVE_EXECUTION_PROTOCOL}
            and store.namespace != "benchmark"):
        raise ValueError("active ML-BOP execution requires the isolated benchmark namespace")
    if (job.get("protocol") == TRACK1_CONFIRMATION_EXECUTION_PROTOCOL
            and store.namespace != "track1-confirmation"):
        raise ValueError("Track 1 execution requires the isolated confirmation namespace")
    if (job.get("protocol") == K2_CONFIRMATION_EXECUTION_PROTOCOL
            and (store.namespace not in K2_CONFIRMATION_NAMESPACES
                 or job.get("campaign_namespace") != store.namespace)):
        raise ValueError("K2 confirmation execution requires its isolated namespace")
    if (job.get("protocol") == PUBLISHED_BASELINES_EXECUTION_PROTOCOL
            and (store.namespace not in PUBLISHED_BASELINES_NAMESPACES
                 or job.get("campaign_namespace") != store.namespace)):
        raise ValueError("published-baselines execution requires its isolated namespace")
    if (job.get("protocol") == BENCHMARK_V2_EXECUTION_PROTOCOL
            and (store.namespace not in BENCHMARK_V2_NAMESPACES
                 or job.get("campaign_namespace") != store.namespace)):
        raise ValueError("benchmark-v2 execution requires its isolated namespace")
    implementation = implementation_for_job(job, root)
    if (job.get("implementation_sha256") != implementation["sha256"]
            or job.get("implementation_files") != implementation["files"]):
        raise RuntimeError("Tier B implementation changed after execution planning")
    if job["status"] == "running":
        raise RuntimeError("Tier B job already has an active worker")
    if job["status"] in {"interrupted", "failed"}:
        _release_orphaned_reservations(store, run_id)
    if job["status"] == "interrupted":
        recovered = _recover_interrupted_attempt(store, job)
        if recovered is not None and recovered["status"] == "complete":
            return recovered
        job = store.get_run(run_id)
        if recovered is not None and not store.attempts_for_run(run_id)[-1]["details"].get("resume_allowed"):
            return recovered
    attempts = store.attempts_for_run(run_id)
    if (job["status"] == "failed" and attempts
            and not attempts[-1]["details"].get("resume_allowed")):
        raise RuntimeError("Tier B job failed a non-resumable safety or evidence check")
    preflight(job, root, require_backend=True)
    checkpoint = _latest_checkpoint(store, run_id) or _parent_checkpoint(store, job)
    estimate = max(int(job["estimated_artifact_bytes"]), estimated_artifact_bytes(job))
    reservation = store.reserve(run_id, estimate)
    lease_seconds = int(job["maximum_wall_seconds"]) + 60
    store.acquire_lease(run_id, f"tier-b-pid-{os.getpid()}", core, seconds=lease_seconds)
    attempt_number = store.next_attempt(run_id)
    staging = store.root / "work" / run_id / str(attempt_number)
    staging.mkdir(parents=True, exist_ok=False)
    environment = environment_provider(root)
    environment_sha = hashlib.sha256(canonical_json(environment)).hexdigest()
    (staging / "environment.json").write_text(json.dumps(environment, indent=2, sort_keys=True) + "\n")
    attempt = store.start_attempt(run_id, staging, environment_sha256=environment_sha)
    result_path = staging / "result.json"
    exit_code = 0
    timed_out = False
    try:
        if backend_factory is not None:
            try:
                _tier_b_child(job, str(root), str(staging), str(result_path), core,
                              str(checkpoint) if checkpoint else None, backend_factory)
            except BaseException:
                exit_code = 1
        else:
            factory = LammpsBackend
            if job.get("protocol") == BENCHMARK_V2_EXECUTION_PROTOCOL:
                from .benchmark_v2 import BenchmarkV2Backend
                factory = BenchmarkV2Backend
            context = mp.get_context("spawn")
            process = context.Process(
                target=_tier_b_child,
                args=(job, str(root), str(staging), str(result_path), core,
                      str(checkpoint) if checkpoint else None, factory))
            process.start()
            process.join(int(job["maximum_wall_seconds"]))
            if process.is_alive():
                process.terminate()
                process.join(10)
                if process.is_alive():
                    process.kill()
                    process.join()
                timed_out = True
            exit_code = process.exitcode
        details = json.loads(result_path.read_text()) if result_path.is_file() else {}
        if timed_out:
            return _record_failed_attempt(store, run_id, attempt, staging, result_path,
                                          reservation, "wall-timeout", details, exit_code, estimate)
        if exit_code != 0:
            failure = str(details.get("failure_class", "child-process-failure"))
            return _record_failed_attempt(store, run_id, attempt, staging, result_path,
                                          reservation, failure, details, exit_code, estimate)
        failure = _validate_result(job, details, staging)
        if failure:
            return _record_failed_attempt(store, run_id, attempt, staging, result_path,
                                          reservation, failure, details, exit_code, estimate)
        checkpoint_path = Path(str(details["checkpoint"]))
        details["checkpoint_sha256"] = sha256_file(checkpoint_path)
        result_path.write_text(json.dumps(details, indent=2, sort_keys=True) + "\n")
        staged_bytes = sum(path.stat().st_size for path in staging.iterdir() if path.is_file())
        if staged_bytes > estimate:
            return _record_failed_attempt(store, run_id, attempt, staging, result_path,
                                          reservation, "artifact-reservation-exceeded", details, 0, estimate)
        attached = _attach_staged_artifacts(store, run_id, staging, result_path, reservation)
        store.finish_attempt(run_id, attempt, "complete", exit_code=0, details=details)
        store.update_run(run_id, "complete", checkpoint_sha256=details["checkpoint_sha256"])
        shutil.rmtree(staging)
        return {"job_id": run_id, "status": "complete", "attempt": attempt,
                "md_accounting": details["md_accounting"],
                "artifacts": {role: len(values) for role, values in attached.items()}}
    finally:
        store.release_reservation(reservation)
        with store.connect() as db:
            db.execute("DELETE FROM worker_leases WHERE run_id=?", (run_id,))
