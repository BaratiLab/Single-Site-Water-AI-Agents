"""Restartable deterministic sensitivity, DE, and Nelder-Mead machinery for c35."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .optimization import (COEFFICIENT_BOUNDS, FAMILIES, SearchController, canonical_json,
                           OptimizationRegistry, content_hash, select_sensitivity_directions,
                           verify_signed_metric)


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "protocols/c35-optimizer-v1.json"
PROPERTY_KEYS = ("pressure", "compressibility", "expansion", "pressure_temperature_slope",
                 "cohesion", "rdf", "energy", "structural_order")


def load_optimizer_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    if protocol.get("kind") != "c35-numerical-optimizer-protocol" or protocol.get("name") != "c35-optimizer-v1":
        raise ValueError("unsupported c35 numerical optimizer protocol")
    de = protocol["differential_evolution"]
    if len(de["seeds"]) != 3 or de["population_per_dimension"] != 8:
        raise ValueError("c35 requires three differential-evolution searches with population 8d")
    if protocol["execution"]["maximum_concurrent_candidates"] != 4:
        raise ValueError("c35 optimizer concurrency must remain four")
    return protocol


def baseline_coefficients() -> dict[str, float]:
    model = json.loads((ROOT / "frozen-c34.json").read_text())
    return {"K1": float(model["embedding"]["K1"]), "K2": float(model["embedding"]["K2"]),
            "h4": float(model["embedding"]["h4"]), "A4": float(model["undercoordination"]["A4"]),
            "l0": float(model["angular_polynomial"]["l0"]), "n0": float(model["embedding"]["n0"]),
            "rd": float(model["embedding"]["rd"]), "angular_scale": 1.0,
            "radial_core": 0.0, "radial_first_shell": 0.0,
            "radial_shell_balance": 0.0, "radial_tail": 0.0}


def sensitivity_design(configuration_sha256: str, *,
                       protocol: Mapping[str, object] | None = None) -> list[dict]:
    """Return the 24 frozen, symmetric, matched-evidence sensitivity proposals."""
    p = dict(protocol or load_optimizer_protocol())
    if (not isinstance(configuration_sha256, str) or len(configuration_sha256) != 64
            or any(character not in "0123456789abcdef" for character in configuration_sha256)):
        raise ValueError("sensitivity design requires a configuration SHA-256")
    seeds = list(p["sensitivity"]["seeds"])
    seeds_sha256 = content_hash(seeds)
    baseline = baseline_coefficients()
    proposals = []
    for direction in sorted(COEFFICIENT_BOUNDS):
        low, high = COEFFICIENT_BOUNDS[direction]
        delta = p["sensitivity"]["perturbation_fraction_of_bound_width"] * (high - low)
        match_id = content_hash({"direction": direction, "configuration": configuration_sha256,
                                 "seeds": seeds, "delta": delta})
        for sign, label in ((-1, "minus"), (1, "plus")):
            value = baseline[direction] + sign * delta
            candidate = {"parent_id": "c34", "coefficients": {direction: value},
                         "symbolic_form": "c34",
                         "hypothesis": f"symmetric sensitivity {direction} {label}",
                         "bounds": {direction: [low, high]}}
            proposals.append({"direction": direction, "sign": label, "delta": delta,
                              "match_id": match_id, "configuration_sha256": configuration_sha256,
                              "seeds": seeds, "seeds_sha256": seeds_sha256, "candidate": candidate})
    return proposals


def freeze_sensitivity(measurements: Mapping[str, Mapping[str, object]], *,
                       protocol: Mapping[str, object] | None = None) -> dict:
    """Build the standardized symmetric-difference Jacobian and freeze <=8 directions."""
    p = dict(protocol or load_optimizer_protocol())
    if set(measurements) != set(COEFFICIENT_BOUNDS):
        missing = sorted(set(COEFFICIENT_BOUNDS) - set(measurements))
        extra = sorted(set(measurements) - set(COEFFICIENT_BOUNDS))
        raise ValueError(f"sensitivity measurements must cover the declared pool; missing={missing}, extra={extra}")
    columns, evidence = {}, {}
    expected_fraction = float(p["sensitivity"]["perturbation_fraction_of_bound_width"])
    for direction in sorted(measurements):
        item = measurements[direction]
        minus, plus = item.get("minus"), item.get("plus")
        if not isinstance(minus, Mapping) or not isinstance(plus, Mapping):
            raise ValueError(f"{direction} requires symmetric minus and plus measurements")
        if (minus.get("match_id") != plus.get("match_id") or not minus.get("match_id")
                or minus.get("seeds_sha256") != plus.get("seeds_sha256") or not minus.get("seeds_sha256")):
            raise ValueError(f"{direction} sensitivity pair is not configuration/seed matched")
        low, high = COEFFICIENT_BOUNDS[direction]
        center = baseline_coefficients()[direction]
        delta = float(item.get("delta", math.nan))
        expected = expected_fraction * (high - low)
        if not math.isfinite(delta) or delta <= 0 or not math.isclose(delta, expected, rel_tol=0, abs_tol=1e-14):
            raise ValueError(f"{direction} uses the wrong symmetric perturbation")
        if center - delta < low or center + delta > high:
            raise ValueError(f"{direction} baseline cannot support the frozen symmetric perturbation")
        values = []
        for property_name in PROPERTY_KEYS:
            left = minus.get("metrics", {}).get(property_name)
            right = plus.get("metrics", {}).get(property_name)
            scale = p["sensitivity"]["property_scales"][property_name]
            if not all(isinstance(value, (int, float)) and math.isfinite(float(value)) for value in (left, right)):
                raise ValueError(f"{direction} has a missing/nonfinite {property_name} sensitivity metric")
            derivative = (float(right) - float(left)) / (2 * delta)
            values.append(derivative * ((high - low) / 2) / float(scale))
        columns[direction] = values
        evidence[direction] = {"match_id": minus["match_id"], "seeds_sha256": minus["seeds_sha256"],
                               "delta": delta}
    active = select_sensitivity_directions(
        columns, maximum=p["sensitivity"]["maximum_active_directions"],
        negligible_norm=p["sensitivity"]["negligible_standardized_norm"])
    record = {"schema_version": 1, "kind": "c35-sensitivity-freeze",
              "protocol_sha256": content_hash(p), "properties": list(PROPERTY_KEYS),
              "jacobian": columns, "evidence": evidence, "active_directions": active,
              "active_bounds": {name: list(COEFFICIENT_BOUNDS[name]) for name in active},
              "baseline": {name: baseline_coefficients()[name] for name in active}}
    record["freeze_sha256"] = content_hash(record)
    return record


def _reflect(value: float, low: float, high: float) -> float:
    if low == high:
        return low
    while value < low or value > high:
        value = low + (low - value) if value < low else high - (value - high)
    return min(high, max(low, value))


def _vector_key(vector: Sequence[float]) -> str:
    return hashlib.sha256(canonical_json([float(value) for value in vector])).hexdigest()


def _token(context: Mapping[str, object], vector: Sequence[float]) -> str:
    return content_hash({**dict(context), "vector": [float(value) for value in vector]})


def _entry(vector: Sequence[float], context: Mapping[str, object]) -> dict:
    return {"token": _token(context, vector), "vector": [float(value) for value in vector],
            "status": "planned", "fitness": None, "objectives": None, "candidate_id": None,
            "context": dict(context)}


def _latin_hypercube(dimensions: int, count: int, bounds: Sequence[Sequence[float]],
                     baseline: Sequence[float], seed: int, search_index: int) -> list[dict]:
    rng = random.Random(seed)
    permutations = []
    for _ in range(dimensions):
        order = list(range(count))
        rng.shuffle(order)
        permutations.append(order)
    vectors = [list(baseline)]
    for slot in range(1, count):
        vector = []
        for dimension, (low, high) in enumerate(bounds):
            fraction = (permutations[dimension][slot] + rng.random()) / count
            vector.append(low + fraction * (high - low))
        vectors.append(vector)
    return [_entry(vector, {"phase": "de-initial", "search": search_index,
                            "generation": 0, "slot": slot})
            for slot, vector in enumerate(vectors)]


def _de_trials(population: Sequence[Mapping[str, object]], bounds: Sequence[Sequence[float]], *,
               seed: int, search_index: int, generation: int, mutation: float,
               crossover: float) -> list[dict]:
    rng = random.Random(content_hash({"seed": seed, "generation": generation}))
    count, dimensions = len(population), len(bounds)
    result = []
    for slot, target in enumerate(population):
        choices = [index for index in range(count) if index != slot]
        first, second, third = rng.sample(choices, 3)
        donor = [population[first]["vector"][axis]
                 + mutation * (population[second]["vector"][axis] - population[third]["vector"][axis])
                 for axis in range(dimensions)]
        forced = rng.randrange(dimensions)
        trial = []
        for axis, (low, high) in enumerate(bounds):
            value = donor[axis] if axis == forced or rng.random() < crossover else target["vector"][axis]
            trial.append(_reflect(value, low, high))
        result.append(_entry(trial, {"phase": "de-trial", "search": search_index,
                                     "generation": generation, "slot": slot}))
    return result


def _all_entries(state: Mapping[str, object]):
    for search in state["searches"]:
        yield from search["population"]
        yield from search.get("trials") or []
    nm = state.get("nelder_mead")
    if nm:
        yield from nm.get("simplex", [])
        yield from nm.get("pending", [])


def _proposal_entries(state: Mapping[str, object]):
    """Interleave independent DE searches so one seed cannot monopolize four workers."""
    if state["phase"] == "de":
        frontiers = [search.get("trials") or search["population"] for search in state["searches"]]
        for slot in range(max(map(len, frontiers))):
            for frontier in frontiers:
                if slot < len(frontier):
                    yield frontier[slot]
        return
    nm = state.get("nelder_mead")
    if nm:
        yield from nm.get("simplex", [])
        yield from nm.get("pending", [])


def _hydrate(entry: dict, cache: Mapping[str, object]) -> None:
    cached = cache.get(_vector_key(entry["vector"]))
    if cached and entry["status"] == "planned":
        entry.update(copy.deepcopy(cached))
        entry["status"] = "complete"


def _centroid(entries: Sequence[Mapping[str, object]]) -> list[float]:
    return [sum(item["vector"][axis] for item in entries) / len(entries)
            for axis in range(len(entries[0]["vector"]))]


def _point(center, other, factor, bounds):
    return [_reflect(center[axis] + factor * (center[axis] - other[axis]), *bounds[axis])
            for axis in range(len(center))]


def create_optimizer_state(freeze: Mapping[str, object], *,
                           protocol: Mapping[str, object] | None = None) -> dict:
    p = dict(protocol or load_optimizer_protocol())
    if freeze.get("freeze_sha256") != content_hash({k: v for k, v in freeze.items() if k != "freeze_sha256"}):
        raise ValueError("sensitivity freeze hash does not match its content")
    active = list(freeze["active_directions"])
    if not active or len(active) > 8:
        raise ValueError("optimizer requires one to eight frozen active directions")
    bounds = [freeze["active_bounds"][name] for name in active]
    baseline = [freeze["baseline"][name] for name in active]
    count = p["differential_evolution"]["population_per_dimension"] * len(active)
    searches = []
    for index, seed in enumerate(p["differential_evolution"]["seeds"]):
        searches.append({"index": index, "seed": seed, "generation": 0, "complete": False,
                         "population": _latin_hypercube(len(active), count, bounds, baseline, seed, index),
                         "trials": None})
    state = {"schema_version": 1, "kind": "c35-numerical-optimizer-state", "phase": "de",
             "protocol_sha256": content_hash(p), "freeze_sha256": freeze["freeze_sha256"],
             "active_directions": active, "bounds": bounds, "searches": searches,
             "nelder_mead": None, "cache": {}, "completed_evaluations": 0,
             "pareto_archive": [], "generation_history": [], "promoted_generations": [],
             "hard_gate_penalty": float(p["execution"]["hard_gate_penalty"])}
    return state


def _advance_de(state: dict, protocol: Mapping[str, object], *,
                maximum_generation: int | None = None) -> None:
    de = protocol["differential_evolution"]
    for search in state["searches"]:
        for entry in search["population"]:
            _hydrate(entry, state["cache"])
        for entry in search.get("trials") or []:
            _hydrate(entry, state["cache"])
        if search["complete"]:
            continue
        if search["trials"] is None:
            if not all(item["status"] == "complete" for item in search["population"]):
                continue
            if maximum_generation is not None and search["generation"] >= maximum_generation:
                continue
            if search["generation"] >= de["maximum_generations"]:
                search["complete"] = True
                continue
            generation = search["generation"] + 1
            search["trials"] = _de_trials(search["population"], state["bounds"], seed=search["seed"],
                                           search_index=search["index"], generation=generation,
                                           mutation=de["mutation_scale"], crossover=de["crossover_probability"])
        if search["trials"] is not None and all(item["status"] == "complete" for item in search["trials"]):
            state["generation_history"].append({"search": search["index"],
                                                "generation": search["generation"] + 1,
                                                "targets": copy.deepcopy(search["population"]),
                                                "trials": copy.deepcopy(search["trials"])})
            population = []
            for target, trial in zip(search["population"], search["trials"]):
                if (trial["fitness"], trial["candidate_id"] or "") < (target["fitness"], target["candidate_id"] or ""):
                    population.append(trial)
                else:
                    population.append(target)
            search["population"] = population
            search["generation"] += 1
            search["trials"] = None
            if search["generation"] >= de["maximum_generations"]:
                search["complete"] = True
    if all(search["complete"] for search in state["searches"]):
        best = min((entry for search in state["searches"] for entry in search["population"]),
                   key=lambda item: (item["fitness"], item["candidate_id"] or ""))
        nm = protocol["nelder_mead"]
        simplex = [copy.deepcopy(best)]
        for axis, (low, high) in enumerate(state["bounds"]):
            vector = list(best["vector"])
            vector[axis] = _reflect(vector[axis] + nm["initial_step_fraction"] * (high - low), low, high)
            simplex.append(_entry(vector, {"phase": "nm-simplex", "iteration": 0, "slot": axis + 1}))
        state["nelder_mead"] = {"iteration": 0, "stage": "simplex", "simplex": simplex,
                                 "pending": [], "reflection_entry": None, "contraction_threshold": None}
        state["phase"] = "nelder-mead"


def _replace_worst(nm: dict, replacement: dict) -> None:
    ordered = sorted(nm["simplex"], key=lambda item: (item["fitness"], item["candidate_id"] or ""))
    nm["simplex"] = ordered[:-1] + [replacement]
    nm["iteration"] += 1
    nm["stage"], nm["pending"], nm["reflection_entry"] = "simplex", [], None


def _advance_nm(state: dict, protocol: Mapping[str, object]) -> None:
    nm, rules, bounds = state["nelder_mead"], protocol["nelder_mead"], state["bounds"]
    for entry in nm["simplex"] + nm["pending"]:
        _hydrate(entry, state["cache"])
    if any(entry["status"] != "complete" for entry in nm["simplex"] + nm["pending"]):
        return
    if nm["stage"] == "simplex":
        ordered = sorted(nm["simplex"], key=lambda item: (item["fitness"], item["candidate_id"] or ""))
        nm["simplex"] = ordered
        spans = [(high - low) for low, high in bounds]
        diameter = max(abs(item["vector"][axis] - ordered[0]["vector"][axis]) / spans[axis]
                       for item in ordered[1:] for axis in range(len(bounds)))
        spread = ordered[-1]["fitness"] - ordered[0]["fitness"]
        if (nm["iteration"] >= rules["maximum_iterations"]
                or (diameter <= rules["coordinate_tolerance_fraction"] and spread <= rules["fitness_tolerance"])):
            state["phase"] = "complete"
            state["result"] = copy.deepcopy(ordered[0])
            return
        center = _centroid(ordered[:-1])
        vector = _point(center, ordered[-1]["vector"], rules["reflection"], bounds)
        nm["pending"] = [_entry(vector, {"phase": "nm-reflection", "iteration": nm["iteration"]})]
        nm["stage"] = "reflection"
        return
    ordered = sorted(nm["simplex"], key=lambda item: (item["fitness"], item["candidate_id"] or ""))
    best, second_worst, worst = ordered[0], ordered[-2], ordered[-1]
    center = _centroid(ordered[:-1])
    if nm["stage"] == "reflection":
        reflected = nm["pending"][0]
        nm["reflection_entry"] = reflected
        if reflected["fitness"] < best["fitness"]:
            vector = [center[axis] + rules["expansion"] * (reflected["vector"][axis] - center[axis])
                      for axis in range(len(bounds))]
            vector = [_reflect(value, *bounds[axis]) for axis, value in enumerate(vector)]
            nm["pending"] = [_entry(vector, {"phase": "nm-expansion", "iteration": nm["iteration"]})]
            nm["stage"] = "expansion"
        elif reflected["fitness"] < second_worst["fitness"]:
            _replace_worst(nm, reflected)
        else:
            outside = reflected["fitness"] < worst["fitness"]
            anchor = reflected["vector"] if outside else worst["vector"]
            vector = [center[axis] + rules["contraction"] * (anchor[axis] - center[axis])
                      for axis in range(len(bounds))]
            vector = [_reflect(value, *bounds[axis]) for axis, value in enumerate(vector)]
            nm["contraction_threshold"] = reflected["fitness"] if outside else worst["fitness"]
            nm["pending"] = [_entry(vector, {"phase": "nm-contraction", "iteration": nm["iteration"],
                                              "outside": outside})]
            nm["stage"] = "contraction"
        return
    if nm["stage"] == "expansion":
        replacement = min((nm["reflection_entry"], nm["pending"][0]),
                          key=lambda item: (item["fitness"], item["candidate_id"] or ""))
        _replace_worst(nm, replacement)
        return
    if nm["stage"] == "contraction":
        contracted = nm["pending"][0]
        if contracted["fitness"] < nm["contraction_threshold"]:
            _replace_worst(nm, contracted)
        else:
            pending = []
            for slot, item in enumerate(ordered[1:], 1):
                vector = [best["vector"][axis] + rules["shrink"] * (item["vector"][axis] - best["vector"][axis])
                          for axis in range(len(bounds))]
                pending.append(_entry(vector, {"phase": "nm-shrink", "iteration": nm["iteration"], "slot": slot}))
            nm["pending"], nm["stage"] = pending, "shrink"
        return
    if nm["stage"] == "shrink":
        nm["simplex"] = [best] + nm["pending"]
        nm["iteration"] += 1
        nm["stage"], nm["pending"], nm["reflection_entry"] = "simplex", [], None


def advance_optimizer(state: dict, *, protocol: Mapping[str, object] | None = None,
                      maximum_de_generation: int | None = None) -> None:
    p = dict(protocol or load_optimizer_protocol())
    while True:
        before = canonical_json(state)
        if state["phase"] == "de":
            _advance_de(state, p, maximum_generation=maximum_de_generation)
        elif state["phase"] == "nelder-mead":
            _advance_nm(state, p)
        if canonical_json(state) == before or state["phase"] == "complete":
            return


def ask_optimizer(state: dict, maximum: int = 4, *,
                  protocol: Mapping[str, object] | None = None,
                  maximum_de_generation: int | None = None) -> list[dict]:
    p = dict(protocol or load_optimizer_protocol())
    if maximum < 1 or maximum > p["execution"]["maximum_concurrent_candidates"]:
        raise ValueError("optimizer ask exceeds frozen concurrency")
    advance_optimizer(state, protocol=p, maximum_de_generation=maximum_de_generation)
    outstanding = sum(entry["status"] == "asked" for entry in _all_entries(state))
    available = max(0, maximum - outstanding)
    proposals = []
    for entry in _proposal_entries(state):
        if available == 0:
            break
        if entry["status"] == "planned":
            entry["status"] = "asked"
            proposals.append({"token": entry["token"], "vector": list(entry["vector"]),
                              "context": dict(entry["context"])})
            available -= 1
    return proposals


def tell_optimizer(state: dict, token: str, fitness: float, objectives: Mapping[str, float],
                   candidate_id: str) -> None:
    matches = [entry for entry in _all_entries(state) if entry["token"] == token]
    if len(matches) != 1 or matches[0]["status"] != "asked":
        raise ValueError("optimizer result token is unknown or already completed")
    if not math.isfinite(float(fitness)) or not candidate_id:
        raise ValueError("optimizer result must have finite fitness and candidate identity")
    entry = matches[0]
    entry.update({"status": "complete", "fitness": float(fitness),
                  "objectives": {key: float(value) for key, value in sorted(objectives.items())},
                  "candidate_id": str(candidate_id)})
    cached = {key: copy.deepcopy(entry[key]) for key in ("fitness", "objectives", "candidate_id")}
    state["cache"][_vector_key(entry["vector"])] = cached
    state["completed_evaluations"] += 1
    if float(fitness) < float(state["hard_gate_penalty"]):
        record = {"candidate_id": str(candidate_id), "vector": list(entry["vector"]),
                  "fitness": float(fitness), "objectives": copy.deepcopy(entry["objectives"]),
                  "uncertainties": {key: 0.0 for key in entry["objectives"]}}
        state["pareto_archive"] = update_pareto_archive(state["pareto_archive"], record)


def update_pareto_archive(archive: Sequence[Mapping[str, object]], candidate: Mapping[str, object]) -> list[dict]:
    """Update a minimization archive, requiring improvements to survive uncertainty overlap."""
    objectives = {key: float(value) for key, value in candidate["objectives"].items()}
    uncertainty = {key: float(candidate.get("uncertainties", {}).get(key, 0.0)) for key in objectives}
    if not objectives or any(not math.isfinite(value) or value < 0 for value in uncertainty.values()):
        raise ValueError("Pareto objectives and uncertainties must be finite and nonnegative")
    normalized = {**dict(candidate), "objectives": objectives, "uncertainties": uncertainty}

    def dominates(left, right):
        if set(left["objectives"]) != set(right["objectives"]):
            raise ValueError("Pareto records require identical objectives")
        no_worse, better = True, False
        for name in sorted(left["objectives"]):
            left_upper = left["objectives"][name] + left["uncertainties"].get(name, 0.0)
            right_lower = right["objectives"][name] - right["uncertainties"].get(name, 0.0)
            no_worse &= left_upper <= right["objectives"][name] + right["uncertainties"].get(name, 0.0)
            better |= left_upper < right_lower
        return no_worse and better

    existing = [dict(item) for item in archive if item.get("candidate_id") != normalized.get("candidate_id")]
    if any(dominates(item, normalized) for item in existing):
        return sorted(existing, key=lambda item: str(item["candidate_id"]))
    result = [item for item in existing if not dominates(normalized, item)] + [normalized]
    return sorted(result, key=lambda item: str(item["candidate_id"]))


def proposal_candidate(state: Mapping[str, object], proposal: Mapping[str, object]) -> dict:
    coefficients = {name: float(value) for name, value in zip(state["active_directions"], proposal["vector"])}
    return {"parent_id": "c34", "coefficients": coefficients, "symbolic_form": "c34",
            "hypothesis": f"deterministic numerical proposal {_vector_key(proposal['vector'])[:16]}",
            "bounds": {name: list(COEFFICIENT_BOUNDS[name]) for name in state["active_directions"]}}


def baseline_candidate() -> dict:
    values = baseline_coefficients()
    return {"parent_id": "c34", "coefficients": values, "symbolic_form": "c34",
            "hypothesis": "exact c34 optimizer drift sentinel",
            "bounds": {name: list(COEFFICIENT_BOUNDS[name]) for name in sorted(values)}}


def tier_a_objectives(metrics: Mapping[str, object]) -> dict[str, float]:
    limits = {"central_pressure_abs_error_bar": 75.0, "pressure_screen_relative_to_c34": 1.25,
              "cohesion_relative_error": .05, "rdf_rmse": .16,
              "nve_range_kj_mol_bead": .002}
    result = {}
    for name, limit in limits.items():
        value = metrics.get(name)
        if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            result[name] = math.inf
        else:
            result[name] = float(value) / limit
    distance = metrics.get("minimum_pair_distance_A")
    result["minimum_pair_distance_A"] = (1.5 / float(distance)
                                               if isinstance(distance, (int, float)) and float(distance) > 0 else math.inf)
    return result


def candidate_fitness(tier: str, status: str, metrics: Mapping[str, object] | None, *,
                      protocol: Mapping[str, object] | None = None) -> tuple[float, dict[str, float]]:
    p = dict(protocol or load_optimizer_protocol())
    if tier == "0" and status != "passed":
        return float(p["execution"]["tier0_penalty"]), {"tier0_failure": 1.0}
    objectives = tier_a_objectives(metrics or {})
    worst = max(objectives.values(), default=math.inf)
    if not math.isfinite(worst):
        return float(p["execution"]["hard_gate_penalty"] * 10), objectives
    penalty = p["execution"]["hard_gate_penalty"] if status != "passed" else 0.0
    return float(penalty + worst), objectives


def sentinel_drift(reference: Mapping[str, object], observed: Mapping[str, object], *,
                   protocol: Mapping[str, object] | None = None) -> dict:
    p = dict(protocol or load_optimizer_protocol())
    failures, differences = [], {}
    for name, limit in p["sentinel_drift_limits"].items():
        left, right = reference.get(name), observed.get(name)
        if not all(isinstance(value, (int, float)) and math.isfinite(float(value)) for value in (left, right)):
            failures.append(f"{name}:missing-or-nonfinite")
            continue
        difference = abs(float(right) - float(left))
        differences[name] = difference
        if difference > float(limit):
            failures.append(name)
    return {"passed": not failures, "differences": differences, "failures": failures,
            "reference_sha256": content_hash(reference), "observed_sha256": content_hash(observed)}


def run_synthetic_optimizer(freeze: Mapping[str, object], objective: Callable[[Sequence[float]], float], *,
                            protocol: Mapping[str, object] | None = None) -> dict:
    """In-memory acceptance harness; production evaluations use ask/tell through the controller."""
    p = dict(protocol or load_optimizer_protocol())
    state = create_optimizer_state(freeze, protocol=p)
    while state["phase"] != "complete":
        proposals = ask_optimizer(state, p["execution"]["maximum_concurrent_candidates"], protocol=p)
        if not proposals:
            if state["phase"] == "complete":
                break
            raise RuntimeError("optimizer made no progress")
        for proposal in proposals:
            value = float(objective(proposal["vector"]))
            tell_optimizer(state, proposal["token"], value, {"synthetic": value},
                           hashlib.sha256(canonical_json(proposal["vector"])).hexdigest())
    return state


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class OptimizerCampaign:
    """Durable coordinator binding optimizer tokens to controller-owned candidates."""
    def __init__(self, registry: OptimizationRegistry, campaign_id: str):
        self.registry, self.id = registry, campaign_id

    @classmethod
    def create(cls, registry: OptimizationRegistry, freeze: Mapping[str, object], *,
               sentinel_candidate_id: str, sentinel_reference: Mapping[str, object],
               protocol: Mapping[str, object] | None = None) -> "OptimizerCampaign":
        p = dict(protocol or load_optimizer_protocol())
        candidate = registry.candidate(sentinel_candidate_id)
        resolved = baseline_coefficients()
        for name, value in candidate["coefficients"].items():
            if name not in resolved or not math.isclose(float(value), resolved[name], rel_tol=0, abs_tol=1e-14):
                raise ValueError("optimizer sentinel is not the exact c34 coefficient vector")
        required = set(p["sentinel_drift_limits"])
        if not required.issubset(sentinel_reference):
            raise ValueError("optimizer sentinel reference does not match the frozen metric set")
        sentinel_reference = {name: sentinel_reference[name] for name in sorted(required)}
        state = create_optimizer_state(freeze, protocol=p)
        identifier = content_hash({"freeze": freeze["freeze_sha256"], "protocol": content_hash(p),
                                   "sentinel": sentinel_candidate_id,
                                   "sentinel_reference": dict(sentinel_reference)})
        now = _now()
        with registry.connect() as db:
            existing = db.execute("SELECT state_json FROM optimizer_campaigns WHERE id=?", (identifier,)).fetchone()
            if existing is None:
                db.execute("INSERT INTO optimizer_campaigns VALUES (?,?,?,?,?,?,?,?,?)",
                           (identifier, freeze["freeze_sha256"], content_hash(p), sentinel_candidate_id,
                            canonical_json(sentinel_reference).decode(), canonical_json(state).decode(),
                            "active", now, now))
                db.execute("INSERT INTO optimizer_events(campaign_id,kind,state_sha256,payload_json,created_at) "
                           "VALUES (?,?,?,?,?)", (identifier, "created", content_hash(state),
                                                  canonical_json({"freeze_sha256": freeze["freeze_sha256"]}).decode(), now))
        return cls(registry, identifier)

    def _row(self):
        with self.registry.connect() as db:
            row = db.execute("SELECT * FROM optimizer_campaigns WHERE id=?", (self.id,)).fetchone()
        if row is None:
            raise KeyError(self.id)
        return row

    def state(self) -> dict:
        return json.loads(self._row()["state_json"])

    def _save(self, state: Mapping[str, object], status: str, kind: str,
              payload: Mapping[str, object] | None = None) -> None:
        now, serialized = _now(), canonical_json(state).decode()
        with self.registry.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE optimizer_campaigns SET state_json=?,status=?,updated_at=? WHERE id=?",
                       (serialized, status, now, self.id))
            db.execute("INSERT INTO optimizer_events(campaign_id,kind,state_sha256,payload_json,created_at) "
                       "VALUES (?,?,?,?,?)", (self.id, kind, content_hash(state),
                                              canonical_json(payload or {}).decode(), now))

    def _bindings(self) -> dict[str, str]:
        with self.registry.connect() as db:
            return {row["token"]: row["candidate_id"] for row in db.execute(
                "SELECT token,candidate_id FROM optimizer_bindings WHERE campaign_id=?", (self.id,))}

    @staticmethod
    def _is_baseline_entry(state: Mapping[str, object], entry: Mapping[str, object]) -> bool:
        baseline = baseline_coefficients()
        return len(entry["vector"]) == len(state["active_directions"]) and all(
            math.isclose(float(value), baseline[name], rel_tol=0, abs_tol=1e-14)
            for name, value in zip(state["active_directions"], entry["vector"]))

    def reconcile_baseline_bindings(self) -> dict:
        """Repair older campaigns that materialized the c34 baseline under a new candidate ID."""
        row, state = self._row(), self.state()
        entries = {entry["token"]: entry for entry in _all_entries(state)}
        bindings = self._bindings()
        baseline_tokens = {token for token, entry in entries.items()
                           if self._is_baseline_entry(state, entry)}
        mismatches = {token: candidate_id for token, candidate_id in bindings.items()
                      if token in baseline_tokens and candidate_id != row["sentinel_candidate_id"]}
        if not mismatches:
            return {"campaign_id": self.id, "repaired_bindings": 0,
                    "cancelled_evaluations": [], "duplicate_candidates": []}
        duplicate_candidates = sorted(set(mismatches.values()))
        for candidate_id in duplicate_candidates:
            other_tokens = [token for token, bound_id in bindings.items()
                            if bound_id == candidate_id and token not in baseline_tokens]
            if other_tokens:
                raise RuntimeError("baseline duplicate is also bound to a non-baseline optimizer entry")
        cancelled = []
        with self.registry.connect() as db:
            queued = [item[0] for candidate_id in duplicate_candidates for item in db.execute(
                "SELECT id FROM evaluations WHERE candidate_id=? AND status='queued' ORDER BY tier",
                (candidate_id,))]
        for evaluation_id in queued:
            self.registry.cancel_queued_evaluation(
                evaluation_id, reason=f"physical baseline reused as sentinel {row['sentinel_candidate_id']}",
                evaluator="c35-optimizer-baseline-reconciliation")
            cancelled.append(evaluation_id)
        with self.registry.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for token in sorted(mismatches):
                db.execute("UPDATE optimizer_bindings SET candidate_id=? WHERE campaign_id=? AND token=?",
                           (row["sentinel_candidate_id"], self.id, token))
        payload = {"repaired_bindings": len(mismatches), "cancelled_evaluations": cancelled,
                   "duplicate_candidates": duplicate_candidates,
                   "sentinel_candidate_id": row["sentinel_candidate_id"]}
        self._save(state, row["status"], "baseline-bindings-reconciled", payload)
        return {"campaign_id": self.id, **payload}

    def _terminal_candidate_result(self, candidate_id: str) -> tuple[str, str, dict] | None:
        with self.registry.connect() as db:
            tier_a = db.execute(
                "SELECT status,record_json FROM evaluations WHERE candidate_id=? AND tier='A' "
                "AND status IN ('passed','rejected','inconclusive','failed') ORDER BY created_at LIMIT 1",
                (candidate_id,)).fetchone()
            if tier_a is not None:
                record = json.loads(tier_a["record_json"])
                if not verify_signed_metric(record):
                    raise RuntimeError("optimizer refuses an invalid signed Tier A record")
                return "A", tier_a["status"], record.get("metrics", {}).get("values", {})
            tier0 = db.execute(
                "SELECT status,record_json FROM evaluations WHERE candidate_id=? AND tier='0' "
                "AND status IN ('rejected','failed','inconclusive') ORDER BY created_at LIMIT 1",
                (candidate_id,)).fetchone()
            if tier0 is not None:
                record = json.loads(tier0["record_json"])
                if not verify_signed_metric(record):
                    raise RuntimeError("optimizer refuses an invalid signed Tier 0 record")
                return "0", tier0["status"], {}
        return None

    def _sync(self, state: dict) -> list[str]:
        bindings, completed = self._bindings(), []
        entries = {entry["token"]: entry for entry in _all_entries(state)}
        by_candidate: dict[str, list[str]] = {}
        for token, candidate_id in bindings.items():
            if token in entries and entries[token]["status"] == "asked":
                by_candidate.setdefault(candidate_id, []).append(token)
        for candidate_id, tokens in sorted(by_candidate.items()):
            terminal = self._terminal_candidate_result(candidate_id)
            if terminal is None:
                continue
            tier, status, metrics = terminal
            fitness, objectives = candidate_fitness(tier, status, metrics)
            for token in tokens:
                tell_optimizer(state, token, fitness, objectives, candidate_id)
                completed.append(token)
        return completed

    def _sentinel_gate(self, state: dict, controller: SearchController) -> dict | None:
        planned_generations = sorted({int(entry["context"].get("generation", 0))
                                      for entry in _all_entries(state) if entry["status"] == "planned"
                                      and entry["context"].get("phase") == "de-trial"})
        interval = load_optimizer_protocol()["execution"]["sentinel_interval_generations"]
        due = next((generation for generation in planned_generations
                    if generation > 0 and generation % interval == 0), None)
        if due is None:
            return None
        row = self._row()
        with self.registry.connect() as db:
            sentinel = db.execute(
                "SELECT * FROM optimizer_sentinels WHERE campaign_id=? AND generation=?", (self.id, due)).fetchone()
        if sentinel is None:
            reservation = controller.schedule_tier_a_sentinel(row["sentinel_candidate_id"], due)
            with self.registry.connect() as db:
                db.execute("INSERT INTO optimizer_sentinels VALUES (?,?,?,?,?,?)",
                           (self.id, due, reservation.id, "queued", None, _now()))
            return {"generation": due, "status": "queued", "evaluation_id": reservation.id}
        if sentinel["status"] in {"passed", "audit-required"}:
            return None if sentinel["status"] == "passed" else dict(sentinel)
        with self.registry.connect() as db:
            evaluation = db.execute("SELECT status,record_json FROM evaluations WHERE id=?",
                                    (sentinel["evaluation_id"],)).fetchone()
        if evaluation["status"] not in {"passed", "rejected", "inconclusive", "failed"}:
            return {"generation": due, "status": "queued", "evaluation_id": sentinel["evaluation_id"]}
        record = json.loads(evaluation["record_json"])
        if not verify_signed_metric(record):
            raise RuntimeError("optimizer refuses an invalid sentinel metric record")
        observed = record.get("metrics", {}).get("values", {})
        reference = json.loads(row["sentinel_reference_json"])
        drift = sentinel_drift(reference, observed)
        status = "passed" if evaluation["status"] == "passed" and drift["passed"] else "audit-required"
        with self.registry.connect() as db:
            db.execute("UPDATE optimizer_sentinels SET status=?,record_json=? WHERE campaign_id=? AND generation=?",
                       (status, canonical_json(drift).decode(), self.id, due))
        return None if status == "passed" else {"generation": due, "status": status, "drift": drift}

    def _promote_ready_generations(self, state: dict, controller: SearchController) -> list[dict]:
        promoted = []
        history_by_generation = {}
        for item in state["generation_history"]:
            history_by_generation.setdefault(int(item["generation"]), []).append(item)
        for generation in sorted(history_by_generation):
            if generation in state["promoted_generations"] or len(history_by_generation[generation]) < 3:
                continue
            rankings = []
            archive_ids = {item["candidate_id"] for item in state["pareto_archive"]}
            for history in sorted(history_by_generation[generation], key=lambda item: item["search"]):
                for target, trial in zip(history["targets"], history["trials"]):
                    if trial["fitness"] >= state["hard_gate_penalty"]:
                        continue
                    normalized_distance = math.sqrt(sum(
                        ((value - baseline_coefficients()[name]) / (high - low)) ** 2
                        for name, value, (low, high) in zip(state["active_directions"],
                                                            trial["vector"], state["bounds"])))
                    rankings.append({"id": trial["candidate_id"],
                                     "nondominated": trial["candidate_id"] in archive_ids,
                                     "expected_reduction": max(0.0, target["fitness"] - trial["fitness"]),
                                     "acquisition_score": -trial["fitness"],
                                     "diversity_distance": normalized_distance})
            reservations = controller.promote_generation(generation, rankings)
            state["promoted_generations"].append(generation)
            promoted.extend({"generation": generation, "candidate_id": item.candidate_id,
                             "evaluation_id": item.id, "reused": item.reused}
                            for item in reservations)
        state["promoted_generations"].sort()
        return promoted

    def step(self, controller: SearchController, *, stop_after_initial_population: bool = False,
             stop_after_de_generation: int | None = None) -> dict:
        if stop_after_de_generation is not None and stop_after_de_generation < 1:
            raise ValueError("DE generation checkpoint must be positive")
        self.reconcile_baseline_bindings()
        row, state = self._row(), self.state()
        if row["status"] != "active":
            return {"campaign_id": self.id, "status": row["status"], "phase": state["phase"], "submitted": []}
        before = content_hash(state)
        completed = self._sync(state)
        if stop_after_initial_population:
            for search in state["searches"]:
                for entry in search["population"]:
                    _hydrate(entry, state["cache"])
            initial_complete = all(
                search["generation"] == 0 and search["trials"] is None
                and all(entry["status"] == "complete" for entry in search["population"])
                for search in state["searches"])
            if initial_complete:
                if content_hash(state) != before:
                    self._save(state, "active", "initial-population-complete",
                               {"completed_tokens": completed})
                return {"campaign_id": self.id, "status": "initial-population-complete",
                        "phase": state["phase"], "submitted": [],
                        "completed_tokens": completed, "promotions": [], "outstanding": 0}
        advance_optimizer(state, maximum_de_generation=stop_after_de_generation)
        promotions = self._promote_ready_generations(state, controller)
        sentinel = self._sentinel_gate(state, controller)
        if sentinel and sentinel["status"] == "audit-required":
            self._save(state, "audit-required", "sentinel-drift", sentinel)
            return {"campaign_id": self.id, "status": "audit-required", "phase": state["phase"],
                    "submitted": [], "sentinel": sentinel}
        if sentinel:
            if content_hash(state) != before:
                self._save(state, "active", "results-synchronized",
                           {"tokens": completed, "promotions": promotions})
            return {"campaign_id": self.id, "status": "waiting-sentinel", "phase": state["phase"],
                    "submitted": [], "sentinel": sentinel}
        generation_checkpoint = (stop_after_de_generation is not None
                                 and all(search["generation"] >= stop_after_de_generation
                                         and search["trials"] is None
                                         for search in state["searches"]))
        if generation_checkpoint:
            if content_hash(state) != before:
                self._save(state, "active", "de-generation-complete",
                           {"generation": stop_after_de_generation,
                            "completed_tokens": completed, "promotions": promotions})
            return {"campaign_id": self.id,
                    "status": f"de-generation-{stop_after_de_generation}-complete",
                    "phase": state["phase"], "submitted": [],
                    "completed_tokens": completed, "promotions": promotions, "outstanding": 0}
        proposals = ask_optimizer(
            state, load_optimizer_protocol()["execution"]["maximum_concurrent_candidates"],
            maximum_de_generation=stop_after_de_generation)
        submitted = []
        for proposal in proposals:
            generation = int(proposal["context"].get("generation", 0))
            if self._is_baseline_entry(state, proposal):
                candidate_id, reused = row["sentinel_candidate_id"], True
            else:
                candidate = proposal_candidate(state, proposal)
                candidate_id, reused = controller.submit_candidate(candidate, generation=generation)
            with self.registry.connect() as db:
                db.execute("INSERT OR IGNORE INTO optimizer_bindings VALUES (?,?,?,?)",
                           (self.id, proposal["token"], candidate_id, _now()))
            submitted.append({"token": proposal["token"], "candidate_id": candidate_id, "reused": reused,
                              "context": proposal["context"]})
        status = "complete" if state["phase"] == "complete" else "active"
        changed = content_hash(state) != before or submitted
        if changed:
            self._save(state, status, "optimizer-step",
                       {"completed": completed, "submitted": submitted, "promotions": promotions})
        outstanding = sum(entry["status"] == "asked" for entry in _all_entries(state))
        return {"campaign_id": self.id, "status": status, "phase": state["phase"],
                "submitted": submitted, "completed_tokens": completed, "promotions": promotions,
                "outstanding": outstanding}
