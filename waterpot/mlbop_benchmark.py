"""Deterministic, qualification-gated planning for the matched ML-BOP benchmark."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Mapping

from .optimization import content_hash
from .profile import load_execution_profile
from .source_identity import mlbop_implementation_manifest
from .store import Store, sha256_file
from .tier_b import load_tier_b_protocol, tier_b_jobs


ROOT = Path(__file__).resolve().parents[1]
SCIENTIFIC_PROTOCOL_PATH = ROOT / "protocols/c35-mlbop-tier-b-v1.json"
EXECUTION_PROTOCOL_PATH = ROOT / "protocols/c35-mlbop-execution-v2.json"
EXECUTION_PROFILE_PATH = ROOT / "protocols/execution-mlbop-v1.json"
MATCHED_FIELDS = (
    "sites", "initial_configuration", "timestep_fs", "equilibration_ps",
    "initial_production_ps", "extension_ps", "maximum_production_ps",
    "replicas", "central_replicas", "eos", "density", "structure",
    "precision", "mandatory_properties",
)


def load_mlbop_scientific_protocol(path: Path = SCIENTIFIC_PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    if (protocol.get("kind") != "c35-physical-model-comparator-protocol"
            or protocol.get("name") != "c35-mlbop-tier-b-v1"
            or protocol.get("status") != "prepared-pending-qualification"):
        raise ValueError("unsupported ML-BOP scientific protocol")
    reference = load_tier_b_protocol()
    if any(protocol.get(field) != reference.get(field) for field in MATCHED_FIELDS):
        raise ValueError("ML-BOP scientific protocol is not matched to active Tier B")
    accounting = protocol.get("campaign_accounting", {})
    if (accounting.get("registry_namespace") != "benchmark"
            or accounting.get("counts_toward_coefficient_tier_b") is not False
            or accounting.get("counts_toward_symbolic_unlock") is not False
            or accounting.get("may_replace_signed_candidate_evaluations") is not False):
        raise ValueError("ML-BOP campaign boundary is invalid")
    model = protocol.get("model", {})
    parameter = ROOT / str(model.get("parameter_file", ""))
    if (model.get("name") != "ML-BOP" or model.get("variant") != "plain-without-dihedral-extension"
            or not parameter.is_file() or sha256_file(parameter) != model.get("parameter_sha256")):
        raise ValueError("ML-BOP model identity is invalid")
    return protocol


def load_mlbop_execution_protocol(path: Path = EXECUTION_PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    if (protocol.get("kind") != "c35-physical-model-comparator-execution-protocol"
            or protocol.get("name") != "c35-mlbop-execution-v2"
            or protocol.get("status") != "prepared-nonexecutable"
            or protocol.get("campaign_namespace") != "benchmark"
            or protocol.get("no_md_until_explicit_approval") is not True):
        raise ValueError("unsupported ML-BOP execution protocol")
    qualification = protocol.get("qualification", {})
    if (qualification.get("status") != "pending"
            or qualification.get("production_executable") is not False
            or qualification.get("numerical_md_checks_remain_unauthorized") is not True):
        raise ValueError("ML-BOP qualification gate is open")
    contract = protocol.get("unit_contract", {}).get("conversions", {})
    expected = {"time_fs_to_ps": 0.001, "pressure_bar_to_bar": 1.0,
                "energy_eV_to_kJ_mol": 96.48533212331002,
                "energy_eV_to_kcal_mol": 23.06054783061903}
    if contract != expected:
        raise ValueError("ML-BOP unit contract is invalid")
    return protocol


def load_mlbop_execution_profile(path: Path = EXECUTION_PROFILE_PATH) -> dict:
    profile = load_execution_profile(path)
    if (profile["name"] != "mlbop-serial-python-v1"
            or profile["system"]["units"] != "metal"
            or profile["model"]["pair_style"] != "tersoff"
            or profile["model"].get("plugin") is not None
            or profile.get("qualification", {}).get("production_executable") is not False):
        raise ValueError("invalid ML-BOP execution profile")
    return profile


def _runtime_job(logical: Mapping[str, object], benchmark_id: str, scientific: Mapping[str, object],
                 execution: Mapping[str, object], profile: Mapping[str, object],
                 implementation: Mapping[str, object]) -> dict:
    identity = {
        "benchmark_id": benchmark_id,
        "logical_job_id": logical["id"],
        "scientific_protocol_sha256": content_hash(scientific),
        "execution_protocol_sha256": content_hash(execution),
        "execution_profile_sha256": profile["sha256"],
        "implementation_sha256": implementation["sha256"],
    }
    purpose = str(logical["purpose"])
    return {
        "id": content_hash(identity),
        "logical_job_id": logical["id"],
        "benchmark_id": benchmark_id,
        "evaluation_id": benchmark_id,
        "candidate_id": "mlbop",
        "campaign_namespace": "benchmark",
        "counts_toward_coefficient_tier_b": False,
        "counts_toward_symbolic_unlock": False,
        "conditional_on_qualification": True,
        "qualification_status": "pending",
        "group_id": logical["group_id"],
        "purpose": purpose,
        "protocol": execution["name"],
        "scientific_protocol": scientific["name"],
        "scientific_protocol_sha256": content_hash(scientific),
        "execution_protocol_sha256": content_hash(execution),
        "execution_profile": copy.deepcopy(dict(profile)),
        "execution_profile_sha256": profile["sha256"],
        "implementation_sha256": implementation["sha256"],
        "implementation_files": copy.deepcopy(implementation["files"]),
        "model": "ML-BOP",
        "ensemble": logical["ensemble"],
        "sites": logical["sites"],
        "temperature_K": logical["temperature_K"],
        "density_g_cm3": logical["density_g_cm3"],
        "target_pressure_bar": logical["pressure_bar"],
        "replica": logical["replica"],
        "seed": logical["seed"],
        "equilibration_ps": logical["equilibration_ps"],
        "production_ps": logical["production_ps"],
        "maximum_production_ps": logical["maximum_production_ps"],
        "extension_ps": logical["extension_ps"],
        "observables": list(logical["observables"]),
        "initial_configuration": {
            "source": scientific["initial_configuration"],
            "replication_factors": [1, 1, 1],
            "coordinate_source_sha256": execution["coordinate_source_sha256"],
        },
        "mass_g_mol": profile["system"]["mass_g_mol"],
        "timestep_fs": scientific["timestep_fs"],
        "thermostat_damping_fs": 100.0,
        "barostat_damping_fs": 1000.0,
        "thermo_interval_steps": profile["output"]["thermo_interval_steps"],
        "structure_interval_steps": profile["output"]["coordinate_interval_steps"],
        "checkpoint_interval_steps": profile["output"]["checkpoint_interval_steps"],
        "maximum_wall_seconds": execution["maximum_wall_seconds"],
        "estimated_artifact_bytes": execution["estimated_artifact_bytes_per_job"],
        "safety_limits": {"temperature_minimum_K": 100.0, "temperature_maximum_K": 700.0,
                          "maximum_dangerous_neighbor_builds": 0},
        "purposes": ["rdf-295.15K"] if purpose == "structure" else [],
        "logical_job": copy.deepcopy(dict(logical)),
        "status": "planned",
    }


def mlbop_benchmark_plan(benchmark_id: str = "c35-mlbop-matched-v1") -> dict:
    if not benchmark_id.strip():
        raise ValueError("ML-BOP benchmark ID cannot be empty")
    scientific = load_mlbop_scientific_protocol()
    execution = load_mlbop_execution_protocol()
    profile = load_mlbop_execution_profile()
    implementation = mlbop_implementation_manifest(ROOT)
    logical = tier_b_jobs("mlbop", scientific)
    jobs = [_runtime_job(job, benchmark_id, scientific, execution, profile, implementation)
            for job in logical]
    if len(jobs) != 39 or len({job["id"] for job in jobs}) != 39:
        raise ValueError("ML-BOP benchmark plan must contain 39 unique jobs")
    plan = {
        "schema_version": 1,
        "kind": "c35-mlbop-benchmark-execution-plan",
        "benchmark_id": benchmark_id,
        "campaign_namespace": "benchmark",
        "qualification_status": "pending",
        "production_executable": False,
        "scientific_protocol_sha256": content_hash(scientific),
        "execution_protocol_sha256": content_hash(execution),
        "execution_profile_sha256": profile["sha256"],
        "implementation": implementation,
        "maximum_concurrent_jobs": execution["maximum_concurrent_jobs"],
        "jobs": jobs,
    }
    plan["plan_sha256"] = content_hash(plan)
    return plan


def register_mlbop_benchmark_plan(store: Store, plan: Mapping[str, object]) -> dict:
    if store.namespace != "benchmark":
        raise ValueError("ML-BOP plans require the physically isolated benchmark namespace")
    if (plan.get("kind") != "c35-mlbop-benchmark-execution-plan"
            or plan.get("campaign_namespace") != "benchmark"
            or plan.get("production_executable") is not False
            or plan.get("qualification_status") != "pending"):
        raise ValueError("invalid ML-BOP benchmark plan")
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    if plan.get("plan_sha256") != expected:
        raise ValueError("ML-BOP benchmark plan hash mismatch")
    if any(job.get("campaign_namespace") != "benchmark"
           or job.get("conditional_on_qualification") is not True
           or job.get("counts_toward_symbolic_unlock") is not False
           for job in plan["jobs"]):
        raise ValueError("ML-BOP job escaped its campaign boundary")
    digest, reused = store.import_plan(dict(plan), path="<mlbop-benchmark-planner>")
    return {"plan_sha256": digest, "reused": reused, "jobs": len(plan["jobs"]),
            "namespace": store.namespace, "production_executable": False}
