"""Uncertainty-aware tree ensemble for continuous gate residuals."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor

from .dataset import Dataset, inverse_target


def forest_from_config(config: Mapping[str, object], *, seed_offset: int = 0) -> ExtraTreesRegressor:
    settings = dict(config["model"])
    raw_max_samples = settings["max_samples"]
    if raw_max_samples is None or isinstance(raw_max_samples, int):
        max_samples = raw_max_samples
    else:
        max_samples = float(raw_max_samples)
    return ExtraTreesRegressor(
        n_estimators=int(settings["n_estimators"]),
        min_samples_leaf=int(settings["min_samples_leaf"]),
        max_features=float(settings["max_features"]),
        bootstrap=bool(settings["bootstrap"]),
        max_samples=max_samples,
        n_jobs=int(settings["n_jobs"]),
        random_state=int(config["random_seed"]) + int(seed_offset),
    )


def ensemble_prediction(forest: ExtraTreesRegressor, features: np.ndarray,
                        standard_deviation_floor: float) -> tuple[np.ndarray, np.ndarray]:
    features = np.asarray(features, dtype=float)
    members = np.asarray([tree.predict(features) for tree in forest.estimators_])
    mean = np.mean(members, axis=0)
    deviation = np.std(members, axis=0, ddof=1)
    return mean, np.maximum(deviation, float(standard_deviation_floor))


@dataclass
class SurrogateModel:
    forest: ExtraTreesRegressor
    feature_names: tuple[str, ...]
    target_names: tuple[str, ...]
    bounds: dict[str, tuple[float, float]]
    conformal_multipliers: np.ndarray
    standard_deviation_floor: float
    dataset_sha256: str
    config_sha256: str
    accepted_for_candidate_advice: bool

    @classmethod
    def fit(cls, dataset: Dataset, config: Mapping[str, object], *,
            conformal_multipliers: np.ndarray, config_sha256: str,
            accepted_for_candidate_advice: bool) -> "SurrogateModel":
        forest = forest_from_config(config)
        forest.fit(dataset.features, dataset.targets)
        multipliers = np.asarray(conformal_multipliers, dtype=float)
        if multipliers.shape != (len(dataset.target_names),):
            raise ValueError("one conformal multiplier is required per target")
        return cls(
            forest=forest,
            feature_names=dataset.feature_names,
            target_names=dataset.target_names,
            bounds=dataset.bounds,
            conformal_multipliers=multipliers,
            standard_deviation_floor=float(config["uncertainty"]["standard_deviation_floor"]),
            dataset_sha256=dataset.sha256,
            config_sha256=config_sha256,
            accepted_for_candidate_advice=bool(accepted_for_candidate_advice),
        )

    def _vector(self, coefficients: Mapping[str, float]) -> np.ndarray:
        unknown = sorted(set(coefficients) - set(self.feature_names))
        missing = sorted(set(self.feature_names) - set(coefficients))
        if unknown or missing:
            raise ValueError(f"coefficient keys mismatch; missing={missing}, unknown={unknown}")
        vector = []
        for name in self.feature_names:
            low, high = self.bounds[name]
            value = float(coefficients[name])
            if not np.isfinite(value) or value < low or value > high:
                raise ValueError(f"{name} is outside the frozen bounds")
            vector.append((value - low) / (high - low))
        return np.asarray([vector], dtype=float)

    def predict_transformed(self, features: np.ndarray) -> dict[str, np.ndarray]:
        mean, deviation = ensemble_prediction(
            self.forest, features, self.standard_deviation_floor)
        radius = deviation * self.conformal_multipliers
        return {"mean": mean, "standard_deviation": deviation,
                "lower": mean - radius, "upper": mean + radius}

    def predict_coefficients(self, coefficients: Mapping[str, float]) -> dict:
        prediction = self.predict_transformed(self._vector(coefficients))
        properties = {}
        for index, name in enumerate(self.target_names):
            mean = float(prediction["mean"][0, index])
            low = float(prediction["lower"][0, index])
            high = float(prediction["upper"][0, index])
            raw_low = inverse_target(name, low)
            raw_high = inverse_target(name, high)
            if raw_low > raw_high:
                raw_low, raw_high = raw_high, raw_low
            properties[name] = {
                "transformed_gate_residual": mean,
                "predicted_value": inverse_target(name, mean),
                "interval": [raw_low, raw_high],
                "predicted_pass": mean <= 0.0,
                "conservative_pass": high <= 0.0,
            }
        return {
            "dataset_sha256": self.dataset_sha256,
            "config_sha256": self.config_sha256,
            "properties": properties,
            "all_mean_predictions_pass": all(
                item["predicted_pass"] for item in properties.values()),
            "all_conservative_predictions_pass": all(
                item["conservative_pass"] for item in properties.values()),
            "accepted_for_candidate_advice": self.accepted_for_candidate_advice,
            "advisory_only": True,
        }
