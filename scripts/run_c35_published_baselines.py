#!/usr/bin/env python3
"""Prepare, smoke-test, run or compare the matched published-model benchmark (mW, ML-mW, K2 NPT)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot import k2_confirmation as k2  # noqa: E402
from waterpot import published_baselines as pb  # noqa: E402
from waterpot.coordination_response import save  # noqa: E402
from waterpot.k2_confirmation import _speed  # noqa: E402
from waterpot.mlbop_extension import _analysis_result  # noqa: E402
from waterpot.optimization import content_hash  # noqa: E402
from waterpot.store import Store  # noqa: E402
from waterpot.track1_confirmation import (_legacy_candidate_profile, confirmation_profiles,  # noqa: E402
                                          load_confirmation_protocol)

TRACK1 = ("track1-confirmation", "c35-track1-confirmation-v1")


def comparison_profiles() -> dict:
    """Profiles of the three archived arms, as they were executed."""
    track1 = load_confirmation_protocol()
    parent = next(m for m in track1["models"] if m["label"] == "786c9e00")
    mlbop = dict(confirmation_profiles(track1)["mlbop"])
    mlbop["candidate_id"] = "mlbop"
    return {"786c9e00": _legacy_candidate_profile(parent, ROOT), "mlbop": mlbop,
            "886c4b43": k2.nominee_profile()}


def structure_arms() -> dict:
    archived = comparison_profiles()
    profiles = pb.model_profiles()
    return {"786c9e00": {"profile": archived["786c9e00"], "namespace": TRACK1[0], "campaign_id": TRACK1[1]},
            "mlbop": {"profile": archived["mlbop"], "namespace": TRACK1[0], "campaign_id": TRACK1[1]},
            "886c4b43": {"profile": archived["886c4b43"], "namespace": k2.NAMESPACE,
                         "campaign_id": k2.CAMPAIGN_ID},
            "mW": {"profile": profiles["mW"], "namespace": pb.NAMESPACE, "campaign_id": pb.CAMPAIGN_ID},
            "ML-mW": {"profile": profiles["ML-mW"], "namespace": pb.NAMESPACE,
                      "campaign_id": pb.CAMPAIGN_ID}}


def verify_structure() -> dict:
    """No-MD parity: the generic structure pass on the archived arms against the K2 report."""
    arms = {key: value for key, value in structure_arms().items() if key in {"786c9e00", "886c4b43", "mlbop"}}
    values = pb.central_structure(arms, root=ROOT)
    reference = json.loads(k2.REPORT_PATH.read_text())["structure"]
    return {label: {"cohesion_kJ_mol": values[label]["cohesion_kJ_mol"]["mean"],
                    "rdf_rmse": values[label]["rdf_rmse"]["mean"],
                    "k2_report": ({"cohesion_kJ_mol": reference[key]["cohesion_kJ_mol"]["mean"],
                                   "rdf_rmse": reference[key]["rdf_rmse"]["mean"]}
                                  if (key := {"786c9e00": "parent", "886c4b43": "candidate"}.get(label)) else None)}
            for label in values}


def smoke() -> dict:
    pb.load_authorization()
    store = Store.for_namespace(ROOT / ".waterpot", pb.SMOKE_NAMESPACE)
    plan = pb.smoke_plan(root=ROOT)
    pb.PublishedBaselinesSupervisor(store, plan, root=ROOT).run()
    results = []
    for job in plan["jobs"]:
        run = store.get_run(str(job["id"]))
        observable = job["observables"][0]
        results.append({"model_label": job["model_label"], "purpose": job["purpose"],
                        "temperature_K": job["temperature_K"], "density_g_cm3": job["density_g_cm3"],
                        "value": _analysis_result(store, run)["observables"][observable]["mean"],
                        "speed": _speed(store, str(job["id"]))})
    verdict = pb.smoke_verdict(results, len(plan["jobs"]))
    report = {"kind": "c35-published-baselines-smoke", "plan_sha256": plan["plan_sha256"],
              "results": results, "verdict": verdict}
    report["report_sha256"] = content_hash(report)
    save(ROOT / "reports/c35-published-baselines-v1-smoke.json", report)
    return verdict


def compare() -> dict:
    protocol = pb.load_protocol()
    store = Store.for_namespace(ROOT / ".waterpot", pb.NAMESPACE)
    plan = pb.benchmark_plan(root=ROOT)
    eos = {"786c9e00": pb.eos_inputs(*TRACK1, "786c9e00", ROOT),
           "mlbop": pb.eos_inputs(*TRACK1, "mlbop", ROOT),
           "886c4b43": pb.eos_inputs(k2.NAMESPACE, k2.CAMPAIGN_ID, "886c4b43", ROOT),
           "mW": pb.eos_inputs(pb.NAMESPACE, pb.CAMPAIGN_ID, "mW", ROOT),
           "ML-mW": pb.eos_inputs(pb.NAMESPACE, pb.CAMPAIGN_ID, "ML-mW", ROOT)}
    estimator = {"786c9e00": load_confirmation_protocol(), "mlbop": load_confirmation_protocol(),
                 "886c4b43": k2.load_protocol(), "mW": protocol, "ML-mW": protocol}
    summaries = {label: pb.eos_summary(*eos[label], estimator[label]) for label in eos}
    densities = {label: pb.density_summary(store, plan, label, protocol)
                 for label in ("mW", "ML-mW", "886c4b43")}
    structure = pb.central_structure(structure_arms(), root=ROOT)
    arms = {}
    for label, summary in summaries.items():
        values = dict(summary["properties"])
        values["ambient_density"] = (densities[label]["ambient_density"] if label in densities
                                     else pb.frozen_density(label, protocol, ROOT))
        values["ambient_density_eos"] = k2.ambient_density(values)
        values["central_pressure_direct"] = summary["central_pressure_direct"]
        values["cohesion"] = structure[label]["cohesion_kJ_mol"]
        values["rdf_rmse"] = structure[label]["rdf_rmse"]
        if "npt_expansion" in densities.get(label, {}):
            values["npt_expansion"] = densities[label]["npt_expansion"]
        arms[label] = values
    report = {"kind": "c35-published-baselines-comparison", "campaign_id": pb.CAMPAIGN_ID,
              "scientific_protocol_sha256": content_hash(protocol), "plan_sha256": plan["plan_sha256"],
              "arms": arms, "eos_summaries": summaries, "density_summaries": densities,
              "structure": structure,
              "gates": {label: pb.gates(values, protocol) for label, values in arms.items()},
              "tradeoff_score": {label: pb.tradeoff_score(values, protocol) for label, values in arms.items()},
              "differences_vs_parent": {label: {name: k2.difference(values[name], arms["786c9e00"][name])
                                                for name in ("pressure", "compressibility", "expansion",
                                                             "pressure_temperature_slope", "ambient_density",
                                                             "cohesion", "rdf_rmse")}
                                        for label, values in arms.items() if label != "786c9e00"},
              "reproduction": pb.reproduction(arms, protocol),
              "interpretation": pb.interpretation(arms, protocol)}
    report["report_sha256"] = content_hash(report)
    save(pb.REPORT_PATH, report)
    return {"tradeoff_score": report["tradeoff_score"], "reproduction": report["reproduction"],
            "interpretation": report["interpretation"]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=pb.MAXIMUM_WORKERS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--verify-structure", action="store_true")
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    if args.prepare_only:
        plan = pb.benchmark_plan(root=ROOT)
        counts = {}
        for job in plan["jobs"]:
            key = f"{job['model_label']}/{job['purpose']}"
            counts[key] = counts.get(key, 0) + 1
        result = {"status": "prepared", "plan_sha256": plan["plan_sha256"], "jobs": len(plan["jobs"]),
                  "integrated_ps": plan["integrated_ps"], "counts": counts,
                  "smoke_jobs": len(pb.smoke_plan(root=ROOT)["jobs"])}
    elif args.verify_structure:
        result = verify_structure()
    elif args.smoke:
        result = smoke()
    elif args.compare:
        result = compare()
    else:
        pb.load_authorization()
        store = Store.for_namespace(ROOT / ".waterpot", pb.NAMESPACE)
        plan = pb.benchmark_plan(root=ROOT)
        result = pb.PublishedBaselinesSupervisor(store, plan, root=ROOT, maximum_workers=args.workers,
                                                 monitor_path=pb.MONITOR_PATH).run()
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
