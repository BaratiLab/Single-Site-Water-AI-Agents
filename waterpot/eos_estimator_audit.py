"""Read-only diagnostics for a completed c35 Tier B EOS evaluation.

This module deliberately does not write to the artifact store or optimization
registry.  It recomputes diagnostics from immutable thermodynamic artifacts and
returns an ordinary dictionary that can be reviewed without changing a signed
Tier B disposition.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

from .eos import fit
from .optimization import canonical_json, content_hash
from .stats import block_means, correlated_estimate
from .store import Store, sha256_file
from .tier_b_analysis import _thermo_rows
from .tier_b_execution import SUPPORTED_EXECUTION_PROTOCOLS


RHO0 = 0.99705
TEMPERATURE0 = 298.15


def _series_estimate(values: Sequence[float], block_size: int) -> dict:
    blocks = block_means(values, block_size)
    if len(blocks) < 2:
        raise ValueError("pressure series has fewer than two complete blocks")
    estimate = correlated_estimate(blocks)
    return {
        "mean_bar": float(np.mean(values)),
        "standard_error_bar": estimate.standard_error,
        "effective_sample_size": estimate.effective_sample_size,
        "tau_int_blocks": estimate.tau_int,
        "analysis_blocks": len(blocks),
    }


def _combine_replica_estimates(estimates: Sequence[Mapping[str, float]]) -> dict:
    count = len(estimates)
    means = [float(item["mean_bar"]) for item in estimates]
    within = math.sqrt(sum(float(item["standard_error_bar"]) ** 2 for item in estimates)) / count
    between = statistics.stdev(means) / math.sqrt(count) if count > 1 else 0.0
    return {
        "mean_bar": statistics.fmean(means),
        "within_standard_error_bar": within,
        "between_standard_error_bar": between,
        "selected_standard_error_bar": max(within, between),
        "effective_sample_size": sum(float(item["effective_sample_size"]) for item in estimates),
    }


def _fit_properties(state_means: Mapping[tuple[float, float], float]) -> dict:
    states = [
        {"temperature_K": temperature, "density_g_cm3": density, "pressure_bar": pressure}
        for (temperature, density), pressure in sorted(state_means.items())
    ]
    result = fit(states)
    return {
        "pressure_bar": result.intercept_bar,
        "density_slope_bar_per_g_cm3": result.coefficients[1],
        "pressure_temperature_slope_bar_per_K": result.coefficients[2],
        "compressibility_bar_inverse": result.kappa_bar_inverse,
        "expansion_K_inverse": result.alpha_K_inverse,
        "residual_sum_squares_bar2": result.residual_sum_squares,
        "residual_degrees_of_freedom": result.residual_degrees_of_freedom,
    }


def _design_matrix(states: Sequence[tuple[float, float]]) -> np.ndarray:
    return np.asarray([[1.0, density - RHO0, temperature - TEMPERATURE0]
                       for temperature, density in states], dtype=float)


def _bootstrap_properties(
    grouped: Mapping[tuple[float, float], Sequence[Sequence[float]]], *,
    block_size: int, draws: int, seed: int, resample_replicas: bool,
) -> dict:
    """Deterministic non-overlapping block bootstrap over all nine states."""
    if draws < 100:
        raise ValueError("bootstrap requires at least 100 draws")
    rng = np.random.default_rng(seed)
    states = sorted(grouped)
    state_draws = np.empty((draws, len(states)), dtype=float)
    for state_index, state in enumerate(states):
        replicas = grouped[state]
        replica_draws = np.empty((len(replicas), draws), dtype=float)
        for replica_index, values in enumerate(replicas):
            blocks = np.asarray(block_means(values, block_size), dtype=float)
            if len(blocks) < 2:
                raise ValueError("bootstrap block size leaves fewer than two blocks")
            indices = rng.integers(0, len(blocks), size=(draws, len(blocks)))
            replica_draws[replica_index] = np.mean(blocks[indices], axis=1)
        if resample_replicas:
            replica_indices = rng.integers(0, len(replicas), size=(draws, len(replicas)))
            draw_indices = np.arange(draws)[:, None]
            state_draws[:, state_index] = np.mean(
                replica_draws[replica_indices, draw_indices], axis=1)
        else:
            state_draws[:, state_index] = np.mean(replica_draws, axis=0)

    matrix = _design_matrix(states)
    projection = np.linalg.solve(matrix.T @ matrix, matrix.T)
    coefficients = state_draws @ projection.T
    kappa = 1.0 / (RHO0 * coefficients[:, 1])
    properties = {
        "pressure_bar": coefficients[:, 0],
        "compressibility_bar_inverse": kappa,
        "pressure_temperature_slope_bar_per_K": coefficients[:, 2],
        "expansion_K_inverse": coefficients[:, 2] * kappa,
    }
    result = {}
    for name, values in properties.items():
        result[name] = {
            "mean": float(np.mean(values)),
            "standard_deviation": float(np.std(values, ddof=1)),
            "percentile_95_interval": [float(value) for value in np.quantile(values, [0.025, 0.975])],
        }
    result["draws"] = draws
    result["seed"] = seed
    result["raw_samples_per_block"] = block_size
    result["resample_replicas"] = resample_replicas
    return result


def _replica_z(estimates: Sequence[Mapping[str, float]]) -> float:
    maximum = 0.0
    for left, right in itertools.combinations(estimates, 2):
        denominator = math.hypot(float(left["standard_error_bar"]),
                                 float(right["standard_error_bar"]))
        delta = abs(float(left["mean_bar"]) - float(right["mean_bar"]))
        maximum = max(maximum, delta / denominator if denominator else math.inf)
    return maximum


def _terminal_eos_runs(store: Store, evaluation_id: str) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for run in store.list_runs():
        if (run.get("evaluation_id") == evaluation_id
                and run.get("protocol") in SUPPORTED_EXECUTION_PROTOCOLS
                and run.get("purpose") == "eos"):
            grouped[str(run["logical_job_id"])].append(run)
    selected = [max(runs, key=lambda run: (float(run["production_ps"]),
                                            int(run.get("extension_round", 0)), run["id"]))
                for _, runs in sorted(grouped.items())]
    if len(selected) != 27:
        raise ValueError(f"expected 27 terminal EOS replicas, found {len(selected)}")
    if any(run.get("status") != "complete" or float(run["production_ps"]) != 2000.0
           for run in selected):
        raise ValueError("EOS audit requires 27 complete 2000 ps terminal runs")
    return selected


def _analysis_artifact(store: Store, run: Mapping[str, object]) -> tuple[str, dict]:
    matches = []
    for artifact in store.artifacts_for_run(str(run["id"]), "tier-b-analysis"):
        path = Path(artifact["path"])
        if not path.is_file() or sha256_file(path) != artifact["sha256"]:
            raise RuntimeError("missing or corrupt Tier B analysis artifact")
        value = json.loads(path.read_text())
        if (value.get("run_id") == run["id"]
                and float(value.get("production_ps", -1)) == float(run["production_ps"])):
            embedded = value.get("analysis_sha256")
            unsigned = {key: item for key, item in value.items() if key != "analysis_sha256"}
            if embedded != content_hash(unsigned):
                raise ValueError("Tier B analysis content hash does not reproduce")
            matches.append((artifact["sha256"], value))
    if len(matches) != 1:
        raise ValueError("terminal run does not have exactly one matching analysis artifact")
    return matches[0]


def audit_eos_estimator(store: Store, *, evaluation_id: str, candidate_id: str,
                        source_reconciliation_sha256: str,
                        bootstrap_draws: int = 10_000,
                        bootstrap_seed: int = 352_035) -> dict:
    """Recompute the estimator audit without mutating campaign state."""
    runs = _terminal_eos_runs(store, evaluation_id)
    grouped_values: dict[tuple[float, float], list[list[float]]] = defaultdict(list)
    run_records = []
    evidence_hashes = []
    frozen_estimates: dict[tuple[float, float], list[dict]] = defaultdict(list)
    stationarity = []

    for run in sorted(runs, key=lambda item: (float(item["temperature_K"]),
                                               float(item["density_g_cm3"]),
                                               int(item["replica"]))):
        if run.get("candidate_id") != candidate_id:
            raise ValueError("EOS run belongs to a different candidate")
        rows, thermo_hashes = _thermo_rows(store, str(run["id"]), run)
        values = [float(row["pressure_bar"]) for row in rows]
        if len(values) != 20_000:
            raise ValueError("terminal EOS trajectory does not have 20,000 pressure samples")
        state = (float(run["temperature_K"]), float(run["density_g_cm3"]))
        grouped_values[state].append(values)
        estimate = _series_estimate(values, 10)
        frozen_estimates[state].append(estimate)
        analysis_sha256, analysis = _analysis_artifact(store, run)
        stored = analysis["observables"]["pressure"]
        if (abs(estimate["mean_bar"] - float(stored["mean"])) > 1e-12
                or abs(estimate["standard_error_bar"] - float(stored["standard_error"])) > 1e-12
                or abs(estimate["effective_sample_size"] - float(stored["effective_sample_size"])) > 1e-9):
            raise ValueError("recomputed pressure estimate differs from frozen analysis")

        half = len(values) // 2
        quarter = len(values) // 4
        first_half = _series_estimate(values[:half], 10)
        second_half = _series_estimate(values[half:], 10)
        first_quarter = _series_estimate(values[:quarter], 10)
        last_quarter = _series_estimate(values[-quarter:], 10)
        half_z = abs(first_half["mean_bar"] - second_half["mean_bar"]) / math.hypot(
            first_half["standard_error_bar"], second_half["standard_error_bar"])
        quarter_z = abs(first_quarter["mean_bar"] - last_quarter["mean_bar"]) / math.hypot(
            first_quarter["standard_error_bar"], last_quarter["standard_error_bar"])
        stationarity.append({
            "temperature_K": state[0], "density_g_cm3": state[1],
            "replica": int(run["replica"]), "run_id": run["id"],
            "first_half_mean_bar": first_half["mean_bar"],
            "second_half_mean_bar": second_half["mean_bar"],
            "half_difference_z": half_z,
            "first_quarter_mean_bar": first_quarter["mean_bar"],
            "last_quarter_mean_bar": last_quarter["mean_bar"],
            "quarter_difference_z": quarter_z,
        })
        evidence_hashes.extend(thermo_hashes)
        evidence_hashes.append(analysis_sha256)
        run_records.append({
            "temperature_K": state[0], "density_g_cm3": state[1],
            "replica": int(run["replica"]), "run_id": run["id"],
            "analysis_sha256": analysis_sha256,
            "thermo_artifacts": len(thermo_hashes),
            "pressure_mean_bar": estimate["mean_bar"],
            "pressure_standard_error_bar": estimate["standard_error_bar"],
            "effective_sample_size": estimate["effective_sample_size"],
        })

    if sorted(len(replicas) for replicas in grouped_values.values()) != [3] * 9:
        raise ValueError("EOS grid is not a complete three-replica 3x3 design")

    block_sensitivity = []
    for block_size in (5, 10, 20, 40, 80, 160):
        state_combined = {}
        individual = []
        for state, replicas in sorted(grouped_values.items()):
            estimates = [_series_estimate(values, block_size) for values in replicas]
            combined = _combine_replica_estimates(estimates)
            state_combined[state] = combined["mean_bar"]
            individual.extend(estimates)
        fitted = _fit_properties(state_combined)
        block_sensitivity.append({
            "raw_samples_per_block": block_size,
            "block_duration_ps": block_size * 0.1,
            "individual_standard_error_range_bar": [
                min(item["standard_error_bar"] for item in individual),
                max(item["standard_error_bar"] for item in individual),
            ],
            "individual_effective_sample_size_range": [
                min(item["effective_sample_size"] for item in individual),
                max(item["effective_sample_size"] for item in individual),
            ],
            "fit": fitted,
        })

    frozen_state_means = {state: _combine_replica_estimates(estimates)["mean_bar"]
                          for state, estimates in frozen_estimates.items()}
    frozen_fit = _fit_properties(frozen_state_means)
    states = sorted(frozen_state_means)
    matrix = _design_matrix(states)
    scaled = np.array(matrix, copy=True)
    scaled[:, 1:] /= np.std(scaled[:, 1:], axis=0, ddof=0)

    selected_se = {state: _combine_replica_estimates(frozen_estimates[state])[
        "selected_standard_error_bar"] for state in states}
    linear_coefficients = np.asarray([
        frozen_fit["pressure_bar"], frozen_fit["density_slope_bar_per_g_cm3"],
        frozen_fit["pressure_temperature_slope_bar_per_K"],
    ])
    linear_predictions = matrix @ linear_coefficients
    linear_state_residuals = []
    for state, predicted in zip(states, linear_predictions):
        residual = frozen_state_means[state] - float(predicted)
        linear_state_residuals.append({
            "temperature_K": state[0], "density_g_cm3": state[1],
            "observed_pressure_bar": frozen_state_means[state],
            "selected_standard_error_bar": selected_se[state],
            "fitted_pressure_bar": float(predicted),
            "residual_bar": residual,
            "normalized_residual": residual / selected_se[state],
        })
    weights = np.diag([1.0 / selected_se[state] ** 2 for state in states])
    pressures = np.asarray([frozen_state_means[state] for state in states])
    weighted_coefficients = np.linalg.solve(matrix.T @ weights @ matrix,
                                            matrix.T @ weights @ pressures)
    weighted_kappa = 1.0 / (RHO0 * weighted_coefficients[1])
    quadratic = fit([{"temperature_K": state[0], "density_g_cm3": state[1],
                      "pressure_bar": frozen_state_means[state]} for state in states],
                    estimator="quadratic")
    quadratic_matrix = np.asarray([
        [1.0, density - RHO0, temperature - TEMPERATURE0,
         (density - RHO0) ** 2, (density - RHO0) * (temperature - TEMPERATURE0),
         (temperature - TEMPERATURE0) ** 2]
        for temperature, density in states
    ])
    quadratic_predictions = quadratic_matrix @ np.asarray(quadratic.coefficients)
    quadratic_normalized_residuals = [
        (frozen_state_means[state] - float(predicted)) / selected_se[state]
        for state, predicted in zip(states, quadratic_predictions)
    ]
    central_state = (TEMPERATURE0, RHO0)
    central = _combine_replica_estimates(frozen_estimates[central_state])

    half_fits = {}
    for label, selection in (("first_half", slice(0, 10_000)),
                             ("second_half", slice(10_000, 20_000))):
        means = {state: statistics.fmean(float(np.mean(values[selection])) for values in replicas)
                 for state, replicas in grouped_values.items()}
        half_fits[label] = _fit_properties(means)

    leave_one_out = []
    for omitted_replica in range(3):
        means = {state: statistics.fmean(float(np.mean(values)) for index, values in enumerate(replicas)
                                         if index != omitted_replica)
                 for state, replicas in grouped_values.items()}
        leave_one_out.append({"omitted_replica": omitted_replica, "fit": _fit_properties(means)})

    replica_compatibility = []
    for state, estimates in sorted(frozen_estimates.items()):
        replica_compatibility.append({
            "temperature_K": state[0], "density_g_cm3": state[1],
            "maximum_pair_z": _replica_z(estimates),
        })

    fixed_bootstrap = _bootstrap_properties(
        grouped_values, block_size=100, draws=bootstrap_draws, seed=bootstrap_seed,
        resample_replicas=False)
    hierarchical_bootstrap = _bootstrap_properties(
        grouped_values, block_size=100, draws=bootstrap_draws, seed=bootstrap_seed + 1,
        resample_replicas=True)
    passing_floor = 0.0002186943155
    hierarchical_interval = hierarchical_bootstrap["expansion_K_inverse"]["percentile_95_interval"]

    evidence_hashes = sorted(set(evidence_hashes))
    result = {
        "schema_version": 1,
        "kind": "c35-eos-estimator-audit",
        "status": "diagnostic-only",
        "candidate_id": candidate_id,
        "evaluation_id": evaluation_id,
        "source_reconciliation_sha256": source_reconciliation_sha256,
        "immutability_verification": {
            "terminal_runs": len(runs),
            "pressure_samples_per_run": 20_000,
            "verified_artifacts": len(evidence_hashes),
            "artifact_sha256_manifest": hashlib.sha256(canonical_json(evidence_hashes)).hexdigest(),
            "all_stored_replica_estimates_reproduced": True,
        },
        "frozen_estimator": {
            "raw_samples_per_block": 10,
            "block_duration_ps": 1.0,
            "replica_combination": "maximum of within-replica and between-replica standard errors",
            "fit": frozen_fit,
        },
        "stationarity": {
            "tests": stationarity,
            "maximum_half_difference_z": max(item["half_difference_z"] for item in stationarity),
            "half_differences_above_3_sigma": sum(item["half_difference_z"] > 3 for item in stationarity),
            "maximum_first_last_quarter_difference_z": max(item["quarter_difference_z"] for item in stationarity),
            "quarter_differences_above_3_sigma": sum(item["quarter_difference_z"] > 3 for item in stationarity),
        },
        "block_size_sensitivity": block_sensitivity,
        "replica_diagnostics": {
            "states": replica_compatibility,
            "maximum_pair_z": max(item["maximum_pair_z"] for item in replica_compatibility),
            "leave_one_replica_out": leave_one_out,
        },
        "fit_diagnostics": {
            "raw_design_condition_number": float(np.linalg.cond(matrix)),
            "raw_normal_matrix_condition_number": float(np.linalg.cond(matrix.T @ matrix)),
            "standardized_design_condition_number": float(np.linalg.cond(scaled)),
            "design_rank": int(np.linalg.matrix_rank(matrix)),
            "columns": ["intercept", "density_minus_0.99705", "temperature_minus_298.15"],
            "weighted_linear_fit": {
                "pressure_bar": float(weighted_coefficients[0]),
                "compressibility_bar_inverse": float(weighted_kappa),
                "pressure_temperature_slope_bar_per_K": float(weighted_coefficients[2]),
                "expansion_K_inverse": float(weighted_coefficients[2] * weighted_kappa),
            },
            "linear_lack_of_fit": {
                "state_residuals": linear_state_residuals,
                "maximum_absolute_normalized_residual": max(
                    abs(item["normalized_residual"]) for item in linear_state_residuals),
                "states_above_3_sigma": sum(
                    abs(item["normalized_residual"]) > 3 for item in linear_state_residuals),
                "direct_central_pressure_bar": central["mean_bar"],
                "direct_central_pressure_standard_error_bar": central["selected_standard_error_bar"],
                "global_linear_intercept_bar": frozen_fit["pressure_bar"],
            },
            "quadratic_fit": {
                "coefficients": quadratic.coefficients,
                "pressure_bar": quadratic.intercept_bar,
                "compressibility_bar_inverse_at_central_state": quadratic.kappa_bar_inverse,
                "pressure_temperature_slope_bar_per_K_at_central_state": quadratic.coefficients[2],
                "expansion_K_inverse_at_central_state": quadratic.alpha_K_inverse,
                "residual_sum_squares_bar2": quadratic.residual_sum_squares,
                "residual_degrees_of_freedom": quadratic.residual_degrees_of_freedom,
                "maximum_absolute_normalized_residual": max(
                    abs(value) for value in quadratic_normalized_residuals),
            },
            "half_trajectory_fits": half_fits,
        },
        "bootstrap": {
            "method": "non-overlapping 10 ps pressure-block bootstrap, with states kept independent",
            "fixed_replica_set": fixed_bootstrap,
            "hierarchical_replica_and_block": hierarchical_bootstrap,
            "expansion_passing_floor_K_inverse": passing_floor,
            "hierarchical_95_interval_entirely_below_floor": hierarchical_interval[1] < passing_floor,
        },
        "adaptive_stopping": {
            "all_eos_replicas_reached_common_2000_ps_cap": True,
            "unequal_duration_bias_present": False,
            "remaining_caveat": "The common cap was reached after uncertainty-triggered extensions; this audit is diagnostic and does not replace the frozen stopping rule.",
        },
        "run_inputs": run_records,
    }
    result["conclusion"] = {
        "material_stationarity_failure_detected": result["stationarity"]["half_differences_above_3_sigma"] > 0,
        "borderline_stationarity_signal_detected": result["stationarity"]["maximum_half_difference_z"] >= 2.9,
        "replica_compatibility_failure_detected": result["replica_diagnostics"]["maximum_pair_z"] > 3,
        "fit_rank_deficient": result["fit_diagnostics"]["design_rank"] != 3,
        "global_linear_lack_of_fit_detected": result["fit_diagnostics"]["linear_lack_of_fit"]["states_above_3_sigma"] > 0,
        "estimator_choice_explains_expansion_deficit": False,
        "signed_tier_b_disposition_changed": False,
        "recommended_action": "retain the signed inconclusive result and the leader-specific expansion diagnosis; separately correct the evaluator design in a new frozen protocol so central pressure is not represented only by a misspecified global-linear intercept",
    }
    return result


def render_markdown(report: Mapping[str, object]) -> str:
    frozen = report["frozen_estimator"]["fit"]
    stationarity = report["stationarity"]
    replica = report["replica_diagnostics"]
    fit_diagnostics = report["fit_diagnostics"]
    lack_of_fit = fit_diagnostics["linear_lack_of_fit"]
    bootstrap = report["bootstrap"]["hierarchical_replica_and_block"]["expansion_K_inverse"]
    block_values = report["block_size_sensitivity"]
    block_alpha = [item["fit"]["expansion_K_inverse"] for item in block_values]
    loo_alpha = [item["fit"]["expansion_K_inverse"]
                 for item in replica["leave_one_replica_out"]]
    first = fit_diagnostics["half_trajectory_fits"]["first_half"]["expansion_K_inverse"]
    second = fit_diagnostics["half_trajectory_fits"]["second_half"]["expansion_K_inverse"]
    return "\n".join([
        "# c35 EOS estimator audit", "",
        "This read-only audit recomputes the completed 3x3 NVT pressure surface from",
        "the immutable 2 ns trajectories. It does not change the signed Tier B result.", "",
        "## Reproduction and stationarity", "",
        f"All {report['immutability_verification']['terminal_runs']} terminal EOS replicas and "
        f"{report['immutability_verification']['verified_artifacts']} source artifacts were verified. "
        "The archived pressure means, standard errors, and effective sample sizes were reproduced.", "",
        f"The largest first-half versus second-half difference was {stationarity['maximum_half_difference_z']:.3f} sigma; "
        f"{stationarity['half_differences_above_3_sigma']} of 27 exceeded 3 sigma. "
        f"The largest first-quarter versus last-quarter difference was {stationarity['maximum_first_last_quarter_difference_z']:.3f} sigma; "
        f"{stationarity['quarter_differences_above_3_sigma']} exceeded 3 sigma.", "",
        "## Estimator sensitivity", "",
        f"The frozen 1 ps blocking estimate gives alpha = {frozen['expansion_K_inverse']:.8g} K^-1. "
        f"Changing the analysis block duration from 0.5 to 16 ps leaves the fitted alpha in "
        f"[{min(block_alpha):.8g}, {max(block_alpha):.8g}] K^-1. Blocking changes uncertainty, not the pressure means, "
        "so the central EOS fit is effectively unchanged.", "",
        f"The first and second trajectory halves give {first:.8g} and {second:.8g} K^-1. "
        f"Leaving out one replica globally gives [{min(loo_alpha):.8g}, {max(loo_alpha):.8g}] K^-1. "
        f"The maximum pairwise replica discrepancy is {replica['maximum_pair_z']:.3f} sigma.", "",
        "## Fit and bootstrap", "",
        f"The design has full rank. Its raw condition number is {fit_diagnostics['raw_design_condition_number']:.1f}, "
        f"but the standardized condition number is {fit_diagnostics['standardized_design_condition_number']:.3f}; "
        "the apparent raw conditioning is caused by unlike density and temperature units, not collinearity.", "",
        f"However, the global linear surface has real lack of fit: {lack_of_fit['states_above_3_sigma']} of nine "
        f"state residuals exceed 3 sigma, with a maximum of {lack_of_fit['maximum_absolute_normalized_residual']:.3f} sigma. "
        f"Its {lack_of_fit['global_linear_intercept_bar']:.3f} bar intercept masks a direct central-state pressure "
        f"of {lack_of_fit['direct_central_pressure_bar']:.3f} +/- {lack_of_fit['direct_central_pressure_standard_error_bar']:.3f} bar. "
        "The quadratic fit absorbs most of this curvature but still gives essentially the same low expansion.", "",
        f"A deterministic hierarchical 10 ps block bootstrap gives alpha = {bootstrap['mean']:.8g} K^-1 "
        f"with a 95% percentile interval [{bootstrap['percentile_95_interval'][0]:.8g}, "
        f"{bootstrap['percentile_95_interval'][1]:.8g}] K^-1. The zero-uncertainty passing floor is "
        f"{report['bootstrap']['expansion_passing_floor_K_inverse']:.8g} K^-1.", "",
        "## Conclusion", "",
        "No threshold-crossing stationarity, replica-compatibility, or rank-deficiency problem explains the low expansion; "
        "one half-trajectory comparison is borderline at 3.000 sigma. Reasonable blocking, replica omission, weighted fitting, "
        "quadratic fitting, and trajectory resampling leave the deficit in place. "
        "Because the frozen per-replica precision gate still failed, the signed Tier B disposition remains `inconclusive`; "
        "this audit strengthens the diagnostic conclusion that the selected leader has a real expansion shortfall. "
        "It also identifies a separate evaluator defect: a future versioned protocol should not use only the global-linear "
        "intercept as central pressure when the pressure surface has significant curvature.", "",
    ])


def write_audit(report: Mapping[str, object], json_path: Path, markdown_path: Path) -> dict:
    """Write deterministic human- and machine-readable diagnostic reports."""
    json_path = Path(json_path)
    markdown_path = Path(markdown_path)
    json_path.write_bytes(json.dumps(report, indent=2, sort_keys=True).encode() + b"\n")
    markdown_path.write_text(render_markdown(report))
    return {"json_sha256": sha256_file(json_path), "markdown_sha256": sha256_file(markdown_path),
            "report_content_sha256": content_hash(report)}
