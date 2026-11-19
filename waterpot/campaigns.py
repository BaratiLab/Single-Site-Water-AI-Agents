from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .profile import load_execution_profile, resolve_job
from .schemas import validate_protocol

ROOT = Path(__file__).resolve().parents[1]


def execution_profile() -> dict:
    return load_execution_profile(ROOT / "protocols/execution-c34-v1.json")


def _resolved(jobs: list[dict]) -> list[dict]:
    profile = execution_profile()
    return [resolve_job(job, profile) for job in jobs]


def _resolved_with_dependencies(jobs: list[dict]) -> list[dict]:
    """Resolve prerequisites first, then make their final IDs part of dependants."""
    profile = execution_profile()
    mapping = {}
    ready = {}
    for job in jobs:
        if not job.get("requires"):
            item = resolve_job(job, profile)
            mapping[job["id"]] = item["id"]
            ready[job["id"]] = item
    resolved = []
    for job in jobs:
        if job.get("requires"):
            rewritten = {**job, "requires": [mapping.get(value, value) for value in job["requires"]]}
            resolved.append(resolve_job(rewritten, profile))
        else:
            resolved.append(ready[job["id"]])
    return resolved


def load(path: Path, kind: str) -> dict:
    return validate_protocol(json.loads(Path(path).read_text()), kind)


def _id(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def eos_plan(config: dict) -> list[dict]:
    jobs = []
    central = config["central_state"]
    states = [(temperature, density) for temperature in config["temperatures_K"] for density in config["densities_g_cm3"]]
    # Replica rounds avoid clustering all replicas of one state in host time.
    for replica in range(config["central_replicas"]):
        for temperature, density in states:
            is_central = temperature == central["temperature_K"] and density == central["density_g_cm3"]
            if replica >= (config["central_replicas"] if is_central else config["replicas"]):
                continue
            job = {
                "protocol": config["name"],
                "model": config["model"],
                "stage": "central-extra" if replica >= config["replicas"] else "replica-round",
                "ensemble": config.get("ensemble", "nvt"),
                "temperature_K": temperature,
                "density_g_cm3": density,
                "central_state": is_central,
                "sites": config["sites"],
                "initial_configuration": config.get("initial_configuration"),
                "replica": replica,
                "seed": config["seed_base"] + len(jobs),
                "timestep_fs": config["timestep_fs"],
                "thermostat_damping_fs": config.get("thermostat_damping_fs", 100.0),
                "equilibration_ps": config["equilibration_ps"],
                "production_ps": config["production_ps"],
                "extension_chunk_ps": config.get("extension_chunk_ps", config["production_ps"]),
                "maximum_production_ps": config["maximum_production_ps"],
                "thermo_interval_steps": config.get("thermo_interval_steps", 100),
                "checkpoint_interval_steps": config.get("checkpoint_interval_steps", 25000),
                "adaptive_precision": config.get("adaptive_precision", {})
            }
            job["id"] = "eos-" + _id(job)
            jobs.append(job)
    return _resolved(jobs)


def _legacy_convergence_plan(config: dict) -> list[dict]:
    jobs = []
    # Orthogonal one-factor sensitivity around the stated 1 fs/100 fs/1000 fs reference.
    cases = set()
    for ensemble in config["ensembles"]:
        for sites in config["sites"]:
            for timestep in config["timesteps_fs"]:
                cases.add((ensemble, sites, timestep, 100.0, 1000.0))
            for tdamp in config["thermostat_damping_fs"]:
                cases.add((ensemble, sites, 1.0, tdamp, 1000.0))
            if ensemble == "npt":
                for pdamp in config["barostat_damping_fs"]:
                    cases.add((ensemble, sites, 1.0, 100.0, pdamp))
    for ensemble, sites, timestep, tdamp, pdamp in sorted(cases):
        for replica in range(config["replicas"]):
            job = {"protocol": config["name"], "model": config["model"], "ensemble": ensemble, "sites": sites, "optional": sites in config.get("optional_sites", []), "timestep_fs": timestep, "thermostat_damping_fs": tdamp, "barostat_damping_fs": pdamp if ensemble == "npt" else None, "replica": replica, "production_ps": config["production_ps"], "maximum_production_ps": config["maximum_production_ps"]}
            job["id"] = "conv-" + _id(job)
            jobs.append(job)
    return _resolved_with_dependencies(jobs)


def convergence_plan(config: dict) -> list[dict]:
    if config.get("protocol_version", 1) < 2:
        return _legacy_convergence_plan(config)

    reference = config["reference"]
    finite_size = config["finite_size"]
    sensitivity = config["sensitivity"]
    cases: dict[str, dict] = {}

    def add_case(purpose: str, *, ensemble: str, sites: int, temperature: float,
                 timestep: float, thermostat: float, barostat: float | None = None,
                 density: float | None = None, pressure: float | None = None) -> None:
        case = {
            "ensemble": ensemble,
            "sites": sites,
            "temperature_K": temperature,
            "density_g_cm3": density if ensemble == "nvt" else None,
            "target_pressure_bar": pressure if ensemble == "npt" else None,
            "timestep_fs": timestep,
            "thermostat_damping_fs": thermostat,
            "barostat_damping_fs": barostat if ensemble == "npt" else None
        }
        key = json.dumps(case, sort_keys=True, separators=(",", ":"))
        if key not in cases:
            cases[key] = {**case, "purposes": []}
        if purpose not in cases[key]["purposes"]:
            cases[key]["purposes"].append(purpose)

    for sites in finite_size["sites"]:
        for ensemble in finite_size["ensembles"]:
            add_case(
                "finite-size-reference", ensemble=ensemble, sites=sites,
                temperature=reference["temperature_K"], timestep=reference["timestep_fs"],
                thermostat=reference["thermostat_damping_fs"],
                barostat=reference["barostat_damping_fs"],
                density=reference["density_g_cm3"], pressure=reference["pressure_bar"]
            )

    for sites in sensitivity["sites"]:
        for ensemble in sensitivity["ensembles"]:
            for timestep in sensitivity["timesteps_fs"]:
                add_case(
                    "timestep-sensitivity", ensemble=ensemble, sites=sites,
                    temperature=reference["temperature_K"], timestep=timestep,
                    thermostat=reference["thermostat_damping_fs"],
                    barostat=reference["barostat_damping_fs"],
                    density=reference["density_g_cm3"], pressure=reference["pressure_bar"]
                )
            for thermostat in sensitivity["thermostat_damping_fs"]:
                add_case(
                    "thermostat-sensitivity", ensemble=ensemble, sites=sites,
                    temperature=reference["temperature_K"], timestep=reference["timestep_fs"],
                    thermostat=thermostat, barostat=reference["barostat_damping_fs"],
                    density=reference["density_g_cm3"], pressure=reference["pressure_bar"]
                )
            if ensemble == "npt":
                for barostat in sensitivity["barostat_damping_fs"]:
                    add_case(
                        "barostat-sensitivity", ensemble=ensemble, sites=sites,
                        temperature=reference["temperature_K"], timestep=reference["timestep_fs"],
                        thermostat=reference["thermostat_damping_fs"], barostat=barostat,
                        pressure=reference["pressure_bar"]
                    )

    response = config["thermal_response"]
    for sites in response["sites"]:
        for temperature in response["temperatures_K"]:
            add_case(
                "thermal-expansion", ensemble=response["ensemble"], sites=sites,
                temperature=temperature, timestep=reference["timestep_fs"],
                thermostat=reference["thermostat_damping_fs"],
                barostat=reference["barostat_damping_fs"], pressure=response["pressure_bar"]
            )

    rdf = config["rdf"]
    for sites in rdf["sites"]:
        add_case(
            "rdf-295.15K", ensemble=rdf["ensemble"], sites=sites,
            temperature=rdf["temperature_K"], timestep=reference["timestep_fs"],
            thermostat=reference["thermostat_damping_fs"],
            density=rdf["density_g_cm3"]
        )

    jobs = []
    feasibility_ids = {}
    initial = config["initial_configuration"]
    for ensemble in config["feasibility"]["ensembles"]:
        for sites in config["feasibility"]["sites"]:
            job = {
                "protocol": config["name"], "model": config["model"],
                "stage": "feasibility", "purposes": ["large-system-feasibility"],
                "ensemble": ensemble, "sites": sites, "temperature_K": reference["temperature_K"],
                "initial_configuration": {"source": initial["source"], "replication_factors": initial["replication_factors"][str(sites)], "velocity_initialization": initial["velocity_initialization"]},
                "density_g_cm3": reference["density_g_cm3"] if ensemble == "nvt" else None,
                "target_pressure_bar": reference["pressure_bar"] if ensemble == "npt" else None,
                "timestep_fs": reference["timestep_fs"],
                "thermostat_damping_fs": reference["thermostat_damping_fs"],
                "barostat_damping_fs": reference["barostat_damping_fs"] if ensemble == "npt" else None,
                "steps": config["feasibility"]["steps"],
                "maximum_wall_seconds": config["feasibility"]["maximum_wall_seconds"],
                "maximum_memory_gib": config["feasibility"]["maximum_memory_gib"],
                "replica": 0,
                "seed": config["seed_base"] + len(jobs), "conditional": False
            }
            job["id"] = "conv-feas-" + _id(job)
            feasibility_ids[(ensemble, sites)] = job["id"]
            jobs.append(job)

    conditional_sites = set(finite_size["conditional_sites"])
    for case in sorted(cases.values(), key=lambda item: json.dumps(item, sort_keys=True)):
        for replica in range(config["replicas"]):
            conditional = case["sites"] in conditional_sites
            job = {
                "protocol": config["name"], "model": config["model"], "stage": "production",
                **case, "purposes": sorted(case["purposes"]), "replica": replica,
                "initial_configuration": {"source": initial["source"], "replication_factors": initial["replication_factors"][str(case["sites"])], "velocity_initialization": initial["velocity_initialization"]},
                "seed": config["seed_base"] + len(jobs), "conditional": conditional,
                "requires": [feasibility_ids[(case["ensemble"], case["sites"])]] if conditional else [],
                "equilibration_ps": config["equilibration_ps"],
                "production_ps": config["production_ps"],
                "extension_chunk_ps": config["extension_chunk_ps"],
                "maximum_production_ps": config["maximum_production_ps"],
                "thermo_interval_steps": config["thermo_interval_steps"],
                "checkpoint_interval_steps": config["checkpoint_interval_steps"],
                "adaptive_precision": config["adaptive_precision"]
            }
            if "rdf-295.15K" in job["purposes"]:
                job["rdf"] = rdf
            job["id"] = "conv-" + _id(job)
            jobs.append(job)
    return _resolved_with_dependencies(jobs)


def benchmark_plan(config: dict) -> list[dict]:
    schedule = []
    models = config["models"] + config.get("conditional_models", [])
    gate = config.get("large_size_gate", {})
    gated_sites = set(gate.get("sites", []))
    version = config.get("protocol_version", 1)
    for sites in config["sites"]:
        for repetition in range(config["repetitions"]):
            order = models if repetition % 2 == 0 else list(reversed(models))
            for model in order:
                initial = config.get("initial_configuration", {})
                gated = sites in gated_sites
                if version < 2:
                    item = {
                        "protocol": config["name"], "model": model, "sites": sites,
                        "repetition": repetition,
                        "conditional_on_equivalence": model in config.get("conditional_models", []),
                        "threads": config["threads"], "warmup_steps": config["warmup_steps"],
                        "measured_steps": config["measured_steps"],
                        "thermo_output": config["thermo_output"]
                    }
                    item["id"] = "bench-" + _id(item)
                    schedule.append(item)
                    continue
                execution = config["execution"]
                integration = execution["integration"]
                output = execution["output"]
                seed = initial["velocity_seed_base"] + initial["velocity_seed_stride"] * repetition
                item = {
                    "protocol": config["name"],
                    "model": model,
                    "model_execution": config["model_execution"][model],
                    "sites": sites,
                    "repetition": repetition,
                    "model_order_position": order.index(model),
                    "conditional_on_equivalence": model in config.get("conditional_models", []),
                    "equivalence_reference": config.get("equivalence_reference", {}).get(model),
                    "conditional_on_implementation": config["model_execution"][model]["implementation_status"] != "ready",
                    "conditional_on_feasibility": gated,
                    "requires": list(gate.get("requires_job_ids", [])) if gated else [],
                    "required_dependency_status": gate.get("required_status") if gated else None,
                    "initial_configuration": {
                        "coordinate_source": initial["coordinate_source"],
                        "coordinate_source_sha256": initial["coordinate_source_sha256"],
                        "replication_factors": initial["replication_factors"][str(sites)],
                        "reload_before_each_slot": initial["reload_before_each_slot"],
                        "coordinate_policy": initial["coordinate_policy"],
                        "velocity_distribution": initial["velocity_distribution"],
                        "velocity_temperature_K": initial["velocity_temperature_K"],
                        "remove_linear_momentum": initial["remove_linear_momentum"],
                        "remove_angular_momentum": initial["remove_angular_momentum"],
                        "velocity_seed": seed,
                        "velocity_policy": initial["velocity_policy"]
                    },
                    "execution": execution,
                    "validity": config["validity"],
                    "threads": execution["lammps"]["threads"],
                    "physical_core_affinity_required": config.get("physical_core_affinity_required", True),
                    "timestep_fs": integration["timestep_fs"],
                    "warmup_steps": integration["preparation"]["steps"],
                    "measured_steps": integration["measurement"]["steps"],
                    "thermo_output": output["periodic_thermo"],
                    "trajectory_output": output["trajectory"],
                    "record": config.get("record", [])
                }
                item["id"] = "bench-" + _id(item)
                schedule.append(item)
    return _resolved(schedule)
