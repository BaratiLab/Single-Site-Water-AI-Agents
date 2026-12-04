import json
import threading
import time
from pathlib import Path

import pytest

from waterpot.cli import main
from waterpot.numerical_optimizer import baseline_candidate
from waterpot.optimization import OptimizationRegistry, SearchController
from waterpot.store import Store
from waterpot.tier_b import load_tier_b_protocol
from waterpot.tier_b_supervisor import (TierBAdaptiveSupervisor, TierBInitialSupervisor,
                                        finalize_tier_b_outcome)


ROOT = Path(__file__).parents[1]


def _campaign(tmp_path, *, reservation=11_700.0):
    registry = OptimizationRegistry(tmp_path / "optimization")
    store = Store(tmp_path / "store")
    controller = SearchController(registry)
    candidate_id, _ = controller.submit_candidate(baseline_candidate(), generation=0)
    sources = {
        "model-json": ROOT / "frozen-c34.json",
        "parameter-file": ROOT / "frozen_model.params",
        "execution-profile": ROOT / "protocols/execution-c34-v1.json",
    }
    for role, source in sources.items():
        registry.record_candidate_artifact(candidate_id, role, store.add_artifact(source))
    evaluation_id, _ = registry.reserve_evaluation(
        candidate_id, "B", "coefficients", reservation, generation=10)
    return registry, store, evaluation_id


def _fake_analyzer(store, run_id, root):
    path = store.root / f"analysis-{run_id}.json"
    path.write_text(json.dumps({"run_id": run_id}, sort_keys=True) + "\n")
    artifact = store.add_artifact(path)
    store.attach_artifact(run_id, artifact["sha256"], "tier-b-analysis")
    path.unlink()
    return {"artifact": artifact}


def _adaptive_analyzer(store, run_id, root):
    job = store.get_run(run_id)
    protocol = load_tier_b_protocol()
    rho0 = protocol["eos"]["central_state"]["density_g_cm3"]
    temperature0 = protocol["eos"]["central_state"]["temperature_K"]
    kappa = protocol["mandatory_properties"]["compressibility"]["target"]
    expansion = protocol["mandatory_properties"]["expansion"]["target"]
    dpdt = protocol["mandatory_properties"]["pressure_temperature_slope"]["target"]
    logical = job["logical_job"]
    ess = 150.0
    if (job["group_id"] == "eos-T288.15-rho0.98000"
            and float(job["production_ps"]) == 200.0):
        ess = 50.0

    def estimate(mean, standard_error):
        return {"mean": mean, "standard_error": standard_error,
                "effective_sample_size": ess, "half_width": 1.96 * standard_error}

    if job["purpose"] == "eos":
        pressure = (1.0 + (job["density_g_cm3"] - rho0) / (rho0 * kappa)
                    + dpdt * (job["temperature_K"] - temperature0))
        observables = {"pressure": estimate(pressure, 1.0)}
    elif job["purpose"] == "density":
        density = rho0 * (1 - expansion * (job["temperature_K"] - temperature0))
        observables = {"density": estimate(density, 1e-5)}
    else:
        observables = {"rdf_rmse": estimate(0.10, 0.001),
                       "cohesion": estimate(43.98748, 0.01),
                       "energy": estimate(-44.0, 0.01),
                       "coordination": estimate(4.1, 0.01),
                       "tetrahedral_order": estimate(0.72, 0.005)}
    record = {"schema_version": 1, "kind": "c35-tier-b-replica-analysis",
              "run_id": run_id, "production_ps": float(job["production_ps"]),
              "integrated_ps": float(logical["equilibration_ps"]) + float(job["production_ps"]),
              "observables": observables, "safety_failure": False,
              "dangerous_neighbor_build": False}
    path = store.root / f"adaptive-analysis-{run_id}.json"
    path.write_text(json.dumps(record, sort_keys=True) + "\n")
    artifact = store.add_artifact(path)
    store.attach_artifact(run_id, artifact["sha256"], "tier-b-analysis")
    path.unlink()
    return {"analysis": record, "artifact": artifact}


def test_supervisor_runs_39_jobs_with_at_most_four_workers_and_resumes_idempotently(tmp_path):
    registry, store, evaluation_id = _campaign(tmp_path)
    state = {"active": 0, "peak": 0, "calls": 0}
    lock = threading.Lock()

    def executor(store, run_id, root, *, core):
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            state["calls"] += 1
        time.sleep(0.002)
        store.update_run(run_id, "complete")
        with lock:
            state["active"] -= 1
        return {"job_id": run_id, "status": "complete", "core": core}

    supervisor = TierBInitialSupervisor(
        registry, store, root=ROOT, evaluation_id=evaluation_id,
        job_executor=executor, analyzer=_fake_analyzer,
        core_provider=lambda: [0, 1, 2, 3])
    result = supervisor.run()
    assert result["status"] == "initial-complete"
    assert result["progress"]["jobs"] == 39
    assert result["progress"]["analyzed"] == 39
    assert result["preparation"]["required_initial_ps"] == 11_700
    assert state == {"active": 0, "peak": 4, "calls": 39}
    with registry.connect() as db:
        assert db.execute("SELECT status FROM evaluations WHERE id=?", (evaluation_id,)).fetchone()[0] == "queued"

    resumed = TierBInitialSupervisor(
        registry, store, root=ROOT, evaluation_id=evaluation_id,
        job_executor=executor, analyzer=_fake_analyzer,
        core_provider=lambda: [0, 1, 2, 3]).run()
    assert resumed["status"] == "initial-complete"
    assert resumed["cycles"] == 1
    assert resumed["preparation"]["reused"] is True
    assert state["calls"] == 39


def test_supervisor_stops_on_nonresumable_job_failure(tmp_path):
    registry, store, evaluation_id = _campaign(tmp_path)
    failed = {"done": False}

    def executor(store, run_id, root, *, core):
        if not failed["done"]:
            failed["done"] = True
            store.update_run(run_id, "failed", failure="synthetic-safety-failure")
            return {"job_id": run_id, "status": "failed"}
        store.update_run(run_id, "complete")
        return {"job_id": run_id, "status": "complete"}

    result = TierBInitialSupervisor(
        registry, store, root=ROOT, evaluation_id=evaluation_id,
        job_executor=executor, analyzer=_fake_analyzer,
        core_provider=lambda: [0, 1, 2, 3]).run()
    assert result["status"] == "initial-failed"
    assert len(result["failures"]) == 1
    assert result["failures"][0]["resumable"] is False
    assert result["progress"]["analyzed"] == 3


def test_supervisor_rejects_insufficient_md_reservation_and_excess_workers(tmp_path):
    registry, store, evaluation_id = _campaign(tmp_path, reservation=11_699.0)
    with pytest.raises(RuntimeError, match="does not cover"):
        TierBInitialSupervisor(registry, store, root=ROOT, evaluation_id=evaluation_id)
    with pytest.raises(ValueError, match="one to eight"):
        TierBInitialSupervisor(
            registry, store, root=ROOT, evaluation_id=evaluation_id, maximum_workers=9)


def test_supervisor_accepts_eight_distinct_workers(tmp_path):
    registry, store, evaluation_id = _campaign(tmp_path)
    supervisor = TierBInitialSupervisor(
        registry, store, root=ROOT, evaluation_id=evaluation_id, maximum_workers=8,
        core_provider=lambda: list(range(16)))
    assert supervisor.plan["maximum_concurrent_jobs"] == 8
    assert len(supervisor._cores()) == len(set(supervisor._cores())) == 8


def test_adaptive_supervisor_reserves_and_runs_only_the_failing_group(tmp_path):
    registry, store, evaluation_id = _campaign(tmp_path)
    calls = []

    def executor(store, run_id, root, *, core):
        calls.append(run_id)
        store.update_run(run_id, "complete")
        return {"job_id": run_id, "status": "complete"}

    supervisor = TierBAdaptiveSupervisor(
        registry, store, root=ROOT, evaluation_id=evaluation_id,
        job_executor=executor, analyzer=_adaptive_analyzer,
        core_provider=lambda: [0, 1, 2, 3])
    result = supervisor.run()
    assert result["status"] == "adaptive-complete"
    assert result["assessment"]["disposition"] == "complete"
    assert len(result["extensions"]) == 1
    assert result["extensions"][0]["plan"]["jobs"] == 3
    assert result["extensions"][0]["plan"]["additional_reservation_ps"] == 600
    assert len(calls) == 42
    with registry.connect() as db:
        row = db.execute("SELECT status,reserved_ps,used_ps FROM evaluations WHERE id=?",
                         (evaluation_id,)).fetchone()
    assert tuple(row) == ("queued", 12_300.0, None)

    resumed = TierBAdaptiveSupervisor(
        registry, store, root=ROOT, evaluation_id=evaluation_id,
        job_executor=executor, analyzer=_adaptive_analyzer,
        core_provider=lambda: [0, 1, 2, 3]).run()
    assert resumed["status"] == "adaptive-complete"
    assert len(calls) == 42

    finalized = finalize_tier_b_outcome(supervisor, result)
    assert finalized["status"] == "finalized"
    assert finalized["disposition"] == "passed"
    with registry.connect() as db:
        row = db.execute("SELECT status,reserved_ps,used_ps FROM evaluations WHERE id=?",
                         (evaluation_id,)).fetchone()
    assert tuple(row) == ("passed", 12_300.0, 12_300.0)
    assert {item["role"] for item in registry.evaluation_artifacts(evaluation_id)} == {
        "tier-b-evidence", "tier-b-supervisor-report"}


def test_tier_b_cli_prepares_and_requires_the_exact_plan_hash(tmp_path, capsys):
    registry, store, evaluation_id = _campaign(tmp_path)
    with registry.connect() as db:
        candidate_id = db.execute(
            "SELECT candidate_id FROM evaluations WHERE id=?", (evaluation_id,)).fetchone()[0]
    base = ["--root", str(ROOT), "optimize", "tier-b", evaluation_id,
            "--confirm-candidate", candidate_id, "--store", str(tmp_path / "optimization"),
            "--artifacts", str(tmp_path / "store")]
    assert main(base + ["--prepare-only"]) == 0
    prepared = json.loads(capsys.readouterr().out)
    assert prepared["status"] == "prepared"
    assert prepared["preparation"]["jobs"] == 39
    assert main(base) == 2
    blocked = json.loads(capsys.readouterr().out)
    assert blocked["status"] == "blocked"
    assert blocked["expected_plan_sha256"] == prepared["plan_sha256"]


@pytest.mark.parametrize(("failure_class", "expected"), [
    ("dangerous-neighbor-build", "rejected"),
    ("artifact-reservation-exceeded", "inconclusive"),
])
def test_failed_execution_finalization_separates_safety_from_infrastructure(
        tmp_path, failure_class, expected):
    registry, store, evaluation_id = _campaign(tmp_path)
    supervisor = TierBAdaptiveSupervisor(
        registry, store, root=ROOT, evaluation_id=evaluation_id,
        core_provider=lambda: [0, 1, 2, 3])
    supervisor.prepare()
    failed_job = supervisor.plan["jobs"][0]
    store.update_run(failed_job["id"], "failed", failure=failure_class)
    outcome = {"status": "adaptive-failed",
               "failures": [{"job_id": failed_job["id"],
                             "failure_class": failure_class, "attempts": 1,
                             "resumable": False}]}
    finalized = finalize_tier_b_outcome(supervisor, outcome)
    assert finalized["disposition"] == expected
    with registry.connect() as db:
        row = db.execute("SELECT status,used_ps FROM evaluations WHERE id=?",
                         (evaluation_id,)).fetchone()
    assert tuple(row) == (expected, 0.0)
