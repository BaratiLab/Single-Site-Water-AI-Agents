#!/usr/bin/env python3
"""Analyze the completed lineage production and join it to five frozen comparator rows."""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import math
import multiprocessing
from pathlib import Path
import time

import run_c35_lineage_benchmark as lineage
from run_c35_lineage_production import AUTHORIZATION, STATUS, authorize, write_json
from waterpot.store import Store, sha256_file

ROOT = lineage.ROOT
CAMPAIGN = lineage.CAMPAIGN
AMBIENT_REPORT = ROOT / "reports/c35-published-baselines-v1.json"
EXTENDED_REPORT = ROOT / "reports/c35-benchmark-v2.json"
REPORT = ROOT / "reports" / f"{CAMPAIGN}.json"
MARKDOWN = REPORT.with_suffix(".md")
LABELS = {"mW-polynomial": "mW-polynomial (R5)", "c21": "c21 (R5)", "c34": "c34 (R6)",
          "786c9e00": "c35", "886c4b43": "c36 (K2)", "mW": "mW", "ML-mW": "ML-mW", "mlbop": "ML-BOP"}


def stage_store(stage, spec, manifest, profiles, status, densities=None):
    plan, scientific = lineage.stage_plan(spec, manifest, profiles, stage, production=True,
                                          diffusion_density=densities)
    store = Store.for_namespace(lineage.STORE_ROOT, plan["campaign_namespace"])
    if status["stages"][stage]["plan_sha256"] != plan["plan_sha256"]:
        raise RuntimeError(f"The {stage} production plan identity changed")
    records = store.list_runs()
    if ({r["id"] for r in records} != {j["id"] for j in plan["jobs"]}
            or any(r["status"] != "complete" for r in records)
            or any(not store.artifacts_for_run(r["id"], "tier-b-analysis") for r in records)):
        raise RuntimeError(f"The {stage} matrix has incomplete or unanalyzed replicas")
    return store, plan, scientific


def replica_structure(core, args):
    lineage.os.sched_setaffinity(0, {core})
    return lineage.ambient._replica_structure(args)


def ambient_results(store, plan, scientific, profiles, cores):
    tasks, keys = [], []
    output = {}
    for label, profile in profiles.items():
        model_jobs = [job for job in plan["jobs"] if job["model_label"] == label and job["purpose"] == "eos"]
        results = {job["logical_job_id"]: lineage._analysis_result(store, store.get_run(job["id"]))
                   for job in model_jobs}
        eos = lineage.ambient.eos_summary([job["logical_job"] for job in model_jobs], results, scientific)
        density = lineage.ambient.density_summary(store, plan, label, scientific)
        output[label] = {"eos": eos, "density": density,
                         "properties": {**eos["properties"], "central_pressure_direct": eos["central_pressure_direct"],
                                        "ambient_density": density["ambient_density"]}}
        for job in model_jobs:
            if (job["temperature_K"], job["density_g_cm3"]) != (298.15, 0.99705):
                continue
            records = [(item["path"], item["sha256"])
                       for item in store.artifacts_for_run(job["id"], "checkpoint")]
            isolated = lineage.ambient.isolated_energy(profile, ROOT)
            frames = int(job["production_ps"] * 1000 / (job["checkpoint_interval_steps"] * job["timestep_fs"]))
            tasks.append((records, profile, isolated, job["temperature_K"], frames, str(ROOT)))
            keys.append(label)
    with ProcessPoolExecutor(max_workers=len(tasks), mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(replica_structure, core, task) for core, task in zip(cores[:len(tasks)], tasks, strict=True)]
        for label, future in zip(keys, futures, strict=True):
            output[label].setdefault("structure", []).append(future.result())
    for row in output.values():
        for field, target in (("cohesion_kJ_mol", "cohesion"), ("rdf_rmse", "rdf_rmse")):
            replicas = [record[field] for record in row["structure"]]
            if len(replicas) != 3:
                raise RuntimeError("Ambient structure needs exactly three replicas")
            row["properties"][target] = {"mean": float(lineage.np.mean(replicas)),
                                         "standard_error": float(lineage.np.std(replicas, ddof=1) / math.sqrt(3))}
    return output


def qualify_rmse(summary):
    """Report eight-state RMSE only for a complete eight-state reference set."""
    result = dict(summary["held_out"])
    deviations = result["deviation_g_cm3"]
    estimate = result["rmse_g_cm3"]
    if len(deviations) == 8 and estimate is not None:
        errors = [summary["rho_t"][t]["standard_error"] for t in deviations]
        if estimate > 0:
            result["standard_error_g_cm3"] = math.sqrt(sum(
                (delta * error / (len(deviations) * estimate)) ** 2
                for delta, error in zip(deviations.values(), errors, strict=True)))
        else:
            result["standard_error_g_cm3"] = math.sqrt(sum(error**2 for error in errors) / len(errors))
    return result


def extended_result(store, plan, label, scientific):
    """Use the frozen analysis, retaining surviving observables if required density states fail."""
    try:
        summary = lineage.extended.model_summary(store, plan, label, scientific)
        if sum(row.get("standard_error", 0) > 0 for row in summary["rho_t"].values()) < 5:
            raise ValueError("The quartic fit requires five positively weighted density states")
        return summary
    except (KeyError, ValueError, FloatingPointError, lineage.np.linalg.LinAlgError) as error:
        # A guarded-out central state, or too few positively weighted states,
        # can make the original summary unable to render other valid results.
        curve, finite, diffusion, high = {}, {}, {}, None
        for runs in lineage.extended._group_runs(store, plan, label).values():
            first = runs[0]
            block, temp = first["block"], f"{first['temperature_K']:.2f}"
            if block == "diffusion":
                values = [lineage.extended._analysis_record(store, r["id"])["observables"] for r in runs]
                d = [v["diffusion_cm2_s"] for v in values]
                diffusion[str(first["sites"])] = {
                    "mean": float(lineage.np.mean(d)),
                    "standard_error": float(lineage.np.std(d, ddof=1) / math.sqrt(len(d))),
                    "box_length_A": float(lineage.np.mean([v["box_length_A"] for v in values])),
                    "temperature_K": float(lineage.np.mean([v["temperature_K"] for v in values])),
                    "replicas": d}
                continue
            state = lineage.extended._state([lineage.extended._replica_density(store, r) for r in runs])
            if block == "high_pressure":
                high = state
            else:
                (curve if block == "rho_t" else finite)[temp] = state
        usable = [(float(t), row["mean"], row["standard_error"]) for t, row in sorted(curve.items())
                  if "mean" in row and math.isfinite(row["standard_error"]) and row["standard_error"] > 0]
        if len(usable) >= 5:
            fit = lineage.extended.tmd_fit(*zip(*usable, strict=True))
        else:
            fit = {}
        if {"512", "4096"} <= diffusion.keys():
            diffusion["inf"] = lineage.extended.extrapolate_diffusion(diffusion["512"], diffusion["4096"])
        curve_by_t = {float(t): row for t, row in curve.items()}
        references = scientific["references"]["density_1bar_g_cm3"]
        held = (lineage.extended.held_out_rmse(curve_by_t, references)
                if any("mean" in curve.get(t, {}) for t in references)
                else {"points": 0, "deviation_g_cm3": {}, "rmse_g_cm3": None})
        return {"rho_t": curve, "high_pressure": high, "diffusion": diffusion, "fit": fit,
                "finite_size": finite, "held_out": held,
                "summary_limitation": f"Density qualification prevented the full frozen summary: {error}"}


def comparison_row(ambient_properties, extended_summary):
    out = {**ambient_properties, "tmd": extended_summary["fit"].get("tmd_K"),
           "tmd_below_range": extended_summary["fit"].get("tmd_below_range", False),
           "rho_rmse": qualify_rmse(extended_summary),
           "density_1000bar": extended_summary["high_pressure"],
           "diffusion_512": extended_summary["diffusion"].get("512"),
           "diffusion_4096": extended_summary["diffusion"].get("4096"),
           "diffusion_inf": extended_summary["diffusion"].get("inf")}
    return out


def frozen_comparators():
    ambient = lineage.read(AMBIENT_REPORT)
    extended = lineage.read(EXTENDED_REPORT)
    for report in (ambient, extended):
        expected = report.pop("report_sha256")
        if lineage.content_hash(report) != expected:
            raise RuntimeError("A frozen comparator report failed its identity check")
    return {label: comparison_row(ambient["arms"][label], extended["models"][label])
            for label in ("786c9e00", "886c4b43", "mW", "ML-mW", "mlbop")}


def mean_se(record, scale, decimals):
    if not record or "mean" not in record:
        return "Unavailable"
    mean = record["mean"] * scale
    error = record["standard_error"] * scale
    if 0 < error < 10 ** (-decimals):
        decimals = max(decimals, math.ceil(-math.log10(error)))
    return f"{mean:.{decimals}f} ± {error:.{decimals}f}"


def tmd_text(row):
    if row["tmd"] is None:
        return "Unresolved"
    t = row["tmd"]
    if row["tmd_below_range"]:
        return "<253.15 (bound)"
    if t["point"] >= 333.15:
        return "≥333.15 (edge)"
    return f"{t['point']:.2f} [{t['lower_95']:.2f}, {t['upper_95']:.2f}]"


def rmse_text(row):
    if row["points"] != 8:
        return f"Unavailable ({row['points']}/8)"
    return f"{row['rmse_g_cm3']:.5f} ± {row['standard_error_g_cm3']:.5f}"


def comparison_table(rows):
    text = [
        "| Model | Direct P (bar) | EOS intercept (bar) | κT (10⁻⁶ bar⁻¹) | αP (10⁻⁶ K⁻¹) | (∂P/∂T)ρ (bar/K) | NPT ρ (g/cm³) | Cohesion (kJ/mol) | O–O RDF RMSE | TMD (K) | 8-state ρ RMSE (g/cm³) | ρ at 1000 bar (g/cm³) | D₅₁₂ | D₄₀₉₆ | D∞ |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label, row in rows.items():
        values = [LABELS[label]]
        for key, scale, digits in (
                ("central_pressure_direct", 1, 1), ("pressure", 1, 1),
                ("compressibility", 1e6, 2), ("expansion", 1e6, 1),
                ("pressure_temperature_slope", 1, 2), ("ambient_density", 1, 5),
                ("cohesion", 1, 2), ("rdf_rmse", 1, 4)):
            values.append(mean_se(row.get(key), scale, digits))
        values.extend([tmd_text(row), rmse_text(row["rho_rmse"]), mean_se(row["density_1000bar"], 1, 5)])
        values.extend(mean_se(row[key], 1e5, 2) for key in ("diffusion_512", "diffusion_4096", "diffusion_inf"))
        text.append("| " + " | ".join(values) + " |")
    return text


def render_markdown(report):
    status = report["execution"]
    lines = [
        "# Matched single-site water lineage benchmark", "",
        f"All {report['jobs']} lineage jobs completed, totaling {report['integrated_ns']:.1f} ns "
        f"of equilibration and production in {status['wall_seconds'] / 3600:.2f} hours with up to "
        f"{status['maximum_workers']} workers. The three lineage rows use the frozen c35 ambient and "
        "extended protocols. The five comparator rows come from the original frozen reports. "
        "[Protocol](../protocols/c35-lineage-benchmark-v1.json) · [Data and evidence](c35-lineage-benchmark-v1.json)", "",
        *comparison_table(report["combined_models"]), "",
        "Entries are estimates ± one standard error. TMD brackets are frozen parametric-bootstrap "
        "95% intervals where a maximum is resolved. The 8-state density RMSE standard error propagates "
        "the independent state SEs by the delta method. All diffusion columns use 10⁻⁵ cm²/s. "
        "The D∞ estimator uses the observed 512- and 4096-site box lengths and a linear 1/L extrapolation.", "",
        "Direct pressure and RDF are at 298.15 K and 0.99705 g/cm³. The EOS intercept and derivatives "
        "use the linear nine-state fit. Ambient NPT density is at 298.15 K and 1 bar. Cohesion uses "
        "the isolated-site energy minus the per-site liquid potential energy plus RT. For the three lineage models, NVE diffusion "
        "uses that model’s own measured ambient NPT density. The fit uses the frozen 20–200 ps window.", "",
    ]
    for label, model in report["lineage_models"].items():
        detail = model["extended"]
        flagged = sum(3 - s["kept"] for s in detail["rho_t"].values())
        if flagged:
            lines.extend([f"- {LABELS[label]} had {flagged} density-curve replicas flagged by the frozen stability guard."])
        eos = model["ambient"]["eos"]
        if eos["disposition"] != "complete":
            half_width = 1.96e6 * eos["properties"]["expansion"]["standard_error"]
            lines.append(f"- {LABELS[label]} reached the frozen EOS run-length cap with "
                         f"a 95% expansion half-width of {half_width:.1f} × 10⁻⁶ K⁻¹. "
                         "The precision target was 19.3 × 10⁻⁶ K⁻¹. The table retains the estimate and SE.")
        if detail.get("summary_limitation"):
            lines.append(f"- {LABELS[label]} reported a qualified partial extended summary. {detail['summary_limitation']}")
    return "\n".join(lines).rstrip() + "\n"


def analyze(status):
    spec, manifest, profiles = lineage.frozen_inputs()
    authorize(spec)
    if status["state"] != "md-complete":
        raise RuntimeError("Production must be fully complete before aggregation")
    density_path = lineage.STORE_ROOT / "production-ambient-density.json"
    evidence = lineage.read(density_path)
    if sha256_file(density_path) != status["diffusion_density_evidence_sha256"]:
        raise RuntimeError("Diffusion density evidence changed")
    if {label: record["ambient_density"]["mean"] for label, record in evidence["models"].items()} != status["diffusion_density_g_cm3"]:
        raise RuntimeError("Recorded diffusion densities differ from the ambient evidence")
    store, plan, scientific = stage_store("ambient", spec, manifest, profiles, status)
    first = ambient_results(store, plan, scientific, profiles, status["cores"])
    store, plan, scientific = stage_store("extended", spec, manifest, profiles, status,
                                          status["diffusion_density_g_cm3"])
    second = {label: extended_result(store, plan, label, scientific) for label in profiles}
    ordered = ("mW-polynomial", "c21", "c34")
    rows = {label: comparison_row(first[label]["properties"], second[label]) for label in ordered}
    rows.update(frozen_comparators())
    report = {"kind": f"{CAMPAIGN}-report", "campaign": CAMPAIGN, "execution": status,
              "jobs": spec["budget"]["jobs"], "integrated_ns": spec["budget"]["integrated_ps"] / 1000,
              "protocol_sha256": sha256_file(lineage.PROTOCOL), "authorization_sha256": sha256_file(AUTHORIZATION),
              "seed_manifest_sha256": spec["seeds"]["canonical_sha256"], "diffusion_density_evidence": evidence,
              "lineage_models": {label: {"ambient": first[label], "extended": second[label]} for label in ordered},
              "combined_models": rows,
              "comparator_raw_sha256": {p.name: sha256_file(p) for p in (AMBIENT_REPORT, EXTENDED_REPORT)}}
    report["report_sha256"] = lineage.content_hash(report)
    write_json(REPORT, report)
    tmp = MARKDOWN.with_suffix(".tmp")
    tmp.write_text(render_markdown(report))
    tmp.replace(MARKDOWN)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    while True:
        if STATUS.is_file():
            state = lineage.read(STATUS)
            if state["state"] == "md-complete":
                print(analyze(state)["report_sha256"], flush=True)
                return 0
            if state["state"] in {"disk-stopped", "failed"}:
                print(json.dumps(state), flush=True)
                return 1
        if not args.watch:
            raise SystemExit("Production has not completed. Use --watch to wait for the terminal status.")
        time.sleep(15)


if __name__ == "__main__":
    raise SystemExit(main())
