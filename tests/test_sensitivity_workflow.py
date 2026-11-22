import json
from pathlib import Path

import numpy as np
import pytest

import waterpot.sensitivity_workflow as sensitivity_module
from waterpot.numerical_optimizer import PROPERTY_KEYS, baseline_candidate
from waterpot.optimization import (OptimizationRegistry, SearchController, TIER_0_CHECKS,
                                   content_hash)
from waterpot.sensitivity_workflow import (SensitivityCoefficientWorkflow,
                                           evaluate_sensitivity, load_sensitivity_protocol)
from waterpot.tier_a import load_tier_a_protocol


ROOT = Path(__file__).parents[1]


def tier_a_metrics():
    return {"central_pressure_abs_error_bar": 20, "pressure_screen_relative_to_c34": 1,
            "cohesion_relative_error": .01, "rdf_rmse": .1,
            "nve_range_kj_mol_bead": .001, "minimum_pair_distance_A": 2,
            "temperature_K": 298.15, "safety_failure": False,
            "dangerous_neighbor_build": False}


def setup_registry(tmp_path):
    registry = OptimizationRegistry(tmp_path / "optimization")
    controller = SearchController(registry)
    sentinel_id, _ = controller.submit_candidate(baseline_candidate())
    with registry.connect() as db:
        tier0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'", (sentinel_id,)).fetchone()[0]
    controller.record_tier_0(tier0, {name: True for name in TIER_0_CHECKS})
    with registry.connect() as db:
        tier_a = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='A'", (sentinel_id,)).fetchone()[0]
    controller.record_tier_a(tier_a, tier_a_metrics(), used_ps=95, evaluator="sentinel")
    return registry, controller, sentinel_id


def complete_sensitivity(registry, controller, workflow, metric_overrides=None):
    manifest = workflow.manifest()
    for direction_index, item in enumerate(manifest["items"]):
        with registry.connect() as db:
            tier0 = db.execute("SELECT id,status FROM evaluations WHERE candidate_id=? AND tier='0'",
                               (item["candidate_id"],)).fetchone()
        if tier0["status"] == "queued":
            controller.record_tier_0(tier0["id"], {name: True for name in TIER_0_CHECKS})
        with registry.connect() as db:
            tier_a = db.execute("SELECT id,reserved_ps FROM evaluations WHERE candidate_id=? AND tier='A'",
                                (item["candidate_id"],)).fetchone()
        assert tier_a["reserved_ps"] == 155
        sign = -1 if item["sign"] == "minus" else 1
        values = {name: sign * item["delta"] * (direction_index // 2 + property_index + 1)
                  for property_index, name in enumerate(PROPERTY_KEYS)}
        design = {key: item[key] for key in ("direction", "sign", "delta", "match_id", "seeds_sha256")}
        metrics = tier_a_metrics()
        metrics.update(metric_overrides or {})
        controller.record_tier_a(tier_a["id"], metrics, used_ps=155,
                                 evaluator="mock-sensitivity",
                                 supplemental={"sensitivity": values, "design": design})


def test_sensitivity_protocol_is_tier_a_superset_with_exact_cost():
    protocol = load_sensitivity_protocol()
    assert len(protocol["states"]) == 5
    assert protocol["total_md_ps_per_candidate"] == 155
    assert 24 * protocol["total_md_ps_per_candidate"] == 3720
    assert protocol["first_live_handoff"] == "pause"


def test_sensitivity_evaluator_extracts_all_jacobian_observables(monkeypatch):
    protocol, base = load_sensitivity_protocol(), load_tier_a_protocol()
    model = json.loads((ROOT / "frozen-c34.json").read_text())

    class Runner:
        def __call__(self, profile, density, state_protocol, *, central):
            temperature = state_protocol["temperature_K"]
            pressure = 1 + 20000 * (density - .99705) + 5.6863717 * (temperature - 298.15)
            return {"density_g_cm3": density, "temperature_samples_K": [temperature] * 2,
                    "pressure_samples_bar": [pressure] * 2,
                    "potential_samples_kJ_mol": [-22000.0] * 2,
                    "frames_A": [np.zeros((512, 3))] if central else [],
                    "boxes_A": [np.ones(3) * 25] if central else [],
                    "nve_total_energy_kJ_mol": [0, .1] if central else [],
                    "dangerous_neighbor_builds": 0,
                    "integrated_ps": 35 if central else 30}

    monkeypatch.setattr(sensitivity_module, "_summarize",
                        lambda *args, **kwargs: {"status": "passed", "metrics": tier_a_metrics(),
                                                "diagnostics": {"cohesion_proxy_kJ_mol": 44}})
    monkeypatch.setattr(sensitivity_module, "_structure",
                        lambda *args, **kwargs: {"rdf_rmse": .12})
    monkeypatch.setattr(sensitivity_module, "_tetrahedral_order", lambda *args: .72)
    evidence = evaluate_sensitivity("candidate", model, {}, {"kind": "c35-tier-a-baseline"},
                                    root=ROOT, protocol=protocol, runner=Runner(),
                                    design_record={"direction": "K1", "sign": "plus"})
    assert evidence["status"] == "passed"
    assert evidence["integrated_ps"] == 155
    assert set(evidence["sensitivity"]) == set(PROPERTY_KEYS)
    assert evidence["sensitivity"]["compressibility"] == pytest.approx(1 / (.99705 * 20000))
    assert evidence["sensitivity"]["pressure_temperature_slope"] == pytest.approx(5.6863717)


def test_first_live_workflow_freezes_then_pauses_before_coefficients(tmp_path):
    registry, controller, sentinel_id = setup_registry(tmp_path)
    workflow = SensitivityCoefficientWorkflow.create(
        registry, controller, configuration_sha256="b" * 64,
        sentinel_candidate_id=sentinel_id, sentinel_reference=tier_a_metrics(), handoff="pause")
    report = workflow.report()
    assert report["status"] == "sensitivity-running"
    assert workflow.manifest()["candidate_count"] == 24
    assert workflow.manifest()["aggregate_md_ps"] == 3720
    complete_sensitivity(registry, controller, workflow)
    result = workflow.advance()
    assert result["status"] == "sensitivity-complete-paused"
    assert result["requires_explicit_continue"] is True
    repeated_advance = workflow.advance()
    assert repeated_advance["status"] == "sensitivity-complete-paused"
    assert repeated_advance["requires_explicit_continue"] is True
    assert repeated_advance["freeze"]["freeze_sha256"] == result["freeze"]["freeze_sha256"]
    assert workflow.report()["optimizer_campaign_id"] is None
    continued = workflow.continue_coefficients()
    assert continued["status"] == "coefficients-running"
    assert workflow.report()["optimizer_campaign_id"]
    repeated_continue = workflow.continue_coefficients()
    assert repeated_continue["optimizer_campaign_id"] == continued["optimizer_campaign_id"]
    assert repeated_continue["reused"] is True


def test_repeated_start_reuses_the_same_workflow(tmp_path):
    registry, controller, sentinel_id = setup_registry(tmp_path)
    kwargs = {"configuration_sha256": "d" * 64,
              "sentinel_candidate_id": sentinel_id,
              "sentinel_reference": tier_a_metrics(), "handoff": "pause"}
    first = SensitivityCoefficientWorkflow.create(registry, controller, **kwargs)
    second = SensitivityCoefficientWorkflow.create(registry, controller, **kwargs)
    assert second.id == first.id
    assert second.manifest() == first.manifest()
    with registry.connect() as db:
        event_count = db.execute(
            "SELECT COUNT(*) FROM optimization_workflow_events WHERE workflow_id=? AND kind='created'",
            (first.id,)).fetchone()[0]
    assert event_count == 1


def test_tier_0_rejection_stops_instead_of_waiting_forever(tmp_path):
    registry, controller, sentinel_id = setup_registry(tmp_path)
    workflow = SensitivityCoefficientWorkflow.create(
        registry, controller, configuration_sha256="e" * 64,
        sentinel_candidate_id=sentinel_id, sentinel_reference=tier_a_metrics(), handoff="pause")
    first = workflow.manifest()["items"][0]
    with registry.connect() as db:
        evaluation_id = db.execute(
            "SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'",
            (first["candidate_id"],)).fetchone()[0]
    failed_checks = {name: True for name in TIER_0_CHECKS}
    failed_checks[sorted(TIER_0_CHECKS)[0]] = False
    controller.record_tier_0(evaluation_id, failed_checks)
    result = workflow.advance()
    assert result["status"] == "audit-required"
    assert result["failures"] == [{"candidate_id": first["candidate_id"],
                                   "tier": "0", "status": "rejected"}]


def test_accuracy_rejected_candidates_remain_rejected_but_freeze_evidence(tmp_path):
    registry, controller, sentinel_id = setup_registry(tmp_path)
    workflow = SensitivityCoefficientWorkflow.create(
        registry, controller, configuration_sha256="f" * 64,
        sentinel_candidate_id=sentinel_id, sentinel_reference=tier_a_metrics(), handoff="pause")
    complete_sensitivity(registry, controller, workflow,
                         {"central_pressure_abs_error_bar": 100.0})
    result = workflow.advance()
    assert result["status"] == "sensitivity-complete-paused"
    assert result["accuracy_rejections_used"] == 24
    assert all(item["evaluation_status"] == "rejected"
               for item in result["freeze"]["candidate_evidence"])
    with registry.connect() as db:
        rejected = db.execute(
            "SELECT COUNT(*) FROM evaluations WHERE tier='A' AND phase='sensitivity' AND status='rejected'"
        ).fetchone()[0]
    assert rejected == 24


def test_safety_rejected_candidate_blocks_sensitivity_freeze(tmp_path):
    registry, controller, sentinel_id = setup_registry(tmp_path)
    workflow = SensitivityCoefficientWorkflow.create(
        registry, controller, configuration_sha256="a" * 64,
        sentinel_candidate_id=sentinel_id, sentinel_reference=tier_a_metrics(), handoff="pause")
    complete_sensitivity(registry, controller, workflow, {"safety_failure": True})
    result = workflow.advance()
    assert result["status"] == "audit-required"
    assert result["failures"][0]["reasons"] == ["non-accuracy-tier-a-rejection", "safety_failure"]
    assert workflow.report()["freeze"] is None


def test_continue_mode_automatically_creates_coefficient_campaign(tmp_path):
    registry, controller, sentinel_id = setup_registry(tmp_path)
    workflow = SensitivityCoefficientWorkflow.create(
        registry, controller, configuration_sha256="c" * 64,
        sentinel_candidate_id=sentinel_id, sentinel_reference=tier_a_metrics(), handoff="continue")
    complete_sensitivity(registry, controller, workflow)
    result = workflow.advance()
    assert result["status"] == "coefficients-running"
    assert result["optimizer_campaign_id"]


def test_sensitivity_tier_a_summary_uses_the_protocol_the_states_ran_with(monkeypatch):
    protocol = load_sensitivity_protocol()
    model = json.loads((ROOT / "frozen-c34.json").read_text())
    captured = {}

    class Runner:
        def __call__(self, profile, density, state_protocol, *, central):
            return {"density_g_cm3": density, "temperature_samples_K": [state_protocol["temperature_K"]] * 2,
                    "pressure_samples_bar": [1.0] * 2, "potential_samples_kJ_mol": [-22000.0] * 2,
                    "frames_A": [np.zeros((512, 3))] if central else [],
                    "boxes_A": [np.ones(3) * 25] if central else [],
                    "nve_total_energy_kJ_mol": [0, .1] if central else [],
                    "dangerous_neighbor_builds": 0, "integrated_ps": 35 if central else 30}

    def summarize(candidate_id, model, states, root, summary_protocol, baseline, *, baseline_run):
        captured["protocol"] = summary_protocol
        return {"status": "passed", "metrics": tier_a_metrics(), "diagnostics": {}}

    monkeypatch.setattr(sensitivity_module, "_summarize", summarize)
    monkeypatch.setattr(sensitivity_module, "_structure", lambda *args, **kwargs: {"rdf_rmse": .12})
    monkeypatch.setattr(sensitivity_module, "_tetrahedral_order", lambda *args: .72)
    evaluate_sensitivity("candidate", model, {}, {"kind": "c35-tier-a-baseline"},
                         root=ROOT, protocol=protocol, runner=Runner())
    # The matched c34 baseline is validated against this protocol, so it must carry the run seed.
    assert captured["protocol"]["seed"] == protocol["seed"]
    assert captured["protocol"] == sensitivity_module.matched_tier_a_protocol(protocol)


def test_original_c34_baseline_resolves_to_the_sensitivity_matched_calibration(tmp_path):
    original = {"kind": "c35-tier-a-baseline", "protocol_sha256": content_hash(load_tier_a_protocol()),
                "pressure_screen_rmse_bar": 37.9}
    matched = {"kind": "c35-tier-a-baseline",
               "protocol_sha256": content_hash(sensitivity_module.matched_tier_a_protocol()),
               "pressure_screen_rmse_bar": 107.6}
    report = {"kind": "c35-sensitivity-c34-baseline", "baseline": matched}
    report["report_sha256"] = content_hash(report)
    path = tmp_path / "reports/c35-sensitivity-c34-baseline-v1.json"
    path.parent.mkdir()
    path.write_text(json.dumps(report))
    assert sensitivity_module.sensitivity_baseline(original, tmp_path) == matched
    assert sensitivity_module.sensitivity_baseline(matched, tmp_path) == matched
    with pytest.raises(RuntimeError, match="calibrate_c34_sensitivity_baseline"):
        sensitivity_module.sensitivity_baseline(original, tmp_path / "missing")
