#!/usr/bin/env python3
"""Prepare or run the authorized c35 Track 1 fresh-seed confirmation."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from waterpot.store import Store
from waterpot.track1_confirmation import (NAMESPACE, Track1ConfirmationSupervisor,
                                          confirmation_plan)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    store = Store.for_namespace(root / ".waterpot", NAMESPACE)
    if args.prepare_only:
        plan = confirmation_plan(root=root)
        result = {"status": "prepared", "plan_sha256": plan["plan_sha256"],
                  "jobs": len(plan["jobs"]),
                  "initial_integrated_ps": plan["initial_integrated_ps"],
                  "maximum_concurrent_jobs": plan["maximum_concurrent_jobs"]}
    else:
        result = Track1ConfirmationSupervisor(
            store, root=root, maximum_workers=args.workers).run()
    payload = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(payload)
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
