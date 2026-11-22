#!/usr/bin/env python3
"""Run the isolated small-amplitude symbolic response campaign."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from waterpot.store import Store
from waterpot.symbolic_response import NAMESPACE, SymbolicResponseSupervisor


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    store = Store.for_namespace(root / ".waterpot", NAMESPACE)
    supervisor = SymbolicResponseSupervisor(store, root=root, maximum_workers=args.workers)
    result = supervisor.prepare() if args.prepare_only else supervisor.run()
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
