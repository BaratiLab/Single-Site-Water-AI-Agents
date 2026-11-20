import copy
from pathlib import Path

import pytest

from waterpot.mlbop_benchmark_active import (load_active_execution_profile,
                                             load_active_execution_protocol,
                                             mlbop_active_plan,
                                             register_active_plan)
from waterpot.optimization import content_hash
from waterpot.store import Store
from waterpot.tier_b_execution import run_tier_b_job


ROOT = Path(__file__).parents[1]


def test_active_mlbop_plan_is_qualified_hashed_and_bounded():
    execution = load_active_execution_protocol()
    profile = load_active_execution_profile()
    first = mlbop_active_plan()
    assert first == mlbop_active_plan()
    assert first["plan_sha256"] == content_hash(
        {key: value for key, value in first.items() if key != "plan_sha256"})
    assert len(first["jobs"]) == len({job["id"] for job in first["jobs"]}) == 39
    assert first["campaign_namespace"] == "benchmark"
    assert first["production_executable"] is True
    assert execution["qualification"]["status"] == "passed"
    assert profile["qualification"]["production_executable"] is True
    assert {job["protocol"] for job in first["jobs"]} == {"c35-mlbop-execution-v3"}
    assert {job["conditional_on_qualification"] for job in first["jobs"]} == {False}
    assert {job["counts_toward_coefficient_tier_b"] for job in first["jobs"]} == {False}
    assert {job["counts_toward_symbolic_unlock"] for job in first["jobs"]} == {False}
    assert sum(job["equilibration_ps"] + job["production_ps"]
               for job in first["jobs"]) == 11_700


def test_active_registration_is_physically_isolated_and_planned(tmp_path):
    plan = mlbop_active_plan()
    with pytest.raises(ValueError, match="isolated benchmark namespace"):
        register_active_plan(Store(tmp_path / "registry"), plan)
    benchmark = Store.for_namespace(tmp_path / "registry", "benchmark")
    registered = register_active_plan(benchmark, plan)
    assert registered["reused"] is False
    assert registered["production_executable"] is True
    assert all(run["status"] == "planned" for run in benchmark.list_runs())


def test_active_registration_and_runner_fail_closed_outside_boundary(tmp_path):
    plan = mlbop_active_plan()
    changed = copy.deepcopy(plan)
    changed["jobs"][0]["counts_toward_symbolic_unlock"] = True
    with pytest.raises(ValueError, match="hash mismatch"):
        register_active_plan(Store.for_namespace(tmp_path / "registry", "benchmark"), changed)

    campaign = Store(tmp_path / "campaign")
    campaign.import_plan(plan, path="<boundary-test>")
    run_id = plan["jobs"][0]["id"]
    with pytest.raises(ValueError, match="isolated benchmark namespace"):
        run_tier_b_job(campaign, run_id, ROOT, core=0)
