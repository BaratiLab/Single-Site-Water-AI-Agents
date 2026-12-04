"""Matched c35 sensitivity evaluator and sequential sensitivity-to-optimizer workflow."""
from __future__ import annotations

import copy
import json
import math
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

import numpy as np

from .eos import fit
from .numerical_optimizer import (OptimizerCampaign, PROPERTY_KEYS, freeze_sensitivity,
                                  sensitivity_design)
from .optimization import (OptimizationRegistry, SearchController, canonical_json,
                           content_hash, verify_signed_metric)
from .store import Store
from .tier_a import (LammpsTierARunner, _isolated_energy, _structure, _summarize,
                     load_tier_a_protocol)


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "protocols/c35-sensitivity-v1.json"
GAS_CONSTANT_KJ_MOL_K = 0.008314462618
ACCURACY_GATE_FAILURES = {"central_pressure_abs_error_bar",
                          "pressure_screen_relative_to_c34",
                          "cohesion_relative_error", "rdf_rmse"}


def load_sensitivity_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    if protocol.get("kind") != "c35-sensitivity-protocol" or protocol.get("name") != "c35-sensitivity-v1":
        raise ValueError("unsupported c35 sensitivity protocol")
    expected = len(protocol["states"]) * (protocol["equilibration_ps"] + protocol["production_ps"]) + protocol["nve_ps"]
    if expected != protocol["total_md_ps_per_candidate"] or expected != SearchController.SENSITIVITY_PS:
        raise ValueError("sensitivity protocol and controller reservation disagree")
    if protocol["first_live_handoff"] != "pause" or set(protocol["handoff_modes"]) != {"pause", "continue"}:
        raise ValueError("sensitivity handoff policy is not frozen")
    return protocol


def _tetrahedral_order(frames: list[np.ndarray], boxes: list[np.ndarray]) -> float:
    values = []
    for frame, box in zip(frames, boxes):
        count = len(frame)
        for atom in range(count):
            delta = frame - frame[atom]
            delta -= box * np.rint(delta / box)
            distances = np.linalg.norm(delta, axis=1)
            neighbors = np.argsort(distances)[1:5]
            unit = delta[neighbors] / distances[neighbors, None]
            total = 0.0
            for first in range(4):
                for second in range(first + 1, 4):
                    total += (float(np.dot(unit[first], unit[second])) + 1 / 3) ** 2
            values.append(1 - 3 / 8 * total)
    if not values or not all(math.isfinite(value) for value in values):
        raise ValueError("tetrahedral order requires finite central-state frames")
    return float(np.mean(values))


def matched_tier_a_protocol(protocol: Mapping[str, object] | None = None,
                            base: Mapping[str, object] | None = None) -> dict:
    """Tier A protocol with the sensitivity run settings, at the Tier A screen temperature."""
    p = dict(protocol or load_sensitivity_protocol())
    matched = copy.deepcopy(dict(base or load_tier_a_protocol()))
    matched.update({field: p[field] for field in ("seed", "timestep_fs", "thermostat_damping_fs",
                                                  "equilibration_ps", "production_ps", "nve_ps")})
    return matched


MATCHED_BASELINE = Path("reports/c35-sensitivity-c34-baseline-v1.json")


def sensitivity_baseline(baseline: Mapping[str, object], root: Path) -> Mapping[str, object]:
    """Map the original c34 Tier A calibration to the c34 calibration matched to the sensitivity protocol."""
    if baseline.get("protocol_sha256") != content_hash(load_tier_a_protocol()):
        return baseline
    path = Path(root) / MATCHED_BASELINE
    if not path.is_file():
        raise RuntimeError("matched c34 sensitivity baseline is missing; run scripts/calibrate_c34_sensitivity_baseline.py")
    report = json.loads(path.read_text())
    if report.get("report_sha256") != content_hash({k: v for k, v in report.items() if k != "report_sha256"}):
        raise RuntimeError("matched c34 sensitivity baseline checksum mismatch")
    matched = report["baseline"]
    if matched.get("protocol_sha256") != content_hash(matched_tier_a_protocol()):
        raise RuntimeError("matched c34 sensitivity baseline protocol mismatch")
    return matched


def evaluate_sensitivity(candidate_id: str, model: Mapping[str, object], profile: Mapping[str, object],
                         baseline: Mapping[str, object], *, root: Path,
                         protocol: Mapping[str, object] | None = None, runner=None,
                         design_record: Mapping[str, object] | None = None) -> dict:
    p = dict(protocol or load_sensitivity_protocol())
    base = load_tier_a_protocol()
    execute = runner or LammpsTierARunner(root)
    states, used = [], 0.0
    try:
        matched = matched_tier_a_protocol(p, base)
        baseline = sensitivity_baseline(baseline, root)
        for state in p["states"]:
            state_protocol = {**copy.deepcopy(matched), "temperature_K": state["temperature_K"]}
            central = state["purpose"] == "central-structure-nve"
            result = execute(profile, float(state["density_g_cm3"]), state_protocol, central=central)
            result["purpose"] = state["purpose"]
            states.append(result)
            used += float(result["integrated_ps"])
        tier_a_states = [next(item for item in states if item["purpose"] == purpose)
                         for purpose in ("density-minus", "central-structure-nve", "density-plus")]
        # The c34 baseline is validated against the protocol these states actually ran with.
        tier_a = _summarize(candidate_id, model, tier_a_states, Path(root), matched, baseline, baseline_run=False)
        eos_states = []
        for state, result in zip(p["states"], states):
            eos_states.append({"temperature_K": float(np.mean(result["temperature_samples_K"])),
                               "density_g_cm3": state["density_g_cm3"],
                               "pressure_bar": float(np.mean(result["pressure_samples_bar"]))})
        fitted = fit(eos_states)
        central = next(item for item in states if item["purpose"] == "central-structure-nve")
        structure = _structure(central["frames_A"], central["boxes_A"], Path(root), matched)
        mean_temperature = float(np.mean(central["temperature_samples_K"]))
        mean_potential = float(np.mean(central["potential_samples_kJ_mol"]))
        cohesion = (_isolated_energy(model) - mean_potential / p["sites"]
                    + GAS_CONSTANT_KJ_MOL_K * mean_temperature)
        sensitivity = {"pressure": float(np.mean(central["pressure_samples_bar"])),
                       "compressibility": fitted.kappa_bar_inverse,
                       "expansion": fitted.alpha_K_inverse,
                       "pressure_temperature_slope": fitted.coefficients[2],
                       "cohesion": cohesion, "rdf": structure["rdf_rmse"],
                       "energy": mean_potential / p["sites"],
                       "structural_order": _tetrahedral_order(central["frames_A"], central["boxes_A"])}
        if not all(math.isfinite(value) for value in sensitivity.values()):
            raise ValueError("sensitivity metrics are nonfinite")
        return {"schema_version": 1, "kind": "c35-sensitivity-evidence",
                "candidate_id": candidate_id, "protocol_sha256": content_hash(p),
                "design": dict(design_record or {}), "tier_a": tier_a,
                "sensitivity": sensitivity, "eos_states": eos_states,
                "integrated_ps": used, "status": tier_a["status"]}
    except Exception as exc:
        used += float(getattr(exc, "integrated_ps", 0.0))
        return {"schema_version": 1, "kind": "c35-sensitivity-evidence",
                "candidate_id": candidate_id, "protocol_sha256": content_hash(p),
                "design": dict(design_record or {}), "tier_a": None, "sensitivity": {},
                "integrated_ps": used, "status": "rejected",
                "failure": {"class": "sensitivity-runtime-or-analysis", "message": str(exc)}}


def run_sensitivity(controller: SearchController, evaluation_id: str, model: Mapping[str, object],
                    profile: Mapping[str, object], baseline: Mapping[str, object], *, root: Path,
                    store: Store, design_record: Mapping[str, object], protocol=None, runner=None) -> dict:
    evidence = evaluate_sensitivity(profile["candidate_id"], model, profile, baseline, root=root,
                                    protocol=protocol, runner=runner, design_record=design_record)
    if evidence["tier_a"] is None:
        metrics = {name: math.nan for name in ("central_pressure_abs_error_bar",
                                                "pressure_screen_relative_to_c34", "cohesion_relative_error",
                                                "rdf_rmse", "nve_range_kj_mol_bead",
                                                "minimum_pair_distance_A", "temperature_K")}
        metrics.update({"safety_failure": True, "dangerous_neighbor_build": False})
    else:
        metrics = evidence["tier_a"]["metrics"]
    store.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sensitivity-evidence-", dir=store.root) as temporary:
        path = Path(temporary) / "sensitivity-evidence.json"
        path.write_bytes(canonical_json(evidence) + b"\n")
        artifact = store.add_artifact(path)
    controller.registry.record_evaluation_artifact(evaluation_id, "sensitivity-evidence", artifact)
    signed = controller.record_tier_a(
        evaluation_id, metrics, used_ps=evidence["integrated_ps"], evaluator="c35-sensitivity-v1",
        supplemental={"sensitivity": evidence["sensitivity"], "design": evidence["design"],
                      "protocol_sha256": evidence["protocol_sha256"]})
    return {"evidence": evidence, "artifact": artifact, "signed_metric": signed}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _usable_sensitivity_record(status: str, signed: Mapping[str, object]) -> tuple[bool, list[str]]:
    """Separate candidate eligibility from safe use as derivative evidence."""
    if status not in {"passed", "rejected"}:
        return False, [f"terminal-status:{status}"]
    metrics = signed.get("metrics", {})
    values = metrics.get("values", {})
    failures = metrics.get("failures", [])
    if not isinstance(values, Mapping) or not isinstance(failures, list):
        return False, ["malformed-tier-a-record"]
    reasons = []
    if status == "rejected" and (not failures or any(item not in ACCURACY_GATE_FAILURES for item in failures)):
        reasons.append("non-accuracy-tier-a-rejection")
    if status == "passed" and failures:
        reasons.append("passed-record-has-gate-failures")
    safety_values = (("nve_range_kj_mol_bead", values.get("nve_range_kj_mol_bead"), "max", 0.002),
                     ("minimum_pair_distance_A", values.get("minimum_pair_distance_A"), "min", 1.5),
                     ("temperature_K", values.get("temperature_K"), "range", (100.0, 700.0)))
    for name, value, rule, limit in safety_values:
        if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            reasons.append(f"{name}:missing-or-nonfinite")
        elif rule == "max" and float(value) > limit:
            reasons.append(name)
        elif rule == "min" and float(value) < limit:
            reasons.append(name)
        elif rule == "range" and not limit[0] <= float(value) <= limit[1]:
            reasons.append(name)
    if values.get("safety_failure") is not False:
        reasons.append("safety_failure")
    if values.get("dangerous_neighbor_build") is not False:
        reasons.append("dangerous_neighbor_build")
    sensitivity = metrics.get("supplemental", {}).get("sensitivity", {})
    if (not isinstance(sensitivity, Mapping) or set(sensitivity) != set(PROPERTY_KEYS)
            or not all(isinstance(value, (int, float)) and math.isfinite(float(value))
                       for value in sensitivity.values())):
        reasons.append("incomplete-or-nonfinite-sensitivity-vector")
    return not reasons, reasons


class SensitivityCoefficientWorkflow:
    """One durable workflow connecting sensitivity to a paused or automatic coefficient campaign."""
    def __init__(self, registry: OptimizationRegistry, workflow_id: str):
        self.registry, self.id = registry, workflow_id

    @classmethod
    def create(cls, registry: OptimizationRegistry, controller: SearchController, *,
               configuration_sha256: str, sentinel_candidate_id: str,
               sentinel_reference: Mapping[str, object], handoff: str = "pause"):
        protocol = load_sensitivity_protocol()
        if handoff not in protocol["handoff_modes"]:
            raise ValueError("unknown sensitivity handoff mode")
        design = sensitivity_design(configuration_sha256)
        items = []
        for item in design:
            candidate_id, _ = controller.submit_candidate(item["candidate"], phase="sensitivity", generation=0)
            items.append({**{key: value for key, value in item.items() if key != "candidate"},
                          "candidate": item["candidate"], "candidate_id": candidate_id})
        manifest = {"schema_version": 1, "kind": "c35-sensitivity-manifest",
                    "protocol_sha256": content_hash(protocol), "handoff": handoff,
                    "configuration_sha256": configuration_sha256,
                    "sentinel_candidate_id": sentinel_candidate_id,
                    "sentinel_reference": dict(sentinel_reference), "items": items,
                    "candidate_count": len(items),
                    "aggregate_md_ps": len(items) * protocol["total_md_ps_per_candidate"]}
        manifest["manifest_sha256"] = content_hash(manifest)
        identifier = content_hash({"manifest": manifest["manifest_sha256"], "handoff": handoff})
        now = _now()
        with registry.connect() as db:
            db.execute("INSERT OR IGNORE INTO optimization_workflows VALUES (?,?,?,?,NULL,NULL,?,?)",
                       (identifier, handoff, "sensitivity-running", canonical_json(manifest).decode(), now, now))
            if db.execute("SELECT COUNT(*) FROM optimization_workflow_events WHERE workflow_id=?", (identifier,)).fetchone()[0] == 0:
                db.execute("INSERT INTO optimization_workflow_events(workflow_id,kind,payload_json,created_at) "
                           "VALUES (?,?,?,?)", (identifier, "created",
                                                canonical_json({"manifest_sha256": manifest["manifest_sha256"]}).decode(), now))
        return cls(registry, identifier)

    def _row(self):
        with self.registry.connect() as db:
            row = db.execute("SELECT * FROM optimization_workflows WHERE id=?", (self.id,)).fetchone()
        if row is None:
            raise KeyError(self.id)
        return row

    def manifest(self) -> dict:
        return json.loads(self._row()["manifest_json"])

    def report(self) -> dict:
        row, manifest = self._row(), self.manifest()
        candidate_ids = [item["candidate_id"] for item in manifest["items"]]
        counts = []
        with self.registry.connect() as db:
            for tier in ("0", "A"):
                for status in ("queued", "passed", "rejected", "inconclusive", "failed"):
                    count = db.execute(
                        f"SELECT COUNT(*) FROM evaluations WHERE tier=? AND status=? AND candidate_id IN "
                        f"({','.join('?' for _ in candidate_ids)})",
                        (tier, status, *candidate_ids)).fetchone()[0]
                    if count:
                        counts.append({"tier": tier, "status": status, "count": count})
        return {"workflow_id": self.id, "handoff": row["handoff"], "status": row["status"],
                "manifest_sha256": manifest["manifest_sha256"], "evaluations": counts,
                "freeze": json.loads(row["freeze_json"]) if row["freeze_json"] else None,
                "optimizer_campaign_id": row["optimizer_campaign_id"]}

    def design_for_candidate(self, candidate_id: str) -> dict:
        matches = [item for item in self.manifest()["items"] if item["candidate_id"] == candidate_id]
        if len(matches) != 1:
            raise KeyError(candidate_id)
        item = matches[0]
        return {key: item[key] for key in ("direction", "sign", "delta", "match_id",
                                           "configuration_sha256", "seeds", "seeds_sha256")}

    def advance(self) -> dict:
        row, manifest = self._row(), self.manifest()
        if row["status"] != "sensitivity-running":
            result = {"workflow_id": self.id, "status": row["status"],
                      "optimizer_campaign_id": row["optimizer_campaign_id"]}
            if row["freeze_json"]:
                result["freeze"] = json.loads(row["freeze_json"])
            if row["status"] == "sensitivity-complete-paused":
                result["requires_explicit_continue"] = True
            return result
        measurements, waiting, failures, evidence_records = {}, [], [], []
        with self.registry.connect() as db:
            for item in manifest["items"]:
                tier_0 = db.execute(
                    "SELECT status FROM evaluations WHERE candidate_id=? AND tier='0' AND generation=0",
                    (item["candidate_id"],)).fetchone()
                if tier_0 is None or tier_0["status"] == "queued":
                    waiting.append(item["candidate_id"])
                    continue
                if tier_0["status"] != "passed":
                    failures.append({"candidate_id": item["candidate_id"],
                                     "tier": "0", "status": tier_0["status"]})
                    continue
                evaluation = db.execute(
                    "SELECT status,record_json FROM evaluations WHERE candidate_id=? AND tier='A' AND generation=0",
                    (item["candidate_id"],)).fetchone()
                if evaluation is None or evaluation["status"] == "queued":
                    waiting.append(item["candidate_id"])
                    continue
                if not evaluation["record_json"]:
                    failures.append({"candidate_id": item["candidate_id"],
                                     "tier": "A", "status": "missing-record"})
                    continue
                signed = json.loads(evaluation["record_json"])
                if not verify_signed_metric(signed):
                    failures.append({"candidate_id": item["candidate_id"], "status": "invalid-signature"})
                    continue
                usable, reasons = _usable_sensitivity_record(evaluation["status"], signed)
                if not usable:
                    failures.append({"candidate_id": item["candidate_id"], "tier": "A",
                                     "status": evaluation["status"], "reasons": reasons})
                    continue
                supplemental = signed.get("metrics", {}).get("supplemental", {})
                design = supplemental.get("design", {})
                if any(design.get(key) != item[key] for key in ("direction", "sign", "delta", "match_id", "seeds_sha256")):
                    failures.append({"candidate_id": item["candidate_id"], "status": "design-mismatch"})
                    continue
                measurements.setdefault(item["direction"], {"delta": item["delta"]})[item["sign"]] = {
                    "match_id": item["match_id"], "seeds_sha256": item["seeds_sha256"],
                    "metrics": supplemental.get("sensitivity", {})}
                evidence_records.append({"candidate_id": item["candidate_id"],
                                         "evaluation_status": evaluation["status"],
                                         "gate_failures": signed["metrics"]["failures"]})
        if failures:
            self._set_status("audit-required", "sensitivity-failure", {"failures": failures})
            return {"workflow_id": self.id, "status": "audit-required", "failures": failures}
        if waiting:
            return {"workflow_id": self.id, "status": "sensitivity-running", "waiting": len(waiting)}
        freeze = freeze_sensitivity(measurements)
        freeze["candidate_evidence"] = sorted(evidence_records, key=lambda item: item["candidate_id"])
        freeze.pop("freeze_sha256")
        freeze["freeze_sha256"] = content_hash(freeze)
        accuracy_rejections = sum(item["evaluation_status"] == "rejected" for item in evidence_records)
        status = "sensitivity-complete-paused" if row["handoff"] == "pause" else "sensitivity-complete"
        with self.registry.connect() as db:
            db.execute("UPDATE optimization_workflows SET freeze_json=?,status=?,updated_at=? WHERE id=?",
                       (canonical_json(freeze).decode(), status, _now(), self.id))
            db.execute("INSERT INTO optimization_workflow_events(workflow_id,kind,payload_json,created_at) "
                       "VALUES (?,?,?,?)", (self.id, "sensitivity-frozen",
                                            canonical_json({"freeze_sha256": freeze["freeze_sha256"],
                                                            "active_directions": freeze["active_directions"],
                                                            "accuracy_rejections": accuracy_rejections}).decode(), _now()))
        if row["handoff"] == "continue":
            return self.continue_coefficients()
        return {"workflow_id": self.id, "status": status, "freeze": freeze,
                "accuracy_rejections_used": accuracy_rejections,
                "requires_explicit_continue": True}

    def _set_status(self, status: str, kind: str, payload: Mapping[str, object]) -> None:
        with self.registry.connect() as db:
            db.execute("UPDATE optimization_workflows SET status=?,updated_at=? WHERE id=?",
                       (status, _now(), self.id))
            db.execute("INSERT INTO optimization_workflow_events(workflow_id,kind,payload_json,created_at) "
                       "VALUES (?,?,?,?)", (self.id, kind, canonical_json(payload).decode(), _now()))

    def continue_coefficients(self) -> dict:
        row = self._row()
        if row["status"] not in {"sensitivity-complete-paused", "sensitivity-complete", "coefficients-running"}:
            raise RuntimeError("coefficient search requires a completed sensitivity freeze")
        if row["optimizer_campaign_id"]:
            return {"workflow_id": self.id, "status": "coefficients-running",
                    "optimizer_campaign_id": row["optimizer_campaign_id"], "reused": True}
        freeze, manifest = json.loads(row["freeze_json"]), json.loads(row["manifest_json"])
        campaign = OptimizerCampaign.create(
            self.registry, freeze, sentinel_candidate_id=manifest["sentinel_candidate_id"],
            sentinel_reference=manifest["sentinel_reference"])
        with self.registry.connect() as db:
            db.execute("UPDATE optimization_workflows SET status='coefficients-running',optimizer_campaign_id=?,updated_at=? "
                       "WHERE id=?", (campaign.id, _now(), self.id))
            db.execute("INSERT INTO optimization_workflow_events(workflow_id,kind,payload_json,created_at) "
                       "VALUES (?,?,?,?)", (self.id, "coefficient-campaign-created",
                                            canonical_json({"campaign_id": campaign.id}).decode(), _now()))
        return {"workflow_id": self.id, "status": "coefficients-running",
                "optimizer_campaign_id": campaign.id, "reused": False}
