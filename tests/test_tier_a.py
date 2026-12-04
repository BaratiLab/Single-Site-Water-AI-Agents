import copy
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from waterpot.candidate_execution import persist_candidate_artifacts
from waterpot.optimization import OptimizationRegistry, SearchController, TIER_0_CHECKS, content_hash
from waterpot.store import Store
from waterpot.tier_a import (evaluate_tier_a, load_tier_a_protocol, run_tier_a,
                             TierARuntimeError, tier_a_baseline, tier_a_jobs)
import waterpot.tier_a as tier_a_module


ROOT = Path(__file__).parents[1]


def proposal():
    return {"parent_id": "c34", "coefficients": {"K1": -0.1667931559207833},
            "symbolic_form": "c34", "hypothesis": "Tier A sentinel",
            "bounds": {"K1": [-.3, .1]}}


def executable_environment():
    return (importlib.util.find_spec("lammps") is not None
            and (ROOT / "build/cg_joint_rebuilt.so").is_file()
            and (ROOT / "protocols/execution-c34-v1.json").is_file())


def model():
    return json.loads((ROOT / "frozen-c34.json").read_text())


def baseline_record(protocol, pressure_rmse=10.0):
    frozen_hash = tier_a_module._physics_model_hash(model())
    return {"schema_version": 1, "kind": "c35-tier-a-baseline", "candidate_id": "c34-sentinel",
            "protocol_sha256": content_hash(protocol), "pressure_screen_rmse_bar": pressure_rmse,
            "physics_model_sha256": frozen_hash, "evidence_sha256": "1" * 64}


class FakeRunner:
    def __init__(self, p, m, *, fail=False):
        self.p, self.m, self.fail = p, m, fail

    def __call__(self, profile, density, protocol, *, central):
        if self.fail:
            raise RuntimeError("synthetic MD failure")
        index = list(self.p["densities_g_cm3"]).index(density)
        isolated = tier_a_module._isolated_energy(self.m)
        potential = self.p["sites"] * (isolated + tier_a_module.GAS_CONSTANT_KJ_MOL_K * self.p["temperature_K"]
                                        - self.p["cohesion_target_kJ_mol"])
        return {"density_g_cm3": density,
                "temperature_samples_K": [self.p["temperature_K"]] * 2,
                "pressure_samples_bar": [self.p["pressure_targets_bar"][index] + 5.0] * 2,
                "potential_samples_kJ_mol": [potential] * 2,
                "frames_A": [np.zeros((self.p["sites"], 3))] if central else [],
                "boxes_A": [np.ones(3) * 25] if central else [],
                "nve_total_energy_kJ_mol": [0.0, 0.5] if central else [],
                "dangerous_neighbor_builds": 0,
                "integrated_ps": 35.0 if central else 30.0}


def test_protocol_jobs_are_the_frozen_95_ps_screen():
    protocol = load_tier_a_protocol()
    jobs = tier_a_jobs("abc", protocol)
    assert len(jobs) == 4
    assert {job["seed"] for job in jobs} == {35129815}
    assert sum(job.get("equilibration_ps", 0) + job["production_ps"] for job in jobs) == 95
    assert jobs[-1]["starts_from"] == "central-nvt-final-state"


def test_matched_metrics_pass_and_missing_baseline_fails_closed(monkeypatch):
    p, m = load_tier_a_protocol(), model()
    monkeypatch.setattr(tier_a_module, "_structure",
                        lambda *args: {"rdf_rmse": .1, "coordination": 4.1, "rdf_frames": 1})
    monkeypatch.setattr(tier_a_module, "_minimum_distances", lambda *args: 2.3)
    baseline = baseline_record(p)
    evidence = evaluate_tier_a("candidate", m, {}, root=ROOT, baseline=baseline,
                               protocol=p, runner=FakeRunner(p, m))
    assert evidence["status"] == "passed"
    assert evidence["metrics"]["pressure_screen_relative_to_c34"] == pytest.approx(.5)
    assert evidence["metrics"]["cohesion_relative_error"] < 1e-12
    assert evidence["integrated_ps"] == 95
    rejected = evaluate_tier_a("candidate", m, {}, root=ROOT, baseline=None,
                               protocol=p, runner=FakeRunner(p, m))
    assert rejected["status"] == "rejected"
    assert rejected["metrics"]["safety_failure"] is True


def test_symbolic_runtime_margins_are_aggregated(monkeypatch):
    p, m = load_tier_a_protocol(), model()
    monkeypatch.setattr(tier_a_module, "_structure",
                        lambda *args: {"rdf_rmse": .1, "coordination": 4.1, "rdf_frames": 1})
    monkeypatch.setattr(tier_a_module, "_minimum_distances", lambda *args: 2.3)

    class SymbolicRunner(FakeRunner):
        def __call__(self, profile, density, protocol, *, central):
            state = super().__call__(profile, density, protocol, central=central)
            index = list(self.p["densities_g_cm3"]).index(density)
            state["symbolic_runtime"] = {
                "maximum_coordination": 3.0 + index,
                "minimum_effective_angular_stiffness_kJ_mol": 590.0 - index,
                "guard_passed": True,
            }
            return state

    evidence = evaluate_tier_a(
        "candidate", m, {}, root=ROOT, baseline=baseline_record(p), protocol=p,
        runner=SymbolicRunner(p, m))
    runtime = evidence["diagnostics"]["symbolic_runtime"]
    assert runtime["maximum_coordination"] == 5.0
    assert runtime["minimum_effective_angular_stiffness_kJ_mol"] == 588.0
    assert runtime["guard_passed"] is True


def test_runtime_failure_is_rejected_without_spending_unrun_md():
    p, m = load_tier_a_protocol(), model()
    evidence = evaluate_tier_a("candidate", m, {}, root=ROOT, baseline={},
                               protocol=p, runner=FakeRunner(p, m, fail=True))
    assert evidence["status"] == "rejected"
    assert evidence["integrated_ps"] == 0
    assert evidence["failure_classes"] == ["runtime-or-reference-error"]

    class PartialFailure:
        def __call__(self, *args, **kwargs):
            raise TierARuntimeError("synthetic partial failure", 7.25)

    partial = evaluate_tier_a("candidate", m, {}, root=ROOT, baseline={},
                              protocol=p, runner=PartialFailure())
    assert partial["integrated_ps"] == 7.25


def test_run_tier_a_persists_evidence_and_completes_queue(tmp_path, monkeypatch):
    p, m = load_tier_a_protocol(), model()
    registry = OptimizationRegistry(tmp_path / "optimization")
    controller = SearchController(registry)
    identifier, _ = controller.submit_candidate(proposal())
    with registry.connect() as db:
        tier0_id = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'", (identifier,)).fetchone()[0]
    controller.record_tier_0(tier0_id, {name: True for name in TIER_0_CHECKS})
    with registry.connect() as db:
        tier_a_id = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='A'", (identifier,)).fetchone()[0]
    monkeypatch.setattr(tier_a_module, "_structure",
                        lambda *args: {"rdf_rmse": .1, "coordination": 4.1, "rdf_frames": 1})
    monkeypatch.setattr(tier_a_module, "_minimum_distances", lambda *args: 2.3)
    profile = {"candidate_id": identifier}
    baseline = baseline_record(p)
    result = run_tier_a(controller, tier_a_id, m, profile, baseline, root=ROOT,
                        store=Store(tmp_path / "store"), protocol=p, runner=FakeRunner(p, m))
    assert result["signed_metric"]["status"] == "passed"
    assert result["signed_metric"]["used_ps"] == 95
    assert {item["role"] for item in registry.evaluation_artifacts(tier_a_id)} == {"tier-a-baseline", "tier-a-evidence"}


@pytest.mark.skipif(not executable_environment(), reason="pinned LAMMPS candidate runtime is unavailable")
def test_real_lammps_short_smoke_produces_complete_tier_a_evidence(tmp_path):
    registry = OptimizationRegistry(tmp_path / "optimization")
    controller = SearchController(registry)
    identifier, _ = controller.submit_candidate(proposal())
    persisted = persist_candidate_artifacts(
        proposal(), model(), json.loads((ROOT / "protocols/execution-c34-v1.json").read_text()),
        root=ROOT, store=Store(tmp_path / "store"), registry=registry)
    p = copy.deepcopy(load_tier_a_protocol())
    p.update({"equilibration_ps": .002, "production_ps": .002, "nve_ps": .001,
              "thermo_interval_steps": 1, "structure_interval_steps": 1, "nve_interval_steps": 1})
    baseline_evidence = evaluate_tier_a(identifier, persisted["model"], persisted["execution_profile"],
                                        root=ROOT, baseline=None, protocol=p, baseline_run=True)
    baseline = tier_a_baseline(baseline_evidence)
    evidence = evaluate_tier_a(identifier, persisted["model"], persisted["execution_profile"],
                               root=ROOT, baseline=baseline, protocol=p)
    assert evidence["integrated_ps"] == pytest.approx(.013)
    assert len(evidence["diagnostics"]["mean_pressure_bar"]) == 3
    assert evidence["metrics"]["pressure_screen_relative_to_c34"] == pytest.approx(1.0)
    assert np.isfinite(evidence["metrics"]["rdf_rmse"])
