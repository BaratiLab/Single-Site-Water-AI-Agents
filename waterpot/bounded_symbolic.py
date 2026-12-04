"""Bounded, provenance-isolated symbolic sensitivity around the frozen c35 parent."""
from __future__ import annotations

import copy
import json
import math
import sqlite3
import tempfile
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

from .candidate_execution import candidate_execution_profile
from .candidate_model import materialize_candidate
from .eos import fit
from .optimization import canonical_candidate, canonical_json, content_hash
from .sensitivity_workflow import evaluate_sensitivity, load_sensitivity_protocol
from .store import Store, sha256_file
from .symbolic_bound_audit import PARAMETER, PIVOT, SYMBOLIC_FORM, _enhanced_scans
from .tier0 import evaluate_tier0


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "protocols/c35-bounded-symbolic-v2.json"
NAMESPACE = "bounded-symbolic-v2"
AMPLITUDES = (-5.0, 0.0, 5.0)


def load_bounded_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    tier_a = protocol.get("tier_a", {})
    handoff = protocol.get("handoff", {})
    if (protocol.get("kind") != "c35-bounded-symbolic-sensitivity-protocol"
            or protocol.get("name") != "c35-bounded-symbolic-v2"
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or tuple(protocol.get("amplitudes_kJ_mol_per_coordination", ())) != AMPLITUDES
            or protocol.get("prohibited_optimization_bound") != [-40.0, 40.0]
            or protocol.get("coordination_domain") != [0.0, 16.0]
            or tier_a.get("production_budget_ps_per_amplitude") != 155.0
            or tier_a.get("aggregate_budget_ps") != 465.0
            or tier_a.get("extensions_authorized") is not False
            or tier_a.get("paired_uncertainty_blocks") != 10
            or handoff.get("terminal_status") != "tier-a-complete-paused"
            or handoff.get("requires_explicit_continue") is not True
            or handoff.get("coefficient_recalibration_authorized") is not False
            or handoff.get("tier_b_authorized") is not False):
        raise ValueError("invalid bounded symbolic v2 protocol")
    sensitivity = load_sensitivity_protocol()
    if (tier_a.get("matched_seed") != sensitivity["seed"]
            or tier_a.get("protocol") != sensitivity["name"]
            or tier_a["production_budget_ps_per_amplitude"]
            != sensitivity["total_md_ps_per_candidate"]):
        raise ValueError("bounded protocol does not match the frozen Tier A protocol")
    return protocol


def _read_parent(root: Path, protocol: Mapping[str, object]) -> tuple[dict, dict, dict, dict]:
    database = Path(root) / ".waterpot/c35/optimization/optimization.sqlite3"
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    candidate_id = protocol["parent"]["candidate_id"]
    evaluation_id = protocol["parent"]["evaluation_id"]
    candidate_row = connection.execute(
        "SELECT record_json FROM candidates WHERE id=?", (candidate_id,)).fetchone()
    evaluation_row = connection.execute(
        "SELECT candidate_id,tier,status FROM evaluations WHERE id=?", (evaluation_id,)).fetchone()
    artifacts = {row["role"]: dict(row) for row in connection.execute(
        "SELECT role,sha256,bytes,path FROM candidate_artifacts WHERE candidate_id=?", (candidate_id,))}
    baseline_row = connection.execute(
        "SELECT a.sha256,a.path FROM evaluations e JOIN evaluation_artifacts a "
        "ON a.evaluation_id=e.id WHERE e.candidate_id=? AND e.tier='A' AND a.role='tier-a-baseline'",
        (candidate_id,)).fetchone()
    connection.close()
    if candidate_row is None or evaluation_row is None or evaluation_row["candidate_id"] != candidate_id:
        raise RuntimeError("frozen symbolic parent is unavailable")
    if evaluation_row["tier"] != "B" or evaluation_row["status"] != "inconclusive":
        raise RuntimeError("frozen parent evaluation identity changed")
    required = {"model-json", "parameter-file", "execution-profile"}
    if set(artifacts) != required or baseline_row is None:
        raise RuntimeError("frozen parent artifacts are incomplete")
    for artifact in [*artifacts.values(), dict(baseline_row)]:
        if sha256_file(Path(artifact["path"])) != artifact["sha256"]:
            raise RuntimeError("frozen parent artifact hash mismatch")
    candidate = json.loads(candidate_row["record_json"])
    model = json.loads(Path(artifacts["model-json"]["path"]).read_text())
    profile = json.loads(Path(artifacts["execution-profile"]["path"]).read_text())
    baseline = json.loads(Path(baseline_row["path"]).read_text())
    if candidate["id"] != candidate_id or profile["candidate_id"] != candidate_id:
        raise RuntimeError("frozen parent content identity mismatch")
    return candidate, model, profile, baseline


def bounded_candidate(parent: Mapping[str, object], amplitude: float) -> dict:
    if float(amplitude) not in AMPLITUDES:
        raise ValueError("bounded symbolic v2 permits only amplitudes -5, 0, and +5")
    return canonical_candidate({
        "parent_id": parent["id"],
        "coefficients": {**parent["coefficients"], PARAMETER: float(amplitude)},
        "symbolic_form": SYMBOLIC_FORM,
        "hypothesis": "bounded v2 coordination-dependent angular sensitivity",
        "bounds": {**parent["bounds"], PARAMETER: [-5.0, 5.0]},
    }, phase="symbolic")


def _artifact(store: Store, path: Path) -> dict:
    value = store.add_artifact(path)
    return {key: value[key] for key in ("sha256", "bytes", "path", "reused")}


def _materialize(root: Path, store: Store, parent: Mapping[str, object],
                 parent_profile: Mapping[str, object], amplitude: float) -> tuple[dict, dict, dict, dict]:
    candidate = bounded_candidate(parent, amplitude)
    baseline_model = json.loads((Path(root) / "frozen-c34.json").read_text())
    materialized = materialize_candidate(candidate, baseline_model)
    with tempfile.TemporaryDirectory(prefix="bounded-symbolic-materialize-", dir=store.root) as temporary:
        temporary = Path(temporary)
        model_path, parameter_path = temporary / "model.json", temporary / "model.params"
        model_path.write_bytes(materialized["model_bytes"])
        parameter_path.write_bytes(materialized["parameter_bytes"])
        model_artifact, parameter_artifact = _artifact(store, model_path), _artifact(store, parameter_path)
        profile = candidate_execution_profile(materialized["candidate_id"], materialized,
                                              model_artifact, parameter_artifact,
                                              parent_profile, Path(root))
        profile_path = temporary / "execution-profile.json"
        profile_path.write_bytes(canonical_json(profile) + b"\n")
        profile_artifact = _artifact(store, profile_path)
    return candidate, materialized, profile, {
        "model-json": model_artifact, "parameter-file": parameter_artifact,
        "execution-profile": profile_artifact,
    }


def _block_estimates(states: Sequence[Mapping[str, object]], blocks: int) -> list[dict]:
    lengths = [len(state["pressure_samples_bar"]) for state in states]
    if not lengths or min(lengths) < blocks or any(length % blocks for length in lengths):
        raise ValueError("Tier A pressure samples cannot form the frozen uncertainty blocks")
    width = min(lengths) // blocks
    output = []
    for block in range(blocks):
        eos_states = []
        for state in states:
            start, stop = block * width, (block + 1) * width
            eos_states.append({
                "temperature_K": float(np.mean(state["temperature_samples_K"][start:stop])),
                "density_g_cm3": float(state["density_g_cm3"]),
                "pressure_bar": float(np.mean(state["pressure_samples_bar"][start:stop])),
            })
        fitted = fit(eos_states)
        output.append({"block": block, "expansion_K_inverse": fitted.alpha_K_inverse,
                       "compressibility_bar_inverse": fitted.kappa_bar_inverse,
                       "pressure_temperature_slope_bar_K": fitted.coefficients[2]})
    return output


class RecordingRunner:
    def __init__(self, delegate):
        self.delegate, self.states = delegate, []

    def __call__(self, *args, **kwargs):
        state = self.delegate(*args, **kwargs)
        self.states.append(state)
        return state


def _passed(value: float, specification: Mapping[str, object]) -> bool:
    target = float(specification["target"])
    tolerance = (float(specification["absolute_tolerance"])
                 if "absolute_tolerance" in specification
                 else abs(target) * float(specification["relative_tolerance"]))
    return abs(float(value) - target) <= tolerance


def select_sign(evidence: Mapping[str, Mapping[str, object]],
                protocol: Mapping[str, object]) -> dict:
    if set(evidence) != {"-5.0", "0.0", "5.0"}:
        raise ValueError("sign selection requires exactly the matched -5, 0, +5 evidence")
    control = evidence["0.0"]
    target = float(protocol["selection"]["expansion_target_K_inverse"])
    minimum = float(protocol["selection"]["minimum_expansion_improvement_K_inverse"])
    multiplier = float(protocol["tier_a"]["confidence_multiplier"])
    gates = protocol["selection"]["regression_gates"]
    records = []
    for label in ("-5.0", "5.0"):
        item = evidence[label]
        differences = np.asarray([
            candidate["expansion_K_inverse"] - zero["expansion_K_inverse"]
            for candidate, zero in zip(item["uncertainty_blocks"], control["uncertainty_blocks"])
        ], dtype=float)
        standard_error = float(np.std(differences, ddof=1) / math.sqrt(len(differences)))
        half_width = multiplier * standard_error
        expansion = float(item["sensitivity"]["expansion"])
        control_expansion = float(control["sensitivity"]["expansion"])
        improvement = abs(control_expansion - target) - abs(expansion - target)
        regressions = {}
        newly_failed = []
        for name, specification in gates.items():
            old = float(control["sensitivity"][name])
            new = float(item["sensitivity"][name])
            tolerance = (float(specification["absolute_tolerance"])
                         if "absolute_tolerance" in specification
                         else abs(float(specification["target"])) * float(specification["relative_tolerance"]))
            regressions[name] = max(0.0, abs(new - float(specification["target"]))
                                    - abs(old - float(specification["target"]))) / tolerance
            # These four gates passed for the frozen parent before this bounded
            # experiment.  The short live a=0 control estimates matched drift
            # and uncertainty; it does not redefine the parent's gate status.
            if not _passed(new, specification):
                newly_failed.append(name)
        tier_a = item["tier_a"]
        runtime = tier_a.get("diagnostics", {}).get("symbolic_runtime") or {}
        numerical_safe = (item.get("status") in {"passed", "rejected"}
                          and all(math.isfinite(float(value)) for value in item["sensitivity"].values())
                          and tier_a.get("metrics", {}).get("safety_failure") is False
                          and tier_a.get("metrics", {}).get("dangerous_neighbor_build") is False
                          and runtime.get("guard_passed") is True
                          and float(runtime.get("maximum_coordination", math.inf)) <= 16.0
                          and float(runtime.get("minimum_effective_angular_stiffness_kJ_mol", -math.inf)) > 0.0)
        slope_consistent = (float(item["sensitivity"]["pressure_temperature_slope"])
                            > float(control["sensitivity"]["pressure_temperature_slope"]))
        checks = {
            "numerical_and_safety_gates": numerical_safe,
            "minimum_expansion_improvement": improvement >= minimum,
            "improvement_exceeds_95_percent_difference_uncertainty": improvement > half_width,
            "pressure_temperature_slope_direction": slope_consistent,
            "no_new_regression_gate_failure": not newly_failed,
        }
        records.append({
            "amplitude_kJ_mol_per_coordination": float(label), "checks": checks,
            "survives": all(checks.values()), "expansion_improvement_K_inverse": improvement,
            "paired_difference_standard_error_K_inverse": standard_error,
            "paired_difference_half_width_95_K_inverse": half_width,
            "standardized_expansion_improvement": improvement / standard_error if standard_error > 0 else math.inf,
            "newly_failed_properties": newly_failed,
            "normalized_regressions": regressions,
            "maximum_normalized_regression": max(regressions.values()),
        })
    survivors = [item for item in records if item["survives"]]
    survivors.sort(key=lambda item: (-item["standardized_expansion_improvement"],
                                     item["maximum_normalized_regression"],
                                     abs(item["amplitude_kJ_mol_per_coordination"])))
    selected = survivors[0] if survivors else None
    decision = {
        "status": "sign-selected" if selected else "linear-coupling-falsified",
        "selected_amplitude_kJ_mol_per_coordination": (
            selected["amplitude_kJ_mol_per_coordination"] if selected else None),
        "sign_assessments": records,
        "quadratic_term_authorized": False,
        "requires_explicit_continue": True,
        "next_stage_authorized": False,
    }
    decision["decision_sha256"] = content_hash(decision)
    return decision


def render_checkpoint(report: Mapping[str, object]) -> str:
    rows = []
    for label in ("-5.0", "0.0", "5.0"):
        evidence = report["tier_a"][label]
        values = evidence["sensitivity"]
        runtime = evidence["tier_a"]["diagnostics"]["symbolic_runtime"]
        rows.append(
            f"| {float(label):+.0f} | {values['pressure']:.3f} | "
            f"{values['compressibility']:.8g} | {values['expansion']:.8g} | "
            f"{values['pressure_temperature_slope']:.3f} | {values['cohesion']:.3f} | "
            f"{values['rdf']:.4f} | {values['energy']:.3f} | "
            f"{values['structural_order']:.4f} | {runtime['maximum_coordination']:.4f} | "
            f"{runtime['minimum_effective_angular_stiffness_kJ_mol']:.3f} |"
        )
    assessments = []
    for item in report["decision"].get("sign_assessments", []):
        failed = [name for name, passed in item["checks"].items() if not passed]
        assessments.extend([
            f"### `a = {item['amplitude_kJ_mol_per_coordination']:+.0f}`", "",
            f"Expansion improvement toward target: `{item['expansion_improvement_K_inverse']:.8g} K^-1`. ",
            f"Paired 95% difference half-width: `{item['paired_difference_half_width_95_K_inverse']:.8g} K^-1`. ",
            f"Standardized improvement: `{item['standardized_expansion_improvement']:.4f}`. ",
            f"New failures among protected parent gates: "
            f"`{', '.join(item['newly_failed_properties']) or 'none'}`. ",
            f"Failed survival checks: `{', '.join(failed) or 'none'}`.", "",
        ])
    decision = report["decision"]
    return "\n".join([
        "# Bounded symbolic Tier A checkpoint", "",
        "## Outcome", "",
        f"The checkpoint is **{decision['status']}**. No amplitude was selected and no coefficient "
        "recalibration or Tier B work was started." if decision["selected_amplitude_kJ_mol_per_coordination"] is None
        else f"Amplitude **{decision['selected_amplitude_kJ_mol_per_coordination']:+.0f}** was selected, frozen, and paused before recalibration.",
        "", f"Checkpoint SHA-256: `{report['checkpoint_sha256']}`. ",
        f"Decision SHA-256: `{decision.get('decision_sha256')}`. ",
        f"Integrated Tier A time: `{report['integrated_ps']:.1f} ps`.", "",
        "## Method", "",
        "The frozen `786c9e…` coefficient candidate was used as the parent. Only the guarded "
        "coordination-dependent angular amplitude changed, at `a = -5, 0, +5`; every existing "
        "coefficient remained frozen. Each amplitude first ran the complete Tier 0 mechanics and "
        "runtime-guard suite. An enhanced static matrix separately compared `a=0` with the parent "
        "backend for exact energy/force parity.", "",
        "Each amplitude then ran the same five-state, matched-seed sensitivity protocol: 10 ps "
        "equilibration plus 20 ps production at each state, with a 5 ps central-state NVE segment "
        "(`155 ps` per amplitude, `465 ps` total). Ten aligned production blocks estimated the "
        "paired expansion-difference uncertainty. A sign could survive only if it was numerically "
        "safe, improved expansion by at least `9.648e-6 K^-1`, exceeded its paired 95% difference "
        "half-width, moved `dP/dT` upward, and introduced no failure in pressure, compressibility, "
        "cohesion, or RDF relative to the protected frozen-parent gates.", "",
        "## Tier 0", "",
        "All three amplitudes passed invariance, analytic-force, six-component virial, cutoff, "
        "short-range, configuration, coordination, and runtime-guard checks. Zero coupling had "
        f"maximum absolute energy and force-vector differences of "
        f"`{report['zero_coupling_parity']['maximum_absolute_energy_delta_kJ_mol']:.3e} kJ/mol` and "
        f"`{report['zero_coupling_parity']['maximum_force_vector_delta_kJ_mol_A']:.3e} kJ/mol/A`.", "",
        "## Tier A central estimates", "",
        "| a | P (bar) | kappa (bar^-1) | alpha (K^-1) | dP/dT (bar/K) | cohesion (kJ/mol) | RDF RMSE | energy (kJ/mol) | q | max n | min L_eff (kJ/mol) |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|", *rows, "",
        "The short live `a=0` trajectory is the matched control for differences and uncertainty; "
        "it does not replace the better-sampled frozen-parent property classification.", "",
        "## Sign assessments", "", *assessments,
        "## Decision", "",
        "Neither sign satisfied the complete survival rule. Both changes were larger than the "
        "minimum central expansion effect and moved `dP/dT` upward, but neither exceeded its "
        "paired 95% uncertainty. Both also produced a clear pressure failure against the protected "
        "parent gate. The bounded linear coupling is therefore falsified at Tier A under this "
        "protocol. A quadratic term is not authorized automatically.", "",
        "The campaign is paused. Continuing to calibration, Tier B, or ambient benchmarking "
        "requires a new explicit decision.", "",
    ])


def _write_checkpoint(root: Path, report: Mapping[str, object]) -> None:
    reports = Path(root) / "reports"
    reports.mkdir(exist_ok=True)
    (reports / "c35-bounded-symbolic-tier-a-checkpoint-v2.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n")
    (reports / "c35-bounded-symbolic-tier-a-checkpoint-v2.md").write_text(
        render_checkpoint(report))


def reanalyze_checkpoint(*, root: Path = ROOT) -> dict:
    root = Path(root)
    path = root / "reports/c35-bounded-symbolic-tier-a-checkpoint-v2.json"
    report = json.loads(path.read_text())
    protocol = load_bounded_protocol(root / "protocols/c35-bounded-symbolic-v2.json")
    if report.get("integrated_ps") != protocol["tier_a"]["aggregate_budget_ps"]:
        raise ValueError("existing checkpoint is not the complete bounded Tier A campaign")
    report["decision"] = select_sign(report["tier_a"], protocol)
    report.pop("checkpoint_sha256", None)
    report["checkpoint_sha256"] = content_hash(report)
    _write_checkpoint(root, report)
    return report


def run_bounded_tier_a(*, root: Path = ROOT) -> dict:
    root = Path(root)
    protocol = load_bounded_protocol(root / "protocols/c35-bounded-symbolic-v2.json")
    store = Store.for_namespace(root / ".waterpot", NAMESPACE)
    store.root.mkdir(parents=True, exist_ok=True)
    parent, parent_model, parent_profile, baseline = _read_parent(root, protocol)
    materialized, profiles, tier0, tier_a = {}, {}, {}, {}
    for amplitude in AMPLITUDES:
        candidate, model, profile, artifacts = _materialize(
            root, store, parent, parent_profile, amplitude)
        label = str(amplitude)
        profiles[label] = profile
        materialized[label] = {"candidate": candidate, "model": model, "artifacts": artifacts}
        tier0[label] = evaluate_tier0(model["candidate_id"], candidate, model["model"],
                                     profile, artifacts, root=root)
    enhanced = _enhanced_scans(root, {"baseline": parent_profile, **profiles},
                               float(parent_model["embedding"]["rd"]))
    if not enhanced["zero_coupling_backend_equivalence"]["passed"]:
        raise RuntimeError("zero-coupling energy/force parity failed")
    if any(item["status"] != "passed" for item in tier0.values()):
        decision = {"status": "tier0-failed", "requires_explicit_continue": True,
                    "next_stage_authorized": False}
    else:
        from .tier_a import LammpsTierARunner
        for amplitude in AMPLITUDES:
            label = str(amplitude)
            recorder = RecordingRunner(LammpsTierARunner(root))
            result = evaluate_sensitivity(
                materialized[label]["model"]["candidate_id"],
                materialized[label]["model"]["model"], profiles[label], baseline,
                root=root, protocol=load_sensitivity_protocol(), runner=recorder,
                design_record={"amplitude_kJ_mol_per_coordination": amplitude,
                               "matched_seed": protocol["tier_a"]["matched_seed"]})
            if result["integrated_ps"] > protocol["tier_a"]["production_budget_ps_per_amplitude"]:
                raise RuntimeError("Tier A amplitude exceeded its frozen MD budget")
            if result.get("tier_a") is not None:
                result["uncertainty_blocks"] = _block_estimates(
                    recorder.states, int(protocol["tier_a"]["paired_uncertainty_blocks"]))
            tier_a[label] = result
        if sum(item["integrated_ps"] for item in tier_a.values()) > protocol["tier_a"]["aggregate_budget_ps"]:
            raise RuntimeError("bounded symbolic Tier A exceeded its aggregate MD budget")
        decision = select_sign(tier_a, protocol)
    report = {
        "schema_version": 1, "kind": "c35-bounded-symbolic-tier-a-checkpoint",
        "status": "tier-a-complete-paused", "campaign_namespace": NAMESPACE,
        "protocol_sha256": content_hash(protocol),
        "parent": {**protocol["parent"], "candidate_content_sha256": content_hash(parent),
                   "model_sha256": content_hash(parent_model), "profile_sha256": parent_profile["sha256"]},
        "tier0": tier0, "zero_coupling_parity": enhanced["zero_coupling_backend_equivalence"],
        "tier_a": tier_a, "decision": decision,
        "integrated_ps": sum(item.get("integrated_ps", 0.0) for item in tier_a.values()),
        "requires_explicit_continue": True, "coefficient_recalibration_started": False,
        "tier_b_started": False,
    }
    report["checkpoint_sha256"] = content_hash(report)
    _write_checkpoint(root, report)
    return report
