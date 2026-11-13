from __future__ import annotations

import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

from .store import sha256_file


def verify(root: Path) -> dict:
    root = Path(root)
    release = json.loads((root / "provenance/release.json").read_text())
    results, ok = [], True
    for name, expected in release["files"].items():
        path = root / name
        if not path.exists():
            results.append({"path": name, "status": "missing", "expected": expected})
            ok = False
            continue
        actual = sha256_file(path)
        status = "verified" if actual == expected else "mismatch"
        ok &= status == "verified"
        results.append({"path": name, "status": status, "expected": expected, "actual": actual})
    manifest = json.loads((root / "DATA_MANIFEST.json").read_text())
    archive_results = []
    for entry in manifest["parts"]:
        path = root / entry["file"]
        if not path.exists():
            archive_results.append({"path": entry["file"], "status": "not-downloaded"})
            continue
        actual = sha256_file(path)
        status = "verified" if actual == entry["sha256"] and path.stat().st_size == entry["bytes"] else "mismatch"
        if status == "verified":
            with zipfile.ZipFile(path) as archive:
                status = "verified" if archive.testzip() is None else "corrupt"
        ok &= status == "verified"
        archive_results.append({"path": entry["file"], "status": status, "actual": actual})
    tag_status = "unavailable"
    try:
        tag = subprocess.run(["git", "rev-list", "-n", "1", release["baseline"]], cwd=root, text=True, capture_output=True, check=True).stdout.strip()
        tag_status = "verified" if tag == release["tag_commit"] else "mismatch"
        ok &= tag_status == "verified"
    except (OSError, subprocess.CalledProcessError):
        ok = False
    return {
        "status": "verified" if ok else "failed",
        "baseline": release["baseline"],
        "tag_commit": release["tag_commit"],
        "tag_status": tag_status,
        "files": results,
        "release_archives": archive_results,
        "available_archive_count": sum(x["status"] != "not-downloaded" for x in archive_results),
        "coordinate_evidence_regenerated": False,
        "coordinate_count_attributed": release["coordinate_count_attributed"]
    }


def verify_archive_members(root: Path) -> dict:
    expected = json.loads((root / "provenance/archive-members.json").read_text())
    results, ok = [], True
    for archive_name, members in expected.items():
        with zipfile.ZipFile(root / archive_name) as archive:
            for name, digest in members.items():
                actual = hashlib.sha256(archive.read(name)).hexdigest()
                match = actual == digest
                ok &= match
                results.append({"archive": archive_name, "member": name, "status": "verified" if match else "mismatch", "sha256": actual})
    return {"status": "verified" if ok else "failed", "comparisons": "exact-byte", "members": results}
