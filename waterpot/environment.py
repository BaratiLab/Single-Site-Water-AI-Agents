from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import hashlib
from pathlib import Path


def _command(args: list[str], env: dict[str, str] | None = None) -> str | None:
    try:
        return subprocess.run(args, text=True, capture_output=True, timeout=15, check=False, env=env).stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def doctor(root: Path) -> dict:
    project_lmp = root / "build/lammps-install/bin/lmp"
    if not project_lmp.exists():
        project_lmp = root / "build/lammps-make/lmp"
    lmp = str(project_lmp) if project_lmp.exists() else shutil.which("lmp")
    lmp_env = os.environ.copy()
    if project_lmp.exists():
        library = str(root / "build/lammps-install/lib")
        lmp_env["LD_LIBRARY_PATH"] = library + (":" + lmp_env["LD_LIBRARY_PATH"] if lmp_env.get("LD_LIBRARY_PATH") else "")
    lmp_help = _command([lmp, "-h"], lmp_env) if lmp else None
    cxx = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    git_head = _command(["git", "-C", str(root), "rev-parse", "HEAD"])
    try:
        from .runtime import load_lammps_module
        module = load_lammps_module(root)
        instance = module.lammps(cmdargs=["-log", "none", "-screen", "none"])
        python_lammps = {"available": True, "version_integer": instance.version()}
        instance.close()
    except (ImportError, OSError, Exception) as exc:
        python_lammps = {"available": False, "error": str(exc)}
    report = {
        "schema_version": 1,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "cpu_count": os.cpu_count(),
        "cpu": _command(["lscpu"]),
        "compiler": {"path": cxx, "version": _command([cxx, "--version"]) if cxx else None},
        "lammps": {"path": lmp, "help_available": bool(lmp_help), "version": lmp_help.splitlines()[0] if lmp_help else None, "pinned_source": "stable_22Jul2025_update3", "python_interface": python_lammps, "build": {"shared": True, "mpi": False, "openmp": False, "manybody": True, "plugin": True}},
        "source_commit": git_head,
        "conda_prefix": os.environ.get("CONDA_PREFIX"),
        "plugin": {"path": str(root / "build/cg_joint_rebuilt.so"), "built": (root / "build/cg_joint_rebuilt.so").exists(), "sha256": _sha(root / "build/cg_joint_rebuilt.so")},
        "input_hashes": {str(path.relative_to(root)): _sha(path) for path in (
            root / "protocols/execution-c34-v1.json", root / "frozen_model.params",
            root / "frozen-c34.json", root / "frozen_start512.data", root / "cg_moment.cpp")},
        "source_code_hashes": {str(path.relative_to(root)): _sha(path)
                               for path in sorted((root / "waterpot").glob("*.py"))},
        "limitations": ["c34 is serial", "orthogonal cells only", "GPU and MPI execution are out of scope"]
    }
    report["environment_sha256"] = hashlib.sha256(json.dumps(report, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return report


def _sha(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
