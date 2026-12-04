"""Frozen adaptive stopping rules for EOS and convergence replica groups."""
from __future__ import annotations

import math
from dataclasses import dataclass


PURPOSE_OBSERVABLES = {
    "finite-size-reference": {"energy", "pressure", "density", "coordination", "structural_order"},
    "timestep-sensitivity": {"energy", "pressure", "density"},
    "thermostat-sensitivity": {"energy", "pressure", "density"},
    "barostat-sensitivity": {"energy", "pressure", "density"},
    "thermal-expansion": {"density"},
    "rdf-295.15K": {"coordination", "structural_order"},
}


@dataclass(frozen=True)
class AdaptiveDecision:
    disposition: str
    extend_all_replicas: bool
    reasons: tuple[str, ...]


def relevant_observables(job: dict) -> set[str]:
    if job.get("id", "").startswith("eos-"):
        return {"pressure"}
    observables: set[str] = set()
    for purpose in job.get("purposes", []):
        observables |= PURPOSE_OBSERVABLES.get(purpose, set())
    return observables or {"energy", "pressure"}


def replica_compatible(estimates: list[dict], z_limit: float = 3.0) -> bool:
    for left_index, left in enumerate(estimates):
        for right in estimates[left_index + 1:]:
            denominator = math.hypot(float(left["standard_error"]), float(right["standard_error"]))
            if denominator == 0:
                if float(left["mean"]) != float(right["mean"]):
                    return False
            elif abs(float(left["mean"]) - float(right["mean"])) / denominator > z_limit:
                return False
    return True


def decide(job: dict, replica_results: list[dict], production_ps: float) -> AdaptiveDecision:
    rules = job.get("adaptive_precision", job.get("execution_profile", {}).get("adaptive", {}))
    minimum_ess = float(rules.get("minimum_effective_samples", 100))
    z_limit = float(rules.get("replica_compatibility_z", 3.0))
    maximum = float(job.get("maximum_production_ps", 2000.0))
    reasons = []
    for observable in sorted(relevant_observables(job)):
        estimates = [result.get("observables", {}).get(observable) for result in replica_results]
        if any(value is None for value in estimates):
            reasons.append(f"missing-{observable}")
            continue
        if any(float(value["effective_sample_size"]) < minimum_ess for value in estimates):
            reasons.append(f"low-ess-{observable}")
        if observable == "pressure" and job.get("id", "").startswith("eos-"):
            maximum_se = float(rules.get("pressure_absolute_se_bar", rules.get("eos_pressure_absolute_se_bar", 15.0)))
            if any(float(value["standard_error"]) > maximum_se for value in estimates):
                reasons.append("pressure-se")
        if not replica_compatible(estimates, z_limit):
            reasons.append(f"incompatible-{observable}")
    if not reasons:
        return AdaptiveDecision("complete", False, ())
    if production_ps >= maximum:
        return AdaptiveDecision("inconclusive", False, tuple(reasons))
    return AdaptiveDecision("extend", True, tuple(reasons))
