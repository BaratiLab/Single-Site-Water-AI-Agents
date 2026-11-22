import json
from pathlib import Path

import pytest

from waterpot import k2_confirmation as k2
from waterpot.store import Store
from waterpot.tier_b_execution import implementation_for_job


ROOT = Path(__file__).parents[1]
PROFILE = {"sha256": "profile-k2", "candidate_id": "k2", "system": {"mass_g_mol": 18.01528},
           "model": {"name": "k2"}}


def test_frozen_protocols_and_fresh_seed_matrix():
    protocol = k2.load_protocol()
    k2.load_execution()
    k2.load_authorization()
    jobs = k2.logical_jobs(protocol)
    assert len({job["id"] for job in jobs}) == 27
    assert {job["production_ps"] for job in jobs} == {2000.0}
    assert {job["equilibration_ps"] for job in jobs} == {100.0}
    track1 = {seed for item in json.loads(k2.TRACK1_SEEDS_PATH.read_text())["assignments"]
              for seed in item["seeds"]}
    assert not {job["seed"] for job in jobs} & (track1 | {351001})
    assert len({(job["temperature_K"], job["density_g_cm3"]) for job in jobs}) == 9


def test_plan_is_bounded_and_carries_the_profile():
    plan = k2.confirmation_plan(root=ROOT, profile=PROFILE)
    assert len(plan["jobs"]) == 27 and plan["integrated_ps"] == 56700.0
    assert {job["execution_profile_sha256"] for job in plan["jobs"]} == {"profile-k2"}
    assert {job["campaign_namespace"] for job in plan["jobs"]} == {"k2-confirmation"}
    smoke = k2.smoke_plan(root=ROOT, profile=PROFILE)
    assert len(smoke["jobs"]) == 16
    assert {job["equilibration_ps"] + job["production_ps"] for job in smoke["jobs"]} == {20.0}
    assert not {job["id"] for job in smoke["jobs"]} & {job["id"] for job in plan["jobs"]}


def test_nominee_profile_matches_frozen_protocol():
    profile = k2.nominee_profile()
    assert profile["sha256"] == k2.load_protocol()["model"]["execution_profile_sha256"]


def test_dispatch_rejects_escaped_namespace_and_long_smoke(tmp_path):
    job = k2.confirmation_plan(root=ROOT, profile=PROFILE)["jobs"][0]
    assert implementation_for_job(job, ROOT)["kind"] == "c35-k2-confirmation-implementation"
    with pytest.raises(ValueError):
        implementation_for_job({**job, "campaign_namespace": "track1-confirmation"}, ROOT)
    smoke = k2.smoke_plan(root=ROOT, profile=PROFILE)["jobs"][0]
    with pytest.raises(ValueError):
        implementation_for_job({**smoke, "production_ps": 2000.0}, ROOT)
    with pytest.raises(ValueError):
        k2.register_plan(Store.for_namespace(tmp_path, "track1-confirmation"),
                         k2.confirmation_plan(root=ROOT, profile=PROFILE))


def test_supervisor_runs_once_and_never_extends(tmp_path):
    store = Store.for_namespace(tmp_path, k2.NAMESPACE)
    plan = k2.confirmation_plan(root=ROOT, profile=PROFILE)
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

    supervisor = k2.K2ConfirmationSupervisor(store, plan, root=ROOT, maximum_workers=16,
                                             job_executor=executor, analyzer=analyzer,
                                             core_provider=lambda: list(range(32)),
                                             monitor_path=tmp_path / "monitor.json")
    result = supervisor.run()
    assert result["status"] == "complete" and result["jobs"] == 27
    assert len(executed) == 27 and len(set(executed)) == 27 and len(analyzed) == 27
    assert len({core for _, core in executed[:16]}) == 16
    assert json.loads((tmp_path / "monitor.json").read_text())["status_counts"] == {"complete": 27}
    with pytest.raises(ValueError):
        k2.K2ConfirmationSupervisor(store, plan, maximum_workers=17)


def _arm(expansion, se=10e-6, pressure=0.0, kappa=47e-6, cohesion=44.0, rdf=0.12):
    values = {"pressure": {"mean": pressure, "standard_error": 2.0},
              "compressibility": {"mean": kappa, "standard_error": 0.3e-6},
              "expansion": {"mean": expansion, "standard_error": se},
              "pressure_temperature_slope": {"mean": 5.0, "standard_error": 0.3},
              "cohesion": {"mean": cohesion, "standard_error": 0.01},
              "rdf_rmse": {"mean": rdf, "standard_error": 0.001}}
    values["ambient_density"] = k2.ambient_density(values)
    return values


def test_difference_and_classification_branches():
    protocol = k2.load_protocol()
    d = k2.difference({"mean": 3.0, "standard_error": 3.0}, {"mean": 1.0, "standard_error": 4.0})
    assert d["standard_error"] == pytest.approx(5.0) and d["lower_95"] == pytest.approx(2.0 - 9.8)
    parent = _arm(182e-6)
    assert k2.classify(_arm(240e-6), parent, protocol)["outcome"] == "confirmed"
    assert k2.classify(_arm(212e-6, se=5e-6), _arm(182e-6, se=5e-6), protocol)["outcome"] == "improved-not-confirmed"
    assert k2.classify(_arm(200e-6), parent, protocol)["outcome"] == "unresolved"
    regression = k2.classify(_arm(240e-6, kappa=52e-6), parent, protocol)
    assert regression["outcome"] == "regression" and regression["regressions"] == ["compressibility"]
    assert k2.classify(_arm(240e-6), parent, protocol, candidate_rejected=True)["outcome"] == "regression"


def test_ambient_density_from_eos():
    value = k2.ambient_density({"pressure": {"mean": -1.756643079, "standard_error": 2.31},
                                "compressibility": {"mean": 4.717e-05, "standard_error": 3.2e-7}})
    assert value["mean"] == pytest.approx(0.99705 + 2.756643079 * 0.99705 * 4.717e-05)


def test_smoke_verdict():
    assert k2.smoke_verdict([0.6] * 16, [1.0] * 16)["workers"] == 16
    assert k2.smoke_verdict([0.4] * 16, [1.0] * 16)["workers"] == 8
    assert k2.smoke_verdict([0.6] * 15 + [None], [1.0] * 16)["passed"] is False


def test_speed_counts_equilibration_only_on_a_fresh_start(tmp_path):
    store = Store.for_namespace(tmp_path, k2.SMOKE_NAMESPACE)
    plan = k2.smoke_plan(root=ROOT, profile=PROFILE, jobs=1)
    k2.register_plan(store, plan)
    run_id = plan["jobs"][0]["id"]
    attempt = store.start_attempt(run_id, tmp_path)
    store.finish_attempt(run_id, attempt, "complete", exit_code=0,
                         details={"start_step": 0, "steps": 15000})
    with store.connect() as db:
        db.execute("UPDATE attempts SET started_at=?, finished_at=? WHERE run_id=?",
                   ("2026-11-22T00:00:00+00:00", "2026-11-22T00:00:40+00:00", run_id))
    assert k2._speed(store, run_id) == pytest.approx(20.0 / 40)
