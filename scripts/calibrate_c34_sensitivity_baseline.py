"""Calibrate the c34 Tier A pressure-screen baseline matched to c35-sensitivity-v1.

evaluate_sensitivity validates its c34 baseline against the protocol its states
ran with (the sensitivity seed and timings).  The original c34 calibration used
the Tier A seed, so sensitivity evaluations need this matched baseline.  Runs the
three Tier A density states of exact c34 once (95 ps).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot.coordination_response import save  # noqa: E402
from waterpot.optimization import OptimizationRegistry, content_hash  # noqa: E402
from waterpot.optimization_launch import _load_candidate_artifacts, calibrated_baseline  # noqa: E402
from waterpot.sensitivity_workflow import matched_tier_a_protocol  # noqa: E402
from waterpot.tier_a import evaluate_tier_a, tier_a_baseline  # noqa: E402

OUT = ROOT / "reports/c35-sensitivity-c34-baseline-v1.json"


def main():
    registry = OptimizationRegistry(ROOT / ".waterpot/c35/optimization")
    original = calibrated_baseline(registry)
    model, profile, _ = _load_candidate_artifacts(registry, original["candidate_id"], ROOT)
    protocol = matched_tier_a_protocol()
    evidence = evaluate_tier_a(original["candidate_id"], model, profile, root=ROOT, baseline=None,
                               protocol=protocol, baseline_run=True)
    baseline = tier_a_baseline(evidence)
    if baseline["protocol_sha256"] != content_hash(protocol):
        raise RuntimeError("baseline is not matched to the sensitivity Tier A protocol")
    report = {"kind": "c35-sensitivity-c34-baseline", "baseline": baseline, "evidence": evidence,
              "original_tier_a_baseline": original}
    report["report_sha256"] = content_hash(report)
    save(OUT, report)
    print(json.dumps({"pressure_screen_rmse_bar": baseline["pressure_screen_rmse_bar"],
                      "original_pressure_screen_rmse_bar": original["pressure_screen_rmse_bar"],
                      "status": evidence["status"]}, indent=2))


if __name__ == "__main__":
    main()
