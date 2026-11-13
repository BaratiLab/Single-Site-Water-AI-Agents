import json
from pathlib import Path

from waterpot.campaigns import benchmark_plan, convergence_plan, eos_plan

ROOT = Path(__file__).parents[1]


def load(name):
    return json.loads((ROOT / "protocols" / name).read_text())


def test_eos_grid_has_extra_central_replicas():
    jobs = eos_plan(load("eos-v1.json"))
    assert len(jobs) == 29
    assert len({job["id"] for job in jobs}) == 29
    central = [job for job in jobs if job["temperature_K"] == 298.15 and job["density_g_cm3"] == 0.99705]
    assert len(central) == 5


def test_convergence_includes_required_matrix_and_optional_large_size():
    jobs = convergence_plan(load("convergence-v1.json"))
    assert jobs
    assert {job["sites"] for job in jobs} == {512, 4096, 32768}
    assert all(job["optional"] for job in jobs if job["sites"] == 32768)
    assert {job["timestep_fs"] for job in jobs} == {0.5, 1.0, 2.0}


def test_benchmark_is_seven_repetition_interleaved_schedule():
    jobs = benchmark_plan(load("benchmark-v1.json"))
    assert len(jobs) == 3 * 7 * 3
    first = [job["model"] for job in jobs if job["sites"] == 512 and job["repetition"] == 0]
    second = [job["model"] for job in jobs if job["sites"] == 512 and job["repetition"] == 1]
    assert first == list(reversed(second))
    assert all(job["conditional_on_equivalence"] for job in jobs if job["model"] == "optimized-alias")
