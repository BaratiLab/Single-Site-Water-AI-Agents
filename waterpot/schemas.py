"""Validation for portable JSON records and protocol configurations."""
from __future__ import annotations

import re

KINDS = {"candidate", "protocol", "run", "artifact", "metric"}
SHA256 = re.compile(r"^[0-9a-f]{64}$")
STATUSES = {"planned", "running", "complete", "failed", "inconclusive"}


def validate_record(record: dict) -> dict:
    missing = {"schema_version", "kind", "id"} - record.keys()
    if missing:
        raise ValueError(f"missing required fields: {sorted(missing)}")
    if record["schema_version"] != 1:
        raise ValueError("unsupported schema_version")
    if record["kind"] not in KINDS:
        raise ValueError(f"unknown record kind: {record['kind']}")
    if record["kind"] == "artifact" and not SHA256.fullmatch(record.get("sha256", "")):
        raise ValueError("artifact sha256 must be 64 lowercase hex characters")
    if record["kind"] == "run" and record.get("status") not in STATUSES:
        raise ValueError("invalid run status")
    return record


def validate_protocol(config: dict, expected_kind: str | None = None) -> dict:
    required = {"schema_version", "kind", "name"}
    required.add("models" if (expected_kind or config.get("kind")) == "benchmark" else "model")
    missing = required - config.keys()
    if missing:
        raise ValueError(f"protocol missing fields: {sorted(missing)}")
    if config["schema_version"] != 1:
        raise ValueError("unsupported protocol schema")
    if expected_kind and config["kind"] != expected_kind:
        raise ValueError(f"expected {expected_kind} protocol, got {config['kind']}")
    return config
