#!/usr/bin/env python3
"""Analyze the completed benchmark-v2 addendum jobs against the addendum scientific protocol.

The addendum supervisor handed analysis the main benchmark-v2 protocol, which the addendum jobs
(correctly) do not record, so analysis refused them after MD completed. This applies the same
analyzer with the protocol the jobs were planned under; the frozen addendum sources are unchanged.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot import benchmark_v2 as bv2  # noqa: E402
from waterpot import benchmark_v2_addendum as add  # noqa: E402
from waterpot.store import Store  # noqa: E402


def main() -> int:
    plan = add.addendum_plan(root=ROOT)
    store = Store.for_namespace(ROOT / ".waterpot", bv2.NAMESPACE)
    scientific = add.load_protocol()
    analyzed = []
    for job in plan["jobs"]:
        run_id = str(job["id"])
        if store.get_run(run_id)["status"] != "complete":
            raise RuntimeError(f"addendum run {run_id} is not complete")
        if not store.artifacts_for_run(run_id, "tier-b-analysis"):
            bv2.analyze_job(store, run_id, ROOT, scientific_protocol=scientific)
            analyzed.append(run_id[:8])
    print(json.dumps({"analyzed": analyzed, "jobs": len(plan["jobs"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
