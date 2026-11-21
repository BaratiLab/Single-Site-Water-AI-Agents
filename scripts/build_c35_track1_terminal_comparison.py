#!/usr/bin/env python3
"""Build and verify the terminal c35 Track 1 four-model comparison."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from waterpot.profile import content_hash
from waterpot.store import Store
from waterpot.track1_confirmation import (NAMESPACE,
                                          Track1ConfirmationSupervisor)


MODELS = ("786c9e00", "0eed4e87", "67306bca", "mlbop")
EOS_KEYS = (
    ("pressure", "pressure_bar", 1.0, 50.0),
    ("compressibility", "compressibility_bar_inverse", 0.000045246326,
     0.0000045246326),
    ("expansion", "expansion_K_inverse", 0.00025728743, 0.0000385931145),
    ("pressure_temperature_slope", "pressure_temperature_slope_bar_K",
     5.6863717, 2.84318585),
)
NON_EOS_KEYS = (
    ("ambient_density_g_cm3", 0.99705, 0.00299115),
    ("cohesion_kJ_mol", 43.98748, 2.0),
    ("rdf_rmse", 0.0, 0.15),
)
MC_SEED = 20261121
MC_DRAWS = 200_000


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def artifact_integrity(database: Path) -> dict:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    rows = connection.execute(
        "SELECT sha256, bytes, path FROM artifacts ORDER BY sha256").fetchall()
    missing, size_mismatches, hash_mismatches = [], [], []
    total_bytes = 0
    for expected_hash, expected_bytes, raw_path in rows:
        path = Path(raw_path)
        if not path.is_file():
            missing.append(str(path))
            continue
        actual_bytes = path.stat().st_size
        total_bytes += actual_bytes
        if actual_bytes != expected_bytes:
            size_mismatches.append(str(path))
            continue
        if sha256_file(path) != expected_hash:
            hash_mismatches.append(str(path))
    return {
        "artifact_records_checked": len(rows),
        "bytes_checked": total_bytes,
        "missing_artifacts": len(missing),
        "size_mismatches": len(size_mismatches),
        "hash_mismatches": len(hash_mismatches),
        "passed": not (missing or size_mismatches or hash_mismatches),
    }


def registry_summary(database: Path) -> dict:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    run_status = dict(connection.execute(
        "SELECT status, COUNT(*) FROM runs GROUP BY status").fetchall())
    attempt_status = dict(connection.execute(
        "SELECT status, COUNT(*) FROM attempts GROUP BY status").fetchall())
    roles = dict(connection.execute(
        "SELECT role, COUNT(*) FROM run_artifacts GROUP BY role").fetchall())
    start, finish = connection.execute(
        "SELECT MIN(started_at), MAX(finished_at) FROM attempts").fetchone()
    return {
        "run_status_counts": run_status,
        "attempt_status_counts": attempt_status,
        "artifact_role_counts": roles,
        "first_attempt_started_at": start,
        "terminal_attempt_finished_at": finish,
    }


def terminal_assessments(root: Path) -> tuple[dict, list[dict]]:
    store = Store.for_namespace(root / ".waterpot", NAMESPACE)
    supervisor = Track1ConfirmationSupervisor(store, root=root, maximum_workers=8)
    latest = supervisor._latest_runs()
    if len(latest) != 108:
        raise RuntimeError(f"expected 108 terminal logical jobs, found {len(latest)}")
    if {float(run["production_ps"]) for run in latest} != {2000.0}:
        raise RuntimeError("not every terminal logical job reached 2000 ps")
    assessments = supervisor._assessments()
    if set(assessments) != set(MODELS):
        raise RuntimeError("terminal model set mismatch")
    return assessments, latest


def property_record(value: dict, target: float, tolerance: float) -> dict:
    record = {key: float(value[key]) for key in
              ("mean", "standard_error", "half_width", "effective_sample_size",
               "replica_z", "production_ps")}
    record.update({
        "target": target,
        "tolerance": tolerance,
        "normalized_central_error": abs(record["mean"] - target) / tolerance,
        "central_accuracy": "pass" if abs(record["mean"] - target) <= tolerance else "fail",
    })
    return record


def combined_properties(assessments: dict, prior: dict) -> dict:
    output = {}
    for source_key, report_key, target, tolerance in EOS_KEYS:
        output[report_key] = {
            "source": "track1-fresh-seed-terminal-eos",
            "target": target,
            "tolerance": tolerance,
        }
        for model in MODELS:
            output[report_key][model] = property_record(
                assessments[model]["properties"][source_key], target, tolerance)
    for report_key, target, tolerance in NON_EOS_KEYS:
        output[report_key] = {
            "source": "frozen-matched-non-eos-benchmark",
            "target": target,
            "tolerance": tolerance,
        }
        for model in MODELS:
            old = prior["mandatory_properties"][report_key][model]
            record = {key: float(old[key]) for key in
                      ("mean", "standard_error", "half_width")}
            record.update({
                "normalized_central_error": abs(record["mean"] - target) / tolerance,
                "central_accuracy": "pass" if abs(record["mean"] - target) <= tolerance else "fail",
            })
            output[report_key][model] = record
    return output


def central_ranking(properties: dict) -> dict:
    errors = {model: {} for model in MODELS}
    for prop, values in properties.items():
        for model in MODELS:
            errors[model][prop] = values[model]["normalized_central_error"]
    scores = {model: sum(errors[model].values()) / len(errors[model]) for model in MODELS}
    thermo_keys = tuple(item[1] for item in EOS_KEYS)
    thermo = {model: sum(errors[model][key] for key in thermo_keys) / len(thermo_keys)
              for model in MODELS}
    ordered = sorted(MODELS, key=lambda model: (scores[model], model))
    thermo_ordered = sorted(MODELS, key=lambda model: (thermo[model], model))
    property_leaders = {}
    for prop in properties:
        property_leaders[prop] = min(
            MODELS, key=lambda model: (errors[model][prop], model))
    dominance = []
    for left in MODELS:
        for right in MODELS:
            if left == right:
                continue
            weak = all(errors[left][prop] <= errors[right][prop] for prop in properties)
            strict = any(errors[left][prop] < errors[right][prop] for prop in properties)
            if weak and strict:
                dominance.append({"dominates": left, "dominated": right})
    return {
        "normalization": "absolute central-value target error divided by mandatory tolerance",
        "property_normalized_errors": errors,
        "overall_mean_normalized_error": [
            {"rank": rank, "model": model, "score": scores[model]}
            for rank, model in enumerate(ordered, 1)],
        "eos_mean_normalized_error": [
            {"rank": rank, "model": model, "score": thermo[model]}
            for rank, model in enumerate(thermo_ordered, 1)],
        "property_leaders_by_central_error": property_leaders,
        "central_pareto_dominance_relations": dominance,
    }


def uncertainty_sensitivity(properties: dict) -> dict:
    means = np.empty((len(MODELS), len(properties)))
    standard_errors = np.empty_like(means)
    targets, tolerances = [], []
    for prop_index, (_, values) in enumerate(properties.items()):
        targets.append(float(values["target"]))
        tolerances.append(float(values["tolerance"]))
        for model_index, model in enumerate(MODELS):
            means[model_index, prop_index] = values[model]["mean"]
            standard_errors[model_index, prop_index] = values[model]["standard_error"]
    rng = np.random.default_rng(MC_SEED)
    samples = rng.normal(means[:, :, None], standard_errors[:, :, None],
                         size=(len(MODELS), len(properties), MC_DRAWS))
    errors = np.abs(samples - np.asarray(targets)[None, :, None])
    errors /= np.asarray(tolerances)[None, :, None]
    scores = errors.mean(axis=1)
    order = np.argsort(scores, axis=0)
    models = {}
    for model_index, model in enumerate(MODELS):
        models[model] = {
            "rank_probabilities": {
                str(rank + 1): float(np.mean(order[rank] == model_index))
                for rank in range(len(MODELS))},
            "mean_score": float(np.mean(scores[model_index])),
            "score_interval_95": [float(value) for value in
                                  np.quantile(scores[model_index], [0.025, 0.975])],
        }
    dominance = {}
    for left_index, left in enumerate(MODELS):
        for right_index, right in enumerate(MODELS):
            if left_index >= right_index:
                continue
            left_dominates = np.all(errors[left_index] <= errors[right_index], axis=0)
            right_dominates = np.all(errors[right_index] <= errors[left_index], axis=0)
            dominance[f"{left}_over_{right}"] = float(np.mean(left_dominates))
            dominance[f"{right}_over_{left}"] = float(np.mean(right_dominates))
    return {
        "status": "diagnostic-sensitivity-only",
        "draws": MC_DRAWS,
        "random_seed": MC_SEED,
        "assumption": "independent Gaussian property estimates; within-model EOS correlations are not represented",
        "models": models,
        "pairwise_all_property_dominance_probabilities": dominance,
    }


def build_report(root: Path, *, full_artifact_verification: bool) -> dict:
    database = root / ".waterpot/namespaces/track1-confirmation/index.sqlite3"
    prior_path = root / "reports/c35-mlbop-automatic-adaptive-final-comparison-v1.json"
    protocol_path = root / "protocols/c35-track1-confirmation-v1.json"
    execution_path = root / "protocols/c35-track1-confirmation-execution-v1.json"
    seeds_path = root / "protocols/c35-track1-confirmation-seeds-v1.json"
    authorization_path = root / "protocols/c35-track1-confirmation-active-v1.json"
    generator_path = root / "scripts/build_c35_track1_terminal_comparison.py"
    prior = json.loads(prior_path.read_text())
    assessments, latest = terminal_assessments(root)
    registry = registry_summary(database)
    if registry["run_status_counts"] != {"complete": 864}:
        raise RuntimeError("Track 1 registry is not terminal-complete")
    if registry["artifact_role_counts"].get("tier-b-analysis") != 864:
        raise RuntimeError("Track 1 analysis artifact count mismatch")
    integrity = (artifact_integrity(database) if full_artifact_verification else
                 {"status": "not-recomputed"})
    properties = combined_properties(assessments, prior)
    terminal = {}
    for model in MODELS:
        value = assessments[model]
        terminal[model] = {
            "disposition": value["disposition"],
            "reason": value["reason"],
            "replica_disposition": value["replica_assessment"]["disposition"],
            "replica_failures": value["replica_assessment"].get("failures", []),
            "expansion_half_width_K_inverse": value["expansion_half_width"],
            "expansion_half_width_limit_K_inverse": value["expansion_half_width_limit"],
            "maximum_replica_z": value["properties"]["pressure"]["replica_z"],
            "minimum_effective_sample_size": value["properties"]["pressure"]["effective_sample_size"],
        }
    report = {
        "schema_version": 1,
        "kind": "c35-track1-terminal-comparison",
        "generated_at": registry["terminal_attempt_finished_at"],
        "execution_source_commit": "2a50a178677eb69cd8ffd50c9dc589dc285fc4ad",
        "scope": {
            "track1_namespace": NAMESPACE,
            "fresh_eos_models": list(MODELS),
            "fresh_eos_only": True,
            "combined_ranking_uses_frozen_non_eos_properties": True,
            "signed_evaluations_modified": False,
            "coefficient_tier_b_accounting": False,
            "symbolic_unlock_accounting": False,
            "md_run_by_report_builder": False,
        },
        "sources": {
            "registry_path": ".waterpot/namespaces/track1-confirmation/index.sqlite3",
            "registry_raw_sha256": sha256_file(database),
            "scientific_protocol_raw_sha256": sha256_file(protocol_path),
            "execution_protocol_raw_sha256": sha256_file(execution_path),
            "seed_manifest_raw_sha256": sha256_file(seeds_path),
            "authorization_raw_sha256": sha256_file(authorization_path),
            "frozen_non_eos_report_path": str(prior_path.relative_to(root)),
            "frozen_non_eos_report_raw_sha256": sha256_file(prior_path),
            "frozen_non_eos_report_sha256": prior["report_sha256"],
            "generator_raw_sha256": sha256_file(generator_path),
        },
        "execution": {
            "terminal_status": "complete-at-authorized-ceiling",
            "logical_jobs": len(latest),
            "models": 4,
            "eos_states_per_model": 9,
            "replicas_per_state": 3,
            "production_ps_per_replica": 2000.0,
            "equilibration_ps_per_replica": 100.0,
            "total_integrated_ps": 226800.0,
            "registered_run_records": 864,
            "registry": registry,
            "artifact_integrity": integrity,
        },
        "terminal_assessments": terminal,
        "mandatory_properties": properties,
        "accuracy_outcomes": {
            model: {
                "central_accuracy_failures": [
                    prop for prop, values in properties.items()
                    if values[model]["central_accuracy"] == "fail"],
                "terminal_disposition": terminal[model]["disposition"],
                "precision_or_consistency_reason": terminal[model]["reason"],
            } for model in MODELS
        },
        "tradeoff_ranking": central_ranking(properties),
        "uncertainty_sensitivity": uncertainty_sensitivity(properties),
        "interpretation": {
            "scientific_result": "All four models remain below the thermal-expansion accuracy interval. The three c34/c35 candidates pass every replica-level gate but miss the common aggregate expansion half-width target at 2000 ps. ML-BOP additionally retains a central-state pressure replica-compatibility failure.",
            "ranking_result": "The seven-property central-value order is 786c9e00, 67306bca, 0eed4e87, then ML-BOP. This combines fresh Track 1 EOS results with the frozen matched density, cohesion, and RDF results.",
            "pareto_result": "786c9e00 centrally dominates plain ML-BOP on all seven tested normalized errors, but the dominance is not uncertainty-robust because the expansion estimates overlap and the benchmark is narrow.",
            "adaptive_result": "The automatic policy correctly exhausted the common cap without human round selection, but all 108 logical jobs ultimately reached 2000 ps, so this campaign does not demonstrate an MD-cost saving over a fixed 2000 ps design.",
            "publication_result": "The terminal evidence supports a scoped methods/case-study contribution and a negative representability result for the present coefficient family. It does not support a comprehensive benchmark or general superiority over ML-BOP.",
        },
        "claim_boundaries": {
            "supported": [
                "Under the exact seven-property ambient-state benchmark, 786c9e00 has the lowest central normalized error.",
                "Under central estimates, 786c9e00 is better than the tested plain ML-BOP variant on all seven normalized errors.",
                "All three candidates show a persistent thermal-expansion deficit after fresh-seed sampling to the common 2000 ps cap.",
                "Immutable, uncertainty-gated execution exposed both an aggregate precision ceiling and an ML-BOP replica-consistency failure.",
            ],
            "not_supported": [
                "The candidates are generally more accurate than ML-BOP across water's phase diagram.",
                "The benchmark is comprehensive for water potentials.",
                "Any model met the common terminal expansion-precision target.",
                "Adaptive allocation reduced total MD cost in this terminal campaign.",
                "The current coefficient-only candidate is ready as a general-purpose water potential.",
            ],
        },
        "recommended_next_steps": [
            "Treat the persistent expansion deficit as evidence to test the coordination-dependent angular-stiffness symbolic hypothesis rather than extending the same coefficient forms further.",
            "Preserve this cap-limited comparison as the preregistered baseline for every symbolic candidate.",
            "Use held-out temperatures and pressures and add mW, mW_UQ, and ML-mW before making an accuracy-contribution claim.",
            "Add dynamics, computational cost, and at least one phase or transferability axis before presenting a new-potential paper.",
            "If exact rank precision is required, authorize new independent replica batches rather than silently relaxing the aggregate half-width gate.",
        ],
    }
    report["report_sha256"] = content_hash(report)
    return report


def markdown(report: dict) -> str:
    props = report["mandatory_properties"]
    models = MODELS
    rows = []
    display = (
        ("pressure_bar", "Pressure (bar)", ".3f"),
        ("compressibility_bar_inverse", "Compressibility (1e-5/bar)", ".3f"),
        ("expansion_K_inverse", "Expansion (1e-4/K)", ".3f"),
        ("pressure_temperature_slope_bar_K", "dP/dT (bar/K)", ".3f"),
        ("ambient_density_g_cm3", "Density (g/cm3)", ".6f"),
        ("cohesion_kJ_mol", "Cohesion (kJ/mol)", ".3f"),
        ("rdf_rmse", "RDF RMSE", ".6f"),
    )
    for key, label, fmt in display:
        cells = []
        for model in models:
            mean = props[key][model]["mean"]
            half = props[key][model]["half_width"]
            if key == "compressibility_bar_inverse":
                mean, half = mean * 1e5, half * 1e5
            elif key == "expansion_K_inverse":
                mean, half = mean * 1e4, half * 1e4
            cells.append(f"{mean:{fmt}} +/- {half:{fmt}}")
        rows.append(f"| {label} | " + " | ".join(cells) + " |")
    ranking = report["tradeoff_ranking"]["overall_mean_normalized_error"]
    rank_rows = [f"| {item['rank']} | `{item['model']}` | {item['score']:.4f} | "
                 f"{100*report['uncertainty_sensitivity']['models'][item['model']]['rank_probabilities']['1']:.2f}% |"
                 for item in ranking]
    terminal_rows = []
    for model in models:
        item = report["terminal_assessments"][model]
        terminal_rows.append(
            f"| `{model}` | {item['replica_disposition']} | "
            f"{item['expansion_half_width_K_inverse']:.8f} | {item['reason']} |")
    failures = []
    for model in models:
        values = report["accuracy_outcomes"][model]["central_accuracy_failures"]
        failures.append(f"| `{model}` | {', '.join(values) or 'none'} |")
    return "\n".join([
        "# C35 Track 1 terminal four-model comparison", "",
        "Track 1 finished at the frozen 2,000 ps ceiling for every EOS replica.",
        "All 864 registered runs completed and all 864 terminal analyses are present.",
        "No signed candidate evaluation was modified, and this isolated benchmark does",
        "not count toward coefficient Tier B or symbolic unlock.", "",
        "The canonical JSON record is",
        "`reports/c35-track1-terminal-comparison-v1.json`. Its canonical SHA-256,",
        "computed with the `report_sha256` field omitted, is",
        f"`{report['report_sha256']}`.", "",
        "## Terminal uncertainty result", "",
        "The common expansion 95% half-width limit was `0.00001929655725 K^-1`.",
        "The three candidates passed every replica-level gate but reached the aggregate",
        "precision ceiling. ML-BOP also retained a central-state pressure replica",
        "compatibility failure (`z = 3.275 > 3`).", "",
        "| Model | Replica result | Expansion half-width | Terminal reason |",
        "|---|---|---:|---|", *terminal_rows, "",
        "All four expansion confidence intervals remain below the accuracy floor, so",
        "additional sampling is not expected to rescue the present coefficient forms.", "",
        "## Combined mandatory properties", "",
        "EOS values below are the terminal fresh-seed Track 1 estimates. Density,",
        "cohesion, and RDF are the frozen matched non-EOS estimates. Values are mean",
        "+/- 95% half-width.", "",
        "| Property | 786c9e00 | 0eed4e87 | 67306bca | ML-BOP |",
        "|---|---:|---:|---:|---:|", *rows, "",
        "| Model | Central accuracy failures |", "|---|---|", *failures, "",
        "## Tradeoff ranking", "",
        "The descriptive score is the mean absolute central error divided by each",
        "mandatory tolerance. Lower is better.", "",
        "| Rank | Model | Score | Diagnostic probability of rank 1 |",
        "|---:|---|---:|---:|", *rank_rows, "",
        "The rank probabilities are only a sensitivity calculation: they use 200,000",
        "independent Gaussian draws and do not represent within-model EOS correlations.",
        "They support ranking stability, not a formal posterior probability.", "",
        "`786c9e00` centrally Pareto-dominates the tested plain ML-BOP variant across",
        "all seven errors. That dominance is not uncertainty-robust: its probability is",
        f"{100*report['uncertainty_sensitivity']['pairwise_all_property_dominance_probabilities']['786c9e00_over_mlbop']:.1f}% under the diagnostic independence approximation.", "",
        "## Publication interpretation", "",
        "The strongest defensible contribution is a provenance-locked, uncertainty-gated",
        "methods case study showing that evaluator semantics, replica consistency, and a",
        "common stopping rule materially constrain model qualification. The results also",
        "provide a useful negative result: the current coefficient family preserves strong",
        "pressure/density/cohesion/RDF behavior but does not reproduce thermal expansion.", "",
        "This supports a scoped ambient-state statement about the tested observables. It",
        "does not establish a comprehensive benchmark or general superiority over ML-BOP",
        "across phase behavior, dynamics, interfaces, or transferability.", "",
        "## Next step", "",
        "Use this terminal comparison as the frozen baseline for the coordination-dependent",
        "angular-stiffness symbolic hypothesis. Add held-out states and established mW-family",
        "baselines before making a new-potential accuracy claim. New replica batches require",
        "separate approval and should be used only if exact rank precision is necessary.", "",
    ])


def verify_existing(root: Path, report_path: Path) -> dict:
    report = json.loads(report_path.read_text())
    claimed = report.pop("report_sha256")
    computed = content_hash(report)
    report["report_sha256"] = claimed
    source_results = {}
    mappings = {
        "registry_raw_sha256": root / report["sources"]["registry_path"],
        "scientific_protocol_raw_sha256": root / "protocols/c35-track1-confirmation-v1.json",
        "execution_protocol_raw_sha256": root / "protocols/c35-track1-confirmation-execution-v1.json",
        "seed_manifest_raw_sha256": root / "protocols/c35-track1-confirmation-seeds-v1.json",
        "authorization_raw_sha256": root / "protocols/c35-track1-confirmation-active-v1.json",
        "frozen_non_eos_report_raw_sha256": root / report["sources"]["frozen_non_eos_report_path"],
        "generator_raw_sha256": root / "scripts/build_c35_track1_terminal_comparison.py",
    }
    for field, path in mappings.items():
        source_results[field] = sha256_file(path) == report["sources"][field]
    registry = registry_summary(root / report["sources"]["registry_path"])
    assessments, latest = terminal_assessments(root)
    live_terminal = (len(latest) == 108 and
                     all(value["disposition"] == "inconclusive"
                         for value in assessments.values()))
    result = {
        "report_hash_claimed": claimed,
        "report_hash_computed": computed,
        "report_hash_matches": claimed == computed,
        "source_hashes_match": all(source_results.values()),
        "source_checks": source_results,
        "registry_complete_runs": registry["run_status_counts"].get("complete", 0),
        "live_terminal_assessments_match": live_terminal,
    }
    result["passed"] = (result["report_hash_matches"] and
                        result["source_hashes_match"] and
                        result["registry_complete_runs"] == 864 and
                        result["live_terminal_assessments_match"])
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--root", type=Path, default=root)
    parser.add_argument("--json", type=Path,
                        default=root / "reports/c35-track1-terminal-comparison-v1.json")
    parser.add_argument("--markdown", type=Path,
                        default=root / "reports/c35-track1-terminal-comparison-v1.md")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--skip-artifact-hashes", action="store_true")
    args = parser.parse_args()
    resolved_root = args.root.resolve()
    if args.verify:
        result = verify_existing(resolved_root, args.json.resolve())
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["passed"] else 1
    report = build_report(resolved_root,
                          full_artifact_verification=not args.skip_artifact_hashes)
    args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    args.markdown.write_text(markdown(report))
    print(json.dumps({
        "report_sha256": report["report_sha256"],
        "terminal_status": report["execution"]["terminal_status"],
        "artifact_integrity": report["execution"]["artifact_integrity"],
        "ranking": report["tradeoff_ranking"]["overall_mean_normalized_error"],
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
