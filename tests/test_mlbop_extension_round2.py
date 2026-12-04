from waterpot.mlbop_extension_round2 import (load_round2_authorization,
                                             load_round2_protocol,
                                             mlbop_round2_plan,
                                             register_round2_plan)
from waterpot.optimization import content_hash
from waterpot.store import Store


def test_round2_protocol_is_bounded_and_authorized():
    protocol = load_round2_protocol()
    authorization = load_round2_authorization(protocol)
    assert protocol["planning_boundary"]["extension_jobs"] == 36
    assert protocol["planning_boundary"]["structure_jobs"] == 0
    assert protocol["planning_boundary"]["additional_production_ps"] == 7200.0
    assert authorization["authorization"]["explicit_user_permission"] is True
    assert authorization["constraints"]["later_extensions_not_authorized"] is True


def test_round2_plan_excludes_structure_and_is_deterministic(tmp_path, monkeypatch):
    parents = []
    for index in range(39):
        purpose = "eos" if index < 27 else ("density" if index < 36 else "structure")
        logical_id = f"logical-{index}"
        parents.append({"id": f"parent-{index}", "logical_job_id": logical_id,
                        "benchmark_id": "c35-mlbop-matched-v1", "candidate_id": "mlbop",
                        "campaign_namespace": "benchmark", "purpose": purpose,
                        "counts_toward_coefficient_tier_b": False,
                        "counts_toward_symbolic_unlock": False,
                        "logical_job": {"id": logical_id, "purpose": purpose},
                        "production_ps": 400.0, "maximum_production_ps": 2000.0,
                        "extension_ps": 200.0, "status": "complete"})
    actions = [{"job_id": f"logical-{index}", "group_id": f"{parents[index]['purpose']}-{index}",
                "action": "extend", "production_ps": 200.0, "reserve_ps": 200.0,
                "from_production_ps": 400.0, "target_production_ps": 600.0}
               for index in range(36)]
    monkeypatch.setattr("waterpot.mlbop_extension_round2._parent_runs", lambda store: parents)
    monkeypatch.setattr("waterpot.mlbop_extension_round2._analysis_result", lambda store, job: {})
    monkeypatch.setattr("waterpot.mlbop_extension_round2.assess_tier_b", lambda *args, **kwargs: {
        "disposition": "extend", "actions": actions, "failures": [],
        "additional_reservation_ps": 7200.0})
    store = Store.for_namespace(tmp_path / "registry", "benchmark")
    for parent in parents:
        store.register_run(parent)
    first = mlbop_round2_plan(store)
    assert first == mlbop_round2_plan(store)
    assert first["plan_sha256"] == content_hash(
        {key: value for key, value in first.items() if key != "plan_sha256"})
    assert len(first["jobs"]) == len({job["id"] for job in first["jobs"]}) == 36
    assert {job["production_ps"] for job in first["jobs"]} == {600.0}
    assert not any(job["purpose"] == "structure" for job in first["jobs"])
    registered = register_round2_plan(store, first)
    assert registered["jobs"] == 36 and registered["reused"] is False
