import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from waterpot.cli import main, plan_result
from waterpot.store import Store

ROOT = Path(__file__).parents[1]


def _plan():
    return {
        "jobs": [
            {"id": "first", "stage": "feasibility", "replica": 0},
            {"id": "second", "stage": "production", "replica": 0, "requires": ["first"]},
            {"id": "alias", "model_execution": {"implementation_status": "not-implemented"},
             "conditional_on_implementation": True},
        ]
    }


def test_import_does_not_execute_and_dependencies_gate_attempts(tmp_path):
    store = Store(tmp_path / "store")
    digest, reused = store.import_plan(_plan())
    assert not reused and len(digest) == 64
    assert store.get_run("first")["status"] == "planned"
    assert store.get_run("alias")["status"] == "skipped"
    assert not store.dependencies_satisfied("second")
    with pytest.raises(RuntimeError, match="dependency"):
        store.start_attempt("second", tmp_path / "work")
    store.update_run("first", "complete")
    assert store.dependencies_satisfied("second")


def test_completed_immutable_expired_lease_and_reservation(tmp_path):
    store = Store(tmp_path / "store", cap_bytes=20)
    store.register_run({"id": "run", "schema_version": 1, "kind": "run", "status": "planned"})
    reservation = store.reserve("run", 12)
    with pytest.raises(RuntimeError, match="cap"):
        store.reserve("other", 9)
    store.release_reservation(reservation)
    store.update_run("run", "complete")
    with pytest.raises(RuntimeError, match="immutable"):
        store.update_run("run", "running")

    store.register_run({"id": "stale", "schema_version": 1, "kind": "run", "status": "planned"}, independent=1)
    store.update_run("stale", "running")
    store.acquire_lease("stale", "worker", 0)
    with store.connect() as db:
        expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        db.execute("UPDATE worker_leases SET expires_at=? WHERE run_id='stale'", (expired,))
    assert store.recover_expired_leases() == ["stale"]
    assert store.get_run("stale")["status"] == "interrupted"


def test_campaign_import_cli_is_nonexecuting(tmp_path):
    store_path = tmp_path / "store"
    plan_path = tmp_path / "eos-plan.json"
    plan_path.write_text(json.dumps(plan_result(ROOT / "protocols/eos-v2.json", "eos")))
    assert main(["campaign", "import", str(plan_path), "--store", str(store_path)]) == 0
    assert {run["status"] for run in Store(store_path).list_runs()} == {"planned"}


def test_exclusive_lock_contention(tmp_path):
    store = Store(tmp_path / "store")
    with store.exclusive_lock("pilot"):
        with pytest.raises(RuntimeError, match="already held"):
            with store.exclusive_lock("pilot"):
                pass


def test_eos_approval_is_bound_to_exact_report_bytes(tmp_path):
    report = tmp_path / "eos.json"
    report.write_text(json.dumps({"kind": "eos-decision-report", "status": "review-required"}))
    digest = __import__("hashlib").sha256(report.read_bytes()).hexdigest()
    store_path = tmp_path / "store"
    assert main(["campaign", "approve-eos", str(report), "--sha256", digest,
                 "--store", str(store_path)]) == 0
    approval = Store(store_path).approval("eos-manual-review")
    assert approval["evidence_sha256"] == digest

    report.write_text("{}")
    with pytest.raises(ValueError, match="does not match"):
        main(["campaign", "approve-eos", str(report), "--sha256", digest,
              "--store", str(store_path)])
