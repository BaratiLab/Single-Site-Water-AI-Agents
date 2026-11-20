#!/usr/bin/env python3
"""Run the bounded ML-BOP numerical qualification; never the production matrix."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
from pathlib import Path
from typing import Iterable


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_hash(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def common_setup(data: Path, parameter: Path) -> str:
    return f"""units metal
atom_style atomic
boundary p p p
atom_modify map array sort 0 0.0
read_data {data}
pair_style tersoff
pair_coeff * * {parameter} WT
mass 1 18.01528
neighbor 2.0 bin
neigh_modify delay 0 every 1 check yes
timestep 0.001
thermo_style custom step atoms temp pe ke etotal press pxx pyy pzz pxy pxz pyz vol density
thermo_modify format float %.17g flush yes lost error
"""


def restart_setup(restart: Path, parameter: Path) -> str:
    return f"""units metal
atom_style atomic
boundary p p p
atom_modify map array sort 0 0.0
read_restart {restart}
pair_style tersoff
pair_coeff * * {parameter} WT
neighbor 2.0 bin
neigh_modify delay 0 every 1 check yes
timestep 0.001
thermo_style custom step atoms temp pe ke etotal press pxx pyy pzz pxy pxz pyz vol density
thermo_modify format float %.17g flush yes lost error
"""


def marker() -> str:
    names = ("pe", "ke", "etotal", "temp", "press", "pxx", "pyy", "pzz",
             "pxy", "pxz", "pyz", "vol", "density")
    definitions = "\n".join(f"variable q_{name} equal {name}" for name in names)
    values = " ".join(f"{name}=${{q_{name}}}" for name in names)
    return f"{definitions}\nprint \"QUAL_RESULT {values}\"\n"


def sampler(path: Path, interval: int) -> str:
    names = ("step", "temp", "pe", "ke", "etotal", "press", "vol", "density")
    definitions = "\n".join(f"variable q_{name} equal {name}" for name in names)
    values = " ".join(f"v_q_{name}" for name in names)
    return (f"{definitions}\n"
            f"fix qualification_sampler all ave/time {interval} 1 {interval} {values} "
            f"file {path} mode scalar\n")


def run_lammps(executable: Path, text: str, directory: Path, *, target: bool,
               target_library: Path) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    input_path = directory / "in.qualification"
    log_path = directory / "lammps.log"
    if input_path.exists() or log_path.exists():
        if not input_path.is_file() or input_path.read_text() != text or not log_path.is_file():
            raise RuntimeError(f"qualification resume evidence mismatch: {directory}")
    else:
        input_path.write_text(text)
        environment = os.environ.copy()
        if target:
            previous = environment.get("LD_LIBRARY_PATH")
            environment["LD_LIBRARY_PATH"] = str(target_library) + (f":{previous}" if previous else "")
        completed = subprocess.run(
            [str(executable), "-in", str(input_path), "-log", str(log_path), "-screen", "none"],
            cwd=directory, env=environment, text=True, capture_output=True, timeout=300)
        if completed.returncode:
            raise RuntimeError(
                f"LAMMPS failed in {directory.name}: {completed.stderr}\n{completed.stdout}\n"
                f"{log_path.read_text() if log_path.exists() else ''}")
    log = log_path.read_text()
    matches = re.findall(r"QUAL_RESULT\s+([^\n]+)", log)
    result = {}
    if matches:
        for item in matches[-1].split():
            name, value = item.split("=", 1)
            result[name] = float(value)
    result["dangerous_neighbor_builds"] = sum(
        int(value) for value in re.findall(r"Dangerous builds\s*=\s*(\d+)", log))
    return result


def parse_dump(path: Path, fields: Iterable[str]) -> dict[int, list[float]]:
    requested = list(fields)
    lines = Path(path).read_text().splitlines()
    header_index = next(index for index, line in enumerate(lines) if line.startswith("ITEM: ATOMS "))
    names = lines[header_index].split()[2:]
    indices = [names.index(name) for name in requested]
    count = int(lines[header_index - 5])
    rows = {}
    for line in lines[header_index + 1:header_index + 1 + count]:
        values = line.split()
        identifier = int(values[names.index("id")])
        rows[identifier] = [float(values[index]) for index in indices]
    if len(rows) != count:
        raise ValueError(f"invalid dump: {path}")
    return rows


def parse_series(path: Path) -> list[dict]:
    names = ("step", "temp", "pe", "ke", "etotal", "press", "vol", "density")
    rows = []
    for line in Path(path).read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        values = [float(value) for value in line.split()]
        if len(values) == len(names) + 1 and values[0] == values[1]:
            values.pop(1)
        if len(values) != len(names):
            raise ValueError(f"invalid qualification series row: {line}")
        rows.append(dict(zip(names, values)))
    if not rows:
        raise ValueError(f"empty qualification series: {path}")
    return rows


def maximum_difference(left: dict[int, list[float]], right: dict[int, list[float]]) -> tuple[float, float]:
    if set(left) != set(right):
        raise ValueError("state atom IDs differ")
    differences = [abs(a - b) for identifier in left
                   for a, b in zip(left[identifier], right[identifier])]
    maximum = max(differences, default=0.0)
    rms = math.sqrt(sum(value * value for value in differences) / len(differences)) if differences else 0.0
    return maximum, rms


def within(observed: float, absolute: float, relative: float, reference: float) -> bool:
    return observed <= max(absolute, relative * abs(reference))


def static_input(data: Path, parameter: Path, dump: Path, *, displacement: float = 0.0) -> str:
    move = ""
    if displacement:
        move = (f"group qualification_displaced id 1\n"
                f"displace_atoms qualification_displaced move {displacement:.17g} 0 0 units box\n")
    return (common_setup(data, parameter) + move + "thermo 1\nrun 0\n" + marker()
            + f"write_dump all custom {dump} id type x y z fx fy fz modify sort id\n")


def dynamic_input(data: Path, parameter: Path, dump: Path, series: Path, *, steps: int,
                  interval: int, ensemble: str, seed: int, pre_nvt_steps: int = 0,
                  restart: Path | None = None) -> str:
    text = common_setup(data, parameter)
    text += f"velocity all create 298.15 {seed} mom yes rot no dist gaussian\n"
    if pre_nvt_steps:
        text += ("fix qualification_prepare all nvt temp 298.15 298.15 0.1\n"
                 f"thermo {max(10, interval)}\nrun {pre_nvt_steps}\n"
                 "unfix qualification_prepare\nreset_timestep 0\n")
    if ensemble == "nve":
        text += "fix qualification_integrator all nve\n"
    elif ensemble == "nvt":
        text += "fix qualification_integrator all nvt temp 298.15 298.15 0.1\n"
    elif ensemble == "npt":
        text += "fix qualification_integrator all npt temp 298.15 298.15 0.1 iso 1 1 1\n"
    else:
        raise ValueError(ensemble)
    text += sampler(series, interval)
    text += f"thermo {interval}\nrun {steps}\n"
    if restart is not None:
        text += f"write_restart {restart}\n"
    text += marker()
    text += f"write_dump all custom {dump} id type x y z vx vy vz fx fy fz modify sort id\n"
    return text


def resume_input(restart: Path, parameter: Path, dump: Path, series: Path, *, steps: int,
                 interval: int) -> str:
    text = restart_setup(restart, parameter)
    text += "fix qualification_integrator all nve\n"
    text += sampler(series, interval)
    text += f"thermo {interval}\nrun {steps}\n" + marker()
    text += f"write_dump all custom {dump} id type x y z vx vy vz fx fy fz modify sort id\n"
    return text


def two_atom_data(path: Path, distance: float) -> None:
    path.write_text(f"""ML-BOP cutoff qualification

2 atoms
1 atom types

0 20 xlo xhi
0 20 ylo yhi
0 20 zlo zhi

Masses

1 18.01528

Atoms # atomic

1 1 5 5 5
2 1 {5 + distance:.17g} 5 5
""")


def artifact_manifest(root: Path, excluded: set[Path]) -> list[dict]:
    result = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.resolve() not in excluded:
            result.append({"path": str(path.relative_to(root)), "bytes": path.stat().st_size,
                           "sha256": sha256_file(path)})
    return result


def qualify(args: argparse.Namespace) -> dict:
    root = args.root.resolve()
    work = args.work.resolve()
    if work.exists() and not args.resume:
        raise ValueError(f"qualification work directory already exists: {work}")
    work.mkdir(parents=True, exist_ok=args.resume)
    protocol = json.loads(args.protocol.read_text())
    checks = protocol["checks"]
    data = root / protocol["system"]["coordinate_source"]
    parameter = root / protocol["model"]["parameter_file"]
    if sha256_file(data) != protocol["system"]["coordinate_source_sha256"]:
        raise ValueError("coordinate source hash mismatch")
    if sha256_file(parameter) != protocol["model"]["parameter_sha256"]:
        raise ValueError("parameter hash mismatch")
    if sha256_file(args.target) != protocol["target"]["executable_sha256"]:
        raise ValueError("target executable hash mismatch")
    seed = int(protocol["system"]["velocity_seed"])
    library = root / "build/lammps-install/lib"
    outcomes = {}

    # Published-reference versus current-target static parity.
    static = {}
    for label, executable, target in (("reference", args.reference, False),
                                      ("target", args.target, True)):
        directory = work / f"static-{label}"
        dump = directory / "state.dump"
        result = run_lammps(executable, static_input(data, parameter, dump), directory,
                            target=target, target_library=library)
        static[label] = {"thermo": result, "forces": parse_dump(dump, ("fx", "fy", "fz"))}
    parity = checks["reference_target_static_parity"]
    energy_delta = abs(static["reference"]["thermo"]["pe"] - static["target"]["thermo"]["pe"])
    force_max, force_rms = maximum_difference(static["reference"]["forces"], static["target"]["forces"])
    tensor_names = ("pxx", "pyy", "pzz", "pxy", "pxz", "pyz")
    tensor_max = max(abs(static["reference"]["thermo"][name] - static["target"]["thermo"][name])
                     for name in tensor_names)
    outcomes["reference_target_static_parity"] = {
        "observed": {"energy_absolute_eV": energy_delta,
                     "force_max_absolute_eV_A": force_max,
                     "force_rms_eV_A": force_rms,
                     "pressure_tensor_max_absolute_bar": tensor_max,
                     "reference_potential_energy_eV": static["reference"]["thermo"]["pe"],
                     "target_potential_energy_eV": static["target"]["thermo"]["pe"]},
        "passed": (within(energy_delta, parity["energy_absolute_eV"], parity["energy_relative"],
                          static["reference"]["thermo"]["pe"])
                   and force_max <= parity["force_max_absolute_eV_A"]
                   and force_rms <= parity["force_rms_eV_A"]
                   and tensor_max <= parity["pressure_tensor_max_absolute_bar"]
                   and not static["reference"]["thermo"]["dangerous_neighbor_builds"]
                   and not static["target"]["thermo"]["dangerous_neighbor_builds"])}

    # Independent central finite-difference force check against the target force.
    finite = checks["finite_difference_force"]
    displaced = {}
    for label, displacement in (("minus", -float(finite["displacement_A"])),
                                ("plus", float(finite["displacement_A"]))):
        directory = work / f"finite-{label}"
        dump = directory / "state.dump"
        displaced[label] = run_lammps(
            args.target, static_input(data, parameter, dump, displacement=displacement), directory,
            target=True, target_library=library)
    numerical_force = -(displaced["plus"]["pe"] - displaced["minus"]["pe"]) / (
        2.0 * float(finite["displacement_A"]))
    analytic_force = static["target"]["forces"][int(finite["atom_id"])][0]
    fd_delta = abs(numerical_force - analytic_force)
    outcomes["finite_difference_force"] = {
        "observed": {"numerical_force_eV_A": numerical_force,
                     "analytic_force_eV_A": analytic_force,
                     "absolute_error_eV_A": fd_delta},
        "passed": within(fd_delta, finite["absolute_eV_A"], finite["relative"], analytic_force)}

    # Smooth outer-cutoff behavior for the published R+D value.
    cutoff = checks["outer_cutoff_continuity"]
    cutoff_results = {}
    for label, distance in (
            ("inside", float(cutoff["outer_cutoff_A"]) - float(cutoff["probe_delta_A"])),
            ("outside", float(cutoff["outer_cutoff_A"]) + float(cutoff["probe_delta_A"]))):
        directory = work / f"cutoff-{label}"
        directory.mkdir(exist_ok=True)
        cutoff_data = directory / "two.data"
        two_atom_data(cutoff_data, distance)
        input_text = static_input(cutoff_data, parameter, directory / "state.dump")
        thermo = run_lammps(args.target, input_text, directory,
                            target=True, target_library=library)
        forces = parse_dump(directory / "state.dump", ("fx", "fy", "fz"))
        cutoff_results[label] = {"energy_eV": thermo["pe"],
                                 "force_max_eV_A": max(abs(value) for row in forces.values() for value in row)}
    outcomes["outer_cutoff_continuity"] = {
        "observed": cutoff_results,
        "passed": (abs(cutoff_results["inside"]["energy_eV"]) <= cutoff["inside_energy_absolute_eV"]
                   and cutoff_results["inside"]["force_max_eV_A"] <= cutoff["inside_force_absolute_eV_A"]
                   and abs(cutoff_results["outside"]["energy_eV"]) <= cutoff["outside_energy_absolute_eV"]
                   and cutoff_results["outside"]["force_max_eV_A"] <= cutoff["outside_force_absolute_eV_A"])}

    # Bitwise-oriented serial repeatability on two independently launched target runs.
    repeat = checks["serial_repeatability"]
    repeat_results = []
    for index in (1, 2):
        directory = work / f"repeat-{index}"
        dump, series = directory / "state.dump", directory / "series.dat"
        thermo = run_lammps(
            args.target, dynamic_input(data, parameter, dump, series,
                                       steps=int(repeat["nve_steps_per_run"]), interval=10,
                                       ensemble="nve", seed=seed), directory,
            target=True, target_library=library)
        repeat_results.append({"thermo": thermo,
                               "position": parse_dump(dump, ("x", "y", "z")),
                               "velocity": parse_dump(dump, ("vx", "vy", "vz")),
                               "state_sha256": sha256_file(dump)})
    repeat_position, _ = maximum_difference(repeat_results[0]["position"], repeat_results[1]["position"])
    repeat_velocity, _ = maximum_difference(repeat_results[0]["velocity"], repeat_results[1]["velocity"])
    repeat_energy = abs(repeat_results[0]["thermo"]["etotal"] - repeat_results[1]["thermo"]["etotal"])
    outcomes["serial_repeatability"] = {
        "observed": {"position_max_absolute_A": repeat_position,
                     "velocity_max_absolute_A_ps": repeat_velocity,
                     "energy_absolute_eV": repeat_energy,
                     "state_sha256_1": repeat_results[0]["state_sha256"],
                     "state_sha256_2": repeat_results[1]["state_sha256"]},
        "passed": (repeat_position <= repeat["position_max_absolute_A"]
                   and repeat_velocity <= repeat["velocity_max_absolute_A_ps"]
                   and repeat_energy <= repeat["energy_absolute_eV"])}

    # Continuous versus checkpoint/restart trajectory parity.
    restart_check = checks["restart_parity"]
    continuous_dir = work / "restart-continuous"
    continuous_dump, continuous_series = continuous_dir / "state.dump", continuous_dir / "series.dat"
    continuous = run_lammps(
        args.target, dynamic_input(data, parameter, continuous_dump, continuous_series,
                                   steps=int(restart_check["continuous_steps"]), interval=10,
                                   ensemble="nve", seed=seed), continuous_dir,
        target=True, target_library=library)
    first_dir = work / "restart-first"
    restart_path = first_dir / "checkpoint.restart"
    first = run_lammps(
        args.target, dynamic_input(data, parameter, first_dir / "state.dump", first_dir / "series.dat",
                                   steps=int(restart_check["first_segment_steps"]), interval=10,
                                   ensemble="nve", seed=seed, restart=restart_path), first_dir,
        target=True, target_library=library)
    second_dir = work / "restart-second"
    resumed_dump, resumed_series = second_dir / "state.dump", second_dir / "series.dat"
    resumed = run_lammps(
        args.target, resume_input(restart_path, parameter, resumed_dump, resumed_series,
                                  steps=int(restart_check["second_segment_steps"]), interval=10), second_dir,
        target=True, target_library=library)
    restart_position, _ = maximum_difference(
        parse_dump(continuous_dump, ("x", "y", "z")), parse_dump(resumed_dump, ("x", "y", "z")))
    restart_velocity, _ = maximum_difference(
        parse_dump(continuous_dump, ("vx", "vy", "vz")), parse_dump(resumed_dump, ("vx", "vy", "vz")))
    restart_energy = abs(continuous["etotal"] - resumed["etotal"])
    outcomes["restart_parity"] = {
        "observed": {"position_max_absolute_A": restart_position,
                     "velocity_max_absolute_A_ps": restart_velocity,
                     "energy_absolute_eV": restart_energy,
                     "checkpoint_sha256": sha256_file(restart_path)},
        "passed": (restart_position <= restart_check["position_max_absolute_A"]
                   and restart_velocity <= restart_check["velocity_max_absolute_A_ps"]
                   and restart_energy <= restart_check["energy_absolute_eV"]
                   and not first["dangerous_neighbor_builds"])}

    # NVE drift after short NVT preparation.
    drift = checks["nve_energy_drift"]
    nve_dir = work / "nve-drift"
    nve_series = nve_dir / "series.dat"
    nve = run_lammps(
        args.target, dynamic_input(data, parameter, nve_dir / "state.dump", nve_series,
                                   steps=int(drift["nve_steps"]), interval=int(drift["sample_interval_steps"]),
                                   ensemble="nve", seed=seed,
                                   pre_nvt_steps=int(drift["nvt_equilibration_steps"])), nve_dir,
        target=True, target_library=library)
    nve_rows = parse_series(nve_series)
    initial_energy = nve_rows[0]["etotal"]
    absolute_drift = max(abs(row["etotal"] - initial_energy) for row in nve_rows)
    per_site_drift = absolute_drift / int(protocol["system"]["sites"])
    relative_drift = absolute_drift / max(abs(initial_energy), 1e-30)
    temperatures = [row["temp"] for row in nve_rows]
    outcomes["nve_energy_drift"] = {
        "observed": {"samples": len(nve_rows), "absolute_drift_eV": absolute_drift,
                     "maximum_absolute_drift_eV_per_site": per_site_drift,
                     "maximum_relative_drift": relative_drift,
                     "temperature_minimum_K": min(temperatures),
                     "temperature_maximum_K": max(temperatures)},
        "passed": (per_site_drift <= drift["maximum_absolute_drift_eV_per_site"]
                   and relative_drift <= drift["maximum_relative_drift"]
                   and min(temperatures) >= drift["temperature_range_K"][0]
                   and max(temperatures) <= drift["temperature_range_K"][1]
                   and not nve["dangerous_neighbor_builds"])}

    # Short NVT and NPT smoke behavior; these are stability checks, not property estimates.
    for name, ensemble in (("short_nvt_smoke", "nvt"), ("short_npt_smoke", "npt")):
        spec = checks[name]
        directory = work / name.replace("short_", "")
        series = directory / "series.dat"
        result = run_lammps(
            args.target, dynamic_input(data, parameter, directory / "state.dump", series,
                                       steps=int(spec["steps"]), interval=int(spec["sample_interval_steps"]),
                                       ensemble=ensemble, seed=seed), directory,
            target=True, target_library=library)
        rows = parse_series(series)
        tail = rows[len(rows) // 2:]
        temperatures = [row["temp"] for row in rows]
        mean_temperature = sum(row["temp"] for row in tail) / len(tail)
        observed = {"samples": len(rows), "mean_temperature_K": mean_temperature,
                    "temperature_minimum_K": min(temperatures),
                    "temperature_maximum_K": max(temperatures),
                    "mean_pressure_bar": sum(row["press"] for row in tail) / len(tail),
                    "density_minimum_g_cm3": min(row["density"] for row in rows),
                    "density_maximum_g_cm3": max(row["density"] for row in rows),
                    "density_final_g_cm3": rows[-1]["density"]}
        passed = (abs(mean_temperature - protocol["system"]["temperature_K"])
                  <= spec["mean_temperature_absolute_error_K"]
                  and min(temperatures) >= spec["temperature_range_K"][0]
                  and max(temperatures) <= spec["temperature_range_K"][1]
                  and not result["dangerous_neighbor_builds"])
        if ensemble == "npt":
            passed = (passed
                      and observed["density_minimum_g_cm3"] >= spec["density_range_g_cm3"][0]
                      and observed["density_maximum_g_cm3"] <= spec["density_range_g_cm3"][1]
                      and abs(observed["mean_pressure_bar"]) <= spec["maximum_mean_pressure_absolute_bar"])
        outcomes[name] = {"observed": observed, "passed": passed}

    total_md_ps = (
        2 * repeat["nve_steps_per_run"]
        + restart_check["continuous_steps"] + restart_check["first_segment_steps"] + restart_check["second_segment_steps"]
        + drift["nvt_equilibration_steps"] + drift["nve_steps"]
        + checks["short_nvt_smoke"]["steps"] + checks["short_npt_smoke"]["steps"]
    ) * protocol["system"]["timestep_fs"] / 1000.0
    if total_md_ps > protocol["md_accounting"]["maximum_total_ps"]:
        raise RuntimeError("qualification MD exceeded its frozen bound")
    report = {
        "schema_version": 1,
        "kind": "c35-mlbop-numerical-qualification-evidence",
        "protocol_name": protocol["name"],
        "protocol_sha256": canonical_hash(protocol),
        "executables": {
            "reference": {"path": str(args.reference), "sha256": sha256_file(args.reference)},
            "target": {"path": str(args.target), "sha256": sha256_file(args.target)},
        },
        "inputs": {"coordinates_sha256": sha256_file(data),
                   "parameters_sha256": sha256_file(parameter)},
        "outcomes": outcomes,
        "all_passed": all(value["passed"] for value in outcomes.values()),
        "md_accounting": {"total_ps": total_md_ps,
                          "maximum_total_ps": protocol["md_accounting"]["maximum_total_ps"],
                          "production_matrix_jobs": 0,
                          "counts_toward_coefficient_campaign": False,
                          "counts_toward_symbolic_unlock": False},
    }
    output = args.output.resolve()
    report["artifacts"] = artifact_manifest(work, {output})
    report["evidence_sha256"] = canonical_hash(report)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    result = qualify(args)
    print(json.dumps({"all_passed": result["all_passed"],
                      "evidence_sha256": result["evidence_sha256"],
                      "md_total_ps": result["md_accounting"]["total_ps"],
                      "outcomes": {name: value["passed"] for name, value in result["outcomes"].items()}},
                     indent=2, sort_keys=True))
    return 0 if result["all_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
