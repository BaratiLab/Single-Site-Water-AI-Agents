"""Fresh-seed, EOS-only confirmation of the four frozen c35 model choices."""
from __future__ import annotations

import copy
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .eos import fit
from .mlbop_extension import _analysis_result
from .optimization import content_hash
from .profile import load_execution_profile
from .runtime import physical_cores
from .source_identity import track1_confirmation_implementation_manifest
from .store import Store
from .tier_b import (_eos_estimates, _state_groups, assess_tier_b)
from .tier_b_analysis import analyze_tier_b_job
from .tier_b_execution import (TRACK1_CONFIRMATION_EXECUTION_PROTOCOL,
                               register_tier_b_extension_plan, run_tier_b_job,
                               tier_b_extension_plan)


ROOT = Path(__file__).resolve().parents[1]
SCIENTIFIC_PATH = ROOT / "protocols/c35-track1-confirmation-v1.json"
EXECUTION_PATH = ROOT / "protocols/c35-track1-confirmation-execution-v1.json"
SEEDS_PATH = ROOT / "protocols/c35-track1-confirmation-seeds-v1.json"
AUTHORIZATION_PATH = ROOT / "protocols/c35-track1-confirmation-active-v1.json"
MLBOP_PROFILE_PATH = ROOT / "protocols/execution-mlbop-v2.json"
LEGACY_STORE_PATH = ROOT / ".waterpot/c35/artifacts"
CAMPAIGN_ID = "c35-track1-confirmation-v1"
NAMESPACE = "track1-confirmation"


def _load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text())


def load_confirmation_protocol(path: Path = SCIENTIFIC_PATH) -> dict:
    protocol = _load_json(path)
    precision = protocol.get("precision", {})
    allocation = protocol.get("adaptive_allocation", {})
    boundary = protocol.get("resource_boundary", {})
    seeds = _load_json(SEEDS_PATH)
    if (protocol.get("kind") != "c35-track1-eos-confirmation-protocol"
            or protocol.get("name") != CAMPAIGN_ID
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("counts_toward_coefficient_tier_b") is not False
            or protocol.get("counts_toward_symbolic_unlock") is not False
            or protocol.get("may_modify_signed_evaluations") is not False
            or protocol.get("initial_production_ps") != 600.0
            or protocol.get("extension_ps") != 200.0
            or protocol.get("maximum_production_ps") != 2000.0
            or protocol.get("replicas") != 3
            or protocol.get("additional_replica_batches_authorized") is not False
            or len(protocol.get("models", [])) != 4
            or precision.get("pressure_precision_policy") != "standard-error-only"
            or precision.get("pressure_standard_error_bar") != 15.0
            or precision.get("aggregate_expansion_half_width_K_inverse") != 0.00001929655725
            or allocation.get("groups_per_model_per_aggregate_round") != 1
            or boundary.get("initial_jobs") != 108
            or boundary.get("maximum_integrated_ps") != 226800.0
            or protocol.get("seed_manifest", {}).get("canonical_sha256") != content_hash(seeds)):
        raise ValueError("invalid Track 1 scientific protocol")
    return protocol


def load_confirmation_execution(path: Path = EXECUTION_PATH) -> dict:
    protocol = _load_json(path)
    scientific = load_confirmation_protocol()
    if (protocol.get("kind") != "c35-track1-confirmation-execution-protocol"
            or protocol.get("name") != TRACK1_CONFIRMATION_EXECUTION_PROTOCOL
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("scientific_protocol", {}).get("canonical_sha256")
            != content_hash(scientific)
            or protocol.get("maximum_concurrent_jobs") != 8
            or protocol.get("coordinate_source_sha256")
            != "b81053ebf22244febe05d9a57cc8b358eff4cc362d8a1668d3bc99e274d51cc5"):
        raise ValueError("invalid Track 1 execution protocol")
    return protocol


def load_confirmation_authorization() -> dict:
    authorization = _load_json(AUTHORIZATION_PATH)
    scientific = load_confirmation_protocol()
    execution = load_confirmation_execution()
    seeds = _load_json(SEEDS_PATH)
    granted = authorization.get("authorization", {})
    constraints = authorization.get("constraints", {})
    hashes = authorization.get("protocols", {})
    if (authorization.get("kind") != "c35-track1-confirmation-authorization"
            or granted.get("explicit_user_permission") is not True
            or granted.get("automatic_initial_launch") is not True
            or granted.get("automatic_extensions") is not True
            or granted.get("maximum_production_ps") != 2000.0
            or granted.get("additional_replica_batches") is not False
            or hashes.get("scientific_canonical_sha256") != content_hash(scientific)
            or hashes.get("execution_canonical_sha256") != content_hash(execution)
            or hashes.get("seed_manifest_canonical_sha256") != content_hash(seeds)
            or constraints.get("registry_namespace") != NAMESPACE
            or constraints.get("eos_only") is not True
            or constraints.get("signed_candidate_evaluations_immutable") is not True
            or constraints.get("coefficient_campaign_accounting_forbidden") is not True
            or constraints.get("symbolic_unlock_accounting_forbidden") is not True
            or constraints.get("stop_at_pass_or_ceiling") is not True):
        raise ValueError("invalid Track 1 authorization")
    return authorization


def _legacy_candidate_profile(model: Mapping[str, object], root: Path) -> dict:
    store = Store(Path(root) / ".waterpot/c35/artifacts")
    matches = []
    for run in store.list_runs():
        if (run.get("evaluation_id") == model["source_evaluation_id"]
                and run.get("candidate_id") == model["candidate_id"]
                and run.get("execution_profile_sha256") == model["execution_profile_sha256"]):
            matches.append(run["execution_profile"])
    if not matches:
        raise RuntimeError(f"missing source execution profile for {model['label']}")
    canonical = {content_hash(profile): profile for profile in matches}
    if len(canonical) != 1:
        raise RuntimeError(f"ambiguous source execution profile for {model['label']}")
    profile = copy.deepcopy(next(iter(canonical.values())))
    if profile.get("sha256") != model["execution_profile_sha256"]:
        raise RuntimeError(f"source execution profile hash changed for {model['label']}")
    return profile


def confirmation_profiles(protocol: Mapping[str, object] | None = None, *,
                          root: Path = ROOT) -> dict[str, dict]:
    protocol = dict(protocol or load_confirmation_protocol())
    profiles = {}
    for model in protocol["models"]:
        if model["label"] == "mlbop":
            profile = load_execution_profile(Path(root) / model["execution_profile_path"])
        else:
            profile = _legacy_candidate_profile(model, Path(root))
        profiles[str(model["label"])] = profile
    return profiles


def confirmation_logical_jobs(protocol: Mapping[str, object] | None = None) -> list[dict]:
    protocol = dict(protocol or load_confirmation_protocol())
    seeds = _load_json(SEEDS_PATH)
    jobs = []
    for model in protocol["models"]:
        for assignment in seeds["assignments"]:
            temperature = float(assignment["temperature_K"])
            density = float(assignment["density_g_cm3"])
            group_id = f"eos-T{temperature:.2f}-rho{density:.5f}"
            for replica, seed in enumerate(assignment["seeds"]):
                identity = {"campaign": CAMPAIGN_ID, "model_label": model["label"],
                            "group_id": group_id, "replica": replica,
                            "scientific_protocol_sha256": content_hash(protocol)}
                jobs.append({
                    "id": content_hash(identity), "candidate_id": model["candidate_id"],
                    "model_label": model["label"], "protocol": protocol["name"],
                    "group_id": group_id, "purpose": "eos", "ensemble": "nvt",
                    "sites": int(protocol["sites"]), "temperature_K": temperature,
                    "density_g_cm3": density, "pressure_bar": None, "replica": replica,
                    "covered_by_standard_reservation": False, "seed": int(seed),
                    "equilibration_ps": float(protocol["equilibration_ps"]),
                    "production_ps": float(protocol["initial_production_ps"]),
                    "extension_ps": float(protocol["extension_ps"]),
                    "maximum_production_ps": float(protocol["maximum_production_ps"]),
                    "observables": ["pressure"],
                })
    if (len(jobs) != 108 or len({job["id"] for job in jobs}) != 108
            or any(job["purpose"] != "eos" for job in jobs)):
        raise ValueError("Track 1 logical matrix is not exactly 108 EOS jobs")
    return jobs


def _runtime_job(logical: Mapping[str, object], profile: Mapping[str, object],
                 scientific: Mapping[str, object], execution: Mapping[str, object],
                 implementation: Mapping[str, object]) -> dict:
    identity = {"logical_job_id": logical["id"], "campaign": CAMPAIGN_ID,
                "execution_protocol_sha256": content_hash(execution),
                "execution_profile_sha256": profile["sha256"],
                "implementation_sha256": implementation["sha256"]}
    return {
        "id": content_hash(identity), "logical_job_id": logical["id"],
        "campaign_id": CAMPAIGN_ID, "campaign_namespace": NAMESPACE,
        "evaluation_id": f"{CAMPAIGN_ID}-{logical['model_label']}",
        "candidate_id": logical["candidate_id"], "model_label": logical["model_label"],
        "counts_toward_coefficient_tier_b": False,
        "counts_toward_symbolic_unlock": False,
        "group_id": logical["group_id"], "purpose": "eos",
        "protocol": execution["name"], "scientific_protocol": scientific["name"],
        "scientific_protocol_sha256": content_hash(scientific),
        "execution_protocol_sha256": content_hash(execution),
        "execution_profile": copy.deepcopy(dict(profile)),
        "execution_profile_sha256": profile["sha256"],
        "implementation_sha256": implementation["sha256"],
        "implementation_files": copy.deepcopy(implementation["files"]),
        "model": profile["model"]["name"], "ensemble": "nvt",
        "sites": logical["sites"], "temperature_K": logical["temperature_K"],
        "density_g_cm3": logical["density_g_cm3"], "target_pressure_bar": None,
        "replica": logical["replica"], "seed": logical["seed"],
        "equilibration_ps": logical["equilibration_ps"],
        "production_ps": logical["production_ps"],
        "maximum_production_ps": logical["maximum_production_ps"],
        "extension_ps": logical["extension_ps"], "observables": ["pressure"],
        "initial_configuration": {
            "source": scientific["initial_configuration"], "replication_factors": [1, 1, 1],
            "coordinate_source_sha256": execution["coordinate_source_sha256"]},
        "mass_g_mol": profile["system"]["mass_g_mol"],
        "timestep_fs": execution["timestep_fs"],
        "thermostat_damping_fs": execution["thermostat_damping_fs"],
        "barostat_damping_fs": execution["barostat_damping_fs"],
        "thermo_interval_steps": execution["thermo_interval_steps"],
        "structure_interval_steps": execution["structure_interval_steps"],
        "checkpoint_interval_steps": execution["checkpoint_interval_steps"],
        "maximum_wall_seconds": execution["maximum_wall_seconds"],
        "estimated_artifact_bytes": execution["estimated_artifact_bytes_per_job"],
        "maximum_concurrent_jobs": execution["maximum_concurrent_jobs"],
        "safety_limits": copy.deepcopy(execution["limits"]), "purposes": [],
        "logical_job": copy.deepcopy(dict(logical)), "status": "planned",
    }


def confirmation_plan(*, root: Path = ROOT,
                      profiles: Mapping[str, Mapping[str, object]] | None = None) -> dict:
    scientific = load_confirmation_protocol()
    execution = load_confirmation_execution()
    load_confirmation_authorization()
    resolved_profiles = dict(profiles or confirmation_profiles(scientific, root=root))
    implementation = track1_confirmation_implementation_manifest(root)
    logical = confirmation_logical_jobs(scientific)
    jobs = [_runtime_job(job, resolved_profiles[str(job["model_label"])], scientific,
                         execution, implementation) for job in logical]
    plan = {"schema_version": 1, "kind": "c35-track1-confirmation-execution-plan",
            "campaign_id": CAMPAIGN_ID, "campaign_namespace": NAMESPACE,
            "scientific_protocol_sha256": content_hash(scientific),
            "execution_protocol_sha256": content_hash(execution),
            "authorization_sha256": content_hash(load_confirmation_authorization()),
            "implementation": implementation, "maximum_concurrent_jobs": 8,
            "initial_integrated_ps": 75600.0, "jobs": jobs}
    plan["plan_sha256"] = content_hash(plan)
    return plan


def register_confirmation_plan(store: Store, plan: Mapping[str, object]) -> dict:
    expected = content_hash({key: value for key, value in plan.items() if key != "plan_sha256"})
    if (store.namespace != NAMESPACE
            or plan.get("kind") != "c35-track1-confirmation-execution-plan"
            or plan.get("campaign_namespace") != NAMESPACE
            or plan.get("plan_sha256") != expected
            or len(plan.get("jobs", [])) != 108
            or any(job.get("purpose") != "eos"
                   or job.get("protocol") != TRACK1_CONFIRMATION_EXECUTION_PROTOCOL
                   or job.get("counts_toward_coefficient_tier_b") is not False
                   or job.get("counts_toward_symbolic_unlock") is not False
                   for job in plan["jobs"])):
        raise ValueError("invalid Track 1 execution plan")
    digest, reused = store.import_plan(dict(plan), path="<c35-track1-confirmation>")
    return {"plan_sha256": digest, "reused": reused, "jobs": 108,
            "initial_integrated_ps": 75600.0}


def _variance_contributions(states: Sequence[Mapping[str, object]]) -> dict[str, float]:
    values = [{"temperature_K": state["temperature_K"],
               "density_g_cm3": state["density_g_cm3"],
               "pressure_bar": state["estimate"]["mean"]} for state in states]
    contributions = {}
    for index, state in enumerate(states):
        se = float(state["estimate"]["standard_error"])
        step = max(se * 1e-3, 1e-6)
        plus, minus = [dict(item) for item in values], [dict(item) for item in values]
        plus[index]["pressure_bar"] += step
        minus[index]["pressure_bar"] -= step
        derivative = (fit(plus).alpha_K_inverse - fit(minus).alpha_K_inverse) / (2 * step)
        group = f"eos-T{float(state['temperature_K']):.2f}-rho{float(state['density_g_cm3']):.5f}"
        contributions[group] = derivative * derivative * se * se
    return contributions


def model_assessment(logical_jobs: Sequence[Mapping[str, object]],
                     results: Mapping[str, Mapping[str, object]],
                     protocol: Mapping[str, object] | None = None) -> dict:
    protocol = dict(protocol or load_confirmation_protocol())
    local = assess_tier_b(logical_jobs, results, protocol=protocol)
    states = _state_groups(logical_jobs, results, "eos", "pressure",
                           protocol["precision"]["confidence_multiplier"])
    properties = _eos_estimates(states, logical_jobs, results, protocol)
    half_width = float(properties["expansion"]["half_width"])
    limit = float(protocol["precision"]["aggregate_expansion_half_width_K_inverse"])
    contributions = _variance_contributions(states)
    base = {"replica_assessment": local, "properties": properties,
            "expansion_half_width": half_width, "expansion_half_width_limit": limit,
            "variance_contributions": contributions}
    if local["disposition"] == "rejected":
        return {**base, "disposition": "rejected", "actions": [],
                "reason": "replica-safety-or-consistency-rejection"}
    if local["actions"]:
        return {**base, "disposition": "extend", "actions": local["actions"],
                "reason": "replica-level-gates"}
    if local["disposition"] == "inconclusive":
        return {**base, "disposition": "inconclusive", "actions": [],
                "reason": "replica-level-ceiling"}
    if half_width <= limit:
        return {**base, "disposition": "complete", "actions": [],
                "reason": "all-replica-and-aggregate-gates-pass"}
    grouped = {}
    for job in logical_jobs:
        grouped.setdefault(str(job["group_id"]), []).append(job)
    candidates = []
    for group, jobs in grouped.items():
        production = {float(results[str(job["id"])]["production_ps"]) for job in jobs}
        if len(production) != 1:
            raise ValueError("Track 1 group replicas have mismatched production")
        current = production.pop()
        if current < float(protocol["maximum_production_ps"]):
            candidates.append((contributions[group], group, current, jobs))
    if not candidates:
        return {**base, "disposition": "inconclusive", "actions": [],
                "reason": "aggregate-expansion-ceiling"}
    _, group, current, jobs = max(candidates, key=lambda item: (item[0], item[1]))
    increment = min(float(protocol["extension_ps"]),
                    float(protocol["maximum_production_ps"]) - current)
    actions = [{"job_id": job["id"], "group_id": group, "action": "extend",
                "production_ps": increment, "reserve_ps": increment,
                "from_production_ps": current,
                "target_production_ps": current + increment} for job in jobs]
    return {**base, "disposition": "extend", "actions": actions,
            "reason": "aggregate-expansion-variance", "selected_group": group}


class Track1ConfirmationSupervisor:
    """Run the authorized initial matrix and deterministic aggregate-precision extensions."""

    def __init__(self, store: Store, *, root: Path = ROOT, maximum_workers: int = 8,
                 job_executor: Callable[..., dict] = run_tier_b_job,
                 analyzer: Callable[..., dict] = analyze_tier_b_job,
                 core_provider: Callable[[], list[int]] = physical_cores):
        if store.namespace != NAMESPACE or not 1 <= maximum_workers <= 8:
            raise ValueError("invalid Track 1 supervisor boundary")
        self.store, self.root = store, Path(root)
        self.maximum_workers = int(maximum_workers)
        self.job_executor, self.analyzer = job_executor, analyzer
        self.core_provider = core_provider
        self.scientific = load_confirmation_protocol()
        load_confirmation_authorization()
        self.plan = confirmation_plan(root=self.root)

    def prepare(self) -> dict:
        return register_confirmation_plan(self.store, self.plan)

    def _latest_runs(self) -> list[dict]:
        by_logical = {str(job["logical_job_id"]): job for job in self.plan["jobs"]}
        for run in self.store.list_runs():
            logical = str(run.get("logical_job_id", ""))
            if run.get("campaign_id") != CAMPAIGN_ID or logical not in by_logical:
                continue
            previous = by_logical[logical]
            if (float(run["production_ps"]), int(run.get("extension_round", 0)), run["id"]) > (
                    float(previous["production_ps"]), int(previous.get("extension_round", 0)), previous["id"]):
                by_logical[logical] = run
        return sorted(by_logical.values(), key=lambda run: (str(run["model_label"]),
                                                             str(run["logical_job_id"])))

    def _analyzed(self, run_id: str) -> bool:
        return bool(self.store.artifacts_for_run(run_id, "tier-b-analysis"))

    def _eligible(self, jobs: Sequence[Mapping[str, object]]) -> list[dict]:
        eligible = []
        for job in jobs:
            run = self.store.get_run(str(job["id"]))
            attempts = self.store.attempts_for_run(str(job["id"]))
            resumable = (run["status"] == "failed" and attempts
                         and attempts[-1]["details"].get("resume_allowed") and len(attempts) < 3)
            if run["status"] in {"planned", "interrupted"} or resumable:
                eligible.append(run)
        return eligible

    def _terminal_failures(self, jobs: Sequence[Mapping[str, object]]) -> list[str]:
        failures = []
        for job in jobs:
            run = self.store.get_run(str(job["id"]))
            if run["status"] != "failed":
                continue
            attempts = self.store.attempts_for_run(str(job["id"]))
            if not attempts or not attempts[-1]["details"].get("resume_allowed") or len(attempts) >= 3:
                failures.append(str(job["id"]))
        return failures

    def _run_wave(self, jobs: Sequence[Mapping[str, object]]) -> int:
        eligible = self._eligible(jobs)[:self.maximum_workers]
        if not eligible:
            return 0
        cores = self.core_provider()
        if len(cores) < len(eligible):
            raise RuntimeError("Track 1 supervisor lacks distinct physical cores")
        offset = 4 if len(cores) >= len(eligible) + 4 else 0
        with ThreadPoolExecutor(max_workers=len(eligible), thread_name_prefix="track1") as pool:
            futures = [pool.submit(self.job_executor, self.store, job["id"], self.root,
                                   core=cores[offset + index])
                       for index, job in enumerate(eligible)]
            for future in futures:
                future.result()
        return len(eligible)

    def _analyze(self, jobs: Sequence[Mapping[str, object]]) -> int:
        count = 0
        for job in jobs:
            run = self.store.get_run(str(job["id"]))
            if run["status"] == "complete" and not self._analyzed(str(job["id"])):
                self.analyzer(self.store, str(job["id"]), self.root,
                              scientific_protocol=self.scientific)
                count += 1
        return count

    def _complete_latest(self) -> dict:
        for cycle in range(1, 1000):
            latest = self._latest_runs()
            analyzed = self._analyze(latest)
            failures = self._terminal_failures(latest)
            if failures:
                raise RuntimeError(f"Track 1 jobs failed terminally: {failures}")
            if all(self.store.get_run(str(job["id"]))["status"] == "complete"
                   and self._analyzed(str(job["id"])) for job in latest):
                return {"cycles": cycle, "jobs": len(latest),
                        "attempts": sum(len(self.store.attempts_for_run(str(job["id"])))
                                        for job in latest)}
            executed = self._run_wave(latest)
            if not executed and not analyzed:
                raise RuntimeError("Track 1 supervisor made no progress")
        raise RuntimeError("Track 1 supervisor exceeded its cycle limit")

    def _assessments(self) -> dict[str, dict]:
        latest = self._latest_runs()
        output = {}
        for model in self.scientific["models"]:
            label = str(model["label"])
            runs = [run for run in latest if run["model_label"] == label]
            results = {str(run["logical_job_id"]): _analysis_result(self.store, run)
                       for run in runs}
            output[label] = model_assessment([run["logical_job"] for run in runs],
                                             results, self.scientific)
        return output

    def _register_extensions(self, assessments: Mapping[str, Mapping[str, object]]) -> list[dict]:
        latest = self._latest_runs()
        registrations = []
        for model in self.scientific["models"]:
            label = str(model["label"])
            assessment = assessments[label]
            if assessment["disposition"] != "extend":
                continue
            runs = [run for run in latest if run["model_label"] == label]
            current = {str(run["logical_job_id"]): run for run in runs}
            plan = tier_b_extension_plan(
                f"{CAMPAIGN_ID}-{label}", str(model["candidate_id"]), current,
                assessment["actions"])
            registration = register_tier_b_extension_plan(self.store, plan)
            registrations.append({"model": label, "reason": assessment["reason"],
                                  "plan_sha256": plan["plan_sha256"],
                                  "jobs": len(plan["jobs"]), **registration})
        return registrations

    def run(self) -> dict:
        preparation = self.prepare()
        history = []
        for round_number in range(1, 100):
            completion = self._complete_latest()
            assessments = self._assessments()
            summary = {label: {"disposition": value["disposition"],
                               "reason": value["reason"],
                               "expansion_half_width": value["expansion_half_width"],
                               "expansion_mean": value["properties"]["expansion"]["mean"]}
                       for label, value in assessments.items()}
            if all(value["disposition"] != "extend" for value in assessments.values()):
                return {"status": "complete", "preparation": preparation,
                        "rounds": history, "terminal_assessments": assessments,
                        "terminal_summary": summary,
                        "artifact_usage_bytes": self.store.usage_bytes()}
            registrations = self._register_extensions(assessments)
            if not registrations:
                raise RuntimeError("Track 1 assessment requested extension without jobs")
            history.append({"adaptive_round": round_number, "completion": completion,
                            "assessment": summary, "registrations": registrations})
        raise RuntimeError("Track 1 confirmation exceeded its adaptive round limit")
