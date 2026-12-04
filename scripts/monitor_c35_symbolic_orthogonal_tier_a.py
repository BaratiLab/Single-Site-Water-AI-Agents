#!/usr/bin/env python3
"""Publish terminal status for the pressure-orthogonal Tier-A campaign."""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from waterpot.optimization import content_hash


ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / "reports/c35-symbolic-orthogonal-tier-a-checkpoint-v1.json"
STATUS = ROOT / "reports/c35-symbolic-orthogonal-tier-a-monitor.json"


def snapshot() -> dict:
    value = {"schema_version": 1, "kind": "c35-symbolic-orthogonal-tier-a-monitor",
             "checked_at": datetime.now(timezone.utc).isoformat(),
             "checkpoint_path": str(CHECKPOINT.relative_to(ROOT))}
    if not CHECKPOINT.is_file():
        return {**value, "status": "running", "checkpoint_present": False}
    report = json.loads(CHECKPOINT.read_text())
    valid = report.get("checkpoint_sha256") == content_hash(
        {key: item for key, item in report.items() if key != "checkpoint_sha256"})
    return {**value, "status": report.get("status") if valid else "invalid-checkpoint",
            "checkpoint_present": True, "checkpoint_hash_valid": valid,
            "checkpoint_sha256": report.get("checkpoint_sha256"),
            "decision": report.get("decision", {}).get("status"),
            "new_integrated_ps": report.get("new_integrated_ps")}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--interval", type=float, default=30.0)
    args = parser.parse_args()
    while True:
        value = snapshot()
        STATUS.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
        print(json.dumps(value, sort_keys=True), flush=True)
        if not args.watch or value["status"] != "running":
            return 0 if value["status"] != "invalid-checkpoint" else 1
        time.sleep(max(5.0, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
