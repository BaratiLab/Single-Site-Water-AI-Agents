from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .schemas import validate_protocol


def load(path: Path, kind: str) -> dict:
    return validate_protocol(json.loads(Path(path).read_text()), kind)


def _id(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def eos_plan(config: dict) -> list[dict]:
    jobs = []
    central = config["central_state"]
    for temperature in config["temperatures_K"]:
        for density in config["densities_g_cm3"]:
            replicas = config["central_replicas"] if temperature == central["temperature_K"] and density == central["density_g_cm3"] else config["replicas"]
            for replica in range(replicas):
                job = {"protocol": config["name"], "model": config["model"], "temperature_K": temperature, "density_g_cm3": density, "sites": config["sites"], "replica": replica, "seed": config["seed_base"] + len(jobs), "equilibration_ps": config["equilibration_ps"], "production_ps": config["production_ps"], "maximum_production_ps": config["maximum_production_ps"]}
                job["id"] = "eos-" + _id(job)
                jobs.append(job)
    return jobs


def convergence_plan(config: dict) -> list[dict]:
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
    return jobs


def benchmark_plan(config: dict) -> list[dict]:
    schedule = []
    models = config["models"] + config.get("conditional_models", [])
    for sites in config["sites"]:
        for repetition in range(config["repetitions"]):
            order = models if repetition % 2 == 0 else list(reversed(models))
            for model in order:
                item = {"protocol": config["name"], "model": model, "sites": sites, "repetition": repetition, "conditional_on_equivalence": model in config.get("conditional_models", []), "threads": 1, "warmup_steps": config["warmup_steps"], "measured_steps": config["measured_steps"]}
                item["id"] = "bench-" + _id(item)
                schedule.append(item)
    return schedule
