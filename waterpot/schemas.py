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
    kind = expected_kind or config["kind"]
    if kind == "eos":
        required = {"temperatures_K", "densities_g_cm3", "replicas", "central_replicas", "central_state", "sites", "timestep_fs", "equilibration_ps", "production_ps", "maximum_production_ps", "seed_base", "estimators"}
        missing = required - config.keys()
        if missing:
            raise ValueError(f"EOS protocol missing fields: {sorted(missing)}")
        central = config["central_state"]
        if central.get("temperature_K") not in config["temperatures_K"] or central.get("density_g_cm3") not in config["densities_g_cm3"]:
            raise ValueError("central EOS state must be present in the state grid")
        if config["central_replicas"] < config["replicas"] or config["replicas"] < 2:
            raise ValueError("EOS requires independent replicas and no fewer central replicas")
        if "quadratic" in config["estimators"] and len(config["temperatures_K"]) * len(config["densities_g_cm3"]) <= 6:
            raise ValueError("quadratic EOS requires more than six states for residual degrees of freedom")
        if config.get("protocol_version", 1) >= 2 and config.get("ensemble") != "nvt":
            raise ValueError("the fixed-density EOS protocol must use NVT")
    elif kind == "convergence" and config.get("protocol_version", 1) >= 2:
        required = {"reference", "initial_configuration", "finite_size", "feasibility", "sensitivity", "thermal_response", "rdf", "replicas", "seed_base", "equilibration_ps", "production_ps", "extension_chunk_ps", "maximum_production_ps"}
        missing = required - config.keys()
        if missing:
            raise ValueError(f"convergence protocol missing fields: {sorted(missing)}")
        sizes = set(config["finite_size"]["sites"])
        if not {512, 4096}.issubset(sizes):
            raise ValueError("finite-size protocol must include 512 and 4096 sites")
        if not set(config["finite_size"]["conditional_sites"]).issubset(sizes):
            raise ValueError("conditional sizes must be finite-size members")
        initial = config["initial_configuration"]
        for sites in sizes:
            factors = initial["replication_factors"].get(str(sites))
            if not factors or initial["source_sites"] * factors[0] * factors[1] * factors[2] != sites:
                raise ValueError(f"initial replication factors do not produce {sites} sites")
        response = config["thermal_response"]
        if response["ensemble"] != "npt" or len(response["temperatures_K"]) < 3:
            raise ValueError("thermal expansion requires at least three NPT temperatures")
        rdf = config["rdf"]
        if rdf["temperature_K"] != 295.15 or not {512, 4096}.issubset(set(rdf["sites"])):
            raise ValueError("RDF protocol must cover 512 and 4096 sites at 295.15 K")
        if config["production_ps"] > config["maximum_production_ps"] or config["extension_chunk_ps"] <= 0:
            raise ValueError("invalid convergence production or extension duration")
        feasibility = config["feasibility"]
        if feasibility.get("maximum_wall_seconds", 0) <= 0 or feasibility.get("maximum_memory_gib", 0) <= 0:
            raise ValueError("feasibility checks require positive wall-time and memory limits")
    elif kind == "benchmark":
        required = {"sites", "initial_configuration", "repetitions", "interleaved", "threads", "warmup_steps", "measured_steps", "thermo_output", "equivalence_required"}
        if config.get("protocol_version", 1) >= 2:
            required.add("large_size_gate")
        missing = required - config.keys()
        if missing:
            raise ValueError(f"benchmark protocol missing fields: {sorted(missing)}")
        if config["threads"] != 1 or not config["interleaved"] or config["repetitions"] < 7:
            raise ValueError("matched benchmark requires one thread and at least seven interleaved repetitions")
        if config.get("thermo_output") or config.get("trajectory_output", False):
            raise ValueError("benchmark output must be disabled during measured steps")
        if config.get("protocol_version", 1) >= 2:
            gate = config["large_size_gate"]
            if not set(gate.get("sites", [])).issubset(set(config["sites"])):
                raise ValueError("benchmark gate sites must be benchmark sizes")
            if gate.get("required_status") != "complete":
                raise ValueError("benchmark feasibility dependency must complete")
            dependency_ids = gate.get("requires_job_ids", [])
            if not dependency_ids or any(not re.fullmatch(r"conv-feas-[0-9a-f]{16}", job_id) for job_id in dependency_ids):
                raise ValueError("benchmark gate requires concrete convergence feasibility job IDs")
    return config
