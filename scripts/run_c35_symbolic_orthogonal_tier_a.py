#!/usr/bin/env python3
"""Run the pressure-orthogonal candidate through the mandatory Tier-A pause."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from waterpot.symbolic_orthogonal_tier_a import run_tier_a


if __name__ == "__main__":
    result = run_tier_a(root=ROOT)
    print(json.dumps({"status": result["status"], "checkpoint_sha256": result["checkpoint_sha256"],
                      "new_integrated_ps": result["new_integrated_ps"], "decision": result["decision"]},
                     indent=2, sort_keys=True))
