import json
from pathlib import Path

import numpy as np
import pytest

from waterpot import benchmark_v2 as bv2
from waterpot.snapshots import prepare_snapshot
from waterpot.store import Store
from waterpot.tier_b_execution import implementation_for_job


ROOT = Path(__file__).parents[1]


def _profiles():
    base = {"system": {"mass_g_mol": 18.01528, "units": "real"}, "model": {"name": "x"}}
    return {label: {**base, "sha256": f"profile-{label}", "candidate_id": label} for label in bv2.MODELS}


def test_frozen_matrix_blocks_and_fresh_seeds():
    jobs = bv2.logical_jobs()
    assert len(jobs) == 237 and len({job["seed"] for job in jobs}) == 237
    counts = {}
    for job in jobs:
        counts[job["block"]] = counts.get(job["block"], 0) + 1
    assert counts == {"rho_t": 165, "high_pressure": 15, "diffusion": 30, "finite_size": 27}
    assert min(job["seed"] for job in jobs) >= 35800000
    rho_t = [job for job in jobs if job["block"] == "rho_t"]
    assert {job["production_ps"] for job in rho_t if job["temperature_K"] < 270} == {4000.0}
    diffusion = [job for job in jobs if job["block"] == "diffusion"]
    assert {(job["sites"], job["production_ps"]) for job in diffusion} == {(512, 1000.0), (4096, 300.0)}
    assert all(job["ensemble"] == "nve" and job["density_g_cm3"] for job in diffusion)
    first = jobs[0]
    assert first["sites"] == 4096 or first["production_ps"] == 4000.0


def test_plan_sizes_wall_limits_and_smoke():
    plan = bv2.benchmark_plan(root=ROOT, profiles=_profiles())
    assert len(plan["jobs"]) == 237 and plan["integrated_ps"] == 467400.0
    large = [job for job in plan["jobs"] if job["sites"] == 4096]
    assert {tuple(job["initial_configuration"]["replication_factors"]) for job in large} == {(2, 2, 2)}
    assert {job["maximum_wall_seconds"] for job in large} == {28800}
    diffusion = [job for job in plan["jobs"] if job["purpose"] == "diffusion"]
    assert {job["equilibration_ensemble"] for job in diffusion} == {"nvt"}
    smoke = bv2.smoke_plan(root=ROOT, profiles=_profiles())
    assert len(smoke["jobs"]) == 25
    assert {job["production_ps"] for job in smoke["jobs"]} == {15.0}


def test_replicated_snapshot_has_4096_sites_at_target_density():
    snapshot = prepare_snapshot(ROOT / "frozen_start512.data", [2, 2, 2], density_g_cm3=0.997824)
    assert snapshot.sites == 4096
    volume = np.prod(snapshot.box_A) * 1e-24
    assert 4096 * 18.01528 / 6.02214076e23 / volume == pytest.approx(0.997824, rel=1e-9)


def test_dispatch_guards(tmp_path):
    plan = bv2.benchmark_plan(root=ROOT, profiles=_profiles())
    job = plan["jobs"][0]
    assert implementation_for_job(job, ROOT)["kind"] == "c35-benchmark-v2-implementation"
    with pytest.raises(ValueError):
        implementation_for_job({**job, "campaign_namespace": "published-baselines"}, ROOT)
    with pytest.raises(ValueError):
        implementation_for_job({**job, "purpose": "eos"}, ROOT)
    smoke = bv2.smoke_plan(root=ROOT, profiles=_profiles())["jobs"][0]
    with pytest.raises(ValueError):
        implementation_for_job({**smoke, "production_ps": 1000.0}, ROOT)
    with pytest.raises(ValueError):
        bv2.register_plan(Store.for_namespace(tmp_path, "published-baselines"), plan)


def test_diffusion_commands_swap_equilibration_and_add_msd(tmp_path):
    job = {"ensemble": "nve", "equilibration_ensemble": "nvt", "temperature_K": 298.15,
           "thermostat_damping_fs": 100.0, "thermo_interval_steps": 100,
           "execution_profile": {"system": {"units": "real"}}}
    out = bv2.diffusion_commands(job, ["fix equilibration all nve", "run 10", "fix integrator all nve"],
                                 tmp_path / "msd.dat")
    assert out[0] == "fix equilibration all nvt temp 298.15 298.15 100"
    assert out[2] == "fix integrator all nve"
    assert out[3] == "compute msd all msd com yes"
    assert out[4].startswith("fix msdout all ave/time 100 1 100 c_msd[4] file ")
    backend = bv2.BenchmarkV2Backend.__new__(bv2.BenchmarkV2Backend)
    with pytest.raises(RuntimeError):
        bv2.BenchmarkV2Backend.run(backend, {"purpose": "diffusion"}, checkpoint=tmp_path / "x.restart")


def test_msd_slope_and_extrapolation():
    steps = np.arange(0, 300001, 100)
    msd = 6 * 0.65 * steps / 1000.0 + 0.3  # D = 0.65 A^2/ps = 6.5e-5 cm^2/s
    assert bv2.msd_diffusion(steps, msd, timestep_fs=1.0, window_ps=(20, 200)) == pytest.approx(6.5e-5)
    assert bv2.fit_window(15.0) == (5.0, 15.0) and bv2.fit_window(1000.0) == (20.0, 200.0)
    small = {"mean": 6.0e-5, "standard_error": 1e-6, "box_length_A": 24.8}
    large = {"mean": 6.3e-5, "standard_error": 1e-6, "box_length_A": 49.6}
    inf = bv2.extrapolate_diffusion(small, large)
    assert inf["mean"] == pytest.approx(6.6e-5) and inf["standard_error"] > 1e-6


def test_tmd_fit_recovers_known_maximum_and_bound():
    temperatures = [253.15, 263.15, 273.15, 278.15, 283.15, 293.15, 298.15, 303.15, 313.15, 323.15, 333.15]
    curve = [1.0 - 6e-6 * (t - 277.0) ** 2 for t in temperatures]
    fit = bv2.tmd_fit(temperatures, curve, [2e-5] * len(temperatures), draws=300)
    assert fit["tmd_K"]["point"] == pytest.approx(277.0, abs=0.2)
    assert fit["rho_max_g_cm3"]["point"] == pytest.approx(1.0, abs=1e-6)
    assert fit["tmd_K"]["lower_95"] < 277.0 < fit["tmd_K"]["upper_95"]
    assert fit["alpha_K_inverse"]["298.15"]["point"] == pytest.approx(12e-6 * 21.15 / (1.0 - 6e-6 * 21.15 ** 2), rel=1e-6)
    falling = [1.0 - 2e-4 * (t - 253.15) for t in temperatures]
    assert bv2.tmd_fit(temperatures, falling, [2e-5] * len(temperatures), draws=50)["tmd_below_range"]


def test_crystallization_guard_and_held_out_rmse():
    flat = [0.997] * 100
    assert not bv2.crystallization_flag(flat, [-40.0] * 100)
    assert bv2.crystallization_flag([0.997] * 50 + [0.98] * 50, [-40.0] * 100)
    assert bv2.crystallization_flag(flat, [-40.0] * 50 + [-41.5] * 50)
    curve = {273.15: {"mean": 1.0}, 298.15: {"mean": 0.997047}, 253.15: {"kept": 1}}
    result = bv2.held_out_rmse(curve, {"273.15": 0.9998431, "298.15": 0.9970470, "333.15": 0.98})
    assert result["points"] == 2 and result["rmse_g_cm3"] == pytest.approx(0.0001569 / 2 ** 0.5, rel=1e-3)


def test_reproduction_rule():
    protocol = bv2.load_protocol()
    values = {"mW": {"tmd_K": 252.0, "rho_max_g_cm3": 1.0045, "diffusion_inf_cm2_s": 7.6e-5},
              "ML-mW": {"tmd_K": 285.0, "diffusion_inf_cm2_s": 4.7e-5},
              "mlbop": {"tmd_K": 276.0, "diffusion_inf_cm2_s": 3.0e-5}}
    checks = {(c["model"], c["property"]): c["reproduced"] for c in bv2.reproduction(values, protocol)}
    assert checks == {("mW", "tmd_K"): True, ("mW", "rho_max_g_cm3"): True,
                      ("mW", "diffusion_inf_cm2_s"): False, ("ML-mW", "tmd_K"): False,
                      ("ML-mW", "diffusion_inf_cm2_s"): True, ("mlbop", "tmd_K"): True,
                      ("mlbop", "diffusion_inf_cm2_s"): True}


def test_supervisor_runs_once_without_extension(tmp_path):
    store = Store.for_namespace(tmp_path, bv2.NAMESPACE)
    plan = bv2.benchmark_plan(root=ROOT, profiles=_profiles())
    executed = []

    def executor(store, run_id, root, *, core):
        executed.append((run_id, core))
        store.update_run(run_id, "complete")
        return {"status": "complete"}

    def analyzer(store, run_id, root, *, scientific_protocol):
        path = tmp_path / f"{run_id}.json"
        path.write_text("{}")
        store.attach_artifact(run_id, store.add_artifact(path)["sha256"], "tier-b-analysis")

    result = bv2.BenchmarkV2Supervisor(store, plan, root=ROOT, job_executor=executor, analyzer=analyzer,
                                       core_provider=lambda: list(range(32)),
                                       monitor_path=tmp_path / "monitor.json").run()
    assert result["status"] == "complete" and result["jobs"] == 237 and len(executed) == 237
    assert {core for _, core in executed} <= set(range(4, 20))
    assert json.loads((tmp_path / "monitor.json").read_text())["status_counts"] == {"complete": 237}
    with pytest.raises(ValueError):
        bv2.BenchmarkV2Supervisor(store, plan, maximum_workers=17)
