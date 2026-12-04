#!/usr/bin/env python3
"""Prepare, smoke-test, run or compare the authorized K2 nominee nine-state confirmation."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot import k2_confirmation as k2  # noqa: E402
from waterpot.coordination_response import save  # noqa: E402
from waterpot.mlbop_extension import _analysis_result  # noqa: E402
from waterpot.optimization import content_hash  # noqa: E402
from waterpot.store import Store  # noqa: E402
from waterpot.track1_confirmation import _legacy_candidate_profile, load_confirmation_protocol  # noqa: E402


def smoke() -> dict:
    store = Store.for_namespace(ROOT / ".waterpot", k2.SMOKE_NAMESPACE)
    plan = k2.smoke_plan(root=ROOT)
    result = k2.K2ConfirmationSupervisor(store, plan, root=ROOT, maximum_workers=16).run()
    pressures = [_analysis_result(store, store.get_run(str(job["id"])))["observables"]["pressure"]["mean"]
                 for job in plan["jobs"]]
    verdict = k2.smoke_verdict(result["speeds_ps_per_s"], pressures)
    report = {"kind": "c35-k2-confirmation-smoke", "plan_sha256": plan["plan_sha256"],
              "speeds_ps_per_s": result["speeds_ps_per_s"], "pressures_bar": pressures,
              "verdict": verdict}
    report["report_sha256"] = content_hash(report)
    save(ROOT / "reports/c35-k2-confirmation-v1-smoke.json", report)
    return verdict


def compare() -> dict:
    protocol = k2.load_protocol()
    store = Store.for_namespace(ROOT / ".waterpot", k2.NAMESPACE)
    plan = k2.confirmation_plan(root=ROOT)
    assessment = k2.candidate_assessment(store, plan)
    parent = k2.parent_arm(protocol)
    recomputed = k2.parent_recomputation(ROOT)
    parity = {name: {"report": parent[name]["mean"],
                     "recomputed": recomputed["properties"][name]["mean"],
                     "relative_difference": abs(recomputed["properties"][name]["mean"] / parent[name]["mean"] - 1)}
              for name in k2.EOS_PROPERTIES}
    if any(item["relative_difference"] > 1e-6 for item in parity.values()):
        raise RuntimeError(f"parent parity check failed: {parity}")
    track1 = load_confirmation_protocol()
    parent_model = next(m for m in track1["models"] if m["label"] == protocol["parent_arm"]["label"])
    structure = k2.central_structure({
        "candidate": {"profile": k2.nominee_profile(protocol), "namespace": k2.NAMESPACE,
                      "campaign_id": k2.CAMPAIGN_ID},
        "parent": {"profile": _legacy_candidate_profile(parent_model, ROOT),
                   "namespace": "track1-confirmation", "campaign_id": "c35-track1-confirmation-v1"}})
    candidate = {name: {"mean": assessment["properties"][name]["mean"],
                        "standard_error": assessment["properties"][name]["standard_error"]}
                 for name in k2.EOS_PROPERTIES}
    arms = {"candidate": candidate, "parent": dict(parent)}
    for label, values in arms.items():
        values["ambient_density"] = k2.ambient_density(values)
        values["cohesion"] = structure[label]["cohesion_kJ_mol"]
        values["rdf_rmse"] = structure[label]["rdf_rmse"]
    differences = {name: k2.difference(arms["candidate"][name], arms["parent"][name])
                   for name in arms["candidate"]}
    classification = k2.classify(arms["candidate"], arms["parent"], protocol,
                                 candidate_rejected=assessment["disposition"] == "rejected")
    report = {"kind": "c35-k2-confirmation-comparison", "campaign_id": k2.CAMPAIGN_ID,
              "scientific_protocol_sha256": content_hash(protocol), "plan_sha256": plan["plan_sha256"],
              "candidate_assessment": assessment, "arms": arms, "differences": differences,
              "classification": classification, "parent_parity": parity, "structure": structure,
              "parent_benchmark_offset_check": {"cohesion_kJ_mol": 44.396591653000065,
                                                "rdf_rmse": 0.126450342}}
    report["report_sha256"] = content_hash(report)
    save(k2.REPORT_PATH, report)
    return {"outcome": classification["outcome"], "arms": arms, "differences": differences}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    if args.prepare_only:
        plan = k2.confirmation_plan(root=ROOT)
        result = {"status": "prepared", "plan_sha256": plan["plan_sha256"], "jobs": len(plan["jobs"]),
                  "integrated_ps": plan["integrated_ps"]}
    elif args.smoke:
        result = smoke()
    elif args.compare:
        result = compare()
    else:
        store = Store.for_namespace(ROOT / ".waterpot", k2.NAMESPACE)
        plan = k2.confirmation_plan(root=ROOT)
        result = k2.K2ConfirmationSupervisor(store, plan, root=ROOT, maximum_workers=args.workers,
                                             monitor_path=k2.MONITOR_PATH).run()
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
