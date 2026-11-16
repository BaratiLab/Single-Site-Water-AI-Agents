import copy
from pathlib import Path

import pytest

from waterpot.numerical_optimizer import (PROPERTY_KEYS, ask_optimizer, baseline_coefficients,
                                          baseline_candidate, candidate_fitness, create_optimizer_state,
                                          freeze_sensitivity, load_optimizer_protocol,
                                          OptimizerCampaign, proposal_candidate, run_synthetic_optimizer,
                                          sensitivity_design, sentinel_drift, tell_optimizer,
                                          update_pareto_archive)
from waterpot.optimization import (COEFFICIENT_BOUNDS, FAMILIES, OptimizationRegistry,
                                   SearchController, TIER_0_CHECKS, content_hash)


ROOT = Path(__file__).parents[1]


def sensitivity_measurements():
    protocol = load_optimizer_protocol()
    result = {}
    directions = sorted(COEFFICIENT_BOUNDS)
    for direction_index, direction in enumerate(directions):
        low, high = COEFFICIENT_BOUNDS[direction]
        delta = protocol["sensitivity"]["perturbation_fraction_of_bound_width"] * (high - low)
        minus, plus = {}, {}
        for property_index, name in enumerate(PROPERTY_KEYS):
            derivative = 0.2 + direction_index + property_index / 10
            minus[name] = -derivative * delta
            plus[name] = derivative * delta
        pair = {"match_id": f"matched-{direction}", "seeds_sha256": "a" * 64}
        result[direction] = {"delta": delta,
                             "minus": {**pair, "metrics": minus},
                             "plus": {**pair, "metrics": plus}}
    return result


def small_freeze():
    active = ["K1", "radial_core"]
    record = {"schema_version": 1, "kind": "c35-sensitivity-freeze",
              "protocol_sha256": content_hash(load_optimizer_protocol()),
              "properties": list(PROPERTY_KEYS), "jacobian": {name: [1.0, 0.0] for name in active},
              "active_directions": active,
              "active_bounds": {name: list(COEFFICIENT_BOUNDS[name]) for name in active},
              "baseline": {name: baseline_coefficients()[name] for name in active}, "evidence": {}}
    record["freeze_sha256"] = content_hash(record)
    return record


def sentinel_metrics():
    return {"central_pressure_abs_error_bar": 20.0, "pressure_screen_relative_to_c34": 1.0,
            "cohesion_relative_error": .01, "rdf_rmse": .1,
            "nve_range_kj_mol_bead": .001, "minimum_pair_distance_A": 2.0,
            "temperature_K": 298.15}


def campaign_setup(tmp_path):
    registry = OptimizationRegistry(tmp_path / "optimization")
    controller = SearchController(registry)
    sentinel_id, _ = controller.submit_candidate(baseline_candidate(), generation=0)
    with registry.connect() as db:
        tier0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'", (sentinel_id,)).fetchone()[0]
    controller.record_tier_0(tier0, {name: True for name in TIER_0_CHECKS})
    with registry.connect() as db:
        tier_a = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='A'", (sentinel_id,)).fetchone()[0]
    controller.record_tier_a(tier_a, sentinel_metrics(), used_ps=95, evaluator="synthetic-sentinel")
    campaign = OptimizerCampaign.create(registry, small_freeze(), sentinel_candidate_id=sentinel_id,
                                        sentinel_reference=sentinel_metrics())
    return registry, controller, sentinel_id, campaign


def test_symmetric_sensitivity_freezes_at_most_eight_with_family_coverage():
    freeze = freeze_sensitivity(sensitivity_measurements())
    assert 1 <= len(freeze["active_directions"]) <= 8
    for family in FAMILIES.values():
        assert set(freeze["active_directions"]) & family
    assert freeze["freeze_sha256"] == content_hash({k: v for k, v in freeze.items() if k != "freeze_sha256"})
    broken = sensitivity_measurements()
    broken["K1"]["plus"]["match_id"] = "different"
    with pytest.raises(ValueError, match="not configuration/seed matched"):
        freeze_sensitivity(broken)


def test_sensitivity_design_has_24_symmetric_matched_proposals():
    design = sensitivity_design("b" * 64)
    assert len(design) == 2 * len(COEFFICIENT_BOUNDS) == 24
    for direction in COEFFICIENT_BOUNDS:
        pair = [item for item in design if item["direction"] == direction]
        assert {item["sign"] for item in pair} == {"minus", "plus"}
        assert len({item["match_id"] for item in pair}) == 1
        assert len({item["seeds_sha256"] for item in pair}) == 1
        baseline = baseline_coefficients()[direction]
        values = sorted(item["candidate"]["coefficients"][direction] for item in pair)
        assert sum(values) / 2 == pytest.approx(baseline)


def test_three_searches_population_8d_and_global_concurrency_four():
    state = create_optimizer_state(small_freeze())
    assert len(state["searches"]) == 3
    assert all(len(search["population"]) == 16 for search in state["searches"])
    first = ask_optimizer(state, 4)
    assert len(first) == 4
    assert ask_optimizer(state, 4) == []
    for proposal in first:
        tell_optimizer(state, proposal["token"], 1.0, {"score": 1.0}, proposal["token"])
    assert len(ask_optimizer(state, 4)) == 4


def test_proposals_stay_inside_frozen_bounds_and_form_valid_candidates():
    state = create_optimizer_state(small_freeze())
    for proposal in ask_optimizer(state, 4):
        for value, (low, high) in zip(proposal["vector"], state["bounds"]):
            assert low <= value <= high
        candidate = proposal_candidate(state, proposal)
        assert set(candidate["coefficients"]) == set(state["active_directions"])
        assert candidate["symbolic_form"] == "c34"


def test_fitness_uses_worst_normalized_error_and_never_overrides_hard_gate():
    metrics = {"central_pressure_abs_error_bar": 37.5, "pressure_screen_relative_to_c34": .25,
               "cohesion_relative_error": .01, "rdf_rmse": .16,
               "nve_range_kj_mol_bead": .001, "minimum_pair_distance_A": 3.0}
    fitness, objectives = candidate_fitness("A", "passed", metrics)
    assert fitness == pytest.approx(1.0)
    assert objectives["rdf_rmse"] == 1.0
    rejected, _ = candidate_fitness("A", "rejected", metrics)
    assert rejected > 1_000_000
    tier0, _ = candidate_fitness("0", "rejected", None)
    assert tier0 == 1_000_000_000


def test_sentinel_drift_is_fail_closed():
    reference = {"central_pressure_abs_error_bar": 20, "pressure_screen_relative_to_c34": 1,
                 "cohesion_relative_error": .01, "rdf_rmse": .1,
                 "nve_range_kj_mol_bead": .001, "minimum_pair_distance_A": 2,
                 "temperature_K": 298.15}
    assert sentinel_drift(reference, dict(reference))["passed"]
    observed = {**reference, "central_pressure_abs_error_bar": 31}
    result = sentinel_drift(reference, observed)
    assert not result["passed"] and "central_pressure_abs_error_bar" in result["failures"]


def test_pareto_archive_requires_improvement_beyond_uncertainty():
    first = {"candidate_id": "a", "objectives": {"pressure": 1.0, "rdf": 1.0},
             "uncertainties": {"pressure": .1, "rdf": .1}}
    archive = update_pareto_archive([], first)
    overlapping = {"candidate_id": "b", "objectives": {"pressure": .95, "rdf": .95},
                   "uncertainties": {"pressure": .1, "rdf": .1}}
    assert {item["candidate_id"] for item in update_pareto_archive(archive, overlapping)} == {"a", "b"}
    clear = {"candidate_id": "c", "objectives": {"pressure": .5, "rdf": .5},
             "uncertainties": {"pressure": .01, "rdf": .01}}
    assert [item["candidate_id"] for item in update_pareto_archive(archive, clear)] == ["c"]


def test_de_then_nelder_mead_finds_known_synthetic_optimum():
    protocol = copy.deepcopy(load_optimizer_protocol())
    protocol["differential_evolution"]["maximum_generations"] = 8
    protocol["nelder_mead"]["maximum_iterations"] = 40
    target = [-.05, .3]
    state = run_synthetic_optimizer(
        small_freeze(), lambda vector: sum((value - expected) ** 2 for value, expected in zip(vector, target)),
        protocol=protocol)
    assert state["phase"] == "complete"
    assert state["result"]["fitness"] < 1e-7
    assert state["result"]["vector"] == pytest.approx(target, abs=5e-4)


def test_durable_campaign_submits_only_four_and_resumes_without_duplicates(tmp_path):
    registry, controller, sentinel_id, campaign = campaign_setup(tmp_path)
    first = campaign.step(controller)
    assert len(first["submitted"]) == 4 and first["outstanding"] == 4
    assert [item["candidate_id"] for item in first["submitted"][:3]] == [sentinel_id] * 3
    resumed = OptimizerCampaign(registry, campaign.id)
    second = resumed.step(controller)
    assert len(second["completed_tokens"]) == 3
    assert len(second["submitted"]) == 3 and second["outstanding"] == 4
    with registry.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM optimizer_bindings WHERE campaign_id=?", (campaign.id,)).fetchone()[0] == 7
        assert db.execute("SELECT COUNT(*) FROM optimizer_events WHERE campaign_id=?", (campaign.id,)).fetchone()[0] >= 2


def test_campaign_consumes_signed_rejection_and_refills_worker_slot(tmp_path):
    registry, controller, sentinel_id, campaign = campaign_setup(tmp_path)
    first = campaign.step(controller)
    rejected_id = next(item["candidate_id"] for item in first["submitted"]
                       if item["candidate_id"] != sentinel_id)
    with registry.connect() as db:
        tier0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'", (rejected_id,)).fetchone()[0]
    controller.record_tier_0(tier0, {}, evaluator="synthetic-rejection")
    result = campaign.step(controller)
    # Three baseline tokens reuse the sentinel and the fourth consumes the signed rejection.
    assert len(result["completed_tokens"]) == 4
    assert len(result["submitted"]) == 4
    assert result["outstanding"] == 4


def test_reconcile_old_baseline_binding_cancels_duplicate_queue_without_deleting_history(tmp_path):
    registry, controller, sentinel_id, campaign = campaign_setup(tmp_path)
    submitted = campaign.step(controller)["submitted"]
    baseline_tokens = [item["token"] for item in submitted if item["candidate_id"] == sentinel_id]
    state = campaign.state()
    baseline_entry = next(entry for entry in state["searches"][0]["population"]
                          if campaign._is_baseline_entry(state, entry))
    duplicate_id, _ = controller.submit_candidate(proposal_candidate(state, baseline_entry), generation=0)
    with registry.connect() as db:
        tier_0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'",
                            (duplicate_id,)).fetchone()[0]
    controller.record_tier_0(tier_0, {name: True for name in TIER_0_CHECKS})
    with registry.connect() as db:
        for token in baseline_tokens:
            db.execute("UPDATE optimizer_bindings SET candidate_id=? WHERE campaign_id=? AND token=?",
                       (duplicate_id, campaign.id, token))
    repaired = campaign.reconcile_baseline_bindings()
    assert repaired["repaired_bindings"] == 3
    assert len(repaired["cancelled_evaluations"]) == 1
    with registry.connect() as db:
        assert {row[0] for row in db.execute(
            "SELECT candidate_id FROM optimizer_bindings WHERE campaign_id=? AND token IN (?,?,?)",
            (campaign.id, *baseline_tokens))} == {sentinel_id}
        assert db.execute("SELECT status FROM evaluations WHERE candidate_id=? AND tier='A'",
                          (duplicate_id,)).fetchone()[0] == "cancelled"
        assert db.execute("SELECT status FROM evaluations WHERE candidate_id=? AND tier='0'",
                          (duplicate_id,)).fetchone()[0] == "passed"
    assert campaign.reconcile_baseline_bindings()["repaired_bindings"] == 0


def test_generation_five_blocks_on_fresh_c34_sentinel(tmp_path):
    registry, controller, sentinel_id, campaign = campaign_setup(tmp_path)
    state = campaign.state()
    entry = state["searches"][0]["population"][0]
    entry["context"] = {"phase": "de-trial", "search": 0, "generation": 5, "slot": 0}
    campaign._save(state, "active", "synthetic-generation-five")
    waiting = campaign.step(controller)
    assert waiting["status"] == "waiting-sentinel"
    evaluation_id = waiting["sentinel"]["evaluation_id"]
    controller.record_tier_a(evaluation_id, sentinel_metrics(), used_ps=95, evaluator="synthetic-sentinel")
    continued = campaign.step(controller)
    assert continued["status"] == "active"
    with registry.connect() as db:
        row = db.execute("SELECT status FROM optimizer_sentinels WHERE campaign_id=? AND generation=5",
                         (campaign.id,)).fetchone()
    assert row[0] == "passed"


def test_completed_generation_hands_at_most_three_candidates_to_tier_b(tmp_path):
    registry, controller, _, campaign = campaign_setup(tmp_path)
    for _ in range(80):
        result = campaign.step(controller)
        for submitted in result["submitted"]:
            candidate_id = submitted["candidate_id"]
            with registry.connect() as db:
                tier0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0' AND status='queued'",
                                   (candidate_id,)).fetchone()
            if tier0:
                controller.record_tier_0(tier0[0], {name: True for name in TIER_0_CHECKS})
            with registry.connect() as db:
                tier_a = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='A' AND status='queued'",
                                    (candidate_id,)).fetchone()
            if tier_a:
                metrics = sentinel_metrics()
                metrics["central_pressure_abs_error_bar"] = 10 + int(candidate_id[:4], 16) / 65535
                controller.record_tier_a(tier_a[0], metrics, used_ps=95, evaluator="synthetic-optimizer")
        with registry.connect() as db:
            promoted = db.execute("SELECT COUNT(*) FROM evaluations WHERE tier='B'").fetchone()[0]
        if promoted:
            break
    assert 1 <= promoted <= 3
    assert 1 in campaign.state()["promoted_generations"]
