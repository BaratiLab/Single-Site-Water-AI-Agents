import json
from pathlib import Path

import pytest

from waterpot import published_baselines as pb
from waterpot.store import Store
from waterpot.tier_b_execution import implementation_for_job


ROOT = Path(__file__).parents[1]
CHAN_SI_TABLE_1 = {"ML-mW": [0.297284, 1.884015, 2.124872, 24.673877, 1.207943, -0.279667,
                             7.111598, 1.991526, 4.011214, 0.0, 0.0]}


def _profiles():
    base = {"system": {"mass_g_mol": 18.01528, "units": "real"}, "model": {"name": "x"}}
    return {label: {**base, "sha256": f"profile-{label}", "candidate_id": label}
            for label in ("mW", "ML-mW", "886c4b43")}


def test_frozen_matrix_has_fresh_seeds_and_both_blocks():
    jobs = pb.logical_jobs()
    assert len(jobs) == 75 and len({job["id"] for job in jobs}) == 75
    assert [job["purpose"] for job in jobs[:54]] == ["eos"] * 54
    density = [job for job in jobs if job["purpose"] == "density"]
    assert {job["ensemble"] for job in density} == {"npt"}
    assert {job["pressure_bar"] for job in density} == {1.0}
    assert {job["production_ps"] for job in density} == {1200.0}
    assert {job["temperature_K"] for job in density if job["model_label"] == "886c4b43"} == {298.15}
    eos = [job for job in jobs if job["purpose"] == "eos"]
    assert {job["model_label"] for job in eos} == {"mW", "ML-mW"}
    assert len({(j["model_label"], j["temperature_K"], j["density_g_cm3"]) for j in eos}) == 18


def test_parameter_files_match_published_tables():
    line = [l for l in (ROOT / "potentials/ML-mW.sw").read_text().splitlines() if not l.startswith("#")][0]
    assert [float(v) for v in line.split()[3:]] == CHAN_SI_TABLE_1["ML-mW"]
    profiles = pb.model_profiles()
    assert profiles["mW"]["system"]["units"] == "real"
    assert profiles["ML-mW"]["system"]["units"] == "metal"
    assert {profiles[k]["model"]["pair_style"] for k in ("mW", "ML-mW")} == {"sw"}
    assert profiles["886c4b43"]["sha256"] == pb.load_protocol()["models"][2]["execution_profile_sha256"]


def test_plan_is_bounded_and_smoke_is_short():
    plan = pb.benchmark_plan(root=ROOT, profiles=_profiles())
    assert len(plan["jobs"]) == 75 and plan["integrated_ps"] == 140700.0
    assert {job["campaign_namespace"] for job in plan["jobs"]} == {"published-baselines"}
    npt = [job for job in plan["jobs"] if job["purpose"] == "density"]
    assert {(job["ensemble"], job["target_pressure_bar"], tuple(job["observables"])) for job in npt} == {
        ("npt", 1.0, ("density",))}
    smoke = pb.smoke_plan(root=ROOT, profiles=_profiles())
    assert len(smoke["jobs"]) == 21
    assert {job["equilibration_ps"] + job["production_ps"] for job in smoke["jobs"]} == {20.0}


def test_dispatch_guards(tmp_path):
    job = pb.benchmark_plan(root=ROOT, profiles=_profiles())["jobs"][-1]
    assert implementation_for_job(job, ROOT)["kind"] == "c35-published-baselines-implementation"
    with pytest.raises(ValueError):
        implementation_for_job({**job, "campaign_namespace": "k2-confirmation"}, ROOT)
    with pytest.raises(ValueError):
        implementation_for_job({**job, "purpose": "structure"}, ROOT)
    smoke = pb.smoke_plan(root=ROOT, profiles=_profiles())["jobs"][0]
    with pytest.raises(ValueError):
        implementation_for_job({**smoke, "production_ps": 2000.0}, ROOT)
    with pytest.raises(ValueError):
        pb.register_plan(Store.for_namespace(tmp_path, "k2-confirmation"),
                         pb.benchmark_plan(root=ROOT, profiles=_profiles()))


def test_launch_requires_authorization_record():
    assert not pb.AUTHORIZATION_PATH.exists() or pb.load_authorization()
    with pytest.raises((ValueError, FileNotFoundError)):
        pb.load_authorization(ROOT / "protocols/c35-k2-confirmation-active-v1.json")


def test_supervisor_keeps_cores_busy_and_never_extends(tmp_path):
    store = Store.for_namespace(tmp_path, pb.NAMESPACE)
    plan = pb.benchmark_plan(root=ROOT, profiles=_profiles())
    executed, analyzed = [], []

    def executor(store, run_id, root, *, core):
        executed.append((run_id, core))
        store.update_run(run_id, "complete")
        return {"status": "complete"}

    def analyzer(store, run_id, root, *, scientific_protocol):
        analyzed.append(run_id)
        path = tmp_path / f"{run_id}.json"
        path.write_text("{}")
        store.attach_artifact(run_id, store.add_artifact(path)["sha256"], "tier-b-analysis")

    supervisor = pb.PublishedBaselinesSupervisor(store, plan, root=ROOT, job_executor=executor,
                                                 analyzer=analyzer, core_provider=lambda: list(range(32)),
                                                 monitor_path=tmp_path / "monitor.json")
    result = supervisor.run()
    assert result["status"] == "complete" and result["jobs"] == 75
    assert len(executed) == 75 and len({run for run, _ in executed}) == 75 and len(analyzed) == 75
    assert {core for _, core in executed} <= set(range(4, 20))
    assert json.loads((tmp_path / "monitor.json").read_text())["status_counts"] == {"complete": 75}
    with pytest.raises(ValueError):
        pb.PublishedBaselinesSupervisor(store, plan, maximum_workers=17)


def _arm(expansion, kappa, density=0.99705, cohesion=44.0):
    value = lambda mean: {"mean": mean, "standard_error": 0.0}
    return {"pressure": value(0.0), "compressibility": value(kappa), "expansion": value(expansion),
            "pressure_temperature_slope": value(5.0), "ambient_density": value(density),
            "cohesion": value(cohesion), "rdf_rmse": value(0.12)}


def test_reproduction_and_interpretation_rules():
    protocol = pb.load_protocol()
    arms = {"mW": _arm(257e-6, 18.9e-6, 0.9968, 44.7), "ML-mW": _arm(200e-6, 30e-6, 1.003, 43.0),
            "786c9e00": _arm(182e-6, 47.2e-6)}
    checks = {(c["model"], c["property"]): c["reproduced"] for c in pb.reproduction(arms, protocol)}
    assert checks == {("mW", "ambient_density"): True, ("mW", "compressibility"): True,
                      ("mW", "cohesion"): True, ("ML-mW", "ambient_density"): False,
                      ("ML-mW", "cohesion"): True}
    rule = pb.interpretation(arms, protocol)
    assert rule["fixed_potential_tradeoff"] is True and rule["models_meeting_both"] == []
    arms["ML-mW"] = _arm(250e-6, 46e-6)
    assert pb.interpretation(arms, protocol)["models_meeting_both"] == ["ML-mW"]
    assert pb.tradeoff_score(_arm(257.28743e-6, 45.246326e-6, cohesion=43.98748), protocol) == pytest.approx(
        (abs(0.0 - 1.0) / 50 + abs(5.0 - 5.6863717) / (5.6863717 * 0.5) + 0.12 / 0.15) / 7, rel=1e-6)
