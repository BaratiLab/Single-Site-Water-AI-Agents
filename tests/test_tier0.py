import copy
import importlib.util
import json
from pathlib import Path

import pytest

from waterpot.candidate_execution import persist_candidate_artifacts
from waterpot.optimization import OptimizationRegistry, SearchController, TIER_0_CHECKS
from waterpot.store import Store
from waterpot.tier0 import evaluate_tier0, load_tier0_protocol, run_tier0


ROOT = Path(__file__).parents[1]


def proposal():
    return {"parent_id": "c34", "coefficients": {"K1": -.18, "radial_core": .1, "angular_scale": 1.02},
            "symbolic_form": "c34", "hypothesis": "Tier 0 integration test",
            "bounds": {"K1": [-.3, .1], "radial_core": [-1, 1], "angular_scale": [.8, 1.2]}}


def executable_environment():
    return (importlib.util.find_spec("lammps") is not None
            and (ROOT / "build/cg_joint_rebuilt.so").is_file()
            and (ROOT / "protocols/execution-c34-v1.json").is_file())


def baseline_proposal():
    return {"parent_id": "c34", "coefficients": {"K1": -0.1667931559207833},
            "symbolic_form": "c34", "hypothesis": "exact c34 Tier 0 sentinel",
            "bounds": {"K1": [-.3, .1]}}


def setup_candidate(tmp_path, candidate=None):
    candidate = candidate or proposal()
    registry = OptimizationRegistry(tmp_path / "optimization")
    controller = SearchController(registry)
    identifier, _ = controller.submit_candidate(candidate)
    store = Store(tmp_path / "store")
    persisted = persist_candidate_artifacts(
        candidate, json.loads((ROOT / "frozen-c34.json").read_text()),
        json.loads((ROOT / "protocols/execution-c34-v1.json").read_text()),
        root=ROOT, store=store, registry=registry)
    with registry.connect() as db:
        evaluation_id = db.execute(
            "SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'", (identifier,)).fetchone()[0]
    return registry, controller, store, persisted, evaluation_id


def test_tier0_protocol_is_complete_and_fail_closed():
    protocol = load_tier0_protocol()
    assert protocol["finite_difference"]["force_max_abs_error_kJ_mol_A"] == 1e-6
    assert protocol["finite_difference"]["virial_max_abs_error_kJ_mol"] == 1e-3
    assert len(TIER_0_CHECKS) == 15


@pytest.mark.skipif(not executable_environment(), reason="pinned LAMMPS candidate runtime is unavailable")
def test_safe_candidate_passes_real_tier0_and_queues_tier_a(tmp_path):
    registry, controller, store, persisted, evaluation_id = setup_candidate(tmp_path)
    result = run_tier0(controller, evaluation_id, proposal(), persisted["model"],
                       persisted["execution_profile"], persisted["artifacts"], root=ROOT, store=store)
    assert result["evidence"]["status"] == "passed"
    assert all(result["evidence"]["checks"].values())
    assert result["evidence"]["diagnostics"]["mechanics"]["force_max_abs_error_kj_mol_A"] < 1e-6
    assert result["evidence"]["diagnostics"]["mechanics"]["virial_max_abs_error_kj_mol"] < 1e-3
    assert result["signed_metric"]["status"] == "passed"
    assert registry.evaluation_artifacts(evaluation_id)[0]["role"] == "tier-0-evidence"
    with registry.connect() as db:
        tier_a = db.execute("SELECT status,reserved_ps FROM evaluations WHERE candidate_id=? AND tier='A'",
                            (persisted["candidate_id"],)).fetchone()
    assert tuple(tier_a) == ("queued", 95.0)


@pytest.mark.skipif(not executable_environment(), reason="pinned LAMMPS candidate runtime is unavailable")
def test_exact_c34_sentinel_passes_real_tier0(tmp_path):
    _, _, _, persisted, _ = setup_candidate(tmp_path, baseline_proposal())
    evidence = evaluate_tier0(persisted["candidate_id"], baseline_proposal(), persisted["model"],
                              persisted["execution_profile"], persisted["artifacts"], root=ROOT)
    assert evidence["status"] == "passed"
    assert evidence["failure_classes"] == []


@pytest.mark.skipif(not executable_environment(), reason="pinned LAMMPS candidate runtime is unavailable")
def test_tier0_rejects_stability_and_identity_failures(tmp_path):
    _, _, _, persisted, _ = setup_candidate(tmp_path)
    broken_model = copy.deepcopy(persisted["model"])
    broken_model["embedding"]["h4"] = 0
    broken_model["pair_coefficients_descending"][3][-1] = .1
    broken_artifacts = copy.deepcopy(persisted["artifacts"])
    broken_artifacts["model-json"]["sha256"] = "0" * 64
    evidence = evaluate_tier0(persisted["candidate_id"], proposal(), broken_model,
                              persisted["execution_profile"], broken_artifacts, root=ROOT)
    assert evidence["status"] == "rejected"
    assert {"content_identity", "lower_bounded_embedding", "cutoff_continuity"}.issubset(evidence["failure_classes"])
