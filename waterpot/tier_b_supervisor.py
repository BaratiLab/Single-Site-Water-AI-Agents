"""Restartable, four-worker execution of one initial c35 Tier B plan."""
from __future__ import annotations

import fcntl
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Mapping

from .optimization import OptimizationRegistry, SearchController, canonical_json, content_hash
from .optimization_launch import _load_candidate_artifacts
from .runtime import physical_cores
from .store import Store, sha256_file
from .tier_b import (assess_tier_b, reserve_tier_b_continuation,
                     run_tier_b, tier_b_initial_reservation_ps)
from .tier_b_analysis import analyze_tier_b_job
from .tier_b_execution import (register_tier_b_execution_plan, run_tier_b_job,
                               register_tier_b_extension_plan, tier_b_execution_plan,
                               tier_b_extension_plan, SUPPORTED_EXECUTION_PROTOCOLS)


class TierBInitialSupervisor:
    """Execute and analyze the frozen 39-job initial screen for one evaluation."""

    def __init__(self, registry: OptimizationRegistry, store: Store, *, root: Path,
                 evaluation_id: str, maximum_workers: int = 4,
                 job_executor: Callable[..., dict] = run_tier_b_job,
                 analyzer: Callable[..., dict] = analyze_tier_b_job,
                 core_provider: Callable[[], list[int]] = physical_cores):
        if maximum_workers < 1 or maximum_workers > 8:
            raise ValueError("Tier B supervisor requires one to eight workers")
        self.registry, self.store, self.root = registry, store, Path(root)
        self.evaluation_id = str(evaluation_id)
        self.maximum_workers = int(maximum_workers)
        self.job_executor, self.analyzer = job_executor, analyzer
        self.core_provider = core_provider
        self.lock_path = registry.path.parent / "tier-b-initial-supervisor.lock"
        self.evaluation = self._evaluation()
        _, profile, _ = _load_candidate_artifacts(
            registry, self.evaluation["candidate_id"], self.root)
        self.plan = tier_b_execution_plan(
            self.evaluation_id, self.evaluation["candidate_id"], profile)
        if self.maximum_workers > int(self.plan["maximum_concurrent_jobs"]):
            raise ValueError("worker count exceeds the execution protocol")
        required = tier_b_initial_reservation_ps(
            [job["logical_job"] for job in self.plan["jobs"]])
        if float(self.evaluation["reserved_ps"]) < required:
            raise RuntimeError("Tier B evaluation does not cover the frozen initial MD plan")

    def _evaluation(self) -> dict:
        with self.registry.connect() as db:
            row = db.execute(
                "SELECT id,candidate_id,tier,status,phase,generation,reserved_ps,used_ps "
                "FROM evaluations WHERE id=?", (self.evaluation_id,)).fetchone()
        if row is None:
            raise KeyError(self.evaluation_id)
        value = dict(row)
        if value["tier"] != "B" or value["status"] != "queued":
            raise ValueError("initial Tier B execution requires a queued Tier B evaluation")
        return value

    def prepare(self) -> dict:
        registration = register_tier_b_execution_plan(self.store, self.plan)
        return {**registration, "reserved_ps": float(self.evaluation["reserved_ps"]),
                "required_initial_ps": tier_b_initial_reservation_ps(
                    [job["logical_job"] for job in self.plan["jobs"]])}

    def _analyzed(self, run_id: str) -> bool:
        return bool(self.store.artifacts_for_run(run_id, "tier-b-analysis"))

    def active_jobs(self) -> list[dict]:
        return list(self.plan["jobs"])

    def progress(self) -> dict:
        counts = {status: 0 for status in
                  ("planned", "running", "interrupted", "failed", "complete", "inconclusive")}
        analyzed = 0
        attempts = 0
        active_jobs = self.active_jobs()
        for job in active_jobs:
            run = self.store.get_run(job["id"])
            counts.setdefault(run["status"], 0)
            counts[run["status"]] += 1
            analyzed += int(self._analyzed(job["id"]))
            attempts += len(self.store.attempts_for_run(job["id"]))
        return {"evaluation_id": self.evaluation_id,
                "candidate_id": self.evaluation["candidate_id"],
                "plan_sha256": self.plan["plan_sha256"], "jobs": len(active_jobs),
                "run_status": counts, "analyzed": analyzed, "attempts": attempts,
                "ready_for_assessment": analyzed == len(active_jobs),
                "artifact_usage_bytes": self.store.usage_bytes()}

    def _analyze_completed(self) -> list[str]:
        completed = []
        for job in self.active_jobs():
            if self.store.get_run(job["id"])["status"] == "complete" and not self._analyzed(job["id"]):
                self.analyzer(self.store, job["id"], self.root)
                completed.append(job["id"])
        return completed

    def _resumable(self, run_id: str) -> bool:
        attempts = self.store.attempts_for_run(run_id)
        return bool(attempts and attempts[-1]["details"].get("resume_allowed")
                    and len(attempts) < 3)

    def _eligible_jobs(self) -> list[dict]:
        eligible = []
        for job in self.active_jobs():
            status = self.store.get_run(job["id"])["status"]
            if status in {"planned", "interrupted"} or (status == "failed" and self._resumable(job["id"])):
                eligible.append(job)
        return eligible

    def _cores(self) -> list[int]:
        available = self.core_provider()
        if len(available) < self.maximum_workers:
            raise RuntimeError("Tier B supervisor lacks distinct physical cores")
        # Keep housekeeping-heavy low-numbered cores free when the host permits.
        offset = 4 if len(available) >= self.maximum_workers + 4 else 0
        return available[offset:offset + self.maximum_workers]

    def _run_wave(self) -> list[dict]:
        jobs = self._eligible_jobs()[:self.maximum_workers]
        if not jobs:
            return []
        cores = self._cores()[:len(jobs)]
        with ThreadPoolExecutor(max_workers=len(jobs), thread_name_prefix="tier-b") as pool:
            futures = [pool.submit(self.job_executor, self.store, job["id"], self.root,
                                   core=cores[index])
                       for index, job in enumerate(jobs)]
            return [future.result() for future in futures]

    def _terminal_failure(self) -> dict | None:
        failures = []
        for job in self.active_jobs():
            run = self.store.get_run(job["id"])
            if run["status"] != "failed":
                continue
            attempts = self.store.attempts_for_run(job["id"])
            latest = attempts[-1] if attempts else {"failure_class": run.get("failure"), "details": {}}
            if not latest["details"].get("resume_allowed") or len(attempts) >= 3:
                failures.append({"job_id": job["id"],
                                 "failure_class": latest.get("failure_class"),
                                 "attempts": len(attempts),
                                 "resumable": bool(latest["details"].get("resume_allowed"))})
        if not failures:
            return None
        return {"status": "initial-failed", "failures": failures, "progress": self.progress()}

    def _run_locked(self, maximum_cycles: int) -> dict:
        preparation = self.prepare()
        for cycle in range(1, maximum_cycles + 1):
            if self.store.usage_bytes() > self.store.cap_bytes:
                raise RuntimeError("artifact cap exceeded before Tier B supervisor cycle")
            self.store.recover_expired_leases()
            analyzed = self._analyze_completed()
            progress = self.progress()
            if progress["ready_for_assessment"]:
                return {"status": "initial-complete", "cycles": cycle,
                        "preparation": preparation, "progress": progress}
            failure = self._terminal_failure()
            if failure is not None:
                return {**failure, "cycles": cycle, "preparation": preparation}
            results = self._run_wave()
            if not results and not analyzed:
                running = progress["run_status"].get("running", 0)
                if running:
                    return {"status": "waiting-active-workers", "cycles": cycle,
                            "preparation": preparation, "progress": progress}
                raise RuntimeError("Tier B supervisor made no progress with an incomplete plan")
        raise RuntimeError("Tier B supervisor maximum cycle count reached")

    def run(self, *, maximum_cycles: int = 100) -> dict:
        if maximum_cycles < 1:
            raise ValueError("maximum_cycles must be positive")
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("another Tier B supervisor holds the campaign lock") from exc
            try:
                return self._run_locked(maximum_cycles)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


class TierBAdaptiveSupervisor(TierBInitialSupervisor):
    """Run the initial plan and deterministic 200 ps continuations to a disposition."""

    def __init__(self, *args, finalist: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.finalist = bool(finalist)
        self.controller = SearchController(self.registry)

    def active_jobs(self) -> list[dict]:
        initial = {job["logical_job_id"]: job for job in self.plan["jobs"]}
        candidates = {logical_id: [job] for logical_id, job in initial.items()}
        for run in self.store.list_runs():
            logical_id = run.get("logical_job_id")
            if (run.get("evaluation_id") == self.evaluation_id
                    and logical_id in candidates
                    and run.get("protocol") in SUPPORTED_EXECUTION_PROTOCOLS):
                candidates[logical_id].append(run)
        selected = {}
        for logical_id, runs in candidates.items():
            unique = {run["id"]: run for run in runs}
            selected[logical_id] = max(
                unique.values(),
                key=lambda run: (float(run["production_ps"]), int(run.get("extension_round", 0)), run["id"]))
        return [selected[job["logical_job_id"]] for job in self.plan["jobs"]]

    def _analysis_result(self, job: Mapping[str, object]) -> dict:
        matches = []
        for artifact in self.store.artifacts_for_run(str(job["id"]), "tier-b-analysis"):
            path = Path(artifact["path"])
            if not path.is_file() or sha256_file(path) != artifact["sha256"]:
                raise RuntimeError("Tier B analysis artifact is missing or corrupt")
            value = json.loads(path.read_text())
            if (value.get("kind") == "c35-tier-b-replica-analysis"
                    and value.get("run_id") == job["id"]
                    and float(value.get("production_ps", -1)) == float(job["production_ps"])):
                matches.append(value)
        if len(matches) != 1:
            raise RuntimeError("current Tier B run does not have exactly one analysis result")
        value = matches[0]
        return {"production_ps": value["production_ps"],
                "integrated_ps": value["integrated_ps"],
                "observables": value["observables"],
                "safety_failure": bool(value.get("safety_failure", False)),
                "dangerous_neighbor_build": bool(value.get("dangerous_neighbor_build", False))}

    def results(self) -> dict[str, dict]:
        return {str(job["logical_job_id"]): self._analysis_result(job)
                for job in self.active_jobs()}

    def _register_extension(self, assessment: Mapping[str, object]) -> dict:
        total, reservation_reused = reserve_tier_b_continuation(
            self.controller, self.evaluation_id, assessment)
        current = {str(job["logical_job_id"]): job for job in self.active_jobs()}
        plan = tier_b_extension_plan(
            self.evaluation_id, self.evaluation["candidate_id"], current,
            assessment["actions"])
        registration = register_tier_b_extension_plan(self.store, plan)
        return {"reservation_total_ps": total, "reservation_reused": reservation_reused,
                "plan": registration}

    def _run_locked(self, maximum_cycles: int) -> dict:
        preparation = self.prepare()
        extensions = []
        logical_jobs = [job["logical_job"] for job in self.plan["jobs"]]
        for cycle in range(1, maximum_cycles + 1):
            if self.store.usage_bytes() > self.store.cap_bytes:
                raise RuntimeError("artifact cap exceeded before adaptive Tier B cycle")
            self.store.recover_expired_leases()
            analyzed = self._analyze_completed()
            failure = self._terminal_failure()
            if failure is not None:
                return {"status": "adaptive-failed", "cycles": cycle,
                        "preparation": preparation, "extensions": extensions,
                        "failures": failure["failures"], "progress": failure["progress"]}
            progress = self.progress()
            if progress["ready_for_assessment"]:
                results = self.results()
                assessment = assess_tier_b(
                    logical_jobs, results, finalist=self.finalist)
                if assessment["disposition"] in {"complete", "rejected", "inconclusive"}:
                    return {"status": f"adaptive-{assessment['disposition']}",
                            "cycles": cycle, "preparation": preparation,
                            "extensions": extensions, "assessment": assessment,
                            "results": results, "progress": progress}
                if assessment["disposition"] != "extend":
                    raise RuntimeError("complete initial Tier B evidence requested an unexpected action")
                extensions.append(self._register_extension(assessment))
                continue
            executed = self._run_wave()
            if not executed and not analyzed:
                if progress["run_status"].get("running", 0):
                    return {"status": "waiting-active-workers", "cycles": cycle,
                            "preparation": preparation, "extensions": extensions,
                            "progress": progress}
                raise RuntimeError("adaptive Tier B supervisor made no progress")
        raise RuntimeError("adaptive Tier B supervisor maximum cycle count reached")


def _logical_used_ps(supervisor: TierBAdaptiveSupervisor) -> float:
    used = 0.0
    for job in supervisor.active_jobs():
        status = supervisor.store.get_run(job["id"])["status"]
        if status == "complete":
            used += float(job["equilibration_ps"]) + float(job["production_ps"])
            continue
        attempts = supervisor.store.attempts_for_run(job["id"])
        if status == "failed" and attempts:
            step = float(attempts[-1]["details"].get("checkpoint_step", 0.0))
            if step > 0:
                used += float(job["equilibration_ps"]) + step * float(job["timestep_fs"]) / 1000.0
    return used


def _persist_supervisor_report(supervisor: TierBAdaptiveSupervisor,
                               outcome: Mapping[str, object]) -> dict:
    active = supervisor.active_jobs()
    report = {"schema_version": 1, "kind": "c35-tier-b-supervisor-report",
              "evaluation_id": supervisor.evaluation_id,
              "candidate_id": supervisor.evaluation["candidate_id"],
              "initial_plan_sha256": supervisor.plan["plan_sha256"],
              "status": outcome["status"],
              "active_runs": [{"logical_job_id": job["logical_job_id"], "run_id": job["id"],
                               "production_ps": float(job["production_ps"])} for job in active],
              "assessment": outcome.get("assessment"), "results": outcome.get("results"),
              "failures": outcome.get("failures", []),
              "logical_used_ps": _logical_used_ps(supervisor)}
    report["report_sha256"] = content_hash(report)
    supervisor.store.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tier-b-supervisor-", dir=supervisor.store.root) as temporary:
        path = Path(temporary) / "supervisor-report.json"
        path.write_bytes(canonical_json(report) + b"\n")
        artifact = supervisor.store.add_artifact(path)
    supervisor.registry.record_evaluation_artifact(
        supervisor.evaluation_id, "tier-b-supervisor-report", artifact)
    return {"report": report, "artifact": artifact}


def finalize_tier_b_outcome(supervisor: TierBAdaptiveSupervisor,
                            outcome: Mapping[str, object]) -> dict:
    """Persist terminal supervisor evidence and sign the Tier B disposition."""
    status = str(outcome.get("status"))
    terminal = {"adaptive-complete", "adaptive-rejected", "adaptive-inconclusive",
                "adaptive-failed"}
    if status not in terminal:
        raise ValueError("Tier B supervisor outcome is not terminal")
    persisted = _persist_supervisor_report(supervisor, outcome)
    if status != "adaptive-failed":
        finalized = run_tier_b(
            supervisor.controller, supervisor.evaluation_id,
            supervisor.evaluation["candidate_id"],
            [job["logical_job"] for job in supervisor.plan["jobs"]], outcome["results"],
            store=supervisor.store, finalist=supervisor.finalist)
        return {"status": "finalized", "disposition": finalized["signed_metric"]["status"],
                "supervisor_report": persisted, "tier_b": finalized}

    safety_classes = {"nonfinite-state", "dangerous-neighbor-build", "unsafe-temperature"}
    failures = list(outcome.get("failures", []))
    safety_failure = any(item.get("failure_class") in safety_classes for item in failures)
    used = _logical_used_ps(supervisor)
    signed = supervisor.controller.record_tier_b(
        supervisor.evaluation_id, False, {}, used_ps=used,
        evaluator="c35-tier-b-execution-failure-v1", safety_failure=safety_failure,
        inconclusive=not safety_failure)
    return {"status": "finalized", "disposition": signed["status"],
            "supervisor_report": persisted, "signed_metric": signed}

    def run(self, *, maximum_cycles: int = 250) -> dict:
        # The worst case is nine 200 ps extension rounds for all 39 replicas;
        # 250 cycles leaves deterministic headroom while retaining a hard stop.
        return super().run(maximum_cycles=maximum_cycles)
