"""Content-addressed artifacts and a compact SQLite provenance index."""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_CAP_BYTES = 25 * 1024**3


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


class Store:
    def __init__(self, root: Path, cap_bytes: int = DEFAULT_CAP_BYTES):
        self.root = Path(root)
        self.objects = self.root / "objects"
        self.db_path = self.root / "index.sqlite3"
        self.cap_bytes = int(cap_bytes)

    def connect(self) -> sqlite3.Connection:
        self.root.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path)
        connection.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS runs (
          id TEXT PRIMARY KEY, request_hash TEXT NOT NULL, independent INTEGER NOT NULL,
          status TEXT NOT NULL, record_json TEXT NOT NULL, created_at TEXT NOT NULL,
          UNIQUE(request_hash, independent)
        );
        CREATE TABLE IF NOT EXISTS artifacts (
          sha256 TEXT PRIMARY KEY, bytes INTEGER NOT NULL, path TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS run_artifacts (
          run_id TEXT NOT NULL REFERENCES runs(id), sha256 TEXT NOT NULL REFERENCES artifacts(sha256),
          role TEXT NOT NULL, PRIMARY KEY(run_id, sha256, role)
        );
        CREATE TABLE IF NOT EXISTS metrics (
          run_id TEXT NOT NULL REFERENCES runs(id), name TEXT NOT NULL, value REAL NOT NULL,
          units TEXT NOT NULL, uncertainty REAL, ess REAL, analysis_revision TEXT NOT NULL,
          PRIMARY KEY(run_id, name, analysis_revision)
        );
        """)
        return connection

    def usage_bytes(self) -> int:
        if not self.objects.exists():
            return 0
        return sum(path.stat().st_size for path in self.objects.rglob("*") if path.is_file())

    def preflight(self, requested_bytes: int) -> None:
        if requested_bytes < 0:
            raise ValueError("requested bytes cannot be negative")
        if self.usage_bytes() + requested_bytes > self.cap_bytes:
            raise RuntimeError(f"artifact cap would be exceeded ({self.cap_bytes} bytes)")

    def add_artifact(self, source: Path) -> dict:
        source = Path(source)
        digest = sha256_file(source)
        size = source.stat().st_size
        destination = self.objects / digest[:2] / digest[2:]
        reused = destination.exists()
        if not reused:
            self.preflight(size)
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_suffix(".partial")
            shutil.copyfile(source, temporary)
            if sha256_file(temporary) != digest:
                temporary.unlink(missing_ok=True)
                raise IOError("artifact checksum changed during copy")
            temporary.replace(destination)
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO artifacts VALUES (?, ?, ?, ?)", (digest, size, str(destination), now))
        return {"sha256": digest, "bytes": size, "path": str(destination), "reused": reused}

    @staticmethod
    def request_hash(record: dict) -> str:
        ignored = {"id", "status", "created_at", "failure"}
        payload = {key: value for key, value in record.items() if key not in ignored}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def register_run(self, record: dict, *, independent: int = 0) -> tuple[str, bool]:
        request_hash = self.request_hash(record)
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as db:
            existing = db.execute("SELECT id FROM runs WHERE request_hash=? AND independent=?", (request_hash, independent)).fetchone()
            if existing:
                return existing[0], True
            run_id = record["id"]
            db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?)", (run_id, request_hash, independent, record["status"], json.dumps(record, sort_keys=True), now))
        return run_id, False

    def get_run(self, run_id: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT record_json FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise KeyError(run_id)
        return json.loads(row[0])

    def update_run(self, run_id: str, status: str, *, failure: str | None = None, checkpoint_sha256: str | None = None) -> dict:
        if status not in {"planned", "running", "complete", "failed", "inconclusive"}:
            raise ValueError("invalid run status")
        record = self.get_run(run_id)
        record["status"] = status
        if failure is not None:
            record["failure"] = failure
        if checkpoint_sha256 is not None:
            record["checkpoint_sha256"] = checkpoint_sha256
        with self.connect() as db:
            db.execute("UPDATE runs SET status=?, record_json=? WHERE id=?", (status, json.dumps(record, sort_keys=True), run_id))
        return record

    def attach_artifact(self, run_id: str, sha256: str, role: str) -> None:
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO run_artifacts VALUES (?, ?, ?)", (run_id, sha256, role))

    def record_metric(self, run_id: str, name: str, value: float, units: str, *, uncertainty: float | None, ess: float | None, analysis_revision: str) -> None:
        if uncertainty is None or ess is None:
            raise ValueError("reported audit metrics require uncertainty and effective sample size")
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO metrics VALUES (?, ?, ?, ?, ?, ?, ?)", (run_id, name, float(value), units, float(uncertainty), float(ess), analysis_revision))
