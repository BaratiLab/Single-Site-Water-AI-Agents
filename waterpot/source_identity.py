"""Content identity for the deterministic c35 Tier B implementation."""
from __future__ import annotations

from pathlib import Path

from .optimization import content_hash
from .store import sha256_file


ROOT = Path(__file__).resolve().parents[1]
TIER_B_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/tier_b_execution.py",
    "waterpot/tier_b_analysis.py",
    "waterpot/tier_b_supervisor.py",
    "waterpot/tier_b.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/snapshots.py",
    "waterpot/stats.py",
    "waterpot/store.py",
    "waterpot/optimization.py",
    "waterpot/optimization_launch.py",
    "waterpot/candidate_execution.py",
    "waterpot/candidate_model.py",
)


def tier_b_implementation_manifest(root: Path = ROOT) -> dict:
    root = Path(root)
    files = {}
    for relative in TIER_B_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"Tier B implementation source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-tier-b-implementation", "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest
