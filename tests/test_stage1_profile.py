import copy
import json
from pathlib import Path

import pytest

from waterpot.campaigns import benchmark_plan, convergence_plan
from waterpot.commands import render_benchmark_phases, render_ensemble
from waterpot.profile import atmosphere_to_bar, bar_to_atmosphere, content_hash, load_execution_profile, resolve_job
from waterpot.snapshots import prepare_snapshot
from waterpot.execution import compare_parity
from waterpot.runtime import physical_cores, wait_for_exclusive_host, PreflightError
from waterpot.store import Store

ROOT = Path(__file__).parents[1]


def test_profile_is_resolved_before_job_hashing():
    profile = load_execution_profile(ROOT / "protocols/execution-c34-v1.json")
    job = {"id": "eos-old", "ensemble": "nvt", "sites": 512}
    first = resolve_job(job, profile)
    changed = copy.deepcopy(profile)
    changed["neighbor"]["skin_A"] = 1.1
    changed["sha256"] = content_hash({key: value for key, value in changed.items() if key != "sha256"})
    assert first["id"] != resolve_job(job, changed)["id"]
    assert first["execution_profile"]["backend"] == "lammps-python-library"


def test_pressure_conversion_and_exact_npt_mapping():
    assert atmosphere_to_bar(bar_to_atmosphere(123.4)) == pytest.approx(123.4)
    command = render_ensemble({"ensemble": "npt", "temperature_K": 298.15,
                               "thermostat_damping_fs": 100, "barostat_damping_fs": 1000,
                               "target_pressure_bar": 1.01325})[0]
    assert command == "fix integrator all npt temp 298.15 298.15 100 iso 1 1 1000"


def test_snapshot_replication_scaling_and_hash_are_deterministic():
    first = prepare_snapshot(ROOT / "frozen_start512.data", [2, 2, 2], density_g_cm3=0.99705)
    second = prepare_snapshot(ROOT / "frozen_start512.data", [2, 2, 2], density_g_cm3=0.99705)
    assert first.sites == 4096
    assert first.sha256 == second.sha256
    assert first.box_A == second.box_A
    assert prepare_snapshot(ROOT / "frozen_start512.data", [1, 1, 1], density_g_cm3=0.98).sha256 != first.sha256


def test_refrozen_feasibility_ids_are_real_dependencies():
    convergence = json.loads((ROOT / "protocols/convergence-v2.json").read_text())
    jobs = convergence_plan(convergence)
    feasibility = {job["ensemble"]: job["id"] for job in jobs if job["stage"] == "feasibility"}
    large = [job for job in jobs if job.get("sites") == 32768 and job["stage"] == "production"]
    assert {job["requires"][0] for job in large} == set(feasibility.values())


def test_benchmark_timer_boundary_is_single_measured_run():
    protocol = json.loads((ROOT / "protocols/benchmark-v2.json").read_text())
    job = benchmark_plan(protocol)[0]
    preparation, measured = render_benchmark_phases(job)
    assert any(command == "run 3000" for command in preparation)
    assert measured == ["reset_timestep 0", "thermo 0", "fix measurement all nve", "run 10000", "unfix measurement"]


def test_parity_detects_version_hash_and_energy_mismatch():
    base = {"lammps_version": {"python_interface": {"version_integer": 20250722}},
            "snapshot_sha256": "snapshot", "input_hashes": {
                "frozen-c34.json": "a", "frozen_model.params": "b",
                "frozen_start512.data": "c", "cg_moment.cpp": "d"},
            "potential_energy_kcal_mol": -1.0, "dangerous_neighbor_builds": 0}
    assert compare_parity(base, copy.deepcopy(base))[0]
    changed = copy.deepcopy(base)
    changed["lammps_version"]["python_interface"]["version_integer"] = 1
    changed["input_hashes"]["frozen-c34.json"] = "wrong"
    changed["potential_energy_kcal_mol"] = -2.0
    passed, mismatches = compare_parity(base, changed)
    assert not passed
    assert set(mismatches) == {"lammps-version", "input-hash", "energy"}


def test_physical_cores_are_distinct_and_idle_timeout_is_bounded(tmp_path):
    cores = physical_cores()
    assert len(cores) == len(set(cores)) and cores
    with pytest.raises(PreflightError, match="did not become idle"):
        wait_for_exclusive_host(Store(tmp_path / "store"), timeout_seconds=0, stable_seconds=30)
