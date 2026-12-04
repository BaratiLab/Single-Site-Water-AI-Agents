"""Official LAMMPS Python-library runtime and host scheduling checks."""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import resource
import re
import struct
import shutil
import time
import math
from functools import lru_cache
from pathlib import Path
from typing import Mapping

from .commands import render_benchmark_phases, render_ensemble, render_setup
from .profile import (lammps_energy_to_kcal_mol, lammps_pressure_to_bar,
                      lammps_time_from_fs)
from .snapshots import prepare_snapshot, write_snapshot
from .store import sha256_file


class PreflightError(RuntimeError):
    pass


def physical_cores() -> list[int]:
    """Return one Linux logical CPU per physical (package, core) pair."""
    topology = Path("/sys/devices/system/cpu")
    selected: dict[tuple[str, str], int] = {}
    for cpu_path in sorted(topology.glob("cpu[0-9]*"), key=lambda p: int(p.name[3:])):
        cpu = int(cpu_path.name[3:])
        try:
            package = (cpu_path / "topology/physical_package_id").read_text().strip()
            core = (cpu_path / "topology/core_id").read_text().strip()
        except OSError:
            continue
        if hasattr(os, "sched_getaffinity") and cpu not in os.sched_getaffinity(0):
            continue
        selected.setdefault((package, core), cpu)
    return list(selected.values()) or sorted(os.sched_getaffinity(0) if hasattr(os, "sched_getaffinity") else range(os.cpu_count() or 1))


def verify_job_inputs(job: dict, root: Path, *, require_backend: bool = True) -> dict:
    root = Path(root)
    profile = job["execution_profile"]
    checks = {}
    model = job.get("model_execution") or profile["model"]
    for label, path_key, hash_key in (
        ("parameters", "parameter_file", "parameter_sha256"),
        ("model", "model_file", "model_sha256"),
        ("plugin_source", "plugin_source", "plugin_source_sha256"),
    ):
        if not model.get(path_key):
            continue
        path = root / model[path_key]
        checks[label] = path.is_file() and sha256_file(path) == model.get(hash_key)
    source = _source_spec(job)
    source_path = root / source[0]
    expected_source_hash = source[2]
    checks["coordinates"] = source_path.is_file() and (not expected_source_hash or sha256_file(source_path) == expected_source_hash)
    plugin = model.get("plugin")
    checks["plugin"] = not plugin or (root / plugin).is_file()
    version = _python_lammps_version(str(root))
    checks["python_module"] = version is not None
    checks["lammps_version"] = version == 20250722
    if require_backend and not all(checks.values()):
        failed = ", ".join(key for key, value in checks.items() if not value)
        raise PreflightError(f"execution preflight failed: {failed}")
    return checks


@lru_cache(maxsize=4)
def _python_lammps_version(root: str | None = None) -> int | None:
    try:
        module = load_lammps_module(Path(root)) if root else importlib.import_module("lammps")
        instance = module.lammps(cmdargs=["-log", "none", "-screen", "none"])
        try:
            return int(instance.version())
        finally:
            instance.close()
    except (ImportError, OSError, Exception):
        return None


def load_lammps_module(root: Path):
    """Configure the official wrapper to load this project's pinned library."""
    module = importlib.import_module("lammps")
    library = Path(root) / "build/lammps-install/lib/liblammps.so"
    if library.is_file():
        core = importlib.import_module("lammps.core")
        original = getattr(core, "_waterpot_original_cdll", core.CDLL)
        core._waterpot_original_cdll = original

        def project_cdll(path, *args, **kwargs):
            if str(path) == "liblammps.so":
                path = str(library)
            return original(path, *args, **kwargs)

        core.CDLL = project_cdll
    return module


def _source_spec(job: dict) -> tuple[str, list[int], str | None]:
    initial = job.get("initial_configuration") or {}
    path = initial.get("path") or initial.get("source") or initial.get("coordinate_source")
    factors = initial.get("replication_factors", [1, 1, 1])
    expected = initial.get("coordinate_source_sha256")
    if not path:
        raise PreflightError("job has no coordinate source")
    return path, factors, expected


def symbolic_runtime_diagnostics(lmp, model: Mapping[str, object]) -> dict | None:
    """Extract fail-closed symbolic-domain diagnostics from a v2 pair backend."""
    guard = model.get("symbolic_runtime_guard")
    if guard is None:
        return None
    if model.get("symbolic_bytecode_version") != 2 or guard.get("fail_closed") is not True:
        raise RuntimeError("symbolic execution profile lacks the v2 fail-closed runtime guard")
    names = {
        "maximum_coordination": "symbolic_max_coordination_observed",
        "minimum_effective_angular_stiffness_kJ_mol": "symbolic_min_effective_angular_stiffness",
        "coordination_limit": "symbolic_coordination_limit",
        "stiffness_floor_kJ_mol": "symbolic_stiffness_floor",
    }
    values = {key: lmp.extract_pair(name) for key, name in names.items()}
    required = ["maximum_coordination", "coordination_limit"]
    if guard.get("effective_angular_stiffness_guard"):
        required += ["minimum_effective_angular_stiffness_kJ_mol", "stiffness_floor_kJ_mol"]
    if any(values[name] is None or not math.isfinite(float(values[name])) for name in required):
        raise RuntimeError("symbolic pair backend did not expose finite runtime diagnostics")
    maximum = float(values["maximum_coordination"])
    limit = float(values["coordination_limit"])
    minimum = values["minimum_effective_angular_stiffness_kJ_mol"]
    floor = values["stiffness_floor_kJ_mol"]
    if guard.get("coordination_guard") and maximum > limit + 1e-12:
        raise RuntimeError("symbolic coordination domain exceeded without a backend failure")
    if guard.get("effective_angular_stiffness_guard") and float(minimum) <= float(floor):
        raise RuntimeError("symbolic stiffness floor crossed without a backend failure")
    return {
        "maximum_coordination": maximum,
        "coordination_limit": limit,
        "minimum_effective_angular_stiffness_kJ_mol": (
            None if minimum is None or not math.isfinite(float(minimum)) else float(minimum)),
        "stiffness_floor_kJ_mol": (
            None if floor is None or not math.isfinite(float(floor)) else float(floor)),
        "guard_passed": True,
    }


def estimated_artifact_bytes(job: dict) -> int:
    sites = int(job.get("sites", 512))
    steps = int(job.get("steps") or (job.get("maximum_production_ps", 200) * 1000 / job.get("timestep_fs", 1)))
    thermo = max(1, steps // int(job.get("thermo_interval_steps", 100))) * 256
    checkpoints = max(1, steps // int(job.get("checkpoint_interval_steps", 25000))) * sites * 64
    purposes = set(job.get("purposes", []))
    frames = (steps // 1000) * sites * 40 if ("rdf-295.15K" in purposes or "finite-size-reference" in purposes) else 0
    snapshot_and_state = sites * 192
    return int((thermo + checkpoints + frames + snapshot_and_state + 1024 * 1024) * 1.25)


def host_idle() -> tuple[bool, dict]:
    load = os.getloadavg()[0]
    first = _cpu_totals()
    time.sleep(1.0)
    second = _cpu_totals()
    total = second[0] - first[0]
    idle = second[1] - first[1]
    utilization = 0.0 if total <= 0 else 100.0 * (total - idle) / total
    return utilization < 5.0 and load <= 1.0, {"cpu_utilization_percent": utilization, "load_average_1m": load}


def wait_for_exclusive_host(store, *, timeout_seconds: int = 900, stable_seconds: int = 30) -> dict:
    deadline = time.monotonic() + timeout_seconds
    stable_since = None
    last = {}
    while time.monotonic() < deadline:
        running = [run for run in store.list_runs() if run["status"] == "running"]
        idle, last = host_idle()
        if not running and idle:
            stable_since = stable_since or time.monotonic()
            if time.monotonic() - stable_since >= stable_seconds:
                return last
        else:
            stable_since = None
    raise PreflightError(f"exclusive benchmark host did not become idle: {last}")


def _cpu_totals() -> tuple[int, int]:
    fields = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
    values = [int(value) for value in fields]
    return sum(values), values[3] + (values[4] if len(values) > 4 else 0)


class LammpsBackend:
    def __init__(self, root: Path, work: Path):
        module = load_lammps_module(Path(root))
        self.root, self.work = Path(root), Path(work)
        self.log_path = self.work / "lammps.log"
        self.lmp = module.lammps(cmdargs=["-log", str(self.log_path), "-screen", "none"])

    def commands(self, commands: list[str]) -> None:
        for command in commands:
            self.lmp.command(command)

    def run(self, job: dict, *, checkpoint: Path | None = None) -> dict:
        unit_style = str(job["execution_profile"]["system"]["units"])
        if checkpoint is None:
            source, factors, _ = _source_spec(job)
            snapshot = prepare_snapshot(self.root / source, factors, density_g_cm3=job.get("density_g_cm3"))
            snapshot_path = self.work / f"snapshot-{snapshot.sha256}.data"
            write_snapshot(snapshot, snapshot_path)
            self.commands(render_setup(job, snapshot_path, self.root))
            self.lmp.command(f"velocity all create {job.get('temperature_K', 298.15)} {job.get('seed', 927119)} mom yes rot no dist gaussian")
            state_hash = snapshot.sha256
        else:
            profile = job["execution_profile"]
            system, neighbor = profile["system"], profile["neighbor"]
            model = job.get("model_execution") or profile["model"]
            commands = [f"units {system['units']}", f"atom_style {system['atom_style']}",
                        "boundary " + " ".join(system["boundary"])]
            if model.get("plugin"):
                commands.append(f"plugin load {self.root / model['plugin']}")
            commands.append(f"read_restart {checkpoint}")
            commands.append(f"pair_style {model['pair_style']}")
            coeff = " ".join(
                str(self.root / value) if value == model.get("parameter_file") else str(value)
                for value in model.get("pair_coeff", ["*", "*", model["parameter_file"]]))
            commands.append("pair_coeff " + coeff)
            commands += [f"neighbor {neighbor['skin_A']} {neighbor['style']}",
                         f"neigh_modify every {neighbor['every']} delay {neighbor['delay']} check {'yes' if neighbor['check'] else 'no'}",
                         f"timestep {lammps_time_from_fs(job.get('timestep_fs', 1.0), system['units']):.15g}"]
            self.commands(commands)
            state_hash = sha256_file(checkpoint)
        if job.get("protocol", "").startswith("baseline-v0-one-core"):
            prepare, measured = render_benchmark_phases(job)
            self.commands(prepare)
            started = time.monotonic()
            self.commands(measured)
            wall = time.monotonic() - started
            self.lmp.flush_buffers()
            pressure_atm = float(self.lmp.get_thermo("press"))
            temperature = float(self.lmp.get_thermo("temp"))
            energy = float(self.lmp.get_thermo("pe"))
            log = self.log_path.read_text()
            neighbor_builds = re.findall(r"Neighbor list builds\s*=\s*(\d+)", log)
            dangerous = re.findall(r"Dangerous builds\s*=\s*(\d+)", log)
            steps = int(job.get("measured_steps", 10000))
            return {"snapshot_sha256": state_hash, "state_sha256": self._state_sha256(),
                    "steps": steps, "wall_seconds": wall,
                    "lammps_loop_seconds": self._last_loop_time(),
                    "atom_steps_per_second": int(job.get("sites", 512)) * steps / wall,
                    "ns_per_day": (steps * float(job.get("timestep_fs", 1.0)) * 1e-6) / wall * 86400,
                    "potential_energy_kcal_mol": lammps_energy_to_kcal_mol(energy, unit_style),
                    "pressure_bar": lammps_pressure_to_bar(pressure_atm, unit_style), "temperature_K": temperature,
                    "finite_state": all(math.isfinite(value) for value in (energy, pressure_atm, temperature)),
                    "neighbor_builds": int(neighbor_builds[-1]) if neighbor_builds else None,
                    "dangerous_neighbor_builds": int(dangerous[-1]) if dangerous else None,
                    "symbolic_runtime": symbolic_runtime_diagnostics(
                        self.lmp, job.get("model_execution") or job["execution_profile"]["model"])}
        ensemble = job.get("ensemble", "nvt")
        steps = int(job.get("steps") or job.get("production_ps", 200.0) * 1000 / job.get("timestep_fs", 1.0))
        thermo_interval = int(job.get("thermo_interval_steps", 100))
        checkpoint_interval = int(job.get("checkpoint_interval_steps", 25000))
        if checkpoint is None and not job.get("steps") and job.get("equilibration_ps"):
            self.commands(render_ensemble({**job, "ensemble": ensemble}, fix_id="equilibration"))
            equilibration_steps = int(job["equilibration_ps"] * 1000 / job.get("timestep_fs", 1.0))
            self.lmp.command("thermo 0")
            self.lmp.command(f"run {equilibration_steps}")
            self.lmp.command("unfix equilibration")
            self.lmp.command("reset_timestep 0")
        self.commands(render_ensemble({**job, "ensemble": ensemble}))
        self.lmp.command(f"thermo {thermo_interval}")
        start_step = int(self.lmp.get_thermo("step")) if checkpoint else 0
        remaining = max(0, steps - start_step)
        purposes = set(job.get("purposes", []))
        capture_coordinates = "rdf-295.15K" in purposes or "finite-size-reference" in purposes
        structure_interval = int(job.get("structure_interval_steps", 1000))
        current = start_step
        thermo_path = self.work / f"thermo-{start_step + 1:09d}-{steps:09d}.jsonl"
        with thermo_path.open("w") as thermo_stream:
            while remaining:
                increment = min(thermo_interval, remaining)
                self.lmp.command(f"run {increment}")
                current += increment
                remaining -= increment
                pressure = float(self.lmp.get_thermo("press"))
                temperature_sample = float(self.lmp.get_thermo("temp"))
                sample = {"step": current, "temperature_K": temperature_sample,
                          "pressure_bar": lammps_pressure_to_bar(pressure, unit_style),
                          "potential_energy_kcal_mol": lammps_energy_to_kcal_mol(
                              float(self.lmp.get_thermo("pe")), unit_style),
                          "volume_A3": float(self.lmp.get_thermo("vol"))}
                thermo_stream.write(json.dumps(sample, sort_keys=True) + "\n")
                thermo_stream.flush()
                if capture_coordinates and current % structure_interval == 0:
                    frame = self.work / f"coordinates-{current:09d}.lammpstrj"
                    self.lmp.command(f"write_dump all custom {frame} id type x y z modify sort id")
                if current % checkpoint_interval == 0 and remaining:
                    self.lmp.command(f"write_restart {self.work / f'checkpoint-{current}.restart'}")
        pressure_atm = float(self.lmp.get_thermo("press"))
        temperature = float(self.lmp.get_thermo("temp"))
        potential_energy = float(self.lmp.get_thermo("pe"))
        checkpoint_path = self.work / f"checkpoint-{steps}.restart"
        self.lmp.command(f"write_restart {checkpoint_path}")
        self.lmp.flush_buffers()
        log = self.log_path.read_text()
        neighbor_builds = re.findall(r"Neighbor list builds\s*=\s*(\d+)", log)
        dangerous = re.findall(r"Dangerous builds\s*=\s*(\d+)", log)
        return {"snapshot_sha256": state_hash, "start_step": start_step, "steps": steps,
                "state_sha256": self._state_sha256(),
                "potential_energy_kcal_mol": lammps_energy_to_kcal_mol(potential_energy, unit_style),
                "pressure_bar": lammps_pressure_to_bar(pressure_atm, unit_style), "temperature_K": temperature,
                "finite_state": all(math.isfinite(value) for value in (pressure_atm, temperature, potential_energy)),
                "neighbor_builds": int(neighbor_builds[-1]) if neighbor_builds else None,
                "dangerous_neighbor_builds": int(dangerous[-1]) if dangerous else None,
                "symbolic_runtime": symbolic_runtime_diagnostics(
                    self.lmp, job.get("model_execution") or job["execution_profile"]["model"]),
                "checkpoint": str(checkpoint_path)}

    def close(self) -> None:
        self.lmp.close()

    def _last_loop_time(self) -> float:
        matches = re.findall(r"^Loop time of\s+([0-9.eE+-]+)\s+on", self.log_path.read_text(), re.MULTILINE)
        if not matches:
            raise RuntimeError("LAMMPS did not report a loop time for the measured run")
        return float(matches[-1])

    def _state_sha256(self) -> str:
        count = int(self.lmp.get_natoms())
        digest = hashlib.sha256()
        for name in ("x", "v"):
            values = self.lmp.gather_atoms(name, 1, 3)
            for index in range(3 * count):
                digest.update(struct.pack("<d", float(values[index])))
        return digest.hexdigest()


def impose_feasibility_limits(job: dict) -> None:
    if job.get("stage") != "feasibility":
        return
    maximum = int(float(job["maximum_memory_gib"]) * 1024**3)
    resource.setrlimit(resource.RLIMIT_AS, (maximum, maximum))
