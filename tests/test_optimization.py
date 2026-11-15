import hashlib
import json

import pytest

from waterpot.cli import main
from waterpot.optimization import (
    COEFFICIENT_BOUNDS, OptimizationRegistry, SearchController, TIER_0_CHECKS, campaign_plan, candidate_id,
    choose_tier_b, material_pareto_expansion, select_sensitivity_directions,
    tier_0_gate, tier_a_gate, verify_signed_metric,
)


def candidate(**updates):
    result = {
        "parent_id": "c34", "coefficients": {"K1": -0.1, "K2": -2.0, "h3": 0},
        "symbolic_form": "c34", "hypothesis": "balanced pressure response",
        "bounds": {"K1": [-0.3, 0.1], "K2": [-4, -1]},
    }
    result.update(updates)
    return result


def test_candidate_hash_is_canonical_and_registry_deduplicates(tmp_path):
    first = candidate()
    second = candidate(coefficients={"h3": 0.0, "K2": -2, "K1": -0.10})
    assert candidate_id(first) == candidate_id(second)
    registry = OptimizationRegistry(tmp_path)
    identifier, reused = registry.register_candidate(first)
    assert reused is False
    assert registry.register_candidate(second) == (identifier, True)
    assert registry.status(identifier) == "registered"


def test_candidate_bounds_and_coefficient_symbolic_barrier():
    with pytest.raises(ValueError, match="outside"):
        candidate_id(candidate(coefficients={"K1": COEFFICIENT_BOUNDS["K1"][1] + 0.01}))
    with pytest.raises(ValueError, match="symbolic-form"):
        candidate_id(candidate(coefficients={"K1": -0.1, "h3": 0.1}))


def test_symbolic_ast_commutative_forms_deduplicate():
    left = candidate(coefficients={"K1": -0.1, "shape": 0.5}, bounds={"K1": [-.3, .1], "shape": [0, 1]},
                     symbolic_form={"op": "add", "args": ["baseline", {"op": "mul", "args": ["shape", "r"]}]})
    right = candidate(coefficients={"shape": 0.5, "K1": -0.1}, bounds={"shape": [0, 1], "K1": [-.3, .1]},
                      symbolic_form={"op": "add", "args": [{"op": "mul", "args": ["r", "shape"]}, "baseline"]})
    assert candidate_id(left, phase="symbolic") == candidate_id(right, phase="symbolic")


def test_atomic_budget_and_signed_idempotent_evaluation(tmp_path):
    registry = OptimizationRegistry(tmp_path)
    identifier, _ = registry.register_candidate(candidate())
    evaluation, reused = registry.reserve_evaluation(identifier, "A", "coefficients", 100)
    assert reused is False
    assert registry.reserve_evaluation(identifier, "A", "coefficients", 100) == (evaluation, True)
    record = registry.complete_evaluation(evaluation, "passed", {"pressure": 2}, used_ps=90,
                                          evaluator="test-evaluator-v1")
    assert verify_signed_metric(record)
    assert registry.complete_evaluation(evaluation, "passed", {}, used_ps=0,
                                        evaluator="ignored") == record


def test_controller_mandates_tier_a_and_caps_promotions(tmp_path):
    registry = OptimizationRegistry(tmp_path)
    controller = SearchController(registry)
    ids = []
    for index in range(4):
        item = candidate(coefficients={"K1": -0.1 - index * .01})
        identifier, _ = controller.submit_candidate(item, generation=2)
        ids.append(identifier)
        with registry.connect() as db:
            tier0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'", (identifier,)).fetchone()[0]
        controller.record_tier_0(tier0, {name: True for name in TIER_0_CHECKS})
        with registry.connect() as db:
            tier_a = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='A'", (identifier,)).fetchone()[0]
        metrics = {"central_pressure_abs_error_bar": 5, "pressure_screen_relative_to_c34": 1,
                   "cohesion_relative_error": .01, "rdf_rmse": .1, "nve_range_kj_mol_bead": .001,
                   "minimum_pair_distance_A": 2, "temperature_K": 298}
        controller.record_tier_a(tier_a, metrics, used_ps=95, evaluator="mock")
    rankings = [{"id": identifier, "nondominated": True, "expected_reduction": i,
                 "acquisition_score": i, "diversity_distance": i} for i, identifier in enumerate(ids)]
    promoted = controller.promote_generation(2, rankings)
    assert len(promoted) == 3
    assert all(item.tier == "B" for item in promoted)


def test_tier_gates_are_fail_closed():
    passed, failures = tier_0_gate({})
    assert not passed and "force_finite_difference" in failures
    good = {
        "central_pressure_abs_error_bar": 50, "pressure_screen_relative_to_c34": 1.1,
        "cohesion_relative_error": .02, "rdf_rmse": .1,
        "nve_range_kj_mol_bead": .001, "minimum_pair_distance_A": 1.6,
        "temperature_K": 298.15,
    }
    assert tier_a_gate(good) == (True, [])
    assert not tier_a_gate({**good, "temperature_K": 701})[0]


def test_promotion_cap_and_material_thresholds():
    items = [
        {"id": "a", "nondominated": True, "expected_reduction": 2, "acquisition_score": 1, "diversity_distance": 0},
        {"id": "b", "nondominated": True, "expected_reduction": 3, "acquisition_score": 0, "diversity_distance": 0},
        {"id": "c", "nondominated": False, "expected_reduction": 1, "acquisition_score": 10, "diversity_distance": 1},
        {"id": "d", "nondominated": False, "expected_reduction": 1, "acquisition_score": 9, "diversity_distance": 9},
    ]
    assert choose_tier_b(items) == ["b", "a", "c"]
    assert material_pareto_expansion({"pressure_bar": 5}, hard_gate_passed=True)
    assert not material_pareto_expansion({"pressure_bar": 100}, hard_gate_passed=False)


def test_sensitivity_selection_includes_non_negligible_families():
    jacobian = {
        "radial_core": [1, 0, 0], "K1": [0, 1, 0], "h4": [0, 0, 1],
        "K2": [0, 2, 0], "radial_tail": [0.5, 0, 0],
    }
    selected = select_sensitivity_directions(jacobian, maximum=3)
    assert set(selected) == {"radial_core", "K2", "h4"}


def test_agent_schema_task_cap_dedup_and_blind_denial(tmp_path):
    registry = OptimizationRegistry(tmp_path)
    request = {"checkpoint": "x"}
    response = {"findings": [], "hypotheses": [], "falsifying_tests": [],
                "recommended_action": "continue", "evidence_ids": ["a" * 64]}
    first = registry.record_agent_task(request, response, role="structural", model="gpt-5.6-sol")
    assert registry.record_agent_task(request, response, role="structural", model="other") == (first[0], True)
    with pytest.raises(ValueError, match="blind"):
        registry.record_agent_task({"checkpoint": "y"}, {**response, "findings": ["inspect blind set"]},
                                   role="structural", model="gpt-5.6-sol")


def test_finalist_and_blind_human_gates(tmp_path):
    registry = OptimizationRegistry(tmp_path)
    identifier, _ = registry.register_candidate(candidate())
    with pytest.raises(RuntimeError, match="development-passed"):
        registry.freeze_finalist(identifier, identifier)
    registry.transition(identifier, "tier-development-passed")
    registry.freeze_finalist(identifier, identifier)
    assert registry.open_blind("b" * 64) == identifier
    with pytest.raises(RuntimeError, match="exactly one"):
        other, _ = registry.register_candidate(candidate(coefficients={"K1": -0.2}))
        registry.transition(other, "tier-development-passed")
        registry.freeze_finalist(other, other)


def test_optimize_cli_plan_unlock_and_report(tmp_path, capsys):
    store = tmp_path / "state"
    assert main(["optimize", "plan", "--store", str(store)]) == 0
    assert json.loads(capsys.readouterr().out)["plan_sha256"] == campaign_plan()["plan_sha256"]
    assert main(["optimize", "run", "--phase", "symbolic", "--store", str(store)]) == 2
    capsys.readouterr()
    report = tmp_path / "barrier.json"
    report.write_text(json.dumps({
        "kind": "coefficient-barrier-report", "eligible_tier_b": 30,
        "coefficient_md_ps": 100, "consecutive_without_pareto_expansion": 20,
        "documented_property_conflict": True,
        "independent_reviews": ["thermodynamics", "structural", "numerical"],
    }))
    digest = hashlib.sha256(report.read_bytes()).hexdigest()
    assert main(["optimize", "unlock-symbolic", str(report), "--sha256", digest,
                 "--store", str(store)]) == 0
    capsys.readouterr()
    assert main(["optimize", "run", "--phase", "symbolic", "--store", str(store)]) == 0
