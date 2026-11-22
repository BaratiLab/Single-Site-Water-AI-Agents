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

MLBOP_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/mlbop_benchmark.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/store.py",
    "waterpot/tier_b.py",
    "protocols/c35-mlbop-tier-b-v1.json",
    "protocols/c35-mlbop-execution-v2.json",
    "protocols/execution-mlbop-v1.json",
    "potentials/WT_ML-BOP.tersoff",
)

MLBOP_ACTIVE_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/mlbop_benchmark.py",
    "waterpot/mlbop_benchmark_active.py",
    "waterpot/tier_b_execution.py",
    "waterpot/tier_b_analysis.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/store.py",
    "waterpot/tier_b.py",
    "protocols/c35-mlbop-tier-b-v1.json",
    "protocols/c35-mlbop-execution-v3.json",
    "protocols/execution-mlbop-v2.json",
    "protocols/c35-mlbop-active-v1.json",
    "potentials/WT_ML-BOP.tersoff",
)

MLBOP_EXTENSION_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/mlbop_benchmark.py",
    "waterpot/mlbop_benchmark_active.py",
    "waterpot/mlbop_extension.py",
    "waterpot/tier_b_execution.py",
    "waterpot/tier_b_analysis.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/store.py",
    "waterpot/tier_b.py",
    "protocols/c35-mlbop-tier-b-v1.json",
    "protocols/c35-mlbop-execution-v4.json",
    "protocols/execution-mlbop-v2.json",
    "protocols/c35-mlbop-extension-active-v1.json",
    "potentials/WT_ML-BOP.tersoff",
)

MLBOP_EXTENSION_ROUND2_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/mlbop_benchmark.py",
    "waterpot/mlbop_extension.py",
    "waterpot/mlbop_extension_round2.py",
    "waterpot/tier_b_execution.py",
    "waterpot/tier_b_analysis.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/store.py",
    "waterpot/tier_b.py",
    "protocols/c35-mlbop-tier-b-v1.json",
    "protocols/c35-mlbop-execution-v5.json",
    "protocols/execution-mlbop-v2.json",
    "protocols/c35-mlbop-extension-round2-active-v1.json",
    "potentials/WT_ML-BOP.tersoff",
)

MLBOP_AUTOMATIC_ADAPTIVE_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/mlbop_benchmark.py",
    "waterpot/mlbop_extension.py",
    "waterpot/mlbop_adaptive.py",
    "waterpot/tier_b_execution.py",
    "waterpot/tier_b_analysis.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/store.py",
    "waterpot/tier_b.py",
    "protocols/c35-mlbop-tier-b-v1.json",
    "protocols/c35-mlbop-execution-v6.json",
    "protocols/execution-mlbop-v2.json",
    "protocols/c35-mlbop-adaptive-active-v1.json",
    "potentials/WT_ML-BOP.tersoff",
)

TRACK1_CONFIRMATION_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/track1_confirmation.py",
    "waterpot/tier_b_execution.py",
    "waterpot/tier_b_analysis.py",
    "waterpot/tier_b.py",
    "waterpot/eos.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/snapshots.py",
    "waterpot/stats.py",
    "waterpot/store.py",
    "waterpot/optimization.py",
    "scripts/run_c35_track1_confirmation.py",
    "protocols/c35-track1-confirmation-v1.json",
    "protocols/c35-track1-confirmation-execution-v1.json",
    "protocols/c35-track1-confirmation-seeds-v1.json",
    "protocols/c35-track1-confirmation-active-v1.json",
    "protocols/c35-tier-b-analysis-v1.json",
    "protocols/execution-mlbop-v2.json",
    "potentials/WT_ML-BOP.tersoff",
)

K2_CONFIRMATION_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/k2_confirmation.py",
    "waterpot/track1_confirmation.py",
    "waterpot/tier_b_execution.py",
    "waterpot/tier_b_analysis.py",
    "waterpot/tier_b.py",
    "waterpot/eos.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/snapshots.py",
    "waterpot/stats.py",
    "waterpot/store.py",
    "waterpot/optimization.py",
    "scripts/run_c35_k2_confirmation.py",
    "protocols/c35-k2-confirmation-v1.json",
    "protocols/c35-k2-confirmation-execution-v1.json",
    "protocols/c35-k2-confirmation-seeds-v1.json",
    "protocols/c35-k2-confirmation-active-v1.json",
    "protocols/c35-tier-b-analysis-v1.json",
)

PUBLISHED_BASELINES_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/published_baselines.py",
    "waterpot/k2_confirmation.py",
    "waterpot/track1_confirmation.py",
    "waterpot/tier_b_execution.py",
    "waterpot/tier_b_analysis.py",
    "waterpot/tier_b.py",
    "waterpot/eos.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/snapshots.py",
    "waterpot/stats.py",
    "waterpot/store.py",
    "waterpot/optimization.py",
    "scripts/run_c35_published_baselines.py",
    "protocols/c35-published-baselines-v1.json",
    "protocols/c35-published-baselines-execution-v1.json",
    "protocols/c35-published-baselines-seeds-v1.json",
    "protocols/execution-mw-v1.json",
    "protocols/execution-mlmw-v1.json",
    "potentials/mW.sw",
    "potentials/ML-mW.sw",
    "protocols/c35-tier-b-analysis-v1.json",
)

BENCHMARK_V2_IMPLEMENTATION_FILES = (
    "waterpot/source_identity.py",
    "waterpot/benchmark_v2.py",
    "waterpot/published_baselines.py",
    "waterpot/k2_confirmation.py",
    "waterpot/track1_confirmation.py",
    "waterpot/tier_b_execution.py",
    "waterpot/tier_b_analysis.py",
    "waterpot/tier_b.py",
    "waterpot/runtime.py",
    "waterpot/commands.py",
    "waterpot/profile.py",
    "waterpot/snapshots.py",
    "waterpot/stats.py",
    "waterpot/store.py",
    "waterpot/optimization.py",
    "scripts/run_c35_benchmark_v2.py",
    "protocols/c35-benchmark-v2.json",
    "protocols/c35-benchmark-v2-execution-v1.json",
    "protocols/c35-benchmark-v2-seeds-v1.json",
    "protocols/execution-mw-v1.json",
    "protocols/execution-mlmw-v1.json",
    "potentials/mW.sw",
    "potentials/ML-mW.sw",
    "potentials/WT_ML-BOP.tersoff",
    "protocols/c35-tier-b-analysis-v1.json",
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


def mlbop_implementation_manifest(root: Path = ROOT) -> dict:
    """Content identity for the prepared, qualification-gated ML-BOP path."""
    root = Path(root)
    files = {}
    for relative in MLBOP_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"ML-BOP implementation source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-mlbop-implementation", "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest


def mlbop_active_implementation_manifest(root: Path = ROOT) -> dict:
    """Content identity for the activated, qualified ML-BOP benchmark path."""
    root = Path(root)
    files = {}
    for relative in MLBOP_ACTIVE_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"active ML-BOP implementation source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-mlbop-active-implementation",
                "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest


def mlbop_extension_implementation_manifest(root: Path = ROOT) -> dict:
    """Content identity for the first authorized ML-BOP extension round."""
    root = Path(root)
    files = {}
    for relative in MLBOP_EXTENSION_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"ML-BOP extension implementation source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-mlbop-extension-implementation",
                "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest


def mlbop_extension_round2_implementation_manifest(root: Path = ROOT) -> dict:
    """Content identity for the second authorized ML-BOP extension round."""
    root = Path(root)
    files = {}
    for relative in MLBOP_EXTENSION_ROUND2_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"ML-BOP round-2 implementation source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-mlbop-extension-round2-implementation",
                "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest


def mlbop_automatic_adaptive_implementation_manifest(root: Path = ROOT) -> dict:
    """Content identity for authorized automatic ML-BOP adaptive continuation."""
    root = Path(root)
    files = {}
    for relative in MLBOP_AUTOMATIC_ADAPTIVE_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"ML-BOP automatic-adaptive source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-mlbop-automatic-adaptive-implementation",
                "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest


def track1_confirmation_implementation_manifest(root: Path = ROOT) -> dict:
    """Content identity for the isolated four-model fresh-seed confirmation."""
    root = Path(root)
    files = {}
    for relative in TRACK1_CONFIRMATION_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"Track 1 confirmation source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-track1-confirmation-implementation",
                "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest


def k2_confirmation_implementation_manifest(root: Path = ROOT) -> dict:
    """Content identity for the isolated K2 nominee nine-state confirmation."""
    root = Path(root)
    files = {}
    for relative in K2_CONFIRMATION_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"K2 confirmation source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-k2-confirmation-implementation",
                "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest


def published_baselines_implementation_manifest(root: Path = ROOT) -> dict:
    """Content identity for the matched published-model benchmark."""
    root = Path(root)
    files = {}
    for relative in PUBLISHED_BASELINES_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"published-baselines source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-published-baselines-implementation",
                "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest


def benchmark_v2_implementation_manifest(root: Path = ROOT) -> dict:
    """Content identity for benchmark v2 (rho(T), high pressure, diffusion, finite size)."""
    root = Path(root)
    files = {}
    for relative in BENCHMARK_V2_IMPLEMENTATION_FILES:
        path = root / relative
        if not path.is_file():
            raise RuntimeError(f"benchmark-v2 source is missing: {relative}")
        files[relative] = sha256_file(path)
    manifest = {"schema_version": 1, "kind": "c35-benchmark-v2-implementation",
                "files": files}
    manifest["sha256"] = content_hash(manifest)
    return manifest
