#!/usr/bin/env python3
"""Replay the three archived round-six jobs using the benchmark's Linux build."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[variable] = "1"

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot.runtime import load_lammps_module, physical_cores
from waterpot.store import sha256_file

CASES = {
    "c21": ("round6_fit/baseline_seed0", "potentials/lineage-c21.params", 298.15, 3261101, 40000),
    "mW-polynomial": ("round6_fit/baseline_seed1", "potentials/lineage-mw-polynomial.params", 298.15, 3261212, 40000),
    "c34": ("round6_validation/experimental295", "frozen_model.params", 295.15, 228119, 60000),
}


def replay(case, release, source, output, core):
    os.sched_setaffinity(0, {core})
    folder, params, temperature, seed, steps = CASES[case]
    original = release / "outputs/cg_water" / folder
    params = ROOT / params
    if sha256_file(params) != sha256_file(original / "trajectory.params"):
        raise RuntimeError(f"{case}: frozen parameter file differs from the archive")
    lmp = load_lammps_module(ROOT).lammps(cmdargs=["-screen", "none", "-log", str(output.with_suffix(".log"))])
    pressures, frames, boxes = [], [], []
    try:
        lmp.commands_list([
            "units real", "atom_style atomic", "boundary p p p", "atom_modify map array sort 0 0",
            f'read_data "{original / "trajectory.data"}"',
            f'plugin load "{ROOT / "build/cg_joint_rebuilt.so"}"', "pair_style cg/joint",
            f'pair_coeff * * "{params}"', "neighbor 1 bin", "neigh_modify every 1 delay 0 check yes",
            "thermo_style custom step temp pe ke etotal press vol", "thermo 1000", "timestep 1",
            f"velocity all create {temperature} {seed} mom yes rot no dist gaussian",
            "fix int all nve", f"fix bath all langevin {temperature} {temperature} 200.0 {seed + 13} zero yes",
            "run 10000",
        ])
        for index in range(steps // 100):
            lmp.command("run 100 pre no post no")
            pressures.append(lmp.get_thermo("press") * 1.01325)
            if case == "c34" and index % 5 == 0:
                lo, hi, *_ = lmp.extract_box()
                boxes.append(np.asarray(hi) - lo)
                frames.append(np.asarray(lmp.gather_atoms("x", 1, 3)).reshape(-1, 3).copy())
    finally:
        lmp.close()
    if case == "c34":
        sys.path.insert(0, str(source / "outputs/cg_water/round6_validation"))
        from skinner_rdf import compare, rdf_blocks
        r, g, block_g = rdf_blocks(frames, boxes)
        result, *_ = compare(r, g, block_g)
        expected = json.loads((original / "REPORT.json").read_text())["experimental_RDF"]
        metric = "RMSE_Skinner_2p4_5.8_shellaveraged"
        se = metric + "_delete_block_jackknife_SE_descriptive"
        old, old_se = expected[metric], expected[se]
        new, new_se = result[metric], result[se]
        unit = "dimensionless"
    else:
        def mean_se(values):
            means = np.asarray([np.mean(b) for b in np.array_split(values, 10)])
            return float(np.mean(means)), float(np.std(means, ddof=1) / np.sqrt(len(means)))
        with np.load(original / "trajectory.npz") as trajectory:
            old, old_se = mean_se(trajectory["pressure_bar"])
        new, new_se = mean_se(pressures)
        metric, unit = "production mean pressure", "bar"
    # The original binaries were Update 4 on macOS. The benchmark uses Update 3
    # on Linux. Compare short-run estimates within two combined descriptive SEs.
    delta = new - old
    tolerance = 2 * float(np.hypot(old_se, new_se))
    report = {"case": case, "metric": metric, "unit": unit, "historical_mean": old,
              "historical_se": old_se, "replay_mean": new, "replay_se": new_se,
              "difference": delta, "comparison_tolerance": tolerance, "passed": abs(delta) <= tolerance,
              "initial_data_sha256": sha256_file(original / "trajectory.data"),
              "parameter_sha256": sha256_file(params),
              "seed": seed, "temperature_K": temperature, "equilibration_ps": 10,
              "production_ps": steps / 1000, "sample_interval_ps": .1,
              "langevin_friction_ps_inverse": 5.0}
    output.write_text(json.dumps(report, indent=2) + "\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--release", required=True, type=Path)
    p.add_argument("--source", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--case", choices=CASES)
    p.add_argument("--core", type=int)
    args = p.parse_args()
    if args.case:
        replay(args.case, args.release, args.source, args.output, args.core)
        return
    args.output.mkdir(parents=True, exist_ok=True)
    cores = physical_cores()[10:13]
    if len(cores) < len(CASES):
        raise RuntimeError("Three distinct replay cores are required")
    def start(item):
        case, core = item
        out = args.output / f"{case}.json"
        subprocess.run([sys.executable, __file__, "--release", str(args.release), "--source",
                        str(args.source), "--output", str(out), "--case", case, "--core", str(core)],
                       check=True)
        return json.loads(out.read_text())
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(start, zip(CASES, cores, strict=True)))
    report = {"kind": "lineage-historical-reproduction", "passed": all(case["passed"] for case in results),
              "cases": results, "historical_build": "LAMMPS 22 Jul 2025 Update 4 (macOS)",
              "replay_build": "LAMMPS 22 Jul 2025 Update 3 (Linux)", "workers": 3,
              "plugin_sha256": sha256_file(ROOT / "build/cg_joint_rebuilt.so"),
              "comparison": "absolute difference <= 2 times quadrature of descriptive standard errors"}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
