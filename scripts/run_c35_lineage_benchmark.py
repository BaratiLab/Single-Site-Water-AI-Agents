#!/usr/bin/env python3
"""Validate the frozen lineage matrix and run its isolated smoke or authorized production jobs."""
from __future__ import annotations

import argparse
from collections import Counter
import copy
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time

for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[variable] = "1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np

from waterpot import benchmark_v2 as extended
from waterpot import published_baselines as ambient
from waterpot.k2_confirmation import GAS_CONSTANT_KJ_MOL_K, _speed
from waterpot.mlbop_extension import _analysis_result
from waterpot.optimization import content_hash
from waterpot.runtime import load_lammps_module, physical_cores
from waterpot.source_identity import (benchmark_v2_implementation_manifest,
                                      published_baselines_implementation_manifest)
from waterpot.store import Store, sha256_file
from waterpot.tail_restoring import rdf_edges, rdf_histogram, rdf_rmse
from waterpot.tier_b_execution import _resolved_profile

CAMPAIGN = "c35-lineage-benchmark-v1"
PROTOCOL = ROOT / "protocols" / f"{CAMPAIGN}.json"
REPORT = ROOT / "reports" / f"{CAMPAIGN}-smoke.json"
STORE_ROOT = ROOT / ".waterpot" / CAMPAIGN


def read(path):
    return json.loads(Path(path).read_text())


def verify(path, digest):
    if sha256_file(ROOT / path) != digest:
        raise RuntimeError(f"Frozen input changed: {path}")


def frozen_inputs():
    spec = read(PROTOCOL)
    if spec["status"] != "frozen-pending-user-go" or not spec["production_requires_user_go"]:
        raise ValueError("The lineage launch gate must remain closed for this runner")
    for path, digest in (spec["source_protocols"] | spec["engine"]["sha256"]).items():
        verify(path, digest)
    replay = spec["reproduction_gate"]
    verify(replay["path"], replay["raw_sha256"])
    if not read(ROOT / replay["path"])["passed"]:
        raise ValueError("A historical lineage reproduction failed")
    manifest = read(ROOT / spec["seeds"]["path"])
    if content_hash(manifest) != spec["seeds"]["canonical_sha256"]:
        raise ValueError("Seed manifest changed after freezing")
    all_seeds = [seed for mode in ("production", "smoke")
                 for group in manifest[mode] for seed in group["seeds"]]
    if len(all_seeds) != len(set(all_seeds)):
        raise ValueError("Lineage seeds must be unique, including between smoke and production")
    template = read(ROOT / "protocols/execution-c34-v1.json")
    profiles = {}
    for label, model in spec["models"].items():
        verify(model["model_file"], model["model_sha256"])
        verify(model["parameter_file"], model["parameter_sha256"])
        profile = copy.deepcopy(template)
        profile["name"] = f"lineage-{label}"
        profile["candidate_id"] = label
        profile["model"].update(model, name=label, pair_coeff=["*", "*", model["parameter_file"]])
        profiles[label] = _resolved_profile(profile)
    return spec, manifest, profiles


def scientific_protocol(spec, stage, diffusion_density=None):
    scientific = copy.deepcopy(spec[stage])
    scientific["name"] = CAMPAIGN
    if stage == "extended" and diffusion_density is not None:
        if (diffusion_density.keys() != spec["models"].keys()
                or any(not math.isfinite(v) or v <= 0 for v in diffusion_density.values())):
            raise ValueError("Every extended model requires its own finite positive ambient NPT density")
        scientific["blocks"]["diffusion"]["density_g_cm3"] = dict(diffusion_density)
    return scientific


def matrix_budget(spec, manifest):
    counts, ps = Counter(), Counter()
    for row in manifest["production"]:
        block = row["block"]
        stage = "ambient" if block in {"eos", "density"} else "extended"
        scientific = spec[stage]
        replicas = len(row["seeds"])
        if replicas != scientific["replicas"]:
            raise ValueError(f"Wrong production replica count for {row}")
        if stage == "ambient":
            eq = scientific["equilibration_ps"]
            prod = scientific["initial_production_ps" if block == "eos" else "density_production_ps"]
        else:
            eq = scientific["blocks"][block]["equilibration_ps"]
            prod = extended._production_ps(scientific, row)
        counts[block] += replicas
        ps[block] += replicas * (eq + prod)
    expected = spec["budget"]
    observed = {"jobs": sum(counts.values()), "integrated_ps": sum(ps.values()),
                "blocks": {key: {"jobs": n, "integrated_ps": ps[key]} for key, n in counts.items()}}
    if any(observed[k] != expected[k] for k in observed):
        raise ValueError("Production matrix does not match the frozen budget")
    return observed


def stage_plan(spec, manifest, profiles, stage, *, production=False, diffusion_density=None):
    source = ambient if stage == "ambient" else extended
    # The original executors validate their internal namespaces. Each lineage
    # registry is physically isolated under STORE_ROOT.
    namespace = source.NAMESPACE if production else source.SMOKE_NAMESPACE
    mode = "production" if production else "smoke"
    campaign = f"{CAMPAIGN}-{stage}-{mode}"
    execution = spec["execution"][stage]
    if not production:
        diffusion_density = {label: spec["smoke"]["smoke_diffusion_density_g_cm3"] for label in profiles}
    if stage == "extended" and diffusion_density is None:
        raise ValueError("The extended stage needs resolved ambient densities")
    scientific = scientific_protocol(spec, stage, diffusion_density)
    implementation = (published_baselines_implementation_manifest(ROOT) if stage == "ambient"
                      else benchmark_v2_implementation_manifest(ROOT))
    rows = []
    for entry in manifest[mode]:
        block, label = entry["block"], entry["model_label"]
        if (block in {"eos", "density"}) != (stage == "ambient"):
            continue
        for replica, seed in enumerate(entry["seeds"]):
            if stage == "ambient":
                group = (f"eos-T{entry['temperature_K']:.2f}-rho{entry['density_g_cm3']:.5f}"
                         if block == "eos" else f"density-T{entry['temperature_K']:.2f}")
                logical = ambient._logical(scientific, {"label": label, "candidate_id": label},
                                           block, group, entry, replica, seed)
            else:
                logical = extended._logical(scientific, label, label, entry, replica, seed)
            key = {"lineage_smoke_group": entry, "protocol": content_hash(spec)}
            if production:
                key = {"lineage_production_group": entry, "seed": seed,
                       "protocol": content_hash(spec), "scientific": content_hash(scientific)}
            else:
                prod = spec["smoke"]["production_ps"]
                logical.update(equilibration_ps=spec["smoke"]["equilibration_ps"],
                               production_ps=prod, maximum_production_ps=prod)
            logical["id"] = content_hash(key)
            rows.append(source._runtime(logical, profiles[label], scientific, execution, implementation,
                                        campaign_id=campaign, namespace=namespace))
    if production:
        rows.sort(key=lambda job: -(job["equilibration_ps"] + job["production_ps"]) * job["sites"])
    else:
        rows.sort(key=lambda job: -job["sites"])
    plan = {"schema_version": 1, "kind": f"{CAMPAIGN}-{stage}-{mode}-plan",
            "campaign_id": campaign, "campaign_namespace": namespace,
            "implementation": implementation, "jobs": rows,
            "lineage_protocol_sha256": content_hash(spec)}
    plan["plan_sha256"] = content_hash(plan)
    return plan, scientific


def smoke_structure(store, job):
    run = store.get_run(job["id"])
    checkpoint = next(item for item in store.artifacts_for_run(job["id"], "checkpoint")
                      if item["sha256"] == run["checkpoint_sha256"])
    if sha256_file(Path(checkpoint["path"])) != checkpoint["sha256"]:
        raise RuntimeError(f"Smoke checkpoint checksum mismatch for {job['id']}")
    module = load_lammps_module(ROOT)
    step, coordinates, box, energy = ambient._frame(module, Path(checkpoint["path"]),
                                                    job["execution_profile"], ROOT)
    edges, target, mask = rdf_edges()
    hist = rdf_histogram(coordinates, box, edges)
    rmse = rdf_rmse(hist[None, :], np.ones(1), edges, target, mask, math.prod(box))
    isolated = ambient.isolated_energy(job["execution_profile"], ROOT)
    cohesion = isolated - energy / job["sites"] + GAS_CONSTANT_KJ_MOL_K * job["temperature_K"]
    return {"checkpoint_step": step, "single_frame_rdf_rmse": float(rmse),
            "single_frame_cohesion_kJ_mol": float(cohesion)}


def smoke(spec, manifest, profiles):
    plans = {stage: stage_plan(spec, manifest, profiles, stage) for stage in ("ambient", "extended")}
    jobs = [job for plan, _ in plans.values() for job in plan["jobs"]]
    if (len({job["id"] for job in jobs}) != spec["budget"]["smoke_jobs"]
            or sum(job["equilibration_ps"] + job["production_ps"] for job in jobs)
            != spec["budget"]["smoke_integrated_ps"]):
        raise ValueError("Smoke matrix does not match the frozen budget")
    load = os.getloadavg()
    start = time.monotonic()
    workers = spec["maximum_workers"]
    cores = physical_cores()[10:20]
    if len(cores) < workers or workers > 10:
        raise RuntimeError("The lineage core pool is limited to ten distinct physical cores")
    checks, results, structure = {}, [], {}
    for stage, (plan, scientific) in plans.items():
        store = Store.for_namespace(STORE_ROOT, plan["campaign_namespace"])
        supervisor = (ambient.PublishedBaselinesSupervisor if stage == "ambient"
                      else extended.BenchmarkV2Supervisor)
        runner = supervisor(store, plan, root=ROOT, maximum_workers=workers,
                            core_provider=lambda: cores)
        runner.scientific = scientific
        checks[stage] = runner.run()
        for job in plan["jobs"]:
            run = store.get_run(job["id"])
            observable = (extended._analysis_record(store, job["id"])["observables"]["diffusion_cm2_s"]
                          if job["purpose"] == "diffusion"
                          else _analysis_result(store, run)["observables"][job["observables"][0]]["mean"])
            results.append({"model": job["model_label"], "block": job.get("block", job["purpose"]),
                            "sites": job["sites"], "temperature_K": job["temperature_K"],
                            "prescribed_density_g_cm3": job["density_g_cm3"],
                            "estimate": observable, "speed_ps_per_s": _speed(store, job["id"]),
                            "job_id": job["id"]})
            if (stage == "ambient" and job["purpose"] == "eos"
                    and (job["temperature_K"], job["density_g_cm3"]) == (298.15, 0.99705)):
                structure[job["model_label"]] = smoke_structure(store, job)
    passed = (len(results) == spec["budget"]["smoke_jobs"] and structure.keys() == profiles.keys()
              and all(all(math.isfinite(value) for value in result.values())
                      for result in structure.values())
              and all(math.isfinite(row["estimate"]) and (row["speed_ps_per_s"] or 0) > 0 for row in results))
    speeds = {}
    for model in profiles:
        for n in (512, 4096):
            group = [row["speed_ps_per_s"] for row in results if row["model"] == model and row["sites"] == n]
            if group:
                speeds[f"{model}/N{n}"] = {"median": statistics.median(group),
                                            "range": [min(group), max(group)], "samples": len(group)}
    report = {"kind": f"{CAMPAIGN}-smoke", "passed": passed, "results": results,
              "central_checkpoint_structure_checks": structure, "block_checks": checks,
              "speed_ps_per_s": speeds, "workers_maximum": workers, "worker_cores": cores,
              "host_load_average_before_smoke": load, "protocol_sha256": content_hash(spec),
              "wall_seconds": time.monotonic() - start, "production_launched": False}
    REPORT.write_text(json.dumps(report, indent=2) + "\n")
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    spec, manifest, profiles = frozen_inputs()
    print(json.dumps(matrix_budget(spec, manifest), indent=2), flush=True)
    if args.smoke and not smoke(spec, manifest, profiles):
        raise SystemExit("Lineage smoke did not pass")


if __name__ == "__main__":
    main()
