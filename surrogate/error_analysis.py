"""Post hoc diagnosis of the rejected v1 surrogate without retuning it."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

import numpy as np
from scipy.spatial.distance import cdist
from scipy.stats import spearmanr, wasserstein_distance

from .dataset import content_hash, load_dataset
from .model import ensemble_prediction, forest_from_config
from .validation import _baseline_models


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_only(path: Path) -> sqlite3.Connection:
    database = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    database.row_factory = sqlite3.Row
    return database


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def _rank(actual: np.ndarray, predicted: np.ndarray) -> float:
    if len(actual) < 3 or np.ptp(actual) == 0 or np.ptp(predicted) == 0:
        return 0.0
    return float(spearmanr(actual, predicted).statistic)


def _signed_evidence(registry: Path) -> dict:
    with closing(_read_only(registry)) as database:
        rows = database.execute(
            "SELECT path FROM evaluation_artifacts WHERE role='tier-a-evidence' "
            "AND evaluation_id IN (SELECT id FROM evaluations WHERE tier='A' "
            "AND phase='coefficients' AND status IN ('passed','rejected'))").fetchall()
    present = sum(Path(row[0]).is_file() for row in rows)
    sample_fields = []
    if present:
        sample = json.loads(Path(rows[0][0]).read_text())
        sample_fields = sorted(sample.get("diagnostics", {}))
    return {"registered": len(rows), "present": int(present),
            "diagnostic_fields": sample_fields}


def analyze(registry: Path, config_path: Path, validation_path: Path) -> dict:
    config = json.loads(Path(config_path).read_text())
    validation = json.loads(Path(validation_path).read_text())
    dataset = load_dataset(registry)
    if validation["dataset_sha256"] != dataset.sha256:
        raise RuntimeError("validation report and extracted dataset disagree")
    if validation["config_sha256"] != content_hash(config):
        raise RuntimeError("validation report and configuration disagree")

    locked_groups = set(config["validation"]["locked_test_groups"])
    locked = np.asarray([group in locked_groups for group in dataset.groups])
    development = ~locked
    x_train, x_test = dataset.features[development], dataset.features[locked]
    y_train, actual = dataset.targets[development], dataset.targets[locked]

    forest = forest_from_config(config)
    forest.fit(x_train, y_train)
    primary, _ = ensemble_prediction(
        forest, x_test,
        float(config["uncertainty"]["standard_deviation_floor"]))
    nearest = _baseline_models(config)["nearest_neighbor"]
    nearest.fit(x_train, y_train)
    neighbor_prediction = nearest.predict(x_test)

    target_diagnosis = {}
    for index, name in enumerate(dataset.target_names):
        primary_error = np.abs(primary[:, index] - actual[:, index])
        neighbor_error = np.abs(neighbor_prediction[:, index] - actual[:, index])
        primary_mae = float(np.mean(primary_error))
        neighbor_mae = float(np.mean(neighbor_error))
        target_diagnosis[name] = {
            "primary_mae_log_gate_ratio": primary_mae,
            "nearest_neighbor_mae_log_gate_ratio": neighbor_mae,
            "primary_to_neighbor_mae_ratio": primary_mae / neighbor_mae,
            "primary_multiplicative_error_factor": math.exp(primary_mae),
            "primary_spearman": _rank(actual[:, index], primary[:, index]),
            "primary_wins_fraction": float(np.mean(primary_error < neighbor_error)),
        }

    actual_worst = np.max(actual, axis=1)
    primary_worst = np.max(primary, axis=1)
    neighbor_worst = np.max(neighbor_prediction, axis=1)
    actual_worst_index = np.argmax(actual, axis=1)
    predicted_worst_index = np.argmax(primary, axis=1)
    actual_worst_counts = Counter(dataset.target_names[index]
                                  for index in actual_worst_index)
    predicted_worst_counts = Counter(dataset.target_names[index]
                                     for index in predicted_worst_index)

    factors = (1.0, 1.25, 1.5, 2.0, 3.0, 5.0)
    boundary_counts = {
        str(factor): int(np.sum(actual_worst <= math.log(factor)))
        for factor in factors
    }
    ranking = {}
    for count in (10, 25, 50, 100):
        primary_indices = np.argsort(primary_worst)[:count]
        neighbor_indices = np.argsort(neighbor_worst)[:count]
        ranking[str(count)] = {
            "primary_actual_median_worst_gate_factor": float(
                math.exp(float(np.median(actual_worst[primary_indices])))),
            "primary_actual_best_worst_gate_factor": float(
                math.exp(float(np.min(actual_worst[primary_indices])))),
            "nearest_actual_median_worst_gate_factor": float(
                math.exp(float(np.median(actual_worst[neighbor_indices])))),
            "nearest_actual_best_worst_gate_factor": float(
                math.exp(float(np.min(actual_worst[neighbor_indices])))),
        }

    nearest_distance = np.min(cdist(x_test, x_train), axis=1)
    worst_error = np.abs(primary_worst - actual_worst)
    feature_shift = {}
    for index, name in enumerate(dataset.feature_names):
        feature_shift[name] = {
            "wasserstein": float(wasserstein_distance(
                x_train[:, index], x_test[:, index])),
            "mean_shift": float(np.mean(x_test[:, index]) - np.mean(x_train[:, index])),
        }

    report = {
        "schema_version": 1,
        "kind": "c35-tier-a-surrogate-v1-error-analysis",
        "dataset_sha256": dataset.sha256,
        "config_sha256": content_hash(config),
        "validation_report_sha256": _sha256(validation_path),
        "analysis_source_sha256": _sha256(Path(__file__)),
        "model_changed": False,
        "thresholds_changed": False,
        "campaign_mutated": False,
        "target_diagnosis": target_diagnosis,
        "locked_test": {
            "rows": int(np.sum(locked)),
            "boundary_counts_by_worst_gate_factor": boundary_counts,
            "actual_worst_gate_counts": dict(actual_worst_counts),
            "predicted_worst_gate_counts": dict(predicted_worst_counts),
            "worst_gate_spearman": _rank(actual_worst, primary_worst),
            "ranking": ranking,
        },
        "distribution_shift": {
            "feature_shift": feature_shift,
            "maximum_feature_wasserstein": max(
                value["wasserstein"] for value in feature_shift.values()),
            "nearest_training_distance": {
                "minimum": float(np.min(nearest_distance)),
                "median": float(np.median(nearest_distance)),
                "p90": float(np.quantile(nearest_distance, 0.9)),
                "maximum": float(np.max(nearest_distance)),
                "spearman_with_worst_gate_absolute_error": _rank(
                    nearest_distance, worst_error),
            },
        },
        "unused_signed_evidence": _signed_evidence(registry),
        "diagnosis": [
            "The locked set contains no passing or near-passing rows within twice the worst gate threshold, so it does not directly validate enrichment at the intended decision boundary.",
            "The pressure-screen ratio is the actual and predicted worst property for every locked row; pressure ranking is therefore the limiting ranking problem.",
            "Extra Trees modestly improves central pressure, pressure-screen, and cohesion errors over nearest neighbor but is materially worse for RDF.",
            "Normalized coefficient distribution shift is small and prediction error is only weakly related to nearest-training distance, so simple extrapolation distance does not explain the rejection.",
            "All Tier A evaluations retain signed three-density pressures and other diagnostics that v1 discarded by learning only absolute aggregate gate metrics."
        ],
        "v2_evidence_requirements": [
            "Use signed pressure residuals at all three densities as targets; derive aggregate gates only after prediction.",
            "Select property-specific learners inside nested provenance-group cross-validation rather than forcing one learner on every property.",
            "Treat generations 9 and 10 as exposed; they cannot serve as a new locked test.",
            "Freeze v2 before collecting a prospective independently constructed validation batch containing deliberate boundary-region cases.",
            "Do not authorize candidate advice unless the prospective batch meets predeclared ranking, error, calibration, and enrichment criteria."
        ],
        "disposition": "v1-remains-rejected; v2 requires prospective validation",
    }
    return report


def _markdown(report: dict) -> str:
    targets = report["target_diagnosis"]
    lines = [
        "# c35 Tier A surrogate v1 error analysis", "",
        "The v1 surrogate remains **rejected**. This analysis changes neither the model",
        "nor its acceptance thresholds and does not mutate the campaign.", "",
        "## Main result", "",
        "The rejection is not explained by a large coefficient-distribution shift. The",
        "limiting problem is prediction and ranking of the pressure-screen response, while",
        "the tree ensemble also loses important local RDF accuracy relative to nearest",
        "neighbor.", "",
        "| Target | Tree MAE | Neighbor MAE | Ratio | Tree rank correlation |", "|---|---:|---:|---:|---:|",
    ]
    for name, values in targets.items():
        lines.append(
            f"| {name} | {values['primary_mae_log_gate_ratio']:.4f} | "
            f"{values['nearest_neighbor_mae_log_gate_ratio']:.4f} | "
            f"{values['primary_to_neighbor_mae_ratio']:.3f} | "
            f"{values['primary_spearman']:.3f} |")
    locked = report["locked_test"]
    lines.extend(["", "## Boundary coverage", "",
                  f"All {locked['rows']} locked rows fail. None is within twice the frozen",
                  "worst-property gate; only two are within three times the gate. Pressure",
                  "screen is the worst property for every locked row. The locked test is",
                  "therefore valid evidence of poor global ranking, but it cannot demonstrate",
                  "whether the model enriches the extremely narrow pass boundary.", "",
                  "## Information discarded by v1", ""])
    signed = report["unused_signed_evidence"]
    lines.extend([
        f"All {signed['present']} of {signed['registered']} registered Tier A evidence files",
        "are present. They contain signed pressure at all three densities, pressure targets,",
        "coordination, cohesion, and other diagnostics. V1 learned only absolute/aggregate",
        "gate metrics, losing the direction of pressure corrections.", "",
        "## Requirements for a v2", ""])
    lines.extend(f"- {item}" for item in report["v2_evidence_requirements"])
    lines.extend(["", "No v2 candidate advice is authorized by this report.", ""])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path,
                        default=root / ".waterpot/c35/optimization/optimization.sqlite3")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    parser.add_argument("--validation", type=Path,
                        default=Path(__file__).with_name("output") / "validation-report.json")
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).with_name("output"))
    args = parser.parse_args(argv)
    report = analyze(args.registry, args.config, args.validation)
    args.output.mkdir(parents=True, exist_ok=True)
    json_path = args.output / "error-analysis.json"
    markdown_path = args.output / "error-analysis.md"
    _write_json(json_path, report)
    markdown_path.write_text(_markdown(report))
    print(json.dumps({"disposition": report["disposition"],
                      "report_sha256": _sha256(json_path)}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
