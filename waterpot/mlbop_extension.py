"""Authorized first adaptive extension round for the matched ML-BOP benchmark."""
from __future__ import annotations

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Mapping

from .mlbop_benchmark import load_mlbop_scientific_protocol
from .optimization import content_hash
from .runtime import physical_cores
from .source_identity import mlbop_extension_implementation_manifest
from .store import Store, sha256_file
from .tier_b import assess_tier_b
from .tier_b_analysis import analyze_tier_b_job
from .tier_b_execution import run_tier_b_job


ROOT = Path(__file__).resolve().parents[1]
EXECUTION_PROTOCOL_PATH = ROOT / "protocols/c35-mlbop-execution-v4.json"
AUTHORIZATION_PATH = ROOT / "protocols/c35-mlbop-extension-active-v1.json"
EXECUTION_PROTOCOL = "c35-mlbop-execution-v4"
PARENT_PROTOCOL = "c35-mlbop-execution-v3"


def load_extension_protocol(path: Path = EXECUTION_PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    boundary = protocol.get("planning_boundary", {})
    if (protocol.get("kind") != "c35-physical-model-comparator-execution-protocol"
            or protocol.get("name") != EXECUTION_PROTOCOL
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != "benchmark"
            or protocol.get("extension_round_authorized") != 1
            or protocol.get("production_matrix_authorized") is not False
            or boundary.get("extension_jobs") != 39
            or boundary.get("additional_production_ps") != 7800.0
            or boundary.get("additional_equilibration_ps") != 0.0
            or boundary.get("later_extensions_require_separate_decision") is not True):
        raise ValueError("invalid ML-BOP extension execution protocol")
    return protocol


def load_extension_authorization(execution: Mapping[str, object]) -> dict:
    authorization = json.loads(AUTHORIZATION_PATH.read_text())
    constraints = authorization.get("constraints", {})
    if (authorization.get("kind") != "c35-mlbop-extension-authorization"
            or authorization.get("scope") != "first-adaptive-extension-round-only"
            or authorization.get("execution_protocol", {}).get("canonical_sha256")
            != content_hash(execution)
            or authorization.get("authorization", {}).get("explicit_user_permission") is not True
            or authorization.get("authorization", {}).get("authorized_extension_round") != 1
            or constraints.get("registry_namespace") != "benchmark"
            or constraints.get("coefficient_campaign_accounting_forbidden") is not True
            or constraints.get("symbolic_unlock_accounting_forbidden") is not True
            or constraints.get("signed_candidate_evaluations_immutable") is not True
            or constraints.get("later_extensions_not_authorized") is not True):
        raise ValueError("invalid ML-BOP extension authorization")
    return authorization


def _analysis_result(store: Store, job: Mapping[str, object]) -> dict:
    matches = []
    for artifact in store.artifacts_for_run(str(job["id"]), "tier-b-analysis"):
        path = Path(artifact["path"])
        if not path.is_file() or sha256_file(path) != artifact["sha256"]:
            raise RuntimeError("ML-BOP analysis artifact is missing or corrupt")
        value = json.loads(path.read_text())
        if value.get("run_id") == job["id"]:
            matches.append(value)
    if len(matches) != 1:
        raise RuntimeError("ML-BOP run does not have exactly one analysis result")
    value = matches[0]
    return {"production_ps": value["production_ps"], "integrated_ps": value["integrated_ps"],
            "observables": value["observables"], "safety_failure": False,
            "dangerous_neighbor_build": False}


def _initial_runs(store: Store) -> list[dict]:
    runs = sorted((run for run in store.list_runs()
                   if run.get("protocol") == PARENT_PROTOCOL
                   and run.get("benchmark_id") == "c35-mlbop-matched-v1"),
                  key=lambda run: str(run["logical_job_id"]))
    if (len(runs) != 39 or any(run.get("status") != "complete" for run in runs)
            or len({run["logical_job_id"] for run in runs}) != 39):
        raise ValueError("extension requires 39 complete initial ML-BOP jobs")
    return runs


def mlbop_extension_plan(store: Store) -> dict:
    if store.namespace != "benchmark":
        raise ValueError("ML-BOP extension requires the isolated benchmark namespace")
    scientific = load_mlbop_scientific_protocol()
    execution = load_extension_protocol()
    authorization = load_extension_authorization(execution)
    implementation = mlbop_extension_implementation_manifest(ROOT)
    parents = _initial_runs(store)
    initial_results = {str(parent["logical_job_id"]): _analysis_result(store, parent)
                       for parent in parents}
    logical_jobs = [parent["logical_job"] for parent in parents]
    assessment = assess_tier_b(logical_jobs, initial_results, protocol=scientific)
    if (assessment.get("disposition") != "extend" or len(assessment.get("actions", [])) != 39
            or assessment.get("additional_reservation_ps") != 7800.0):
        raise ValueError("initial ML-BOP assessment does not authorize the frozen extension")
    parents_by_logical = {str(parent["logical_job_id"]): parent for parent in parents}
    jobs = []
    excluded = {"id", "status", "failure", "checkpoint_sha256", "plan_sha256",
                "parent_run_id", "requires", "required_dependency_status",
                "extension_round", "extension_request"}
    for action in assessment["actions"]:
        parent = parents_by_logical[str(action["job_id"])]
        identity = {"benchmark_id": parent["benchmark_id"],
                    "logical_job_id": parent["logical_job_id"],
                    "parent_run_id": parent["id"], "extension_round": 1,
                    "target_production_ps": action["target_production_ps"],
                    "execution_protocol_sha256": content_hash(execution),
                    "implementation_sha256": implementation["sha256"]}
        job = {key: copy.deepcopy(value) for key, value in parent.items() if key not in excluded}
        job.update({"id": content_hash(identity), "status": "planned",
                    "protocol": EXECUTION_PROTOCOL,
                    "execution_protocol_sha256": content_hash(execution),
                    "implementation_sha256": implementation["sha256"],
                    "implementation_files": copy.deepcopy(implementation["files"]),
                    "parent_run_id": parent["id"], "requires": [parent["id"]],
                    "required_dependency_status": "complete", "extension_round": 1,
                    "extension_request": copy.deepcopy(action),
                    "production_ps": float(action["target_production_ps"]),
                    "maximum_concurrent_jobs": int(execution["maximum_concurrent_jobs"]),
                    "maximum_wall_seconds": int(execution["maximum_wall_seconds"]),
                    "estimated_artifact_bytes": int(execution["estimated_artifact_bytes_per_job"])})
        jobs.append(job)
    if len(jobs) != 39 or len({job["id"] for job in jobs}) != 39:
        raise ValueError("ML-BOP extension plan must contain 39 unique jobs")
    plan = {"schema_version": 1, "kind": "c35-mlbop-extension-execution-plan",
            "benchmark_id": "c35-mlbop-matched-v1", "campaign_namespace": "benchmark",
            "extension_round": 1, "parent_plan_sha256": execution["parent_plan_sha256"],
            "scientific_protocol_sha256": content_hash(scientific),
            "execution_protocol_sha256": content_hash(execution),
            "authorization_sha256": content_hash(authorization),
            "implementation": implementation, "additional_production_ps": 7800.0,
            "additional_equilibration_ps": 0.0,
            "maximum_concurrent_jobs": int(execution["maximum_concurrent_jobs"]), "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def register_extension_plan(store: Store, plan: Mapping[str, object]) -> dict:
    if store.namespace != "benchmark":
        raise ValueError("ML-BOP extension requires the isolated benchmark namespace")
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    if (plan.get("kind") != "c35-mlbop-extension-execution-plan"
            or plan.get("extension_round") != 1 or plan.get("plan_sha256") != expected
            or len(plan.get("jobs", [])) != 39
            or any(job.get("counts_toward_coefficient_tier_b") is not False
                   or job.get("counts_toward_symbolic_unlock") is not False
                   or job.get("extension_round") != 1
                   or float(job.get("production_ps", 0)) != 400.0
                   for job in plan["jobs"])):
        raise ValueError("invalid ML-BOP extension plan")
    digest, reused = store.import_plan(dict(plan), path="<mlbop-extension-round-1>")
    return {"plan_sha256": digest, "reused": reused, "jobs": 39,
            "additional_production_ps": 7800.0}


class MLBOPExtensionSupervisor:
    """Execute and analyze exactly the authorized first continuation round."""

    def __init__(self, store: Store, *, root: Path, maximum_workers: int = 8,
                 job_executor: Callable[..., dict] = run_tier_b_job,
                 analyzer: Callable[..., dict] = analyze_tier_b_job,
                 core_provider: Callable[[], list[int]] = physical_cores):
        if store.namespace != "benchmark" or not 1 <= maximum_workers <= 8:
            raise ValueError("invalid ML-BOP extension supervisor boundary")
        self.store, self.root = store, Path(root)
        self.maximum_workers = int(maximum_workers)
        self.job_executor, self.analyzer = job_executor, analyzer
        self.core_provider = core_provider
        self.scientific = load_mlbop_scientific_protocol()
        self.plan = mlbop_extension_plan(store)

    def prepare(self) -> dict:
        return register_extension_plan(self.store, self.plan)

    def _analyzed(self, run_id: str) -> bool:
        return bool(self.store.artifacts_for_run(run_id, "tier-b-analysis"))

    def progress(self) -> dict:
        total = len(self.plan["jobs"])
        counts, analyzed, attempts = {}, 0, 0
        for job in self.plan["jobs"]:
            run = self.store.get_run(job["id"])
            counts[run["status"]] = counts.get(run["status"], 0) + 1
            analyzed += int(self._analyzed(job["id"]))
            attempts += len(self.store.attempts_for_run(job["id"]))
        return {"jobs": total, "run_status": counts, "analyzed": analyzed, "attempts": attempts,
                "ready_for_assessment": analyzed == total,
                "artifact_usage_bytes": self.store.usage_bytes(),
                "plan_sha256": self.plan["plan_sha256"]}

    def _analyze_completed(self) -> int:
        count = 0
        for job in self.plan["jobs"]:
            if self.store.get_run(job["id"])["status"] == "complete" and not self._analyzed(job["id"]):
                self.analyzer(self.store, job["id"], self.root,
                              scientific_protocol=self.scientific)
                count += 1
        return count

    def _eligible(self) -> list[dict]:
        jobs = []
        for job in self.plan["jobs"]:
            run = self.store.get_run(job["id"])
            attempts = self.store.attempts_for_run(job["id"])
            resumable = (run["status"] == "failed" and attempts
                         and attempts[-1]["details"].get("resume_allowed") and len(attempts) < 3)
            if run["status"] in {"planned", "interrupted"} or resumable:
                jobs.append(job)
        return jobs

    def _terminal_failures(self) -> list[dict]:
        failures = []
        for job in self.plan["jobs"]:
            run = self.store.get_run(job["id"])
            if run["status"] != "failed":
                continue
            attempts = self.store.attempts_for_run(job["id"])
            latest = attempts[-1] if attempts else {"failure_class": run.get("failure"), "details": {}}
            if not latest["details"].get("resume_allowed") or len(attempts) >= 3:
                failures.append({"job_id": job["id"], "failure_class": latest.get("failure_class")})
        return failures

    def _run_wave(self) -> int:
        jobs = self._eligible()[:self.maximum_workers]
        if not jobs:
            return 0
        cores = self.core_provider()
        if len(cores) < len(jobs):
            raise RuntimeError("ML-BOP extension supervisor lacks distinct physical cores")
        offset = 4 if len(cores) >= len(jobs) + 4 else 0
        with ThreadPoolExecutor(max_workers=len(jobs), thread_name_prefix="mlbop-extension") as pool:
            futures = [pool.submit(self.job_executor, self.store, job["id"], self.root,
                                   core=cores[offset + index])
                       for index, job in enumerate(jobs)]
            for future in futures:
                future.result()
        return len(jobs)

    def results(self) -> dict[str, dict]:
        return {str(job["logical_job_id"]): _analysis_result(self.store, job)
                for job in self.plan["jobs"]}

    def assessment_jobs(self) -> list[dict]:
        return [job["logical_job"] for job in self.plan["jobs"]]

    def run(self, *, maximum_cycles: int = 100) -> dict:
        preparation = self.prepare()
        for cycle in range(1, maximum_cycles + 1):
            self.store.recover_expired_leases()
            analyzed = self._analyze_completed()
            progress = self.progress()
            failures = self._terminal_failures()
            if failures:
                return {"status": "extension-failed", "failures": failures,
                        "preparation": preparation, "progress": progress}
            if progress["ready_for_assessment"]:
                results = self.results()
                assessment = assess_tier_b(
                    self.assessment_jobs(), results,
                    protocol=self.scientific)
                return {"status": "extension-complete", "cycles": cycle,
                        "preparation": preparation, "assessment": assessment,
                        "results": results, "progress": progress}
            executed = self._run_wave()
            if not executed and not analyzed:
                raise RuntimeError("ML-BOP extension supervisor made no progress")
        raise RuntimeError("ML-BOP extension supervisor maximum cycle count reached")
