#!/usr/bin/env python3
"""Read-only heartbeat monitor for the active symbolic-response campaign."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from waterpot.mlbop_extension import _analysis_result
from waterpot.store import Store
from waterpot.symbolic_response import (_difference, _parent_reference, _scientific,
                                        load_response_protocol)
from waterpot.tier_b import _eos_estimates, _state_groups


NAMESPACE = "symbolic-response-v1"


def latest_estimates(root: Path, store: Store) -> dict:
    protocol = load_response_protocol(root / "protocols/c35-symbolic-response-v1.json")
    parent = _parent_reference(root, protocol)
    scientific = _scientific(protocol)
    output = {}
    for amplitude in (-1.0, 1.0):
        latest = {}
        for run in store.list_runs():
            if (float(run.get("amplitude", 99.0)) != amplitude
                    or run.get("status") != "complete"
                    or not store.artifacts_for_run(str(run["id"]), "tier-b-analysis")):
                continue
            logical = str(run["logical_job_id"])
            previous = latest.get(logical)
            if previous is None or (float(run["production_ps"]), int(run.get("extension_round", 0))) > (
                    float(previous["production_ps"]), int(previous.get("extension_round", 0))):
                latest[logical] = run
        if len(latest) != 15:
            continue
        results = {logical: _analysis_result(store, run) for logical, run in latest.items()}
        jobs = [run["logical_job"] for run in latest.values()]
        states = _state_groups(jobs, results, "eos", "pressure", 1.96)
        properties = _eos_estimates(states, jobs, results, scientific)
        output[str(amplitude)] = {
            "state_production_ps": {
                run["group_id"]: float(run["production_ps"]) for run in latest.values()},
            "properties": properties,
            "difference_from_locked_parent": _difference(properties, parent["properties"], 1.96),
            "pressure_gate": abs(float(properties["pressure"]["mean"]) - 1.0) <= 50.0,
            "compressibility_gate": abs(
                float(properties["compressibility"]["mean"]) - 0.000045246326
            ) <= 0.1 * 0.000045246326,
        }
    return output


def snapshot(root: Path) -> dict:
    store = Store.for_namespace(root / ".waterpot", NAMESPACE)
    runs = store.list_runs()
    active = [{
        "model": run.get("model_label"), "group": run.get("group_id"),
        "replica": run.get("replica"), "target_production_ps": run.get("production_ps"),
        "extension_round": run.get("extension_round", 0),
    } for run in runs if run.get("status") == "running"]
    checkpoint = root / "reports/c35-symbolic-response-checkpoint-v1.json"
    return {
        "schema_version": 1, "kind": "c35-symbolic-response-monitor",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "namespace": NAMESPACE, "run_status": dict(Counter(run["status"] for run in runs)),
        "attempt_status": dict(Counter(
            attempt["status"] for run in runs for attempt in store.attempts_for_run(str(run["id"]))
        )),
        "active_jobs": active, "artifact_usage_bytes": store.usage_bytes(),
        "terminal_checkpoint_present": checkpoint.is_file(),
        "latest_complete_estimates": latest_estimates(root, store),
    }


def write_snapshot(root: Path, value: dict) -> None:
    report = root / "reports/c35-symbolic-response-monitor.json"
    temporary = report.with_suffix(".json.partial")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    temporary.replace(report)
    history = root / "reports/c35-symbolic-response-monitor-history.jsonl"
    with history.open("a") as stream:
        stream.write(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=float, default=60.0)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.interval < 10:
        parser.error("monitor interval must be at least 10 seconds")
    root = SCRIPT_ROOT
    while True:
        value = snapshot(root)
        write_snapshot(root, value)
        print(json.dumps({
            "observed_at": value["observed_at"], "run_status": value["run_status"],
            "active_jobs": len(value["active_jobs"]),
            "terminal_checkpoint_present": value["terminal_checkpoint_present"],
        }, sort_keys=True), flush=True)
        if args.once or (value["terminal_checkpoint_present"] and not value["active_jobs"]):
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
