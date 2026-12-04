"""Persist materialized candidates and resolve candidate-specific execution profiles."""
from __future__ import annotations

import copy
import tempfile
from pathlib import Path
from typing import Mapping

from .candidate_model import materialize_candidate
from .optimization import OptimizationRegistry, canonical_json, content_hash
from .store import Store, sha256_file


SYMBOLIC_PLUGIN = Path("build/cg_joint_symbolic_v1.so")
SYMBOLIC_PLUGIN_SOURCE = Path("cg_symbolic.cpp")


def _execution_path(path: Path, root: Path) -> str:
    path, root = Path(path).resolve(), Path(root).resolve()
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def candidate_execution_profile(candidate_id: str, materialized: Mapping[str, object],
                                model_artifact: Mapping[str, object],
                                parameter_artifact: Mapping[str, object],
                                baseline_profile: Mapping[str, object], root: Path) -> dict:
    profile = copy.deepcopy(dict(baseline_profile))
    profile.pop("sha256", None)
    profile["name"] = f"c35-candidate-{candidate_id[:16]}"
    profile["candidate_id"] = candidate_id
    profile["radial_mode_spec_sha256"] = materialized["model"]["c35_materialization"]["mode_spec_sha256"]
    model = profile["model"]
    model["name"] = f"c35-{candidate_id}"
    model["model_file"] = _execution_path(Path(model_artifact["path"]), root)
    model["model_sha256"] = model_artifact["sha256"]
    model["parameter_file"] = _execution_path(Path(parameter_artifact["path"]), root)
    model["parameter_sha256"] = parameter_artifact["sha256"]
    model["pair_coeff"] = ["*", "*", model["parameter_file"]]
    symbolic = materialized["model"]["c35_materialization"].get("symbolic_execution")
    if symbolic is not None:
        plugin_path = root / SYMBOLIC_PLUGIN
        source_path = root / SYMBOLIC_PLUGIN_SOURCE
        model["plugin"] = _execution_path(plugin_path, root)
        model["plugin_sha256"] = sha256_file(plugin_path)
        model["plugin_source"] = _execution_path(source_path, root)
        model["plugin_source_sha256"] = sha256_file(source_path)
        model["pair_style"] = "cg/joint/symbolic"
        model["symbolic_backend"] = symbolic["md_backend"]
        model["symbolic_bytecode_version"] = symbolic["bytecode_version"]
        model["symbolic_runtime_guard"] = copy.deepcopy(symbolic["runtime_guard"])
    profile["sha256"] = content_hash(profile)
    return profile


def persist_candidate_artifacts(candidate: Mapping[str, object], baseline_model: Mapping[str, object],
                                baseline_profile: Mapping[str, object], *, root: Path,
                                store: Store, registry: OptimizationRegistry) -> dict:
    """Materialize and persist an already-registered candidate idempotently."""
    materialized = materialize_candidate(candidate, baseline_model)
    symbolic = materialized["model"]["c35_materialization"].get("symbolic_execution")
    if symbolic is not None and not symbolic["md_backend_ready"]:
        raise RuntimeError(
            "symbolic candidate has only the reference backend; refusing to persist a baseline MD parameter file")
    if symbolic is not None:
        missing = [str(path) for path in (root / SYMBOLIC_PLUGIN, root / SYMBOLIC_PLUGIN_SOURCE)
                   if not path.is_file()]
        if missing:
            raise RuntimeError(f"symbolic MD backend is not built: {missing}")
    identifier = materialized["candidate_id"]
    registry.candidate(identifier)
    store.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="candidate-materialize-", dir=store.root) as temporary:
        temporary_path = Path(temporary)
        model_path = temporary_path / "model.json"
        parameter_path = temporary_path / "model.params"
        model_path.write_bytes(materialized["model_bytes"])
        parameter_path.write_bytes(materialized["parameter_bytes"])
        model_artifact = store.add_artifact(model_path)
        parameter_artifact = store.add_artifact(parameter_path)
        profile = candidate_execution_profile(identifier, materialized, model_artifact,
                                              parameter_artifact, baseline_profile, root)
        profile_path = temporary_path / "execution-profile.json"
        profile_path.write_bytes(canonical_json(profile) + b"\n")
        profile_artifact = store.add_artifact(profile_path)
    artifacts = {"model-json": model_artifact, "parameter-file": parameter_artifact,
                 "execution-profile": profile_artifact}
    for role, artifact in artifacts.items():
        registry.record_candidate_artifact(identifier, role, artifact)
    return {"candidate_id": identifier, "model": materialized["model"], "execution_profile": profile,
            "artifacts": artifacts, "reused": all(item["reused"] for item in artifacts.values())}


def candidate_smoke_job(profile: Mapping[str, object], root: Path, *, seed: int = 731991) -> dict:
    """One-step NVE load/force smoke job; not a scientific candidate evaluation."""
    source = Path(root) / "frozen_start512.data"
    return {
        "id": f"candidate-smoke-{profile['candidate_id'][:16]}",
        "protocol": "c35-candidate-load-smoke-v1", "model": profile["model"]["name"],
        "execution_profile": copy.deepcopy(dict(profile)), "ensemble": "nve", "sites": 512,
        "temperature_K": 298.15, "seed": int(seed), "timestep_fs": 1.0, "steps": 1,
        "thermo_interval_steps": 1, "checkpoint_interval_steps": 25000,
        "initial_configuration": {"source": "frozen_start512.data", "replication_factors": [1, 1, 1],
                                  "coordinate_source_sha256": sha256_file(source)},
    }
