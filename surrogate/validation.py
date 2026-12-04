"""Leakage-resistant validation and baseline comparison."""
from __future__ import annotations

from typing import Mapping

import numpy as np
from scipy.stats import spearmanr
from sklearn.dummy import DummyRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import PolynomialFeatures, StandardScaler

from .dataset import Dataset
from .model import ensemble_prediction, forest_from_config


def _baseline_models(config: Mapping[str, object]) -> dict:
    neighbors = int(config["baselines"]["nearest_neighbors"])
    alpha = float(config["baselines"]["quadratic_ridge_alpha"])
    return {
        "mean": DummyRegressor(strategy="mean"),
        "nearest_neighbor": make_pipeline(
            StandardScaler(), KNeighborsRegressor(n_neighbors=neighbors, weights="distance")),
        "quadratic_ridge": make_pipeline(
            PolynomialFeatures(degree=2, include_bias=False),
            StandardScaler(), Ridge(alpha=alpha)),
    }


def _metric_block(actual: np.ndarray, predicted: np.ndarray,
                  target_names: tuple[str, ...]) -> dict:
    residual = predicted - actual
    per_target = {}
    for index, name in enumerate(target_names):
        per_target[name] = {
            "mae": float(np.mean(np.abs(residual[:, index]))),
            "rmse": float(np.sqrt(np.mean(np.square(residual[:, index])))),
        }
    worst_actual = np.max(actual, axis=1)
    worst_predicted = np.max(predicted, axis=1)
    if np.ptp(worst_actual) == 0.0 or np.ptp(worst_predicted) == 0.0:
        # A constant baseline carries no ranking information.
        correlation = 0.0
    else:
        correlation = float(spearmanr(worst_actual, worst_predicted).statistic)
    return {
        "per_target": per_target,
        "mean_mae": float(np.mean(np.abs(residual))),
        "mean_rmse": float(np.sqrt(np.mean(np.square(residual)))),
        "worst_gate_spearman": correlation,
    }


def cross_validated_ensemble(dataset: Dataset, indices: np.ndarray,
                             config: Mapping[str, object]) -> tuple[np.ndarray, np.ndarray]:
    features = dataset.features[indices]
    targets = dataset.targets[indices]
    groups = dataset.groups[indices]
    unique_groups = np.unique(groups)
    splits = min(int(config["validation"]["group_folds"]), len(unique_groups))
    if splits < 2:
        raise ValueError("at least two provenance groups are required")
    predicted = np.empty_like(targets)
    deviations = np.empty_like(targets)
    splitter = GroupKFold(n_splits=splits)
    floor = float(config["uncertainty"]["standard_deviation_floor"])
    for fold, (train, test) in enumerate(splitter.split(features, targets, groups)):
        forest = forest_from_config(config, seed_offset=fold + 1)
        forest.fit(features[train], targets[train])
        predicted[test], deviations[test] = ensemble_prediction(
            forest, features[test], floor)
    return predicted, deviations


def conformal_multipliers(actual: np.ndarray, predicted: np.ndarray,
                          deviations: np.ndarray, coverage: float) -> np.ndarray:
    scores = np.abs(actual - predicted) / deviations
    return np.quantile(scores, float(coverage), axis=0, method="higher")


def validate(dataset: Dataset, config: Mapping[str, object]) -> tuple[dict, np.ndarray]:
    locked_groups = set(config["validation"]["locked_test_groups"])
    locked = np.asarray([group in locked_groups for group in dataset.groups], dtype=bool)
    development = ~locked
    if not np.any(locked) or not np.any(development):
        raise RuntimeError("locked test or development partition is empty")

    development_indices = np.flatnonzero(development)
    oof_mean, oof_deviation = cross_validated_ensemble(
        dataset, development_indices, config)
    coverage = float(config["uncertainty"]["nominal_coverage"])
    multipliers = conformal_multipliers(
        dataset.targets[development_indices], oof_mean, oof_deviation, coverage)

    primary = forest_from_config(config)
    primary.fit(dataset.features[development], dataset.targets[development])
    locked_mean, locked_deviation = ensemble_prediction(
        primary, dataset.features[locked],
        float(config["uncertainty"]["standard_deviation_floor"]))
    primary_metrics = _metric_block(
        dataset.targets[locked], locked_mean, dataset.target_names)
    radius = locked_deviation * multipliers
    covered = ((dataset.targets[locked] >= locked_mean - radius)
               & (dataset.targets[locked] <= locked_mean + radius))
    interval_coverage = float(np.mean(covered))

    baseline_metrics = {}
    for name, model in _baseline_models(config).items():
        model.fit(dataset.features[development], dataset.targets[development])
        prediction = model.predict(dataset.features[locked])
        baseline_metrics[name] = _metric_block(
            dataset.targets[locked], prediction, dataset.target_names)

    best_baseline_mae = min(value["mean_mae"] for value in baseline_metrics.values())
    ratio = primary_metrics["mean_mae"] / best_baseline_mae
    rules = config["acceptance"]
    checks = {
        "mae_improvement": ratio <= float(
            rules["maximum_primary_to_best_baseline_mean_mae_ratio"]),
        "worst_gate_ranking": primary_metrics["worst_gate_spearman"] >= float(
            rules["minimum_worst_gate_spearman"]),
        "interval_coverage": (
            float(rules["minimum_locked_test_interval_coverage"])
            <= interval_coverage
            <= float(rules["maximum_locked_test_interval_coverage"])),
    }
    report = {
        "schema_version": 1,
        "kind": "c35-tier-a-surrogate-validation",
        "dataset_sha256": dataset.sha256,
        "partitions": {
            "development_rows": int(np.sum(development)),
            "locked_test_rows": int(np.sum(locked)),
            "locked_test_groups": sorted(locked_groups),
            "development_groups": sorted(set(dataset.groups[development].tolist())),
        },
        "primary": primary_metrics,
        "baselines": baseline_metrics,
        "primary_to_best_baseline_mean_mae_ratio": float(ratio),
        "uncertainty": {
            "nominal_coverage": coverage,
            "locked_test_coverage": interval_coverage,
            "conformal_multipliers": {
                name: float(multipliers[index])
                for index, name in enumerate(dataset.target_names)},
        },
        "acceptance_checks": checks,
        "accepted_for_candidate_advice": all(checks.values()),
        "scope": "Tier A feasibility only; no thermal-expansion prediction",
    }

    # Calibrate the persisted full-data model with grouped out-of-fold residuals
    # from every provenance group. This does not alter the locked-test verdict.
    all_indices = np.arange(len(dataset.candidate_ids))
    full_oof_mean, full_oof_deviation = cross_validated_ensemble(
        dataset, all_indices, config)
    persisted_multipliers = conformal_multipliers(
        dataset.targets, full_oof_mean, full_oof_deviation, coverage)
    return report, persisted_multipliers
