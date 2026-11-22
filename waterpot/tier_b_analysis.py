"""Deterministic observable extraction from immutable c35 Tier B artifacts."""
from __future__ import annotations

import hashlib
import io
import json
import math
import tempfile
import zipfile
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import numpy as np

from .optimization import canonical_json, content_hash
from .stats import correlated_estimate
from .store import Store, sha256_file
from .tier_a import _isolated_energy
from .tier_b import load_tier_b_protocol
from .tier_b_execution import (MLBOP_ACTIVE_EXECUTION_PROTOCOL,
                               MLBOP_AUTOMATIC_ADAPTIVE_EXECUTION_PROTOCOL,
                               MLBOP_EXTENSION_EXECUTION_PROTOCOL,
                               MLBOP_EXTENSION_ROUND2_EXECUTION_PROTOCOL,
                               SUPPORTED_EXECUTION_PROTOCOLS,
                               TRACK1_CONFIRMATION_EXECUTION_PROTOCOL,
                               K2_CONFIRMATION_EXECUTION_PROTOCOL,
                               K2_CONFIRMATION_NAMESPACES,
                               PUBLISHED_BASELINES_EXECUTION_PROTOCOL,
                               PUBLISHED_BASELINES_NAMESPACES,
                               implementation_for_job)


ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_PROTOCOL_PATH = ROOT / "protocols/c35-tier-b-analysis-v1.json"


def load_tier_b_analysis_protocol(path: Path = ANALYSIS_PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    if (protocol.get("kind") != "c35-tier-b-analysis-protocol"
            or protocol.get("name") != "c35-tier-b-analysis-v1"
            or protocol.get("analysis_revision") != "c35-tier-b-analysis-v1"):
        raise ValueError("unsupported Tier B analysis protocol")
    required = {"confidence_multiplier", "thermo_block_samples", "structure_block_frames",
                "kcal_to_kJ", "gas_constant_kJ_mol_K", "avogadro_mol_inverse",
                "rdf_reference"}
    if required - protocol.keys():
        raise ValueError("incomplete Tier B analysis protocol")
    if any(float(protocol[name]) <= 0 for name in required - {"rdf_reference"}):
        raise ValueError("Tier B analysis settings must be positive")
    if any(int(protocol[name]) != protocol[name]
           for name in ("thermo_block_samples", "structure_block_frames")):
        raise ValueError("Tier B block lengths must be integers")
    rdf = protocol["rdf_reference"]
    rdf_required = {"archive", "archive_sha256", "member", "radius_field", "target_field"}
    if rdf_required - rdf.keys() or len(str(rdf.get("archive_sha256", ""))) != 64:
        raise ValueError("invalid Tier B RDF reference specification")
    return protocol


def _artifact_inputs(store: Store, run_id: str, role: str) -> list[dict]:
    artifacts = sorted(store.artifacts_for_run(run_id, role), key=lambda item: item["sha256"])
    for artifact in artifacts:
        path = Path(artifact["path"])
        if not path.is_file() or sha256_file(path) != artifact["sha256"]:
            raise RuntimeError(f"missing or corrupt {role} artifact for {run_id}")
    return artifacts


def _run_chain(store: Store, run_id: str) -> list[str]:
    chain, seen = [], set()
    current = str(run_id)
    while current:
        if current in seen:
            raise ValueError("Tier B extension evidence contains a parent cycle")
        seen.add(current)
        chain.append(current)
        parent = store.get_run(current).get("parent_run_id")
        current = str(parent) if parent else ""
    return list(reversed(chain))


def _chain_artifact_inputs(store: Store, run_id: str, role: str) -> list[dict]:
    by_hash = {}
    for identifier in _run_chain(store, run_id):
        for artifact in _artifact_inputs(store, identifier, role):
            by_hash[artifact["sha256"]] = artifact
    return [by_hash[digest] for digest in sorted(by_hash)]


def _terminal_result_artifact(store: Store, run_id: str, details: Mapping[str, object]) -> str:
    matches = []
    for artifact in _artifact_inputs(store, run_id, "result"):
        try:
            value = json.loads(Path(artifact["path"]).read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("invalid Tier B result artifact") from exc
        if value == details:
            matches.append(artifact["sha256"])
    if len(matches) != 1:
        raise ValueError("complete Tier B attempt does not map to exactly one result artifact")
    return matches[0]


def _thermo_rows(store: Store, run_id: str, job: Mapping[str, object]) -> tuple[list[dict], list[str]]:
    artifacts = _chain_artifact_inputs(store, run_id, "thermo-chunk")
    if not artifacts:
        raise ValueError("Tier B job has no thermodynamic evidence")
    by_step = {}
    for artifact in artifacts:
        with Path(artifact["path"]).open() as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                step = row.get("step")
                if not isinstance(step, int):
                    raise ValueError("thermodynamic evidence has a non-integer step")
                previous = by_step.get(step)
                if previous is not None and previous != row:
                    raise ValueError(f"conflicting thermodynamic evidence at step {step}")
                by_step[step] = row
    target = int(round(float(job["production_ps"]) * 1000 / float(job["timestep_fs"])))
    interval = int(job["thermo_interval_steps"])
    expected = list(range(interval, target + 1, interval))
    if sorted(by_step) != expected:
        raise ValueError("thermodynamic evidence does not cover the complete production interval")
    fields = ("temperature_K", "pressure_bar", "potential_energy_kcal_mol", "volume_A3")
    rows = [by_step[step] for step in expected]
    if any(not all(isinstance(row.get(name), (int, float)) and math.isfinite(float(row[name]))
                   for name in fields) for row in rows):
        raise ValueError("thermodynamic evidence contains nonfinite values")
    return rows, [artifact["sha256"] for artifact in artifacts]


def _block_means(values: Sequence[float], size: int) -> list[float]:
    if len(values) < 2 * size or len(values) % size:
        raise ValueError("observable evidence does not form at least two complete analysis blocks")
    return [float(np.mean(values[offset:offset + size]))
            for offset in range(0, len(values), size)]


def _estimate(values: Sequence[float], block_size: int, multiplier: float, *,
              point: float | None = None) -> dict:
    blocks = _block_means(values, block_size)
    estimate = correlated_estimate(blocks).as_dict()
    mean = float(np.mean(values)) if point is None else float(point)
    if not all(math.isfinite(float(estimate[name]))
               for name in ("standard_error", "effective_sample_size")):
        raise ValueError("observable uncertainty estimate is nonfinite")
    return {"mean": mean, "standard_error": float(estimate["standard_error"]),
            "effective_sample_size": float(estimate["effective_sample_size"]),
            "half_width": multiplier * float(estimate["standard_error"]),
            "raw_samples": len(values), "analysis_blocks": len(blocks),
            "tau_int_blocks": float(estimate["tau_int"])}


def _load_model(job: Mapping[str, object], root: Path) -> dict:
    spec = job["execution_profile"]["model"]
    path = Path(spec["model_file"])
    if not path.is_absolute():
        path = Path(root) / path
    if not path.is_file() or sha256_file(path) != spec["model_sha256"]:
        raise ValueError("Tier B model artifact is missing or corrupt")
    model = json.loads(path.read_text())
    if not isinstance(model, dict):
        raise ValueError("Tier B model artifact is not a JSON object")
    return model


def _scalar_observables(job: Mapping[str, object], rows: Sequence[Mapping[str, object]],
                        analysis: Mapping[str, object], root: Path) -> dict:
    multiplier = float(analysis["confidence_multiplier"])
    block = int(analysis["thermo_block_samples"])
    if job["purpose"] == "eos":
        return {"pressure": _estimate(
            [float(row["pressure_bar"]) for row in rows], block, multiplier)}
    if job["purpose"] == "density":
        mass = float(job["mass_g_mol"])
        sites = int(job["sites"])
        avogadro = float(analysis["avogadro_mol_inverse"])
        density = [sites * mass / avogadro / (float(row["volume_A3"]) * 1e-24)
                   for row in rows]
        return {"density": _estimate(density, block, multiplier)}
    if job["purpose"] != "structure":
        raise ValueError(f"unknown Tier B job purpose: {job['purpose']}")
    model_spec = job["execution_profile"]["model"]
    kcal_to_kj = float(analysis["kcal_to_kJ"])
    gas = float(analysis["gas_constant_kJ_mol_K"])
    sites = int(job["sites"])
    energy = [float(row["potential_energy_kcal_mol"]) * kcal_to_kj / sites for row in rows]
    if "isolated_site_energy_kJ_mol" in model_spec:
        isolated = float(model_spec["isolated_site_energy_kJ_mol"])
    else:
        isolated = _isolated_energy(_load_model(job, root))
    cohesion = [isolated - value + gas * float(row["temperature_K"])
                for value, row in zip(energy, rows)]
    return {"energy": _estimate(energy, block, multiplier),
            "cohesion": _estimate(cohesion, block, multiplier)}


def _trajectory_frames(path: Path) -> Iterable[tuple[int, np.ndarray, np.ndarray]]:
    with Path(path).open() as stream:
        while True:
            header = stream.readline()
            if not header:
                return
            if header.strip() != "ITEM: TIMESTEP":
                raise ValueError("invalid LAMMPS trajectory timestep header")
            step = int(stream.readline())
            if stream.readline().strip() != "ITEM: NUMBER OF ATOMS":
                raise ValueError("invalid LAMMPS trajectory atom-count header")
            count = int(stream.readline())
            box_header = stream.readline().split()
            if box_header[:3] != ["ITEM:", "BOX", "BOUNDS"] or any(
                    token in {"xy", "xz", "yz"} for token in box_header[3:]):
                raise ValueError("Tier B analysis supports orthogonal LAMMPS boxes only")
            bounds = np.asarray([[float(value) for value in stream.readline().split()[:2]]
                                 for _ in range(3)], dtype=float)
            atom_header = stream.readline().split()
            if atom_header[:2] != ["ITEM:", "ATOMS"]:
                raise ValueError("invalid LAMMPS trajectory atom header")
            fields = atom_header[2:]
            try:
                indices = [fields.index(name) for name in ("id", "x", "y", "z")]
            except ValueError as exc:
                raise ValueError("trajectory must contain id, x, y, and z") from exc
            values = [stream.readline().split() for _ in range(count)]
            if any(len(row) != len(fields) for row in values):
                raise ValueError("truncated LAMMPS trajectory frame")
            identifiers = np.asarray([int(row[indices[0]]) for row in values])
            if sorted(identifiers.tolist()) != list(range(1, count + 1)):
                raise ValueError("trajectory atom IDs are not unique and contiguous")
            coordinates = np.empty((count, 3), dtype=float)
            for row, identifier in zip(values, identifiers):
                coordinates[identifier - 1] = [float(row[index]) for index in indices[1:]]
            box = bounds[:, 1] - bounds[:, 0]
            if not np.all(np.isfinite(coordinates)) or not np.all(box > 0):
                raise ValueError("trajectory contains invalid coordinates or box bounds")
            yield step, coordinates, box


def _stored_frames(store: Store, run_id: str, job: Mapping[str, object]
                   ) -> tuple[list[np.ndarray], list[np.ndarray], list[str]]:
    artifacts = _chain_artifact_inputs(store, run_id, "trajectory-frame")
    by_step = {}
    for artifact in artifacts:
        frames = list(_trajectory_frames(Path(artifact["path"])))
        if len(frames) != 1:
            raise ValueError("each Tier B trajectory artifact must contain exactly one frame")
        step, coordinates, box = frames[0]
        previous = by_step.get(step)
        if previous is not None and (not np.array_equal(previous[0], coordinates)
                                     or not np.array_equal(previous[1], box)):
            raise ValueError(f"conflicting trajectory evidence at step {step}")
        by_step[step] = (coordinates, box)
    target = int(round(float(job["production_ps"]) * 1000 / float(job["timestep_fs"])))
    interval = int(job["structure_interval_steps"])
    expected = list(range(interval, target + 1, interval))
    if sorted(by_step) != expected:
        raise ValueError("trajectory evidence does not cover the complete production interval")
    if any(len(by_step[step][0]) != int(job["sites"]) for step in expected):
        raise ValueError("trajectory site count differs from the Tier B job")
    return ([by_step[step][0] for step in expected], [by_step[step][1] for step in expected],
            [artifact["sha256"] for artifact in artifacts])


def _rdf_reference(root: Path, analysis: Mapping[str, object]) -> tuple[np.ndarray, np.ndarray]:
    spec = analysis["rdf_reference"]
    archive = Path(root) / spec["archive"]
    if not archive.is_file() or sha256_file(archive) != spec["archive_sha256"]:
        raise ValueError("Tier B RDF reference archive is missing or corrupt")
    with zipfile.ZipFile(archive) as source:
        with np.load(io.BytesIO(source.read(spec["member"]))) as data:
            radius = np.asarray(data[spec["radius_field"]], dtype=float)
            target = np.asarray(data[spec["target_field"]], dtype=float)
    if (radius.ndim != 1 or radius.shape != target.shape or len(radius) < 2
            or not np.all(np.isfinite(radius)) or not np.all(np.isfinite(target))):
        raise ValueError("invalid Tier B RDF reference")
    return radius, target


def _frame_structure(frame: np.ndarray, box: np.ndarray, edges: np.ndarray,
                     coordination_cutoff: float) -> tuple[np.ndarray, float, float]:
    count = len(frame)
    if count < 5:
        raise ValueError("tetrahedral order requires at least five sites")
    first, second = np.triu_indices(count, 1)
    delta = frame[second] - frame[first]
    delta -= box * np.rint(delta / box)
    distances = np.linalg.norm(delta, axis=1)
    histogram = np.histogram(distances, edges)[0].astype(float)
    shells = 4 * math.pi / 3 * np.diff(edges**3)
    pairs = count * (count - 1) / 2
    rdf = histogram / (pairs * shells / float(np.prod(box)))
    coordination = 2 * np.count_nonzero(distances <= coordination_cutoff) / count

    all_delta = frame[None, :, :] - frame[:, None, :]
    all_delta -= box * np.rint(all_delta / box)
    squared = np.einsum("ijk,ijk->ij", all_delta, all_delta)
    np.fill_diagonal(squared, np.inf)
    neighbors = np.argpartition(squared, 4, axis=1)[:, :4]
    vectors = np.take_along_axis(all_delta, neighbors[:, :, None], axis=1)
    norms = np.linalg.norm(vectors, axis=2)
    if np.any(norms == 0):
        raise ValueError("coincident sites make tetrahedral order undefined")
    vectors /= norms[:, :, None]
    angular = np.zeros(count, dtype=float)
    for left in range(4):
        for right in range(left + 1, 4):
            angular += (np.einsum("ij,ij->i", vectors[:, left], vectors[:, right]) + 1 / 3) ** 2
    tetrahedral = float(np.mean(1 - 3 / 8 * angular))
    return rdf, float(coordination), tetrahedral


def _structure_observables(frames: Sequence[np.ndarray], boxes: Sequence[np.ndarray],
                           scientific: Mapping[str, object], analysis: Mapping[str, object],
                           root: Path) -> dict:
    radius, target = _rdf_reference(root, analysis)
    width = float(scientific["structure"]["rdf_bin_width_A"])
    edges = np.arange(0.0, float(radius[-1]) + width * 1.01, width)
    if len(edges) != len(radius) + 1 or not np.allclose((edges[1:] + edges[:-1]) / 2, radius):
        raise ValueError("Tier B RDF reference bins do not match the frozen bin width")
    values = [_frame_structure(frame, box, edges,
                               float(scientific["structure"]["coordination_cutoff_A"]))
              for frame, box in zip(frames, boxes)]
    rdf_frames = [value[0] for value in values]
    coordination = [value[1] for value in values]
    tetrahedral = [value[2] for value in values]
    mask = ((radius >= float(scientific["structure"]["rdf_minimum_radius_A"]))
            & (radius <= float(scientific["structure"]["rdf_maximum_radius_A"])))
    mean_rdf = np.mean(rdf_frames, axis=0)
    rdf_point = float(np.sqrt(np.mean((mean_rdf[mask] - target[mask]) ** 2)))
    size = int(analysis["structure_block_frames"])
    if len(rdf_frames) < 2 * size or len(rdf_frames) % size:
        raise ValueError("structure evidence does not form complete analysis blocks")
    rdf_blocks = []
    for offset in range(0, len(rdf_frames), size):
        block_rdf = np.mean(rdf_frames[offset:offset + size], axis=0)
        rdf_blocks.append(float(np.sqrt(np.mean((block_rdf[mask] - target[mask]) ** 2))))
    multiplier = float(analysis["confidence_multiplier"])
    # RDF blocks are already reduced; use block size one for the time-series estimate.
    rdf = _estimate(rdf_blocks, 1, multiplier, point=rdf_point)
    rdf["raw_samples"] = len(rdf_frames)
    return {"rdf_rmse": rdf,
            "coordination": _estimate(coordination, size, multiplier),
            "tetrahedral_order": _estimate(tetrahedral, size, multiplier),
            "rdf_radius_A": radius.tolist(), "rdf_g": mean_rdf.tolist()}


def analyze_tier_b_job(store: Store, run_id: str, root: Path, *,
                       analysis_protocol: Mapping[str, object] | None = None,
                       scientific_protocol: Mapping[str, object] | None = None) -> dict:
    """Analyze one complete replica and persist an immutable evidence record."""
    job = store.get_run(run_id)
    if (job.get("protocol") not in SUPPORTED_EXECUTION_PROTOCOLS
            or job.get("status") != "complete"):
        raise ValueError("Tier B analysis requires a complete execution job")
    if (job.get("protocol") in {MLBOP_ACTIVE_EXECUTION_PROTOCOL,
                                MLBOP_EXTENSION_EXECUTION_PROTOCOL,
                                MLBOP_EXTENSION_ROUND2_EXECUTION_PROTOCOL,
                                MLBOP_AUTOMATIC_ADAPTIVE_EXECUTION_PROTOCOL}
            and store.namespace != "benchmark"):
        raise ValueError("active ML-BOP analysis requires the isolated benchmark namespace")
    if (job.get("protocol") == TRACK1_CONFIRMATION_EXECUTION_PROTOCOL
            and store.namespace != "track1-confirmation"):
        raise ValueError("Track 1 analysis requires the isolated confirmation namespace")
    if (job.get("protocol") == K2_CONFIRMATION_EXECUTION_PROTOCOL
            and (store.namespace not in K2_CONFIRMATION_NAMESPACES
                 or job.get("campaign_namespace") != store.namespace)):
        raise ValueError("K2 confirmation analysis requires its isolated namespace")
    if (job.get("protocol") == PUBLISHED_BASELINES_EXECUTION_PROTOCOL
            and (store.namespace not in PUBLISHED_BASELINES_NAMESPACES
                 or job.get("campaign_namespace") != store.namespace)):
        raise ValueError("published-baselines analysis requires its isolated namespace")
    attempts = store.attempts_for_run(run_id)
    if not attempts or attempts[-1]["status"] != "complete":
        raise ValueError("Tier B execution has no complete terminal attempt")
    details = attempts[-1]["details"]
    if not details.get("finite_state") or details.get("dangerous_neighbor_builds") not in {None, 0}:
        raise ValueError("unsafe Tier B execution cannot be analyzed")
    analysis = dict(analysis_protocol or load_tier_b_analysis_protocol())
    scientific = dict(scientific_protocol or load_tier_b_protocol())
    implementation = implementation_for_job(job, Path(root))
    if (job.get("implementation_sha256") != implementation["sha256"]
            or job.get("implementation_files") != implementation["files"]):
        raise RuntimeError("Tier B implementation changed after execution planning")
    if (job.get("scientific_protocol") != scientific["name"]
            or job.get("scientific_protocol_sha256") != content_hash(scientific)):
        raise ValueError("Tier B job and scientific protocol disagree")
    result_hash = _terminal_result_artifact(store, run_id, details)
    rows, thermo_hashes = _thermo_rows(store, run_id, job)
    observables = _scalar_observables(job, rows, analysis, Path(root))
    trajectory_hashes = []
    structural_detail = {}
    if job["purpose"] == "structure":
        frames, boxes, trajectory_hashes = _stored_frames(store, run_id, job)
        structural = _structure_observables(frames, boxes, scientific, analysis, Path(root))
        structural_detail = {name: structural.pop(name) for name in ("rdf_radius_A", "rdf_g")}
        observables.update(structural)
    expected = set(job["observables"])
    if set(observables) != expected:
        raise ValueError(f"Tier B observables differ from the job contract: {set(observables)} != {expected}")
    revision = str(analysis["analysis_revision"])
    units = {"pressure": "bar", "density": "g/cm3", "rdf_rmse": "dimensionless",
             "cohesion": "kJ/mol", "energy": "kJ/mol/bead",
             "coordination": "neighbors", "tetrahedral_order": "dimensionless"}
    record = {"schema_version": 1, "kind": "c35-tier-b-replica-analysis",
              "analysis_revision": revision, "analysis_protocol_sha256": content_hash(analysis),
              "scientific_protocol_sha256": content_hash(scientific), "run_id": run_id,
              "execution_protocol_sha256": job["execution_protocol_sha256"],
              "execution_profile_sha256": job["execution_profile_sha256"],
              "implementation_sha256": implementation["sha256"],
              "model_sha256": (job["execution_profile"]["model"].get("model_sha256")
                               or job["execution_profile"]["model"]["parameter_sha256"]),
              "evaluation_id": job["evaluation_id"], "candidate_id": job["candidate_id"],
              "group_id": job["group_id"], "purpose": job["purpose"],
              "replica": job["replica"], "production_ps": float(job["production_ps"]),
              "integrated_ps": float(job["equilibration_ps"]) + float(job["production_ps"]),
              "observables": observables, "structural_detail": structural_detail,
              "safety_failure": False, "dangerous_neighbor_build": False,
              "input_artifact_sha256": sorted([result_hash] + thermo_hashes + trajectory_hashes)}
    record["analysis_sha256"] = content_hash(record)
    store.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tier-b-analysis-", dir=store.root) as temporary:
        path = Path(temporary) / "analysis.json"
        path.write_bytes(canonical_json(record) + b"\n")
        artifact = store.add_artifact(path)
    store.attach_artifact(run_id, artifact["sha256"], "tier-b-analysis")
    for name, value in observables.items():
        store.record_metric(run_id, name, value["mean"], units[name],
                            uncertainty=value["standard_error"],
                            ess=value["effective_sample_size"], analysis_revision=revision)
    return {"analysis": record, "artifact": artifact}
