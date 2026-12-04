import json
import importlib.util
from pathlib import Path

from waterpot.numerical_optimizer import OptimizerCampaign, baseline_candidate
from waterpot.optimization import (OptimizationRegistry, SearchController, TIER_0_CHECKS,
                                   canonical_json, content_hash)
from waterpot.optimization_launch import (calibrated_baseline, end_to_end_mock_dry_run,
                                          launch_preflight)
from waterpot.store import Store
from waterpot.tier_a import _physics_model_hash, load_tier_a_protocol, tier_a_baseline


ROOT = Path(__file__).parents[1]


def metrics():
    return {"central_pressure_abs_error_bar": 20.0, "pressure_screen_relative_to_c34": 1.0,
            "cohesion_relative_error": .01, "rdf_rmse": .1,
            "nve_range_kj_mol_bead": .001, "minimum_pair_distance_A": 2.0,
            "temperature_K": 298.15}


def setup_sentinel(registry):
    controller = SearchController(registry)
    identifier, _ = controller.submit_candidate(baseline_candidate())
    with registry.connect() as db:
        tier0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'", (identifier,)).fetchone()[0]
    controller.record_tier_0(tier0, {name: True for name in TIER_0_CHECKS})
    with registry.connect() as db:
        tier_a = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='A'", (identifier,)).fetchone()[0]
    controller.record_tier_a(tier_a, metrics(), used_ps=95, evaluator="mock")
    return controller, identifier, tier_a


def persist_mock_baseline(registry, store, evaluation_id, candidate_id):
    frozen = json.loads((ROOT / "frozen-c34.json").read_text())
    evidence = {"schema_version": 1, "kind": "c35-tier-a-evidence", "candidate_id": candidate_id,
                "protocol_sha256": content_hash(load_tier_a_protocol()),
                "physics_model_sha256": _physics_model_hash(frozen), "status": "passed",
                "diagnostics": {"pressure_screen_rmse_bar": 25.0}}
    baseline = tier_a_baseline(evidence)
    path = store.root / "mock-baseline.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json(baseline) + b"\n")
    artifact = store.add_artifact(path)
    registry.record_evaluation_artifact(evaluation_id, "tier-a-baseline", artifact)
    return baseline


def small_freeze():
    record = {"schema_version": 1, "kind": "c35-sensitivity-freeze", "protocol_sha256": "a" * 64,
              "properties": ["pressure"], "jacobian": {"K1": [1.0]},
              "evidence": {}, "active_directions": ["K1"],
              "active_bounds": {"K1": [-.3, .1]}, "baseline": {"K1": -.1667931559207833}}
    record["freeze_sha256"] = content_hash(record)
    return record


def mock_preflight_root(tmp_path: Path) -> Path:
    root = tmp_path / "preflight-root"
    for relative in ("frozen-c34.json", "frozen_model.params", "frozen_start512.data",
                     "Campaign-source-and-audit.zip", "protocols/execution-c34-v1.json",
                     "cg_moment.cpp"):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.symlink_to(ROOT / relative)
    for relative in ("build/cg_joint_rebuilt.so", "build/lammps-install/lib/liblammps.so"):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"mock preflight fixture\n")
    return root


def test_evaluation_claims_are_unique_and_globally_capped(tmp_path):
    registry = OptimizationRegistry(tmp_path / "optimization")
    controller = SearchController(registry)
    for index in range(5):
        candidate = baseline_candidate()
        candidate["coefficients"] = {"K1": -.20 + index * .01}
        candidate["bounds"] = {"K1": [-.3, .1]}
        candidate["hypothesis"] = f"claim-{index}"
        controller.submit_candidate(candidate)
    claims = [registry.claim_evaluation("0", f"worker-{index}") for index in range(4)]
    assert all(claims) and len({claim["id"] for claim in claims}) == 4
    assert registry.claim_evaluation("0", "worker-4") is None
    registry.release_evaluation_claim(claims[0]["id"], "worker-0")
    assert registry.claim_evaluation("0", "worker-4") is not None


def test_end_to_end_mock_dry_run_reaches_tier_b_without_md(tmp_path):
    report = end_to_end_mock_dry_run(root=ROOT, work_root=tmp_path / "dry")
    assert report["status"] == "passed"
    assert report["mock_only"] is True
    assert 1 <= report["tier_b_promotions"] <= 3
    assert report["report_sha256"] == content_hash({key: value for key, value in report.items()
                                                     if key != "report_sha256"})


def test_preflight_distinguishes_sensitivity_from_coefficient_readiness(tmp_path, monkeypatch):
    registry, store = OptimizationRegistry(tmp_path / "optimization"), Store(tmp_path / "store")
    _, sentinel_id, tier_a = setup_sentinel(registry)
    baseline = persist_mock_baseline(registry, store, tier_a, sentinel_id)
    assert calibrated_baseline(registry) == baseline
    dry = end_to_end_mock_dry_run(root=ROOT, work_root=tmp_path / "dry")
    root = mock_preflight_root(tmp_path)
    real_find_spec = importlib.util.find_spec
    monkeypatch.setattr("waterpot.optimization_launch.importlib.util.find_spec",
                        lambda name: object() if name == "lammps" else real_find_spec(name))
    sensitivity_ready = launch_preflight(root=root, registry=registry, store=store, dry_run_report=dry)
    assert sensitivity_ready["status"] == "ready-for-sensitivity"
    assert not sensitivity_ready["ready_for_coefficients"]
    OptimizerCampaign.create(registry, small_freeze(), sentinel_candidate_id=sentinel_id,
                             sentinel_reference=metrics())
    coefficient_ready = launch_preflight(root=root, registry=registry, store=store, dry_run_report=dry)
    assert coefficient_ready["status"] == "ready-for-coefficients"
