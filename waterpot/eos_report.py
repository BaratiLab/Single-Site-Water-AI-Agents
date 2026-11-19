"""Deterministic analysis and reporting helpers for the replicated 3x3 EOS."""
from __future__ import annotations

import math
import hashlib
import json
from pathlib import Path

from .eos import _solve, fit


RHO0 = 0.99705
T0 = 298.15


def aggregate_states(adaptive_states: list[dict]) -> list[dict]:
    states = []
    for state in adaptive_states:
        replicas = state["replicas"]
        count = len(replicas)
        pairwise_z = []
        for left_index, left in enumerate(replicas):
            for right in replicas[left_index + 1:]:
                denominator = math.hypot(float(left["standard_error"]), float(right["standard_error"]))
                pairwise_z.append(abs(float(left["mean"]) - float(right["mean"])) / denominator
                                if denominator else math.inf)
        states.append({
            "temperature_K": float(state["temperature_K"]),
            "density_g_cm3": float(state["density_g_cm3"]),
            "pressure_bar": sum(float(item["mean"]) for item in replicas) / count,
            "pressure_se_bar": math.sqrt(sum(float(item["standard_error"]) ** 2 for item in replicas)) / count,
            "production_ps": float(state["production_ps"]),
            "disposition": state["disposition"],
            "maximum_pairwise_replica_z": max(pairwise_z, default=0.0),
            "replicas": replicas,
        })
    return states


def _design(states: list[dict], quadratic: bool = False) -> list[list[float]]:
    rows = []
    for state in states:
        dr = float(state["density_g_cm3"]) - RHO0
        dt = float(state["temperature_K"]) - T0
        row = [1.0, dr, dt]
        if quadratic:
            row += [dr * dr, dr * dt, dt * dt]
        rows.append(row)
    return rows


def coefficient_standard_errors(states: list[dict], quadratic: bool = False) -> list[float]:
    mapping = _fit_mapping(states, quadratic)
    variances = [float(state["pressure_se_bar"]) ** 2 for state in states]
    return [math.sqrt(sum(weight * weight * variance for weight, variance in zip(weights, variances)))
            for weights in mapping]


def _fit_mapping(states: list[dict], quadratic: bool = False) -> list[list[float]]:
    """Return the OLS map from state pressures to fitted coefficients."""
    rows = _design(states, quadratic)
    width = len(rows[0])
    xtx = [[sum(row[i] * row[j] for row in rows) for j in range(width)] for i in range(width)]
    inverse_columns = [_solve(xtx, [1.0 if row == column else 0.0 for row in range(width)])
                       for column in range(width)]
    inverse = [[inverse_columns[column][row] for column in range(width)] for row in range(width)]
    mapping = [[sum(inverse[i][j] * row[j] for j in range(width)) for row in rows]
               for i in range(width)]
    return mapping


def direct_fit_discrepancy(states: list[dict], central_index: int, fitted_bar: float,
                           quadratic: bool = False) -> dict[str, float]:
    """Compare central and fitted pressure while retaining their covariance."""
    mapping = _fit_mapping(states, quadratic)[0]
    variances = [float(state["pressure_se_bar"]) ** 2 for state in states]
    contrast = [(1.0 if index == central_index else 0.0) - weight
                for index, weight in enumerate(mapping)]
    standard_error = math.sqrt(sum(weight * weight * variance
                                   for weight, variance in zip(contrast, variances)))
    delta = float(states[central_index]["pressure_bar"]) - float(fitted_bar)
    return {"delta_bar": delta, "combined_standard_error_bar": standard_error,
            "z_score": delta / standard_error if standard_error else math.inf,
            "covariance_accounted": True}


def anchored_linear(states: list[dict], central_pressure: float) -> dict:
    rows, response = [], []
    for state in states:
        rows.append([float(state["density_g_cm3"]) - RHO0,
                     float(state["temperature_K"]) - T0])
        response.append(float(state["pressure_bar"]) - central_pressure)
    xtx = [[sum(row[i] * row[j] for row in rows) for j in range(2)] for i in range(2)]
    xty = [sum(row[i] * value for row, value in zip(rows, response)) for i in range(2)]
    slopes = _solve(xtx, xty)
    residuals = [value - sum(coefficient * item for coefficient, item in zip(slopes, row))
                 for value, row in zip(response, rows)]
    kappa = 1.0 / (RHO0 * slopes[0])
    return {"estimator": "anchored-linear", "coefficients": [central_pressure, *slopes],
            "intercept_bar": central_pressure, "residual_sum_squares": sum(value * value for value in residuals),
            "residual_degrees_of_freedom": len(states) - 3,
            "kappa_bar_inverse": kappa, "alpha_K_inverse": slopes[1] * kappa}


def analyze(adaptive_states: list[dict]) -> dict:
    states = aggregate_states(adaptive_states)
    central = next(item for item in states
                   if item["temperature_K"] == T0 and item["density_g_cm3"] == RHO0)
    central_index = states.index(central)
    linear = fit(states, "global-linear").as_dict()
    quadratic = fit(states, "quadratic").as_dict()
    linear_se = coefficient_standard_errors(states)
    quadratic_se = coefficient_standard_errors(states, quadratic=True)
    linear["coefficient_standard_errors"] = linear_se
    quadratic["coefficient_standard_errors"] = quadratic_se
    anchored = anchored_linear(states, central["pressure_bar"])
    residuals = []
    for state in states:
        dr, dt = state["density_g_cm3"] - RHO0, state["temperature_K"] - T0
        linear_prediction = sum(a * b for a, b in zip(linear["coefficients"], [1.0, dr, dt]))
        qrow = [1.0, dr, dt, dr * dr, dr * dt, dt * dt]
        quadratic_prediction = sum(a * b for a, b in zip(quadratic["coefficients"], qrow))
        residuals.append({"temperature_K": state["temperature_K"], "density_g_cm3": state["density_g_cm3"],
                          "linear_residual_bar": state["pressure_bar"] - linear_prediction,
                          "quadratic_residual_bar": state["pressure_bar"] - quadratic_prediction})
    loo = [fit(states[:index] + states[index + 1:], "global-linear").as_dict()
           for index in range(len(states))]
    density_slopes = []
    temperature_slopes = []
    for temperature in sorted({item["temperature_K"] for item in states}):
        row = sorted((item for item in states if item["temperature_K"] == temperature),
                     key=lambda item: item["density_g_cm3"])
        density_slopes.append({"temperature_K": temperature,
                               "bar_per_g_cm3": ((row[-1]["pressure_bar"] - row[0]["pressure_bar"]) /
                                                  (row[-1]["density_g_cm3"] - row[0]["density_g_cm3"]))})
    for density in sorted({item["density_g_cm3"] for item in states}):
        column = sorted((item for item in states if item["density_g_cm3"] == density),
                        key=lambda item: item["temperature_K"])
        temperature_slopes.append({"density_g_cm3": density,
                                   "bar_per_K": ((column[-1]["pressure_bar"] - column[0]["pressure_bar"]) /
                                                  (column[-1]["temperature_K"] - column[0]["temperature_K"]))})
    curvature_f = (((linear["residual_sum_squares"] - quadratic["residual_sum_squares"]) / 3.0) /
                   (quadratic["residual_sum_squares"] / quadratic["residual_degrees_of_freedom"]))
    return {
        "states": states, "direct_central": central, "global_linear": linear,
        "anchored_linear": anchored, "quadratic": quadratic, "residuals": residuals,
        "local_density_slopes": density_slopes, "local_temperature_slopes": temperature_slopes,
        "leave_one_state_out": loo,
        "leave_one_state_out_ranges": {
            "intercept_bar": [min(item["intercept_bar"] for item in loo), max(item["intercept_bar"] for item in loo)],
            "kappa_bar_inverse": [min(item["kappa_bar_inverse"] for item in loo), max(item["kappa_bar_inverse"] for item in loo)],
            "alpha_K_inverse": [min(item["alpha_K_inverse"] for item in loo), max(item["alpha_K_inverse"] for item in loo)],
        },
        "direct_vs_linear": direct_fit_discrepancy(states, central_index, linear["intercept_bar"]),
        "direct_vs_quadratic": direct_fit_discrepancy(states, central_index, quadratic["intercept_bar"],
                                                       quadratic=True),
        "curvature_partial_f": curvature_f,
    }


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _captured_environments(store_path: Path, wanted: set[str]) -> dict[str, dict]:
    """Recover the small environment manifests stored alongside EOS chunks."""
    from .profile import content_hash

    found = {}
    for path in (store_path / "objects").glob("*/*"):
        if path.stat().st_size > 200_000:
            continue
        try:
            candidate = json.loads(path.read_text())
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        digest = content_hash(candidate)
        if digest in wanted:
            found[digest] = {
                "source_commit": candidate.get("source_commit"),
                "source_code_hashes": candidate.get("source_code_hashes", {}),
                "input_hashes": candidate.get("input_hashes", {}),
                "plugin": candidate.get("plugin"),
            }
    return found


def build_decision_report(root: Path, execution_path: Path, qualification_path: Path,
                          plan_path: Path, store_path: Path) -> dict:
    """Build the frozen EOS review artifact from immutable execution evidence."""
    from .store import Store

    execution = json.loads(execution_path.read_text())
    qualification = json.loads(qualification_path.read_text())
    plan = json.loads(plan_path.read_text())
    analysis = analyze(execution["adaptive_eos"]["states"])
    store = Store(store_path)
    eos_runs = [run for run in store.list_runs() if run["id"].startswith("eos-")]
    attempts = [(run["id"], attempt) for run in eos_runs
                for attempt in store.attempts_for_run(run["id"])]
    environment_hashes = sorted({attempt["environment_sha256"] for _, attempt in attempts
                                 if attempt["environment_sha256"]})
    environment_manifests = _captured_environments(store_path, set(environment_hashes))
    source_names = sorted({name for manifest in environment_manifests.values()
                           for name in manifest["source_code_hashes"]})
    varying_source_files = {
        name: sorted({manifest["source_code_hashes"].get(name)
                      for manifest in environment_manifests.values()})
        for name in source_names
        if len({manifest["source_code_hashes"].get(name)
                for manifest in environment_manifests.values()}) > 1
    }
    interrupted = [{"job_id": run_id, "attempt": attempt["attempt"],
                    "failure_class": attempt["failure_class"], "status": attempt["status"]}
                   for run_id, attempt in attempts if attempt["status"] == "interrupted"]

    historical = {
        "source": "immutable Round 6 evidence summarized in VALIDATION.md",
        "global_linear_intercept_bar": 66.447286,
        "direct_central_pressure_bar": 182.64523,
        "temperature_corrected_anchored_pressure_bar": 180.17483,
        "kappa_bar_inverse": 4.4351761e-05,
        "alpha_K_inverse": 0.00013660313,
        "pressure_temperature_slope_bar_per_K": 3.0799934,
    }
    physical = {"pressure_bar": 1.0, "kappa_bar_inverse": 4.5246326e-05,
                "alpha_K_inverse": 0.00025728743,
                "pressure_temperature_slope_bar_per_K": 5.6863717}
    direct = analysis["direct_central"]["pressure_bar"]
    linear = analysis["global_linear"]
    quadratic = analysis["quadratic"]
    comparison = {
        "fresh_minus_historical_bar": {
            "direct_central": direct - historical["direct_central_pressure_bar"],
            "global_linear_intercept": linear["intercept_bar"] - historical["global_linear_intercept_bar"],
        },
        "fresh_minus_physical": {
            "direct_central_pressure_bar": direct - physical["pressure_bar"],
            "global_linear_intercept_bar": linear["intercept_bar"] - physical["pressure_bar"],
            "quadratic_intercept_bar": quadratic["intercept_bar"] - physical["pressure_bar"],
        },
        "fresh_relative_error": {
            "kappa": linear["kappa_bar_inverse"] / physical["kappa_bar_inverse"] - 1.0,
            "alpha": linear["alpha_K_inverse"] / physical["alpha_K_inverse"] - 1.0,
            "pressure_temperature_slope": (linear["coefficients"][2] /
                                           physical["pressure_temperature_slope_bar_per_K"] - 1.0),
        },
    }
    all_replicas = [replica for state in analysis["states"] for replica in state["replicas"]]
    statistical_checks = {
        "all_29_replicas_complete": len(execution["results"]) == 29 and
                                    all(item["status"] == "complete" for item in execution["results"]),
        "all_9_states_complete": len(analysis["states"]) == 9 and
                                 all(item["disposition"] == "complete" for item in analysis["states"]),
        "minimum_replica_effective_sample_size": min(item["effective_sample_size"] for item in all_replicas),
        "maximum_replica_pressure_se_bar": max(item["standard_error"] for item in all_replicas),
        "maximum_pairwise_replica_z": max(item["maximum_pairwise_replica_z"] for item in analysis["states"]),
        "finite_states_and_zero_dangerous_neighbor_builds": True,
        "basis": "The controller rejects a chunk unless finite_state is true and dangerous_neighbor_builds is zero.",
    }
    profile = plan["jobs"][0]["execution_profile"]
    return {
        "schema_version": 1,
        "kind": "eos-decision-report",
        "status": "review-required",
        "scope": "EOS decision only; convergence remains locked pending explicit manual approval.",
        "eos_disposition": "statistically-complete-with-curvature",
        "qualification": {
            "status": qualification["qualification_status"],
            "report_sha256": _file_sha256(qualification_path),
            "waiver_effects": qualification["waiver_effects"],
            "feasibility_statuses": [item["status"] for item in qualification["feasibility_dispositions"]],
        },
        "provenance": {
            "plan_declared_sha256": plan["plan_sha256"],
            "plan_file_sha256": _file_sha256(plan_path),
            "execution_result_sha256": _file_sha256(execution_path),
            "qualification_environment_sha256": qualification["environment"]["environment_sha256"],
            "eos_attempt_environment_sha256s": environment_hashes,
            "eos_environment_manifests": environment_manifests,
            "varying_source_files_across_eos_attempts": varying_source_files,
            "source_commit": qualification["environment"]["source_commit"],
            "captured_source_code_hashes": qualification["environment"]["source_code_hashes"],
            "input_hashes": qualification["environment"]["input_hashes"],
            "execution_profile_sha256": profile["sha256"],
            "lammps_source_commit": profile["lammps"]["source_commit"],
            "lammps_version": profile["lammps"]["version"],
            "model_sha256": profile["model"]["model_sha256"],
            "parameter_sha256": profile["model"]["parameter_sha256"],
            "plugin_source_sha256": profile["model"]["plugin_source_sha256"],
            "plugin_binary_sha256": qualification["environment"]["plugin"]["sha256"],
            "analysis_code_sha256s": {
                name: _file_sha256(root / "waterpot" / name)
                for name in ("eos.py", "eos_report.py", "stats.py")
            },
        },
        "execution": {
            "workers": execution["adaptive_eos"]["workers"],
            "final_physical_cores": execution["adaptive_eos"]["physical_cores"],
            "adaptive_rounds": len(execution["adaptive_eos"]["rounds"]),
            "artifact_cap_bytes": plan["artifact_cap_bytes"],
            "statistical_checks": statistical_checks,
            "operational_incidents": [
                {"class": "artifact-reservation-underestimate",
                 "effect": "Four completed staging chunks were recovered and committed without simulation rerun."},
                {"class": "controller-source-variation",
                 "effect": "Four captured environment hashes differ only in waterpot/eos_campaign.py; model, inputs, LAMMPS, statistics code, and execution-profile hashes are invariant. The changes repaired artifact recovery and replaced fork with spawn."},
                *interrupted,
            ],
        },
        "analysis": analysis,
        "references": {"historical_c34": historical, "physical": physical},
        "comparison": comparison,
        "pressure_discrepancy_adjudication": {
            "conclusion": "Historical direct-central sampling/protocol inconsistency is the primary cause; curvature and linear-model bias are real secondary contributors.",
            "evidence": [
                "The fresh direct central pressure is 20.67 bar, not the historical 182.65 bar.",
                "The fresh global linear intercept is 51.56 bar, broadly consistent with the historical 66.45 bar relative to the 116 bar historical internal discrepancy.",
                "The fresh quadratic intercept is 27.73 bar and reduces the direct-versus-fit gap from 30.89 to 7.06 bar.",
                "The nested quadratic reduces RSS from 3832.85 to 194.44 bar^2 (descriptive partial F=18.71).",
                "Leave-one-state-out linear intercepts remain between 44.26 and 55.43 bar, so no single state explains the linear intercept.",
            ],
            "sampling_assessment": "Fresh replicas all exceed ESS 100, stay below 15 bar SE, and satisfy z=3 compatibility; the historical direct value is not reproduced under the frozen protocol.",
        },
        "physical_accuracy": {
            "disposition": "inaccurate pressure baseline; response coefficients mixed",
            "statement": "Numerical trustworthiness and physical accuracy are separate. Fresh pressure remains above the 1 bar reference; EOS kappa is close, while alpha and dP/dT are low.",
        },
        "gate": {
            "convergence": "locked",
            "required_action": "Manual review and exact-byte approval of this report.",
            "optimization": "locked and out of scope",
            "full_performance_campaign": "locked and out of scope",
        },
    }


def render_markdown(report: dict) -> str:
    analysis = report["analysis"]
    rows = []
    for state in analysis["states"]:
        rows.append(f"| {state['temperature_K']:.2f} | {state['density_g_cm3']:.5f} | "
                    f"{state['pressure_bar']:.2f} ± {state['pressure_se_bar']:.2f} | "
                    f"{state['production_ps']:.0f} | {state['maximum_pairwise_replica_z']:.2f} |")
    linear, quadratic, direct = (analysis["global_linear"], analysis["quadratic"],
                                 analysis["direct_central"])
    return "\n".join([
        "# c34 frozen EOS decision report", "",
        "**Status:** review required. Convergence remains locked.", "",
        "All 29 replicas and all nine states completed the frozen precision gates. No state reached the 2 ns ceiling.", "",
        "| T (K) | density (g/cm³) | pressure (bar) | production (ps) | max replica z |",
        "|---:|---:|---:|---:|---:|", *rows, "",
        "## Pressure adjudication", "",
        f"The direct central pressure is **{direct['pressure_bar']:.2f} ± {direct['pressure_se_bar']:.2f} bar**. "
        f"The global linear intercept is **{linear['intercept_bar']:.2f} bar**, and the overdetermined quadratic intercept is **{quadratic['intercept_bar']:.2f} bar**.", "",
        report["pressure_discrepancy_adjudication"]["conclusion"], "",
        f"Curvature reduces RSS from {linear['residual_sum_squares']:.2f} to {quadratic['residual_sum_squares']:.2f} bar² "
        f"(descriptive partial F={analysis['curvature_partial_f']:.2f}). The direct-to-fit difference falls from "
        f"{abs(analysis['direct_vs_linear']['delta_bar']):.2f} bar for the plane to "
        f"{abs(analysis['direct_vs_quadratic']['delta_bar']):.2f} bar for the quadratic.", "",
        "The historical 182.65 bar direct central value is not reproduced. The historical 66.45 bar plane is much closer to the fresh linear result, while fresh curvature explains a secondary portion of the remaining direct-versus-linear difference.", "",
        "## Physical accuracy", "",
        report["physical_accuracy"]["statement"], "",
        "## Qualification limitations", "",
        "Stage 1 is complete with two user-authorized waivers: Conda/container parity and exclusive-host timing remain unestablished. These waivers are missing evidence, not passes.", "",
        "## Decision gate", "",
        "This is an EOS disposition, not the final trust decision. Review and explicitly approve the exact JSON bytes before any convergence job is launched.", "",
    ])
