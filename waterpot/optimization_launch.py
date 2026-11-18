"""C35 evaluator workers, c34 Tier A calibration, dry run, and launch preflight."""
from __future__ import annotations

import importlib.util
import json
import math
import tempfile
from pathlib import Path
from typing import Mapping

from .candidate_execution import persist_candidate_artifacts
from .candidate_model import load_mode_spec
from .numerical_optimizer import (PROPERTY_KEYS, OptimizerCampaign, baseline_candidate,
                                  freeze_sensitivity, load_optimizer_protocol,
                                  sensitivity_design)
from .optimization import (OptimizationRegistry, SearchController, TIER_0_CHECKS,
                           canonical_json, content_hash, verify_signed_metric)
from .store import Store, sha256_file
from .tier0 import run_tier0
from .tier0 import load_tier0_protocol
from .tier_a import (evaluate_tier_a, load_tier_a_protocol, run_tier_a,
                     tier_a_baseline, _physics_model_hash)
from .tier_b import load_tier_b_protocol, run_tier_b
from .sensitivity_workflow import load_sensitivity_protocol, run_sensitivity


ROOT = Path(__file__).resolve().parents[1]
BASELINE_PROFILE = ROOT / "protocols/execution-c34-v1.json"


def _load_candidate_artifacts(registry: OptimizationRegistry, candidate_id: str,
                              root: Path) -> tuple[dict, dict, dict]:
    artifacts = {item["role"]: item for item in registry.candidate_artifacts(candidate_id)}
    required = {"model-json", "parameter-file", "execution-profile"}
    if set(artifacts) != required:
        raise RuntimeError("candidate does not have a complete immutable execution bundle")
    for item in artifacts.values():
        if not Path(item["path"]).is_file() or sha256_file(Path(item["path"])) != item["sha256"]:
            raise RuntimeError("candidate execution artifact is missing or corrupt")
    model = json.loads(Path(artifacts["model-json"]["path"]).read_text())
    profile = json.loads(Path(artifacts["execution-profile"]["path"]).read_text())
    profile_model = profile.get("model", {})
    for path_key, hash_key in (("plugin", "plugin_sha256"),
                               ("plugin_source", "plugin_source_sha256")):
        if profile_model.get("symbolic_backend") and hash_key in profile_model:
            path = Path(profile_model.get(path_key, ""))
            if not path.is_absolute():
                path = Path(root) / path
            if not path.is_file() or sha256_file(path) != profile_model[hash_key]:
                raise RuntimeError(f"candidate execution {path_key} is missing or corrupt")
    return model, profile, artifacts


class OptimizationEvaluatorWorker:
    """One controller-authorized Tier 0/A worker; claims prevent duplicate concurrent work."""
    def __init__(self, registry: OptimizationRegistry, store: Store, *, root: Path,
                 worker_id: str, baseline: Mapping[str, object]):
        self.registry, self.store, self.root = registry, store, Path(root)
        self.worker_id, self.baseline = worker_id, dict(baseline)
        self.controller = SearchController(registry)
        self.baseline_model = json.loads((self.root / "frozen-c34.json").read_text())
        self.baseline_profile = json.loads((self.root / "protocols/execution-c34-v1.json").read_text())

    def run_next(self, tier: str, *, phase: str | None = None) -> dict | None:
        if tier not in {"0", "A"}:
            raise ValueError("this worker executes only Tier 0 and Tier A")
        claim = self.registry.claim_evaluation(tier, self.worker_id, phase=phase)
        if claim is None:
            return None
        try:
            candidate = self.registry.candidate(claim["candidate_id"])
            if len(self.registry.candidate_artifacts(claim["candidate_id"])) < 3:
                persist_candidate_artifacts(candidate, self.baseline_model, self.baseline_profile,
                                            root=self.root, store=self.store, registry=self.registry)
            model, profile, artifacts = _load_candidate_artifacts(
                self.registry, claim["candidate_id"], self.root)
            if tier == "0":
                return run_tier0(self.controller, claim["id"], candidate, model, profile, artifacts,
                                 root=self.root, store=self.store)
            if claim["phase"] == "sensitivity":
                design = None
                with self.registry.connect() as db:
                    manifests = [json.loads(row[0]) for row in db.execute(
                        "SELECT manifest_json FROM optimization_workflows")]
                for manifest in manifests:
                    matches = [item for item in manifest["items"]
                               if item["candidate_id"] == claim["candidate_id"]]
                    if matches:
                        design = {key: matches[0][key] for key in
                                  ("direction", "sign", "delta", "match_id",
                                   "configuration_sha256", "seeds_sha256")}
                        break
                if design is None:
                    raise RuntimeError("sensitivity evaluation is not attached to a workflow manifest")
                return run_sensitivity(self.controller, claim["id"], model, profile, self.baseline,
                                       root=self.root, store=self.store, design_record=design)
            return run_tier_a(self.controller, claim["id"], model, profile, self.baseline,
                              root=self.root, store=self.store)
        finally:
            self.registry.release_evaluation_claim(claim["id"], self.worker_id)

    def finalize_next_tier_b(self, jobs, results, *, finalist: bool = False) -> dict | None:
        """Finalize one claimed Tier B evaluation after its adaptive MD jobs are complete."""
        claim = self.registry.claim_evaluation("B", self.worker_id)
        if claim is None:
            return None
        try:
            return run_tier_b(self.controller, claim["id"], claim["candidate_id"], jobs, results,
                              store=self.store, finalist=finalist)
        finally:
            self.registry.release_evaluation_claim(claim["id"], self.worker_id)


def calibrated_baseline(registry: OptimizationRegistry) -> dict | None:
    with registry.connect() as db:
        row = db.execute(
            "SELECT a.path,a.sha256 FROM evaluation_artifacts a JOIN evaluations e ON e.id=a.evaluation_id "
            "WHERE a.role='tier-a-baseline' AND e.status IN ('passed','rejected') ORDER BY a.created_at LIMIT 1").fetchone()
    if row is None:
        return None
    path = Path(row["path"])
    if not path.is_file() or sha256_file(path) != row["sha256"]:
        raise RuntimeError("stored c34 Tier A baseline is missing or corrupt")
    value = json.loads(path.read_text())
    if value.get("kind") != "c35-tier-a-baseline":
        raise RuntimeError("stored Tier A baseline has the wrong schema")
    frozen = json.loads((ROOT / "frozen-c34.json").read_text())
    if (value.get("physics_model_sha256") != _physics_model_hash(frozen)
            or value.get("protocol_sha256") != content_hash(load_tier_a_protocol())):
        raise RuntimeError("stored Tier A baseline does not match frozen c34/protocol identity")
    return value


def calibrate_c34_tier_a(*, root: Path, registry: OptimizationRegistry, store: Store) -> dict:
    """Run the exact 95 ps c34 screen once and persist its matched comparison baseline."""
    existing = calibrated_baseline(registry)
    if existing is not None:
        return {"status": "reused", "baseline": existing}
    root = Path(root)
    controller = SearchController(registry)
    proposal = baseline_candidate()
    candidate_id, _ = controller.submit_candidate(proposal, generation=0)
    baseline_model = json.loads((root / "frozen-c34.json").read_text())
    baseline_profile = json.loads((root / "protocols/execution-c34-v1.json").read_text())
    if not registry.candidate_artifacts(candidate_id):
        persisted = persist_candidate_artifacts(proposal, baseline_model, baseline_profile,
                                                root=root, store=store, registry=registry)
    else:
        model, profile, artifacts = _load_candidate_artifacts(registry, candidate_id)
        persisted = {"model": model, "execution_profile": profile, "artifacts": artifacts}
    with registry.connect() as db:
        tier0 = db.execute("SELECT id,status FROM evaluations WHERE candidate_id=? AND tier='0' ORDER BY created_at LIMIT 1",
                           (candidate_id,)).fetchone()
    if tier0["status"] == "queued":
        run_tier0(controller, tier0["id"], proposal, persisted["model"], persisted["execution_profile"],
                  persisted["artifacts"], root=root, store=store)
    with registry.connect() as db:
        tier0_status = db.execute("SELECT status FROM evaluations WHERE id=?", (tier0["id"],)).fetchone()[0]
        tier_a = db.execute("SELECT id,status FROM evaluations WHERE candidate_id=? AND tier='A' AND generation=0",
                            (candidate_id,)).fetchone()
    if tier0_status != "passed":
        raise RuntimeError("exact c34 failed Tier 0; Tier A calibration is blocked")
    if tier_a["status"] != "queued":
        raise RuntimeError("c34 Tier A calibration is terminal without a baseline artifact")
    evidence = evaluate_tier_a(candidate_id, persisted["model"], persisted["execution_profile"],
                               root=root, baseline=None, baseline_run=True)
    baseline = tier_a_baseline(evidence)
    store.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="c34-tier-a-calibration-", dir=store.root) as temporary:
        evidence_path = Path(temporary) / "tier-a-evidence.json"
        evidence_path.write_bytes(canonical_json(evidence) + b"\n")
        evidence_artifact = store.add_artifact(evidence_path)
        baseline_path = Path(temporary) / "tier-a-baseline.json"
        baseline_path.write_bytes(canonical_json(baseline) + b"\n")
        baseline_artifact = store.add_artifact(baseline_path)
    registry.record_evaluation_artifact(tier_a["id"], "tier-a-evidence", evidence_artifact)
    registry.record_evaluation_artifact(tier_a["id"], "tier-a-baseline", baseline_artifact)
    signed = controller.record_tier_a(tier_a["id"], evidence["metrics"],
                                      used_ps=evidence["integrated_ps"], evaluator="c35-tier-a-c34-calibration-v1")
    return {"status": "calibrated", "candidate_id": candidate_id, "baseline": baseline,
            "evidence": evidence, "signed_metric": signed,
            "artifacts": {"evidence": evidence_artifact, "baseline": baseline_artifact}}


def _mock_metrics(candidate_id: str) -> dict:
    offset = int(candidate_id[:8], 16) / 0xffffffff
    return {"central_pressure_abs_error_bar": 20.0 + offset,
            "pressure_screen_relative_to_c34": 1.0, "cohesion_relative_error": .01,
            "rdf_rmse": .10, "nve_range_kj_mol_bead": .001,
            "minimum_pair_distance_A": 2.0, "temperature_K": 298.15}


def _mock_sensitivity() -> dict:
    design = sensitivity_design("b" * 64)
    grouped = {}
    for index, item in enumerate(design):
        sign = -1 if item["sign"] == "minus" else 1
        metrics = {name: sign * item["delta"] * (index // 2 + property_index + 1)
                   for property_index, name in enumerate(PROPERTY_KEYS)}
        grouped.setdefault(item["direction"], {"delta": item["delta"]})[item["sign"]] = {
            "match_id": item["match_id"], "seeds_sha256": item["seeds_sha256"], "metrics": metrics}
    return grouped


def end_to_end_mock_dry_run(*, root: Path, work_root: Path) -> dict:
    """Exercise materialization, signed gates, restart, DE scheduling, and Tier B handoff without MD."""
    root, work_root = Path(root), Path(work_root)
    registry, store = OptimizationRegistry(work_root / "optimization"), Store(work_root / "store")
    controller = SearchController(registry)
    reference = _mock_metrics("0" * 64)
    sentinel_id, _ = controller.submit_candidate(baseline_candidate(), generation=0)
    persist_candidate_artifacts(baseline_candidate(), json.loads((root / "frozen-c34.json").read_text()),
                                json.loads((root / "protocols/execution-c34-v1.json").read_text()),
                                root=root, store=store, registry=registry)
    with registry.connect() as db:
        tier0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0'", (sentinel_id,)).fetchone()[0]
    controller.record_tier_0(tier0, {name: True for name in TIER_0_CHECKS}, evaluator="mock-tier0")
    with registry.connect() as db:
        tier_a = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='A'", (sentinel_id,)).fetchone()[0]
    controller.record_tier_a(tier_a, reference, used_ps=95, evaluator="mock-tier-a")
    freeze = freeze_sensitivity(_mock_sensitivity())
    campaign = OptimizerCampaign.create(registry, freeze, sentinel_candidate_id=sentinel_id,
                                        sentinel_reference=reference)
    first = campaign.step(controller)
    resumed = OptimizerCampaign(registry, campaign.id).step(controller)
    first_tokens = {item["token"] for item in first["submitted"]}
    resumed_tokens = {item["token"] for item in resumed["submitted"]}
    with registry.connect() as db:
        binding_count = db.execute(
            "SELECT COUNT(*) FROM optimizer_bindings WHERE campaign_id=?", (campaign.id,)).fetchone()[0]
    no_duplicate_resume = (first_tokens.isdisjoint(resumed_tokens)
                           and resumed["outstanding"] == first["outstanding"]
                           and binding_count == len(first_tokens | resumed_tokens))
    promoted = 0
    pending = list(first["submitted"]) + list(resumed["submitted"])
    for _ in range(300):
        candidate_ids = {submitted["candidate_id"] for submitted in pending}
        with registry.connect() as db:
            candidate_ids.update(row[0] for row in db.execute(
                "SELECT DISTINCT candidate_id FROM evaluations WHERE status='queued' AND tier IN ('0','A')"))
        for candidate_id in sorted(candidate_ids):
            candidate = registry.candidate(candidate_id)
            if not registry.candidate_artifacts(candidate_id):
                persist_candidate_artifacts(candidate, json.loads((root / "frozen-c34.json").read_text()),
                                            json.loads((root / "protocols/execution-c34-v1.json").read_text()),
                                            root=root, store=store, registry=registry)
            with registry.connect() as db:
                pending0 = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='0' AND status='queued'",
                                      (candidate_id,)).fetchone()
            if pending0:
                controller.record_tier_0(pending0[0], {name: True for name in TIER_0_CHECKS}, evaluator="mock-tier0")
            with registry.connect() as db:
                pending_a = db.execute("SELECT id FROM evaluations WHERE candidate_id=? AND tier='A' AND status='queued'",
                                       (candidate_id,)).fetchone()
            if pending_a:
                controller.record_tier_a(pending_a[0], _mock_metrics(candidate_id), used_ps=95,
                                         evaluator="mock-tier-a")
        current = campaign.step(controller)
        pending = list(current["submitted"])
        with registry.connect() as db:
            promoted = db.execute("SELECT COUNT(*) FROM evaluations WHERE tier='B'").fetchone()[0]
        if promoted:
            break
    with registry.connect() as db:
        signed_ok = all(verify_signed_metric(json.loads(row[0])) for row in db.execute(
            "SELECT record_json FROM evaluations WHERE record_json IS NOT NULL"))
    checks = {"candidate_materialization": bool(registry.candidate_artifacts(sentinel_id)),
              "signed_metrics": signed_ok,
              "resume_without_duplicate_submission": no_duplicate_resume,
              "optimizer_progress": campaign.state()["completed_evaluations"] > 0,
              "tier_b_handoff_cap": 1 <= promoted <= 3,
              "artifact_store_nonempty": store.usage_bytes() > 0}
    report = {"schema_version": 1, "kind": "c35-end-to-end-mock-dry-run",
              "status": "passed" if all(checks.values()) else "failed", "checks": checks,
              "campaign_id": campaign.id, "candidate_count": registry.report()["candidates"],
              "tier_b_promotions": promoted, "mock_only": True}
    report["report_sha256"] = content_hash(report)
    return report


def launch_preflight(*, root: Path, registry: OptimizationRegistry, store: Store,
                     dry_run_report: Mapping[str, object] | None = None) -> dict:
    root = Path(root)
    files = ["frozen-c34.json", "frozen_model.params", "frozen_start512.data",
             "Campaign-source-and-audit.zip", "protocols/execution-c34-v1.json",
             "cg_moment.cpp", "build/cg_joint_rebuilt.so", "build/lammps-install/lib/liblammps.so"]
    file_checks = {name: (root / name).is_file() for name in files}
    protocol_checks = {}
    for name, loader in (("radial-modes", load_mode_spec), ("tier-0", load_tier0_protocol),
                         ("tier-a", load_tier_a_protocol), ("tier-b", load_tier_b_protocol),
                         ("optimizer", load_optimizer_protocol),
                         ("sensitivity", load_sensitivity_protocol)):
        try:
            loader()
            protocol_checks[name] = True
        except Exception:
            protocol_checks[name] = False
    dry_ok = bool(dry_run_report and dry_run_report.get("status") == "passed"
                  and dry_run_report.get("report_sha256") == content_hash(
                      {key: value for key, value in dry_run_report.items() if key != "report_sha256"}))
    baseline = calibrated_baseline(registry)
    profile_integrity = False
    try:
        profile = json.loads((root / "protocols/execution-c34-v1.json").read_text())
        model = profile["model"]
        profile_integrity = all([
            sha256_file(root / model["model_file"]) == model["model_sha256"],
            sha256_file(root / model["parameter_file"]) == model["parameter_sha256"],
            sha256_file(root / model["plugin_source"]) == model["plugin_source_sha256"],
        ])
    except (OSError, KeyError, json.JSONDecodeError):
        profile_integrity = False
    with registry.connect() as db:
        frozen_sensitivity = db.execute("SELECT 1 FROM optimizer_campaigns LIMIT 1").fetchone() is not None
    infrastructure = (all(file_checks.values()) and all(protocol_checks.values()) and profile_integrity
                      and importlib.util.find_spec("lammps") is not None
                      and store.usage_bytes() < store.cap_bytes and dry_ok)
    report = {"schema_version": 1, "kind": "c35-launch-preflight", "files": file_checks,
              "protocols": protocol_checks, "lammps_python": importlib.util.find_spec("lammps") is not None,
              "execution_profile_integrity": profile_integrity,
              "artifact_capacity_available": store.usage_bytes() < store.cap_bytes,
              "mock_dry_run_passed": dry_ok, "c34_tier_a_baseline": baseline is not None,
              "sensitivity_freeze": frozen_sensitivity,
              "ready_for_sensitivity": infrastructure and baseline is not None,
              "ready_for_coefficients": infrastructure and baseline is not None and frozen_sensitivity}
    report["status"] = ("ready-for-coefficients" if report["ready_for_coefficients"] else
                        ("ready-for-sensitivity" if report["ready_for_sensitivity"] else "blocked"))
    report["report_sha256"] = content_hash(report)
    return report
