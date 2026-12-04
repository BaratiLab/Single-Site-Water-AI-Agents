import json
from pathlib import Path

import pytest

from waterpot.cli import plan_result
from waterpot.execution import run_selected
from waterpot.runtime import PreflightError
from waterpot.store import Store


ROOT = Path(__file__).parents[1]


def _write_plan(tmp_path: Path, kind: str) -> tuple[Path, dict]:
    result = plan_result(ROOT / f"protocols/{kind}-v2.json", kind)
    path = tmp_path / f"{kind}-plan.json"
    path.write_text(json.dumps(result))
    return path, result


def test_eos_cannot_launch_before_qualification(tmp_path):
    store = Store(tmp_path / "store")
    path, plan = _write_plan(tmp_path, "eos")
    with pytest.raises(PreflightError, match="qualification"):
        run_selected(store, path, ROOT, all_jobs=True,
                     confirm_plan_sha=plan["plan_sha256"])
    assert all(run["status"] == "planned" for run in store.list_runs())


def test_convergence_cannot_launch_before_manual_eos_approval(tmp_path):
    store = Store(tmp_path / "store")
    path, plan = _write_plan(tmp_path, "convergence")
    production = next(job for job in plan["jobs"] if job["stage"] == "production" and not job.get("requires"))
    with pytest.raises(PreflightError, match="manual approval"):
        run_selected(store, path, ROOT, job_id=production["id"])
    assert store.get_run(production["id"])["status"] == "planned"


def test_full_benchmark_cannot_launch_before_final_decision(tmp_path):
    store = Store(tmp_path / "store")
    path, plan = _write_plan(tmp_path, "benchmark")
    job = next(item for item in plan["jobs"] if item["model"] == "native-mw" and item["sites"] == 512)
    with pytest.raises(PreflightError, match="out of scope"):
        run_selected(store, path, ROOT, job_id=job["id"])
    assert store.get_run(job["id"])["status"] == "planned"
