from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np

from surrogate.dataset import TARGETS, inverse_target, load_dataset, transform_target
from surrogate.dataset_v2 import TARGETS_V2, gate_ratios
from surrogate.error_analysis import _rank
from surrogate.model import ensemble_prediction, forest_from_config


def _fixture(path: Path) -> None:
    freeze = {
        "active_directions": ["x"],
        "active_bounds": {"x": [0.0, 10.0]},
        "baseline": {"x": 5.0},
    }
    values = {
        "central_pressure_abs_error_bar": 75.0,
        "pressure_screen_relative_to_c34": 1.25,
        "cohesion_relative_error": 0.05,
        "rdf_rmse": 0.16,
        "nve_range_kj_mol_bead": 0.002,
        "minimum_pair_distance_A": 1.5,
    }
    with sqlite3.connect(path) as database:
        database.executescript("""
        CREATE TABLE optimization_workflows(freeze_json TEXT, updated_at TEXT);
        CREATE TABLE candidates(id TEXT PRIMARY KEY, record_json TEXT);
        CREATE TABLE evaluations(candidate_id TEXT, generation INTEGER, status TEXT,
          record_json TEXT, tier TEXT, phase TEXT, created_at TEXT);
        """)
        database.execute("INSERT INTO optimization_workflows VALUES (?,?)",
                         (json.dumps(freeze), "2026-01-01"))
        for index, value in enumerate((2.0, 8.0)):
            identifier = f"candidate-{index}"
            database.execute("INSERT INTO candidates VALUES (?,?)", (
                identifier, json.dumps({"coefficients": {"x": value}})))
            database.execute("INSERT INTO evaluations VALUES (?,?,?,?,?,?,?)", (
                identifier, index, "passed", json.dumps({"metrics": {"values": values}}),
                "A", "coefficients", f"2026-01-0{index + 1}"))


def test_gate_transform_round_trip():
    boundaries = [75.0, 1.25, 0.05, 0.16, 0.002, 1.5]
    for name, value in zip(TARGETS, boundaries):
        transformed = transform_target(name, value)
        assert transformed == 0.0
        assert inverse_target(name, transformed) == value


def test_loader_is_read_only_and_deterministic(tmp_path):
    registry = tmp_path / "registry.sqlite3"
    _fixture(registry)
    before = hashlib.sha256(registry.read_bytes()).hexdigest()
    first = load_dataset(registry)
    second = load_dataset(registry)
    after = hashlib.sha256(registry.read_bytes()).hexdigest()
    assert before == after
    assert first.sha256 == second.sha256
    assert first.features.tolist() == [[0.2], [0.8]]
    assert np.all(first.targets == 0.0)


def test_forest_predictions_are_deterministic():
    config = {
        "random_seed": 17,
        "model": {"n_estimators": 16, "min_samples_leaf": 1,
                  "max_features": 1.0, "bootstrap": True,
                  "max_samples": None, "n_jobs": 1},
    }
    features = np.asarray([[0.0], [0.3], [0.7], [1.0]])
    targets = np.column_stack((features[:, 0], features[:, 0] ** 2))
    first = forest_from_config(config)
    second = forest_from_config(config)
    first.fit(features, targets)
    second.fit(features, targets)
    first_mean, first_std = ensemble_prediction(first, features, 0.01)
    second_mean, second_std = ensemble_prediction(second, features, 0.01)
    assert np.array_equal(first_mean, second_mean)
    assert np.array_equal(first_std, second_std)


def test_constant_prediction_has_no_rank_information():
    assert _rank(np.asarray([1.0, 2.0, 3.0]), np.ones(3)) == 0.0


def test_signed_targets_reconstruct_frozen_gate_ratios():
    targets = np.zeros((1, len(TARGETS_V2)))
    targets[0, 0] = 0.2
    targets[0, 1] = -0.4
    targets[0, 2] = 0.6
    targets[0, 3] = -0.5
    targets[0, 4:] = np.log([0.8, 0.7, 0.6])
    ratios = gate_ratios(targets)[0]
    expected_screen = np.sqrt(np.mean(np.square([15.0, -30.0, 45.0]))) / (37.907364478481796 * 1.25)
    assert np.allclose(ratios, [0.4, expected_screen, 0.5, 0.8, 0.7, 0.6])


def test_local_prospective_batch_is_fail_closed():
    path = Path(__file__).resolve().parents[1] / "output/local-prospective-batch.json"
    if not path.exists():
        return
    batch = json.loads(path.read_text())
    assert batch["registered"] is False
    assert batch["simulation_authorized"] is False
    assert batch["recommended_for_launch"] is False
    assert len({item["id"] for item in batch["items"]}) == batch["candidate_count"]
