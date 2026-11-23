#!/usr/bin/env python3
"""Prepare, run or summarize the benchmark-v2 K2 finite-size addendum (4096 sites, 288/308 K)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot import benchmark_v2 as bv2  # noqa: E402
from waterpot import benchmark_v2_addendum as add  # noqa: E402
from waterpot.coordination_response import save  # noqa: E402
from waterpot.optimization import content_hash  # noqa: E402
from waterpot.store import Store  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    plan = add.addendum_plan(root=ROOT)
    store = Store.for_namespace(ROOT / ".waterpot", bv2.NAMESPACE)
    if args.prepare_only:
        result = {"plan_sha256": plan["plan_sha256"], "jobs": len(plan["jobs"]),
                  "integrated_ps": plan["integrated_ps"],
                  "seeds": [job["seed"] for job in plan["jobs"]]}
    elif args.compare:
        report = {"kind": "c35-benchmark-v2-addendum-comparison", "campaign_id": add.CAMPAIGN_ID,
                  "protocol_sha256": content_hash(add.load_protocol()), "plan_sha256": plan["plan_sha256"],
                  **add.summary(store, plan)}
        report["report_sha256"] = content_hash(report)
        save(add.REPORT_PATH, report)
        result = report["alpha_npt"]
    else:
        result = add.AddendumSupervisor(store, plan, root=ROOT, maximum_workers=add.JOBS,
                                        monitor_path=add.MONITOR_PATH).run()
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
