"""Frozen execution semantics and unit conversions."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

BAR_PER_ATMOSPHERE = 1.01325
KJ_PER_KCAL = 4.184


def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def content_hash(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def load_execution_profile(path: Path) -> dict:
    profile = json.loads(Path(path).read_text())
    required = {"schema_version", "kind", "name", "backend", "lammps", "system", "model", "neighbor", "output", "limits"}
    missing = required - profile.keys()
    if missing or profile.get("kind") != "execution-profile":
        raise ValueError(f"invalid execution profile; missing {sorted(missing)}")
    if profile["backend"] != "lammps-python-library":
        raise ValueError("Stage 1 requires the official LAMMPS Python-library backend")
    resolved = copy.deepcopy(profile)
    resolved["sha256"] = content_hash(profile)
    return resolved


def resolve_job(job: dict, profile: dict) -> dict:
    """Embed execution semantics before assigning the content-derived job id."""
    resolved = copy.deepcopy(job)
    resolved["execution_profile"] = copy.deepcopy(profile)
    current_id = resolved.get("id", "job-pending")
    prefix = resolved.pop("_id_prefix", current_id.rsplit("-", 1)[0] + "-")
    resolved.pop("id", None)
    resolved["id"] = prefix + content_hash(resolved)[:16]
    return resolved


def bar_to_atmosphere(value: float) -> float:
    return float(value) / BAR_PER_ATMOSPHERE


def atmosphere_to_bar(value: float) -> float:
    return float(value) * BAR_PER_ATMOSPHERE


def kcal_mol_to_kj_mol(value: float) -> float:
    return float(value) * KJ_PER_KCAL


def kj_mol_to_kcal_mol(value: float) -> float:
    return float(value) / KJ_PER_KCAL
