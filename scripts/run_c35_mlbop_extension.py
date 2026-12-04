#!/usr/bin/env python3
"""Run only the authorized first ML-BOP adaptive extension round."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from waterpot.mlbop_extension import MLBOPExtensionSupervisor
from waterpot.store import Store


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry-root", type=Path, default=ROOT / ".waterpot")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    store = Store.for_namespace(args.registry_root, "benchmark")
    result = MLBOPExtensionSupervisor(
        store, root=ROOT, maximum_workers=args.workers).run()
    rendered = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(rendered)
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
