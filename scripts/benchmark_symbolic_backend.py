#!/usr/bin/env python3
"""Paired fixed-configuration timing for the baseline and symbolic plugins."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT))

from waterpot.candidate_model import materialize_candidate
from waterpot.store import sha256_file
from waterpot.tier0 import _load_lammps


def timed_run(root: Path, *, plugin: Path, pair_style: str, parameters: Path,
              steps: int) -> float:
    module = _load_lammps(root)
    lmp = module.lammps(cmdargs=["-log", "none", "-screen", "none"])
    try:
        commands = [
            "units real", "atom_style atomic", "boundary p p p",
            "atom_modify map array sort 0 0.0",
            f"plugin load {plugin}", f"read_data {root / 'frozen_start512.data'}",
            f"pair_style {pair_style}", f"pair_coeff * * {parameters}",
            "mass 1 18.01528", "neighbor 1.0 bin",
            "neigh_modify every 1 delay 0 check yes", "run 5 post no",
        ]
        for command in commands:
            lmp.command(command)
        started = time.perf_counter()
        lmp.command(f"run {steps} post no")
        return time.perf_counter() - started
    finally:
        lmp.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--steps", type=int, default=100)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.steps < 1 or args.repeats < 1:
        parser.error("steps and repeats must be positive")
    baseline = json.loads((root / "frozen-c34.json").read_text())
    candidate = {
        "parent_id": "c34", "coefficients": {"benchmark_amplitude": 0.01},
        "symbolic_form": {"op": "add", "args": ["baseline", {"op": "mul", "args": [
            "benchmark_amplitude", "coordination", "cos_theta"]}]},
        "hypothesis": "symbolic execution overhead benchmark",
        "bounds": {"benchmark_amplitude": [-0.1, 0.1]},
    }
    materialized = materialize_candidate(candidate, baseline)
    symbolic_plugin = root / "build/cg_joint_symbolic_v1.so"
    baseline_plugin = root / "build/cg_joint_rebuilt.so"
    with tempfile.TemporaryDirectory(prefix="symbolic-benchmark-") as temporary:
        parameter_path = Path(temporary) / "symbolic.params"
        parameter_path.write_bytes(materialized["parameter_bytes"])
        baseline_times, symbolic_times = [], []
        for _ in range(args.repeats):
            baseline_times.append(timed_run(
                root, plugin=baseline_plugin, pair_style="cg/joint",
                parameters=root / "frozen_model.params", steps=args.steps))
            symbolic_times.append(timed_run(
                root, plugin=symbolic_plugin, pair_style="cg/joint/symbolic",
                parameters=parameter_path, steps=args.steps))
    baseline_median = statistics.median(baseline_times)
    symbolic_median = statistics.median(symbolic_times)
    report = {
        "schema_version": 1, "kind": "symbolic-backend-overhead-benchmark",
        "sites": 512, "steps": args.steps, "repeats": args.repeats,
        "baseline_seconds": baseline_times, "symbolic_seconds": symbolic_times,
        "baseline_median_seconds": baseline_median,
        "symbolic_median_seconds": symbolic_median,
        "overhead_ratio": symbolic_median / baseline_median,
        "baseline_plugin_sha256": sha256_file(baseline_plugin),
        "symbolic_plugin_sha256": sha256_file(symbolic_plugin),
        "symbolic_parameter_sha256": materialized["parameter_sha256"],
    }
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
