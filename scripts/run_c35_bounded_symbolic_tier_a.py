#!/usr/bin/env python3
"""Run the authorized bounded symbolic experiment through the paused Tier A checkpoint."""
from __future__ import annotations

import json
import sys
import argparse
from pathlib import Path

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from waterpot.bounded_symbolic import reanalyze_checkpoint, run_bounded_tier_a


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reanalyze-existing", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    result = (reanalyze_checkpoint(root=root) if args.reanalyze_existing
              else run_bounded_tier_a(root=root))
    print(json.dumps({
        "status": result["status"], "checkpoint_sha256": result["checkpoint_sha256"],
        "integrated_ps": result["integrated_ps"], "decision": result["decision"],
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
