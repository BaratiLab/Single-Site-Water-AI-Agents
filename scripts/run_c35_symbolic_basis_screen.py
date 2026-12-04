#!/usr/bin/env python3
"""Run the locked-endpoint symbolic basis screen and optional Tier 0."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from waterpot.symbolic_basis_screen import run_basis_screen, run_selected_tier0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tier0", action="store_true", help="also qualify the selected static design")
    args = parser.parse_args()
    screen = run_basis_screen(root=ROOT)
    result = {"screen": screen}
    if args.tier0 and screen["status"] == "passed":
        result["tier0"] = run_selected_tier0(root=ROOT)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if screen["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
