"""Adaptive, state-grouped execution for the frozen EOS audit."""
from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import resource
import shutil
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .adaptive import decide
from .environment import doctor
from .runtime import LammpsBackend, estimated_artifact_bytes, physical_cores, verify_job_inputs
from .stats import correlated_estimate
from .store import Store, sha256_file


def state_key(job: dict) -> tuple[float, float]:
    return float(job["temperature_K"]), float(job["density_g_cm3"])


def group_states(jobs: list[dict]) -> list[list[dict]]:
    grouped: dict[tuple[float, float], list[dict]] = {}
    for job in jobs:
        grouped.setdefault(state_key(job), []).append(job)
    return [sorted(group, key=lambda item: int(item["replica"]))
            for _, group in sorted(grouped.items())]


def target_steps(job: dict, production_ps: float) -> int:
    return int(round(float(production_ps) * 1000.0 / float(job.get("timestep_fs", 1.0))))


def run_adaptive_eos(store: Store, jobs: list[dict], root: Path) -> dict:
    available_cores = physical_cores()
    # Avoid housekeeping-heavy low-numbered cores on this shared workstation.
    cores = available_cores[4:8] if len(available_cores) >= 8 else available_cores[:4]
    if len(cores) < 4:
        raise RuntimeError("EOS requires four distinct physical cores")
    _recover_staged_chunks(store, jobs)
    groups = group_states(jobs)
    progress = {state_key(group[0]): min(_completed_production_values(store, group)) for group in groups}
    active = {state_key(group[0]) for group in groups
              if not all(store.get_run(job["id"])["status"] in {"complete", "inconclusive"} for job in group)}
    rounds = []
    recovered_states = []
    for group in groups:
        key = state_key(group[0])
        values = _completed_production_values(store, group)
        if key not in active or len(set(values)) != 1 or values[0] == 0:
            continue
        estimates, decision = _evaluate_group(store, group, values[0])
        recovered_states.append(_state_record(key, values[0], estimates, decision))
        if decision.disposition in {"complete", "inconclusive"}:
            _finalize_group(store, group, estimates, decision)
            active.remove(key)
    if recovered_states:
        rounds.append({"recovered": True, "states": recovered_states})
    while active:
        scheduled = []
        for group in groups:
            key = state_key(group[0])
            if key not in active:
                continue
            values = _completed_production_values(store, group)
            if len(set(values)) > 1:
                # Controller interruption can split a four-worker batch across
                # a state boundary. Finish the missing replicas before analysis.
                target = max(values)
            else:
                current = values[0]
                increment = (float(group[0].get("production_ps", 200.0)) if current == 0 else
                             float(group[0].get("extension_chunk_ps", 200.0)))
                target = min(float(group[0].get("maximum_production_ps", 2000.0)), current + increment)
            for job, value in zip(group, values):
                if value < target:
                    scheduled.append((job, target))
            progress[key] = target
        chunk_results = _run_scheduled(store, scheduled, root, cores)
        failed = [item for item in chunk_results if item["status"] != "chunk-complete"]
        if failed:
            raise RuntimeError(f"EOS chunk execution failed: {failed}")
        round_record = {"states": []}
        for group in groups:
            key = state_key(group[0])
            if key not in active:
                continue
            estimates, decision = _evaluate_group(store, group, progress[key])
            state_record = _state_record(key, progress[key], estimates, decision)
            round_record["states"].append(state_record)
            if decision.disposition in {"complete", "inconclusive"}:
                _finalize_group(store, group, estimates, decision)
                active.remove(key)
        rounds.append(round_record)
    states = []
    for group in groups:
        key = state_key(group[0])
        estimates = [_replica_estimate(store, job["id"]) for job in group]
        states.append({"temperature_K": key[0], "density_g_cm3": key[1],
                       "production_ps": progress[key], "replicas": estimates,
                       "disposition": store.get_run(group[0]["id"])["status"]})
    return {"status": "finished", "states": states, "rounds": rounds,
            "workers": len(cores), "physical_cores": cores}


def _completed_production_values(store: Store, group: list[dict]) -> list[float]:
    values = []
    for job in group:
        attempts = [item for item in store.attempts_for_run(job["id"])
                    if item["status"] == "chunk-complete"]
        values.append(float(attempts[-1]["details"].get("production_ps", 0.0)) if attempts else 0.0)
    return values


def _evaluate_group(store: Store, group: list[dict], production_ps: float):
    estimates = [_replica_estimate(store, job["id"]) for job in group]
    results = [{"observables": {"pressure": estimate}} for estimate in estimates]
    return estimates, decide(group[0], results, production_ps)


def _state_record(key, production_ps, estimates, decision) -> dict:
    return {"temperature_K": key[0], "density_g_cm3": key[1],
            "production_ps": production_ps, "replicas": estimates,
            "decision": decision.disposition, "reasons": list(decision.reasons)}


def _finalize_group(store: Store, group: list[dict], estimates: list[dict], decision) -> None:
    for job, estimate in zip(group, estimates):
        store.record_metric(job["id"], "pressure", estimate["mean"], "bar",
                            uncertainty=estimate["standard_error"],
                            ess=estimate["effective_sample_size"],
                            analysis_revision="eos-adaptive-v1")
        store.update_run(job["id"], decision.disposition,
                         failure=(",".join(decision.reasons) if decision.reasons else None))


def _run_scheduled(store: Store, scheduled: list[tuple[dict, float]], root: Path,
                   cores: list[int]) -> list[dict]:
    results = []
    for offset in range(0, len(scheduled), len(cores)):
        batch = scheduled[offset:offset + len(cores)]
        with ThreadPoolExecutor(max_workers=len(batch), thread_name_prefix="eos") as pool:
            futures = [pool.submit(_run_chunk, store, job, root, target, cores[index])
                       for index, (job, target) in enumerate(batch)]
            results.extend(future.result() for future in futures)
    return results


def _latest_checkpoint(store: Store, run_id: str) -> Path | None:
    attempts = [item for item in store.attempts_for_run(run_id) if item["status"] == "chunk-complete"]
    if not attempts:
        return None
    digest = attempts[-1]["details"]["checkpoint_sha256"]
    with store.connect() as db:
        row = db.execute("SELECT path FROM artifacts WHERE sha256=?", (digest,)).fetchone()
    if row is None or sha256_file(Path(row[0])) != digest:
        raise RuntimeError(f"missing or corrupt checkpoint for {run_id}")
    return Path(row[0])


def _run_chunk(store: Store, job: dict, root: Path, production_ps: float, core: int) -> dict:
    verify_job_inputs(job, root, require_backend=True)
    run_id = job["id"]
    checkpoint = _latest_checkpoint(store, run_id)
    chunk_job = {**job, "steps": target_steps(job, production_ps)}
    # Repeated short LAMMPS runs make the diagnostic log substantially larger
    # than trajectory/thermo estimates; reserve ample bounded headroom.
    estimate = max(8 * 1024 * 1024, estimated_artifact_bytes(chunk_job) * 4)
    reservation = store.reserve(run_id, estimate)
    store.acquire_lease(run_id, f"pid-{os.getpid()}", core, seconds=7200)
    attempt_number = store.next_attempt(run_id)
    staging = store.root / "work" / run_id / str(attempt_number)
    staging.mkdir(parents=True, exist_ok=False)
    environment = doctor(root)
    environment_sha = hashlib.sha256(json.dumps(environment, sort_keys=True,
                                                separators=(",", ":")).encode()).hexdigest()
    (staging / "environment.json").write_text(json.dumps(environment, indent=2, sort_keys=True) + "\n")
    attempt = store.start_attempt(run_id, staging, environment_sha256=environment_sha)
    result_path = staging / "result.json"
    # LAMMPS initializes native libraries; spawning avoids unsafe fork state
    # after repeated threaded batches.
    context = mp.get_context("spawn")
    process = context.Process(target=_chunk_child,
                              args=(chunk_job, str(root), str(staging), str(result_path), core,
                                    str(checkpoint) if checkpoint else None))
    process.start()
    process.join(7200)
    try:
        if process.is_alive():
            process.terminate()
            process.join(10)
            store.finish_attempt(run_id, attempt, "failed", exit_code=process.exitcode,
                                 failure_class="wall-timeout")
            return {"job_id": run_id, "status": "failed", "failure_class": "wall-timeout"}
        if process.exitcode != 0 or not result_path.is_file():
            details = json.loads(result_path.read_text()) if result_path.is_file() else {}
            failure = details.get("failure_class", "child-process-failure")
            store.finish_attempt(run_id, attempt, "failed", exit_code=process.exitcode,
                                 failure_class=failure, details=details)
            return {"job_id": run_id, "status": "failed", "failure_class": failure}
        details = json.loads(result_path.read_text())
        if not details.get("finite_state") or details.get("dangerous_neighbor_builds") not in {None, 0}:
            failure = "unstable-or-dangerous-state"
            store.finish_attempt(run_id, attempt, "failed", exit_code=0,
                                 failure_class=failure, details=details)
            return {"job_id": run_id, "status": "failed", "failure_class": failure}
        checkpoint_path = Path(details["checkpoint"])
        details["production_ps"] = production_ps
        details["checkpoint_sha256"] = sha256_file(checkpoint_path)
        result_path.write_text(json.dumps(details, indent=2, sort_keys=True) + "\n")
        for path in sorted(staging.iterdir()):
            if path.is_file():
                artifact = store.add_artifact(path, reservation_id=reservation)
                role = ("checkpoint" if path.suffix == ".restart" else
                        "thermo-chunk" if path.name.startswith("thermo-") else
                        "result" if path == result_path else "raw-evidence")
                store.attach_artifact(run_id, artifact["sha256"], role)
        store.finish_chunk_attempt(run_id, attempt, details)
        shutil.rmtree(staging)
        return {"job_id": run_id, "status": "chunk-complete", "production_ps": production_ps}
    finally:
        store.release_reservation(reservation)
        with store.connect() as db:
            db.execute("DELETE FROM worker_leases WHERE run_id=?", (run_id,))


def _recover_staged_chunks(store: Store, jobs: list[dict]) -> None:
    """Commit completed staging directories left by an interrupted controller."""
    job_ids = {job["id"] for job in jobs}
    for run_id in job_ids:
        for attempt_record in store.attempts_for_run(run_id):
            if attempt_record["status"] != "running":
                continue
            staging = Path(attempt_record["staging_path"])
            result_path = staging / "result.json"
            if not result_path.is_file():
                continue
            details = json.loads(result_path.read_text())
            checkpoint = Path(details.get("checkpoint", ""))
            if (not details.get("finite_state") or details.get("dangerous_neighbor_builds") not in {None, 0}
                    or not checkpoint.is_file() or not details.get("production_ps")):
                continue
            files = [path for path in staging.iterdir() if path.is_file()]
            reservation = store.reserve(run_id, max(8 * 1024 * 1024,
                                                    sum(path.stat().st_size for path in files) * 2))
            try:
                for path in sorted(files):
                    artifact = store.add_artifact(path, reservation_id=reservation)
                    role = ("checkpoint" if path.suffix == ".restart" else
                            "thermo-chunk" if path.name.startswith("thermo-") else
                            "result" if path == result_path else "raw-evidence")
                    store.attach_artifact(run_id, artifact["sha256"], role)
                store.finish_chunk_attempt(run_id, attempt_record["attempt"], details)
                shutil.rmtree(staging)
            finally:
                store.release_reservation(reservation)
                with store.connect() as db:
                    db.execute("DELETE FROM worker_leases WHERE run_id=?", (run_id,))


def _chunk_child(job: dict, root: str, staging: str, result_path: str, core: int,
                 checkpoint: str | None) -> None:
    path = Path(result_path)
    try:
        if hasattr(os, "sched_setaffinity"):
            os.sched_setaffinity(0, {core})
        backend = LammpsBackend(Path(root), Path(staging))
        try:
            result = backend.run(job, checkpoint=Path(checkpoint) if checkpoint else None)
        finally:
            backend.close()
        usage = resource.getrusage(resource.RUSAGE_SELF)
        result.update({"job_id": job["id"], "cpu_affinity": sorted(os.sched_getaffinity(0)),
                       "peak_rss_bytes": int(usage.ru_maxrss * 1024)})
        path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    except BaseException as exc:
        path.write_text(json.dumps({"failure_class": "runtime-error", "error": str(exc),
                                    "traceback": traceback.format_exc()}))
        raise


def _replica_estimate(store: Store, run_id: str) -> dict:
    values = []
    for artifact in store.artifacts_for_run(run_id, "thermo-chunk"):
        with Path(artifact["path"]).open() as stream:
            values.extend(float(json.loads(line)["pressure_bar"]) for line in stream if line.strip())
    estimate = correlated_estimate(values).as_dict()
    estimate["samples"] = len(values)
    return estimate
