"""Campaign import, selection, execution, and qualification reporting."""
from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import resource
import shutil
import signal
import subprocess
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .environment import doctor
from .runtime import (LammpsBackend, PreflightError, estimated_artifact_bytes,
                      impose_feasibility_limits, physical_cores,
                      verify_job_inputs, wait_for_exclusive_host)
from .store import Store, sha256_file
from .campaigns import benchmark_plan, convergence_plan, eos_plan
from .eos_campaign import run_adaptive_eos


PILOT_NAMES = ["conda-container-parity", "native-mw-short-nvt", "c34-short-nvt",
               "c34-npt-pressure-conversion", "eos-central-extraction", "rdf-coordinate-chunks",
               "interrupt-checkpoint-resume-parity", "exclusive-512-benchmark-pair"]
WAIVABLE_PILOTS = {"conda-container-parity", "exclusive-512-benchmark-pair"}


def read_plan(path: Path) -> dict:
    value = json.loads(Path(path).read_text())
    if not isinstance(value, dict) or not isinstance(value.get("jobs"), list):
        raise ValueError("campaign plan must be a JSON object containing jobs")
    return value


def import_plan(store: Store, path: Path) -> dict:
    plan = read_plan(path)
    digest, reused = store.import_plan(plan, path=str(Path(path).resolve()))
    return {"status": "imported", "plan_sha256": digest, "jobs": len(plan["jobs"]), "reused": reused,
            "execution": "not-run"}


def preflight_plan(store: Store, path: Path, root: Path) -> dict:
    plan = read_plan(path)
    digest, _ = store.import_plan(plan, path=str(Path(path).resolve()))
    results = []
    for job in plan["jobs"]:
        checks = verify_job_inputs(job, root, require_backend=False)
        estimate = estimated_artifact_bytes(job)
        try:
            store.preflight(estimate)
            storage = True
        except RuntimeError:
            storage = False
        results.append({"job_id": job["id"], "input_checks": checks, "estimated_artifact_bytes": estimate,
                        "storage_available": storage, "dependencies_satisfied": store.dependencies_satisfied(job["id"]),
                        "executable": all(checks.values()) and storage and store.dependencies_satisfied(job["id"]) and not _skip(job, store)})
    return {"status": "passed" if all(item["executable"] or _skip(job, store) for item, job in zip(results, plan["jobs"])) else "failed",
            "plan_sha256": digest, "execution": "not-run", "jobs": results}


def select_jobs(plan: dict, *, job_id: str | None = None, stage: str | None = None, all_jobs: bool = False) -> list[dict]:
    selectors = sum((job_id is not None, stage is not None, all_jobs))
    if selectors != 1:
        raise ValueError("execution requires exactly one explicit selector: --job, --stage, or --all")
    if job_id:
        chosen = [job for job in plan["jobs"] if job["id"] == job_id]
        if not chosen:
            raise KeyError(job_id)
        return chosen
    if stage:
        return [job for job in plan["jobs"] if job.get("stage") == stage]
    return list(plan["jobs"])


def run_selected(store: Store, plan_path: Path, root: Path, *, job_id: str | None = None,
                 stage: str | None = None, all_jobs: bool = False, confirm_plan_sha: str | None = None) -> dict:
    plan = read_plan(plan_path)
    plan_sha, _ = store.import_plan(plan, path=str(Path(plan_path).resolve()))
    jobs = select_jobs(plan, job_id=job_id, stage=stage, all_jobs=all_jobs)
    protocols = {job.get("protocol", "") for job in jobs}
    if any(protocol.startswith("baseline-v0-one-core") for protocol in protocols):
        raise PreflightError("the full performance campaign is out of scope until after the final trust decision")
    if any("eos" in protocol for protocol in protocols) and not qualification_complete(store):
        raise PreflightError("EOS is locked until all eight qualification pilots and both feasibility jobs are complete")
    if any("convergence" in protocol for protocol in protocols) and stage != "feasibility":
        approval = store.approval("eos-manual-review")
        if approval is None:
            raise PreflightError("convergence is locked until the EOS decision report receives manual approval")
    if all_jobs and confirm_plan_sha != plan_sha:
        raise ValueError("--all requires --confirm-plan-sha matching the imported plan")
    if jobs and all("eos" in job.get("protocol", "") for job in jobs):
        adaptive = run_adaptive_eos(store, jobs, root)
        return {"status": adaptive["status"], "plan_sha256": plan_sha, "selected": len(jobs),
                "results": [{"job_id": job["id"], "status": store.get_run(job["id"])["status"]}
                            for job in jobs],
                "adaptive_eos": adaptive}
    results = []
    cores = physical_cores()
    if not cores:
        raise PreflightError("no physical CPU is available")
    executable = []
    for index, job in enumerate(jobs):
        if _skip(job, store):
            results.append({"job_id": job["id"], "status": "skipped", "reason": "implementation/equivalence unavailable"})
        else:
            executable.append((index, job))
    benchmark = any(job.get("protocol", "").startswith("baseline-v0-one-core") for _, job in executable)
    if not executable:
        pass
    elif benchmark:
        # Benchmark slots are deliberately serial; run_one obtains the idle-host window.
        results.extend(run_one(store, job, root, core=cores[0]) for _, job in executable)
    else:
        worker_count = min(4, len(cores), len(executable))
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="waterpot") as pool:
            futures = [(index, pool.submit(run_one, store, job, root, core=cores[index % worker_count]))
                       for index, job in executable]
            results.extend(future.result() for _, future in sorted(futures))
    return {"status": "finished", "plan_sha256": plan_sha, "selected": len(jobs), "results": results}


def run_one(store: Store, job: dict, root: Path, *, core: int, checkpoint: Path | None = None) -> dict:
    run_id = job["id"]
    if store.get_run(run_id)["status"] == "complete":
        return {"job_id": run_id, "status": "complete", "reused": True}
    verify_job_inputs(job, root, require_backend=True)
    benchmark = job.get("protocol", "").startswith("baseline-v0-one-core")
    if benchmark:
        try:
            wait_for_exclusive_host(store)
        except PreflightError as exc:
            store.update_run(run_id, "planned", failure="benchmark-host-not-idle")
            return {"job_id": run_id, "status": "planned", "failure_class": "benchmark-host-not-idle",
                    "reason": str(exc)}
    estimate = estimated_artifact_bytes(job)
    reservation = store.reserve(run_id, estimate)
    worker = f"pid-{os.getpid()}"
    store.acquire_lease(run_id, worker, core, seconds=max(120, int(job.get("maximum_wall_seconds", 900)) + 60))
    attempt_number = store.next_attempt(run_id)
    staging = store.root / "work" / run_id / str(attempt_number)
    staging.mkdir(parents=True, exist_ok=False)
    environment = doctor(root)
    environment_sha = hashlib.sha256(json.dumps(environment, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    (staging / "environment.json").write_text(json.dumps(environment, indent=2, sort_keys=True) + "\n")
    attempt = store.start_attempt(run_id, staging, environment_sha256=environment_sha)
    result_path = staging / "result.json"
    timeout = int(job.get("maximum_wall_seconds", 0)) or None
    context = mp.get_context("fork" if "fork" in mp.get_all_start_methods() else "spawn")
    process = context.Process(target=_child, args=(job, str(root), str(staging), str(result_path), core,
                                                   str(checkpoint) if checkpoint else None))
    process.start()
    process.join(timeout)
    failure = None
    if process.is_alive():
        process.terminate()
        process.join(10)
        if process.is_alive():
            process.kill()
            process.join()
        failure = "wall-timeout"
    try:
        if failure:
            store.finish_attempt(run_id, attempt, "failed", exit_code=process.exitcode, failure_class=failure)
        elif process.exitcode != 0 or not result_path.exists():
            details = json.loads(result_path.read_text()) if result_path.exists() else {}
            failure = details.get("failure_class", "child-process-failure")
            store.finish_attempt(run_id, attempt, "failed", exit_code=process.exitcode, failure_class=failure, details=details)
        else:
            details = json.loads(result_path.read_text())
            validation_failure = _validate_result(job, details, staging)
            if validation_failure:
                store.finish_attempt(run_id, attempt, "failed", exit_code=0,
                                     failure_class=validation_failure, details=details)
                failure = validation_failure
                return {"job_id": run_id, "status": "failed", "attempt": attempt,
                        "failure_class": failure}
            staged_bytes = sum(path.stat().st_size for path in staging.iterdir() if path.is_file())
            if staged_bytes > estimate:
                store.finish_attempt(run_id, attempt, "failed", exit_code=0,
                                     failure_class="artifact-reservation-exceeded", details=details)
                failure = "artifact-reservation-exceeded"
                return {"job_id": run_id, "status": "failed", "attempt": attempt,
                        "failure_class": failure}
            for path in sorted(staging.iterdir()):
                if path.is_file():
                    artifact = store.add_artifact(path, reservation_id=reservation)
                    role = "checkpoint" if path.suffix == ".restart" else ("result" if path == result_path else "raw-evidence")
                    store.attach_artifact(run_id, artifact["sha256"], role)
            store.finish_attempt(run_id, attempt, "complete", exit_code=0, details=details)
            shutil.rmtree(staging)
    finally:
        store.release_reservation(reservation)
        with store.connect() as db:
            db.execute("DELETE FROM worker_leases WHERE run_id=?", (run_id,))
    return {"job_id": run_id, "status": "failed" if failure else "complete", "attempt": attempt, "failure_class": failure}


def _child(job: dict, root: str, staging: str, result_path: str, core: int, checkpoint: str | None = None) -> None:
    path = Path(result_path)
    try:
        if hasattr(os, "sched_setaffinity"):
            os.sched_setaffinity(0, {core})
        impose_feasibility_limits(job)
        backend = LammpsBackend(Path(root), Path(staging))
        try:
            result = backend.run(job, checkpoint=Path(checkpoint) if checkpoint else None)
        finally:
            backend.close()
        result.update({"job_id": job["id"], "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None})
        usage = resource.getrusage(resource.RUSAGE_SELF)
        result["peak_rss_bytes"] = int(usage.ru_maxrss * 1024)
        path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    except MemoryError:
        path.write_text(json.dumps({"failure_class": "memory-exhaustion"}))
        raise
    except BaseException as exc:
        path.write_text(json.dumps({"failure_class": "runtime-error", "error": str(exc), "traceback": traceback.format_exc()}))
        raise


def resume(store: Store, run_id: str, root: Path) -> dict:
    record = store.get_run(run_id)
    if record["status"] not in {"interrupted", "failed", "inconclusive"}:
        raise ValueError("only interrupted, failed, or inconclusive runs can resume")
    checkpoints = store.artifacts_for_run(run_id, "checkpoint")
    checkpoint = Path(checkpoints[-1]["path"]) if checkpoints else None
    if checkpoint and sha256_file(checkpoint) != checkpoints[-1]["sha256"]:
        raise RuntimeError("corrupt checkpoint")
    return run_one(store, record, root, core=physical_cores()[0], checkpoint=checkpoint)


def qualification_report(store: Store, root: Path) -> dict:
    runs = store.list_runs()
    feasibility = [run for run in runs if run.get("stage") == "feasibility"]
    unlocked = [run["id"] for run in runs if run.get("requires") and run["status"] == "planned" and store.dependencies_satisfied(run["id"])]
    recorded_pilots = [run for run in runs if run.get("qualification_pilot")]
    recorded_names = {run.get("pilot_name") for run in recorded_pilots}
    pilot_results = recorded_pilots + [{"pilot_name": name, "status": "not-run", "reportable": False}
                                       for name in PILOT_NAMES if name not in recorded_names]
    feasibility_dispositions = []
    with store.connect() as db:
        for run in feasibility:
            attempts = [dict(row) for row in db.execute(
                "SELECT attempt,status,started_at,finished_at,environment_sha256,exit_code,failure_class,record_json FROM attempts WHERE run_id=? ORDER BY attempt",
                (run["id"],))]
            for attempt in attempts:
                attempt["details"] = json.loads(attempt.pop("record_json"))
            feasibility_dispositions.append({"job_id": run["id"], "status": run["status"],
                                              "failure": run.get("failure"), "attempts": attempts,
                                              "artifacts": store.artifacts_for_run(run["id"])})
    ready = qualification_complete(store)
    waived = [item for item in pilot_results if item.get("status") == "waived"]
    qualification_status = ("complete-with-waivers" if ready and waived else
                            "complete" if ready else "incomplete")
    return {"schema_version": 1, "stage": 1, "qualification_status": qualification_status,
            "environment": doctor(root), "pilot_results": pilot_results,
            "feasibility_dispositions": feasibility_dispositions,
            "storage": {"used_bytes": store.usage_bytes(), "cap_bytes": store.cap_bytes},
            "unlocked_jobs": unlocked,
            "waiver_effects": (["Conda-versus-container parity is not established.",
                                "Exclusive-host performance comparability is not established.",
                                "A final disposition cannot be 'trusted baseline' solely on waived qualification evidence."]
                               if waived else []),
            "scope": "qualification only; convergence and performance are not established by feasibility"}


def qualification_complete(store: Store) -> bool:
    runs = store.list_runs()
    pilots = {run.get("pilot_name"): run["status"] for run in runs if run.get("qualification_pilot")}
    feasibility = [run for run in runs if run.get("stage") == "feasibility"]
    return (all(pilots.get(name) == "complete" or
                (name in WAIVABLE_PILOTS and pilots.get(name) == "waived") for name in PILOT_NAMES)
            and len(feasibility) == 2 and all(run["status"] == "complete" for run in feasibility))


def waive_qualification_pilot(store: Store, pilot_name: str, *, reason: str,
                              authority: str = "user") -> dict:
    if pilot_name not in WAIVABLE_PILOTS:
        raise ValueError(f"qualification pilot is not waivable: {pilot_name}")
    run_id = {"conda-container-parity": "pilot-conda-container-parity",
              "exclusive-512-benchmark-pair": "pilot-exclusive-512-benchmark-pair"}[pilot_name]
    try:
        store.get_run(run_id)
    except KeyError:
        store.register_run({"schema_version": 1, "kind": "run", "id": run_id,
                            "status": "planned", "protocol": "stage1-pilot",
                            "qualification_pilot": True, "pilot_name": pilot_name})
    record = store.waive_run(run_id, reason=reason, authority=authority)
    return {"status": "waived", "job_id": run_id, "pilot_name": pilot_name,
            "waiver": record["waiver"]}


def run_qualification_pilots(store: Store, root: Path) -> dict:
    """Run the bounded library-backed pilots currently implemented by the runner."""
    eos_config = json.loads((root / "protocols/eos-v2.json").read_text())
    convergence_config = json.loads((root / "protocols/convergence-v2.json").read_text())
    benchmark_config = json.loads((root / "protocols/benchmark-v2.json").read_text())
    eos = eos_plan(eos_config)[4]
    native_mapping = next(job for job in benchmark_plan(benchmark_config)
                          if job["model"] == "native-mw" and job["sites"] == 512)["model_execution"]
    npt_base = next(job for job in convergence_plan(convergence_config)
                    if job["stage"] == "feasibility" and job["ensemble"] == "npt")
    pilots = [
        {**eos, "id": "pilot-native-mw-short-nvt", "protocol": "stage1-pilot", "model": "native-mw",
         "model_execution": native_mapping, "steps": 10, "qualification_pilot": True,
         "pilot_name": "native-mw-short-nvt"},
        {**eos, "id": "pilot-c34-short-nvt", "protocol": "stage1-pilot", "steps": 10,
         "qualification_pilot": True, "pilot_name": "c34-short-nvt"},
        {**npt_base, "id": "pilot-c34-npt-pressure", "protocol": "stage1-pilot", "stage": "pilot",
         "sites": 512, "steps": 10,
         "initial_configuration": {"source": "frozen_start512.data", "replication_factors": [1, 1, 1],
                                   "velocity_initialization": "independent-seeded-gaussian"},
         "qualification_pilot": True, "pilot_name": "c34-npt-pressure-conversion"},
        {**eos, "id": "pilot-eos-central-extraction", "protocol": "stage1-pilot", "steps": 1000,
         "qualification_pilot": True, "pilot_name": "eos-central-extraction"},
        {**eos, "id": "pilot-rdf-coordinate-chunks", "protocol": "stage1-pilot", "steps": 1000,
         "temperature_K": 295.15, "purposes": ["rdf-295.15K"],
         "qualification_pilot": True, "pilot_name": "rdf-coordinate-chunks"},
    ]
    cores = physical_cores()
    results = []
    for index, job in enumerate(pilots):
        record = {"schema_version": 1, "kind": "run", "status": "planned", **job}
        try:
            store.register_run(record, independent=index)
            results.append(run_one(store, job, root, core=cores[index % len(cores)]))
        except (PreflightError, RuntimeError, ValueError) as exc:
            results.append({"job_id": job["id"], "status": "failed", "reason": str(exc)})
    results.append(_resume_parity_pilot(store, root, eos))
    results.append(_container_parity_pilot(store, root, eos))
    results.append(_exclusive_benchmark_pilot(store, root, benchmark_config))
    remaining = [item["job_id"] for item in results if item.get("status") != "complete"]
    status = "complete" if qualification_complete(store) else "partial"
    return {"status": status, "reportable": status == "complete", "results": results,
            "remaining_pilots": remaining}


def parity_probe(root: Path, *, plugin: str | None = None) -> dict:
    """Run the deterministic c34 smoke used on both sides of environment parity."""
    config = json.loads((root / "protocols/eos-v2.json").read_text())
    job = {**eos_plan(config)[4], "id": "parity-probe", "protocol": "stage1-parity-probe",
           "steps": 10, "seed": 349991}
    if plugin:
        job["execution_profile"]["model"]["plugin"] = plugin
    verify_job_inputs(job, root, require_backend=True)
    with tempfile.TemporaryDirectory(prefix="waterpot-parity-") as directory:
        backend = LammpsBackend(root, Path(directory))
        try:
            result = backend.run(job)
        finally:
            backend.close()
    environment = doctor(root)
    return {"probe_schema_version": 1, "job_sha256": hashlib.sha256(
                json.dumps(job, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "seed": job["seed"], "snapshot_sha256": result["snapshot_sha256"],
            "state_sha256": result["state_sha256"],
            "potential_energy_kcal_mol": result.get("potential_energy_kcal_mol"),
            "pressure_bar": result["pressure_bar"], "temperature_K": result["temperature_K"],
            "dangerous_neighbor_builds": result["dangerous_neighbor_builds"],
            "lammps_version": environment["lammps"], "input_hashes": environment["input_hashes"]}


def compare_parity(host: dict, container: dict, *, energy_tolerance: float = 1e-10) -> tuple[bool, list[str]]:
    mismatches = []
    if host.get("lammps_version", {}).get("python_interface", {}).get("version_integer") != \
            container.get("lammps_version", {}).get("python_interface", {}).get("version_integer"):
        mismatches.append("lammps-version")
    if host.get("snapshot_sha256") != container.get("snapshot_sha256"):
        mismatches.append("snapshot-hash")
    stable_inputs = ("frozen-c34.json", "frozen_model.params", "frozen_start512.data", "cg_moment.cpp")
    if any(host.get("input_hashes", {}).get(key) != container.get("input_hashes", {}).get(key)
           for key in stable_inputs):
        mismatches.append("input-hash")
    left, right = host.get("potential_energy_kcal_mol"), container.get("potential_energy_kcal_mol")
    if left is None or right is None or abs(float(left) - float(right)) > energy_tolerance:
        mismatches.append("energy")
    if host.get("dangerous_neighbor_builds") != 0 or container.get("dangerous_neighbor_builds") != 0:
        mismatches.append("dangerous-neighbor-builds")
    return not mismatches, mismatches


def _container_parity_pilot(store: Store, root: Path, base: dict) -> dict:
    job = {**base, "id": "pilot-conda-container-parity", "protocol": "stage1-pilot",
           "qualification_pilot": True, "pilot_name": "conda-container-parity", "steps": 10}
    record = {"schema_version": 1, "kind": "run", "status": "planned", **job}
    store.register_run(record, independent=7)
    if store.get_run(job["id"])["status"] == "complete":
        return {"job_id": job["id"], "status": "complete", "reused": True}
    daemon = subprocess.run(["docker", "info", "--format", "{{json .ServerVersion}}"], cwd=root,
                            text=True, capture_output=True)
    if daemon.returncode:
        reason = (daemon.stderr or daemon.stdout).strip()
        store.update_run(job["id"], "planned", failure="docker-daemon-unavailable")
        return {"job_id": job["id"], "status": "planned", "failure_class": "docker-daemon-unavailable",
                "reason": reason}
    image = "waterpot-audit:stage1-parity"
    build = subprocess.run(["docker", "build", "-f", "environment/Dockerfile", "-t", image, "."],
                           cwd=root, text=True, capture_output=True)
    if build.returncode:
        store.update_run(job["id"], "planned", failure="container-build-failed")
        return {"job_id": job["id"], "status": "planned", "failure_class": "container-build-failed",
                "reason": build.stderr[-4000:]}
    host = parity_probe(root)
    command = ["docker", "run", "--rm", image, "waterpot", "campaign", "parity-probe",
               "--plugin", "/opt/lammps/lib/cg_joint_rebuilt.so"]
    run = subprocess.run(command, cwd=root, text=True, capture_output=True)
    if run.returncode:
        store.update_run(job["id"], "planned", failure="container-probe-failed")
        return {"job_id": job["id"], "status": "planned", "failure_class": "container-probe-failed",
                "reason": run.stderr[-4000:]}
    container = json.loads(run.stdout)
    passed, mismatches = compare_parity(host, container)
    evidence = {"host": host, "container": container, "image": image, "docker_server": daemon.stdout.strip(),
                "smoke_command": command, "passed": passed, "mismatches": mismatches}
    return _record_pilot_evidence(store, job, root, evidence, passed,
                                  None if passed else "container-parity-mismatch")


def _exclusive_benchmark_pilot(store: Store, root: Path, benchmark_config: dict) -> dict:
    slots = [job for job in benchmark_plan(benchmark_config)
             if job["sites"] == 512 and job["repetition"] == 0 and job["model"] in {"native-mw", "frozen-c34"}]
    job = {"id": "pilot-exclusive-512-benchmark-pair", "protocol": "stage1-pilot",
           "qualification_pilot": True, "pilot_name": "exclusive-512-benchmark-pair",
           "execution_profile": slots[0]["execution_profile"]}
    store.register_run({"schema_version": 1, "kind": "run", "status": "planned", **job}, independent=8)
    if store.get_run(job["id"])["status"] == "complete":
        return {"job_id": job["id"], "status": "complete", "reused": True}
    try:
        with store.exclusive_lock("exclusive-512-benchmark"):
            idle = wait_for_exclusive_host(store)
            core = physical_cores()[0]
            affinity_before = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
            if hasattr(os, "sched_setaffinity"):
                os.sched_setaffinity(0, {core})
            try:
                with tempfile.TemporaryDirectory(prefix="waterpot-pair-") as directory:
                    results = []
                    for index, slot in enumerate(slots):
                        work = Path(directory) / str(index)
                        work.mkdir()
                        backend = LammpsBackend(root, work)
                        try:
                            result = backend.run(slot)
                        finally:
                            backend.close()
                        results.append({"model": slot["model"], "seed": slot["initial_configuration"]["velocity_seed"],
                                        "coordinate_source_sha256": slot["initial_configuration"]["coordinate_source_sha256"],
                                        "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
                                        **result})
            finally:
                if affinity_before is not None:
                    os.sched_setaffinity(0, set(affinity_before))
    except (PreflightError, RuntimeError) as exc:
        failure = "benchmark-host-not-idle" if isinstance(exc, PreflightError) else "exclusive-lock-contention"
        store.update_run(job["id"], "planned", failure=failure)
        return {"job_id": job["id"], "status": "planned", "failure_class": failure, "reason": str(exc)}
    paired = (len({item["seed"] for item in results}) == 1
              and len({item["coordinate_source_sha256"] for item in results}) == 1)
    passed = paired and all(item.get("finite_state") and item.get("dangerous_neighbor_builds") == 0
                            and item.get("steps") == 10000 for item in results)
    evidence = {"idle_window": idle, "physical_core": core, "paired_seed_and_coordinates": paired,
                "preparation_ps": 3.0, "measured_ps": 10.0,
                "timing_boundary": "one uninterrupted 10000-step NVE call per model", "results": results,
                "passed": passed}
    return _record_pilot_evidence(store, job, root, evidence, passed,
                                  None if passed else "exclusive-benchmark-invalid")


def _record_pilot_evidence(store: Store, job: dict, root: Path, evidence: dict, passed: bool,
                           failure_class: str | None) -> dict:
    estimate = max(1024 * 1024, len(json.dumps(evidence)) * 2)
    reservation = store.reserve(job["id"], estimate)
    attempt_number = store.next_attempt(job["id"])
    staging = store.root / "work" / job["id"] / str(attempt_number)
    staging.mkdir(parents=True, exist_ok=False)
    path = staging / "result.json"
    path.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    environment_sha = hashlib.sha256(json.dumps(doctor(root), sort_keys=True,
                                                separators=(",", ":")).encode()).hexdigest()
    attempt = store.start_attempt(job["id"], staging, environment_sha256=environment_sha)
    try:
        artifact = store.add_artifact(path, reservation_id=reservation)
        store.attach_artifact(job["id"], artifact["sha256"], "result")
        status = "complete" if passed else "failed"
        store.finish_attempt(job["id"], attempt, status, exit_code=0, failure_class=failure_class,
                             details=evidence)
        shutil.rmtree(staging)
        return {"job_id": job["id"], "status": status, "attempt": attempt,
                "failure_class": failure_class}
    finally:
        store.release_reservation(reservation)


def _resume_parity_pilot(store: Store, root: Path, base: dict) -> dict:
    job = {**base, "id": "pilot-interrupt-resume-parity", "protocol": "stage1-pilot", "steps": 1000,
           "qualification_pilot": True, "pilot_name": "interrupt-checkpoint-resume-parity"}
    record = {"schema_version": 1, "kind": "run", "status": "planned", **job}
    store.register_run(record, independent=6)
    if store.get_run(job["id"])["status"] == "complete":
        return {"job_id": job["id"], "status": "complete", "reused": True}
    estimate = estimated_artifact_bytes(job) * 3
    reservation = store.reserve(job["id"], estimate)
    attempt_number = store.next_attempt(job["id"])
    staging = store.root / "work" / job["id"] / str(attempt_number)
    staging.mkdir(parents=True, exist_ok=False)
    environment = doctor(root)
    environment_sha = hashlib.sha256(json.dumps(environment, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    attempt = store.start_attempt(job["id"], staging, environment_sha256=environment_sha)
    try:
        uninterrupted_dir, half_dir, resumed_dir = (staging / name for name in ("uninterrupted", "half", "resumed"))
        for directory in (uninterrupted_dir, half_dir, resumed_dir):
            directory.mkdir()
        first = LammpsBackend(root, uninterrupted_dir)
        try:
            uninterrupted = first.run(job)
        finally:
            first.close()
        second = LammpsBackend(root, half_dir)
        try:
            half = second.run({**job, "steps": 500})
        finally:
            second.close()
        third = LammpsBackend(root, resumed_dir)
        try:
            resumed = third.run(job, checkpoint=Path(half["checkpoint"]))
        finally:
            third.close()
        uninterrupted_sha = sha256_file(Path(uninterrupted["checkpoint"]))
        resumed_sha = sha256_file(Path(resumed["checkpoint"]))
        passed = uninterrupted.get("state_sha256") == resumed.get("state_sha256")
        summary = {"uninterrupted_checkpoint_sha256": uninterrupted_sha,
                   "resumed_checkpoint_sha256": resumed_sha, "exact_state_parity": passed,
                   "uninterrupted": uninterrupted, "resumed": resumed}
        (staging / "parity-result.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        if not passed:
            store.finish_attempt(job["id"], attempt, "failed", exit_code=0,
                                 failure_class="resume-parity-mismatch", details=summary)
            return {"job_id": job["id"], "status": "failed", "failure_class": "resume-parity-mismatch"}
        files = [path for path in staging.rglob("*") if path.is_file()]
        if sum(path.stat().st_size for path in files) > estimate:
            raise RuntimeError("resume pilot exceeded artifact reservation")
        for path in files:
            artifact = store.add_artifact(path, reservation_id=reservation)
            role = "checkpoint" if path.suffix == ".restart" else ("result" if path.name == "parity-result.json" else "raw-evidence")
            store.attach_artifact(job["id"], artifact["sha256"], role)
        store.finish_attempt(job["id"], attempt, "complete", exit_code=0, details=summary)
        shutil.rmtree(staging)
        return {"job_id": job["id"], "status": "complete", "attempt": attempt,
                "exact_state_parity": True}
    except Exception as exc:
        store.finish_attempt(job["id"], attempt, "failed", exit_code=1,
                             failure_class="resume-parity-error", details={"error": str(exc)})
        return {"job_id": job["id"], "status": "failed", "reason": str(exc)}
    finally:
        store.release_reservation(reservation)


def _skip(job: dict, store: Store | None = None) -> bool:
    unavailable = bool(job.get("conditional_on_implementation") or
                       job.get("model_execution", {}).get("implementation_status") not in {None, "ready"})
    if job.get("conditional_on_equivalence"):
        unavailable = unavailable or store is None or not store.equivalence_passed(job.get("model", ""))
    return unavailable


def _validate_result(job: dict, result: dict, staging: Path) -> str | None:
    if not result.get("finite_state", True):
        return "unstable-state"
    expected_steps = job.get("steps")
    if expected_steps is not None and result.get("steps") != expected_steps:
        return "incomplete-steps"
    if result.get("dangerous_neighbor_builds") not in {None, 0}:
        return "dangerous-neighbor-builds"
    if job.get("stage") == "feasibility":
        limit = int(float(job["maximum_memory_gib"]) * 1024**3)
        if int(result.get("peak_rss_bytes", limit + 1)) > limit:
            return "memory-exhaustion"
        checkpoint = result.get("checkpoint")
        if not checkpoint or not Path(checkpoint).is_file():
            return "missing-checkpoint"
    return None
