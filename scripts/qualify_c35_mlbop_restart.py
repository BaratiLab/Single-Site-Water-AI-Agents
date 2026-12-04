#!/usr/bin/env python3
"""Supplemental full-precision restart parity check for ML-BOP."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from qualify_c35_mlbop import (canonical_hash, common_setup, marker,
                               maximum_difference, parse_dump, restart_setup,
                               run_lammps, sampler, sha256_file)


def full_precision_dump(path: Path) -> str:
    fields = "id type xu yu zu vx vy vz fx fy fz"
    formats = "%d %d " + " ".join(["%.17g"] * 9)
    return (f"write_dump all custom {path} {fields} modify sort id "
            f"format line \"{formats}\"\n")


def initial_input(data: Path, parameter: Path, dump: Path, series: Path, *, steps: int,
                  seed: int, restart: Path | None = None) -> str:
    text = common_setup(data, parameter)
    text += f"velocity all create 298.15 {seed} mom yes rot no dist gaussian\n"
    text += "fix qualification_integrator all nve\n"
    text += sampler(series, 10)
    text += f"thermo 10\nrun {steps}\n"
    if restart is not None:
        text += f"write_restart {restart}\n"
    return text + marker() + full_precision_dump(dump)


def resumed_input(restart: Path, parameter: Path, dump: Path, series: Path, *, steps: int) -> str:
    text = restart_setup(restart, parameter)
    text += "fix qualification_integrator all nve\n"
    text += sampler(series, 10)
    text += f"thermo 10\nrun {steps}\n"
    return text + marker() + full_precision_dump(dump)


def qualify(args: argparse.Namespace) -> dict:
    protocol = json.loads(args.protocol.read_text())
    root, work = args.root.resolve(), args.work.resolve()
    if work.exists():
        raise ValueError(f"restart qualification directory already exists: {work}")
    work.mkdir(parents=True)
    data = root / protocol["system"]["coordinate_source"]
    parameter = root / protocol["model"]["parameter_file"]
    if sha256_file(data) != protocol["system"]["coordinate_source_sha256"]:
        raise ValueError("coordinate source hash mismatch")
    if sha256_file(parameter) != protocol["model"]["parameter_sha256"]:
        raise ValueError("parameter hash mismatch")
    target_library = root / "build/lammps-install/lib"
    seed = int(protocol["system"]["velocity_seed"])
    segments = protocol["segments"]

    continuous_dir = work / "continuous"
    continuous_dump = continuous_dir / "state.dump"
    continuous = run_lammps(
        args.target,
        initial_input(data, parameter, continuous_dump, continuous_dir / "series.dat",
                      steps=int(segments["continuous_steps"]), seed=seed),
        continuous_dir, target=True, target_library=target_library)

    first_dir = work / "first"
    checkpoint = first_dir / "checkpoint.restart"
    first = run_lammps(
        args.target,
        initial_input(data, parameter, first_dir / "state.dump", first_dir / "series.dat",
                      steps=int(segments["first_segment_steps"]), seed=seed, restart=checkpoint),
        first_dir, target=True, target_library=target_library)

    second_dir = work / "second"
    second_dump = second_dir / "state.dump"
    resumed = run_lammps(
        args.target,
        resumed_input(checkpoint, parameter, second_dump, second_dir / "series.dat",
                      steps=int(segments["second_segment_steps"])),
        second_dir, target=True, target_library=target_library)

    position_max, position_rms = maximum_difference(
        parse_dump(continuous_dump, ("xu", "yu", "zu")),
        parse_dump(second_dump, ("xu", "yu", "zu")))
    velocity_max, velocity_rms = maximum_difference(
        parse_dump(continuous_dump, ("vx", "vy", "vz")),
        parse_dump(second_dump, ("vx", "vy", "vz")))
    energy_delta = abs(continuous["etotal"] - resumed["etotal"])
    tolerances = protocol["tolerances"]
    passed = (position_max <= tolerances["position_max_absolute_A"]
              and velocity_max <= tolerances["velocity_max_absolute_A_ps"]
              and energy_delta <= tolerances["energy_absolute_eV"]
              and not first["dangerous_neighbor_builds"]
              and not resumed["dangerous_neighbor_builds"])
    artifacts = []
    for path in sorted(work.rglob("*")):
        if path.is_file():
            artifacts.append({"path": str(path.relative_to(work)), "bytes": path.stat().st_size,
                              "sha256": sha256_file(path)})
    report = {
        "schema_version": 1,
        "kind": "c35-mlbop-restart-parity-evidence",
        "protocol_name": protocol["name"],
        "protocol_sha256": canonical_hash(protocol),
        "target_executable_sha256": sha256_file(args.target),
        "observed": {
            "position_max_absolute_A": position_max,
            "position_rms_A": position_rms,
            "velocity_max_absolute_A_ps": velocity_max,
            "velocity_rms_A_ps": velocity_rms,
            "energy_absolute_eV": energy_delta,
            "checkpoint_sha256": sha256_file(checkpoint),
        },
        "passed": passed,
        "md_accounting": protocol["md_accounting"],
        "artifacts": artifacts,
    }
    report["evidence_sha256"] = canonical_hash(report)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = qualify(args)
    print(json.dumps({"passed": result["passed"], "observed": result["observed"],
                      "evidence_sha256": result["evidence_sha256"]}, indent=2, sort_keys=True))
    return 0 if result["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
