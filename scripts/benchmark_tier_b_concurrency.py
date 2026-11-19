#!/usr/bin/env python3
"""Paired four/eight-worker c35 Tier B shadow benchmark."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from waterpot.optimization import content_hash
from waterpot.store import Store, sha256_file
from waterpot.tier_b_analysis import analyze_tier_b_job
from waterpot.tier_b_execution import (register_tier_b_execution_plan,
                                       run_tier_b_job,
                                       tier_b_execution_plan)


CANDIDATE_ID = "9f17706bacfc8b179ddc9ce676655a6b0d014ddc6ad89fb11a982dd739046c48"
LIVE_EVALUATION_ID = "0eed4e87a60db3c625b23ba495f781d3bb4c3d303277f7ab2e8ff3ef54b2109e"
CORES = {4: [12, 13, 14, 15], 8: [12, 13, 14, 15, 16, 17, 18, 19]}


def _read_only(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _profile(registry_path: Path) -> dict:
    with closing(_read_only(registry_path)) as database:
        row = database.execute(
            "SELECT path,sha256 FROM candidate_artifacts "
            "WHERE candidate_id=? AND role='execution-profile'", (CANDIDATE_ID,)).fetchone()
    if row is None:
        raise RuntimeError("c34 execution profile is missing")
    path = Path(row["path"])
    if not path.is_file() or sha256_file(path) != row["sha256"]:
        raise RuntimeError("c34 execution profile is corrupt")
    return json.loads(path.read_text())


def _select_jobs(plan: dict) -> list[dict]:
    by_purpose = {}
    for job in plan["jobs"]:
        by_purpose.setdefault(job["purpose"], []).append(job)
    selected = (by_purpose.get("eos", [])[:6]
                + by_purpose.get("density", [])[:1]
                + by_purpose.get("structure", [])[:1])
    if len(selected) != 8:
        raise RuntimeError("Tier B plan does not contain the benchmark job mix")
    return selected


def _live_progress(store_path: Path) -> dict:
    with closing(_read_only(store_path / "index.sqlite3")) as database:
        rows = database.execute("SELECT status,record_json FROM runs").fetchall()
    statuses = {}
    matching = 0
    for row in rows:
        record = json.loads(row["record_json"])
        if record.get("evaluation_id") != LIVE_EVALUATION_ID:
            continue
        matching += 1
        statuses[row["status"]] = statuses.get(row["status"], 0) + 1
    return {"runs": matching, "statuses": statuses}


def _run_mode(root: Path, temporary_root: Path, profile: dict,
              workers: int) -> tuple[dict, dict[str, dict]]:
    store = Store(temporary_root / f"workers-{workers}", cap_bytes=4 * 1024**3,
                  filesystem_headroom_bytes=1024**3)
    evaluation_id = content_hash({
        "kind": "c35-tier-b-shadow-concurrency-benchmark",
        "candidate_id": CANDIDATE_ID,
        "workers": workers,
        "job_count": 8,
    })
    plan = tier_b_execution_plan(evaluation_id, CANDIDATE_ID, profile)
    registration = register_tier_b_execution_plan(store, plan)
    jobs = _select_jobs(plan)
    start_usage = shutil.disk_usage(temporary_root)
    started = time.perf_counter()
    results = []
    for offset in range(0, len(jobs), workers):
        wave = jobs[offset:offset + workers]
        cores = CORES[workers][:len(wave)]
        with ThreadPoolExecutor(max_workers=len(wave),
                                thread_name_prefix=f"benchmark-{workers}") as pool:
            futures = [pool.submit(run_tier_b_job, store, job["id"], root, core=core)
                       for job, core in zip(wave, cores)]
            results.extend(future.result() for future in futures)
    execution_seconds = time.perf_counter() - started
    if any(result.get("status") != "complete" for result in results):
        raise RuntimeError(f"{workers}-worker benchmark contains a failed job")

    analysis_started = time.perf_counter()
    analyses = {}
    peak_rss = []
    for job in jobs:
        result = analyze_tier_b_job(store, job["id"], root)
        analyses[job["logical_job_id"]] = result["analysis"]
        attempts = store.attempts_for_run(job["id"])
        peak_rss.append(int(attempts[-1]["details"]["peak_rss_bytes"]))
    analysis_seconds = time.perf_counter() - analysis_started
    integrated_ps = sum(float(job["equilibration_ps"]) + float(job["production_ps"])
                        for job in jobs)
    retained_bytes = store.usage_bytes()
    end_usage = shutil.disk_usage(temporary_root)
    record = {
        "workers": workers,
        "cores": CORES[workers],
        "evaluation_id": evaluation_id,
        "plan_sha256": plan["plan_sha256"],
        "implementation_sha256": plan["implementation"]["sha256"],
        "registration": registration,
        "jobs": len(jobs),
        "purposes": {purpose: sum(job["purpose"] == purpose for job in jobs)
                     for purpose in ("eos", "density", "structure")},
        "integrated_md_ps": integrated_ps,
        "execution_seconds": execution_seconds,
        "analysis_seconds": analysis_seconds,
        "throughput_ps_per_second": integrated_ps / execution_seconds,
        "throughput_ns_per_day": integrated_ps / execution_seconds * 86.4,
        "retained_bytes": retained_bytes,
        "peak_worker_rss_bytes": {"minimum": min(peak_rss),
                                  "median": int(statistics.median(peak_rss)),
                                  "maximum": max(peak_rss)},
        "filesystem_free_bytes_before": start_usage.free,
        "filesystem_free_bytes_after": end_usage.free,
        "failures": 0,
    }
    return record, analyses


def _observable_equivalence(first: dict[str, dict], second: dict[str, dict]) -> dict:
    if set(first) != set(second):
        raise RuntimeError("benchmark modes selected different logical jobs")
    items = []
    all_equal = True
    for logical_id in sorted(first):
        left, right = first[logical_id], second[logical_id]
        fields = ("purpose", "replica", "production_ps", "observables",
                  "structural_detail", "safety_failure", "dangerous_neighbor_build")
        equal = all(left.get(field) == right.get(field) for field in fields)
        all_equal &= equal
        items.append({
            "logical_job_id": logical_id,
            "purpose": left["purpose"],
            "replica": left["replica"],
            "exactly_equal": equal,
            "four_worker_observables_sha256": content_hash(left["observables"]),
            "eight_worker_observables_sha256": content_hash(right["observables"]),
        })
    return {"all_exactly_equal": all_equal, "items": items}


def _markdown(report: dict) -> str:
    four, eight = report["modes"]["4"], report["modes"]["8"]
    lines = [
        "# c35 Tier B shadow concurrency benchmark", "",
        "This provisional benchmark ran outside campaign evidence while the live c34",
        "evaluation continued with four workers. It does not change the active protocol.", "",
        "| Mode | Execution time | Throughput | Retained artifacts |", "|---|---:|---:|---:|",
        (f"| 4 workers | {four['execution_seconds']:.2f} s | "
         f"{four['throughput_ns_per_day']:.2f} ns/day | {four['retained_bytes'] / 1024**2:.1f} MiB |"),
        (f"| 8 workers | {eight['execution_seconds']:.2f} s | "
         f"{eight['throughput_ns_per_day']:.2f} ns/day | {eight['retained_bytes'] / 1024**2:.1f} MiB |"),
        "", f"Observed speedup: **{report['comparison']['speedup']:.3f}x**",
        f"Scaling efficiency from 4 to 8: **{report['comparison']['efficiency']:.1%}**",
        ("Exact observable equivalence: **pass**" if report["equivalence"]["all_exactly_equal"]
         else "Exact observable equivalence: **fail**"), "",
        f"Duplicate benchmark MD: {report['duplicate_md_ps']:.0f} ps",
        ("This compute is charged to the recovery contingency by this report, "
         "not the live registry."),
        "Temporary execution artifacts were deleted after the signed summary was written.", "",
        f"Recommendation: **{report['recommendation']['action']}**", "",
        report["recommendation"]["reason"], "",
    ]
    return "\n".join(lines)


def run(root: Path, output_json: Path, output_markdown: Path) -> dict:
    root = Path(root).resolve()
    registry = root / ".waterpot/c35/optimization/optimization.sqlite3"
    live_store = root / ".waterpot/c35/artifacts"
    profile = _profile(registry)
    before = _live_progress(live_store)
    disk_before = shutil.disk_usage(root)
    load_before = os.getloadavg()
    temporary_parent = root / ".waterpot/c35"
    with tempfile.TemporaryDirectory(prefix="concurrency-shadow-",
                                     dir=temporary_parent) as temporary:
        temporary_root = Path(temporary)
        four, four_analysis = _run_mode(root, temporary_root, profile, 4)
        eight, eight_analysis = _run_mode(root, temporary_root, profile, 8)
        equivalence = _observable_equivalence(four_analysis, eight_analysis)
    after = _live_progress(live_store)
    disk_after = shutil.disk_usage(root)
    load_after = os.getloadavg()
    speedup = float(four["execution_seconds"] / eight["execution_seconds"])
    efficiency = speedup / 2.0
    passed = (equivalence["all_exactly_equal"] and four["failures"] == 0
              and eight["failures"] == 0 and speedup >= 1.6)
    recommendation = {
        "action": ("prepare-versioned-eight-worker-protocol" if passed
                   else "retain-four-workers"),
        "reason": (
            "Eight workers achieved at least 1.6x speedup with exact matched observables; "
            "a versioned execution-only protocol may be prepared after c34 finishes."
            if passed else
            "The provisional eight-worker mode did not satisfy exact equivalence, failure, "
            "or 1.6x speedup requirements; keep the frozen four-worker protocol."),
    }
    report = {
        "schema_version": 1,
        "kind": "c35-tier-b-shadow-concurrency-benchmark",
        "provisional": True,
        "active_campaign_workers_during_benchmark": 4,
        "candidate_id": CANDIDATE_ID,
        "job_mix": {"eos": 6, "density": 1, "structure": 1},
        "modes": {"4": four, "8": eight},
        "comparison": {"speedup": speedup, "efficiency": efficiency},
        "equivalence": equivalence,
        "duplicate_md_ps": four["integrated_md_ps"] + eight["integrated_md_ps"],
        "budget_accounting": {
            "allocation": "recovery-contingency",
            "charged_ps": four["integrated_md_ps"] + eight["integrated_md_ps"],
            "registry_recorded": False,
            "authoritative_record": "this benchmark report",
        },
        "live_campaign": {"before": before, "after": after},
        "host": {"load_average_before": load_before, "load_average_after": load_after,
                 "filesystem_free_bytes_before": disk_before.free,
                 "filesystem_free_bytes_after": disk_after.free},
        "temporary_artifacts_retained": False,
        "campaign_registry_mutated": False,
        "campaign_artifact_store_mutated_by_benchmark": False,
        "recommendation": recommendation,
    }
    report["report_sha256"] = content_hash(report)
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    output_markdown.write_text(_markdown(report))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--root", type=Path, default=root)
    parser.add_argument("--json", type=Path,
                        default=root / "reports/c35-tier-b-concurrency-shadow-v1.json")
    parser.add_argument("--markdown", type=Path,
                        default=root / "reports/c35-tier-b-concurrency-shadow-v1.md")
    args = parser.parse_args(argv)
    report = run(args.root, args.json, args.markdown)
    print(json.dumps({"speedup": report["comparison"]["speedup"],
                      "equivalent": report["equivalence"]["all_exactly_equal"],
                      "recommendation": report["recommendation"]["action"],
                      "report_sha256": report["report_sha256"]},
                     indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
