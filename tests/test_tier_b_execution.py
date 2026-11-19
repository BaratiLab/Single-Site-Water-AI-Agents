import copy
import json
import os
from pathlib import Path

import pytest

from waterpot.optimization import content_hash
from waterpot.store import Store
from waterpot.tier_b_execution import (load_tier_b_execution_protocol,
                                       _validate_result,
                                       register_tier_b_execution_plan,
                                       run_tier_b_job,
                                       tier_b_execution_plan)


ROOT = Path(__file__).parents[1]
PROFILE = json.loads((ROOT / "protocols/execution-c34-v1.json").read_text())


def test_tier_b_execution_plan_is_hashed_complete_and_deterministic(tmp_path):
    first = tier_b_execution_plan("evaluation", "candidate", PROFILE)
    second = tier_b_execution_plan("evaluation", "candidate", PROFILE)
    assert first == second
    assert first["plan_sha256"] == content_hash(
        {key: value for key, value in first.items() if key != "plan_sha256"})
    assert len(first["jobs"]) == 39
    assert first["maximum_concurrent_jobs"] == 8
    assert {job["protocol"] for job in first["jobs"]} == {"c35-tier-b-execution-v2"}
    assert {job["maximum_concurrent_jobs"] for job in first["jobs"]} == {8}
    assert len({job["id"] for job in first["jobs"]}) == 39
    assert sum(job["equilibration_ps"] + job["production_ps"] for job in first["jobs"]) == 11_700
    assert all(job["execution_profile_sha256"] == content_hash(PROFILE) for job in first["jobs"])
    assert {job["ensemble"] for job in first["jobs"]} == {"nvt", "npt"}
    structure = [job for job in first["jobs"] if job["purpose"] == "structure"]
    assert len(structure) == 3 and all(job["purposes"] == ["rdf-295.15K"] for job in structure)
    registered = register_tier_b_execution_plan(Store(tmp_path / "store"), first)
    reused = register_tier_b_execution_plan(Store(tmp_path / "store"), first)
    assert registered["reused"] is False and reused["reused"] is True


def test_runtime_identity_changes_with_profile_or_execution_protocol():
    baseline = tier_b_execution_plan("evaluation", "candidate", PROFILE)
    changed_profile = copy.deepcopy(PROFILE)
    changed_profile["neighbor"]["skin_A"] = 1.1
    changed = tier_b_execution_plan("evaluation", "candidate", changed_profile)
    assert changed["execution_profile_sha256"] != baseline["execution_profile_sha256"]
    assert baseline["jobs"][0]["logical_job_id"] == changed["jobs"][0]["logical_job_id"]
    assert baseline["jobs"][0]["id"] != changed["jobs"][0]["id"]
    execution = load_tier_b_execution_protocol()
    execution["thermostat_damping_fs"] = 125.0
    changed_execution = tier_b_execution_plan(
        "evaluation", "candidate", PROFILE, execution_protocol=execution)
    assert baseline["jobs"][0]["id"] != changed_execution["jobs"][0]["id"]


def test_execution_v1_remains_supported_with_four_workers():
    execution = load_tier_b_execution_protocol(
        ROOT / "protocols/c35-tier-b-execution-v1.json")
    plan = tier_b_execution_plan(
        "evaluation", "candidate", PROFILE, execution_protocol=execution)
    assert execution["maximum_concurrent_jobs"] == 4
    assert plan["maximum_concurrent_jobs"] == 4
    assert {job["protocol"] for job in plan["jobs"]} == {"c35-tier-b-execution-v1"}


def test_execution_plan_rejects_hash_tampering(tmp_path):
    plan = tier_b_execution_plan("evaluation", "candidate", PROFILE)
    plan["jobs"][0]["seed"] += 1
    with pytest.raises(ValueError, match="hash mismatch"):
        register_tier_b_execution_plan(Store(tmp_path / "store"), plan)


def test_execution_plan_rejects_mutated_scientific_job():
    from waterpot.tier_b import tier_b_jobs

    jobs = tier_b_jobs("candidate")
    jobs[0]["production_ps"] = 1.0
    with pytest.raises(ValueError, match="frozen scientific protocol"):
        tier_b_execution_plan("evaluation", "candidate", PROFILE, jobs=jobs)


def test_execution_refuses_an_implementation_changed_after_planning(tmp_path, monkeypatch):
    store, run_id = _registered_first_job(tmp_path)
    monkeypatch.setattr(
        "waterpot.tier_b_execution.tier_b_implementation_manifest",
        lambda root: {"sha256": "f" * 64, "files": {"changed": "f" * 64}})
    with pytest.raises(RuntimeError, match="changed after execution planning"):
        run_tier_b_job(
            store, run_id, ROOT, core=_core(), backend_factory=FakeBackend,
            preflight=_no_preflight, environment_provider=lambda root: {"test": True})


def test_result_validation_fails_closed_without_symbolic_runtime_evidence(tmp_path):
    guard = {
        "coordination_guard": True,
        "maximum_coordination": 16.0,
        "effective_angular_stiffness_guard": True,
        "minimum_effective_angular_stiffness_kJ_mol": 0.0,
    }
    job = {"execution_profile": {"model": {"symbolic_runtime_guard": guard}}}
    details = {"finite_state": True, "dangerous_neighbor_builds": 0}
    assert _validate_result(job, details, tmp_path) == "missing-symbolic-runtime-diagnostics"
    details["symbolic_runtime"] = {
        "guard_passed": True, "maximum_coordination": 16.1,
        "minimum_effective_angular_stiffness_kJ_mol": 500.0,
    }
    assert _validate_result(job, details, tmp_path) == "symbolic-coordination-domain-exceeded"
    details["symbolic_runtime"].update({
        "maximum_coordination": 4.0,
        "minimum_effective_angular_stiffness_kJ_mol": -0.1,
    })
    assert _validate_result(job, details, tmp_path) == "symbolic-stiffness-floor-crossed"


class FakeBackend:
    def __init__(self, root, work):
        self.work = Path(work)

    def run(self, job, *, checkpoint=None):
        start = int(Path(checkpoint).read_text()) if checkpoint else 0
        target = int(job["production_ps"] * 1000 / job["timestep_fs"])
        interval = int(job["thermo_interval_steps"])
        thermo = self.work / f"thermo-{start + 1:09d}-{target:09d}.jsonl"
        with thermo.open("w") as stream:
            for step in range(start + interval, target + 1, interval):
                stream.write(json.dumps({"step": step, "temperature_K": job["temperature_K"],
                                         "pressure_bar": 1.0,
                                         "potential_energy_kcal_mol": -1000.0,
                                         "volume_A3": 15300.0}, sort_keys=True) + "\n")
        checkpoint_path = self.work / f"checkpoint-{target}.restart"
        checkpoint_path.write_text(str(target))
        (self.work / "lammps.log").write_text("Dangerous builds = 0\n")
        return {"start_step": start, "steps": target, "finite_state": True,
                "dangerous_neighbor_builds": 0, "temperature_K": job["temperature_K"],
                "pressure_bar": 1.0, "potential_energy_kcal_mol": -1000.0,
                "checkpoint": str(checkpoint_path)}

    def close(self):
        pass


class InterruptedBackend(FakeBackend):
    def run(self, job, *, checkpoint=None):
        assert checkpoint is None
        target = int(job["production_ps"] * 1000 / job["timestep_fs"])
        stop = target // 2
        interval = int(job["thermo_interval_steps"])
        thermo = self.work / f"thermo-{1:09d}-{target:09d}.jsonl"
        with thermo.open("w") as stream:
            for step in range(interval, stop + 1, interval):
                stream.write(json.dumps({"step": step, "temperature_K": job["temperature_K"],
                                         "pressure_bar": 1.0,
                                         "potential_energy_kcal_mol": -1000.0,
                                         "volume_A3": 15300.0}, sort_keys=True) + "\n")
        (self.work / f"checkpoint-{stop}.restart").write_text(str(stop))
        (self.work / "lammps.log").write_text("interrupted\n")
        raise RuntimeError("synthetic interruption")


class DangerousBackend(FakeBackend):
    def run(self, job, *, checkpoint=None):
        result = super().run(job, checkpoint=checkpoint)
        result["dangerous_neighbor_builds"] = 1
        return result


def _registered_first_job(tmp_path):
    store = Store(tmp_path / "store")
    plan = tier_b_execution_plan("evaluation", "candidate", PROFILE)
    register_tier_b_execution_plan(store, plan)
    return store, plan["jobs"][0]["id"]


def _core():
    return min(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else 0


def _no_preflight(job, root, *, require_backend):
    return {"test": True}


def test_single_job_runner_commits_raw_artifacts_and_exact_md_accounting(tmp_path):
    store, run_id = _registered_first_job(tmp_path)
    result = run_tier_b_job(
        store, run_id, ROOT, core=_core(), backend_factory=FakeBackend,
        preflight=_no_preflight, environment_provider=lambda root: {"test": True})
    assert result["status"] == "complete"
    assert result["md_accounting"] == {
        "attempt_equilibration_ps": 100.0,
        "attempt_production_ps": 200.0,
        "cumulative_production_ps": 200.0,
        "requested_total_ps": 300.0,
    }
    assert result["artifacts"]["checkpoint"] == 1
    assert result["artifacts"]["thermo-chunk"] == 1
    assert result["artifacts"]["lammps-log"] == 1
    assert result["artifacts"]["environment"] == 1
    assert store.get_run(run_id)["status"] == "complete"
    assert run_tier_b_job(store, run_id, ROOT, core=_core())["reused"] is True


def test_v2_code_identity_is_independent_of_runtime_asset_root(tmp_path):
    store, run_id = _registered_first_job(tmp_path)
    runtime_root = tmp_path / "runtime-assets"
    runtime_root.mkdir()
    result = run_tier_b_job(
        store, run_id, runtime_root, core=_core(), backend_factory=FakeBackend,
        preflight=_no_preflight, environment_provider=lambda root: {"test": True})
    assert result["status"] == "complete"


def test_interrupted_job_resumes_from_retained_checkpoint(tmp_path):
    store, run_id = _registered_first_job(tmp_path)
    failed = run_tier_b_job(
        store, run_id, ROOT, core=_core(), backend_factory=InterruptedBackend,
        preflight=_no_preflight, environment_provider=lambda root: {"test": True})
    assert failed["status"] == "failed"
    assert failed["failure_class"] == "runtime-error"
    assert failed["checkpoint_step"] == 100_000
    assert len(store.artifacts_for_run(run_id, "checkpoint")) == 1

    resumed = run_tier_b_job(
        store, run_id, ROOT, core=_core(), backend_factory=FakeBackend,
        preflight=_no_preflight, environment_provider=lambda root: {"test": True})
    assert resumed["status"] == "complete"
    assert resumed["md_accounting"]["attempt_equilibration_ps"] == 0.0
    assert resumed["md_accounting"]["attempt_production_ps"] == 100.0
    assert len(store.artifacts_for_run(run_id, "thermo-chunk")) == 2


def test_safety_failure_is_retained_and_not_resumable(tmp_path):
    store, run_id = _registered_first_job(tmp_path)
    failed = run_tier_b_job(
        store, run_id, ROOT, core=_core(), backend_factory=DangerousBackend,
        preflight=_no_preflight, environment_provider=lambda root: {"test": True})
    assert failed["failure_class"] == "dangerous-neighbor-build"
    assert store.artifacts_for_run(run_id, "result")
    with pytest.raises(RuntimeError, match="non-resumable"):
        run_tier_b_job(
            store, run_id, ROOT, core=_core(), backend_factory=FakeBackend,
            preflight=_no_preflight, environment_provider=lambda root: {"test": True})


def test_completed_staging_is_committed_without_repeating_md(tmp_path):
    store, run_id = _registered_first_job(tmp_path)
    job = store.get_run(run_id)
    orphaned_reservation = store.reserve(run_id, int(job["estimated_artifact_bytes"]))
    staging = store.root / "work" / run_id / "1"
    staging.mkdir(parents=True)
    (staging / "environment.json").write_text("{}\n")
    attempt = store.start_attempt(run_id, staging, environment_sha256="a" * 64)
    from waterpot.tier_b_execution import _tier_b_child
    _tier_b_child(job, str(ROOT), str(staging), str(staging / "result.json"),
                  _core(), None, FakeBackend)
    store.finish_attempt(run_id, attempt, "interrupted", failure_class="expired-worker-lease")

    class MustNotRun:
        def __init__(self, *args, **kwargs):
            raise AssertionError("completed staged MD was repeated")

    recovered = run_tier_b_job(
        store, run_id, ROOT, core=_core(), backend_factory=MustNotRun,
        preflight=_no_preflight, environment_provider=lambda root: {"test": True})
    assert recovered["status"] == "complete"
    assert recovered["recovered"] is True
    assert store.get_run(run_id)["status"] == "complete"
    with store.connect() as db:
        assert db.execute("SELECT released_at FROM reservations WHERE id=?",
                          (orphaned_reservation,)).fetchone()[0] is not None
