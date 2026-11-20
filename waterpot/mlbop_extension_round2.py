"""Authorized second adaptive extension round for the matched ML-BOP benchmark."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Mapping

from .mlbop_benchmark import load_mlbop_scientific_protocol
from .mlbop_extension import (MLBOPExtensionSupervisor, _analysis_result)
from .optimization import content_hash
from .source_identity import mlbop_extension_round2_implementation_manifest
from .store import Store
from .tier_b import assess_tier_b


ROOT = Path(__file__).resolve().parents[1]
EXECUTION_PROTOCOL_PATH = ROOT / "protocols/c35-mlbop-execution-v5.json"
AUTHORIZATION_PATH = ROOT / "protocols/c35-mlbop-extension-round2-active-v1.json"
EXECUTION_PROTOCOL = "c35-mlbop-execution-v5"
PARENT_PROTOCOL = "c35-mlbop-execution-v4"


def load_round2_protocol(path: Path = EXECUTION_PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    boundary = protocol.get("planning_boundary", {})
    if (protocol.get("name") != EXECUTION_PROTOCOL or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != "benchmark"
            or protocol.get("extension_round_authorized") != 2
            or boundary.get("extension_jobs") != 36 or boundary.get("eos_jobs") != 27
            or boundary.get("density_jobs") != 9 or boundary.get("structure_jobs") != 0
            or boundary.get("additional_production_ps") != 7200.0
            or boundary.get("target_production_ps_per_replica") != 600.0
            or boundary.get("additional_equilibration_ps") != 0.0
            or boundary.get("later_extensions_require_separate_decision") is not True):
        raise ValueError("invalid ML-BOP round-2 execution protocol")
    return protocol


def load_round2_authorization(execution: Mapping[str, object]) -> dict:
    authorization = json.loads(AUTHORIZATION_PATH.read_text())
    constraints = authorization.get("constraints", {})
    if (authorization.get("scope") != "second-adaptive-extension-round-only"
            or authorization.get("execution_protocol", {}).get("canonical_sha256")
            != content_hash(execution)
            or authorization.get("authorization", {}).get("explicit_user_permission") is not True
            or authorization.get("authorization", {}).get("authorized_extension_round") != 2
            or constraints.get("registry_namespace") != "benchmark"
            or constraints.get("structure_extensions_forbidden") is not True
            or constraints.get("coefficient_campaign_accounting_forbidden") is not True
            or constraints.get("symbolic_unlock_accounting_forbidden") is not True
            or constraints.get("signed_candidate_evaluations_immutable") is not True
            or constraints.get("later_extensions_not_authorized") is not True):
        raise ValueError("invalid ML-BOP round-2 authorization")
    return authorization


def _parent_runs(store: Store) -> list[dict]:
    runs = sorted((run for run in store.list_runs() if run.get("protocol") == PARENT_PROTOCOL),
                  key=lambda run: str(run["logical_job_id"]))
    if len(runs) != 39 or any(run.get("status") != "complete" for run in runs):
        raise ValueError("round 2 requires 39 complete round-1 ML-BOP jobs")
    return runs


def mlbop_round2_plan(store: Store) -> dict:
    if store.namespace != "benchmark":
        raise ValueError("ML-BOP round 2 requires the isolated benchmark namespace")
    scientific = load_mlbop_scientific_protocol()
    execution = load_round2_protocol()
    authorization = load_round2_authorization(execution)
    implementation = mlbop_extension_round2_implementation_manifest(ROOT)
    parents = _parent_runs(store)
    results = {str(parent["logical_job_id"]): _analysis_result(store, parent) for parent in parents}
    assessment = assess_tier_b([parent["logical_job"] for parent in parents], results,
                               protocol=scientific)
    actions = assessment.get("actions", [])
    if (assessment.get("disposition") != "extend" or len(actions) != 36
            or assessment.get("additional_reservation_ps") != 7200.0
            or any(action["group_id"].startswith("structure-") for action in actions)):
        raise ValueError("round-1 assessment does not match the bounded round-2 scope")
    parents_by_logical = {str(parent["logical_job_id"]): parent for parent in parents}
    excluded = {"id", "status", "failure", "checkpoint_sha256", "plan_sha256",
                "parent_run_id", "requires", "required_dependency_status",
                "extension_round", "extension_request"}
    jobs = []
    for action in actions:
        parent = parents_by_logical[str(action["job_id"])]
        identity = {"benchmark_id": parent["benchmark_id"],
                    "logical_job_id": parent["logical_job_id"], "parent_run_id": parent["id"],
                    "extension_round": 2, "target_production_ps": action["target_production_ps"],
                    "execution_protocol_sha256": content_hash(execution),
                    "implementation_sha256": implementation["sha256"]}
        job = {key: copy.deepcopy(value) for key, value in parent.items() if key not in excluded}
        job.update({"id": content_hash(identity), "status": "planned",
                    "protocol": EXECUTION_PROTOCOL,
                    "execution_protocol_sha256": content_hash(execution),
                    "implementation_sha256": implementation["sha256"],
                    "implementation_files": copy.deepcopy(implementation["files"]),
                    "parent_run_id": parent["id"], "requires": [parent["id"]],
                    "required_dependency_status": "complete", "extension_round": 2,
                    "extension_request": copy.deepcopy(action),
                    "production_ps": float(action["target_production_ps"]),
                    "maximum_concurrent_jobs": int(execution["maximum_concurrent_jobs"]),
                    "maximum_wall_seconds": int(execution["maximum_wall_seconds"]),
                    "estimated_artifact_bytes": int(execution["estimated_artifact_bytes_per_job"])})
        jobs.append(job)
    if (len(jobs) != 36 or len({job["id"] for job in jobs}) != 36
            or any(job["purpose"] == "structure" for job in jobs)):
        raise ValueError("ML-BOP round-2 plan escaped its 36-job boundary")
    plan = {"schema_version": 1, "kind": "c35-mlbop-extension-round2-execution-plan",
            "benchmark_id": "c35-mlbop-matched-v1", "campaign_namespace": "benchmark",
            "extension_round": 2, "parent_plan_sha256": execution["parent_plan_sha256"],
            "scientific_protocol_sha256": content_hash(scientific),
            "execution_protocol_sha256": content_hash(execution),
            "authorization_sha256": content_hash(authorization),
            "implementation": implementation, "additional_production_ps": 7200.0,
            "additional_equilibration_ps": 0.0,
            "maximum_concurrent_jobs": int(execution["maximum_concurrent_jobs"]), "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def register_round2_plan(store: Store, plan: Mapping[str, object]) -> dict:
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    if (store.namespace != "benchmark"
            or plan.get("kind") != "c35-mlbop-extension-round2-execution-plan"
            or plan.get("extension_round") != 2 or plan.get("plan_sha256") != expected
            or len(plan.get("jobs", [])) != 36
            or any(job.get("purpose") == "structure" or job.get("extension_round") != 2
                   or float(job.get("production_ps", 0)) != 600.0
                   for job in plan["jobs"])):
        raise ValueError("invalid ML-BOP round-2 plan")
    digest, reused = store.import_plan(dict(plan), path="<mlbop-extension-round-2>")
    return {"plan_sha256": digest, "reused": reused, "jobs": 36,
            "additional_production_ps": 7200.0}


class MLBOPRound2Supervisor(MLBOPExtensionSupervisor):
    def __init__(self, store: Store, *, root: Path, maximum_workers: int = 8, **kwargs):
        if store.namespace != "benchmark" or not 1 <= maximum_workers <= 8:
            raise ValueError("invalid ML-BOP round-2 supervisor boundary")
        self.store, self.root = store, Path(root)
        self.maximum_workers = int(maximum_workers)
        from .tier_b_execution import run_tier_b_job
        from .tier_b_analysis import analyze_tier_b_job
        from .runtime import physical_cores
        self.job_executor = kwargs.get("job_executor", run_tier_b_job)
        self.analyzer = kwargs.get("analyzer", analyze_tier_b_job)
        self.core_provider = kwargs.get("core_provider", physical_cores)
        self.scientific = load_mlbop_scientific_protocol()
        self.plan = mlbop_round2_plan(store)
        self.parents = _parent_runs(store)

    def prepare(self) -> dict:
        return register_round2_plan(self.store, self.plan)

    def results(self) -> dict[str, dict]:
        results = super().results()
        for parent in self.parents:
            if parent["purpose"] == "structure":
                results[str(parent["logical_job_id"])] = _analysis_result(self.store, parent)
        return results

    def assessment_jobs(self) -> list[dict]:
        jobs = [job["logical_job"] for job in self.plan["jobs"]]
        jobs.extend(parent["logical_job"] for parent in self.parents if parent["purpose"] == "structure")
        return jobs
