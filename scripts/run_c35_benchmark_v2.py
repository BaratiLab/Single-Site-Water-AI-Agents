#!/usr/bin/env python3
"""Prepare, smoke-test, run or compare benchmark v2 (rho(T)/TMD, 1000 bar, diffusion, finite size)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot import benchmark_v2 as bv2  # noqa: E402
from waterpot.coordination_response import save  # noqa: E402
from waterpot.k2_confirmation import _speed  # noqa: E402
from waterpot.optimization import content_hash  # noqa: E402
from waterpot.store import Store  # noqa: E402


def prepare() -> dict:
    plan = bv2.benchmark_plan(root=ROOT)
    counts = {}
    for job in plan["jobs"]:
        key = f"{job['model_label']}/{job['block']}/N{job['sites']}"
        counts[key] = counts.get(key, 0) + 1
    return {"status": "prepared", "plan_sha256": plan["plan_sha256"], "jobs": len(plan["jobs"]),
            "integrated_ps": plan["integrated_ps"], "counts": counts,
            "smoke_jobs": len(bv2.smoke_plan(root=ROOT)["jobs"])}


def smoke() -> dict:
    store = Store.for_namespace(ROOT / ".waterpot", bv2.SMOKE_NAMESPACE)
    plan = bv2.smoke_plan(root=ROOT)
    bv2.BenchmarkV2Supervisor(store, plan, root=ROOT).run()
    results = []
    for job in plan["jobs"]:
        record = bv2._analysis_record(store, str(job["id"]))["observables"]
        value = (record["diffusion_cm2_s"] if job["purpose"] == "diffusion"
                 else record["density"]["mean"])
        results.append({"model_label": job["model_label"], "block": job["block"], "sites": job["sites"],
                        "temperature_K": job["temperature_K"], "value": value,
                        "speed": _speed(store, str(job["id"]))})
    verdict = bv2.smoke_verdict(results, len(plan["jobs"]))
    report = {"kind": "c35-benchmark-v2-smoke", "plan_sha256": plan["plan_sha256"],
              "results": results, "verdict": verdict}
    report["report_sha256"] = content_hash(report)
    save(bv2.SMOKE_REPORT_PATH, report)
    return verdict


def compare() -> dict:
    protocol = bv2.load_protocol()
    store = Store.for_namespace(ROOT / ".waterpot", bv2.NAMESPACE)
    plan = bv2.benchmark_plan(root=ROOT)
    summaries = {label: bv2.model_summary(store, plan, label, protocol) for label in bv2.MODELS}
    values = bv2.reproduction_values(summaries)
    report = {"kind": "c35-benchmark-v2-comparison", "campaign_id": bv2.CAMPAIGN_ID,
              "scientific_protocol_sha256": content_hash(protocol), "plan_sha256": plan["plan_sha256"],
              "models": summaries, "reproduction": bv2.reproduction(values, protocol),
              "references": protocol["references"]}
    report["report_sha256"] = content_hash(report)
    save(bv2.REPORT_PATH, report)
    return {"reproduction": report["reproduction"],
            "tmd_K": {label: s["fit"]["tmd_K"] for label, s in summaries.items()}}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=bv2.MAXIMUM_WORKERS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    if args.prepare_only:
        result = prepare()
    elif args.smoke:
        result = smoke()
    elif args.compare:
        result = compare()
    else:
        bv2.load_authorization()
        store = Store.for_namespace(ROOT / ".waterpot", bv2.NAMESPACE)
        plan = bv2.benchmark_plan(root=ROOT)
        result = bv2.BenchmarkV2Supervisor(store, plan, root=ROOT, maximum_workers=args.workers,
                                           monitor_path=bv2.MONITOR_PATH).run()
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
