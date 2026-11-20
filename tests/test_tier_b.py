import copy
import json
from pathlib import Path

import pytest

from waterpot.optimization import (OptimizationRegistry, SearchController, TIER_0_CHECKS,
                                   content_hash)
from waterpot.store import Store
from waterpot.tier_b import (ACTIVE_PROTOCOL_PATH, PROTOCOL_V1_PATH, PROTOCOL_V2_PATH,
                             assess_tier_b, evaluate_tier_b, load_tier_b_protocol,
                             reserve_tier_b_continuation, run_tier_b,
                             tier_b_initial_reservation_ps, tier_b_jobs)


ROOT = Path(__file__).parents[1]


def candidate(index=0):
    return {"parent_id": "c34", "coefficients": {"K1": -.16 - index * .001},
            "symbolic_form": "c34", "hypothesis": "Tier B test",
            "bounds": {"K1": [-.3, .1]}}


def estimate(mean, se):
    return {"mean": mean, "standard_error": se, "effective_sample_size": 150}


def complete_results(jobs, *, pressure_shift=0.0):
    protocol = load_tier_b_protocol()
    rho0 = protocol["eos"]["central_state"]["density_g_cm3"]
    kappa = protocol["mandatory_properties"]["compressibility"]["target"]
    slope = 1 / (rho0 * kappa)
    thermal = protocol["mandatory_properties"]["pressure_temperature_slope"]["target"]
    results = {}
    for job in jobs:
        if job["purpose"] == "eos":
            pressure = (1 + pressure_shift + slope * (job["density_g_cm3"] - rho0)
                        + thermal * (job["temperature_K"] - 298.15))
            observables = {"pressure": estimate(pressure, .01)}
        elif job["purpose"] == "density":
            density = rho0 * (1 - protocol["mandatory_properties"]["expansion"]["target"]
                              * (job["temperature_K"] - 298.15))
            observables = {"density": estimate(density, 1e-5)}
        else:
            observables = {
                "rdf_rmse": estimate(.10, .001),
                "cohesion": estimate(43.98748, .01),
                "energy": estimate(-44.0, .01),
                "coordination": estimate(4.1, .01),
                "tetrahedral_order": estimate(.72, .005),
            }
        results[job["id"]] = {"production_ps": 200.0, "integrated_ps": 300.0,
                              "observables": observables, "safety_failure": False,
                              "dangerous_neighbor_build": False}
    return results


def queued_tier_b(tmp_path):
    registry = OptimizationRegistry(tmp_path / "optimization")
    controller = SearchController(registry)
    identifier, _ = controller.submit_candidate(candidate(), generation=1)
    with registry.connect() as db:
        tier0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'", (identifier,)).fetchone()[0]
    controller.record_tier_0(tier0, {name: True for name in TIER_0_CHECKS})
    with registry.connect() as db:
        tier_a = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='A'", (identifier,)).fetchone()[0]
    metrics = {"central_pressure_abs_error_bar": 1, "pressure_screen_relative_to_c34": 1,
               "cohesion_relative_error": .01, "rdf_rmse": .1, "nve_range_kj_mol_bead": .001,
               "minimum_pair_distance_A": 2, "temperature_K": 298}
    controller.record_tier_a(tier_a, metrics, used_ps=95, evaluator="mock")
    reservation = controller.promote_generation(1, [{"id": identifier, "nondominated": True,
                                                       "expected_reduction": 1, "acquisition_score": 1,
                                                       "diversity_distance": 1}])[0]
    return registry, controller, identifier, reservation.id


def test_job_matrix_and_initial_reservation_are_exact():
    jobs = tier_b_jobs("candidate")
    assert len(jobs) == 39
    assert len({job["id"] for job in jobs}) == 39
    assert tier_b_initial_reservation_ps(jobs) == 11_700
    assert len(tier_b_jobs("candidate", finalist=True)) == 41
    assert tier_b_initial_reservation_ps(tier_b_jobs("candidate", unresolved_curvature=True)) == 12_300
    assert len({job["seed"] for job in jobs}) == len(jobs)


def test_adaptive_actions_extend_every_replica_in_a_failing_group():
    jobs = tier_b_jobs("candidate")
    results = complete_results(jobs)
    group = [job for job in jobs if job["group_id"] == jobs[0]["group_id"]]
    results[group[0]["id"]]["observables"]["pressure"]["effective_sample_size"] = 50
    decision = assess_tier_b(jobs, results)
    assert decision["disposition"] == "extend"
    assert {item["job_id"] for item in decision["actions"]} == {job["id"] for job in group}
    assert decision["additional_reservation_ps"] == 600
    for job in group:
        results[job["id"]]["production_ps"] = 2000
    assert assess_tier_b(jobs, results)["disposition"] == "inconclusive"


def test_v2_pressure_precision_uses_only_the_explicit_standard_error_limit():
    v1 = load_tier_b_protocol(PROTOCOL_V1_PATH)
    v2 = load_tier_b_protocol(PROTOCOL_V2_PATH)
    jobs = tier_b_jobs("candidate", v1)
    results = complete_results(jobs)
    eos = next(job for job in jobs if job["purpose"] == "eos")
    group = [job for job in jobs if job["group_id"] == eos["group_id"]]
    for job in group:
        results[job["id"]]["observables"]["pressure"].update(
            {"standard_error": 10.0, "half_width": 19.6})
    assert assess_tier_b(jobs, results, protocol=v1)["disposition"] == "extend"
    assert assess_tier_b(jobs, results, protocol=v2)["disposition"] == "complete"
    for job in group:
        results[job["id"]]["observables"]["pressure"].update(
            {"standard_error": 16.0, "half_width": 31.36})
    decision = assess_tier_b(jobs, results, protocol=v2)
    assert decision["disposition"] == "extend"
    assert all(reason.endswith("pressure:standard-error") for reason in decision["failures"])


def test_v2_changes_no_simulation_design_fields():
    v1 = load_tier_b_protocol(PROTOCOL_V1_PATH)
    v2 = load_tier_b_protocol(PROTOCOL_V2_PATH)
    metadata = {"name", "status", "supersedes", "change_reason",
                "activation_requires_explicit_approval", "precision"}
    assert {key: value for key, value in v1.items() if key not in metadata} == {
        key: value for key, value in v2.items() if key not in metadata}
    assert v2["status"] == "proposed"
    assert v2["activation_requires_explicit_approval"] is True


def test_v2_is_active_default_and_v1_remains_explicitly_loadable():
    active = load_tier_b_protocol()
    v1 = load_tier_b_protocol(PROTOCOL_V1_PATH)
    selection = json.loads(ACTIVE_PROTOCOL_PATH.read_text())
    assert active["name"] == selection["active_protocol"]["name"] == "c35-tier-b-v2"
    assert v1["name"] == "c35-tier-b-v1"
    assert tier_b_jobs("candidate")[0]["protocol"] == "c35-tier-b-v2"
    assert tier_b_jobs("candidate", v1)[0]["protocol"] == "c35-tier-b-v1"


def test_v1_jobs_cannot_be_silently_evaluated_as_v2():
    v1 = load_tier_b_protocol(PROTOCOL_V1_PATH)
    v2 = load_tier_b_protocol(PROTOCOL_V2_PATH)
    jobs = tier_b_jobs("candidate", v1)
    results = complete_results(jobs)
    with pytest.raises(ValueError, match="job protocol"):
        evaluate_tier_b("candidate", jobs, results, protocol=v2)
    counterfactual = evaluate_tier_b(
        "candidate", jobs, results, protocol=v2, allow_protocol_mismatch=True)
    assert counterfactual["protocol_sha256"] != content_hash(v1)


def test_missing_jobs_request_initial_budget_and_safety_rejects():
    jobs = tier_b_jobs("candidate")
    missing = assess_tier_b(jobs, {})
    assert missing["disposition"] == "run"
    assert missing["additional_reservation_ps"] == 0
    finalist_missing = assess_tier_b(tier_b_jobs("candidate", finalist=True), {})
    assert finalist_missing["additional_reservation_ps"] == 600
    results = complete_results(jobs)
    results[jobs[0]["id"]]["safety_failure"] = True
    rejected = assess_tier_b(jobs, results)
    assert rejected["disposition"] == "rejected" and not rejected["actions"]


def test_complete_evaluation_aggregates_eos_density_and_structure():
    jobs = tier_b_jobs("candidate")
    evidence = evaluate_tier_b("candidate", jobs, complete_results(jobs))
    assert evidence["status"] == "passed"
    assert evidence["properties"]["pressure"]["mean"] == pytest.approx(1.0)
    assert evidence["properties"]["compressibility"]["mean"] == pytest.approx(4.5246326e-5)
    assert evidence["properties"]["expansion"]["mean"] == pytest.approx(2.5728743e-4)
    assert evidence["properties"]["rdf_rmse"]["mean"] == pytest.approx(.1)
    failed = evaluate_tier_b("candidate", jobs, complete_results(jobs, pressure_shift=60))
    assert failed["status"] == "rejected"
    assert "pressure" in failed["property_failures"]


def test_extension_budget_is_atomic_and_terminal_evidence_is_signed(tmp_path):
    registry, controller, identifier, evaluation_id = queued_tier_b(tmp_path)
    with registry.connect() as db:
        before = db.execute("SELECT reserved_ps FROM evaluations WHERE id=?", (evaluation_id,)).fetchone()[0]
    assert before == 11_700
    extension = {"actions": [{"job_id": "x", "action": "extend", "reserve_ps": 600}],
                 "additional_reservation_ps": 600}
    assert reserve_tier_b_continuation(controller, evaluation_id, extension) == (12_300, False)
    assert reserve_tier_b_continuation(controller, evaluation_id, extension) == (12_300, True)
    jobs = tier_b_jobs(identifier)
    results = complete_results(jobs)
    # The synthetic result consumed only the initial 11.7 ns; unused extension remains reserved but uncharged.
    result = run_tier_b(controller, evaluation_id, identifier, jobs, results,
                        store=Store(tmp_path / "store"))
    assert result["signed_metric"]["status"] == "passed"
    assert result["signed_metric"]["used_ps"] == 11_700
    assert registry.evaluation_artifacts(evaluation_id)[0]["role"] == "tier-b-evidence"
    with pytest.raises(RuntimeError, match="queued Tier B"):
        controller.reserve_tier_b_extension(evaluation_id, 200, "2" * 64)


def test_run_refuses_to_finalize_while_continuation_is_due(tmp_path):
    _, controller, identifier, evaluation_id = queued_tier_b(tmp_path)
    jobs = tier_b_jobs(identifier)
    results = complete_results(jobs)
    first_group = [job for job in jobs if job["group_id"] == jobs[0]["group_id"]]
    for job in first_group:
        results[job["id"]]["observables"]["pressure"]["effective_sample_size"] = 50
    with pytest.raises(RuntimeError, match="adaptive continuation"):
        run_tier_b(controller, evaluation_id, identifier, jobs, results,
                   store=Store(tmp_path / "store"))


def test_result_identity_and_md_accounting_are_fail_closed():
    jobs = tier_b_jobs("candidate")
    results = complete_results(jobs)
    results["foreign"] = results[jobs[0]["id"]]
    with pytest.raises(ValueError, match="unknown jobs"):
        evaluate_tier_b("candidate", jobs, results)
    results = complete_results(jobs)
    results[jobs[0]["id"]]["integrated_ps"] = 299
    with pytest.raises(ValueError, match="MD accounting"):
        evaluate_tier_b("candidate", jobs, results)
