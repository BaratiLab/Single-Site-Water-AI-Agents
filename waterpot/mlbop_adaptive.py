"""Automatic, bounded adaptive continuation for the matched ML-BOP benchmark."""
from __future__ import annotations

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .mlbop_benchmark import load_mlbop_scientific_protocol
from .mlbop_extension import _analysis_result
from .optimization import content_hash
from .runtime import physical_cores
from .source_identity import mlbop_automatic_adaptive_implementation_manifest
from .store import Store
from .tier_b import assess_tier_b
from .tier_b_analysis import analyze_tier_b_job
from .tier_b_execution import run_tier_b_job


ROOT = Path(__file__).resolve().parents[1]
EXECUTION_PROTOCOL_PATH = ROOT / "protocols/c35-mlbop-execution-v6.json"
AUTHORIZATION_PATH = ROOT / "protocols/c35-mlbop-adaptive-active-v1.json"
EXECUTION_PROTOCOL = "c35-mlbop-execution-v6"
SOURCE_PROTOCOLS = {"c35-mlbop-execution-v3", "c35-mlbop-execution-v4",
                    "c35-mlbop-execution-v5", EXECUTION_PROTOCOL}


def load_automatic_protocol(path: Path = EXECUTION_PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    boundary = protocol.get("adaptive_boundary", {})
    if (protocol.get("name") != EXECUTION_PROTOCOL or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != "benchmark"
            or protocol.get("automatic_adaptive_authorized") is not True
            or protocol.get("starting_extension_round") != 3
            or protocol.get("maximum_extension_round") != 9
            or boundary.get("increment_ps") != 200.0
            or boundary.get("starting_production_ps") != 600.0
            or boundary.get("maximum_production_ps") != 2000.0
            or boundary.get("maximum_additional_production_ps") != 50400.0
            or boundary.get("additional_equilibration_ps") != 0.0
            or boundary.get("drop_resolved_groups") is not True
            or boundary.get("stop_when_all_gates_pass") is not True
            or boundary.get("stop_at_ceiling") is not True
            or boundary.get("allowed_purposes") != ["eos", "density"]
            or boundary.get("structure_extension_authorized") is not False):
        raise ValueError("invalid automatic ML-BOP execution protocol")
    return protocol


def load_automatic_authorization(execution: Mapping[str, object]) -> dict:
    authorization = json.loads(AUTHORIZATION_PATH.read_text())
    granted = authorization.get("authorization", {})
    constraints = authorization.get("constraints", {})
    if (authorization.get("kind") != "c35-mlbop-automatic-adaptive-authorization"
            or authorization.get("scope") != "automatic-adaptive-continuation-to-pass-or-ceiling"
            or authorization.get("execution_protocol", {}).get("canonical_sha256")
            != content_hash(execution)
            or granted.get("explicit_user_permission") is not True
            or granted.get("automatic_reassessment") is not True
            or granted.get("automatic_later_round_launch") is not True
            or granted.get("increment_ps") != 200.0
            or granted.get("maximum_production_ps") != 2000.0
            or constraints.get("registry_namespace") != "benchmark"
            or constraints.get("drop_resolved_groups") is not True
            or constraints.get("stop_at_pass_or_ceiling") is not True
            or constraints.get("structure_extensions_forbidden") is not True
            or constraints.get("coefficient_campaign_accounting_forbidden") is not True
            or constraints.get("symbolic_unlock_accounting_forbidden") is not True
            or constraints.get("signed_candidate_evaluations_immutable") is not True):
        raise ValueError("invalid automatic ML-BOP authorization")
    return authorization


def _latest_complete_runs(store: Store) -> list[dict]:
    by_logical: dict[str, dict] = {}
    for run in store.list_runs():
        if (run.get("protocol") not in SOURCE_PROTOCOLS or run.get("status") != "complete"
                or run.get("benchmark_id") != "c35-mlbop-matched-v1"):
            continue
        logical = str(run["logical_job_id"])
        previous = by_logical.get(logical)
        if previous is None or float(run["production_ps"]) > float(previous["production_ps"]):
            by_logical[logical] = run
    runs = sorted(by_logical.values(), key=lambda run: str(run["logical_job_id"]))
    if len(runs) != 39 or len({run["logical_job_id"] for run in runs}) != 39:
        raise ValueError("automatic ML-BOP continuation requires 39 complete logical jobs")
    return runs


def current_assessment(store: Store) -> tuple[list[dict], dict[str, dict], dict]:
    scientific = load_mlbop_scientific_protocol()
    runs = _latest_complete_runs(store)
    results = {str(run["logical_job_id"]): _analysis_result(store, run) for run in runs}
    assessment = assess_tier_b([run["logical_job"] for run in runs], results,
                               protocol=scientific)
    return runs, results, assessment


def automatic_extension_plan(store: Store, runs: Sequence[Mapping[str, object]],
                             assessment: Mapping[str, object]) -> dict:
    if store.namespace != "benchmark":
        raise ValueError("automatic ML-BOP continuation requires the benchmark namespace")
    execution = load_automatic_protocol()
    authorization = load_automatic_authorization(execution)
    implementation = mlbop_automatic_adaptive_implementation_manifest(ROOT)
    actions = list(assessment.get("actions", []))
    if assessment.get("disposition") != "extend" or not actions:
        raise ValueError("automatic extension plan requires an extend assessment")
    parents = {str(run["logical_job_id"]): run for run in runs}
    excluded = {"id", "status", "failure", "checkpoint_sha256", "plan_sha256",
                "parent_run_id", "requires", "required_dependency_status",
                "extension_round", "extension_request"}
    jobs = []
    for action in actions:
        parent = parents[str(action["job_id"])]
        target = float(action["target_production_ps"])
        round_number = int(round(target / 200.0)) - 1
        if (parent["purpose"] not in {"eos", "density"}
                or float(action["from_production_ps"]) != float(parent["production_ps"])
                or float(action["production_ps"]) != 200.0
                or not 3 <= round_number <= 9 or target > 2000.0):
            raise ValueError("adaptive action escaped the automatic authorization")
        identity = {"benchmark_id": parent["benchmark_id"],
                    "logical_job_id": parent["logical_job_id"], "parent_run_id": parent["id"],
                    "extension_round": round_number, "target_production_ps": target,
                    "execution_protocol_sha256": content_hash(execution),
                    "implementation_sha256": implementation["sha256"]}
        job = {key: copy.deepcopy(value) for key, value in parent.items() if key not in excluded}
        job.update({"id": content_hash(identity), "status": "planned",
                    "protocol": EXECUTION_PROTOCOL,
                    "execution_protocol_sha256": content_hash(execution),
                    "implementation_sha256": implementation["sha256"],
                    "implementation_files": copy.deepcopy(implementation["files"]),
                    "parent_run_id": parent["id"], "requires": [parent["id"]],
                    "required_dependency_status": "complete", "extension_round": round_number,
                    "extension_request": copy.deepcopy(action), "production_ps": target,
                    "maximum_concurrent_jobs": int(execution["maximum_concurrent_jobs"]),
                    "maximum_wall_seconds": int(execution["maximum_wall_seconds"]),
                    "estimated_artifact_bytes": int(execution["estimated_artifact_bytes_per_job"])})
        jobs.append(job)
    rounds = {job["extension_round"] for job in jobs}
    targets = {job["production_ps"] for job in jobs}
    if len(rounds) != 1 or len(targets) != 1 or len({job["id"] for job in jobs}) != len(jobs):
        raise ValueError("automatic ML-BOP round is not internally consistent")
    plan = {"schema_version": 1, "kind": "c35-mlbop-automatic-extension-plan",
            "benchmark_id": "c35-mlbop-matched-v1", "campaign_namespace": "benchmark",
            "extension_round": next(iter(rounds)), "target_production_ps": next(iter(targets)),
            "parent_plan_sha256": execution["parent_plan_sha256"],
            "scientific_protocol_sha256": content_hash(load_mlbop_scientific_protocol()),
            "execution_protocol_sha256": content_hash(execution),
            "authorization_sha256": content_hash(authorization), "implementation": implementation,
            "additional_production_ps": sum(float(action["reserve_ps"]) for action in actions),
            "additional_equilibration_ps": 0.0,
            "maximum_concurrent_jobs": int(execution["maximum_concurrent_jobs"]), "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def register_automatic_plan(store: Store, plan: Mapping[str, object]) -> dict:
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    if (store.namespace != "benchmark" or plan.get("kind") != "c35-mlbop-automatic-extension-plan"
            or plan.get("plan_sha256") != expected or not plan.get("jobs")
            or any(job.get("purpose") not in {"eos", "density"}
                   or job.get("protocol") != EXECUTION_PROTOCOL
                   or not 3 <= int(job.get("extension_round", -1)) <= 9
                   or float(job.get("production_ps", 0)) > 2000.0
                   for job in plan["jobs"])):
        raise ValueError("invalid automatic ML-BOP extension plan")
    digest, reused = store.import_plan(dict(plan), path="<mlbop-automatic-adaptive>")
    return {"plan_sha256": digest, "reused": reused, "jobs": len(plan["jobs"]),
            "extension_round": plan["extension_round"],
            "target_production_ps": plan["target_production_ps"],
            "additional_production_ps": plan["additional_production_ps"]}


class MLBOPAutomaticSupervisor:
    """Continue unresolved groups automatically until precision passes or reaches its ceiling."""

    def __init__(self, store: Store, *, root: Path, maximum_workers: int = 8,
                 job_executor: Callable[..., dict] = run_tier_b_job,
                 analyzer: Callable[..., dict] = analyze_tier_b_job,
                 core_provider: Callable[[], list[int]] = physical_cores):
        if store.namespace != "benchmark" or not 1 <= maximum_workers <= 8:
            raise ValueError("invalid automatic ML-BOP supervisor boundary")
        self.store, self.root = store, Path(root)
        self.maximum_workers = int(maximum_workers)
        self.job_executor, self.analyzer = job_executor, analyzer
        self.core_provider = core_provider
        self.scientific = load_mlbop_scientific_protocol()
        load_automatic_authorization(load_automatic_protocol())

    def _analyzed(self, run_id: str) -> bool:
        return bool(self.store.artifacts_for_run(run_id, "tier-b-analysis"))

    def _pending_jobs(self) -> list[dict]:
        runs = [run for run in self.store.list_runs() if run.get("protocol") == EXECUTION_PROTOCOL]
        if not runs:
            return []
        maximum_round = max(int(run["extension_round"]) for run in runs)
        return sorted((run for run in runs if int(run["extension_round"]) == maximum_round
                       and (run["status"] != "complete" or not self._analyzed(run["id"]))),
                      key=lambda run: str(run["id"]))

    def _eligible(self, jobs: Sequence[Mapping[str, object]]) -> list[dict]:
        result = []
        for job in jobs:
            run = self.store.get_run(str(job["id"]))
            attempts = self.store.attempts_for_run(str(job["id"]))
            resumable = (run["status"] == "failed" and attempts
                         and attempts[-1]["details"].get("resume_allowed") and len(attempts) < 3)
            if run["status"] in {"planned", "interrupted"} or resumable:
                result.append(run)
        return result

    def _run_wave(self, jobs: Sequence[Mapping[str, object]]) -> int:
        eligible = self._eligible(jobs)[:self.maximum_workers]
        if not eligible:
            return 0
        cores = self.core_provider()
        if len(cores) < len(eligible):
            raise RuntimeError("automatic ML-BOP supervisor lacks distinct physical cores")
        offset = 4 if len(cores) >= len(eligible) + 4 else 0
        with ThreadPoolExecutor(max_workers=len(eligible), thread_name_prefix="mlbop-auto") as pool:
            futures = [pool.submit(self.job_executor, self.store, job["id"], self.root,
                                   core=cores[offset + index])
                       for index, job in enumerate(eligible)]
            for future in futures:
                future.result()
        return len(eligible)

    def _analyze(self, jobs: Sequence[Mapping[str, object]]) -> int:
        count = 0
        for job in jobs:
            run = self.store.get_run(str(job["id"]))
            if run["status"] == "complete" and not self._analyzed(str(job["id"])):
                self.analyzer(self.store, str(job["id"]), self.root,
                              scientific_protocol=self.scientific)
                count += 1
        return count

    def _complete_round(self, jobs: Sequence[Mapping[str, object]]) -> dict:
        for _ in range(100):
            self.store.recover_expired_leases()
            analyzed = self._analyze(jobs)
            terminal = []
            for job in jobs:
                run = self.store.get_run(str(job["id"]))
                attempts = self.store.attempts_for_run(str(job["id"]))
                if run["status"] == "failed" and attempts and (
                        not attempts[-1]["details"].get("resume_allowed") or len(attempts) >= 3):
                    terminal.append(str(job["id"]))
            if terminal:
                raise RuntimeError(f"automatic ML-BOP jobs failed terminally: {terminal}")
            if all(self.store.get_run(str(job["id"]))["status"] == "complete"
                   and self._analyzed(str(job["id"])) for job in jobs):
                return {"jobs": len(jobs), "analyzed": len(jobs),
                        "attempts": sum(len(self.store.attempts_for_run(str(job["id"])))
                                        for job in jobs)}
            executed = self._run_wave(jobs)
            if not executed and not analyzed:
                raise RuntimeError("automatic ML-BOP supervisor made no progress")
        raise RuntimeError("automatic ML-BOP round exceeded its cycle limit")

    def run(self) -> dict:
        history = []
        pending = self._pending_jobs()
        if pending:
            progress = self._complete_round(pending)
            history.append({"extension_round": pending[0]["extension_round"],
                            "target_production_ps": pending[0]["production_ps"],
                            "recovered_existing_plan": True, **progress})
        for _ in range(7):
            runs, results, assessment = current_assessment(self.store)
            if assessment["disposition"] != "extend":
                return {"status": "automatic-complete", "assessment": assessment,
                        "results": results, "rounds": history,
                        "artifact_usage_bytes": self.store.usage_bytes()}
            plan = automatic_extension_plan(self.store, runs, assessment)
            registration = register_automatic_plan(self.store, plan)
            progress = self._complete_round(plan["jobs"])
            history.append({"extension_round": plan["extension_round"],
                            "target_production_ps": plan["target_production_ps"],
                            "additional_production_ps": plan["additional_production_ps"],
                            "plan_sha256": plan["plan_sha256"], "registration": registration,
                            **progress})
        runs, results, assessment = current_assessment(self.store)
        if assessment["disposition"] == "extend":
            raise RuntimeError("automatic ML-BOP authorization exhausted before a terminal assessment")
        return {"status": "automatic-complete", "assessment": assessment,
                "results": results, "rounds": history,
                "artifact_usage_bytes": self.store.usage_bytes()}
