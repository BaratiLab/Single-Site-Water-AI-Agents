#!/usr/bin/env python3
"""Matched one-core timing of the five benchmark-v2 models on an otherwise idle host."""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot import benchmark_v2 as bv2  # noqa: E402
from waterpot.commands import render_ensemble, render_setup  # noqa: E402
from waterpot.coordination_response import save  # noqa: E402
from waterpot.optimization import content_hash  # noqa: E402
from waterpot.runtime import host_idle, load_lammps_module  # noqa: E402
from waterpot.snapshots import prepare_snapshot, write_snapshot  # noqa: E402

REPORT_PATH = ROOT / "reports/c35-benchmark-v2-timing.json"
REPETITIONS = 7
CORE = 4
PREPARATION_STEPS = 2000
MEASURED_STEPS = {512: 5000, 4096: 1000}
SEED = 35899001


def _measure(label: str, sites: int, profile: dict, density: float, work: str, output: str) -> None:
    os.sched_setaffinity(0, {CORE})
    factors = [1, 1, 1] if sites == 512 else [2, 2, 2]
    snapshot = prepare_snapshot(ROOT / "frozen_start512.data", factors, density_g_cm3=density)
    path = Path(work) / f"{label}-{sites}.data"
    write_snapshot(snapshot, path)
    job = {"execution_profile": profile, "timestep_fs": 1.0, "temperature_K": 298.15,
           "thermostat_damping_fs": 100.0, "ensemble": "nvt"}
    lmp = load_lammps_module(ROOT).lammps(cmdargs=["-screen", "none", "-log", "none"])
    try:
        lmp.commands_list(render_setup(job, path, ROOT))
        lmp.command(f"velocity all create 298.15 {SEED} mom yes rot no dist gaussian")
        lmp.commands_list(render_ensemble(job, fix_id="preparation"))
        lmp.command("thermo 0")
        lmp.command(f"run {PREPARATION_STEPS}")
        lmp.command("unfix preparation")
        lmp.command("fix measurement all nve")
        steps = MEASURED_STEPS[sites]
        started = time.perf_counter()
        lmp.command(f"run {steps}")
        wall = time.perf_counter() - started
        Path(output).write_text(json.dumps({"wall_seconds": wall, "steps": steps,
                                            "ns_per_day": steps * 1e-6 / wall * 86400,
                                            "temperature_K": float(lmp.get_thermo("temp"))}))
    finally:
        lmp.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="skip the idle-host check (not for reported numbers)")
    args = parser.parse_args()
    idle, load = host_idle()
    if not idle and not args.force:
        raise SystemExit(f"host is not idle, refusing to time: {load}")
    protocol = bv2.load_protocol()
    profiles = bv2.model_profiles(protocol)
    densities = protocol["blocks"]["diffusion"]["density_g_cm3"]
    cases = [(label, sites) for label in bv2.MODELS for sites in (512, 4096)]
    work = ROOT / ".waterpot/timing-work"
    work.mkdir(parents=True, exist_ok=True)
    context = mp.get_context("spawn")
    samples = {f"{label}/N{sites}": [] for label, sites in cases}
    for repetition in range(REPETITIONS):
        shift = repetition % len(cases)
        for label, sites in cases[shift:] + cases[:shift]:
            output = work / "sample.json"
            output.unlink(missing_ok=True)
            process = context.Process(target=_measure, args=(label, sites, profiles[label],
                                                             float(densities[label]), str(work), str(output)))
            process.start()
            process.join()
            if process.exitcode != 0:
                raise SystemExit(f"timing failed for {label} at {sites} sites")
            samples[f"{label}/N{sites}"].append(json.loads(output.read_text()))
    summary = {}
    for key, values in samples.items():
        rates = [value["ns_per_day"] for value in values]
        summary[key] = {"median_ns_per_day": statistics.median(rates), "min_ns_per_day": min(rates),
                        "max_ns_per_day": max(rates)}
    for key in summary:
        reference = summary[f"mW/N{key.split('/N')[1]}"]["median_ns_per_day"]
        summary[key]["relative_to_mW"] = summary[key]["median_ns_per_day"] / reference
    report = {"kind": "c35-benchmark-v2-timing", "core": CORE, "repetitions": REPETITIONS,
              "measured_steps": MEASURED_STEPS, "preparation_steps": PREPARATION_STEPS,
              "idle_check": {"passed": idle, **load, "forced": args.force},
              "profiles_sha256": {label: profiles[label]["sha256"] for label in bv2.MODELS},
              "summary": summary, "samples": samples}
    report["report_sha256"] = content_hash(report)
    save(REPORT_PATH, report)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
