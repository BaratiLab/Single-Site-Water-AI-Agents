"""Activated, restartable execution of the initial matched ML-BOP benchmark."""
from __future__ import annotations

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Mapping

from .mlbop_benchmark import (_runtime_job, load_mlbop_scientific_protocol)
from .optimization import content_hash
from .profile import load_execution_profile
from .runtime import physical_cores
from .source_identity import mlbop_active_implementation_manifest
from .store import Store, sha256_file
from .tier_b import assess_tier_b, tier_b_jobs
from .tier_b_analysis import analyze_tier_b_job
from .tier_b_execution import run_tier_b_job


ROOT = Path(__file__).resolve().parents[1]
EXECUTION_PROTOCOL_PATH = ROOT / "protocols/c35-mlbop-execution-v3.json"
EXECUTION_PROFILE_PATH = ROOT / "protocols/execution-mlbop-v2.json"
ACTIVE_SELECTION_PATH = ROOT / "protocols/c35-mlbop-active-v1.json"
ACTIVE_EXECUTION_PROTOCOL = "c35-mlbop-execution-v3"


def load_active_execution_protocol(path: Path = EXECUTION_PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    if (protocol.get("kind") != "c35-physical-model-comparator-execution-protocol"
            or protocol.get("name") != ACTIVE_EXECUTION_PROTOCOL
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != "benchmark"
            or protocol.get("production_matrix_authorized") is not True
            or protocol.get("qualification", {}).get("status") != "passed"):
        raise ValueError("invalid active ML-BOP execution protocol")
    return protocol


def load_active_execution_profile(path: Path = EXECUTION_PROFILE_PATH) -> dict:
    profile = load_execution_profile(path)
    qualification = profile.get("qualification", {})
    if (profile.get("name") != "mlbop-serial-python-v2"
            or profile["system"].get("units") != "metal"
            or profile["model"].get("pair_style") != "tersoff"
            or profile["model"].get("plugin") is not None
            or qualification.get("status") != "passed"
            or qualification.get("production_executable") is not True):
        raise ValueError("invalid active ML-BOP execution profile")
    return profile


def _validate_active_selection(scientific: Mapping[str, object], execution: Mapping[str, object],
                               profile: Mapping[str, object]) -> dict:
    selection = json.loads(ACTIVE_SELECTION_PATH.read_text())
    constraints = selection.get("constraints", {})
    if (selection.get("kind") != "c35-mlbop-active-protocol-selection"
            or selection.get("scope") != "matched-physical-model-benchmark-only"
            or selection.get("active_execution_protocol", {}).get("canonical_sha256") != content_hash(execution)
            or selection.get("active_execution_profile", {}).get("canonical_sha256") != profile["sha256"]
            or selection.get("scientific_protocol", {}).get("canonical_sha256") != content_hash(scientific)
            or selection.get("qualification", {}).get("status") != "passed"
            or selection.get("authorization", {}).get("explicit_user_permission") is not True
            or constraints.get("registry_namespace") != "benchmark"
            or constraints.get("coefficient_campaign_accounting_forbidden") is not True
            or constraints.get("symbolic_unlock_accounting_forbidden") is not True
            or constraints.get("signed_candidate_evaluations_immutable") is not True
            or constraints.get("adaptive_extensions_not_yet_authorized") is not True):
        raise ValueError("invalid active ML-BOP selection manifest")
    return selection


def mlbop_active_plan(benchmark_id: str = "c35-mlbop-matched-v1") -> dict:
    scientific = load_mlbop_scientific_protocol()
    execution = load_active_execution_protocol()
    profile = load_active_execution_profile()
    selection = _validate_active_selection(scientific, execution, profile)
    implementation = mlbop_active_implementation_manifest(ROOT)
    logical = tier_b_jobs("mlbop", scientific)
    jobs = []
    for logical_job in logical:
        job = _runtime_job(logical_job, benchmark_id, scientific, execution, profile, implementation)
        job.update({"conditional_on_qualification": False,
                    "qualification_status": "passed", "status": "planned"})
        jobs.append(job)
    if len(jobs) != 39 or len({job["id"] for job in jobs}) != 39:
        raise ValueError("active ML-BOP plan must contain 39 unique jobs")
    plan = {"schema_version": 1, "kind": "c35-mlbop-active-execution-plan",
            "benchmark_id": benchmark_id, "campaign_namespace": "benchmark",
            "qualification_status": "passed", "production_executable": True,
            "scientific_protocol_sha256": content_hash(scientific),
            "execution_protocol_sha256": content_hash(execution),
            "execution_profile_sha256": profile["sha256"],
            "active_selection_sha256": content_hash(selection),
            "implementation": implementation,
            "maximum_concurrent_jobs": execution["maximum_concurrent_jobs"],
            "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def register_active_plan(store: Store, plan: Mapping[str, object]) -> dict:
    if store.namespace != "benchmark":
        raise ValueError("active ML-BOP plan requires the isolated benchmark namespace")
    if (plan.get("kind") != "c35-mlbop-active-execution-plan"
            or plan.get("campaign_namespace") != "benchmark"
            or plan.get("qualification_status") != "passed"
            or plan.get("production_executable") is not True):
        raise ValueError("invalid active ML-BOP plan")
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    if plan.get("plan_sha256") != expected:
        raise ValueError("active ML-BOP plan hash mismatch")
    if any(job.get("conditional_on_qualification") is not False
           or job.get("campaign_namespace") != "benchmark"
           or job.get("counts_toward_coefficient_tier_b") is not False
           or job.get("counts_toward_symbolic_unlock") is not False
           for job in plan["jobs"]):
        raise ValueError("active ML-BOP job escaped its accounting boundary")
    digest, reused = store.import_plan(dict(plan), path="<active-mlbop-benchmark-planner>")
    return {"plan_sha256": digest, "reused": reused, "jobs": len(plan["jobs"]),
            "namespace": store.namespace, "production_executable": True}


class MLBOPInitialSupervisor:
    """Run and analyze exactly the authorized 39-job initial matrix."""

    def __init__(self, store: Store, *, root: Path, maximum_workers: int = 8,
                 job_executor: Callable[..., dict] = run_tier_b_job,
                 analyzer: Callable[..., dict] = analyze_tier_b_job,
                 core_provider: Callable[[], list[int]] = physical_cores):
        if store.namespace != "benchmark":
            raise ValueError("ML-BOP supervisor requires the benchmark namespace")
        if maximum_workers < 1 or maximum_workers > 8:
            raise ValueError("ML-BOP supervisor requires one to eight workers")
        self.store, self.root = store, Path(root)
        self.maximum_workers = int(maximum_workers)
        self.job_executor, self.analyzer = job_executor, analyzer
        self.core_provider = core_provider
        self.scientific = load_mlbop_scientific_protocol()
        self.plan = mlbop_active_plan()

    def prepare(self) -> dict:
        return register_active_plan(self.store, self.plan)

    def _analyzed(self, run_id: str) -> bool:
        return bool(self.store.artifacts_for_run(run_id, "tier-b-analysis"))

    def progress(self) -> dict:
        counts, analyzed, attempts = {}, 0, 0
        for job in self.plan["jobs"]:
            run = self.store.get_run(job["id"])
            counts[run["status"]] = counts.get(run["status"], 0) + 1
            analyzed += int(self._analyzed(job["id"]))
            attempts += len(self.store.attempts_for_run(job["id"]))
        return {"benchmark_id": self.plan["benchmark_id"], "plan_sha256": self.plan["plan_sha256"],
                "jobs": len(self.plan["jobs"]), "run_status": counts, "analyzed": analyzed,
                "attempts": attempts, "ready_for_assessment": analyzed == len(self.plan["jobs"]),
                "artifact_usage_bytes": self.store.usage_bytes()}

    def _analyze_completed(self) -> list[str]:
        analyzed = []
        for job in self.plan["jobs"]:
            if self.store.get_run(job["id"])["status"] == "complete" and not self._analyzed(job["id"]):
                self.analyzer(self.store, job["id"], self.root,
                              scientific_protocol=self.scientific)
                analyzed.append(job["id"])
        return analyzed

    def _eligible(self) -> list[dict]:
        result = []
        for job in self.plan["jobs"]:
            run = self.store.get_run(job["id"])
            attempts = self.store.attempts_for_run(job["id"])
            resumable = (run["status"] == "failed" and attempts
                         and attempts[-1]["details"].get("resume_allowed")
                         and len(attempts) < 3)
            if run["status"] in {"planned", "interrupted"} or resumable:
                result.append(job)
        return result

    def _terminal_failures(self) -> list[dict]:
        failures = []
        for job in self.plan["jobs"]:
            run = self.store.get_run(job["id"])
            if run["status"] != "failed":
                continue
            attempts = self.store.attempts_for_run(job["id"])
            latest = attempts[-1] if attempts else {"failure_class": run.get("failure"), "details": {}}
            if not latest["details"].get("resume_allowed") or len(attempts) >= 3:
                failures.append({"job_id": job["id"], "failure_class": latest.get("failure_class"),
                                 "attempts": len(attempts)})
        return failures

    def _cores(self) -> list[int]:
        cores = self.core_provider()
        if len(cores) < self.maximum_workers:
            raise RuntimeError("ML-BOP supervisor lacks distinct physical cores")
        offset = 4 if len(cores) >= self.maximum_workers + 4 else 0
        return cores[offset:offset + self.maximum_workers]

    def _run_wave(self) -> list[dict]:
        jobs = self._eligible()[:self.maximum_workers]
        if not jobs:
            return []
        cores = self._cores()[:len(jobs)]
        with ThreadPoolExecutor(max_workers=len(jobs), thread_name_prefix="mlbop") as pool:
            futures = [pool.submit(self.job_executor, self.store, job["id"], self.root,
                                   core=cores[index]) for index, job in enumerate(jobs)]
            return [future.result() for future in futures]

    def _analysis_result(self, job: Mapping[str, object]) -> dict:
        matches = []
        for artifact in self.store.artifacts_for_run(str(job["id"]), "tier-b-analysis"):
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

    def results(self) -> dict[str, dict]:
        return {str(job["logical_job_id"]): self._analysis_result(job)
                for job in self.plan["jobs"]}

    def run(self, *, maximum_cycles: int = 100) -> dict:
        preparation = self.prepare()
        for cycle in range(1, maximum_cycles + 1):
            self.store.recover_expired_leases()
            analyzed = self._analyze_completed()
            progress = self.progress()
            failures = self._terminal_failures()
            if failures:
                return {"status": "initial-failed", "cycles": cycle,
                        "preparation": preparation, "failures": failures, "progress": progress}
            if progress["ready_for_assessment"]:
                results = self.results()
                assessment = assess_tier_b(
                    [job["logical_job"] for job in self.plan["jobs"]], results,
                    protocol=self.scientific)
                return {"status": "initial-complete", "cycles": cycle,
                        "preparation": preparation, "assessment": assessment,
                        "results": results, "progress": progress}
            executed = self._run_wave()
            if not executed and not analyzed:
                raise RuntimeError("ML-BOP supervisor made no progress")
        raise RuntimeError("ML-BOP supervisor maximum cycle count reached")
