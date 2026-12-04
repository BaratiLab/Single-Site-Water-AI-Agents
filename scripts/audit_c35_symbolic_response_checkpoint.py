#!/usr/bin/env python3
"""Audit the response checkpoint against its 2 ns conditional-extension rule."""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from waterpot.mlbop_extension import _analysis_result
from waterpot.optimization import content_hash
from waterpot.store import Store
from waterpot.symbolic_response import (_difference, _parent_reference, _scientific,
                                        load_response_protocol,
                                        projected_response_resolvable)
from waterpot.tier_b import _eos_estimates, _state_groups


def main() -> int:
    root = SCRIPT_ROOT
    protocol = load_response_protocol(root / "protocols/c35-symbolic-response-v1.json")
    source_path = root / "reports/c35-symbolic-response-checkpoint-v1.json"
    source = json.loads(source_path.read_text())
    store = Store.for_namespace(root / ".waterpot", "symbolic-response-v1")
    parent = _parent_reference(root, protocol)
    scientific = _scientific(protocol)
    corrected = {}
    excluded = []
    for amplitude in (-1.0, 1.0):
        latest = {}
        for run in store.list_runs():
            if (float(run.get("amplitude", 99.0)) != amplitude
                    or run.get("status") != "complete"
                    or not store.artifacts_for_run(str(run["id"]), "tier-b-analysis")):
                continue
            if float(run["production_ps"]) > float(protocol["decision_checkpoint_ps"]):
                excluded.append({"run_id": run["id"], "amplitude": amplitude,
                                 "group_id": run["group_id"], "replica": run["replica"],
                                 "production_ps": run["production_ps"],
                                 "excess_ps": float(run["production_ps"])
                                 - float(protocol["decision_checkpoint_ps"])})
                continue
            logical = str(run["logical_job_id"])
            previous = latest.get(logical)
            if previous is None or (float(run["production_ps"]), int(run.get("extension_round", 0))) > (
                    float(previous["production_ps"]), int(previous.get("extension_round", 0))):
                latest[logical] = run
        results = {logical: _analysis_result(store, run) for logical, run in latest.items()}
        jobs = [run["logical_job"] for run in latest.values()]
        states = _state_groups(jobs, results, "eos", "pressure", 1.96)
        properties = _eos_estimates(states, jobs, results, scientific)
        difference = _difference(properties, parent["properties"], 1.96)
        effect = difference["expansion"]["mean"]
        projected = projected_response_resolvable(
            properties["expansion"]["standard_error"],
            parent["properties"]["expansion"]["standard_error"],
            current_ps=2000.0, target_ps=4000.0, effect=effect)
        corrected[str(amplitude)] = {
            "properties": properties, "difference_from_locked_parent": difference,
            "state_production_ps": {run["group_id"]: run["production_ps"]
                                    for run in latest.values()},
            "minimum_response_met": abs(effect) >= 0.000009648,
            "pressure_gate": abs(properties["pressure"]["mean"] - 1.0) <= 50.0,
            "compressibility_gate": abs(properties["compressibility"]["mean"]
                                       - 0.000045246326) <= .1 * 0.000045246326,
            "projected_resolvable_by_4000_ps": projected,
        }
    audit = {
        "schema_version": 1, "kind": "c35-symbolic-response-protocol-deviation-audit",
        "source_checkpoint_sha256": source["checkpoint_sha256"],
        "source_checkpoint_preserved": True,
        "deviation": {
            "class": "conditional-extension-prediction-gate-omitted",
            "affected_amplitude": 1.0, "affected_group": "eos-T288.15-rho0.99705",
            "excess_production_ps_per_replica": 200.0,
            "aggregate_excess_production_ps": 600.0,
            "scientific_effect": "excluded-from-corrected-2ns-decision",
            "root_cause": ("The controller checked central effect and property gates at 2 ns but "
                           "did not check whether 4 ns could resolve the response above the locked-parent uncertainty floor."),
        },
        "excluded_runs": excluded,
        "corrected_2ns_evidence": corrected,
        "corrected_decision": {
            "status": "response-complete-paused",
            "minus_one": "stop: pressure failure, sub-threshold response, and unresolved difference",
            "plus_one": "stop: response cannot be resolved by 4 ns under the optimistic precision projection",
            "plus_minus_2_authorized": False,
            "calibration_authorized": False,
        },
        "implementation_correction": {
            "projection_guard_added": True,
            "locked_parent_uncertainty_floor_included": True,
            "normal_4ns_and_exceptional_6ns_lanes_enforced": True,
        },
    }
    audit["audit_sha256"] = content_hash(audit)
    json_path = root / "reports/c35-symbolic-response-protocol-deviation-v1.json"
    json_path.write_text(json.dumps(audit, indent=2, sort_keys=True) + "\n")
    minus, plus = corrected["-1.0"], corrected["1.0"]
    markdown = f"""# Symbolic-response protocol-deviation audit

The original checkpoint `{source['checkpoint_sha256']}` is preserved. One conditional `a=+1` continuation reached 2,200 ps at 288.15 K because the controller omitted the required projected-resolvability check at the 2,000 ps boundary. The excess 200 ps for each of three replicas is diagnostic-only and excluded below.

## Corrected 2 ns decision

| amplitude | expansion response | 95% half-width | pressure | pressure gate | projected resolvable by 4 ns |
|---:|---:|---:|---:|:---:|:---:|
| -1 | {minus['difference_from_locked_parent']['expansion']['mean']:.8g} | {minus['difference_from_locked_parent']['expansion']['half_width']:.8g} | {minus['properties']['pressure']['mean']:.3f} | {minus['pressure_gate']} | {minus['projected_resolvable_by_4000_ps']} |
| +1 | {plus['difference_from_locked_parent']['expansion']['mean']:.8g} | {plus['difference_from_locked_parent']['expansion']['half_width']:.8g} | {plus['properties']['pressure']['mean']:.3f} | {plus['pressure_gate']} | {plus['projected_resolvable_by_4000_ps']} |

Neither sign proceeds. `a=-1` fails pressure and has a sub-threshold unresolved response. `a=+1` remains unresolved, and even optimistic 4 ns scaling cannot overcome the locked-parent uncertainty floor. No `±2`, calibration, or Tier B work is authorized.

Audit SHA-256: `{audit['audit_sha256']}`.
"""
    (root / "reports/c35-symbolic-response-protocol-deviation-v1.md").write_text(markdown)
    print(json.dumps({"audit_sha256": audit["audit_sha256"],
                      "excluded_runs": len(excluded),
                      "corrected_decision": audit["corrected_decision"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
