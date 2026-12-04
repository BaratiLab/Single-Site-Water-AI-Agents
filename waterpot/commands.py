"""LAMMPS command rendering shared by the Python-library backend and tests."""
from __future__ import annotations

from pathlib import Path

from .profile import lammps_pressure_from_bar, lammps_time_from_fs


def render_setup(job: dict, snapshot: Path, root: Path) -> list[str]:
    profile = job["execution_profile"]
    system, neighbor = profile["system"], profile["neighbor"]
    model_name = job.get("model", profile["model"]["name"])
    model = job.get("model_execution") or profile["model"]
    commands = [
        f"units {system['units']}", f"atom_style {system['atom_style']}",
        "boundary " + " ".join(system["boundary"]), "atom_modify map array sort 0 0.0",
        f"read_data {snapshot}", f"neighbor {neighbor['skin_A']} {neighbor['style']}",
        f"neigh_modify every {neighbor['every']} delay {neighbor['delay']} check {'yes' if neighbor['check'] else 'no'}"
    ]
    if model.get("plugin"):
        plugin = root / model["plugin"]
        commands.append(f"plugin load {plugin}")
    pair_coeff = " ".join(
        str(root / value) if value == model.get("parameter_file") else str(value)
        for value in model.get("pair_coeff", ["*", "*", model["parameter_file"]]))
    commands += [f"pair_style {model['pair_style']}", f"pair_coeff {pair_coeff}"]
    timestep = lammps_time_from_fs(job.get("timestep_fs", 1.0), system["units"])
    commands += [f"mass 1 {system['mass_g_mol']}", f"timestep {timestep:.15g}"]
    return commands


def render_ensemble(job: dict, *, fix_id: str = "integrator") -> list[str]:
    temperature = job.get("temperature_K", 298.15)
    units = job.get("execution_profile", {}).get("system", {}).get("units", "real")
    tdamp = lammps_time_from_fs(job.get("thermostat_damping_fs", 100.0), units)
    if job["ensemble"] == "nvt":
        return [f"fix {fix_id} all nvt temp {temperature} {temperature} {tdamp:.15g}"]
    if job["ensemble"] == "npt":
        pressure = lammps_pressure_from_bar(job["target_pressure_bar"], units)
        pdamp = lammps_time_from_fs(job["barostat_damping_fs"], units)
        return [f"fix {fix_id} all npt temp {temperature} {temperature} {tdamp:.15g} iso {pressure:.15g} {pressure:.15g} {pdamp:.15g}"]
    if job["ensemble"] == "nve":
        return [f"fix {fix_id} all nve"]
    raise ValueError(f"unsupported ensemble: {job['ensemble']}")


def render_benchmark_phases(job: dict) -> tuple[list[str], list[str]]:
    prep = job["execution"]["integration"]["preparation"]
    measured = job["execution"]["integration"]["measurement"]
    prepare = [
        f"velocity all create {prep['temperature_start_K']} {job['initial_configuration']['velocity_seed']} mom yes rot no dist gaussian",
        f"fix preparation all nvt temp {prep['temperature_start_K']} {prep['temperature_stop_K']} {prep['thermostat_damping_fs']}",
        f"run {prep['steps']}", "unfix preparation"
    ]
    timing = ["reset_timestep 0", "thermo 0", "fix measurement all nve", f"run {measured['steps']}", "unfix measurement"]
    return prepare, timing
