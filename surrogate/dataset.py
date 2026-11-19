"""Deterministic, read-only extraction of coefficient Tier A evidence."""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np


TARGETS = (
    "central_pressure_abs_error_bar",
    "pressure_screen_relative_to_c34",
    "cohesion_relative_error",
    "rdf_rmse",
    "nve_range_kj_mol_bead",
    "minimum_pair_distance_A",
)

# Every transformed target passes when it is <= 0.  The distance target is
# inverted because values above its lower bound pass.
GATES = {
    "central_pressure_abs_error_bar": (75.0, "maximum"),
    "pressure_screen_relative_to_c34": (1.25, "maximum"),
    "cohesion_relative_error": (0.05, "maximum"),
    "rdf_rmse": (0.16, "maximum"),
    "nve_range_kj_mol_bead": (0.002, "maximum"),
    "minimum_pair_distance_A": (1.5, "minimum"),
}


def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def content_hash(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def transform_target(name: str, value: float) -> float:
    threshold, direction = GATES[name]
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be positive and finite")
    ratio = value / threshold if direction == "maximum" else threshold / value
    return math.log(ratio)


def inverse_target(name: str, transformed: float) -> float:
    threshold, direction = GATES[name]
    ratio = math.exp(float(transformed))
    return threshold * ratio if direction == "maximum" else threshold / ratio


@dataclass(frozen=True)
class Dataset:
    candidate_ids: tuple[str, ...]
    features: np.ndarray
    targets: np.ndarray
    groups: np.ndarray
    feature_names: tuple[str, ...]
    target_names: tuple[str, ...]
    bounds: dict[str, tuple[float, float]]
    raw_records: tuple[dict, ...]
    sha256: str

    def manifest(self) -> dict:
        counts: dict[str, int] = {}
        for group in self.groups.tolist():
            counts[str(group)] = counts.get(str(group), 0) + 1
        passing = int(np.sum(np.max(self.targets, axis=1) <= 0.0))
        return {
            "schema_version": 1,
            "kind": "c35-tier-a-surrogate-dataset",
            "sha256": self.sha256,
            "rows": len(self.candidate_ids),
            "features": list(self.feature_names),
            "targets": list(self.target_names),
            "bounds": {name: list(self.bounds[name]) for name in self.feature_names},
            "gates": {name: {"value": GATES[name][0], "direction": GATES[name][1]}
                      for name in self.target_names},
            "groups": counts,
            "fully_passing_rows": passing,
            "transform": "natural-log gate ratio; pass when every target <= 0",
        }


def _connect_read_only(path: Path) -> sqlite3.Connection:
    resolved = Path(path).resolve()
    connection = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _mean(values: Iterable[float]) -> float:
    values = list(values)
    if not values:
        raise ValueError("cannot average an empty collection")
    return math.fsum(values) / len(values)


def load_dataset(registry_path: Path) -> Dataset:
    """Load immutable Tier A coefficient evidence without modifying SQLite."""
    with closing(_connect_read_only(registry_path)) as database:
        workflow = database.execute(
            "SELECT freeze_json FROM optimization_workflows "
            "ORDER BY updated_at DESC LIMIT 1").fetchone()
        if workflow is None:
            raise RuntimeError("optimization workflow is missing")
        freeze = json.loads(workflow[0])
        feature_names = tuple(freeze["active_directions"])
        bounds = {name: tuple(map(float, freeze["active_bounds"][name]))
                  for name in feature_names}
        baseline = {name: float(value) for name, value in freeze["baseline"].items()}

        evaluations = database.execute(
            "SELECT candidate_id,generation,status,record_json FROM evaluations "
            "WHERE tier='A' AND phase='coefficients' "
            "AND status IN ('passed','rejected') ORDER BY created_at,candidate_id").fetchall()
        if not evaluations:
            raise RuntimeError("no coefficient Tier A evidence is available")

        grouped: dict[str, list[sqlite3.Row]] = {}
        for row in evaluations:
            grouped.setdefault(str(row["candidate_id"]), []).append(row)

        records = []
        for candidate_id in sorted(grouped):
            rows = grouped[candidate_id]
            candidate_row = database.execute(
                "SELECT record_json FROM candidates WHERE id=?", (candidate_id,)).fetchone()
            if candidate_row is None:
                raise RuntimeError(f"candidate record is missing: {candidate_id}")
            candidate = json.loads(candidate_row[0])
            coefficients = {**baseline,
                            **{key: float(value) for key, value
                               in candidate.get("coefficients", {}).items()}}
            vector = []
            raw_coefficients = {}
            for name in feature_names:
                low, high = bounds[name]
                value = float(coefficients[name])
                if value < low - 1e-12 or value > high + 1e-12:
                    raise RuntimeError(f"candidate {candidate_id} is outside {name} bounds")
                vector.append((value - low) / (high - low))
                raw_coefficients[name] = value

            metric_rows = [json.loads(row["record_json"])["metrics"]["values"]
                           for row in rows]
            raw_targets = {name: _mean(float(value[name]) for value in metric_rows)
                           for name in TARGETS}
            transformed = {name: transform_target(name, raw_targets[name])
                           for name in TARGETS}
            generations = sorted({int(row["generation"]) for row in rows})
            group = ("repeated-sentinel" if len(generations) > 1
                     else f"generation-{generations[0]}")
            records.append({
                "candidate_id": candidate_id,
                "coefficients": raw_coefficients,
                "features": vector,
                "raw_targets": raw_targets,
                "targets": transformed,
                "group": group,
                "generations": generations,
                "statuses": sorted({str(row["status"]) for row in rows}),
            })

    identity_payload = {
        "schema_version": 1,
        "feature_names": feature_names,
        "target_names": TARGETS,
        "bounds": bounds,
        "records": records,
    }
    digest = content_hash(identity_payload)
    return Dataset(
        candidate_ids=tuple(record["candidate_id"] for record in records),
        features=np.asarray([record["features"] for record in records], dtype=float),
        targets=np.asarray([[record["targets"][name] for name in TARGETS]
                            for record in records], dtype=float),
        groups=np.asarray([record["group"] for record in records], dtype=object),
        feature_names=feature_names,
        target_names=TARGETS,
        bounds=bounds,
        raw_records=tuple(records),
        sha256=digest,
    )
