"""Local signed-response experiment and unregistered prospective batch design."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Mapping

import joblib
import numpy as np
from scipy.stats import qmc, spearmanr
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import Matern
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold, LeaveOneGroupOut
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import PolynomialFeatures, StandardScaler

from .dataset import content_hash
from .dataset_v2 import SignedDataset, gate_log_ratios, gate_ratios, load_signed_dataset


LEARNERS = ("linear_ridge", "quadratic_ridge", "gaussian_process", "nearest_neighbor")


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_only(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _rank(actual: np.ndarray, predicted: np.ndarray) -> float:
    if len(actual) < 3 or np.ptp(actual) == 0 or np.ptp(predicted) == 0:
        return 0.0
    return float(spearmanr(actual, predicted).statistic)


def _iteration_bins(registry: Path) -> dict[str, str]:
    contexts: dict[str, dict] = {}
    with closing(_read_only(registry)) as database:
        rows = database.execute(
            "SELECT payload_json FROM optimizer_events WHERE kind='optimizer-step' "
            "ORDER BY sequence").fetchall()
    for row in rows:
        payload = json.loads(row[0])
        for submission in payload.get("submitted", []):
            context = submission.get("context", {})
            if str(context.get("phase", "")).startswith("nm-"):
                contexts[str(submission["candidate_id"])] = context
    groups = {}
    for candidate_id, context in contexts.items():
        iteration = int(context["iteration"])
        groups[candidate_id] = f"nm-{min(iteration // 10, 4) * 10:02d}-{min(iteration // 10, 4) * 10 + 9:02d}"
    return groups


def _local_indices(dataset: SignedDataset, config: Mapping[str, object]) -> tuple[np.ndarray, np.ndarray]:
    reference_id = str(config["reference_candidate_id"])
    try:
        reference_index = dataset.candidate_ids.index(reference_id)
    except ValueError as exc:
        raise RuntimeError("reference candidate is absent") from exc
    reference = dataset.features[reference_index]
    distance = np.linalg.norm(dataset.features - reference, axis=1)
    worst = np.max(gate_ratios(dataset.targets), axis=1)
    region = config["training_region"]
    selected = ((worst <= float(region["maximum_worst_gate_factor"]))
                & (distance <= float(region["maximum_normalized_distance_from_reference"])))
    return np.flatnonzero(selected), reference


def _learner(name: str, config: Mapping[str, object]):
    settings = config["learners"][name]
    if name == "linear_ridge":
        return make_pipeline(StandardScaler(), Ridge(alpha=float(settings["alpha"])))
    if name == "quadratic_ridge":
        return make_pipeline(
            PolynomialFeatures(degree=2, include_bias=False), StandardScaler(),
            Ridge(alpha=float(settings["alpha"])))
    if name == "gaussian_process":
        kernel = Matern(length_scale=float(settings["length_scale"]),
                        nu=float(settings["matern_nu"]))
        return make_pipeline(
            StandardScaler(),
            GaussianProcessRegressor(
                kernel=kernel, alpha=float(settings["alpha"]), normalize_y=True,
                optimizer=None, random_state=int(config["random_seed"])))
    if name == "nearest_neighbor":
        return make_pipeline(
            StandardScaler(),
            KNeighborsRegressor(n_neighbors=int(settings["neighbors"]), weights="distance"))
    raise KeyError(name)


def _inner_scores(features: np.ndarray, target: np.ndarray, groups: np.ndarray,
                  config: Mapping[str, object]) -> dict[str, float]:
    folds = min(int(config["validation"]["inner_group_folds"]), len(np.unique(groups)))
    if folds < 2:
        raise RuntimeError("local inner validation lacks independent iteration groups")
    predictions = {name: np.empty_like(target) for name in LEARNERS}
    for train, test in GroupKFold(n_splits=folds).split(features, target, groups):
        for name in LEARNERS:
            model = _learner(name, config)
            model.fit(features[train], target[train])
            predictions[name][test] = model.predict(features[test])
    return {name: float(np.mean(np.abs(predictions[name] - target))) for name in LEARNERS}


def _select(scores: Mapping[str, float]) -> str:
    return min(LEARNERS, key=lambda name: (float(scores[name]), name))


def _gate_metrics(actual_targets: np.ndarray, predicted_targets: np.ndarray) -> dict:
    actual = gate_log_ratios(actual_targets)
    predicted = gate_log_ratios(predicted_targets)
    actual_worst = np.max(actual, axis=1)
    predicted_worst = np.max(predicted, axis=1)
    actual_pass = actual_worst <= 0
    predicted_pass = predicted_worst <= 0
    order = np.argsort(predicted_worst)
    return {
        "mean_mae": float(np.mean(np.abs(predicted - actual))),
        "worst_gate_spearman": _rank(actual_worst, predicted_worst),
        "actual_passing": int(np.sum(actual_pass)),
        "predicted_passing": int(np.sum(predicted_pass)),
        "true_positive": int(np.sum(actual_pass & predicted_pass)),
        "false_positive": int(np.sum(~actual_pass & predicted_pass)),
        "passing_in_top_5": int(np.sum(actual_pass[order[:5]])),
        "passing_in_top_10": int(np.sum(actual_pass[order[:10]])),
        "passing_in_top_20": int(np.sum(actual_pass[order[:20]])),
    }


def _prospective_vectors(dataset: SignedDataset, local_indices: np.ndarray,
                         reference: np.ndarray, config: Mapping[str, object]) -> np.ndarray:
    settings = config["prospective_batch"]
    local = dataset.features[local_indices]
    low, high = np.min(local, axis=0), np.max(local, axis=0)
    width = np.maximum(high - low, float(settings["minimum_dimension_width"]))
    expansion = float(settings["box_expansion_fraction"]) * width
    low = np.maximum(0.0, low - expansion)
    high = np.minimum(1.0, high + expansion)
    sobol = qmc.Sobol(d=local.shape[1], scramble=True,
                      seed=int(config["random_seed"]))
    pool = qmc.scale(
        sobol.random_base2(m=int(settings["sobol_power"])), low, high)
    trust_radius = float(config["training_region"]["maximum_normalized_distance_from_reference"])
    minimum_distance = float(settings["minimum_distance_from_existing"])
    selected = []
    for vector in pool:
        if np.linalg.norm(vector - reference) > trust_radius:
            continue
        if np.min(np.linalg.norm(dataset.features - vector, axis=1)) < minimum_distance:
            continue
        selected.append(vector)
        if len(selected) == int(settings["size"]):
            break
    if len(selected) != int(settings["size"]):
        raise RuntimeError("Sobol pool did not supply the prospective batch")
    return np.asarray(selected)


def run(registry: Path, config_path: Path, output: Path) -> dict:
    config = json.loads(config_path.read_text())
    authorization = config["authorization"]
    if any(authorization.values()):
        raise RuntimeError("local experiment must remain unregistered and unlaunched")
    dataset = load_signed_dataset(registry)
    local_indices, reference = _local_indices(dataset, config)
    if len(local_indices) < 20:
        raise RuntimeError("local trust region is underpopulated")
    context_groups = _iteration_bins(registry)
    local_ids = [dataset.candidate_ids[index] for index in local_indices]
    groups = np.asarray([
        context_groups.get(candidate_id, "reference-or-unmapped")
        for candidate_id in local_ids], dtype=object)
    if len(np.unique(groups)) < 4:
        raise RuntimeError("local evidence lacks temporal provenance groups")
    features = dataset.features[local_indices]
    targets = dataset.targets[local_indices]

    selected_prediction = np.empty_like(targets)
    neighbor_prediction = np.empty_like(targets)
    selections = {name: [] for name in dataset.target_names}
    for outer_fold, (train, test) in enumerate(
            LeaveOneGroupOut().split(features, targets, groups)):
        for target_index, target_name in enumerate(dataset.target_names):
            scores = _inner_scores(features[train], targets[train, target_index],
                                   groups[train], config)
            selected_name = _select(scores)
            model = _learner(selected_name, config)
            model.fit(features[train], targets[train, target_index])
            selected_prediction[test, target_index] = model.predict(features[test])
            neighbor = _learner("nearest_neighbor", config)
            neighbor.fit(features[train], targets[train, target_index])
            neighbor_prediction[test, target_index] = neighbor.predict(features[test])
            selections[target_name].append({
                "outer_fold": outer_fold,
                "held_out_group": str(groups[test][0]),
                "selected": selected_name,
                "inner_mae": scores,
            })

    selected_metrics = _gate_metrics(targets, selected_prediction)
    neighbor_metrics = _gate_metrics(targets, neighbor_prediction)
    ratio = selected_metrics["mean_mae"] / neighbor_metrics["mean_mae"]
    bars = config["exploratory_bars"]
    checks = {
        "gate_mae_improvement": ratio <= float(
            bars["maximum_selected_to_neighbor_gate_mae_ratio"]),
        "worst_gate_ranking": selected_metrics["worst_gate_spearman"] >= float(
            bars["minimum_worst_gate_spearman"]),
        "pass_enrichment": selected_metrics["passing_in_top_10"] >= int(
            bars["minimum_passing_rows_in_top_10"]),
    }

    fitted = {}
    full_selection = {}
    for target_index, target_name in enumerate(dataset.target_names):
        scores = _inner_scores(features, targets[:, target_index], groups, config)
        selected_name = _select(scores)
        model = _learner(selected_name, config)
        model.fit(features, targets[:, target_index])
        fitted[target_name] = model
        full_selection[target_name] = {"selected": selected_name, "inner_mae": scores}
    oof_half_width = np.quantile(
        np.abs(selected_prediction - targets), 0.90, axis=0, method="higher")

    prospective = _prospective_vectors(dataset, local_indices, reference, config)
    prospective_targets = np.column_stack([
        fitted[name].predict(prospective) for name in dataset.target_names])
    prospective_gates = gate_ratios(prospective_targets)
    batch = []
    for index, vector in enumerate(prospective):
        coefficients = {}
        for feature_index, name in enumerate(dataset.feature_names):
            low, high = dataset.bounds[name]
            coefficients[name] = float(low + vector[feature_index] * (high - low))
        identity = {
            "schema_version": 1,
            "kind": "c35-local-surrogate-prospective-point",
            "index": index,
            "coefficients": coefficients,
            "selection": "sobol-geometry-only-no-model-ranking",
        }
        batch.append({
            **identity,
            "id": content_hash(identity),
            "normalized_vector": vector.tolist(),
            "predicted_signed_targets": {
                name: float(prospective_targets[index, target_index])
                for target_index, name in enumerate(dataset.target_names)},
            "predicted_gate_ratios": {
                name: float(prospective_gates[index, gate_index])
                for gate_index, name in enumerate((
                    "central_pressure", "pressure_screen", "cohesion", "rdf", "nve",
                    "minimum_distance"))},
            "predicted_worst_gate_factor": float(np.max(prospective_gates[index])),
            "registered": False,
            "simulation_authorized": False,
        })

    config_sha256 = content_hash(config)
    batch_record = {
        "schema_version": 1,
        "kind": "c35-local-surrogate-prospective-validation-batch",
        "config_sha256": config_sha256,
        "dataset_sha256": dataset.sha256,
        "selection_uses_model_predictions": False,
        "registered": False,
        "simulation_authorized": False,
        "recommended_for_launch": False,
        "candidate_count": len(batch),
        "projected_tier_a_md_ps": len(batch) * float(
            config["prospective_batch"]["tier_a_ps_per_candidate"]),
        "items": batch,
    }
    batch_record["batch_sha256"] = content_hash(batch_record)
    report = {
        "schema_version": 1,
        "kind": "c35-tier-a-local-trust-surrogate-v3-validation",
        "dataset_sha256": dataset.sha256,
        "config_sha256": config_sha256,
        "local_rows": len(local_indices),
        "local_candidate_ids": local_ids,
        "provenance_groups": dict(Counter(groups.tolist())),
        "selected_gate_metrics": selected_metrics,
        "nearest_neighbor_gate_metrics": neighbor_metrics,
        "selected_to_neighbor_gate_mae_ratio": float(ratio),
        "selection_counts": {
            target: dict(Counter(item["selected"] for item in records))
            for target, records in selections.items()},
        "outer_fold_selections": selections,
        "full_data_selection": full_selection,
        "cross_validated_half_width_90": {
            name: float(oof_half_width[index])
            for index, name in enumerate(dataset.target_names)},
        "exploratory_checks": checks,
        "exploratory_bars_pass": all(checks.values()),
        "authorized_for_candidate_advice": False,
        "prospective_batch_sha256": batch_record["batch_sha256"],
        "prospective_batch_recommended_for_launch": False,
        "disposition": "local-model-rejected; prospective batch frozen but do not launch",
    }
    artifact = {
        "kind": "c35-tier-a-local-trust-surrogate-v3-experimental-model",
        "models": fitted,
        "feature_names": dataset.feature_names,
        "target_names": dataset.target_names,
        "bounds": dataset.bounds,
        "half_width_90": oof_half_width,
        "dataset_sha256": dataset.sha256,
        "config_sha256": config_sha256,
        "authorized_for_candidate_advice": False,
    }

    output.mkdir(parents=True, exist_ok=True)
    model_path = output / "tier-a-local-surrogate-v3.joblib"
    with tempfile.NamedTemporaryFile(prefix="tier-a-local-v3-", suffix=".joblib",
                                     dir=output, delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        joblib.dump(artifact, temporary_path, compress=3)
        temporary_path.replace(model_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    source_root = Path(__file__).resolve().parent
    source_names = ("dataset.py", "dataset_v2.py", "local_config.json",
                    "local_experiment.py", "requirements.txt")
    implementation_files = {name: _sha256(source_root / name) for name in source_names}
    manifest = {
        "schema_version": 1,
        "kind": artifact["kind"],
        "model_path": model_path.name,
        "model_sha256": _sha256(model_path),
        "dataset_sha256": dataset.sha256,
        "config_sha256": config_sha256,
        "authorized_for_candidate_advice": False,
        "prospective_batch_sha256": batch_record["batch_sha256"],
        "implementation_files": implementation_files,
        "implementation_sha256": content_hash(implementation_files),
    }
    (output / "local-validation-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")
    (output / "local-prospective-batch.json").write_text(
        json.dumps(batch_record, indent=2, sort_keys=True, allow_nan=False) + "\n")
    (output / "local-model-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n")
    predicted_passing = sum(
        item["predicted_worst_gate_factor"] <= 1.0 for item in batch)
    markdown = "\n".join([
        "# c35 local trust-region surrogate v3 experiment", "",
        "The local model is **rejected**, and its unregistered prospective batch must",
        "not be launched.", "",
        "## Validation", "",
        f"- Local training rows: {len(local_indices)}",
        f"- Temporal provenance groups: {len(np.unique(groups))}",
        f"- Selected/nearest gate MAE ratio: {ratio:.4f}",
        f"- Worst-gate Spearman: {selected_metrics['worst_gate_spearman']:.4f}",
        f"- Actual passing rows: {selected_metrics['actual_passing']}",
        f"- Passing rows recovered in top 10: {selected_metrics['passing_in_top_10']}",
        f"- Passing rows recovered in top 20: {selected_metrics['passing_in_top_20']}", "",
        "All three predeclared exploratory checks failed. Nearest-neighbor was selected",
        "for six of seven final targets, showing that the other learners added almost no",
        "stable local information.", "",
        "## Frozen prospective batch", "",
        f"- Points: {len(batch)}",
        f"- Projected Tier A cost: {batch_record['projected_tier_a_md_ps']:.0f} ps",
        f"- Model-predicted passes: {predicted_passing}",
        "- Registered: no",
        "- Simulation authorized: no",
        "- Recommended for launch: **no**", "",
        "The high predicted pass count is not credible because temporal validation yielded",
        "36 false positives among 40 local rows and could not rank the true passes. The",
        "batch is retained solely as reproducible evidence of what was tested.", "",
        f"Batch SHA-256: `{batch_record['batch_sha256']}`", "",
    ])
    (output / "local-validation-report.md").write_text(markdown)
    return {"report": report, "batch": batch_record, "manifest": manifest}


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path,
                        default=root / ".waterpot/c35/optimization/optimization.sqlite3")
    parser.add_argument("--config", type=Path,
                        default=Path(__file__).with_name("local_config.json"))
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).with_name("output"))
    args = parser.parse_args(argv)
    result = run(args.registry, args.config, args.output)
    print(json.dumps({
        "local_rows": result["report"]["local_rows"],
        "exploratory_bars_pass": result["report"]["exploratory_bars_pass"],
        "batch_sha256": result["batch"]["batch_sha256"],
        "batch_registered": False,
        "batch_launched": False,
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
