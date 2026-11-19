"""Deterministic, auditable orchestration for the c35 potential search.

This module deliberately does not run molecular dynamics.  It owns the durable
queue and decision rules; an evaluator may claim queued work and return signed
metric records.  Keeping that boundary small prevents either an optimizer or an
LLM review from bypassing the campaign gates.
"""
from __future__ import annotations

import json
import hashlib
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence



def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def content_hash(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


COEFFICIENT_BOUNDS: dict[str, tuple[float, float]] = {
    "K1": (-0.30, 0.10), "K2": (-4.0, -1.0), "h4": (0.10, 0.50),
    "A4": (3.0, 9.0), "l0": (450.0, 750.0), "n0": (2.30, 2.80),
    "rd": (4.8, 6.0), "angular_scale": (0.80, 1.20),
    "radial_core": (-1.0, 1.0), "radial_first_shell": (-1.0, 1.0),
    "radial_shell_balance": (-1.0, 1.0), "radial_tail": (-1.0, 1.0),
}
FORBIDDEN_COEFFICIENTS = {"h3", "A3", "l1", "l2"}
FAMILIES = {
    "radial": {"radial_core", "radial_first_shell", "radial_shell_balance", "radial_tail"},
    "coordination": {"K1", "K2", "n0", "rd"},
    "angular": {"h4", "A4", "l0", "angular_scale"},
}
PHASE_CAP_PS = {
    "sensitivity": 250_000.0, "coefficients": 1_750_000.0,
    "symbolic": 1_250_000.0, "development": 750_000.0,
    "blind": 750_000.0, "recovery": 250_000.0,
}
GLOBAL_MD_CAP_PS = 5_000_000.0
TASK_CAP = 100
ALLOWED_AST_OPS = {"add", "sub", "mul", "div", "pow", "neg", "exp"}
TERMINAL = {"passed", "failed", "inconclusive", "rejected"}
FINAL_EVALUATION_STATUSES = TERMINAL | {"cancelled"}
TIER_0_CHECKS = {
    "schema_units_bounds", "invariance", "content_identity", "force_finite_difference",
    "six_component_virial", "cutoff_continuity", "pair_scan", "cluster_scan",
    "volume_scan", "coordination_scan", "lower_bounded_embedding", "operation_limit",
    "cutoff_limit", "normal_configuration", "stressed_configuration",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _finite_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def validate_symbolic_ast(node: object, *, parameters: set[str] | None = None) -> None:
    """Validate the small, non-executable symbolic grammar accepted from agents."""
    parameters = parameters or set()
    if _finite_number(node):
        return
    if isinstance(node, str):
        if node not in parameters and node not in {"r", "coordination", "cos_theta", "baseline"}:
            raise ValueError(f"unknown symbolic name: {node}")
        return
    if not isinstance(node, dict) or set(node) - {"op", "args"} or node.get("op") not in ALLOWED_AST_OPS:
        raise ValueError("symbolic form is not in the canonical AST grammar")
    args = node.get("args")
    if not isinstance(args, list) or not args:
        raise ValueError("symbolic AST operations require arguments")
    if node["op"] in {"neg", "exp"} and len(args) != 1:
        raise ValueError(f"{node['op']} requires one argument")
    if node["op"] in {"sub", "div", "pow"} and len(args) != 2:
        raise ValueError(f"{node['op']} requires two arguments")
    for child in args:
        validate_symbolic_ast(child, parameters=parameters)


def canonical_symbolic_ast(node: object, *, parameters: set[str]) -> object:
    validate_symbolic_ast(node, parameters=parameters)
    if not isinstance(node, dict):
        return node
    normalized = {"op": node["op"], "args": [canonical_symbolic_ast(x, parameters=parameters)
                                                for x in node["args"]]}
    if normalized["op"] in {"add", "mul"}:
        normalized["args"].sort(key=lambda value: canonical_json(value))
    return normalized


def canonical_candidate(candidate: Mapping[str, object], *, phase: str = "coefficients") -> dict:
    """Return validated identity-bearing candidate content (no mutable status)."""
    required = {"parent_id", "coefficients", "symbolic_form", "hypothesis", "bounds"}
    missing = required - candidate.keys()
    if missing:
        raise ValueError(f"candidate missing fields: {sorted(missing)}")
    coefficients = candidate["coefficients"]
    if not isinstance(coefficients, dict) or not coefficients:
        raise ValueError("candidate coefficients must be a non-empty object")
    unknown = set(coefficients) - set(COEFFICIENT_BOUNDS) - FORBIDDEN_COEFFICIENTS
    if phase == "symbolic":
        unknown = {name for name in unknown if name not in candidate.get("bounds", {})}
    if unknown:
        raise ValueError(f"unknown coefficients: {sorted(unknown)}")
    for name, value in coefficients.items():
        if not _finite_number(value):
            raise ValueError(f"coefficient {name} must be finite")
        if name in FORBIDDEN_COEFFICIENTS:
            if phase == "coefficients" and float(value) != 0.0:
                raise ValueError(f"{name} is a symbolic-form change and must remain zero")
            if phase == "symbolic" and float(value) != 0.0:
                declared = candidate["bounds"].get(name)
                if not isinstance(declared, list) or len(declared) != 2 or not all(_finite_number(x) for x in declared):
                    raise ValueError(f"activated symbolic coefficient {name} requires finite bounds")
                if not float(declared[0]) <= float(value) <= float(declared[1]):
                    raise ValueError(f"coefficient {name} is outside its symbolic bound")
            continue
        if name not in COEFFICIENT_BOUNDS:  # bounded symbolic parameter
            declared = candidate["bounds"].get(name)
            if not isinstance(declared, list) or len(declared) != 2 or not all(_finite_number(x) for x in declared):
                raise ValueError(f"new symbolic coefficient {name} requires finite bounds")
            low, high = declared
        else:
            low, high = COEFFICIENT_BOUNDS[name]
        if not low <= float(value) <= high:
            raise ValueError(f"coefficient {name} is outside [{low}, {high}]")
    bounds = candidate["bounds"]
    if not isinstance(bounds, dict):
        raise ValueError("candidate bounds must be an object")
    for name, declared in bounds.items():
        if (name not in COEFFICIENT_BOUNDS and phase != "symbolic") or not isinstance(declared, list) or len(declared) != 2:
            raise ValueError(f"invalid bound for {name}")
        safe = COEFFICIENT_BOUNDS.get(name, (-math.inf, math.inf))
        if not all(_finite_number(x) for x in declared) or declared[0] < safe[0] or declared[1] > safe[1] or declared[0] > declared[1]:
            raise ValueError(f"bound for {name} exceeds the frozen safe range")
    symbolic = candidate["symbolic_form"]
    if isinstance(symbolic, dict):
        symbolic = canonical_symbolic_ast(symbolic, parameters=set(coefficients))
    elif symbolic != "c34":
        raise ValueError("symbolic_form must be 'c34' or a canonical AST")
    hypothesis = candidate["hypothesis"]
    if not isinstance(hypothesis, str) or not hypothesis.strip():
        raise ValueError("candidate hypothesis is required")
    parent = candidate["parent_id"]
    if parent is not None and (not isinstance(parent, str) or not parent):
        raise ValueError("parent_id must be a non-empty string or null")
    return {
        "schema_version": 1, "kind": "candidate", "parent_id": parent,
        "coefficients": {key: float(coefficients[key]) for key in sorted(coefficients)},
        "symbolic_form": symbolic, "hypothesis": hypothesis.strip(),
        "bounds": {key: [float(x) for x in bounds[key]] for key in sorted(bounds)},
    }


def candidate_id(candidate: Mapping[str, object], *, phase: str = "coefficients") -> str:
    return content_hash(canonical_candidate(candidate, phase=phase))


def campaign_plan() -> dict:
    """Frozen public plan; its hash makes subsequent approval evidence precise."""
    plan = {
        "schema_version": 1, "kind": "c35-optimization-plan",
        "controller": {"md_workers": 4, "agent_workers": 3, "task_cap": TASK_CAP,
                       "artifact_cap_bytes": 25 * 1024**3, "global_md_cap_ps": GLOBAL_MD_CAP_PS},
        "phase_caps_ps": PHASE_CAP_PS,
        "coefficient_bounds": {k: list(v) for k, v in COEFFICIENT_BOUNDS.items()},
        "tier_a": {"sites": 512, "equilibration_ps": 10.0, "production_ps": 20.0,
                   "temperatures_K": [298.15], "densities_g_cm3": [0.98, 0.99705, 1.015],
                   "nve_ps": 5.0},
        "promotion": {"maximum_tier_b_per_generation": 3, "target_fraction": [0.10, 0.20]},
        "coefficient_optimizer": {"algorithm": "three-seed-differential-evolution-then-nelder-mead",
                                  "population_per_active_dimension": 8,
                                  "maximum_active_dimensions": 8, "maximum_concurrent_candidates": 4,
                                  "sentinel_generations": 5},
        "human_gates": ["symbolic-unlock", "finalist-freeze", "blind-open"],
        "model_routing": {
            "thermodynamics": ["gpt-5.6-sol", "high"], "structural": ["gpt-5.6-sol", "high"],
            "symbolic": ["gpt-5.6-sol", "xhigh"], "adversarial": ["gpt-5.6-sol", "xhigh"],
            "numerical": ["gpt-5.6-terra", "high"], "provenance": ["gpt-5.6-luna", "medium"]},
        "blind_states": {"sites": 4096, "temperatures_K": [293.15, 303.15],
                         "densities_g_cm3": [0.988525, 1.006025], "replicas": 3,
                         "npt_temperatures_K": [293.15, 303.15]},
    }
    plan["plan_sha256"] = content_hash(plan)
    return plan


class OptimizationRegistry:
    """Append-only candidate evidence and atomic budget/queue bookkeeping."""
    def __init__(self, root: Path):
        root = Path(root)
        self.path = root if root.suffix else root / "optimization.sqlite3"

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS candidates(
          id TEXT PRIMARY KEY, record_json TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS candidate_events(
          sequence INTEGER PRIMARY KEY AUTOINCREMENT, candidate_id TEXT NOT NULL REFERENCES candidates(id),
          status TEXT NOT NULL, evidence_id TEXT, details_json TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS evaluations(
          id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id), tier TEXT NOT NULL,
          status TEXT NOT NULL, phase TEXT NOT NULL, generation INTEGER NOT NULL DEFAULT 0,
          reserved_ps REAL NOT NULL, used_ps REAL, record_json TEXT, signature TEXT, created_at TEXT NOT NULL,
          UNIQUE(candidate_id,tier,generation));
        CREATE TABLE IF NOT EXISTS approvals(
          gate TEXT PRIMARY KEY, evidence_sha256 TEXT NOT NULL, details_json TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS agent_tasks(
          id TEXT PRIMARY KEY, request_sha256 TEXT UNIQUE NOT NULL, role TEXT NOT NULL, model TEXT NOT NULL,
          response_json TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS finalists(
          candidate_id TEXT PRIMARY KEY REFERENCES candidates(id), frozen_at TEXT NOT NULL,
          blind_opened_at TEXT);
        CREATE TABLE IF NOT EXISTS candidate_artifacts(
          candidate_id TEXT NOT NULL REFERENCES candidates(id), role TEXT NOT NULL,
          sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, path TEXT NOT NULL,
          created_at TEXT NOT NULL, PRIMARY KEY(candidate_id,role));
        CREATE TABLE IF NOT EXISTS evaluation_artifacts(
          evaluation_id TEXT NOT NULL REFERENCES evaluations(id), role TEXT NOT NULL,
          sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, path TEXT NOT NULL,
          created_at TEXT NOT NULL, PRIMARY KEY(evaluation_id,role));
        CREATE TABLE IF NOT EXISTS evaluation_extensions(
          evaluation_id TEXT NOT NULL REFERENCES evaluations(id), request_sha256 TEXT NOT NULL,
          additional_ps REAL NOT NULL, created_at TEXT NOT NULL,
          PRIMARY KEY(evaluation_id,request_sha256));
        CREATE TABLE IF NOT EXISTS optimizer_campaigns(
          id TEXT PRIMARY KEY, freeze_sha256 TEXT NOT NULL, protocol_sha256 TEXT NOT NULL,
          sentinel_candidate_id TEXT NOT NULL REFERENCES candidates(id), sentinel_reference_json TEXT NOT NULL,
          state_json TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS optimizer_bindings(
          campaign_id TEXT NOT NULL REFERENCES optimizer_campaigns(id), token TEXT NOT NULL,
          candidate_id TEXT NOT NULL REFERENCES candidates(id), created_at TEXT NOT NULL,
          PRIMARY KEY(campaign_id,token));
        CREATE TABLE IF NOT EXISTS optimizer_sentinels(
          campaign_id TEXT NOT NULL REFERENCES optimizer_campaigns(id), generation INTEGER NOT NULL,
          evaluation_id TEXT NOT NULL REFERENCES evaluations(id), status TEXT NOT NULL,
          record_json TEXT, created_at TEXT NOT NULL, PRIMARY KEY(campaign_id,generation));
        CREATE TABLE IF NOT EXISTS optimizer_events(
          sequence INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id TEXT NOT NULL REFERENCES optimizer_campaigns(id),
          kind TEXT NOT NULL, state_sha256 TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS evaluation_claims(
          evaluation_id TEXT PRIMARY KEY REFERENCES evaluations(id), worker_id TEXT NOT NULL,
          claimed_at TEXT NOT NULL, expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS optimization_workflows(
          id TEXT PRIMARY KEY, handoff TEXT NOT NULL, status TEXT NOT NULL,
          manifest_json TEXT NOT NULL, freeze_json TEXT, optimizer_campaign_id TEXT,
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS optimization_workflow_events(
          sequence INTEGER PRIMARY KEY AUTOINCREMENT,
          workflow_id TEXT NOT NULL REFERENCES optimization_workflows(id), kind TEXT NOT NULL,
          payload_json TEXT NOT NULL, created_at TEXT NOT NULL);
        """)
        return db

    def register_candidate(self, candidate: Mapping[str, object], *, phase: str = "coefficients") -> tuple[str, bool]:
        record = canonical_candidate(candidate, phase=phase)
        identifier = content_hash(record)
        record = {**record, "id": identifier}
        with self.connect() as db:
            exists = db.execute("SELECT 1 FROM candidates WHERE id=?", (identifier,)).fetchone() is not None
            db.execute("INSERT OR IGNORE INTO candidates VALUES (?,?,?)",
                       (identifier, canonical_json(record).decode(), _now()))
            if not exists:
                db.execute("INSERT INTO candidate_events(candidate_id,status,evidence_id,details_json,created_at) VALUES (?,'registered',NULL,'{}',?)",
                           (identifier, _now()))
        return identifier, exists

    def candidate(self, identifier: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT record_json FROM candidates WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise KeyError(identifier)
        return json.loads(row[0])

    def record_candidate_artifact(self, identifier: str, role: str, artifact: Mapping[str, object]) -> None:
        self.candidate(identifier)
        if role not in {"model-json", "parameter-file", "execution-profile"}:
            raise ValueError("unknown candidate artifact role")
        digest, size, path = artifact.get("sha256"), artifact.get("bytes"), artifact.get("path")
        if not isinstance(digest, str) or len(digest) != 64 or not isinstance(size, int) or size < 0 or not isinstance(path, str):
            raise ValueError("invalid candidate artifact record")
        with self.connect() as db:
            existing = db.execute(
                "SELECT sha256,bytes,path FROM candidate_artifacts WHERE candidate_id=? AND role=?",
                (identifier, role)).fetchone()
            if existing and tuple(existing) != (digest, size, path):
                raise RuntimeError("candidate artifact roles are immutable")
            db.execute("INSERT OR IGNORE INTO candidate_artifacts VALUES (?,?,?,?,?,?)",
                       (identifier, role, digest, size, path, _now()))

    def candidate_artifacts(self, identifier: str) -> list[dict]:
        self.candidate(identifier)
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT role,sha256,bytes,path,created_at FROM candidate_artifacts WHERE candidate_id=? ORDER BY role",
                (identifier,))]

    def record_evaluation_artifact(self, evaluation_id: str, role: str,
                                   artifact: Mapping[str, object]) -> None:
        if role not in {"tier-0-evidence", "tier-a-evidence", "tier-a-baseline", "tier-b-evidence",
                        "tier-b-supervisor-report",
                        "sensitivity-evidence", "sensitivity-freeze"}:
            raise ValueError("unknown evaluation artifact role")
        digest, size, path = artifact.get("sha256"), artifact.get("bytes"), artifact.get("path")
        if not isinstance(digest, str) or len(digest) != 64 or not isinstance(size, int) or size < 0 or not isinstance(path, str):
            raise ValueError("invalid evaluation artifact record")
        with self.connect() as db:
            if db.execute("SELECT 1 FROM evaluations WHERE id=?", (evaluation_id,)).fetchone() is None:
                raise KeyError(evaluation_id)
            existing = db.execute(
                "SELECT sha256,bytes,path FROM evaluation_artifacts WHERE evaluation_id=? AND role=?",
                (evaluation_id, role)).fetchone()
            if existing and tuple(existing) != (digest, size, path):
                raise RuntimeError("evaluation artifact roles are immutable")
            db.execute("INSERT OR IGNORE INTO evaluation_artifacts VALUES (?,?,?,?,?,?)",
                       (evaluation_id, role, digest, size, path, _now()))

    def evaluation_artifacts(self, evaluation_id: str) -> list[dict]:
        with self.connect() as db:
            if db.execute("SELECT 1 FROM evaluations WHERE id=?", (evaluation_id,)).fetchone() is None:
                raise KeyError(evaluation_id)
            return [dict(row) for row in db.execute(
                "SELECT role,sha256,bytes,path,created_at FROM evaluation_artifacts WHERE evaluation_id=? ORDER BY role",
                (evaluation_id,))]

    def claim_evaluation(self, tier: str, worker_id: str, *, lease_seconds: int = 900,
                         phase: str | None = None) -> dict | None:
        """Claim one queued evaluation with an expiring lease and a global four-worker cap."""
        if (tier not in {"0", "A", "B"} or not worker_id or lease_seconds < 1
                or (phase is not None and phase not in PHASE_CAP_PS)):
            raise ValueError("invalid evaluator claim")
        now = datetime.now(timezone.utc)
        expires = now.timestamp() + lease_seconds
        expires_at = datetime.fromtimestamp(expires, timezone.utc).isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM evaluation_claims WHERE expires_at<=?", (now.isoformat(),))
            if db.execute("SELECT COUNT(*) FROM evaluation_claims").fetchone()[0] >= 4:
                return None
            phase_clause = " AND e.phase=?" if phase is not None else ""
            parameters = (tier, phase) if phase is not None else (tier,)
            row = db.execute(
                "SELECT e.id,e.candidate_id,e.tier,e.phase,e.generation,e.reserved_ps "
                "FROM evaluations e LEFT JOIN evaluation_claims c ON c.evaluation_id=e.id "
                "WHERE e.tier=? AND e.status='queued' AND c.evaluation_id IS NULL"
                + phase_clause + " ORDER BY e.created_at,e.id LIMIT 1", parameters).fetchone()
            if row is None:
                return None
            db.execute("INSERT INTO evaluation_claims VALUES (?,?,?,?)",
                       (row["id"], worker_id, now.isoformat(), expires_at))
        return dict(row)

    def release_evaluation_claim(self, evaluation_id: str, worker_id: str) -> None:
        with self.connect() as db:
            row = db.execute("SELECT worker_id FROM evaluation_claims WHERE evaluation_id=?",
                             (evaluation_id,)).fetchone()
            if row is not None and row[0] != worker_id:
                raise RuntimeError("evaluation claim belongs to another worker")
            db.execute("DELETE FROM evaluation_claims WHERE evaluation_id=?", (evaluation_id,))

    def cancel_queued_evaluation(self, evaluation_id: str, *, reason: str,
                                 evaluator: str = "c35-controller") -> dict:
        """Cancel unclaimed duplicate work while retaining a signed audit record."""
        if not reason or not evaluator:
            raise ValueError("evaluation cancellation requires a reason and evaluator")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT candidate_id,tier,status,record_json FROM evaluations WHERE id=?",
                (evaluation_id,)).fetchone()
            if row is None:
                raise KeyError(evaluation_id)
            if row[2] == "cancelled":
                return json.loads(row[3])
            if row[2] != "queued":
                raise RuntimeError("only queued evaluations may be cancelled")
            if db.execute("SELECT 1 FROM evaluation_claims WHERE evaluation_id=?", (evaluation_id,)).fetchone():
                raise RuntimeError("claimed evaluations may not be cancelled")
            record = {"schema_version": 1, "kind": "metric", "evaluation_id": evaluation_id,
                      "candidate_id": row[0], "tier": row[1], "status": "cancelled",
                      "metrics": {"reason": reason}, "used_ps": 0.0, "evaluator": evaluator}
            signed = {**record, "signature": content_hash(record)}
            db.execute("UPDATE evaluations SET status='cancelled',used_ps=0,record_json=?,signature=? WHERE id=?",
                       (canonical_json(signed).decode(), signed["signature"], evaluation_id))
            db.execute("INSERT INTO candidate_events(candidate_id,status,evidence_id,details_json,created_at) "
                       "VALUES (?,?,?,?,?)", (row[0], f"tier-{row[1]}-cancelled", evaluation_id,
                                               canonical_json({"reason": reason}).decode(), _now()))
        return signed

    def status(self, identifier: str) -> str:
        with self.connect() as db:
            row = db.execute("SELECT status FROM candidate_events WHERE candidate_id=? ORDER BY sequence DESC LIMIT 1", (identifier,)).fetchone()
        if row is None:
            raise KeyError(identifier)
        return row[0]

    def transition(self, identifier: str, status: str, *, evidence_id: str | None = None,
                   details: Mapping[str, object] | None = None) -> None:
        self.candidate(identifier)
        with self.connect() as db:
            db.execute("INSERT INTO candidate_events(candidate_id,status,evidence_id,details_json,created_at) VALUES (?,?,?,?,?)",
                       (identifier, status, evidence_id, canonical_json(details or {}).decode(), _now()))

    def reserve_evaluation(self, identifier: str, tier: str, phase: str, requested_ps: float,
                           *, generation: int = 0) -> tuple[str, bool]:
        if tier not in {"0", "A", "B", "development", "blind"}:
            raise ValueError("unknown evaluation tier")
        if phase not in PHASE_CAP_PS or not _finite_number(requested_ps) or requested_ps < 0:
            raise ValueError("invalid evaluation reservation")
        evaluation_id = content_hash({"candidate": identifier, "tier": tier, "generation": generation})
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM evaluations WHERE id=?", (evaluation_id,)).fetchone():
                return evaluation_id, True
            used_phase = db.execute("SELECT COALESCE(SUM(COALESCE(used_ps,reserved_ps)),0) FROM evaluations WHERE phase=? AND status!='cancelled'", (phase,)).fetchone()[0]
            used_all = db.execute("SELECT COALESCE(SUM(COALESCE(used_ps,reserved_ps)),0) FROM evaluations WHERE status!='cancelled'").fetchone()[0]
            if used_phase + requested_ps > PHASE_CAP_PS[phase] or used_all + requested_ps > GLOBAL_MD_CAP_PS:
                raise RuntimeError("MD budget would be exceeded")
            db.execute("INSERT INTO evaluations VALUES (?,?,?,?,?,?,?,NULL,NULL,NULL,?)",
                       (evaluation_id, identifier, tier, "queued", phase, generation, float(requested_ps), _now()))
        return evaluation_id, False

    def extend_evaluation_reservation(self, evaluation_id: str, additional_ps: float,
                                      request_sha256: str) -> tuple[float, bool]:
        """Atomically reserve MD for an adaptive extension before it is launched."""
        if not _finite_number(additional_ps) or float(additional_ps) <= 0:
            raise ValueError("adaptive extension must reserve positive finite MD time")
        if (not isinstance(request_sha256, str) or len(request_sha256) != 64
                or any(character not in "0123456789abcdef" for character in request_sha256)):
            raise ValueError("adaptive extension request requires a SHA-256 identity")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT tier,phase,reserved_ps,status FROM evaluations WHERE id=?", (evaluation_id,)).fetchone()
            if row is None:
                raise KeyError(evaluation_id)
            if row[0] != "B" or row[3] != "queued":
                raise RuntimeError("only a queued Tier B evaluation may be extended")
            existing = db.execute(
                "SELECT additional_ps FROM evaluation_extensions WHERE evaluation_id=? AND request_sha256=?",
                (evaluation_id, request_sha256)).fetchone()
            if existing is not None:
                if float(existing[0]) != float(additional_ps):
                    raise RuntimeError("adaptive extension identity cannot be reused with a different budget")
                return float(row[2]), True
            used_phase = db.execute(
                "SELECT COALESCE(SUM(COALESCE(used_ps,reserved_ps)),0) FROM evaluations "
                "WHERE phase=? AND status!='cancelled'", (row[1],)).fetchone()[0]
            used_all = db.execute(
                "SELECT COALESCE(SUM(COALESCE(used_ps,reserved_ps)),0) FROM evaluations "
                "WHERE status!='cancelled'").fetchone()[0]
            if (used_phase + float(additional_ps) > PHASE_CAP_PS[row[1]]
                    or used_all + float(additional_ps) > GLOBAL_MD_CAP_PS):
                raise RuntimeError("MD budget would be exceeded")
            total = float(row[2]) + float(additional_ps)
            db.execute("UPDATE evaluations SET reserved_ps=? WHERE id=?", (total, evaluation_id))
            db.execute("INSERT INTO evaluation_extensions VALUES (?,?,?,?)",
                       (evaluation_id, request_sha256, float(additional_ps), _now()))
        return total, False

    def complete_evaluation(self, evaluation_id: str, status: str, metrics: Mapping[str, object],
                            *, used_ps: float, evaluator: str) -> dict:
        if status not in TERMINAL:
            raise ValueError("invalid evaluation outcome")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT candidate_id,tier,reserved_ps,status FROM evaluations WHERE id=?", (evaluation_id,)).fetchone()
            if row is None:
                raise KeyError(evaluation_id)
            if row[3] in FINAL_EVALUATION_STATUSES:
                return json.loads(db.execute("SELECT record_json FROM evaluations WHERE id=?", (evaluation_id,)).fetchone()[0])
            if not _finite_number(used_ps) or used_ps < 0 or used_ps > row[2]:
                raise ValueError("used MD time must be covered by the reservation")
            record = {"schema_version": 1, "kind": "metric", "evaluation_id": evaluation_id,
                      "candidate_id": row[0], "tier": row[1], "status": status,
                      "metrics": metrics, "used_ps": float(used_ps), "evaluator": evaluator}
            signature = content_hash(record)
            signed = {**record, "signature": signature}
            db.execute("UPDATE evaluations SET status=?,used_ps=?,record_json=?,signature=? WHERE id=?",
                       (status, used_ps, canonical_json(signed).decode(), signature, evaluation_id))
            db.execute("INSERT INTO candidate_events(candidate_id,status,evidence_id,details_json,created_at) VALUES (?,?,?,?,?)",
                       (row[0], f"tier-{row[1]}-{status}", evaluation_id, "{}", _now()))
        return signed

    def approve(self, gate: str, evidence_sha256: str, details: Mapping[str, object] | None = None) -> None:
        if gate not in {"symbolic-unlock", "finalist-freeze", "blind-open"}:
            raise ValueError("unknown optimization approval gate")
        if len(evidence_sha256) != 64 or any(c not in "0123456789abcdef" for c in evidence_sha256):
            raise ValueError("approval evidence must be a SHA-256")
        with self.connect() as db:
            existing = db.execute("SELECT evidence_sha256 FROM approvals WHERE gate=?", (gate,)).fetchone()
            if existing and existing[0] != evidence_sha256:
                raise RuntimeError("an approval cannot be replaced with different evidence")
            db.execute("INSERT OR IGNORE INTO approvals VALUES (?,?,?,?)",
                       (gate, evidence_sha256, canonical_json(details or {}).decode(), _now()))

    def approval(self, gate: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM approvals WHERE gate=?", (gate,)).fetchone()
        return dict(row) if row else None

    def record_agent_task(self, request: Mapping[str, object], response: Mapping[str, object], *,
                          role: str, model: str) -> tuple[str, bool]:
        validate_agent_response(response)
        request_sha = content_hash(request)
        task_id = content_hash({"request": request_sha, "role": role, "model": model})
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id FROM agent_tasks WHERE request_sha256=?", (request_sha,)).fetchone()
            if existing:
                return existing[0], True
            count = db.execute("SELECT COUNT(*) FROM agent_tasks").fetchone()[0]
            if count >= TASK_CAP:
                raise RuntimeError("Codex task budget exhausted")
            db.execute("INSERT INTO agent_tasks VALUES (?,?,?,?,?,?)",
                       (task_id, request_sha, role, model, canonical_json(response).decode(), _now()))
        return task_id, False

    def freeze_finalist(self, identifier: str, evidence_sha256: str) -> None:
        self.candidate(identifier)
        if self.status(identifier) != "tier-development-passed":
            raise RuntimeError("only a development-passed candidate may be frozen")
        with self.connect() as db:
            count = db.execute("SELECT COUNT(*) FROM finalists").fetchone()[0]
            if count and not db.execute("SELECT 1 FROM finalists WHERE candidate_id=?", (identifier,)).fetchone():
                raise RuntimeError("exactly one finalist may be frozen")
        self.approve("finalist-freeze", evidence_sha256, {"candidate_id": identifier})
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO finalists VALUES (?,?,NULL)", (identifier, _now()))

    def open_blind(self, approval_sha256: str) -> str:
        with self.connect() as db:
            rows = db.execute("SELECT candidate_id,blind_opened_at FROM finalists").fetchall()
            if len(rows) != 1:
                raise RuntimeError("one finalist must be frozen before opening blind data")
        self.approve("blind-open", approval_sha256)
        with self.connect() as db:
            if rows[0][1] is None:
                db.execute("UPDATE finalists SET blind_opened_at=? WHERE candidate_id=?", (_now(), rows[0][0]))
        return rows[0][0]

    def report(self) -> dict:
        with self.connect() as db:
            candidates = db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
            tasks = db.execute("SELECT COUNT(*) FROM agent_tasks").fetchone()[0]
            evaluations = [dict(row) for row in db.execute(
                "SELECT tier,status,COUNT(*) AS count,COALESCE(SUM(COALESCE(used_ps,reserved_ps)),0) AS md_ps FROM evaluations GROUP BY tier,status ORDER BY tier,status")]
            finalist = db.execute("SELECT candidate_id,blind_opened_at FROM finalists").fetchone()
        return {"status": "ready", "plan_sha256": campaign_plan()["plan_sha256"],
                "candidates": candidates, "agent_tasks": tasks, "task_cap": TASK_CAP,
                "evaluations": evaluations, "finalist": dict(finalist) if finalist else None}

    def blind_is_open(self) -> bool:
        with self.connect() as db:
            return db.execute("SELECT 1 FROM finalists WHERE blind_opened_at IS NOT NULL").fetchone() is not None


@dataclass(frozen=True)
class EvaluationReservation:
    id: str
    candidate_id: str
    tier: str
    reused: bool


class SearchController:
    """The sole scheduling facade used by optimizers and evaluator workers."""
    TIER_A_PS = 95.0  # three (10+20 ps) states and one 5 ps NVE check
    SENSITIVITY_PS = 155.0  # Tier A superset with two matched thermal states
    TIER_B_INITIAL_PS = 11_700.0  # 39 replicas x (100 ps equilibration + 200 ps production)

    def __init__(self, registry: OptimizationRegistry):
        self.registry = registry

    def submit_candidate(self, candidate: Mapping[str, object], *, phase: str = "coefficients",
                         generation: int = 0) -> tuple[str, bool]:
        if self.registry.blind_is_open():
            raise RuntimeError("candidate generation is frozen after blind opening")
        if phase == "symbolic" and self.registry.approval("symbolic-unlock") is None:
            raise RuntimeError("symbolic candidate registration requires human approval")
        identifier, reused = self.registry.register_candidate(candidate, phase=phase)
        if not reused:
            self.registry.reserve_evaluation(identifier, "0", phase, 0.0, generation=generation)
        return identifier, reused

    def record_tier_0(self, evaluation_id: str, checks: Mapping[str, object], *,
                      evaluator: str = "static-safety-v1") -> dict:
        passed, failures = tier_0_gate(checks)
        result = self.registry.complete_evaluation(
            evaluation_id, "passed" if passed else "rejected",
            {"checks": checks, "failures": failures}, used_ps=0.0, evaluator=evaluator)
        if passed:
            with self.registry.connect() as db:
                row = db.execute("SELECT candidate_id,phase,generation FROM evaluations WHERE id=?", (evaluation_id,)).fetchone()
            if row is None:
                raise KeyError(evaluation_id)
            reservation = self.SENSITIVITY_PS if row[1] == "sensitivity" else self.TIER_A_PS
            self.registry.reserve_evaluation(row[0], "A", row[1], reservation, generation=row[2])
        return result

    def record_tier_a(self, evaluation_id: str, metrics: Mapping[str, object], *, used_ps: float,
                      evaluator: str, supplemental: Mapping[str, object] | None = None) -> dict:
        passed, failures = tier_a_gate(metrics)
        return self.registry.complete_evaluation(
            evaluation_id, "passed" if passed else "rejected",
            {"values": metrics, "failures": failures, "supplemental": dict(supplemental or {})},
            used_ps=used_ps, evaluator=evaluator)

    def promote_generation(self, generation: int, rankings: Sequence[Mapping[str, object]], *,
                           phase: str = "coefficients",
                           tier_b_reservation_ps: float | None = None) -> list[EvaluationReservation]:
        """Promote only candidates with a signed, passing Tier A record."""
        eligible: list[Mapping[str, object]] = []
        with self.registry.connect() as db:
            for item in rankings:
                row = db.execute(
                    "SELECT status FROM evaluations WHERE candidate_id=? AND tier='A' "
                    "AND status='passed' ORDER BY created_at LIMIT 1",
                    (str(item["id"]),)).fetchone()
                if row and row[0] == "passed":
                    eligible.append(item)
        chosen = choose_tier_b(eligible)
        reservation = self.TIER_B_INITIAL_PS if tier_b_reservation_ps is None else float(tier_b_reservation_ps)
        reservations: list[EvaluationReservation] = []
        for identifier in chosen:
            evaluation_id, reused = self.registry.reserve_evaluation(
                identifier, "B", phase, reservation, generation=generation)
            reservations.append(EvaluationReservation(evaluation_id, identifier, "B", reused))
            if not reused:
                self.registry.transition(identifier, "tier-B-promoted", evidence_id=evaluation_id,
                                         details={"generation": generation})
        return reservations

    def reserve_tier_b_extension(self, evaluation_id: str, additional_ps: float,
                                 request_sha256: str) -> tuple[float, bool]:
        return self.registry.extend_evaluation_reservation(evaluation_id, additional_ps, request_sha256)

    def schedule_tier_a_sentinel(self, candidate_id: str, generation: int,
                                 *, phase: str = "coefficients") -> EvaluationReservation:
        if generation <= 0 or generation % 5:
            raise ValueError("c34 sentinel generation must be a positive multiple of five")
        with self.registry.connect() as db:
            safe = db.execute(
                "SELECT 1 FROM evaluations WHERE candidate_id=? AND tier='0' AND status='passed' LIMIT 1",
                (candidate_id,)).fetchone()
        if safe is None:
            raise RuntimeError("c34 sentinel requires prior passing Tier 0 evidence")
        evaluation_id, reused = self.registry.reserve_evaluation(
            candidate_id, "A", phase, self.TIER_A_PS, generation=generation)
        if not reused:
            self.registry.transition(candidate_id, "tier-A-sentinel-queued", evidence_id=evaluation_id,
                                     details={"generation": generation})
        return EvaluationReservation(evaluation_id, candidate_id, "A", reused)

    def record_tier_b(self, evaluation_id: str, properties_passed: bool,
                      precision_metrics: Mapping[str, Mapping[str, object]], *, used_ps: float,
                      evaluator: str, safety_failure: bool = False,
                      inconclusive: bool = False, pressure_half_width: bool = True) -> dict:
        precise, failures = tier_b_precision(
            precision_metrics, pressure_half_width=pressure_half_width)
        status = ("rejected" if safety_failure else
                  ("inconclusive" if inconclusive else
                   ("passed" if properties_passed and precise else ("inconclusive" if not precise else "rejected"))))
        return self.registry.complete_evaluation(
            evaluation_id, status,
            {"properties_passed": bool(properties_passed), "precision": precision_metrics,
             "precision_failures": failures, "safety_failure": bool(safety_failure),
             "inconclusive": bool(inconclusive)},
            used_ps=used_ps, evaluator=evaluator)

    def development_due(self) -> bool:
        with self.registry.connect() as db:
            completions = db.execute("SELECT COUNT(*) FROM evaluations WHERE tier='B' AND status='passed'").fetchone()[0]
            development = db.execute("SELECT COUNT(*) FROM evaluations WHERE tier='development'").fetchone()[0]
            all_training_pass = db.execute(
                "SELECT 1 FROM candidate_events WHERE status='all-training-gates-passed' LIMIT 1").fetchone() is not None
        return bool(all_training_pass or completions >= (development + 1) * 10)

    def schedule_development(self, candidates: Sequence[Mapping[str, object]], *,
                             reservation_ps: float, phase: str = "development") -> list[EvaluationReservation]:
        if not self.development_due():
            return []
        chosen = sorted(candidates, key=lambda item: (-float(item.get("expected_reduction", 0.0)),
                                                       str(item["id"])))[:3]
        result = []
        for item in chosen:
            evaluation_id, reused = self.registry.reserve_evaluation(
                str(item["id"]), "development", phase, reservation_ps)
            result.append(EvaluationReservation(evaluation_id, str(item["id"]), "development", reused))
        return result


def verify_signed_metric(record: Mapping[str, object]) -> bool:
    unsigned = dict(record)
    signature = unsigned.pop("signature", None)
    return isinstance(signature, str) and content_hash(unsigned) == signature


def validate_agent_response(response: Mapping[str, object]) -> None:
    required = {"findings", "hypotheses", "falsifying_tests", "recommended_action", "evidence_ids"}
    if set(response) != required or response.get("recommended_action") not in {"continue", "refine", "audit", "stop"}:
        raise ValueError("agent response does not match the review schema")
    if not all(isinstance(response[key], list) for key in required - {"recommended_action"}):
        raise ValueError("agent response list fields are invalid")
    if any("blind" in str(item).lower() for key in required - {"recommended_action"} for item in response[key]):
        raise ValueError("agent response attempts to access blind evidence")


TIER_A_LIMITS = {
    "central_pressure_abs_error_bar": (75.0, "max"),
    "pressure_screen_relative_to_c34": (1.25, "max"),
    "cohesion_relative_error": (0.05, "max"), "rdf_rmse": (0.16, "max"),
    "nve_range_kj_mol_bead": (0.002, "max"), "minimum_pair_distance_A": (1.5, "min"),
}


def tier_a_gate(metrics: Mapping[str, object]) -> tuple[bool, list[str]]:
    failures: list[str] = []
    for name, (limit, direction) in TIER_A_LIMITS.items():
        value = metrics.get(name)
        if not _finite_number(value):
            failures.append(f"{name}:missing-or-nonfinite")
        elif (direction == "max" and float(value) > limit) or (direction == "min" and float(value) < limit):
            failures.append(name)
    temperature = metrics.get("temperature_K")
    if not _finite_number(temperature) or not 100.0 <= float(temperature) <= 700.0:
        failures.append("temperature_K")
    if metrics.get("safety_failure") or metrics.get("dangerous_neighbor_build"):
        failures.append("safety")
    return not failures, failures


def tier_0_gate(checks: Mapping[str, object]) -> tuple[bool, list[str]]:
    """Require an explicit pass from every static/mechanics safety check."""
    failures = sorted(name for name in TIER_0_CHECKS if checks.get(name) is not True)
    unknown = sorted(set(checks) - TIER_0_CHECKS)
    if unknown:
        raise ValueError(f"unknown Tier 0 checks: {unknown}")
    return not failures, failures


def tier_b_precision(metrics: Mapping[str, Mapping[str, object]], *,
                     pressure_half_width: bool = True) -> tuple[bool, list[str]]:
    """Apply the frozen precision rules independently from property pass/fail gates."""
    failures: list[str] = []
    for name in sorted(metrics):
        item = metrics[name]
        ess, z = item.get("ess"), item.get("replica_z")
        half_width, tolerance = item.get("half_width"), item.get("tolerance")
        if not _finite_number(ess) or float(ess) < 100:
            failures.append(f"{name}:ess")
        if not _finite_number(z) or float(z) > 3:
            failures.append(f"{name}:replica-compatibility")
        apply_half_width = pressure_half_width or item.get("kind") != "pressure"
        if apply_half_width and (not _finite_number(half_width) or not _finite_number(tolerance)
                                 or float(half_width) > float(tolerance) / 2):
            failures.append(f"{name}:uncertainty")
        if item.get("kind") == "pressure":
            target = 10.0 if item.get("finalist") else 15.0
            if not _finite_number(item.get("standard_error")) or float(item["standard_error"]) > target:
                failures.append(f"{name}:pressure-se")
        if _finite_number(item.get("production_ps")) and float(item["production_ps"]) >= 2000 and failures:
            # The controller records this as inconclusive; it must never be silently passed.
            pass
    return not failures, failures


def symbolic_unlock_eligible(*, eligible_tier_b: int, coefficient_md_ps: float,
                             consecutive_without_expansion: int, documented_conflict: bool,
                             review_roles: Iterable[str]) -> bool:
    reviews = set(review_roles)
    return bool((eligible_tier_b >= 30 or coefficient_md_ps >= PHASE_CAP_PS["coefficients"])
                and consecutive_without_expansion >= 20 and documented_conflict
                and {"thermodynamics", "structural", "numerical"}.issubset(reviews))


def validate_barrier_report(report: Mapping[str, object]) -> dict:
    if report.get("kind") != "coefficient-barrier-report":
        raise ValueError("symbolic unlock requires a coefficient-barrier report")
    eligible = report.get("eligible_tier_b")
    md_ps = report.get("coefficient_md_ps")
    stagnant = report.get("consecutive_without_pareto_expansion")
    conflict = report.get("documented_property_conflict")
    reviews = report.get("independent_reviews")
    if not isinstance(eligible, int) or not _finite_number(md_ps) or not isinstance(stagnant, int) or not isinstance(reviews, list):
        raise ValueError("coefficient-barrier report fields are invalid")
    if not symbolic_unlock_eligible(eligible_tier_b=eligible, coefficient_md_ps=float(md_ps),
                                    consecutive_without_expansion=stagnant,
                                    documented_conflict=conflict is True, review_roles=reviews):
        raise ValueError("coefficient barrier criteria have not been met")
    return dict(report)


def pareto_dominates(left: Mapping[str, float], right: Mapping[str, float],
                     uncertainties: Mapping[str, tuple[float, float]] | None = None) -> bool:
    """True when left is no worse in all minimization objectives and better in one.

    Optional uncertainty pairs are (left half-width, right half-width); improvement
    must remain after adding/subtracting those half-widths.
    """
    if set(left) != set(right) or not left:
        raise ValueError("Pareto records must have identical non-empty objectives")
    no_worse = True
    better = False
    for key in sorted(left):
        lu, ru = (uncertainties or {}).get(key, (0.0, 0.0))
        no_worse &= left[key] + lu <= right[key] + ru
        better |= left[key] + lu < right[key] - ru
    return bool(no_worse and better)


def material_pareto_expansion(improvements: Mapping[str, float], *, hard_gate_passed: bool) -> bool:
    return bool(hard_gate_passed and (
        improvements.get("pressure_bar", 0.0) >= 5.0 or
        improvements.get("relative_error_percentage_points", 0.0) >= 2.0 or
        improvements.get("rdf_rmse", 0.0) >= 0.005 or
        improvements.get("runtime_fraction", 0.0) >= 0.10 or
        improvements.get("complexity_fraction", 0.0) >= 0.10))


def choose_tier_b(candidates: Sequence[Mapping[str, object]], *, maximum: int = 3) -> list[str]:
    """Deterministically apply the per-generation Tier-B cap.

    Inputs must already be Tier-A eligible and contain id, expected_reduction,
    acquisition_score, nondominated, and diversity_distance.  A high acquisition
    score and high expected reduction are favorable.
    """
    if maximum < 0 or maximum > 3:
        raise ValueError("Tier B promotion maximum cannot exceed three")
    unique = {str(item["id"]): item for item in candidates}
    selected: list[str] = []
    def add_order(items: Iterable[Mapping[str, object]], key) -> None:
        for item in sorted(items, key=key):
            identifier = str(item["id"])
            if identifier not in selected and len(selected) < maximum:
                selected.append(identifier)
    # The final tie-break remains expected reduction, matching the frozen rule.
    nondominated = [x for x in unique.values() if x.get("nondominated")]
    add_order(nondominated, lambda x: (-float(x.get("expected_reduction", 0.0)), str(x["id"])))
    add_order(unique.values(), lambda x: (-float(x.get("acquisition_score", -math.inf)),
                                           -float(x.get("expected_reduction", 0.0)), str(x["id"])))
    if len(selected) < maximum:
        add_order(unique.values(), lambda x: (-float(x.get("diversity_distance", 0.0)),
                                               -float(x.get("expected_reduction", 0.0)), str(x["id"])))
    return selected


def select_sensitivity_directions(jacobian: Mapping[str, Sequence[float]], *, maximum: int = 8,
                                  negligible_norm: float = 1e-12) -> list[str]:
    """Greedy D-optimal selection with deterministic ties and family coverage.

    Columns are standardized sensitivity vectors.  The determinant gain is
    computed as the squared residual norm after projection onto selected columns,
    which is the stable incremental QR form of greedy D-optimal selection.
    """
    if not 1 <= maximum <= 8 or not jacobian:
        raise ValueError("sensitivity selection requires one to eight directions")
    lengths = {len(v) for v in jacobian.values()}
    if len(lengths) != 1 or next(iter(lengths)) == 0 or any(not _finite_number(x) for v in jacobian.values() for x in v):
        raise ValueError("Jacobian columns must be equal-length finite vectors")
    names = sorted(jacobian)
    vectors = {n: [float(x) for x in jacobian[n]] for n in names}
    selected: list[str] = []
    basis: list[list[float]] = []

    def residual(name: str) -> tuple[float, list[float]]:
        vector = vectors[name][:]
        for q in basis:
            dot = sum(a * b for a, b in zip(vector, q))
            vector = [a - dot * b for a, b in zip(vector, q)]
        norm2 = sum(x * x for x in vector)
        return norm2, vector

    required: list[str] = []
    for family in ("radial", "coordination", "angular"):
        available = [n for n in names if n in FAMILIES[family] and sum(x*x for x in vectors[n]) > negligible_norm]
        if available:
            required.append(min(available, key=lambda n: (-sum(x*x for x in vectors[n]), n)))
    for choice in required:
        if choice in selected or len(selected) >= maximum:
            continue
        gain, vector = residual(choice)
        selected.append(choice)
        if gain > negligible_norm:
            scale = math.sqrt(gain)
            basis.append([x / scale for x in vector])
    while len(selected) < min(maximum, len(names)):
        choices = [name for name in names if name not in selected]
        choice = min(choices, key=lambda name: (-residual(name)[0], name))
        gain, vector = residual(choice)
        if gain <= negligible_norm:
            break
        selected.append(choice)
        scale = math.sqrt(gain)
        basis.append([x / scale for x in vector])
    return selected
