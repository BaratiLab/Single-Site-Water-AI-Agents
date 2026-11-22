"""Guarded +/-40 Tier-A test of the pressure-orthogonal symbolic shape."""
from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path
from typing import Mapping

import numpy as np

from .bounded_symbolic import (_artifact, _block_estimates, _passed, _read_parent,
                               RecordingRunner, load_bounded_protocol)
from .candidate_execution import candidate_execution_profile
from .candidate_model import materialize_candidate
from .optimization import canonical_candidate, canonical_json, content_hash
from .sensitivity_workflow import evaluate_sensitivity, load_sensitivity_protocol
from .store import Store
from .symbolic_basis_screen import PARAMETER, symbolic_form
from .tier0 import evaluate_tier0


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "protocols/c35-symbolic-orthogonal-tier-a-v1.json"
REPORT_PATH = ROOT / "reports/c35-symbolic-orthogonal-tier-a-checkpoint-v1.json"
MARKDOWN_PATH = ROOT / "reports/c35-symbolic-orthogonal-tier-a-checkpoint-v1.md"
NAMESPACE = "symbolic-orthogonal-v1"
AMPLITUDES = (-40.0, 40.0)


def load_protocol(path: Path = PROTOCOL_PATH, *, root: Path = ROOT) -> dict:
    protocol = json.loads(Path(path).read_text())
    tier_a, handoff = protocol.get("tier_a", {}), protocol.get("handoff", {})
    if (protocol.get("kind") != "c35-symbolic-orthogonal-tier-a-protocol"
            or protocol.get("name") != "c35-symbolic-orthogonal-tier-a-v1"
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("amplitudes_kJ_mol") != [-40.0, 0.0, 40.0]
            or protocol.get("new_md_amplitudes_kJ_mol") != [-40.0, 40.0]
            or tier_a.get("protocol") != "c35-sensitivity-v1"
            or tier_a.get("matched_seed") != 351001
            or tier_a.get("production_budget_ps_per_new_amplitude") != 155.0
            or tier_a.get("new_md_aggregate_budget_ps") != 310.0
            or tier_a.get("extensions_authorized") is not False
            or handoff.get("terminal_status") != "tier-a-complete-paused"
            or handoff.get("requires_explicit_continue") is not True
            or handoff.get("tier_b_authorized") is not False
            or handoff.get("production_authorized") is not False):
        raise ValueError("invalid pressure-orthogonal Tier-A protocol")
    sensitivity = load_sensitivity_protocol(Path(root) / "protocols/c35-sensitivity-v1.json")
    if sensitivity["seed"] != tier_a["matched_seed"] or sensitivity["total_md_ps_per_candidate"] != 155.0:
        raise ValueError("Tier-A protocol no longer matches frozen sensitivity protocol")
    return protocol


def _screen(protocol: Mapping[str, object], root: Path) -> dict:
    specification = protocol["parent_screen"]
    report = json.loads((root / specification["path"]).read_text())
    if (report.get("status") != "passed"
            or report.get("report_sha256") != specification["report_sha256"]
            or report.get("selected_candidate", {}).get("id") != specification["candidate_id_at_unit_amplitude"]
            or content_hash({key: value for key, value in report.items() if key != "report_sha256"}) != report["report_sha256"]):
        raise RuntimeError("locked pressure-orthogonal screen identity changed")
    return report


def orthogonal_candidate(parent: Mapping[str, object], shape: list[float], amplitude: float) -> dict:
    if float(amplitude) not in AMPLITUDES:
        raise ValueError("orthogonal Tier A permits only -40 and +40")
    return canonical_candidate({
        "parent_id": parent["id"],
        "coefficients": {**parent["coefficients"], PARAMETER: float(amplitude)},
        "symbolic_form": symbolic_form(shape),
        "hypothesis": "localized coordination-angular shape changes thermal response without first-order ambient pressure or compressibility shifts",
        "bounds": {**parent["bounds"], PARAMETER: [-40.0, 40.0]},
    }, phase="symbolic")


def _materialize(root: Path, store: Store, parent: Mapping[str, object], parent_profile: Mapping[str, object],
                 shape: list[float], amplitude: float) -> tuple[dict, dict, dict, dict]:
    candidate = orthogonal_candidate(parent, shape, amplitude)
    baseline = json.loads((root / "frozen-c34.json").read_text())
    materialized = materialize_candidate(candidate, baseline)
    with tempfile.TemporaryDirectory(prefix="symbolic-orthogonal-", dir=store.root) as temporary:
        temporary = Path(temporary)
        model_path, parameter_path = temporary / "model.json", temporary / "model.params"
        model_path.write_bytes(materialized["model_bytes"])
        parameter_path.write_bytes(materialized["parameter_bytes"])
        model_artifact, parameter_artifact = _artifact(store, model_path), _artifact(store, parameter_path)
        profile = candidate_execution_profile(materialized["candidate_id"], materialized,
                                              model_artifact, parameter_artifact, parent_profile, root)
        profile_path = temporary / "execution-profile.json"
        profile_path.write_bytes(canonical_json(profile) + b"\n")
        profile_artifact = _artifact(store, profile_path)
    return candidate, materialized, profile, {"model-json": model_artifact,
                                               "parameter-file": parameter_artifact,
                                               "execution-profile": profile_artifact}


def _control(protocol: Mapping[str, object], root: Path) -> dict:
    reuse = protocol["tier_a"]["control_reuse"]
    report = json.loads((root / reuse["path"]).read_text())
    if report.get("checkpoint_sha256") != reuse["checkpoint_sha256"]:
        raise RuntimeError("matched zero-control checkpoint identity changed")
    control = report.get("tier_a", {}).get(reuse["amplitude_label"])
    if (not control or control.get("protocol_sha256") != content_hash(load_sensitivity_protocol())
            or control.get("design", {}).get("matched_seed") != protocol["tier_a"]["matched_seed"]
            or len(control.get("uncertainty_blocks", [])) != protocol["tier_a"]["paired_uncertainty_blocks"]):
        raise RuntimeError("matched zero-control is incompatible")
    return control


def select_sign(evidence: Mapping[str, Mapping[str, object]], protocol: Mapping[str, object]) -> dict:
    if set(evidence) != {"-40.0", "0.0", "40.0"}:
        raise ValueError("sign selection requires matched -40, 0, +40 evidence")
    control = evidence["0.0"]
    target = float(protocol["selection"]["expansion_target_K_inverse"])
    minimum = float(protocol["selection"]["minimum_expansion_improvement_K_inverse"])
    multiplier = float(protocol["tier_a"]["confidence_multiplier"])
    gates = protocol["selection"]["regression_gates"]
    assessments = []
    for label in ("-40.0", "40.0"):
        item = evidence[label]
        differences = np.asarray([new["expansion_K_inverse"] - old["expansion_K_inverse"]
                                  for new, old in zip(item["uncertainty_blocks"], control["uncertainty_blocks"])])
        standard_error = float(np.std(differences, ddof=1) / math.sqrt(len(differences)))
        half_width = multiplier * standard_error
        expansion = float(item["sensitivity"]["expansion"])
        control_expansion = float(control["sensitivity"]["expansion"])
        improvement = abs(control_expansion - target) - abs(expansion - target)
        newly_failed, regressions = [], {}
        for name, specification in gates.items():
            old, new = float(control["sensitivity"][name]), float(item["sensitivity"][name])
            tolerance = (float(specification["absolute_tolerance"]) if "absolute_tolerance" in specification
                         else abs(float(specification["target"])) * float(specification["relative_tolerance"]))
            regressions[name] = max(0.0, abs(new - float(specification["target"]))
                                    - abs(old - float(specification["target"]))) / tolerance
            if not _passed(new, specification):
                newly_failed.append(name)
        tier_a = item.get("tier_a") or {}
        runtime = tier_a.get("diagnostics", {}).get("symbolic_runtime") or {}
        safe = (item.get("status") in {"passed", "rejected"} and item.get("sensitivity")
                and tier_a.get("metrics", {}).get("safety_failure") is False
                and tier_a.get("metrics", {}).get("dangerous_neighbor_build") is False
                and runtime.get("guard_passed") is True
                and float(runtime.get("maximum_coordination", math.inf)) <= 16.0
                and float(runtime.get("minimum_effective_angular_stiffness_kJ_mol", -math.inf)) > 0.0)
        checks = {"numerical_and_safety_gates": bool(safe),
                  "minimum_expansion_improvement": improvement >= minimum,
                  "improvement_exceeds_95_percent_difference_uncertainty": improvement > half_width,
                  "pressure_temperature_slope_direction": (float(item["sensitivity"]["pressure_temperature_slope"])
                                                             > float(control["sensitivity"]["pressure_temperature_slope"])),
                  "no_new_regression_gate_failure": not newly_failed}
        assessments.append({"amplitude_kJ_mol": float(label), "checks": checks,
                            "survives": all(checks.values()), "expansion_improvement_K_inverse": improvement,
                            "paired_difference_standard_error_K_inverse": standard_error,
                            "paired_difference_half_width_95_K_inverse": half_width,
                            "newly_failed_properties": newly_failed, "normalized_regressions": regressions,
                            "maximum_normalized_regression": max(regressions.values())})
    survivors = [item for item in assessments if item["survives"]]
    survivors.sort(key=lambda item: (item["maximum_normalized_regression"], -item["expansion_improvement_K_inverse"]))
    selected = survivors[0] if survivors else None
    decision = {"status": "sign-selected" if selected else "orthogonal-shape-falsified",
                "selected_amplitude_kJ_mol": selected["amplitude_kJ_mol"] if selected else None,
                "sign_assessments": assessments, "requires_explicit_continue": True,
                "next_stage_authorized": False}
    decision["decision_sha256"] = content_hash(decision)
    return decision


def _render(report: Mapping[str, object]) -> str:
    lines = ["# Pressure-orthogonal symbolic Tier A checkpoint", "", "## Outcome", "",
             f"Status: **{report['decision']['status']}**. The campaign is paused; Tier B and production were not started.", "",
             f"Checkpoint SHA-256: `{report['checkpoint_sha256']}`. New integrated MD: `{report['new_integrated_ps']:.1f} ps`.", "",
             "## Method", "", "A complete degree-1 through degree-4 Hermite–Gaussian coordination basis was evaluated on all 27 locked parent endpoints. The selected linear combination was constrained to have zero mean ambient pressure response and zero ambient density-slope response, then maximized for temperature-slope response. The full Tier-0 suite was run at both ±40 extrema before live MD. Tier A used the frozen five-state sensitivity protocol and reused the prior identical matched-seed zero control.", "",
             "## Tier A estimates", "", "| amplitude | pressure (bar) | kappa (bar^-1) | alpha (K^-1) | dP/dT (bar/K) | cohesion (kJ/mol) | RDF RMSE |", "|---:|---:|---:|---:|---:|---:|---:|"]
    for label in ("-40.0", "0.0", "40.0"):
        value = report["tier_a"][label]["sensitivity"]
        lines.append(f"| {float(label):+.0f} | {value['pressure']:.3f} | {value['compressibility']:.8g} | {value['expansion']:.8g} | {value['pressure_temperature_slope']:.3f} | {value['cohesion']:.3f} | {value['rdf']:.4f} |")
    lines += ["", "## Sign assessments", ""]
    for item in report["decision"]["sign_assessments"]:
        failed = [name for name, passed in item["checks"].items() if not passed]
        lines += [f"- `{item['amplitude_kJ_mol']:+.0f}`: improvement `{item['expansion_improvement_K_inverse']:.8g} K^-1`; paired 95% half-width `{item['paired_difference_half_width_95_K_inverse']:.8g} K^-1`; new gate failures `{', '.join(item['newly_failed_properties']) or 'none'}`; failed checks `{', '.join(failed) or 'none'}`."]
    lines += ["", "No continuation is authorized by this checkpoint.", ""]
    return "\n".join(lines)


def run_tier_a(*, root: Path = ROOT) -> dict:
    root = Path(root)
    protocol = load_protocol(root / "protocols/c35-symbolic-orthogonal-tier-a-v1.json", root=root)
    screen = _screen(protocol, root)
    shape = screen["design"]["coefficients_degree_1_to_4"]
    bounded = load_bounded_protocol(root / "protocols/c35-bounded-symbolic-v2.json")
    parent, _, parent_profile, baseline = _read_parent(root, bounded)
    store = Store.for_namespace(root / ".waterpot", NAMESPACE)
    store.root.mkdir(parents=True, exist_ok=True)
    candidates, tier0, evidence = {}, {}, {"0.0": _control(protocol, root)}
    for amplitude in AMPLITUDES:
        candidate, materialized, profile, artifacts = _materialize(root, store, parent, parent_profile, shape, amplitude)
        label = str(amplitude)
        candidates[label] = {"id": materialized["candidate_id"], "candidate": candidate,
                             "model": materialized["model"], "profile": profile, "artifacts": artifacts}
        tier0[label] = evaluate_tier0(materialized["candidate_id"], candidate, materialized["model"],
                                     profile, artifacts, root=root)
    if any(item["status"] != "passed" for item in tier0.values()):
        raise RuntimeError("pressure-orthogonal extrema failed Tier 0")
    from .tier_a import LammpsTierARunner
    for amplitude in AMPLITUDES:
        label = str(amplitude)
        value = candidates[label]
        recorder = RecordingRunner(LammpsTierARunner(root))
        result = evaluate_sensitivity(value["id"], value["model"], value["profile"], baseline,
                                      root=root, protocol=load_sensitivity_protocol(), runner=recorder,
                                      design_record={"amplitude_kJ_mol": amplitude,
                                                     "matched_seed": protocol["tier_a"]["matched_seed"],
                                                     "screen_report_sha256": screen["report_sha256"]})
        if result["integrated_ps"] > protocol["tier_a"]["production_budget_ps_per_new_amplitude"]:
            raise RuntimeError("new amplitude exceeded Tier-A budget")
        if result.get("tier_a") is not None:
            result["uncertainty_blocks"] = _block_estimates(recorder.states,
                                                            protocol["tier_a"]["paired_uncertainty_blocks"])
        evidence[label] = result
    new_ps = sum(evidence[str(amplitude)]["integrated_ps"] for amplitude in AMPLITUDES)
    if new_ps > protocol["tier_a"]["new_md_aggregate_budget_ps"]:
        raise RuntimeError("orthogonal Tier A exceeded aggregate budget")
    decision = select_sign(evidence, protocol)
    report = {"schema_version": 1, "kind": "c35-symbolic-orthogonal-tier-a-checkpoint",
              "status": "tier-a-complete-paused", "campaign_namespace": NAMESPACE,
              "protocol_sha256": content_hash(protocol), "screen_report_sha256": screen["report_sha256"],
              "shape_coefficients_degree_1_to_4": shape,
              "candidate_ids": {label: value["id"] for label, value in candidates.items()},
              "tier0": tier0, "tier_a": evidence, "decision": decision,
              "new_integrated_ps": new_ps, "reused_control_integrated_ps": evidence["0.0"]["integrated_ps"],
              "requires_explicit_continue": True, "tier_b_started": False, "production_started": False}
    report["checkpoint_sha256"] = content_hash(report)
    REPORT_PATH.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    MARKDOWN_PATH.write_text(_render(report))
    return report
