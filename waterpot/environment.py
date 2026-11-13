from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def _command(args: list[str], env: dict[str, str] | None = None) -> str | None:
    try:
        return subprocess.run(args, text=True, capture_output=True, timeout=15, check=False, env=env).stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def doctor(root: Path) -> dict:
    project_lmp = root / "build/lammps-install/bin/lmp"
    lmp = str(project_lmp) if project_lmp.exists() else shutil.which("lmp")
    lmp_env = os.environ.copy()
    if project_lmp.exists():
        library = str(root / "build/lammps-install/lib")
        lmp_env["LD_LIBRARY_PATH"] = library + (":" + lmp_env["LD_LIBRARY_PATH"] if lmp_env.get("LD_LIBRARY_PATH") else "")
    lmp_help = _command([lmp, "-h"], lmp_env) if lmp else None
    cxx = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    git_head = _command(["git", "-C", str(root), "rev-parse", "HEAD"])
    return {
        "schema_version": 1,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "cpu_count": os.cpu_count(),
        "cpu": _command(["lscpu"]),
        "compiler": {"path": cxx, "version": _command([cxx, "--version"]) if cxx else None},
        "lammps": {"path": lmp, "help_available": bool(lmp_help), "version": lmp_help.splitlines()[0] if lmp_help else None, "pinned_source": "stable_22Jul2025_update3", "build": {"shared": True, "mpi": False, "openmp": False, "manybody": True, "plugin": True}},
        "source_commit": git_head,
        "conda_prefix": os.environ.get("CONDA_PREFIX"),
        "plugin": {"path": str(root / "build/cg_joint_rebuilt.so"), "built": (root / "build/cg_joint_rebuilt.so").exists()},
        "limitations": ["c34 is serial", "orthogonal cells only", "GPU and MPI execution are out of scope"]
    }
