"""Nested grouped validation for the signed-response v2 experiment."""
from __future__ import annotations

import math
from collections import Counter
from typing import Mapping

import numpy as np
from scipy.stats import spearmanr
from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import PolynomialFeatures, StandardScaler

from .dataset_v2 import SignedDataset, gate_log_ratios


LEARNER_NAMES = ("extra_trees", "hist_gradient_boosting",
                 "nearest_neighbor", "quadratic_ridge")


def _rank(actual: np.ndarray, predicted: np.ndarray) -> float:
    if len(actual) < 3 or np.ptp(actual) == 0.0 or np.ptp(predicted) == 0.0:
        return 0.0
    return float(spearmanr(actual, predicted).statistic)


def learner(name: str, config: Mapping[str, object], seed: int):
    settings = config["learners"][name]
    if name == "extra_trees":
        return ExtraTreesRegressor(
            n_estimators=int(settings["n_estimators"]),
            min_samples_leaf=int(settings["min_samples_leaf"]),
            max_features=float(settings["max_features"]),
            bootstrap=bool(settings["bootstrap"]),
            max_samples=float(settings["max_samples"]),
            n_jobs=int(settings["n_jobs"]),
            random_state=seed)
    if name == "hist_gradient_boosting":
        return HistGradientBoostingRegressor(
            max_iter=int(settings["max_iter"]),
            learning_rate=float(settings["learning_rate"]),
            max_leaf_nodes=int(settings["max_leaf_nodes"]),
            l2_regularization=float(settings["l2_regularization"]),
            random_state=seed)
    if name == "nearest_neighbor":
        return make_pipeline(
            StandardScaler(),
            KNeighborsRegressor(n_neighbors=int(settings["neighbors"]),
                                weights="distance"))
    if name == "quadratic_ridge":
        return make_pipeline(
            PolynomialFeatures(degree=2, include_bias=False),
            StandardScaler(), Ridge(alpha=float(settings["alpha"])))
    raise KeyError(name)


def _inner_scores(features: np.ndarray, target: np.ndarray, groups: np.ndarray,
                  config: Mapping[str, object], seed_offset: int) -> dict[str, float]:
    folds = min(int(config["validation"]["inner_group_folds"]), len(np.unique(groups)))
    splitter = GroupKFold(n_splits=folds)
    predictions = {name: np.empty_like(target) for name in LEARNER_NAMES}
    for fold, (train, test) in enumerate(splitter.split(features, target, groups)):
        for learner_index, name in enumerate(LEARNER_NAMES):
            model = learner(
                name, config,
                int(config["random_seed"]) + seed_offset + fold * 10 + learner_index)
            model.fit(features[train], target[train])
            predictions[name][test] = model.predict(features[test])
    return {name: float(np.mean(np.abs(prediction - target)))
            for name, prediction in predictions.items()}


def _select(scores: Mapping[str, float]) -> str:
    return min(LEARNER_NAMES, key=lambda name: (float(scores[name]), name))


def _target_metrics(actual: np.ndarray, predicted: np.ndarray,
                    names: tuple[str, ...]) -> dict:
    result = {}
    for index, name in enumerate(names):
        residual = predicted[:, index] - actual[:, index]
        result[name] = {
            "mae": float(np.mean(np.abs(residual))),
            "rmse": float(np.sqrt(np.mean(np.square(residual)))),
            "spearman": _rank(actual[:, index], predicted[:, index]),
        }
    return result


def _gate_metrics(actual_targets: np.ndarray, predicted_targets: np.ndarray) -> dict:
    actual = gate_log_ratios(actual_targets)
    predicted = gate_log_ratios(predicted_targets)
    residual = predicted - actual
    actual_worst = np.max(actual, axis=1)
    predicted_worst = np.max(predicted, axis=1)
    actual_pass = actual_worst <= 0.0
    predicted_pass = predicted_worst <= 0.0
    top = np.argsort(predicted_worst)
    boundary = {}
    actual_worst_ratio = np.exp(actual_worst)
    for factor in (1.0, 1.25, 1.5, 2.0, 3.0, 5.0, 10.0):
        mask = actual_worst_ratio <= factor
        boundary[str(factor)] = {
            "rows": int(np.sum(mask)),
            "mean_gate_mae": (float(np.mean(np.abs(residual[mask])))
                              if np.any(mask) else None),
            "worst_gate_spearman": (_rank(actual_worst[mask], predicted_worst[mask])
                                    if np.sum(mask) >= 3 else None),
        }
    return {
        "mean_mae": float(np.mean(np.abs(residual))),
        "mean_rmse": float(np.sqrt(np.mean(np.square(residual)))),
        "worst_gate_spearman": _rank(actual_worst, predicted_worst),
        "actual_passing": int(np.sum(actual_pass)),
        "predicted_passing": int(np.sum(predicted_pass)),
        "true_positive": int(np.sum(actual_pass & predicted_pass)),
        "false_positive": int(np.sum(~actual_pass & predicted_pass)),
        "passing_in_top_25": int(np.sum(actual_pass[top[:25]])),
        "passing_in_top_50": int(np.sum(actual_pass[top[:50]])),
        "passing_in_top_100": int(np.sum(actual_pass[top[:100]])),
        "boundary_regions": boundary,
    }


def nested_validate(dataset: SignedDataset, config: Mapping[str, object]) -> tuple[dict, dict]:
    features, targets, groups = dataset.features, dataset.targets, dataset.groups
    outer_folds = min(int(config["validation"]["outer_group_folds"]),
                      len(np.unique(groups)))
    splitter = GroupKFold(n_splits=outer_folds)
    selected_prediction = np.empty_like(targets)
    neighbor_prediction = np.empty_like(targets)
    selections: dict[str, list[dict]] = {name: [] for name in dataset.target_names}

    for outer_fold, (train, test) in enumerate(splitter.split(features, targets, groups)):
        for target_index, target_name in enumerate(dataset.target_names):
            scores = _inner_scores(
                features[train], targets[train, target_index], groups[train], config,
                seed_offset=outer_fold * 1000 + target_index * 100)
            selected_name = _select(scores)
            selected = learner(
                selected_name, config,
                int(config["random_seed"]) + outer_fold * 100 + target_index)
            selected.fit(features[train], targets[train, target_index])
            selected_prediction[test, target_index] = selected.predict(features[test])
            neighbor = learner(
                "nearest_neighbor", config,
                int(config["random_seed"]) + outer_fold * 100 + target_index + 50)
            neighbor.fit(features[train], targets[train, target_index])
            neighbor_prediction[test, target_index] = neighbor.predict(features[test])
            selections[target_name].append({
                "outer_fold": outer_fold,
                "held_out_groups": sorted(set(groups[test].tolist())),
                "selected": selected_name,
                "inner_mae": scores,
            })

    selected_target_metrics = _target_metrics(
        targets, selected_prediction, dataset.target_names)
    neighbor_target_metrics = _target_metrics(
        targets, neighbor_prediction, dataset.target_names)
    selected_gate_metrics = _gate_metrics(targets, selected_prediction)
    neighbor_gate_metrics = _gate_metrics(targets, neighbor_prediction)
    bars = config["exploratory_bars"]
    gate_ratio = (selected_gate_metrics["mean_mae"]
                  / neighbor_gate_metrics["mean_mae"])
    pressure_ranks = [selected_target_metrics[name]["spearman"]
                      for name in dataset.target_names[:3]]
    checks = {
        "gate_mae_improvement": gate_ratio <= float(
            bars["maximum_selected_to_neighbor_gate_mae_ratio"]),
        "worst_gate_ranking": selected_gate_metrics["worst_gate_spearman"] >= float(
            bars["minimum_worst_gate_spearman"]),
        "signed_pressure_ranking": min(pressure_ranks) >= float(
            bars["minimum_each_pressure_residual_spearman"]),
    }
    selection_counts = {
        target: dict(Counter(item["selected"] for item in records))
        for target, records in selections.items()
    }

    # Select one learner per target on all existing evidence for the persisted
    # experimental artifact. This model is not prospectively validated.
    fitted = {}
    full_selection = {}
    for target_index, target_name in enumerate(dataset.target_names):
        scores = _inner_scores(
            features, targets[:, target_index], groups, config,
            seed_offset=9000 + target_index * 100)
        selected_name = _select(scores)
        model = learner(
            selected_name, config, int(config["random_seed"]) + 10000 + target_index)
        model.fit(features, targets[:, target_index])
        fitted[target_name] = model
        full_selection[target_name] = {"selected": selected_name, "inner_mae": scores}

    selection_stability = {}
    for target_name in dataset.target_names:
        counts = selection_counts[target_name]
        outer_majority = sorted(counts, key=lambda name: (-counts[name], name))[0]
        full_name = full_selection[target_name]["selected"]
        selection_stability[target_name] = {
            "outer_majority": outer_majority,
            "full_data_selection": full_name,
            "consistent": outer_majority == full_name,
        }

    coverage = 0.90
    absolute_residual = np.abs(selected_prediction - targets)
    conformal_half_width = np.quantile(
        absolute_residual, coverage, axis=0, method="higher")
    report = {
        "schema_version": 1,
        "kind": "c35-tier-a-signed-surrogate-v2-nested-validation",
        "dataset_sha256": dataset.sha256,
        "rows": len(dataset.candidate_ids),
        "outer_group_folds": outer_folds,
        "selected_target_metrics": selected_target_metrics,
        "nearest_neighbor_target_metrics": neighbor_target_metrics,
        "selected_gate_metrics": selected_gate_metrics,
        "nearest_neighbor_gate_metrics": neighbor_gate_metrics,
        "selected_to_neighbor_gate_mae_ratio": float(gate_ratio),
        "selection_counts": selection_counts,
        "outer_fold_selections": selections,
        "full_data_selection": full_selection,
        "selection_stability": selection_stability,
        "cross_validated_conformal_half_width_90": {
            name: float(conformal_half_width[index])
            for index, name in enumerate(dataset.target_names)},
        "exploratory_checks": checks,
        "exploratory_bars_pass": all(checks.values()),
        "authorized_for_candidate_advice": False,
        "authorization_blocker": "no untouched prospective validation batch",
    }
    artifact = {
        "schema_version": 1,
        "kind": "c35-tier-a-signed-surrogate-v2-experimental-model",
        "models": fitted,
        "selection": full_selection,
        "feature_names": dataset.feature_names,
        "target_names": dataset.target_names,
        "bounds": dataset.bounds,
        "conformal_half_width_90": conformal_half_width,
        "dataset_sha256": dataset.sha256,
        "authorized_for_candidate_advice": False,
    }
    return report, artifact
