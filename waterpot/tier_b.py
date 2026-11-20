"""Deterministic Tier B planning, adaptive continuation, and metric aggregation."""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import statistics
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Mapping, Sequence

from .eos import fit
from .optimization import SearchController, canonical_json, content_hash, tier_b_precision
from .store import Store


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_V1_PATH = ROOT / "protocols/c35-tier-b-v1.json"
PROTOCOL_V2_PATH = ROOT / "protocols/c35-tier-b-v2.json"
ACTIVE_PROTOCOL_PATH = ROOT / "protocols/c35-tier-b-active-v1.json"
PROTOCOL_PATH = PROTOCOL_V2_PATH


def _validate_active_selection(protocol: Mapping[str, object]) -> None:
    selection = json.loads(ACTIVE_PROTOCOL_PATH.read_text())
    active = selection.get("active_protocol", {})
    if (selection.get("kind") != "c35-tier-b-active-protocol-selection"
            or selection.get("scope") != "future-tier-b-evaluations-only"
            or active.get("name") != protocol.get("name")
            or active.get("canonical_sha256") != content_hash(protocol)
            or selection.get("constraints", {}).get("v1_signed_records_immutable") is not True
            or selection.get("constraints", {}).get("retrospective_replacement_forbidden") is not True):
        raise ValueError("active Tier B protocol selection is invalid")


def load_tier_b_protocol(path: Path = PROTOCOL_PATH) -> dict:
    resolved = Path(path).resolve()
    protocol = json.loads(resolved.read_text())
    name = protocol.get("name")
    if protocol.get("kind") != "c35-tier-b-protocol" or name not in {"c35-tier-b-v1", "c35-tier-b-v2"}:
        raise ValueError("unsupported Tier B protocol")
    if not (protocol["replicas"] == 3 and protocol["central_replicas"] == 5
            and protocol["extension_ps"] == 200.0 and protocol["maximum_production_ps"] == 2000.0):
        raise ValueError("Tier B replication or adaptive schedule is not frozen")
    if protocol["maximum_production_ps"] % protocol["extension_ps"]:
        raise ValueError("Tier B maximum must be divisible by its extension chunk")
    precision = protocol["precision"]
    if name == "c35-tier-b-v2":
        if (protocol.get("supersedes") != "c35-tier-b-v1"
                or protocol.get("status") != "proposed"
                or protocol.get("activation_requires_explicit_approval") is not True
                or precision.get("pressure_precision_policy") != "standard-error-only"
                or "pressure" in precision["scalar_tolerances"]):
            raise ValueError("Tier B v2 pressure precision policy is invalid")
    if resolved == PROTOCOL_PATH.resolve():
        _validate_active_selection(protocol)
    return protocol


def _pressure_half_width_applies(protocol: Mapping[str, object]) -> bool:
    return protocol["precision"].get("pressure_precision_policy") != "standard-error-only"


def _job(candidate_id: str, protocol: Mapping[str, object], group_id: str, group_index: int,
         replica: int, *, purpose: str, ensemble: str, temperature: float,
         density: float | None, pressure: float | None, observables: Sequence[str]) -> dict:
    identity = {"candidate_id": candidate_id, "protocol": protocol["name"],
                "group_id": group_id, "replica": replica}
    return {"id": content_hash(identity), "candidate_id": candidate_id, "protocol": protocol["name"],
            "group_id": group_id, "purpose": purpose, "ensemble": ensemble,
            "sites": protocol["sites"], "temperature_K": float(temperature),
            "density_g_cm3": None if density is None else float(density),
            "pressure_bar": None if pressure is None else float(pressure), "replica": replica,
            "covered_by_standard_reservation": replica < int(protocol["replicas"]),
            "seed": int(protocol["seed_base"] + group_index * 10 + replica),
            "equilibration_ps": float(protocol["equilibration_ps"]),
            "production_ps": float(protocol["initial_production_ps"]),
            "extension_ps": float(protocol["extension_ps"]),
            "maximum_production_ps": float(protocol["maximum_production_ps"]),
            "observables": list(observables)}


def tier_b_jobs(candidate_id: str, protocol: Mapping[str, object] | None = None, *,
                finalist: bool = False, unresolved_curvature: bool = False) -> list[dict]:
    """Create 39 ordinary jobs, or 41 when five central EOS replicas are justified."""
    p = dict(protocol or load_tier_b_protocol())
    jobs, group_index = [], 0
    central = p["eos"]["central_state"]
    for temperature, density in itertools.product(p["eos"]["temperatures_K"], p["eos"]["densities_g_cm3"]):
        group = f"eos-T{temperature:.2f}-rho{density:.5f}"
        count = p["central_replicas"] if ((finalist or unresolved_curvature)
                                           and temperature == central["temperature_K"]
                                           and density == central["density_g_cm3"]) else p["replicas"]
        jobs.extend(_job(candidate_id, p, group, group_index, replica, purpose="eos", ensemble="nvt",
                         temperature=temperature, density=density, pressure=None, observables=["pressure"])
                    for replica in range(count))
        group_index += 1
    for temperature in p["density"]["temperatures_K"]:
        group = f"density-T{temperature:.2f}"
        jobs.extend(_job(candidate_id, p, group, group_index, replica, purpose="density", ensemble="npt",
                         temperature=temperature, density=None, pressure=p["density"]["pressure_bar"],
                         observables=["density"])
                    for replica in range(p["replicas"]))
        group_index += 1
    structure = p["structure"]
    group = f"structure-T{structure['temperature_K']:.2f}-rho{structure['density_g_cm3']:.5f}"
    observables = ["rdf_rmse", "cohesion", "energy", "coordination", "tetrahedral_order"]
    jobs.extend(_job(candidate_id, p, group, group_index, replica, purpose="structure", ensemble="nvt",
                     temperature=structure["temperature_K"], density=structure["density_g_cm3"],
                     pressure=None, observables=observables)
                for replica in range(p["replicas"]))
    return jobs


def tier_b_initial_reservation_ps(jobs: Sequence[Mapping[str, object]]) -> float:
    return sum(float(job["equilibration_ps"]) + float(job["production_ps"]) for job in jobs)


def reserve_tier_b_continuation(controller: SearchController, evaluation_id: str,
                                assessment: Mapping[str, object]) -> tuple[float, bool]:
    additional = float(assessment.get("additional_reservation_ps", 0.0))
    actions = assessment.get("actions")
    if additional <= 0 or not isinstance(actions, list) or not actions:
        raise ValueError("assessment has no adaptive MD to reserve")
    identity = content_hash({"evaluation_id": evaluation_id, "actions": actions})
    return controller.reserve_tier_b_extension(evaluation_id, additional, identity)


def _finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _estimate(value: Mapping[str, object], multiplier: float) -> dict:
    mean, standard_error = value.get("mean"), value.get("standard_error")
    ess = value.get("effective_sample_size")
    if not (_finite(mean) and _finite(standard_error) and float(standard_error) >= 0
            and _finite(ess) and float(ess) > 0):
        raise ValueError("Tier B estimates require finite mean, nonnegative SE, and positive ESS")
    half_width = value.get("half_width", multiplier * float(standard_error))
    if not _finite(half_width) or float(half_width) < 0:
        raise ValueError("Tier B estimate half-width is invalid")
    return {"mean": float(mean), "standard_error": float(standard_error),
            "effective_sample_size": float(ess), "half_width": float(half_width)}


def _replica_z(estimates: Sequence[Mapping[str, float]]) -> float:
    maximum = 0.0
    for left, right in itertools.combinations(estimates, 2):
        denominator = math.hypot(left["standard_error"], right["standard_error"])
        delta = abs(left["mean"] - right["mean"])
        maximum = max(maximum, delta / denominator if denominator else (math.inf if delta else 0.0))
    return maximum


def _grouped(jobs: Sequence[Mapping[str, object]]) -> dict[str, list[Mapping[str, object]]]:
    groups: dict[str, list[Mapping[str, object]]] = defaultdict(list)
    for job in jobs:
        groups[str(job["group_id"])].append(job)
    return {name: sorted(items, key=lambda item: int(item["replica"])) for name, items in sorted(groups.items())}


def assess_tier_b(jobs: Sequence[Mapping[str, object]], results: Mapping[str, Mapping[str, object]], *,
                  protocol: Mapping[str, object] | None = None, finalist: bool = False) -> dict:
    """Return initial/extension actions or a terminal adaptive disposition."""
    p = dict(protocol or load_tier_b_protocol())
    precision = p["precision"]
    actions, failures, maximum_reached = [], [], False
    for group_id, group in _grouped(jobs).items():
        available = [results.get(str(job["id"])) for job in group]
        if any(result is None for result in available):
            for job, result in zip(group, available):
                if result is None:
                    actions.append({"job_id": job["id"], "group_id": group_id, "action": "initial",
                                    "production_ps": job["production_ps"],
                                    "reserve_ps": (0.0 if job["covered_by_standard_reservation"] else
                                                   job["equilibration_ps"] + job["production_ps"])})
            continue
        if any(result.get("safety_failure") or result.get("dangerous_neighbor_build") for result in available):
            failures.append(f"{group_id}:safety")
            continue
        lengths = {float(result.get("production_ps", -1)) for result in available}
        if len(lengths) != 1 or next(iter(lengths)) < p["initial_production_ps"]:
            failures.append(f"{group_id}:replica-length-mismatch")
            continue
        production = next(iter(lengths))
        group_reasons = []
        for observable in group[0]["observables"]:
            try:
                estimates = [_estimate(result["observables"][observable], precision["confidence_multiplier"])
                             for result in available]
            except (KeyError, TypeError, ValueError) as exc:
                group_reasons.append(f"{observable}:invalid:{exc}")
                continue
            if any(item["effective_sample_size"] < precision["minimum_effective_samples"] for item in estimates):
                group_reasons.append(f"{observable}:ess")
            if _replica_z(estimates) > precision["replica_compatibility_z"]:
                group_reasons.append(f"{observable}:replica-compatibility")
            tolerance = precision["scalar_tolerances"].get(observable)
            if (tolerance is not None
                    and any(item["half_width"] > tolerance / 2 for item in estimates)):
                group_reasons.append(f"{observable}:uncertainty")
            if observable == "pressure":
                limit = (precision["finalist_pressure_standard_error_bar"] if finalist
                         else precision["pressure_standard_error_bar"])
                if any(item["standard_error"] > limit for item in estimates):
                    group_reasons.append("pressure:standard-error")
        if group_reasons:
            failures.extend(f"{group_id}:{reason}" for reason in sorted(set(group_reasons)))
            if production >= p["maximum_production_ps"]:
                maximum_reached = True
            else:
                extension = min(p["extension_ps"], p["maximum_production_ps"] - production)
                actions.extend({"job_id": job["id"], "group_id": group_id, "action": "extend",
                                "production_ps": extension, "reserve_ps": extension,
                                "from_production_ps": production,
                                "target_production_ps": production + extension}
                               for job in group)
    if any(reason.endswith(":safety") or "replica-length-mismatch" in reason for reason in failures):
        disposition = "rejected"
        actions = []
    elif actions:
        disposition = "run" if any(item["action"] == "initial" for item in actions) else "extend"
    elif maximum_reached:
        disposition = "inconclusive"
    elif failures:
        # Invalid estimates at their ceiling are inconclusive, never passing.
        disposition = "inconclusive"
    else:
        disposition = "complete"
    return {"disposition": disposition, "actions": actions, "failures": sorted(set(failures)),
            "additional_reservation_ps": sum(float(item["reserve_ps"]) for item in actions)}


def _combine(values: Sequence[Mapping[str, object]], multiplier: float) -> dict:
    estimates = [_estimate(value, multiplier) for value in values]
    count = len(estimates)
    mean = sum(item["mean"] for item in estimates) / count
    within = math.sqrt(sum(item["standard_error"]**2 for item in estimates)) / count
    between = statistics.stdev(item["mean"] for item in estimates) / math.sqrt(count) if count > 1 else 0.0
    standard_error = max(within, between)
    return {"mean": mean, "standard_error": standard_error,
            "effective_sample_size": sum(item["effective_sample_size"] for item in estimates),
            "half_width": multiplier * standard_error, "replica_z": _replica_z(estimates)}


def _state_groups(jobs, results, purpose, observable, multiplier):
    output = []
    for _, group in _grouped([job for job in jobs if job["purpose"] == purpose]).items():
        combined = _combine([results[job["id"]]["observables"][observable] for job in group], multiplier)
        output.append({"temperature_K": group[0]["temperature_K"],
                       "density_g_cm3": group[0]["density_g_cm3"], "estimate": combined,
                       "production_ps": min(float(results[job["id"]]["production_ps"]) for job in group)})
    return output


def _eos_estimates(states: list[dict], jobs, results, protocol) -> dict:
    state_values = [{"temperature_K": state["temperature_K"], "density_g_cm3": state["density_g_cm3"],
                     "pressure_bar": state["estimate"]["mean"]} for state in states]
    central = fit(state_values)
    names = {"pressure": central.intercept_bar, "compressibility": central.kappa_bar_inverse,
             "expansion": central.alpha_K_inverse, "pressure_temperature_slope": central.coefficients[2]}
    uncertainty = {}
    for property_name, base_value in names.items():
        variance = 0.0
        for index, state in enumerate(states):
            se = state["estimate"]["standard_error"]
            step = max(se * 1e-3, 1e-6)
            plus, minus = [dict(item) for item in state_values], [dict(item) for item in state_values]
            plus[index]["pressure_bar"] += step
            minus[index]["pressure_bar"] -= step
            plus_fit, minus_fit = fit(plus), fit(minus)
            accessor = {"pressure": lambda x: x.intercept_bar,
                        "compressibility": lambda x: x.kappa_bar_inverse,
                        "expansion": lambda x: x.alpha_K_inverse,
                        "pressure_temperature_slope": lambda x: x.coefficients[2]}[property_name]
            derivative = (accessor(plus_fit) - accessor(minus_fit)) / (2 * step)
            variance += derivative * derivative * se * se
        uncertainty[property_name] = math.sqrt(variance)
    minimum_ess = min(state["estimate"]["effective_sample_size"] for state in states)
    maximum_z = max(state["estimate"]["replica_z"] for state in states)
    production = min(state["production_ps"] for state in states)
    multiplier = protocol["precision"]["confidence_multiplier"]
    return {name: {"mean": value, "standard_error": uncertainty[name],
                   "effective_sample_size": minimum_ess, "half_width": multiplier * uncertainty[name],
                   "replica_z": maximum_z, "production_ps": production}
            for name, value in names.items()}


def _tolerance(spec: Mapping[str, object]) -> float:
    if "absolute_tolerance" in spec:
        return float(spec["absolute_tolerance"])
    return abs(float(spec["target"])) * float(spec["relative_tolerance"])


def _aggregate(jobs, results, protocol) -> tuple[dict, dict, list[str]]:
    multiplier = protocol["precision"]["confidence_multiplier"]
    eos_states = _state_groups(jobs, results, "eos", "pressure", multiplier)
    properties = _eos_estimates(eos_states, jobs, results, protocol)
    density_states = _state_groups(jobs, results, "density", "density", multiplier)
    ambient = next(state for state in density_states if state["temperature_K"] == 298.15)
    properties["ambient_density"] = {**ambient["estimate"], "production_ps": ambient["production_ps"]}
    structure_jobs = [job for job in jobs if job["purpose"] == "structure"]
    for observable in structure_jobs[0]["observables"]:
        value = _combine([results[job["id"]]["observables"][observable] for job in structure_jobs], multiplier)
        value["production_ps"] = min(float(results[job["id"]]["production_ps"]) for job in structure_jobs)
        properties[observable] = value
    precision_metrics = {}
    for name, value in properties.items():
        if name in protocol["mandatory_properties"]:
            tolerance = _tolerance(protocol["mandatory_properties"][name])
        else:
            tolerance = protocol["precision"]["scalar_tolerances"].get(name, math.inf)
        precision_metrics[name] = {"ess": value["effective_sample_size"],
                                   "replica_z": value["replica_z"], "half_width": value["half_width"],
                                   "tolerance": tolerance, "standard_error": value["standard_error"],
                                   "production_ps": value["production_ps"],
                                   "kind": "pressure" if name == "pressure" else "scalar"}
    failures = []
    for name, spec in protocol["mandatory_properties"].items():
        value = properties[name]
        if abs(value["mean"] - float(spec["target"])) + value["half_width"] > _tolerance(spec):
            failures.append(name)
    reported = {name: {key: value[key] for key in ("mean", "standard_error", "half_width")}
                for name, value in properties.items()}
    reported["density_curve"] = [{"temperature_K": state["temperature_K"], **state["estimate"]}
                                  for state in density_states]
    reported["eos_states"] = eos_states
    return reported, precision_metrics, failures


def evaluate_tier_b(candidate_id: str, jobs: Sequence[Mapping[str, object]],
                    results: Mapping[str, Mapping[str, object]], *,
                    protocol: Mapping[str, object] | None = None, finalist: bool = False,
                    allow_protocol_mismatch: bool = False) -> dict:
    p = dict(protocol or load_tier_b_protocol())
    job_ids = [str(job["id"]) for job in jobs]
    if len(set(job_ids)) != len(job_ids) or any(job.get("candidate_id") != candidate_id for job in jobs):
        raise ValueError("Tier B job identities do not match the candidate")
    job_protocols = {job.get("protocol") for job in jobs}
    if job_protocols != {p["name"]} and not allow_protocol_mismatch:
        raise ValueError("Tier B job protocol does not match evaluator protocol")
    unknown = set(results) - set(job_ids)
    if unknown:
        raise ValueError(f"Tier B results contain unknown jobs: {sorted(unknown)}")
    by_id = {str(job["id"]): job for job in jobs}
    for identifier, result in results.items():
        production = result.get("production_ps")
        integrated = result.get("integrated_ps")
        job = by_id[identifier]
        if (not _finite(production) or not _finite(integrated)
                or float(production) < float(job["production_ps"])
                or float(production) > float(job["maximum_production_ps"])
                or (float(production) - float(job["production_ps"])) % float(job["extension_ps"]) != 0
                or abs(float(integrated) - (float(job["equilibration_ps"]) + float(production))) > 1e-9):
            raise ValueError(f"Tier B result has inconsistent MD accounting: {identifier}")
    adaptive = assess_tier_b(jobs, results, protocol=p, finalist=finalist)
    used_ps = sum(float(item.get("integrated_ps", 0.0)) for item in results.values())
    evidence = {"schema_version": 1, "kind": "c35-tier-b-evidence", "candidate_id": candidate_id,
                "protocol_sha256": content_hash(p), "adaptive": adaptive, "integrated_ps": used_ps,
                "properties": {}, "precision": {}, "property_failures": []}
    if adaptive["disposition"] == "complete":
        properties, precision, failures = _aggregate(jobs, results, p)
        precise, precision_failures = tier_b_precision(
            precision, pressure_half_width=_pressure_half_width_applies(p))
        evidence.update({"properties": properties, "precision": precision,
                         "property_failures": failures, "precision_failures": precision_failures,
                         "status": "passed" if not failures and precise else ("inconclusive" if not precise else "rejected")})
    elif adaptive["disposition"] in {"rejected", "inconclusive"}:
        evidence.update({"precision_failures": adaptive["failures"],
                         "status": adaptive["disposition"]})
    else:
        evidence.update({"status": "waiting", "precision_failures": adaptive["failures"]})
    return evidence


def run_tier_b(controller: SearchController, evaluation_id: str, candidate_id: str,
               jobs: Sequence[Mapping[str, object]], results: Mapping[str, Mapping[str, object]], *,
               store: Store, protocol: Mapping[str, object] | None = None, finalist: bool = False) -> dict:
    p = dict(protocol or load_tier_b_protocol())
    evidence = evaluate_tier_b(candidate_id, jobs, results, protocol=p, finalist=finalist)
    if evidence["status"] == "waiting":
        raise RuntimeError("Tier B evaluation requires the reported adaptive continuation")
    store.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tier-b-evidence-", dir=store.root) as temporary:
        path = Path(temporary) / "tier-b-evidence.json"
        path.write_bytes(canonical_json(evidence) + b"\n")
        artifact = store.add_artifact(path)
    controller.registry.record_evaluation_artifact(evaluation_id, "tier-b-evidence", artifact)
    safety_failure = evidence["status"] == "rejected" and any(
        reason.endswith(":safety") or "replica-length-mismatch" in reason
        for reason in evidence["adaptive"]["failures"])
    signed = controller.record_tier_b(
        evaluation_id, evidence["status"] == "passed", evidence["precision"],
        used_ps=evidence["integrated_ps"], evaluator=p["name"], safety_failure=safety_failure,
        inconclusive=evidence["status"] == "inconclusive",
        pressure_half_width=_pressure_half_width_applies(p))
    return {"evidence": evidence, "artifact": artifact, "signed_metric": signed}
