"""Adaptive small-amplitude response characterization using the locked c35 parent."""
from __future__ import annotations

import copy
import json
import math
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .bounded_symbolic import _read_parent
from .candidate_execution import candidate_execution_profile
from .candidate_model import materialize_candidate
from .optimization import canonical_candidate, canonical_json, content_hash
from .runtime import physical_cores
from .source_identity import tier_b_implementation_manifest
from .store import Store
from .symbolic_bound_audit import PARAMETER, SYMBOLIC_FORM
from .tier_b import _eos_estimates, _state_groups
from .tier_b_analysis import analyze_tier_b_job
from .tier_b_execution import (_runtime_job, load_tier_b_execution_protocol,
                               register_tier_b_extension_plan, run_tier_b_job,
                               tier_b_extension_plan)
from .tier0 import evaluate_tier0
from .track1_confirmation import (NAMESPACE as PARENT_NAMESPACE,
                                  Track1ConfirmationSupervisor)
from .mlbop_extension import _analysis_result


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "protocols/c35-symbolic-response-v1.json"
NAMESPACE = "symbolic-response-v1"
CAMPAIGN_ID = "c35-symbolic-response-v1"
AMPLITUDES = (-1.0, 1.0)


def load_response_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text())
    states = protocol.get("states", [])
    if (protocol.get("kind") != "c35-symbolic-response-protocol"
            or protocol.get("name") != CAMPAIGN_ID
            or protocol.get("status") != "active"
            or protocol.get("campaign_namespace") != NAMESPACE
            or protocol.get("purpose") != "response-characterization-not-model-selection"
            or tuple(protocol.get("amplitudes_kJ_mol_per_coordination", ())) != AMPLITUDES
            or protocol.get("initial_production_ps") != 200.0
            or protocol.get("extension_ps") != 200.0
            or protocol.get("decision_checkpoint_ps") != 2000.0
            or protocol.get("normal_maximum_production_ps") != 4000.0
            or protocol.get("exceptional_maximum_production_ps") != 6000.0
            or protocol.get("replicas") != 3
            or len(states) != 5
            or any(len(state.get("seeds", [])) != 3 for state in states)
            or protocol.get("parent", {}).get("new_parent_md_authorized") is not False
            or protocol.get("handoff", {}).get("plus_minus_2_automatic_launch") is not False):
        raise ValueError("invalid symbolic response protocol")
    pairs = {(float(state["temperature_K"]), float(state["density_g_cm3"])) for state in states}
    expected = {(288.15, .99705), (298.15, .98), (298.15, .99705),
                (298.15, 1.015), (308.15, .99705)}
    if pairs != expected or len({seed for state in states for seed in state["seeds"]}) != 15:
        raise ValueError("symbolic response states or seeds changed")
    return protocol


def response_candidate(parent: Mapping[str, object], amplitude: float) -> dict:
    if float(amplitude) not in AMPLITUDES:
        raise ValueError("response v1 permits only amplitudes -1 and +1")
    return canonical_candidate({
        "parent_id": parent["id"],
        "coefficients": {**parent["coefficients"], PARAMETER: float(amplitude)},
        "symbolic_form": SYMBOLIC_FORM,
        "hypothesis": "small-amplitude coordination-angular response characterization",
        "bounds": {**parent["bounds"], PARAMETER: [-2.0, 2.0]},
    }, phase="symbolic")


def _materialize_response(root: Path, store: Store, parent: Mapping[str, object],
                          parent_profile: Mapping[str, object], amplitude: float
                          ) -> tuple[dict, dict, dict, dict]:
    candidate = response_candidate(parent, amplitude)
    baseline_model = json.loads((Path(root) / "frozen-c34.json").read_text())
    materialized = materialize_candidate(candidate, baseline_model)
    store.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="symbolic-response-materialize-", dir=store.root) as temporary:
        temporary = Path(temporary)
        model_path, parameter_path = temporary / "model.json", temporary / "model.params"
        model_path.write_bytes(materialized["model_bytes"])
        parameter_path.write_bytes(materialized["parameter_bytes"])
        model_artifact = store.add_artifact(model_path)
        parameter_artifact = store.add_artifact(parameter_path)
        profile = candidate_execution_profile(
            materialized["candidate_id"], materialized, model_artifact,
            parameter_artifact, parent_profile, Path(root))
        profile_path = temporary / "execution-profile.json"
        profile_path.write_bytes(canonical_json(profile) + b"\n")
        profile_artifact = store.add_artifact(profile_path)
    return candidate, materialized, profile, {
        "model-json": {key: model_artifact[key] for key in ("sha256", "bytes", "path")},
        "parameter-file": {key: parameter_artifact[key] for key in ("sha256", "bytes", "path")},
        "execution-profile": {key: profile_artifact[key] for key in ("sha256", "bytes", "path")},
    }


def _scientific(protocol: Mapping[str, object]) -> dict:
    """Analysis contract for EOS-only response jobs."""
    return {
        "schema_version": 1, "kind": "c35-symbolic-response-analysis-contract",
        "name": CAMPAIGN_ID, "sites": protocol["sites"],
        "initial_configuration": protocol["initial_configuration"],
        "timestep_fs": protocol["timestep_fs"],
        "equilibration_ps": protocol["equilibration_ps"],
        "initial_production_ps": protocol["initial_production_ps"],
        "extension_ps": protocol["extension_ps"],
        "maximum_production_ps": protocol["exceptional_maximum_production_ps"],
        "replicas": protocol["replicas"], "central_replicas": protocol["replicas"],
        "precision": {
            "confidence_multiplier": protocol["precision"]["confidence_multiplier"],
            "minimum_effective_samples": protocol["precision"]["minimum_effective_samples"],
            "replica_compatibility_z": protocol["precision"]["replica_compatibility_z"],
            "pressure_precision_policy": "standard-error-only",
            "pressure_standard_error_bar": 15.0,
            "finalist_pressure_standard_error_bar": 10.0,
            "scalar_tolerances": {},
        },
        "mandatory_properties": {
            "pressure": {"target": 1.0, "absolute_tolerance": 50.0},
            "compressibility": {"target": 0.000045246326, "relative_tolerance": 0.10},
            "expansion": {"target": 0.00025728743, "relative_tolerance": 0.15},
            "pressure_temperature_slope": {"target": 5.6863717, "relative_tolerance": 0.50},
        },
        # Required by the shared analyzer only for structure jobs; none are planned.
        "structure": {"rdf_minimum_radius_A": 2.4, "rdf_maximum_radius_A": 5.8,
                      "rdf_bin_width_A": .05, "coordination_cutoff_A": 3.4},
    }


def _group_id(temperature: float, density: float) -> str:
    return f"eos-T{temperature:.2f}-rho{density:.5f}"


def response_logical_jobs(candidate_id: str, amplitude: float,
                          protocol: Mapping[str, object]) -> list[dict]:
    jobs = []
    for state in protocol["states"]:
        temperature, density = float(state["temperature_K"]), float(state["density_g_cm3"])
        group = _group_id(temperature, density)
        for replica, seed in enumerate(state["seeds"]):
            identity = {"campaign": CAMPAIGN_ID, "candidate_id": candidate_id,
                        "group_id": group, "replica": replica}
            jobs.append({
                "id": content_hash(identity), "candidate_id": candidate_id,
                "protocol": CAMPAIGN_ID, "group_id": group, "purpose": "eos",
                "ensemble": "nvt", "sites": protocol["sites"],
                "temperature_K": temperature, "density_g_cm3": density,
                "pressure_bar": None, "replica": replica, "seed": int(seed),
                "equilibration_ps": protocol["equilibration_ps"],
                "production_ps": protocol["initial_production_ps"],
                "extension_ps": protocol["extension_ps"],
                "maximum_production_ps": protocol["exceptional_maximum_production_ps"],
                "observables": ["pressure"], "amplitude": float(amplitude),
            })
    return jobs


def response_plan(root: Path, store: Store) -> dict:
    protocol = load_response_protocol(Path(root) / "protocols/c35-symbolic-response-v1.json")
    parent, _, parent_profile, _ = _read_parent(Path(root), protocol)
    execution = load_tier_b_execution_protocol(Path(root) / "protocols/c35-tier-b-execution-v2.json")
    scientific = _scientific(protocol)
    implementation = tier_b_implementation_manifest(ROOT)
    runtime_jobs, candidates = [], {}
    for amplitude in AMPLITUDES:
        _, materialized, profile, artifacts = _materialize_response(
            Path(root), store, parent, parent_profile, amplitude)
        candidates[str(amplitude)] = {
            "candidate_id": materialized["candidate_id"], "profile": profile,
            "artifacts": artifacts, "amplitude": amplitude,
        }
        for logical in response_logical_jobs(materialized["candidate_id"], amplitude, protocol):
            job = _runtime_job(logical, profile, scientific, execution,
                               f"{CAMPAIGN_ID}-a{amplitude:+.0f}")
            job.update({
                "campaign_id": CAMPAIGN_ID, "campaign_namespace": NAMESPACE,
                "model_label": f"a{amplitude:+.0f}", "amplitude": amplitude,
                "counts_toward_coefficient_tier_b": False,
                "counts_toward_symbolic_unlock": False,
                "implementation_sha256": implementation["sha256"],
                "implementation_files": copy.deepcopy(implementation["files"]),
            })
            runtime_jobs.append(job)
    plan = {
        "schema_version": 1, "kind": "c35-symbolic-response-execution-plan",
        "campaign_id": CAMPAIGN_ID, "campaign_namespace": NAMESPACE,
        "protocol_sha256": content_hash(protocol), "scientific": scientific,
        "execution_protocol_sha256": content_hash(execution),
        "implementation": implementation, "maximum_concurrent_jobs": 8,
        "candidates": candidates, "jobs": runtime_jobs,
    }
    plan["plan_sha256"] = content_hash(plan)
    return plan


def _parent_reference(root: Path, protocol: Mapping[str, object]) -> dict:
    store = Store.for_namespace(Path(root) / ".waterpot", PARENT_NAMESPACE)
    supervisor = Track1ConfirmationSupervisor(store, root=Path(root), maximum_workers=1)
    wanted = {_group_id(float(state["temperature_K"]), float(state["density_g_cm3"]))
              for state in protocol["states"]}
    runs = [run for run in supervisor._latest_runs()
            if run.get("model_label") == protocol["parent"]["label"]
            and run.get("group_id") in wanted]
    if len(runs) != 15 or {float(run["production_ps"]) for run in runs} != {2000.0}:
        raise RuntimeError("locked parent five-state reference is incomplete")
    results = {str(run["logical_job_id"]): _analysis_result(store, run) for run in runs}
    logical = [run["logical_job"] for run in runs]
    scientific = _scientific(protocol)
    states = _state_groups(logical, results, "eos", "pressure",
                           protocol["precision"]["confidence_multiplier"])
    properties = _eos_estimates(states, logical, results, scientific)
    return {"source_namespace": PARENT_NAMESPACE, "runs": len(runs),
            "production_ps_per_replica": 2000.0, "states": states,
            "properties": properties,
            "source_analysis_sha256": content_hash(results)}


def _variance_contributions(states: Sequence[Mapping[str, object]], baseline_se: float = 0.0) -> dict:
    from .eos import fit
    values = [{"temperature_K": state["temperature_K"],
               "density_g_cm3": state["density_g_cm3"],
               "pressure_bar": state["estimate"]["mean"]} for state in states]
    output = {}
    for index, state in enumerate(states):
        se = float(state["estimate"]["standard_error"])
        step = max(se * 1e-3, 1e-6)
        plus, minus = [dict(item) for item in values], [dict(item) for item in values]
        plus[index]["pressure_bar"] += step
        minus[index]["pressure_bar"] -= step
        derivative = (fit(plus).alpha_K_inverse - fit(minus).alpha_K_inverse) / (2 * step)
        output[_group_id(float(state["temperature_K"]), float(state["density_g_cm3"]))] = (
            derivative * derivative * se * se)
    return output


def _difference(candidate: Mapping[str, object], parent: Mapping[str, object],
                multiplier: float) -> dict:
    output = {}
    for name in ("pressure", "compressibility", "expansion", "pressure_temperature_slope"):
        delta = float(candidate[name]["mean"]) - float(parent[name]["mean"])
        se = math.hypot(float(candidate[name]["standard_error"]),
                        float(parent[name]["standard_error"]))
        output[name] = {"mean": delta, "standard_error": se,
                        "half_width": multiplier * se}
    return output


def projected_response_resolvable(candidate_standard_error: float,
                                  parent_standard_error: float, *,
                                  current_ps: float, target_ps: float,
                                  effect: float, multiplier: float = 1.96) -> bool:
    """Optimistic 1/sqrt(t) projection with the locked-parent uncertainty floor."""
    if not (0 < current_ps < target_ps):
        raise ValueError("precision projection requires 0 < current < target production")
    projected_candidate = float(candidate_standard_error) * math.sqrt(current_ps / target_ps)
    projected_difference = math.hypot(projected_candidate, float(parent_standard_error))
    return abs(float(effect)) > float(multiplier) * projected_difference


class SymbolicResponseSupervisor:
    def __init__(self, store: Store, *, root: Path = ROOT, maximum_workers: int = 8,
                 job_executor: Callable[..., dict] = run_tier_b_job,
                 analyzer: Callable[..., dict] = analyze_tier_b_job,
                 core_provider: Callable[[], list[int]] = physical_cores):
        if store.namespace != NAMESPACE or not 1 <= maximum_workers <= 8:
            raise ValueError("invalid symbolic response supervisor boundary")
        self.store, self.root = store, Path(root)
        self.maximum_workers = maximum_workers
        self.job_executor, self.analyzer, self.core_provider = job_executor, analyzer, core_provider
        self.protocol = load_response_protocol(self.root / "protocols/c35-symbolic-response-v1.json")
        self.plan = response_plan(self.root, store)
        self.scientific = self.plan["scientific"]
        self.parent = _parent_reference(self.root, self.protocol)

    def qualify(self) -> dict:
        path = self.root / "reports/c35-symbolic-response-tier0-v1.json"
        expected_ids = {label: value["candidate_id"]
                        for label, value in self.plan["candidates"].items()}
        if path.is_file():
            report = json.loads(path.read_text())
            claimed = report.get("report_sha256")
            unsigned = {key: value for key, value in report.items() if key != "report_sha256"}
            if (claimed == content_hash(unsigned)
                    and report.get("protocol_sha256") == content_hash(self.protocol)
                    and report.get("candidate_ids") == expected_ids
                    and all(item.get("status") == "passed"
                            for item in report.get("evidence", {}).values())):
                return report
        evidence = {}
        for label, value in self.plan["candidates"].items():
            candidate = response_candidate(
                _read_parent(self.root, self.protocol)[0], float(value["amplitude"]))
            model = json.loads(Path(value["artifacts"]["model-json"]["path"]).read_text())
            evidence[label] = evaluate_tier0(
                value["candidate_id"], candidate, model, value["profile"],
                value["artifacts"], root=self.root)
        report = {"schema_version": 1, "kind": "c35-symbolic-response-tier0",
                  "protocol_sha256": content_hash(self.protocol),
                  "candidate_ids": expected_ids, "evidence": evidence,
                  "status": "passed" if all(item["status"] == "passed"
                                             for item in evidence.values()) else "rejected"}
        report["report_sha256"] = content_hash(report)
        path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        if report["status"] != "passed":
            raise RuntimeError("symbolic response Tier 0 qualification failed")
        return report

    def prepare(self) -> dict:
        digest, reused = self.store.import_plan(self.plan, path="<c35-symbolic-response>")
        return {"plan_sha256": digest, "reused": reused, "jobs": len(self.plan["jobs"])}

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
        return sorted(by_logical.values(), key=lambda item: (float(item["amplitude"]), item["logical_job_id"]))

    def _analyzed(self, run_id: str) -> bool:
        return bool(self.store.artifacts_for_run(run_id, "tier-b-analysis"))

    def _complete_latest(self) -> None:
        for _ in range(1000):
            latest = self._latest_runs()
            progress = 0
            for job in latest:
                run = self.store.get_run(str(job["id"]))
                if run["status"] == "complete" and not self._analyzed(str(job["id"])):
                    self.analyzer(self.store, str(job["id"]), self.root,
                                  scientific_protocol=self.scientific)
                    progress += 1
            pending = [self.store.get_run(str(job["id"])) for job in latest
                       if self.store.get_run(str(job["id"]))["status"] in {"planned", "interrupted"}]
            failures = [self.store.get_run(str(job["id"])) for job in latest
                        if self.store.get_run(str(job["id"]))["status"] == "failed"]
            if failures:
                raise RuntimeError(f"symbolic response jobs failed: {[item['id'] for item in failures]}")
            if not pending and all(self._analyzed(str(job["id"])) for job in latest):
                return
            wave = pending[:self.maximum_workers]
            if wave:
                cores = self.core_provider()
                if len(cores) < len(wave):
                    raise RuntimeError("insufficient distinct physical cores")
                with ThreadPoolExecutor(max_workers=len(wave), thread_name_prefix="symbolic-response") as pool:
                    futures = [pool.submit(self.job_executor, self.store, job["id"], self.root,
                                           core=cores[index]) for index, job in enumerate(wave)]
                    for future in futures:
                        future.result()
                progress += len(wave)
            if not progress:
                raise RuntimeError("symbolic response supervisor made no progress")
        raise RuntimeError("symbolic response supervisor exceeded cycle limit")

    def assessment(self) -> dict:
        latest = self._latest_runs()
        amplitudes = {}
        multiplier = float(self.protocol["precision"]["confidence_multiplier"])
        for amplitude in AMPLITUDES:
            runs = [run for run in latest if float(run["amplitude"]) == amplitude]
            results = {str(run["logical_job_id"]): _analysis_result(self.store, run) for run in runs}
            logical = [run["logical_job"] for run in runs]
            states = _state_groups(logical, results, "eos", "pressure", multiplier)
            properties = _eos_estimates(states, logical, results, self.scientific)
            diff = _difference(properties, self.parent["properties"], multiplier)
            production = min(float(run["production_ps"]) for run in runs)
            maximum = max(float(run["production_ps"]) for run in runs)
            pressure_ok = abs(properties["pressure"]["mean"] - 1.0) <= 50.0
            kappa_target = self.protocol["precision"]["compressibility_target_bar_inverse"]
            kappa_ok = abs(properties["compressibility"]["mean"] - kappa_target) <= .1 * kappa_target
            response = diff["expansion"]
            resolved = abs(response["mean"]) > response["half_width"]
            qualifies = abs(response["mean"]) >= self.protocol["precision"]["minimum_expansion_response_K_inverse"]
            amplitudes[str(amplitude)] = {
                "amplitude": amplitude, "states": states, "properties": properties,
                "difference_from_locked_parent": diff,
                "minimum_production_ps": production, "maximum_production_ps": maximum,
                "pressure_gate": pressure_ok, "compressibility_gate": kappa_ok,
                "expansion_response_resolved": resolved,
                "minimum_expansion_response_met": qualifies,
                "variance_contributions": _variance_contributions(states),
            }
        return {"parent": self.parent, "amplitudes": amplitudes}

    def _actions(self, assessment: Mapping[str, object]) -> tuple[list[dict], str]:
        if all(item["expansion_response_resolved"] for item in assessment["amplitudes"].values()):
            return [], "both-signs-resolved"
        latest = self._latest_runs()
        actions = []
        reasons = []
        for label, item in assessment["amplitudes"].items():
            if item["expansion_response_resolved"]:
                continue
            current = {str(run["logical_job_id"]): run for run in latest
                       if float(run["amplitude"]) == float(label)}
            current_max = max(float(run["production_ps"]) for run in current.values())
            normal = float(self.protocol["normal_maximum_production_ps"])
            exceptional = float(self.protocol["exceptional_maximum_production_ps"])
            checkpoint = float(self.protocol["decision_checkpoint_ps"])
            if current_max >= exceptional:
                reasons.append(f"a={label}:exceptional-ceiling")
                continue
            if current_max >= normal:
                target = exceptional
                lane = "6ns"
            elif current_max >= checkpoint:
                target = normal
                lane = "4ns"
            else:
                target = checkpoint
                lane = "2ns"
            if current_max >= checkpoint:
                candidate_se = float(item["properties"]["expansion"]["standard_error"])
                parent_se = float(assessment["parent"]["properties"]["expansion"]["standard_error"])
                effect = float(item["difference_from_locked_parent"]["expansion"]["mean"])
                projected = projected_response_resolvable(
                    candidate_se, parent_se, current_ps=current_max,
                    target_ps=target, effect=effect,
                    multiplier=float(self.protocol["precision"]["confidence_multiplier"]))
                if not (item["minimum_expansion_response_met"]
                        and item["pressure_gate"] and item["compressibility_gate"] and projected):
                    reasons.append(f"a={label}:stop-at-{current_max:.0f}ps-not-promising-or-resolvable")
                    continue
            ceiling = target
            candidates = []
            for group, contribution in item["variance_contributions"].items():
                group_runs = [run for run in current.values() if run["group_id"] == group]
                length = {float(run["production_ps"]) for run in group_runs}
                if len(length) != 1:
                    raise RuntimeError("response group replicas have mismatched lengths")
                value = length.pop()
                if value < ceiling:
                    candidates.append((contribution, group, value, group_runs))
            if not candidates:
                reasons.append(f"a={label}:ceiling")
                continue
            _, group, value, group_runs = max(candidates, key=lambda entry: (entry[0], entry[1]))
            increment = min(float(self.protocol["extension_ps"]), ceiling - value)
            actions.extend({"job_id": run["logical_job_id"], "group_id": group,
                            "action": "extend", "production_ps": increment,
                            "reserve_ps": increment, "from_production_ps": value,
                            "target_production_ps": value + increment}
                           for run in group_runs)
        return actions, ";".join(reasons) if reasons else "largest-expansion-variance"

    def _register_extensions(self, actions: Sequence[Mapping[str, object]]) -> list[dict]:
        latest = self._latest_runs()
        output = []
        for amplitude in AMPLITUDES:
            selected = [action for action in actions
                        if any(run["logical_job_id"] == action["job_id"]
                               and float(run["amplitude"]) == amplitude for run in latest)]
            if not selected:
                continue
            current = {str(run["logical_job_id"]): run for run in latest
                       if float(run["amplitude"]) == amplitude}
            candidate_id = next(iter(current.values()))["candidate_id"]
            plan = tier_b_extension_plan(f"{CAMPAIGN_ID}-a{amplitude:+.0f}", candidate_id,
                                         current, selected)
            result = register_tier_b_extension_plan(self.store, plan)
            output.append({"amplitude": amplitude, **result})
        return output

    def run(self) -> dict:
        qualification = self.qualify()
        preparation = self.prepare()
        history = []
        for round_number in range(100):
            self._complete_latest()
            assessment = self.assessment()
            actions, reason = self._actions(assessment)
            snapshot = {"round": round_number, "reason": reason,
                        "assessment_sha256": content_hash(assessment),
                        "amplitudes": {label: {
                            "production_ps": value["minimum_production_ps"],
                            "expansion_response": value["difference_from_locked_parent"]["expansion"],
                            "pressure_gate": value["pressure_gate"],
                            "compressibility_gate": value["compressibility_gate"],
                        } for label, value in assessment["amplitudes"].items()}}
            history.append(snapshot)
            if not actions:
                result = {"schema_version": 1, "kind": "c35-symbolic-response-checkpoint",
                          "status": "response-complete-paused", "preparation": preparation,
                          "tier0_qualification_sha256": qualification["report_sha256"],
                          "protocol_sha256": content_hash(self.protocol), "history": history,
                          "assessment": assessment, "terminal_reason": reason,
                          "plus_minus_2_launched": False, "calibration_started": False,
                          "tier_b_started": False}
                result["checkpoint_sha256"] = content_hash(result)
                path = self.root / "reports/c35-symbolic-response-checkpoint-v1.json"
                path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
                return result
            registrations = self._register_extensions(actions)
            history[-1]["registrations"] = registrations
        raise RuntimeError("symbolic response campaign exceeded adaptive rounds")
