"""Benchmark-v2 addendum: K2 at 4096 sites at 288.15 and 308.15 K, completing its finite-size alpha_NPT.

Execution and analysis reuse the hashed benchmark-v2 code unchanged; this module only plans the six
jobs and summarizes them, so the main 237-job plan and its implementation hash are untouched.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Mapping

from . import benchmark_v2 as bv2
from .optimization import content_hash
from .source_identity import benchmark_v2_implementation_manifest
from .store import Store, sha256_file


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "protocols/c35-benchmark-v2-addendum-k2-v1.json"
REPORT_PATH = ROOT / "reports/c35-benchmark-v2-addendum-k2.json"
MONITOR_PATH = ROOT / "reports/c35-benchmark-v2-addendum-k2-monitor.json"
CAMPAIGN_ID = "c35-benchmark-v2-addendum-k2"
PLAN_KIND = "c35-benchmark-v2-addendum-plan"
LABEL = "886c4b43"
CANDIDATE_ID = "886c4b43eb31cc522eb48dfd15c793edd2fbfd49d0272d8d9dd776c6afd5b2f1"
JOBS = 6
INTEGRATED_PS = 4200.0
SOURCES = ("waterpot/benchmark_v2_addendum.py", "scripts/run_c35_benchmark_v2_addendum.py")


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    seeds = [seed for arm in protocol.get("arms", []) for seed in arm["seeds"]]
    if (protocol.get("kind") != "c35-benchmark-v2-addendum-protocol"
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != bv2.NAMESPACE
            or protocol.get("model") != LABEL
            or protocol["parent_protocol"]["canonical_sha256"] != content_hash(bv2.load_protocol())
            or protocol["parent_execution_protocol"]["canonical_sha256"] != content_hash(bv2.load_execution())
            or protocol.get("counts_toward_coefficient_tier_b") is not False
            or protocol.get("counts_toward_symbolic_unlock") is not False
            or protocol.get("extension_ps") != 0.0
            or len(seeds) != JOBS or len(set(seeds)) != JOBS
            or set(seeds) & {job["seed"] for job in bv2.logical_jobs()}
            or protocol["resource_boundary"] != {"jobs": JOBS, "maximum_integrated_ps": INTEGRATED_PS}):
        raise ValueError("invalid benchmark-v2 addendum protocol")
    return protocol


def addendum_plan(*, root: Path = ROOT) -> dict:
    addendum = load_protocol()
    scientific, execution = bv2.load_protocol(), bv2.load_execution()
    profile = bv2.model_profiles(scientific, root=root)[LABEL]
    implementation = benchmark_v2_implementation_manifest(root)
    jobs = []
    for assignment in addendum["arms"]:
        for replica, seed in enumerate(assignment["seeds"]):
            logical = bv2._logical(addendum, LABEL, CANDIDATE_ID, assignment, replica, seed)
            job = bv2._runtime(logical, profile, scientific, execution, implementation,
                               campaign_id=CAMPAIGN_ID, namespace=bv2.NAMESPACE)
            job.update({"scientific_protocol": addendum["name"],
                        "scientific_protocol_sha256": content_hash(addendum)})
            jobs.append(job)
    plan = {"schema_version": 1, "kind": PLAN_KIND, "campaign_id": CAMPAIGN_ID,
            "campaign_namespace": bv2.NAMESPACE, "scientific_protocol_sha256": content_hash(addendum),
            "execution_protocol_sha256": content_hash(execution), "implementation": implementation,
            "addendum_sources": {path: sha256_file(Path(root) / path) for path in SOURCES},
            "maximum_concurrent_jobs": JOBS,
            "integrated_ps": sum(job["equilibration_ps"] + job["production_ps"] for job in jobs),
            "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    if len(jobs) != JOBS or plan["integrated_ps"] != INTEGRATED_PS:
        raise ValueError("addendum plan does not match its frozen boundary")
    return plan


def register_plan(store: Store, plan: Mapping[str, object]) -> dict:
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    if (store.namespace != bv2.NAMESPACE or plan.get("kind") != PLAN_KIND
            or plan.get("plan_sha256") != expected or len(plan.get("jobs", [])) != JOBS
            or any(job.get("purpose") != "density" or job.get("block") != "finite_size"
                   or job.get("protocol") != bv2.BENCHMARK_V2_EXECUTION_PROTOCOL
                   or job.get("campaign_namespace") != bv2.NAMESPACE
                   for job in plan["jobs"])):
        raise ValueError("invalid benchmark-v2 addendum plan")
    digest, reused = store.import_plan(dict(plan), path=f"<{CAMPAIGN_ID}>")
    return {"plan_sha256": digest, "reused": reused, "jobs": JOBS, "integrated_ps": INTEGRATED_PS}


class AddendumSupervisor(bv2.BenchmarkV2Supervisor):
    """The benchmark-v2 scheduler, registering the six-job addendum plan instead of the main one."""

    def run(self) -> dict:
        preparation = register_plan(self.store, self.plan)
        for cycle in range(1, 10):
            analyzed = self._analyze()
            runs = self._runs()
            failures = [str(run["id"]) for run in runs
                        if run["status"] == "failed" and not self._resumable(run)]
            if failures:
                raise RuntimeError(f"addendum jobs failed terminally: {failures}")
            if all(run["status"] == "complete" and self._analyzed(str(run["id"])) for run in runs):
                self._monitor()
                return {"status": "complete", "preparation": preparation, "cycles": cycle, "jobs": len(runs)}
            if not self._pass() and not analyzed:
                raise RuntimeError("addendum supervisor made no progress")
        raise RuntimeError("addendum supervisor exceeded its cycle limit")


def summary(store: Store, plan: Mapping[str, object]) -> dict:
    """alpha_NPT at 4096 sites from the new 288/308 K states and the existing 298 K state."""
    main_plan = bv2.benchmark_plan()
    main = bv2.model_summary(store, main_plan, LABEL, bv2.load_protocol())
    states = {}
    for temperature in (288.15, 308.15):
        runs = [store.get_run(str(job["id"])) for job in plan["jobs"] if job["temperature_K"] == temperature]
        states[temperature] = bv2._state([bv2._replica_density(store, run) for run in runs])
    large_298 = main["finite_size"]["298.15"]
    rho298, rho298_se = large_298["rho_4096"], large_298["rho_4096_se"]
    cold, warm = states[288.15], states[308.15]
    alpha = -(warm["mean"] - cold["mean"]) / (20.0 * rho298)
    alpha_se = math.hypot(warm["standard_error"], cold["standard_error"]) / (20.0 * rho298)
    small = main["fit"]["alpha_npt_288_308"]
    difference_se = math.hypot(alpha_se, small["standard_error"])
    fitted = main["fit"]["fitted_density"]
    return {"states_4096": {f"{t:.2f}": s for t, s in states.items()},
            "rho_298_4096": {"mean": rho298, "standard_error": rho298_se},
            "density_differences": {f"{t:.2f}": states[t]["mean"] - fitted[f"{t:.2f}"] for t in states},
            "alpha_npt": {"alpha_4096": alpha, "alpha_4096_se": alpha_se, "alpha_512": small["point"],
                          "alpha_512_se": small["standard_error"], "difference": alpha - small["point"],
                          "difference_se": difference_se,
                          "flagged": abs(alpha - small["point"]) > 2 * difference_se}}
