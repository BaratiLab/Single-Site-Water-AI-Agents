#!/usr/bin/env python3
"""Execute the authorized lineage campaign with a fail-closed disk dispatch guard."""
from __future__ import annotations

from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import shutil
import threading
import time

import run_c35_lineage_benchmark as lineage
from waterpot.store import Store, sha256_file
from waterpot.tier_b_execution import run_tier_b_job

AUTHORIZATION = lineage.ROOT / "protocols/c35-lineage-benchmark-v1-active.json"
STATUS = lineage.STORE_ROOT / "production-status.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2) + "\n")
    temp.replace(path)


def authorize(spec):
    approval = lineage.read(AUTHORIZATION)
    if (approval["protocol_sha256"] != lineage.sha256_file(lineage.PROTOCOL)
            or approval["smoke_report_sha256"] != lineage.sha256_file(lineage.REPORT)
            or not approval["maximum_workers"] == spec["maximum_workers"] == 10
            or approval["minimum_free_bytes"] != 5 * 1024**3):
        raise ValueError("Production authorization differs from the frozen inputs or user limits")
    report = lineage.read(lineage.REPORT)
    if not report["passed"] or report["protocol_sha256"] != lineage.content_hash(spec):
        raise ValueError("A passing smoke report for the identical frozen protocol is required")
    return approval


class Production:
    def __init__(self, spec, manifest, profiles, approval):
        self.spec, self.manifest, self.profiles, self.approval = spec, manifest, profiles, approval
        self.cores = lineage.physical_cores()[10:20]
        if len(self.cores) != approval["maximum_workers"] or len(self.cores) != 10:
            raise RuntimeError("The independent ten-core lineage pool is unavailable")
        self.stop = threading.Event()
        self.disk_lock = threading.Lock()
        self.started = time.monotonic()
        self.status = {"campaign": lineage.CAMPAIGN, "started_at_utc": now(), "state": "starting",
                       "maximum_workers": len(self.cores), "cores": self.cores, "stages": {},
                       "host_load_at_start": lineage.os.getloadavg(),
                       "minimum_free_bytes": approval["minimum_free_bytes"]}

    def check_disk(self):
        with self.disk_lock:
            free = shutil.disk_usage(lineage.STORE_ROOT).free
            self.status["free_bytes"] = free
            if free < self.approval["minimum_free_bytes"] and "disk_stop" not in self.status:
                self.status["disk_stop"] = {"first_observed_at_utc": now(), "free_bytes": free}
                self.stop.set()
            return not self.stop.is_set()

    def publish(self, state):
        with self.disk_lock:
            self.status.update(state=state, updated_at_utc=now(), wall_seconds=time.monotonic() - self.started)
            write_json(STATUS, self.status)

    def run_stage(self, stage, densities=None):
        plan, scientific = lineage.stage_plan(self.spec, self.manifest, self.profiles, stage,
                                              production=True, diffusion_density=densities)
        store = Store.for_namespace(lineage.STORE_ROOT, plan["campaign_namespace"])
        integrated = sum(j["equilibration_ps"] + j["production_ps"] for j in plan["jobs"])
        blocks = ("eos", "density") if stage == "ambient" else ("rho_t", "high_pressure", "diffusion", "finite_size")
        block_budget = [self.spec["budget"]["blocks"][k] for k in blocks]
        if (len({j["id"] for j in plan["jobs"]}) != sum(x["jobs"] for x in block_budget)
                or integrated != sum(x["integrated_ps"] for x in block_budget)):
            raise ValueError(f"The {stage} plan differs from the frozen budget")
        store.import_plan(plan, path=f"<{plan['campaign_id']}>")
        store.recover_expired_leases()
        stage_status = {"jobs": len(plan["jobs"]), "integrated_ps": integrated,
                        "plan_sha256": plan["plan_sha256"], "started_at_utc": now()}
        self.status["stages"][stage] = stage_status
        self.status["current_stage"] = stage
        runs = {r["id"]: r["status"] for r in store.list_runs()}
        if set(runs) != {job["id"] for job in plan["jobs"]} or "running" in runs.values():
            raise RuntimeError(f"The isolated {stage} registry contains a different plan or active leases")
        queue = deque(job["id"] for job in plan["jobs"] if runs[job["id"]] != "complete")
        analyzer = lineage.ambient.analyze_tier_b_job if stage == "ambient" else lineage.extended.analyze_job
        failure = None
        in_flight = {}
        free_cores = deque(self.cores)

        def execute(run_id, core):
            if not self.check_disk():
                return "disk-stopped"
            result = run_tier_b_job(store, run_id, lineage.ROOT, core=core)
            if result["status"] == "complete":
                analyzer(store, run_id, lineage.ROOT, scientific_protocol=scientific)
            return result["status"]

        def progress():
            stage_status["status_counts"] = dict(Counter(runs.values()))
            self.publish("disk-stopping" if "disk_stop" in self.status else "running")

        with ThreadPoolExecutor(max_workers=len(self.cores), thread_name_prefix="lineage") as pool:
            while queue or in_flight:
                self.check_disk()
                while queue and free_cores and self.check_disk():
                    run_id = queue.popleft()
                    core = free_cores.popleft()
                    in_flight[pool.submit(execute, run_id, core)] = (run_id, core)
                    runs[run_id] = "running"
                progress()
                if not in_flight:
                    break
                finished, _ = wait(in_flight, timeout=10, return_when=FIRST_COMPLETED)
                for future in finished:
                    run_id, core = in_flight.pop(future)
                    free_cores.append(core)
                    try:
                        result = future.result()
                        runs[run_id] = store.get_run(run_id)["status"]
                        if result in {"complete", "disk-stopped"}:
                            continue
                        attempts = store.attempts_for_run(run_id)
                        if attempts and attempts[-1]["details"].get("resume_allowed") and len(attempts) < 3:
                            queue.append(run_id)
                            continue
                        raise RuntimeError(f"{stage} job {run_id} returned {result}; {attempts[-1] if attempts else ''}")
                    except Exception as error:
                        runs[run_id] = store.get_run(run_id)["status"]
                        failure = failure or error
                        self.status["job_failure"] = str(failure)
                        self.stop.set()
        stage_status["status_counts"] = dict(Counter(runs.values()))
        if failure:
            raise failure
        if self.stop.is_set():
            self.publish("disk-stopped")
            return None
        for job in plan["jobs"]:
            run_id = job["id"]
            if not store.artifacts_for_run(run_id, "tier-b-analysis"):
                analyzer(store, run_id, lineage.ROOT, scientific_protocol=scientific)
        stage_status["finished_at_utc"] = now()
        progress()
        return store, plan, scientific

    def run(self):
        self.check_disk()
        self.publish("starting" if not self.stop.is_set() else "disk-stopped")
        if self.stop.is_set():
            return
        result = self.run_stage("ambient")
        if result is None:
            return
        store, plan, scientific = result
        density = {label: lineage.ambient.density_summary(store, plan, label, scientific)
                   for label in self.profiles}
        densities = {label: details["ambient_density"]["mean"] for label, details in density.items()}
        density_evidence = {"ambient_plan_sha256": plan["plan_sha256"], "models": density,
                            "analysis_artifact_sha256": {
                                label: sorted(artifact["sha256"] for job in plan["jobs"]
                                              if job["purpose"] == "density" and job["model_label"] == label
                                              for artifact in store.artifacts_for_run(job["id"], "tier-b-analysis"))
                                for label in self.profiles}}
        write_json(lineage.STORE_ROOT / "production-ambient-density.json", density_evidence)
        self.status["diffusion_density_g_cm3"] = densities
        self.status["diffusion_density_evidence_sha256"] = sha256_file(lineage.STORE_ROOT / "production-ambient-density.json")
        result = self.run_stage("extended", densities)
        if result is not None:
            self.publish("md-complete")


def main():
    spec, manifest, profiles = lineage.frozen_inputs()
    lineage.matrix_budget(spec, manifest)
    approval = authorize(spec)
    lineage.STORE_ROOT.mkdir(parents=True, exist_ok=True)
    with (lineage.STORE_ROOT / "production.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if STATUS.exists() and lineage.read(STATUS).get("disk_stop"):
            raise RuntimeError("This campaign was paused by the user's disk threshold")
        production = Production(spec, manifest, profiles, approval)
        try:
            production.run()
        except BaseException as error:
            production.status["error"] = str(error)
            production.publish("failed")
            raise


if __name__ == "__main__":
    main()
