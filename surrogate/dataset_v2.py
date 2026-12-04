"""Signed-response dataset extracted from immutable Tier A evidence artifacts."""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .dataset import canonical_json, load_dataset


TARGETS_V2 = (
    "pressure_residual_low_scaled",
    "pressure_residual_central_scaled",
    "pressure_residual_high_scaled",
    "cohesion_signed_relative_scaled",
    "rdf_log_gate_ratio",
    "nve_log_gate_ratio",
    "minimum_distance_log_gate_ratio",
)

PRESSURE_SCALE_BAR = 75.0
COHESION_TARGET_KJ_MOL = 43.98748
COHESION_RELATIVE_GATE = 0.05
RDF_GATE = 0.16
NVE_GATE = 0.002
MINIMUM_DISTANCE_GATE_A = 1.5
PRESSURE_SCREEN_BASELINE_RMSE_BAR = 37.907364478481796
PRESSURE_SCREEN_GATE_RATIO = 1.25


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _connect_read_only(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


@dataclass(frozen=True)
class SignedDataset:
    candidate_ids: tuple[str, ...]
    features: np.ndarray
    targets: np.ndarray
    groups: np.ndarray
    feature_names: tuple[str, ...]
    target_names: tuple[str, ...]
    bounds: dict[str, tuple[float, float]]
    evidence_sha256: tuple[tuple[str, ...], ...]
    sha256: str

    def manifest(self) -> dict:
        counts = {str(group): int(np.sum(self.groups == group))
                  for group in sorted(set(self.groups.tolist()))}
        gates = gate_ratios(self.targets)
        return {
            "schema_version": 1,
            "kind": "c35-tier-a-signed-surrogate-dataset",
            "sha256": self.sha256,
            "rows": len(self.candidate_ids),
            "features": list(self.feature_names),
            "targets": list(self.target_names),
            "groups": counts,
            "fully_passing_rows": int(np.sum(np.max(gates, axis=1) <= 1.0)),
            "artifact_records": int(sum(len(items) for items in self.evidence_sha256)),
            "pressure_scale_bar": PRESSURE_SCALE_BAR,
            "cohesion_target_kJ_mol": COHESION_TARGET_KJ_MOL,
            "pressure_screen_baseline_rmse_bar": PRESSURE_SCREEN_BASELINE_RMSE_BAR,
        }


def gate_ratios(targets: np.ndarray) -> np.ndarray:
    """Derive the six frozen positive gate ratios from signed v2 targets."""
    targets = np.asarray(targets, dtype=float)
    if targets.ndim != 2 or targets.shape[1] != len(TARGETS_V2):
        raise ValueError("signed target matrix has the wrong shape")
    pressure = targets[:, :3] * PRESSURE_SCALE_BAR
    central = np.abs(pressure[:, 1]) / PRESSURE_SCALE_BAR
    screen = (np.sqrt(np.mean(np.square(pressure), axis=1))
              / (PRESSURE_SCREEN_BASELINE_RMSE_BAR * PRESSURE_SCREEN_GATE_RATIO))
    cohesion = np.abs(targets[:, 3])
    rdf = np.exp(targets[:, 4])
    nve = np.exp(targets[:, 5])
    distance = np.exp(targets[:, 6])
    return np.column_stack((central, screen, cohesion, rdf, nve, distance))


def gate_log_ratios(targets: np.ndarray) -> np.ndarray:
    return np.log(np.maximum(gate_ratios(targets), 1e-12))


def load_signed_dataset(registry_path: Path) -> SignedDataset:
    base = load_dataset(registry_path)
    by_candidate: dict[str, list[dict]] = {identifier: [] for identifier in base.candidate_ids}
    hashes: dict[str, list[str]] = {identifier: [] for identifier in base.candidate_ids}
    with closing(_connect_read_only(registry_path)) as database:
        rows = database.execute(
            "SELECT e.candidate_id,a.sha256,a.path FROM evaluations e "
            "JOIN evaluation_artifacts a ON a.evaluation_id=e.id "
            "WHERE e.tier='A' AND e.phase='coefficients' "
            "AND e.status IN ('passed','rejected') AND a.role='tier-a-evidence' "
            "ORDER BY e.candidate_id,e.created_at").fetchall()
    for row in rows:
        candidate_id = str(row["candidate_id"])
        if candidate_id not in by_candidate:
            continue
        path = Path(row["path"])
        if not path.is_file() or _sha256(path) != row["sha256"]:
            raise RuntimeError(f"Tier A evidence is missing or corrupt: {path}")
        evidence = json.loads(path.read_text())
        diagnostics = evidence.get("diagnostics", {})
        pressure = diagnostics.get("mean_pressure_bar")
        pressure_targets = diagnostics.get("pressure_targets_bar")
        if not (isinstance(pressure, list) and isinstance(pressure_targets, list)
                and len(pressure) == len(pressure_targets) == 3):
            raise RuntimeError(f"signed pressure evidence is incomplete: {candidate_id}")
        metrics = evidence["metrics"]
        cohesion = float(diagnostics["cohesion_proxy_kJ_mol"])
        values = [
            *[(float(value) - float(target)) / PRESSURE_SCALE_BAR
              for value, target in zip(pressure, pressure_targets)],
            ((cohesion - COHESION_TARGET_KJ_MOL) / COHESION_TARGET_KJ_MOL
             / COHESION_RELATIVE_GATE),
            math.log(float(metrics["rdf_rmse"]) / RDF_GATE),
            math.log(float(metrics["nve_range_kj_mol_bead"]) / NVE_GATE),
            math.log(MINIMUM_DISTANCE_GATE_A / float(metrics["minimum_pair_distance_A"])),
        ]
        if not np.all(np.isfinite(values)):
            raise RuntimeError(f"nonfinite signed target: {candidate_id}")
        by_candidate[candidate_id].append({"targets": values, "sha256": row["sha256"]})
        hashes[candidate_id].append(str(row["sha256"]))

    target_rows = []
    hash_rows = []
    identity_records = []
    for index, candidate_id in enumerate(base.candidate_ids):
        evidence = by_candidate[candidate_id]
        if not evidence:
            raise RuntimeError(f"candidate lacks Tier A signed evidence: {candidate_id}")
        mean = np.mean(np.asarray([item["targets"] for item in evidence]), axis=0)
        target_rows.append(mean.tolist())
        candidate_hashes = tuple(sorted(hashes[candidate_id]))
        hash_rows.append(candidate_hashes)
        identity_records.append({
            "candidate_id": candidate_id,
            "features": base.features[index].tolist(),
            "targets": mean.tolist(),
            "group": str(base.groups[index]),
            "evidence_sha256": candidate_hashes,
        })
    identity = {
        "schema_version": 1,
        "kind": "c35-tier-a-signed-surrogate-dataset",
        "base_dataset_sha256": base.sha256,
        "feature_names": base.feature_names,
        "target_names": TARGETS_V2,
        "records": identity_records,
    }
    digest = hashlib.sha256(canonical_json(identity)).hexdigest()
    return SignedDataset(
        candidate_ids=base.candidate_ids,
        features=base.features.copy(),
        targets=np.asarray(target_rows, dtype=float),
        groups=base.groups.copy(),
        feature_names=base.feature_names,
        target_names=TARGETS_V2,
        bounds=base.bounds,
        evidence_sha256=tuple(hash_rows),
        sha256=digest,
    )
