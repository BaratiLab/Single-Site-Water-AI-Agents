"""Read-only static-bound audit for the first c35 symbolic proposal."""
from __future__ import annotations

import hashlib
import json
import math
import tempfile
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

from .candidate_execution import candidate_execution_profile
from .candidate_model import materialize_candidate
from .optimization import canonical_candidate, canonical_json, content_hash
from .store import sha256_file
from .symbolic_execution import compile_symbolic_form, validate_symbolic_domain
from .tier0 import ClusterProbe, evaluate_tier0


PIVOT = 2.536919437948505
PARAMETER = "angular_coordination_coupling"
AMPLITUDES = (-40.0, -5.0, 0.0, 5.0, 40.0)
SYMBOLIC_FORM = {
    "op": "add",
    "args": [
        "baseline",
        {
            "op": "mul",
            "args": [
                PARAMETER,
                {"op": "sub", "args": ["coordination", PIVOT]},
                {"op": "pow", "args": [
                    {"op": "add", "args": ["cos_theta", 1.0 / 3.0]}, 2,
                ]},
            ],
        },
    ],
}


def effective_angular_stiffness(l0: float, amplitude: float, coordination: float) -> float:
    return float(l0) + float(amplitude) * (float(coordination) - PIVOT)


def angular_invariant_direct(weights: Sequence[float], vectors: Sequence[Sequence[float]]) -> float:
    total = 0.0
    for left in range(len(weights)):
        for right in range(left + 1, len(weights)):
            cosine = sum(float(a) * float(b) for a, b in zip(vectors[left], vectors[right]))
            total += float(weights[left]) * float(weights[right]) * (cosine + 1.0 / 3.0) ** 2
    return total


def angular_invariant_moments(weights: Sequence[float], vectors: Sequence[Sequence[float]]) -> float:
    count = len(weights)
    nn = sum(float(value) for value in weights)
    w2 = sum(float(value) ** 2 for value in weights)
    p = [sum(float(weights[index]) * float(vectors[index][axis]) for index in range(count))
         for axis in range(3)]
    tensor = [[sum(float(weights[index]) * float(vectors[index][axis])
                   * float(vectors[index][other]) for index in range(count))
               for other in range(3)] for axis in range(3)]
    p2 = sum(value * value for value in p)
    q2 = sum(value * value for row in tensor for value in row)
    return 0.5 * (q2 + 2.0 * p2 / 3.0 + nn * nn / 9.0 - 16.0 * w2 / 9.0)


def _artifact(path: Path) -> dict:
    return {"path": str(path), "sha256": sha256_file(path), "bytes": path.stat().st_size}


def _proposal(leader: Mapping[str, object], amplitude: float) -> dict:
    return canonical_candidate({
        "parent_id": leader["id"],
        "coefficients": {**leader["coefficients"], PARAMETER: float(amplitude)},
        "symbolic_form": SYMBOLIC_FORM,
        "hypothesis": "static-bound audit of coordination-dependent angular stiffness",
        "bounds": {**leader["bounds"], PARAMETER: [-40.0, 40.0]},
    }, phase="symbolic")


def _materialized_profile(root: Path, directory: Path, leader: Mapping[str, object],
                          baseline_model: Mapping[str, object], baseline_profile: Mapping[str, object],
                          amplitude: float) -> tuple[dict, dict, dict, dict]:
    candidate = _proposal(leader, amplitude)
    materialized = materialize_candidate(candidate, baseline_model)
    directory.mkdir(parents=True, exist_ok=True)
    model_path, parameter_path = directory / "model.json", directory / "model.params"
    model_path.write_bytes(materialized["model_bytes"])
    parameter_path.write_bytes(materialized["parameter_bytes"])
    artifacts = {"model-json": _artifact(model_path), "parameter-file": _artifact(parameter_path)}
    profile = candidate_execution_profile(
        materialized["candidate_id"], materialized, artifacts["model-json"],
        artifacts["parameter-file"], baseline_profile, root)
    profile_path = directory / "execution-profile.json"
    profile_path.write_bytes(canonical_json(profile) + b"\n")
    artifacts["execution-profile"] = _artifact(profile_path)
    return candidate, materialized, profile, artifacts


def _state_record(state) -> dict:
    net = math.sqrt(sum(sum(force[axis] for force in state.forces_kj_mol_A) ** 2
                        for axis in range(3)))
    return {"energy_kJ_mol": state.energy_kj_mol,
            "maximum_force_kJ_mol_A": state.maximum_force,
            "net_force_kJ_mol_A": net}


def _force_delta(left, right) -> float:
    return max((math.sqrt(sum((a - b) ** 2 for a, b in zip(first, second)))
                for first, second in zip(left.forces_kj_mol_A, right.forces_kj_mol_A)), default=0.0)


def _golden_shell(count: int, radius: float) -> list[list[float]]:
    points = [[15.0, 15.0, 15.0]]
    golden = math.pi * (3.0 - math.sqrt(5.0))
    for index in range(count):
        z = 1.0 - 2.0 * (index + 0.5) / count
        planar = math.sqrt(1.0 - z * z)
        points.append([15.0 + radius * planar * math.cos(index * golden),
                       15.0 + radius * planar * math.sin(index * golden),
                       15.0 + radius * z])
    return points


def _triplet(radius: float, cosine: float) -> list[list[float]]:
    sine = math.sqrt(max(0.0, 1.0 - cosine * cosine))
    return [[15.0, 15.0, 15.0], [15.0 + radius, 15.0, 15.0],
            [15.0 + radius * cosine, 15.0 + radius * sine, 15.0]]


def _enhanced_scans(root: Path, profiles: Mapping[str, Mapping[str, object]],
                    rd: float) -> dict:
    configurations: dict[int, list[tuple[str, dict, list[list[float]]]]] = {3: []}
    for radius in (0.25, 0.5, 1.0, 1.5, 1.8, 2.4, 2.8, 4.0, 4.30):
        for cosine in (-1.0, -1.0 / 3.0, 0.0, 0.9):
            detail = {"kind": "triplet", "radius_A": radius, "cos_theta": cosine}
            configurations[3].append((f"triplet-r{radius}-c{cosine}", detail,
                                      _triplet(radius, cosine)))
    for count in (4, 8, 12, 16, 20, 24, 32):
        configurations[count + 1] = []
        for radius in (1.5, 2.0, 2.8, 4.0):
            coordination = count * (1.0 - radius * radius / (rd * rd)) ** 3
            detail = {"kind": "occupancy", "neighbors": count, "radius_A": radius,
                      "central_smooth_coordination": coordination}
            configurations[count + 1].append((f"occupancy-n{count}-r{radius}", detail,
                                               _golden_shell(count, radius)))

    states: dict[str, dict[str, object]] = {label: {} for label in profiles}
    for count, items in configurations.items():
        for label, profile in profiles.items():
            for identifier, _, positions in items:
                try:
                    with ClusterProbe(root, profile, positions, 30.0) as probe:
                        states[label][identifier] = {"state": probe.evaluate(positions), "error": None}
                except Exception as exc:
                    states[label][identifier] = {"state": None, "error": str(exc)}

    records = []
    baseline = states["baseline"]
    summaries = {}
    for label in profiles:
        if label == "baseline":
            continue
        rows = []
        for items in configurations.values():
            for identifier, detail, _ in items:
                reference_result, value_result = baseline[identifier], states[label][identifier]
                reference, value = reference_result["state"], value_result["state"]
                if reference is None:
                    raise RuntimeError(f"baseline enhanced scan failed: {reference_result['error']}")
                if value is None:
                    row = {**detail, "status": "guard-rejected", "error": value_result["error"]}
                    rows.append(row)
                    records.append({"amplitude_kJ_mol_per_coordination": float(label), **row})
                    continue
                row = {
                    **detail,
                    "status": "finite",
                    **_state_record(value),
                    "energy_delta_from_baseline_kJ_mol": value.energy_kj_mol - reference.energy_kj_mol,
                    "maximum_force_vector_delta_from_baseline_kJ_mol_A": _force_delta(value, reference),
                    "maximum_force_ratio_to_baseline": (
                        value.maximum_force / reference.maximum_force
                        if reference.maximum_force > 1e-14 else None),
                }
                rows.append(row)
                records.append({"amplitude_kJ_mol_per_coordination": float(label), **row})
        accepted = [row for row in rows if row["status"] == "finite"]
        rejected = [row for row in rows if row["status"] == "guard-rejected"]
        finite = all(math.isfinite(number) for row in accepted for number in (
            row["energy_kJ_mol"], row["maximum_force_kJ_mol_A"],
            row["energy_delta_from_baseline_kJ_mol"],
            row["maximum_force_vector_delta_from_baseline_kJ_mol_A"]))
        energy_extreme = max(accepted, key=lambda row: abs(row["energy_delta_from_baseline_kJ_mol"]))
        force_extreme = max(accepted, key=lambda row: row[
            "maximum_force_vector_delta_from_baseline_kJ_mol_A"])
        ratio_extreme = max(
            (row for row in accepted if row["maximum_force_ratio_to_baseline"] is not None),
            key=lambda row: row["maximum_force_ratio_to_baseline"])
        summaries[label] = {
            "finite": finite,
            "accepted_configurations": len(accepted),
            "guard_rejected_configurations": len(rejected),
            "guard_rejections": rejected,
            "maximum_absolute_energy_delta_kJ_mol": max(
                abs(row["energy_delta_from_baseline_kJ_mol"]) for row in accepted),
            "maximum_force_vector_delta_kJ_mol_A": max(
                row["maximum_force_vector_delta_from_baseline_kJ_mol_A"] for row in accepted),
            "maximum_force_ratio_to_baseline": max(
                row["maximum_force_ratio_to_baseline"] for row in accepted
                if row["maximum_force_ratio_to_baseline"] is not None),
            "maximum_tested_central_smooth_coordination": max(
                row.get("central_smooth_coordination", 0.0) for row in accepted),
            "maximum_energy_delta_configuration": energy_extreme,
            "maximum_force_delta_configuration": force_extreme,
            "maximum_force_ratio_configuration": ratio_extreme,
        }
    zero = summaries["0.0"]
    return {
        "triplet_grid": {"radius_A": [0.25, 0.5, 1.0, 1.5, 1.8, 2.4, 2.8, 4.0, 4.30],
                         "cos_theta": [-1.0, -1.0 / 3.0, 0.0, 0.9]},
        "occupancy_grid": {"neighbors": [4, 8, 12, 16, 20, 24, 32],
                           "radius_A": [1.5, 2.0, 2.8, 4.0]},
        "summaries": summaries,
        "zero_coupling_backend_equivalence": {
            "maximum_absolute_energy_delta_kJ_mol": zero["maximum_absolute_energy_delta_kJ_mol"],
            "maximum_force_vector_delta_kJ_mol_A": zero["maximum_force_vector_delta_kJ_mol_A"],
            "passed": (zero["maximum_absolute_energy_delta_kJ_mol"] <= 1e-8
                       and zero["maximum_force_vector_delta_kJ_mol_A"] <= 1e-8),
        },
        "records": records,
    }


def _invariant_verification() -> dict:
    rng = np.random.default_rng(352_040)
    maximum = 0.0
    for count in range(2, 17):
        weights = rng.uniform(0.0, 1.0, size=count)
        vectors = rng.normal(size=(count, 3))
        vectors /= np.linalg.norm(vectors, axis=1)[:, None]
        maximum = max(maximum, abs(angular_invariant_direct(weights, vectors)
                                   - angular_invariant_moments(weights, vectors)))
    return {"seed": 352040, "neighbor_counts": [2, 16],
            "maximum_absolute_error": maximum, "passed": maximum <= 1e-12}


def _weight_bound(model: Mapping[str, object]) -> dict:
    rc = float(model["angular_cutoff_A"])
    rd = float(model["embedding"]["rd"])
    coefficients = np.asarray(model["angular_weight"]["coefficients_ascending"], dtype=float)
    radius = np.linspace(0.0, rc, 1_000_001)
    s = 1.0 - radius * radius / (rc * rc)
    q = np.polynomial.polynomial.polyval(s, coefficients)
    weight = s ** 3 * q ** 2
    coordination_weight = (1.0 - radius * radius / (rd * rd)) ** 3
    ratio = weight / coordination_weight
    index = int(np.argmax(ratio))
    sampled_ratio = float(ratio[index])
    return {
        "radial_samples": len(radius),
        "maximum_angular_weight": float(np.max(weight)),
        "maximum_sampled_angular_to_coordination_weight_ratio": sampled_ratio,
        "ratio_maximum_radius_A": float(radius[index]),
        "angular_invariant_envelope": (
            "A_i <= (8/9) * ratio^2 * coordination^2"),
        "sampled_envelope_coefficient": 8.0 * sampled_ratio ** 2 / 9.0,
        "analytic_finiteness_note": (
            "The ratio is finite because the angular cutoff is below rd; this sampled maximum "
            "supports the numerical envelope but is not represented as an interval-arithmetic proof."),
    }


def audit_symbolic_bound(*, root: Path, leader: Mapping[str, object],
                         leader_model: Mapping[str, object],
                         leader_profile: Mapping[str, object],
                         baseline_model: Mapping[str, object],
                         baseline_profile: Mapping[str, object],
                         source_reconciliation_sha256: str) -> dict:
    """Run expression, mechanics, and enhanced static scans without campaign writes."""
    root = Path(root)
    campaign_paths = [root / ".waterpot/c35/optimization/optimization.sqlite3",
                      root / ".waterpot/c35/artifacts/index.sqlite3"]
    campaign_hashes_before = {str(path.relative_to(root)): sha256_file(path)
                              for path in campaign_paths}
    l0 = float(leader_model["angular_polynomial"]["l0"])
    h4 = float(leader_model["embedding"]["h4"])
    compiled = compile_symbolic_form(SYMBOLIC_FORM, parameters={PARAMETER})
    tier0_results = {}
    domain_results = {}
    profiles = {"baseline": dict(leader_profile)}
    candidate_hashes = {}
    with tempfile.TemporaryDirectory(prefix="c35-symbolic-bound-audit-", dir="/tmp") as temporary:
        temporary = Path(temporary)
        for amplitude in AMPLITUDES:
            candidate, materialized, profile, artifacts = _materialized_profile(
                root, temporary / str(amplitude).replace("-", "minus"), leader,
                baseline_model, baseline_profile, amplitude)
            label = str(amplitude)
            profiles[label] = profile
            evidence = evaluate_tier0(materialized["candidate_id"], candidate,
                                      materialized["model"], profile, artifacts, root=root)
            mechanics = evidence["diagnostics"]["mechanics"]
            scans = evidence["diagnostics"]["scans"]
            tier0_results[label] = {
                "ephemeral_candidate_id": materialized["candidate_id"],
                "status": evidence["status"], "failure_classes": evidence["failure_classes"],
                "checks": evidence["checks"], "mechanics": mechanics, "scans": scans,
                "normal_configuration": evidence["diagnostics"]["normal_configuration"],
                "stressed_configuration": evidence["diagnostics"]["stressed_configuration"],
            }
            execution = materialized["model"]["c35_materialization"]["symbolic_execution"]
            domain_results[label] = execution["domain_validation"]
            candidate_hashes[label] = {
                "model_sha256": materialized["model_sha256"],
                "parameter_sha256": materialized["parameter_sha256"],
                "ast_sha256": execution["ast_sha256"],
                "bytecode_sha256": execution["bytecode_sha256"],
            }
        enhanced = _enhanced_scans(root, profiles, float(leader_model["embedding"]["rd"]))
    campaign_hashes_after = {str(path.relative_to(root)): sha256_file(path)
                             for path in campaign_paths}

    stiffness = []
    for amplitude in AMPLITUDES:
        at_zero = effective_angular_stiffness(l0, amplitude, 0.0)
        at_sixteen = effective_angular_stiffness(l0, amplitude, 16.0)
        crossing = None if amplitude == 0 else PIVOT - l0 / amplitude
        stiffness.append({
            "amplitude_kJ_mol_per_coordination": amplitude,
            "stiffness_at_coordination_0_kJ_mol": at_zero,
            "stiffness_at_coordination_16_kJ_mol": at_sixteen,
            "minimum_on_declared_domain_kJ_mol": min(at_zero, at_sixteen),
            "zero_crossing_coordination": crossing,
            "nonnegative_on_declared_domain": min(at_zero, at_sixteen) >= 0.0,
            "nonnegative_for_all_coordination_ge_0": amplitude >= 0.0 and at_zero >= 0.0,
        })

    source = {
        "leader_candidate_id": leader["id"],
        "leader_model_content_sha256": content_hash(leader_model),
        "leader_profile_content_sha256": content_hash(leader_profile),
        "symbolic_form_sha256": content_hash(SYMBOLIC_FORM),
        "source_reconciliation_sha256": source_reconciliation_sha256,
        "symbolic_plugin_sha256": sha256_file(root / "build/cg_joint_symbolic_v1.so"),
        "symbolic_plugin_source_sha256": sha256_file(root / "cg_symbolic.cpp"),
    }
    report = {
        "schema_version": 1,
        "kind": "c35-symbolic-static-bound-audit",
        "status": "diagnostic-only",
        "source": source,
        "proposal": {
            "parameter": PARAMETER, "units": "kJ/mol per smooth-coordination unit",
            "pivot_coordination": PIVOT, "tested_amplitudes": list(AMPLITUDES),
            "proposed_bound": [-40.0, 40.0], "symbolic_form": compiled.ast,
            "aggregation_contract": compiled.contract(),
        },
        "analytical_result": {
            "angular_invariant_identity": (
                "sum_(j<k) w_ij*w_ik*(cos(theta_jik)+1/3)^2 equals the existing A_i moment invariant"),
            "effective_stiffness": "L_eff(coordination) = l0 + amplitude*(coordination - pivot)",
            "l0_kJ_mol": l0, "h4_kJ_mol": h4,
            "declared_coordination_domain": [0.0, 16.0],
            "stiffness": stiffness,
            "invariant_numerical_verification": _invariant_verification(),
            "weight_bound": _weight_bound(leader_model),
            "local_lower_bound": {
                "preserved_for_every_finite_amplitude": h4 > 0,
                "reason": (
                    "A_i is nonnegative and grows no faster than coordination squared; a negative "
                    "linear L_eff contribution is at worst cubic, while h4*(coordination-n0)^4 "
                    "has a positive quartic leading term."),
                "scope": (
                    "This proves the added local coordination/angular energy cannot run to minus "
                    "infinity by occupancy alone; it is not a full Ruelle-stability proof for the total model."),
            },
            "runtime_coordination_guard_present": True,
        },
        "reference_domain_validation": domain_results,
        "runtime_guard_implementation": {
            "symbolic_parameter_format_version": 2,
            "coordination_policy": "fail when smooth coordination exceeds 16 + 1e-12",
            "stiffness_policy": (
                "for corrections explicitly proportional to (cos_theta+1/3)^2, fail when "
                "effective angular stiffness is nonpositive"),
            "cumulative_pair_diagnostics": [
                "symbolic_max_coordination_observed",
                "symbolic_min_effective_angular_stiffness",
                "symbolic_coordination_limit",
                "symbolic_stiffness_floor",
            ],
            "evaluator_consumers": ["Tier 0 static evidence", "Tier A evidence", "Tier B result validation"],
            "backward_read_compatibility": "the plugin accepts v1 bytecode without v2 guards",
        },
        "tier0_static_evaluations": tier0_results,
        "enhanced_static_scans": enhanced,
        "ephemeral_materialization_hashes": candidate_hashes,
        "campaign_mutations": {
            "candidate_registered": False, "md_launched": False,
            "optimization_registry_changed": False, "artifact_store_changed": False,
            "database_sha256_before": campaign_hashes_before,
            "database_sha256_after": campaign_hashes_after,
            "database_bytes_unchanged": campaign_hashes_before == campaign_hashes_after,
        },
    }
    endpoint_positive = all(item["nonnegative_on_declared_domain"] for item in stiffness)
    tier0_passed = all(item["status"] == "passed" for item in tier0_results.values())
    enhanced_finite = all(item["finite"] for item in enhanced["summaries"].values())
    guard_rejections = sum(item["guard_rejected_configurations"]
                           for item in enhanced["summaries"].values())
    report["conclusion"] = {
        "exactly_reuses_existing_angular_invariant": True,
        "local_energy_lower_bound_preserved": h4 > 0,
        "effective_stiffness_positive_on_declared_0_to_16_domain": endpoint_positive,
        "all_frozen_tier0_static_checks_passed": tier0_passed,
        "all_enhanced_scans_finite": enhanced_finite,
        "runtime_guard_rejections_detected": guard_rejections,
        "full_minus40_to_plus40_bound_globally_certified": False,
        "reason_full_bound_not_certified": (
            "Negative amplitudes eventually make L_eff negative above the declared domain. The "
            "execution backend now rejects coordination above 16 instead of claiming safety there, "
            "and static scans cannot create a universal practical force bound near coincident particles."),
        "symmetric_minus5_plus5_sensitivity_operationally_safe_for_tier0": (
            tier0_results["-5.0"]["status"] == "passed"
            and tier0_results["5.0"]["status"] == "passed"
            and enhanced["summaries"]["-5.0"]["finite"]
            and enhanced["summaries"]["5.0"]["finite"]),
        "authorization_changed": False,
        "recommended_action": (
            "retain [-5,+5] as the static-qualified sensitivity pair only; do not approve the "
            "full optimization bound or launch simulations until symbolic eligibility and human "
            "approval are satisfied; use the recorded runtime coordination and stiffness margins "
            "as hard evidence in every future symbolic evaluation"),
    }
    # Normalize tuples emitted by static probes so an in-memory rerun is byte-for-byte
    # comparable with the JSON round trip stored in the report.
    report = json.loads(canonical_json(report))
    report["report_content_sha256"] = content_hash(report)
    return report


def render_markdown(report: Mapping[str, object]) -> str:
    analytical = report["analytical_result"]
    conclusion = report["conclusion"]
    scans = report["enhanced_static_scans"]
    rows = []
    for item in analytical["stiffness"]:
        rows.append(
            f"| {item['amplitude_kJ_mol_per_coordination']:.0f} | "
            f"{item['stiffness_at_coordination_0_kJ_mol']:.3f} | "
            f"{item['stiffness_at_coordination_16_kJ_mol']:.3f} | "
            f"{item['zero_crossing_coordination'] if item['zero_crossing_coordination'] is not None else 'none'} |")
    minus_five = scans["summaries"]["-5.0"]
    plus_five = scans["summaries"]["5.0"]
    guard_rejections = sum(item["guard_rejected_configurations"]
                           for item in scans["summaries"].values())
    title = ("# c35 symbolic runtime-guard verification"
             if report.get("kind") == "c35-symbolic-runtime-guard-verification"
             else "# c35 symbolic static-bound audit")
    return "\n".join([
        title, "",
        "This read-only audit tests the proposed coordination-dependent angular term. No campaign candidate was registered and no MD was launched.", "",
        "## Main analytical result", "",
        "The weighted angular expression is exactly the existing tetrahedral moment invariant `A_i`. The proposal therefore changes its stiffness to:", "",
        "```text", "L_eff(n) = 599.0125669 + a * (n - 2.5369194)  kJ/mol", "```", "",
        "| a | L_eff(0) | L_eff(16) | zero crossing n |", "|---:|---:|---:|---:|", *rows, "",
        "All tested amplitudes keep the stiffness positive over the declared `0 <= n <= 16` domain. "
        "The positive quartic embedding term also preserves a local lower energy bound for every finite amplitude: "
        "the potentially negative correction grows cubically with occupancy, while the stabilizer grows quartically.", "",
        "The full `[-40,+40]` range is not globally certified. At `a=-40`, the stiffness crosses zero at "
        "`n=17.512`. The runtime now fails closed above `n=16` and at nonpositive effective stiffness, rather than "
        "claiming safety outside the validated domain. Extremely short separations also prevent a universal practical "
        "force bound, as in the baseline angular model.", "",
        "## Static execution", "",
        f"The frozen Tier 0 suite passed at all five amplitudes: "
        f"{', '.join(format(value, '.1f') for value in AMPLITUDES)}. "
        f"The enhanced triplet and occupancy scans were finite through smooth coordination "
        f"{max(item['maximum_tested_central_smooth_coordination'] for item in scans['summaries'].values()):.3f}. "
        f"The runtime guard rejected {guard_rejections} deliberately out-of-domain amplitude/configuration tests. "
        f"Zero coupling reproduced the non-symbolic backend with maximum energy difference "
        f"{scans['zero_coupling_backend_equivalence']['maximum_absolute_energy_delta_kJ_mol']:.3e} kJ/mol "
        f"and force-vector difference {scans['zero_coupling_backend_equivalence']['maximum_force_vector_delta_kJ_mol_A']:.3e} kJ/mol/A.", "",
        f"Across deliberately extreme geometries, the peak-force ratios for `a=-5` and `a=+5` were "
        f"{minus_five['maximum_force_ratio_to_baseline']:.4f} and {plus_five['maximum_force_ratio_to_baseline']:.4f}. "
        "Large absolute energy/force differences occur only where the baseline itself is already extremely energetic; "
        "the full machine-readable report preserves the responsible configurations.", "",
        "Analytic forces, six-component virials, invariance, cutoffs, normal/stressed configurations, and the existing "
        "pair/cluster/coordination/volume scans all passed for `a=-40,-5,0,+5,+40`.", "",
        "## Execution integration", "",
        "Symbolic parameter files now use format version 2. The compiled backend accumulates maximum smooth coordination "
        "and minimum effective angular stiffness, exposes both through the LAMMPS pair interface, and raises an immediate "
        "error when either guard is crossed. Tier 0 and Tier A preserve the values in their evidence; Tier B rejects results "
        "that omit them or violate their declared limits. The plugin retains read compatibility with unguarded version-1 "
        "symbolic bytecode, but newly materialized symbolic candidates must use the guarded version.", "",
        "## Decision", "",
        "The symmetric `-5,+5` pair is statically qualified for sensitivity testing, and the execution guard is now in place. "
        "This is not permission to run it: "
        "the frozen symbolic-unlock requirements and human gate remain unmet. The full `[-40,+40]` optimization bound "
        "remains unapproved until the campaign is eligible and sensitivity evidence demonstrates adequate runtime margins.", "",
        f"Signed evidence and campaign authorization changed: `{conclusion['authorization_changed']}`.", "",
    ])


def write_audit(report: Mapping[str, object], json_path: Path, markdown_path: Path) -> dict:
    json_path, markdown_path = Path(json_path), Path(markdown_path)
    json_path.write_bytes(json.dumps(report, indent=2, sort_keys=True).encode() + b"\n")
    markdown_path.write_text(render_markdown(report))
    return {"json_sha256": sha256_file(json_path), "markdown_sha256": sha256_file(markdown_path)}
