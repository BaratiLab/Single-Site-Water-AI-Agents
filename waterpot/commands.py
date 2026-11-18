"""LAMMPS command rendering shared by the Python-library backend and tests."""
from __future__ import annotations

from pathlib import Path

from .profile import bar_to_atmosphere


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
    if model_name == "native-mw":
        commands += [f"pair_style {model['pair_style']}", "pair_coeff " + " ".join(str(root / x) if x == model.get("parameter_file") else str(x) for x in model["pair_coeff"])]
    else:
        plugin = root / model["plugin"]
        commands += [f"plugin load {plugin}", f"pair_style {model['pair_style']}", f"pair_coeff * * {root / model['parameter_file']}"]
    commands += [f"mass 1 {system['mass_g_mol']}", f"timestep {job.get('timestep_fs', 1.0)}"]
    return commands


def render_ensemble(job: dict, *, fix_id: str = "integrator") -> list[str]:
    temperature = job.get("temperature_K", 298.15)
    tdamp = job.get("thermostat_damping_fs", 100.0)
    if job["ensemble"] == "nvt":
        return [f"fix {fix_id} all nvt temp {temperature} {temperature} {tdamp}"]
    if job["ensemble"] == "npt":
        pressure = bar_to_atmosphere(job["target_pressure_bar"])
        pdamp = job["barostat_damping_fs"]
        return [f"fix {fix_id} all npt temp {temperature} {temperature} {tdamp} iso {pressure:.15g} {pressure:.15g} {pdamp}"]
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
