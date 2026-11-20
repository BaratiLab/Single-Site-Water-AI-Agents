"""Content-addressed artifacts and a compact SQLite provenance index."""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import stat
import uuid
import re
from contextlib import contextmanager
from datetime import timedelta
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_CAP_BYTES = 25 * 1024**3
DEFAULT_FILESYSTEM_HEADROOM_BYTES = 1024**3


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


class Store:
    def __init__(self, root: Path, cap_bytes: int = DEFAULT_CAP_BYTES,
                 filesystem_headroom_bytes: int = DEFAULT_FILESYSTEM_HEADROOM_BYTES,
                 *, namespace: str = "campaign"):
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", namespace):
            raise ValueError("invalid store namespace")
        self.root = Path(root)
        self.namespace = namespace
        self.objects = self.root / "objects"
        self.db_path = self.root / "index.sqlite3"
        self.cap_bytes = int(cap_bytes)
        self.filesystem_headroom_bytes = int(filesystem_headroom_bytes)
        if self.filesystem_headroom_bytes < 0:
            raise ValueError("filesystem headroom cannot be negative")

    @classmethod
    def for_namespace(cls, root: Path, namespace: str, **kwargs) -> "Store":
        """Create a physically separate registry and object store for one namespace."""
        return cls(Path(root) / "namespaces" / namespace, namespace=namespace, **kwargs)

    def _filesystem_preflight(self, requested_and_reserved_bytes: int) -> None:
        free = shutil.disk_usage(self.root).free
        if requested_and_reserved_bytes + self.filesystem_headroom_bytes > free:
            raise RuntimeError(
                "filesystem headroom would be exhausted "
                f"({free} free, {self.filesystem_headroom_bytes} reserved for safety)")

    def connect(self) -> sqlite3.Connection:
        self.root.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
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
        CREATE TABLE IF NOT EXISTS imported_plans (
          sha256 TEXT PRIMARY KEY, path TEXT NOT NULL, plan_json TEXT NOT NULL,
          imported_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS plan_jobs (
          plan_sha256 TEXT NOT NULL REFERENCES imported_plans(sha256),
          job_id TEXT NOT NULL, job_json TEXT NOT NULL,
          PRIMARY KEY(plan_sha256, job_id)
        );
        CREATE TABLE IF NOT EXISTS run_dependencies (
          run_id TEXT NOT NULL REFERENCES runs(id), required_job_id TEXT NOT NULL,
          required_status TEXT NOT NULL DEFAULT 'complete',
          PRIMARY KEY(run_id, required_job_id)
        );
        CREATE TABLE IF NOT EXISTS attempts (
          run_id TEXT NOT NULL REFERENCES runs(id), attempt INTEGER NOT NULL,
          status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
          environment_sha256 TEXT, exit_code INTEGER, failure_class TEXT,
          staging_path TEXT NOT NULL, record_json TEXT NOT NULL,
          PRIMARY KEY(run_id, attempt)
        );
        CREATE TABLE IF NOT EXISTS worker_leases (
          run_id TEXT PRIMARY KEY REFERENCES runs(id), worker_id TEXT NOT NULL,
          physical_core INTEGER, acquired_at TEXT NOT NULL, expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reservations (
          id TEXT PRIMARY KEY, run_id TEXT NOT NULL, bytes INTEGER NOT NULL,
          created_at TEXT NOT NULL, released_at TEXT
        );
        CREATE TABLE IF NOT EXISTS equivalence_records (
          alias TEXT PRIMARY KEY, reference TEXT NOT NULL, status TEXT NOT NULL,
          record_json TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS campaign_approvals (
          gate TEXT PRIMARY KEY, status TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
          record_json TEXT NOT NULL, created_at TEXT NOT NULL
        );
        """)
        return connection

    def usage_bytes(self) -> int:
        if not self.objects.exists():
            return 0
        total = 0
        for path in self.objects.rglob("*"):
            try:
                metadata = path.stat()
            except FileNotFoundError:
                # Concurrent artifact commits atomically rename .partial files.
                continue
            if stat.S_ISREG(metadata.st_mode):
                total += metadata.st_size
        return total

    def preflight(self, requested_bytes: int) -> None:
        if requested_bytes < 0:
            raise ValueError("requested bytes cannot be negative")
        with self.connect() as db:
            reserved = db.execute("SELECT COALESCE(SUM(bytes), 0) FROM reservations WHERE released_at IS NULL").fetchone()[0]
        if self.usage_bytes() + reserved + requested_bytes > self.cap_bytes:
            raise RuntimeError(f"artifact cap would be exceeded ({self.cap_bytes} bytes)")
        self._filesystem_preflight(reserved + requested_bytes)

    def reserve(self, run_id: str, requested_bytes: int) -> str:
        self.preflight(requested_bytes)
        reservation_id = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            reserved = db.execute("SELECT COALESCE(SUM(bytes), 0) FROM reservations WHERE released_at IS NULL").fetchone()[0]
            if self.usage_bytes() + reserved + requested_bytes > self.cap_bytes:
                raise RuntimeError(f"artifact cap would be exceeded ({self.cap_bytes} bytes)")
            self._filesystem_preflight(reserved + requested_bytes)
            db.execute("INSERT INTO reservations VALUES (?, ?, ?, ?, NULL)", (reservation_id, run_id, requested_bytes, _now()))
        return reservation_id

    def release_reservation(self, reservation_id: str) -> None:
        with self.connect() as db:
            db.execute("UPDATE reservations SET released_at=? WHERE id=? AND released_at IS NULL", (_now(), reservation_id))

    def add_artifact(self, source: Path, *, reservation_id: str | None = None) -> dict:
        source = Path(source)
        digest = sha256_file(source)
        size = source.stat().st_size
        destination = self.objects / digest[:2] / digest[2:]
        reused = destination.exists()
        if not reused:
            if reservation_id is None:
                self.preflight(size)
            else:
                with self.connect() as db:
                    reservation = db.execute("SELECT bytes FROM reservations WHERE id=? AND released_at IS NULL", (reservation_id,)).fetchone()
                if reservation is None or size > reservation[0]:
                    raise RuntimeError("artifact is not covered by an active reservation")
                if self.usage_bytes() + size > self.cap_bytes:
                    raise RuntimeError(f"artifact cap would be exceeded ({self.cap_bytes} bytes)")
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
        # checkpoint_sha256 is terminal run state, not part of the request.
        ignored = {"id", "status", "created_at", "failure", "checkpoint_sha256"}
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

    def import_plan(self, plan: dict, *, path: str = "<memory>") -> tuple[str, bool]:
        payload = json.dumps(plan, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(payload.encode()).hexdigest()
        declared = plan.get("plan_sha256")
        if declared and declared != digest:
            # A plan hash is defined over the document without its self-reference.
            unsigned = dict(plan)
            unsigned.pop("plan_sha256", None)
            unsigned_hash = hashlib.sha256(json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            if declared != unsigned_hash:
                raise ValueError("plan SHA-256 does not match its content")
            digest = declared
        jobs = plan.get("jobs")
        if not isinstance(jobs, list) or not jobs:
            raise ValueError("plan must contain at least one job")
        if len({job.get("id") for job in jobs}) != len(jobs) or any(not job.get("id") for job in jobs):
            raise ValueError("plan job IDs must be present and unique")
        with self.connect() as db:
            exists = db.execute("SELECT 1 FROM imported_plans WHERE sha256=?", (digest,)).fetchone() is not None
            db.execute("INSERT OR IGNORE INTO imported_plans VALUES (?, ?, ?, ?)", (digest, path, payload, _now()))
            for job in jobs:
                db.execute("INSERT OR IGNORE INTO plan_jobs VALUES (?, ?, ?)", (digest, job["id"], json.dumps(job, sort_keys=True)))
                equivalence = db.execute("SELECT status FROM equivalence_records WHERE alias=?", (job.get("model"),)).fetchone()
                unavailable = _unavailable_alias(job) or (job.get("conditional_on_equivalence") and
                                                           (equivalence is None or equivalence[0] != "passed"))
                record = {"schema_version": 1, "kind": "run", "id": job["id"],
                          "plan_sha256": digest, **job,
                          "status": "skipped" if unavailable else "planned"}
                self._register_run_db(db, record, independent=int(job.get("replica", 0)))
                for dependency in job.get("requires", []):
                    required_status = job.get("required_dependency_status") or "complete"
                    db.execute("INSERT OR IGNORE INTO run_dependencies VALUES (?, ?, ?)", (job["id"], dependency, required_status))
        return digest, exists

    def _register_run_db(self, db: sqlite3.Connection, record: dict, independent: int) -> None:
        request_hash = self.request_hash(record)
        existing_id = db.execute("SELECT id FROM runs WHERE id=?", (record["id"],)).fetchone()
        if existing_id:
            existing = json.loads(db.execute("SELECT record_json FROM runs WHERE id=?", (record["id"],)).fetchone()[0])
            if self.request_hash(existing) != request_hash:
                raise ValueError(f"job ID collision: {record['id']}")
            return
        db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?)", (record["id"], request_hash, independent, record["status"], json.dumps(record, sort_keys=True), _now()))

    def dependencies_satisfied(self, run_id: str) -> bool:
        with self.connect() as db:
            rows = db.execute("SELECT required_job_id, required_status FROM run_dependencies WHERE run_id=?", (run_id,)).fetchall()
            for row in rows:
                status = db.execute("SELECT status FROM runs WHERE id=?", (row[0],)).fetchone()
                if status is None or status[0] != row[1]:
                    return False
        return True

    def start_attempt(self, run_id: str, staging_path: Path, *, environment_sha256: str | None = None) -> int:
        record = self.get_run(run_id)
        if record["status"] == "complete":
            raise RuntimeError("completed runs are immutable")
        if record["status"] == "skipped":
            raise RuntimeError("skipped implementation is not executable")
        if not self.dependencies_satisfied(run_id):
            raise RuntimeError("unmet dependency")
        with self.connect() as db:
            attempt = db.execute("SELECT COALESCE(MAX(attempt), 0) + 1 FROM attempts WHERE run_id=?", (run_id,)).fetchone()[0]
            db.execute("INSERT INTO attempts VALUES (?, ?, 'running', ?, NULL, ?, NULL, NULL, ?, ?)", (run_id, attempt, _now(), environment_sha256, str(staging_path), "{}"))
        self.update_run(run_id, "running")
        return attempt

    def next_attempt(self, run_id: str) -> int:
        with self.connect() as db:
            return int(db.execute("SELECT COALESCE(MAX(attempt), 0) + 1 FROM attempts WHERE run_id=?", (run_id,)).fetchone()[0])

    def attempts_for_run(self, run_id: str) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT attempt,status,started_at,finished_at,environment_sha256,exit_code,failure_class,staging_path,record_json FROM attempts WHERE run_id=? ORDER BY attempt",
                              (run_id,)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item.pop("record_json"))
            result.append(item)
        return result

    def finish_chunk_attempt(self, run_id: str, attempt: int, details: dict) -> None:
        """Persist a successful adaptive chunk without finalizing its parent run."""
        with self.connect() as db:
            db.execute("UPDATE attempts SET status='chunk-complete', finished_at=?, exit_code=0, record_json=? WHERE run_id=? AND attempt=?",
                       (_now(), json.dumps(details, sort_keys=True), run_id, attempt))
        self.update_run(run_id, "planned")

    def artifacts_for_run(self, run_id: str, role: str | None = None) -> list[dict]:
        query = "SELECT a.sha256, a.bytes, a.path, ra.role FROM run_artifacts ra JOIN artifacts a ON a.sha256=ra.sha256 WHERE ra.run_id=?"
        params: tuple = (run_id,)
        if role is not None:
            query += " AND ra.role=?"
            params = (run_id, role)
        with self.connect() as db:
            return [dict(row) for row in db.execute(query, params)]

    def finish_attempt(self, run_id: str, attempt: int, status: str, *, exit_code: int | None = None,
                       failure_class: str | None = None, details: dict | None = None) -> None:
        if status not in {"complete", "failed", "inconclusive", "interrupted"}:
            raise ValueError("invalid terminal attempt status")
        with self.connect() as db:
            db.execute("UPDATE attempts SET status=?, finished_at=?, exit_code=?, failure_class=?, record_json=? WHERE run_id=? AND attempt=?",
                       (status, _now(), exit_code, failure_class, json.dumps(details or {}, sort_keys=True), run_id, attempt))
        self.update_run(run_id, status, failure=failure_class)

    def acquire_lease(self, run_id: str, worker_id: str, physical_core: int | None, *, seconds: int = 120) -> None:
        now = datetime.now(timezone.utc)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            active = db.execute("SELECT run_id FROM worker_leases WHERE physical_core=? AND expires_at>?", (physical_core, now.isoformat())).fetchone() if physical_core is not None else None
            if active and active[0] != run_id:
                raise RuntimeError(f"physical core {physical_core} is already leased")
            db.execute("INSERT OR REPLACE INTO worker_leases VALUES (?, ?, ?, ?, ?)", (run_id, worker_id, physical_core, now.isoformat(), (now + timedelta(seconds=seconds)).isoformat()))

    def recover_expired_leases(self) -> list[str]:
        now = _now()
        recovered = []
        with self.connect() as db:
            rows = db.execute("SELECT run_id FROM worker_leases WHERE expires_at<=?", (now,)).fetchall()
            for row in rows:
                status = db.execute("SELECT status FROM runs WHERE id=?", (row[0],)).fetchone()
                if status and status[0] == "running":
                    record = json.loads(db.execute("SELECT record_json FROM runs WHERE id=?", (row[0],)).fetchone()[0])
                    record["status"] = "interrupted"
                    record["failure"] = "expired-worker-lease"
                    db.execute("UPDATE runs SET status='interrupted', record_json=? WHERE id=?", (json.dumps(record, sort_keys=True), row[0]))
                    db.execute("UPDATE attempts SET status='interrupted', finished_at=?, failure_class='expired-worker-lease' WHERE run_id=? AND status='running'", (now, row[0]))
                    recovered.append(row[0])
            db.execute("DELETE FROM worker_leases WHERE expires_at<=?", (now,))
        return recovered

    def list_runs(self) -> list[dict]:
        self.recover_expired_leases()
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute("SELECT record_json FROM runs ORDER BY created_at, id")]

    def record_equivalence(self, alias: str, reference: str, status: str, record: dict) -> None:
        if status not in {"passed", "failed"}:
            raise ValueError("equivalence status must be passed or failed")
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO equivalence_records VALUES (?, ?, ?, ?, ?)",
                       (alias, reference, status, json.dumps(record, sort_keys=True), _now()))

    def equivalence_passed(self, alias: str) -> bool:
        with self.connect() as db:
            row = db.execute("SELECT status FROM equivalence_records WHERE alias=?", (alias,)).fetchone()
        return row is not None and row[0] == "passed"

    @contextmanager
    def exclusive_lock(self, name: str):
        """Cross-process, non-blocking lock used by matched benchmark pairs."""
        import fcntl

        lock_dir = self.root / "locks"
        lock_dir.mkdir(parents=True, exist_ok=True)
        path = lock_dir / f"{name}.lock"
        handle = path.open("a+")
        try:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError(f"exclusive lock is already held: {name}") from exc
            handle.seek(0)
            handle.truncate()
            handle.write(json.dumps({"pid": __import__("os").getpid(), "acquired_at": _now()}) + "\n")
            handle.flush()
            yield path
        finally:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()

    def record_approval(self, gate: str, evidence_sha256: str, record: dict) -> None:
        if gate != "eos-manual-review":
            raise ValueError("unknown campaign approval gate")
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO campaign_approvals VALUES (?, 'approved', ?, ?, ?)",
                       (gate, evidence_sha256, json.dumps(record, sort_keys=True), _now()))

    def approval(self, gate: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT status,evidence_sha256,record_json,created_at FROM campaign_approvals WHERE gate=?",
                             (gate,)).fetchone()
        if row is None:
            return None
        return {"gate": gate, "status": row[0], "evidence_sha256": row[1],
                "record": json.loads(row[2]), "created_at": row[3]}

    def get_run(self, run_id: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT record_json FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise KeyError(run_id)
        return json.loads(row[0])

    def update_run(self, run_id: str, status: str, *, failure: str | None = None, checkpoint_sha256: str | None = None) -> dict:
        if status not in {"planned", "running", "interrupted", "complete", "failed", "inconclusive", "skipped", "waived"}:
            raise ValueError("invalid run status")
        record = self.get_run(run_id)
        if record["status"] == "complete" and status != "complete":
            raise RuntimeError("completed runs are immutable")
        record["status"] = status
        if status == "complete":
            record.pop("failure", None)
        if failure is not None:
            record["failure"] = failure
        if checkpoint_sha256 is not None:
            record["checkpoint_sha256"] = checkpoint_sha256
        with self.connect() as db:
            db.execute("UPDATE runs SET status=?, record_json=? WHERE id=?", (status, json.dumps(record, sort_keys=True), run_id))
        return record

    def waive_run(self, run_id: str, *, reason: str, authority: str) -> dict:
        if not reason.strip() or not authority.strip():
            raise ValueError("waivers require a reason and authority")
        record = self.get_run(run_id)
        if record["status"] == "complete":
            raise RuntimeError("a completed run cannot be replaced by a waiver")
        record["status"] = "waived"
        record.pop("failure", None)
        record["waiver"] = {"reason": reason.strip(), "authority": authority.strip(),
                            "recorded_at": _now(), "evidence": "not-collected"}
        with self.connect() as db:
            db.execute("UPDATE runs SET status='waived', record_json=? WHERE id=?",
                       (json.dumps(record, sort_keys=True), run_id))
        return record

    def attach_artifact(self, run_id: str, sha256: str, role: str) -> None:
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO run_artifacts VALUES (?, ?, ?)", (run_id, sha256, role))

    def record_metric(self, run_id: str, name: str, value: float, units: str, *, uncertainty: float | None, ess: float | None, analysis_revision: str) -> None:
        if uncertainty is None or ess is None:
            raise ValueError("reported audit metrics require uncertainty and effective sample size")
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO metrics VALUES (?, ?, ?, ?, ?, ?, ?)", (run_id, name, float(value), units, float(uncertainty), float(ess), analysis_revision))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _unavailable_alias(job: dict) -> bool:
    return bool(job.get("conditional_on_implementation") or
                job.get("conditional_on_qualification") or
                job.get("model_execution", {}).get("implementation_status") not in {None, "ready"})
