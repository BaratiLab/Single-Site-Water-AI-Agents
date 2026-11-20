from pathlib import Path

from waterpot.mlbop_extension import (load_extension_authorization,
                                      load_extension_protocol,
                                      mlbop_extension_plan,
                                      register_extension_plan)
from waterpot.optimization import content_hash
from waterpot.store import Store


def test_extension_protocol_is_bounded_and_authorized():
    protocol = load_extension_protocol()
    authorization = load_extension_authorization(protocol)
    assert protocol["extension_round_authorized"] == 1
    assert protocol["planning_boundary"]["additional_production_ps"] == 7800.0
    assert protocol["planning_boundary"]["additional_equilibration_ps"] == 0.0
    assert authorization["authorization"]["explicit_user_permission"] is True
    assert authorization["constraints"]["later_extensions_not_authorized"] is True


def test_extension_plan_is_deterministic_and_isolated(tmp_path, monkeypatch):
    parents = []
    for index in range(39):
        logical_id = f"logical-{index}"
        parents.append({"id": f"parent-{index}", "logical_job_id": logical_id,
                        "benchmark_id": "c35-mlbop-matched-v1", "candidate_id": "mlbop",
                        "campaign_namespace": "benchmark",
                        "counts_toward_coefficient_tier_b": False,
                        "counts_toward_symbolic_unlock": False,
                        "logical_job": {"id": logical_id}, "production_ps": 200.0,
                        "maximum_production_ps": 2000.0, "extension_ps": 200.0,
                        "status": "complete"})
    actions = [{"job_id": f"logical-{index}", "group_id": f"group-{index}",
                "action": "extend", "production_ps": 200.0, "reserve_ps": 200.0,
                "from_production_ps": 200.0, "target_production_ps": 400.0}
               for index in range(39)]
    monkeypatch.setattr("waterpot.mlbop_extension._initial_runs", lambda store: parents)
    monkeypatch.setattr("waterpot.mlbop_extension._analysis_result", lambda store, job: {})
    monkeypatch.setattr("waterpot.mlbop_extension.assess_tier_b", lambda *args, **kwargs: {
        "disposition": "extend", "actions": actions, "failures": [],
        "additional_reservation_ps": 7800.0})
    store = Store.for_namespace(tmp_path / "registry", "benchmark")
    for parent in parents:
        store.register_run(parent)
    first = mlbop_extension_plan(store)
    assert first == mlbop_extension_plan(store)
    assert first["plan_sha256"] == content_hash(
        {key: value for key, value in first.items() if key != "plan_sha256"})
    assert len(first["jobs"]) == len({job["id"] for job in first["jobs"]}) == 39
    assert {job["production_ps"] for job in first["jobs"]} == {400.0}
    assert {job["extension_round"] for job in first["jobs"]} == {1}
    registered = register_extension_plan(store, first)
    assert registered["reused"] is False
    extension_runs = [run for run in store.list_runs()
                      if run.get("protocol") == "c35-mlbop-execution-v4"]
    assert len(extension_runs) == 39
    assert all(run["status"] == "planned" for run in extension_runs)
