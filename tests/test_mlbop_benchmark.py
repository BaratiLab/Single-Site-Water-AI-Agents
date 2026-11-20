import copy
from pathlib import Path

import pytest

from waterpot.commands import render_ensemble, render_setup
from waterpot.mlbop_benchmark import (load_mlbop_execution_profile,
                                      load_mlbop_execution_protocol,
                                      load_mlbop_scientific_protocol,
                                      mlbop_benchmark_plan,
                                      register_mlbop_benchmark_plan)
from waterpot.optimization import content_hash
from waterpot.profile import (lammps_energy_to_kcal_mol,
                              lammps_pressure_from_bar,
                              lammps_pressure_to_bar,
                              lammps_time_from_fs)
from waterpot.store import Store


ROOT = Path(__file__).parents[1]


def test_mlbop_unit_adapter_covers_time_pressure_and_energy():
    assert lammps_time_from_fs(1.0, "metal") == pytest.approx(0.001)
    assert lammps_time_from_fs(1000.0, "metal") == pytest.approx(1.0)
    assert lammps_time_from_fs(100.0, "real") == pytest.approx(100.0)
    assert lammps_pressure_from_bar(1.0, "metal") == pytest.approx(1.0)
    assert lammps_pressure_to_bar(1.0, "metal") == pytest.approx(1.0)
    assert lammps_pressure_to_bar(lammps_pressure_from_bar(123.4, "real"), "real") == pytest.approx(123.4)
    assert lammps_energy_to_kcal_mol(1.0, "metal") == pytest.approx(23.06054783061903)
    assert lammps_energy_to_kcal_mol(1.0, "real") == pytest.approx(1.0)
    with pytest.raises(ValueError, match="unsupported"):
        lammps_time_from_fs(1.0, "si")


def test_mlbop_commands_use_plain_tersoff_and_metal_time_units(tmp_path):
    profile = load_mlbop_execution_profile()
    job = {
        "execution_profile": profile,
        "model": "ML-BOP",
        "ensemble": "npt",
        "temperature_K": 298.15,
        "target_pressure_bar": 1.0,
        "thermostat_damping_fs": 100.0,
        "barostat_damping_fs": 1000.0,
        "timestep_fs": 1.0,
    }
    commands = render_setup(job, tmp_path / "snapshot.data", ROOT)
    assert "units metal" in commands
    assert "pair_style tersoff" in commands
    assert f"pair_coeff * * {ROOT / 'potentials/WT_ML-BOP.tersoff'} WT" in commands
    assert "timestep 0.001" in commands
    assert not any(command.startswith("plugin load") for command in commands)
    assert render_ensemble(job) == [
        "fix integrator all npt temp 298.15 298.15 0.1 iso 1 1 1"
    ]


def test_mlbop_plan_is_matched_hashed_and_deterministic():
    scientific = load_mlbop_scientific_protocol()
    execution = load_mlbop_execution_protocol()
    first = mlbop_benchmark_plan()
    second = mlbop_benchmark_plan()
    assert first == second
    assert first["plan_sha256"] == content_hash(
        {key: value for key, value in first.items() if key != "plan_sha256"})
    assert len(first["jobs"]) == 39
    assert len({job["id"] for job in first["jobs"]}) == 39
    assert first["campaign_namespace"] == "benchmark"
    assert first["production_executable"] is False
    assert execution["qualification"]["numerical_md_checks_remain_unauthorized"] is True
    assert {job["campaign_namespace"] for job in first["jobs"]} == {"benchmark"}
    assert {job["conditional_on_qualification"] for job in first["jobs"]} == {True}
    assert {job["counts_toward_coefficient_tier_b"] for job in first["jobs"]} == {False}
    assert {job["counts_toward_symbolic_unlock"] for job in first["jobs"]} == {False}
    assert sum(job["equilibration_ps"] + job["production_ps"] for job in first["jobs"]) == 11_700
    assert scientific["planned_jobs"]["maximum_md_ps"] == 81_900


def test_mlbop_registration_requires_physically_isolated_namespace(tmp_path):
    plan = mlbop_benchmark_plan()
    campaign = Store(tmp_path / "registry")
    with pytest.raises(ValueError, match="isolated benchmark namespace"):
        register_mlbop_benchmark_plan(campaign, plan)
    benchmark = Store.for_namespace(tmp_path / "registry", "benchmark")
    registered = register_mlbop_benchmark_plan(benchmark, plan)
    reused = register_mlbop_benchmark_plan(benchmark, plan)
    assert registered == {
        "plan_sha256": plan["plan_sha256"], "reused": False, "jobs": 39,
        "namespace": "benchmark", "production_executable": False,
    }
    assert reused["reused"] is True
    assert benchmark.db_path == tmp_path / "registry/namespaces/benchmark/index.sqlite3"
    assert campaign.db_path == tmp_path / "registry/index.sqlite3"
    assert all(run["status"] == "skipped" for run in benchmark.list_runs())
    assert campaign.list_runs() == []


def test_mlbop_registration_rejects_plan_tampering(tmp_path):
    plan = mlbop_benchmark_plan()
    changed = copy.deepcopy(plan)
    changed["jobs"][0]["counts_toward_symbolic_unlock"] = True
    store = Store.for_namespace(tmp_path / "registry", "benchmark")
    with pytest.raises(ValueError, match="hash mismatch"):
        register_mlbop_benchmark_plan(store, changed)
