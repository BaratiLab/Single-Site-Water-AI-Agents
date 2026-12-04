#!/usr/bin/env python3
"""Run the frozen ice coexistence smoke matrix only."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from waterpot.benchmark_v2 import load_protocol, model_profiles
from waterpot.commands import render_setup
from waterpot.profile import lammps_pressure_from_bar, lammps_time_from_fs

PROTOCOL = Path("protocols/ice-coexistence-v1.json")
OUTPUT = ROOT / ".waterpot/ice-coexistence-v1/smoke"


def ideal_ice(repeats):
    """Basal-normal orthorhombic representation with eight sites per cell."""
    a, c = 4.518, 7.357
    unit = np.array([a, np.sqrt(3) * a, c])
    basis = np.array([[0, 0, 0], [0, 0, 3/8], [0.5, 1/6, 1/2], [0.5, 1/6, 7/8]])
    basis = (np.concatenate((basis, basis + [0.5, 0.5, 0])) + [0, 0, 1/16]) % 1
    offsets = np.array(list(product(*(range(n) for n in repeats))))
    return ((offsets[:, None, :] + basis) * unit).reshape(-1, 3), unit * repeats


def write_data(path, positions, box):
    header = ["Single-site water", "", f"{len(positions)} atoms", "1 atom types", ""]
    header.extend(f"0 {length:.12f} {axis}lo {axis}hi" for length, axis in zip(box, "xyz"))
    with path.open("w") as handle:
        handle.write("\n".join(header) + "\n\nMasses\n\n1 18.01528\n\nAtoms # atomic\n\n")
        rows = np.column_stack((np.arange(1, len(positions) + 1), np.ones(len(positions)), positions))
        np.savetxt(handle, rows, fmt="%d %d %.12f %.12f %.12f")


def frames(path):
    with path.open() as handle:
        while handle.readline():
            step = int(handle.readline())
            handle.readline()
            count = int(handle.readline())
            handle.readline()
            bounds = np.loadtxt(handle, max_rows=3)
            handle.readline()
            positions = np.loadtxt(handle, max_rows=count)
            box = bounds[:, 1] - bounds[:, 0]
            yield step, (positions - bounds[:, 0]) % box, box


def ice_labels(positions, box):
    """Return the strict Ih and Ic assignments of the CHILL+ bond criteria."""
    distances, neighbors = cKDTree(positions, boxsize=box).query(positions, k=5)
    neighbors = neighbors[:, 1:]
    bonds = positions[neighbors] - positions[:, None, :]
    bonds -= box * np.rint(bonds / box)
    bonds /= distances[:, 1:, None]

    # The spherical-harmonic addition theorem gives the q3 dot product
    # by summing P3 over pairs of bond directions. Its prefactor cancels.
    def legendre_sum(cosines):
        return (0.5 * cosines * (5 * cosines**2 - 3)).sum(axis=(-1, -2))

    self_cosines = np.einsum("iac,ibc->iab", bonds, bonds)
    neighbor_cosines = np.einsum("iac,ijbc->ijab", bonds, bonds[neighbors])
    norms = np.sqrt(np.maximum(legendre_sum(self_cosines), 0))
    normalization = norms[:, None] * norms[neighbors]
    correlations = np.full_like(normalization, np.nan)
    np.divide(legendre_sum(neighbor_cosines), normalization, out=correlations, where=normalization > 0)
    staggered = (correlations <= -0.8).sum(axis=1)
    eclipsed = ((correlations >= -0.35) & (correlations <= 0.25)).sum(axis=1)
    return (staggered == 3) & (eclipsed == 1), staggered == 4


def assemble(solid, liquid):
    solid_xyz, solid_box = solid
    liquid_xyz, liquid_box = liquid
    liquid_box = liquid_box.copy()
    volume = np.prod(liquid_box)
    liquid_box[:2] = solid_box[:2]
    liquid_box[2] = volume / np.prod(liquid_box[:2])
    liquid_xyz = liquid_xyz * (liquid_box / liquid[1])
    # Keep a 2.15 Å minimum *normal* separation at each periodic join.
    # The subsequent fixed-area pressure equilibration closes the joins.
    solid_xyz = solid_xyz.copy()
    solid_xyz[:, 2] -= solid_xyz[:, 2].min()
    liquid_xyz[:, 2] += solid_xyz[:, 2].max() + 2.15 - liquid_xyz[:, 2].min()
    box = np.array([*solid_box[:2], liquid_xyz[:, 2].max() + 2.15])
    return np.concatenate((solid_xyz, liquid_xyz)), box


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, content):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(content, indent=2, allow_nan=False) + "\n")
    pending.replace(path)


def qualified_inputs():
    protocol_file = ROOT / PROTOCOL
    protocol = json.loads(protocol_file.read_text())
    seed_path = Path(protocol["seed_manifest"]["path"])
    script_path = Path(__file__).relative_to(ROOT)
    freeze = git("log", "-1", "--format=%H", "--", str(PROTOCOL)).decode().strip()
    if not freeze:
        raise RuntimeError("A committed protocol is required before any MD")
    for path in (PROTOCOL, seed_path, script_path):
        if git("show", f"{freeze}:{path}") != (ROOT / path).read_bytes():
            raise RuntimeError(f"Freeze mismatch: {path}")
    expected = dict(protocol["engine"]["sha256"])
    for key in ("seed_manifest", "benchmark_protocol", "liquid_density_source", "model_identity_source"):
        record = protocol[key]
        expected[record["path"]] = record["sha256"]
    profiles = model_profiles(load_protocol())
    verified = {}
    for name, info in protocol["models"].items():
        profile = profiles[info["benchmark_label"]]
        model = profile["model"]
        if profile["sha256"] != info["execution_profile_sha256"]:
            raise RuntimeError(f"Frozen execution profile drift: {name}")
        for field in ("parameter", "model"):
            if f"{field}_path" in info:
                expected[info[f"{field}_path"]] = info[f"{field}_sha256"]
                expected[model[f"{field}_file"]] = info[f"{field}_sha256"]
        parameter = info["parameter_path"]
        verified[name] = {**profile, "model": {**model, "parameter_file": parameter, "pair_coeff":
            [parameter if value == model["parameter_file"] else value for value in model["pair_coeff"]]}}
    for path, checksum in expected.items():
        if digest(ROOT / path) != checksum:
            raise RuntimeError(f"Frozen input digest mismatch: {path}")
    return protocol, json.loads((ROOT / seed_path).read_text()), verified, freeze


def render(protocol, profile, stage, temperature, seed):
    smoke = protocol["smoke"]
    units = profile["system"]["units"]
    dt = lammps_time_from_fs(protocol["timestep_fs"], units)
    tdamp = lammps_time_from_fs(protocol["thermostat_damping_fs"], units)
    pdamp = lammps_time_from_fs(protocol["barostat_damping_fs"], units)
    pressure = lammps_pressure_from_bar(protocol["pressure_bar"], units)
    axes = protocol["pressure_coupling"][stage]
    pbar = f"{axes} {pressure:.15g} {pressure:.15g} {pdamp:.15g}"
    hot = smoke["liquid_melt_K"]
    start = hot if stage == "liquid" else temperature
    steps = lambda ps: round(1000 * ps / protocol["timestep_fs"])
    commands = render_setup({"execution_profile": profile, "timestep_fs": protocol["timestep_fs"]},
                            Path("start.data"), ROOT)
    commands += ["thermo 1000", "thermo_style custom step temp pxx pyy pzz density enthalpy lx ly lz",
                 "thermo_modify flush yes lost error",
                 f"velocity all create {start} {seed} mom yes rot no dist gaussian"]
    if stage == "liquid":
        commands += [f"fix melt all nvt temp {hot} {hot} {tdamp}", f"run {steps(smoke['liquid_melt_ps'])}",
                     "unfix melt", f"fix cool all npt temp {hot} {temperature} {tdamp} {pbar}",
                     f"run {steps(smoke['liquid_cool_ps'])}", "unfix cool"]
    eq, prod = (steps(smoke[f"{kind}_ps_by_stage"][stage]) for kind in ("equilibration", "production"))
    interval = steps(smoke["output_interval_ps"])
    commands += [f"fix bath all npt temp {temperature} {temperature} {tdamp} {pbar}", f"run {eq}",
                 "variable rho equal density", "variable h equal enthalpy/atoms",
                 f"fix observables all ave/time 100 {interval//100} {interval} v_rho v_h file thermo.tsv",
                 f"dump frames all custom {interval} coordinates.dump x y z",
                 "dump_modify frames sort id format float %.12f flush yes", f"run {prod}"]
    # LAMMPS retains the NPT extended state across equilibration and output.
    return "\n".join(commands) + "\n"


def integrate(model, stage, protocol, profile, temperature, seed, positions, box):
    directory = OUTPUT / model / stage
    directory.mkdir(parents=True)
    write_data(directory / "start.data", positions, box)
    (directory / "run.in").write_text(render(protocol, profile, stage, temperature, seed))
    engine = ROOT / "build/lammps-install"
    env = {**os.environ, "OMP_NUM_THREADS": "1", "LD_LIBRARY_PATH": str(engine / "lib")}
    started = time.monotonic()
    with (directory / "screen.txt").open("w") as log:
        process = subprocess.run([engine / "bin/lmp", "-in", "run.in", "-log", "none"], cwd=directory,
                                 env=env, stdout=log, stderr=subprocess.STDOUT)
    wall = time.monotonic() - started
    smoke = protocol["smoke"]
    integrated = sum(int(x) for x in re.findall(r"Loop time of .*? for (\d+) steps", (directory / "screen.txt").read_text()))
    record = {"stage": stage, "seed": seed, "sites": len(positions), "wall_s": wall,
              "integrated_steps_from_completed_segments": integrated,
              "integrated_ps": integrated * protocol["timestep_fs"] / 1000,
              "returncode": process.returncode, "path": str(directory.relative_to(ROOT))}
    if process.returncode:
        return {**record, "status": "failed", "reason": "LAMMPS exit; see screen.txt"}, None
    trajectory = list(frames(directory / "coordinates.dump"))
    labels = [[float(x.mean()) for x in ice_labels(positions, box)] for _, positions, box in trajectory]
    lengths = np.array([box for _, _, box in trajectory])
    checks = smoke["checks"]
    if stage == "solid":
        passed = min(x[0] for x in labels) >= checks["solid_strict_Ih_min"]
    elif stage == "liquid":
        passed = max(map(sum, labels)) <= checks["liquid_strict_ice_max"]
    else:
        lo, hi = checks["slab_initial_strict_ice_range"]
        final_lo, final_hi = checks["slab_final_strict_ice_range"]
        passed = (lo <= sum(labels[0]) <= hi and final_lo <= sum(labels[-1]) <= final_hi
                  and np.max(np.abs(lengths[:, :2] - box[:2])) <= checks["lateral_tolerance_A"])
    record.update(status="pass" if passed else "failed", initial_strict_fractions=labels[0],
                  final_strict_fractions=labels[-1], mean_lengths_A=lengths[1:].mean(axis=0).tolist(),
                  max_lateral_drift_A=np.max(np.abs(lengths[:, :2]-box[:2])).item(),
                  mean_density_g_cm3=float(np.loadtxt(directory / "thermo.tsv")[:, 1].mean()))
    if not passed:
        record["reason"] = "frozen phase/geometry check"
    save(directory / "summary.json", record)
    return record, trajectory[-1][1:]


def run_model(model, protocol, profile, seeds):
    temperature = protocol["smoke"]["temperature_K"][model]
    base = ideal_ice(protocol["geometry"]["base_repeats"])
    records, phases = {}, {}
    for stage in ("solid", "liquid", "slab"):
        seed = seeds[stage]
        try:
            if stage != "slab":
                starting = base
            elif all(records[x]["status"] == "pass" for x in ("solid", "liquid")):
                positions, solid_box = phases["solid"]
                lattice = solid_box.copy()
                lattice[:2] = records["solid"]["mean_lengths_A"][:2]
                starting = assemble((positions * (lattice / solid_box), lattice), phases["liquid"])
            else:
                records[stage] = {"stage": stage, "seed": seed, "status": "skipped",
                                  "reason": "a prerequisite bulk phase failed"}
                break
            records[stage], phases[stage] = integrate(model, stage, protocol, profile, temperature, seed, *starting)
        except Exception as exc:
            records[stage] = {"stage": stage, "seed": seed, "status": "failed",
                              "reason": f"{type(exc).__name__}: {exc}"}
        print(model, stage, records[stage]["status"], flush=True)
    save(OUTPUT / model / "summary.json", records)
    return model, records


def main():
    protocol, seed_manifest, profiles, freeze = qualified_inputs()
    if OUTPUT.exists():
        raise RuntimeError(f"Smoke output already exists: {OUTPUT}")
    load = os.getloadavg()
    available = len(os.sched_getaffinity(0))
    workers = min(len(profiles), protocol["engine"]["max_workers"])
    if available < workers + protocol["engine"]["reserved_workers_for_lineage"] or load[0] + workers > available:
        raise RuntimeError(f"Insufficient host capacity: load {load}, available CPUs {available}")
    OUTPUT.mkdir(parents=True)
    preflight = {"load_1_5_15": load, "available_cpus": available, "workers": workers,
                 "reserved_workers_for_lineage": protocol["engine"]["reserved_workers_for_lineage"],
                 "analysis_commit": freeze, "protocol_sha256": digest(ROOT / PROTOCOL)}
    print(json.dumps(preflight), flush=True)
    save(OUTPUT / "preflight.json", preflight)
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        runs = [pool.submit(run_model, name, protocol, profile, seed_manifest["smoke_seeds"][name])
                for name, profile in profiles.items()]
        results = dict(job.result() for job in runs)
    save(OUTPUT / "results.json", {**preflight, "elapsed_wall_s": time.monotonic()-started, "models": results})
    return int(any(job["status"] != "pass" for jobs in results.values() for job in jobs.values()))


if __name__ == "__main__":
    sys.exit(main())
