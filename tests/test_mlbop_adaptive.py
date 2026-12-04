from waterpot.mlbop_adaptive import (automatic_extension_plan,
                                     load_automatic_authorization,
                                     load_automatic_protocol,
                                     register_automatic_plan)
from waterpot.optimization import content_hash
from waterpot.store import Store


def test_automatic_protocol_is_bounded_to_pass_or_ceiling():
    protocol = load_automatic_protocol()
    authorization = load_automatic_authorization(protocol)
    boundary = protocol["adaptive_boundary"]
    assert boundary["increment_ps"] == 200.0
    assert boundary["maximum_production_ps"] == 2000.0
    assert boundary["structure_extension_authorized"] is False
    assert authorization["authorization"]["automatic_later_round_launch"] is True
    assert authorization["constraints"]["stop_at_pass_or_ceiling"] is True


def test_automatic_plan_drops_resolved_structure_and_is_hashed(tmp_path):
    runs = []
    actions = []
    for index in range(39):
        purpose = "eos" if index < 27 else ("density" if index < 36 else "structure")
        logical_id = f"logical-{index}"
        runs.append({"id": f"parent-{index}", "logical_job_id": logical_id,
                     "benchmark_id": "c35-mlbop-matched-v1", "candidate_id": "mlbop",
                     "campaign_namespace": "benchmark", "purpose": purpose,
                     "counts_toward_coefficient_tier_b": False,
                     "counts_toward_symbolic_unlock": False,
                     "logical_job": {"id": logical_id, "purpose": purpose},
                     "production_ps": 600.0 if purpose != "structure" else 400.0,
                     "maximum_production_ps": 2000.0, "extension_ps": 200.0,
                     "status": "complete"})
        if purpose != "structure":
            actions.append({"job_id": logical_id, "group_id": f"{purpose}-{index}",
                            "action": "extend", "production_ps": 200.0,
                            "reserve_ps": 200.0, "from_production_ps": 600.0,
                            "target_production_ps": 800.0})
    assessment = {"disposition": "extend", "actions": actions,
                  "additional_reservation_ps": 7200.0, "failures": []}
    store = Store.for_namespace(tmp_path / "registry", "benchmark")
    for run in runs:
        store.register_run(run)
    first = automatic_extension_plan(store, runs, assessment)
    assert first == automatic_extension_plan(store, runs, assessment)
    assert first["plan_sha256"] == content_hash(
        {key: value for key, value in first.items() if key != "plan_sha256"})
    assert first["extension_round"] == 3 and first["target_production_ps"] == 800.0
    assert len(first["jobs"]) == 36
    assert not any(job["purpose"] == "structure" for job in first["jobs"])
    registered = register_automatic_plan(store, first)
    assert registered["jobs"] == 36 and registered["reused"] is False
