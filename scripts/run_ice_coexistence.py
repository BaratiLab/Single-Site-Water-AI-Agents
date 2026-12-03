#!/usr/bin/env python3
"""Run and analyze orthorhombic ice Ih–liquid coexistence scouts at 1 bar."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import subprocess

import numpy as np
from scipy.spatial import cKDTree


ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "build/lammps-install"
MODELS = {
    "c36": ("real", "cg/joint", "manuscript/potential/c36.params", ""),
    "c35": ("real", "cg/joint", "manuscript/potential/c35.params", ""),
    "mW": ("real", "sw", "potentials/mW.sw", "MW"),
    "ML-mW": ("metal", "sw", "potentials/ML-mW.sw", "WT"),
    "ML-BOP": ("metal", "tersoff", "potentials/WT_ML-BOP.tersoff", "WT"),
}
SCOUT_TEMPERATURES = {
    "c36": [235.15, 255.15, 275.15, 295.15],
    "c35": [235.15, 255.15, 275.15, 295.15],
    "mW": [258.15, 273.15, 288.15],
    "ML-mW": [274.15, 289.15, 304.15],
    "ML-BOP": [258.15, 273.15, 288.15],
}


def ideal_ice(repeats, face="basal"):
    """Eight oxygen sites in the rectangular representation of the Ih cell."""
    a, c = 4.518, 7.357
    unit = np.array([a, np.sqrt(3) * a, c])
    hexagonal = np.array([[0, 0, 0], [0, 0, 3/8], [2/3, 1/3, 1/2], [2/3, 1/3, 7/8]])
    rectangular = hexagonal.copy()
    rectangular[:, 0] -= hexagonal[:, 1] / 2
    rectangular[:, 1] /= 2
    basis = np.concatenate((rectangular, rectangular + [0.5, 0.5, 0]))
    basis = (basis + [0, 0, 1/16]) % 1
    offsets = np.array(list(product(*(range(n) for n in repeats))))
    positions = ((offsets[:, None, :] + basis) * unit).reshape(-1, 3)
    # An even permutation keeps a right-handed cell with the interface normal at z.
    axes = [0, 1, 2] if face == "basal" else [2, 0, 1]
    return positions[:, axes], (unit * repeats)[axes]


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


def lammps_input(model, plugin, temperature, stage, seed, equil_ps, prod_ps):
    units, style, parameters, element = MODELS[model]
    time_unit, pressure = (1.0, 1 / 1.01325) if units == "real" else (0.001, 1.0)
    pressure_axes = "aniso" if stage == "solid" else "z" if stage == "slab" else "iso"
    bath = f"{pressure_axes} {pressure:.12f} {pressure:.12f} {1000*time_unit:g}"
    start_temp = 450.0 if stage == "liquid" else temperature
    setup = [
        f"units {units}", "atom_style atomic", "atom_modify map array sort 0 0",
        "boundary p p p", "read_data start.data",
    ]
    if style == "cg/joint":
        setup.append(f'plugin load "{plugin}"')
    setup.extend([
        f"pair_style {style}", f'pair_coeff * * "{ROOT / parameters}" {element}',
        "neighbor 2.0 bin", "neigh_modify every 1 delay 0 check yes",
        f"timestep {time_unit}", "thermo 1000",
        "thermo_style custom step temp press pxx pyy pzz density enthalpy lx ly lz",
        "thermo_modify flush yes lost error",
        f"velocity all create {start_temp} {seed} mom yes dist gaussian",
    ])
    if stage == "liquid":
        # A dense NVT melt avoids evaporating the initial reservoir at 450 K.
        setup.extend([
            f"fix melt all nvt temp 450 450 {100*time_unit:g}", "run 30000", "unfix melt",
            f"fix cool all npt temp 450 {temperature} {100*time_unit:g} {bath}",
            "run 20000", "unfix cool",
        ])
    setup.extend([
        f"fix bath all npt temp {temperature} {temperature} {100*time_unit:g} {bath}",
        f"run {1000*equil_ps}", "unfix bath", "reset_timestep 0",
        f"fix bath all npt temp {temperature} {temperature} {100*time_unit:g} {bath}",
        "variable rho equal density", "variable h equal enthalpy/atoms",
        "fix series all ave/time 10 100 1000 v_rho v_h file thermo.tsv",
        "dump coordinates all custom 5000 coordinates.dump x y z",
        "dump_modify coordinates sort id format float %.10f",
        f"run {1000*prod_ps}", "write_dump all custom final.dump x y z modify sort id",
    ])
    return "\n".join(setup) + "\n"


def integrate(directory, model, stage, config, state):
    directory.mkdir(parents=True, exist_ok=True)
    input_text = lammps_input(model, config["plugin"], state["temperature"], stage,
                              state["seed"], config["equil_ps"], config["prod_ps"])
    if (directory / "complete").exists():
        if (directory / "run.in").read_text() != input_text:
            raise ValueError(f"Simulation settings changed for {directory}")
        return
    if stage == "slab":
        def final_frame(phase):
            _, positions, box = next(frames(directory.parent / phase / "final.dump"))
            return positions, box
        positions, box = assemble(final_frame("solid"), final_frame("liquid"))
    else:
        positions, box = ideal_ice(config["repeats"], config["face"])
    write_data(directory / "start.data", positions, box)
    (directory / "run.in").write_text(input_text)
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = f'{config["lammps"].parent.parent / "lib"}:' + env.get("LD_LIBRARY_PATH", "")
    env["OMP_NUM_THREADS"] = "1"
    with (directory / "screen.txt").open("w") as log:
        result = subprocess.run([config["lammps"], "-in", "run.in", "-log", "none"],
                                cwd=directory, env=env, stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"LAMMPS exited {result.returncode}: {directory / 'screen.txt'}")
    (directory / "complete").touch()


def measure(directory, model, stage, state):
    observations = []
    for step, positions, box in frames(directory / "coordinates.dump"):
        ih, ic = ice_labels(positions, box)
        observations.append((step / 1000, ih.mean(), ic.mean()))
    step, positions, box = next(frames(directory / "final.dump"))
    if step / 1000 > observations[-1][0]:
        ih, ic = ice_labels(positions, box)
        observations.append((step / 1000, ih.mean(), ic.mean()))
    np.savetxt(directory / "ice.tsv", observations, delimiter="\t", fmt="%.7g",
               header="time_ps\tIh_fraction\tIc_fraction")
    values = np.array(observations)
    fraction = values[:, 1:].sum(axis=1)
    # The central-trajectory slope is descriptive. Seeds are the independent units.
    midpoint = max(1, len(fraction) // 4)
    selection = slice(midpoint, None)
    slope = np.polyfit(values[selection, 0], fraction[selection], 1)[0]
    thermo = np.loadtxt(directory / "thermo.tsv")
    density, enthalpy = thermo[len(thermo) // 2:, 1:].mean(axis=0)
    energy_conversion = 4.184 if MODELS[model][0] == "real" else 96.485332
    return {**state, "model": model, "stage": stage, "initial_ice_fraction": fraction[0],
            "final_ice_fraction": fraction[-1], "mean_ice_fraction": fraction.mean(),
            "ice_fraction_change_per_ns": slope * 1000, "density_g_cm3": density,
            "enthalpy_kJ_mol": enthalpy * energy_conversion}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", choices=["smoke", "scout"])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--lammps", type=Path, default=INSTALL / "bin/lmp")
    parser.add_argument("--plugin", type=Path, default=ROOT / "build/cg_joint_ice.so")
    parser.add_argument("--models", nargs="+", choices=MODELS, default=list(MODELS))
    parser.add_argument("--temperatures", nargs="+", type=float, help="Override the model-specific grid")
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--replicas", type=int)
    parser.add_argument("--equil-ps", type=int)
    parser.add_argument("--prod-ps", type=int)
    parser.add_argument("--bulk-prod-ps", type=int, help="Optional shorter bulk series for slab preparation")
    parser.add_argument("--repeats", nargs=3, type=int, default=[4, 3, 4])
    parser.add_argument("--face", choices=["basal", "prism"], default="basal")
    parser.add_argument("--seed-base", type=int, default=36100001)
    args = parser.parse_args()
    smoke = args.campaign == "smoke"
    config = {
        "lammps": args.lammps.resolve(), "plugin": args.plugin.resolve(), "repeats": args.repeats,
        "face": args.face,
        "equil_ps": args.equil_ps if args.equil_ps is not None else (10 if smoke else 50),
        "prod_ps": args.prod_ps if args.prod_ps is not None else (10 if smoke else 500),
    }
    replicas = args.replicas if args.replicas is not None else (1 if smoke else 3)
    bulk_prod = args.bulk_prod_ps if args.bulk_prod_ps is not None else config["prod_ps"]
    if min(config["prod_ps"], bulk_prod) < 10 or config["equil_ps"] < 1 or replicas < 1 or args.workers < 1:
        parser.error("need at least 10 ps production, 1 ps equilibration, one replica, and one worker")
    if min(args.repeats) < 1 or min(ideal_ice(args.repeats)[1]) <= 12:
        parser.error("each orthogonal box length must exceed the 12 Å c36 cutoff diameter")
    if replicas > 33:
        parser.error("at most 33 replicas fit the seed spacing")
    states = []
    for model in args.models:
        temperatures = args.temperatures or ([273.15] if smoke else SCOUT_TEMPERATURES[model])
        if (any(not np.isfinite(t) or t <= 0 for t in temperatures) or len(temperatures) > 100
                or len({f"{t:.2f}" for t in temperatures}) != len(temperatures)):
            parser.error("need distinct positive temperatures with unique two-decimal labels")
        for index, temperature in enumerate(temperatures):
            for replica in range(replicas):
                seed = args.seed_base + 10000 * list(MODELS).index(model) + 100 * index + 3 * replica
                states.append((model, temperature, replica, seed))
    args.output.mkdir(parents=True, exist_ok=True)
    runner = Path(__file__).resolve()
    paths = [config["lammps"], config["plugin"], config["lammps"].parent.parent / "lib/liblammps.so.0", runner]
    paths.extend(ROOT / MODELS[model][2] for model in args.models)
    manifest = {**config, "campaign": args.campaign, "states": states, "pressure_bar": 1.0,
                "bulk_prod_ps": bulk_prod,
                "sha256": {str(path): sha256(path.read_bytes()).hexdigest() for path in paths}}
    metadata = json.dumps(manifest, indent=2, default=str) + "\n"
    manifest_path = args.output / "manifest.json"
    if manifest_path.exists() and manifest_path.read_text() != metadata:
        parser.error("output contains a different run manifest")
    manifest_path.write_text(metadata)
    (args.output / "runner_at_launch.py").write_bytes(runner.read_bytes())

    def run_state(item):
        model, temperature, replica, seed = item
        directory = args.output / model / f"{temperature:.2f}-r{replica}"
        measurements = []
        for offset, stage in enumerate(("solid", "liquid", "slab")):
            state = {"temperature": temperature, "replica": replica, "seed": seed + offset}
            stage_config = config if stage == "slab" else {**config, "prod_ps": bulk_prod}
            integrate(directory / stage, model, stage, stage_config, state)
            measurements.append(measure(directory / stage, model, stage, state))
        summary = json.dumps(measurements, indent=2) + "\n"
        (directory / "summary.json").write_text(summary)
        print(f"{model} {temperature:.2f} K r{replica}: " + ", ".join(
            f"{m['stage']} {m['initial_ice_fraction']:.3f}→{m['final_ice_fraction']:.3f}"
            for m in measurements), flush=True)
        return measurements

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(run_state, states))
    (args.output / "results.json").write_text(json.dumps(sum(results, []), indent=2) + "\n")


if __name__ == "__main__":
    main()
