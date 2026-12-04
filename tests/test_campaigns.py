import json
from pathlib import Path

from waterpot.campaigns import benchmark_plan, convergence_plan, eos_plan

ROOT = Path(__file__).parents[1]


def load(name):
    return json.loads((ROOT / "protocols" / name).read_text())


def test_eos_grid_has_extra_central_replicas():
    jobs = eos_plan(load("eos-v2.json"))
    assert len(jobs) == 29
    assert len({job["id"] for job in jobs}) == 29
    central = [job for job in jobs if job["temperature_K"] == 298.15 and job["density_g_cm3"] == 0.99705]
    assert len(central) == 5
    assert [job["replica"] for job in jobs[:9]] == [0] * 9
    assert all(job["ensemble"] == "nvt" for job in jobs)
    assert all(job["extension_chunk_ps"] == 200 for job in jobs)


def test_convergence_includes_required_matrix_and_optional_large_size():
    jobs = convergence_plan(load("convergence-v2.json"))
    assert len(jobs) == 68
    assert len({job["id"] for job in jobs}) == 68
    feasibility = [job for job in jobs if job["stage"] == "feasibility"]
    production = [job for job in jobs if job["stage"] == "production"]
    assert len(feasibility) == 2
    assert len(production) == 66
    assert all(job["maximum_wall_seconds"] == 1800 for job in feasibility)
    assert all(job["maximum_memory_gib"] == 16.0 for job in feasibility)
    assert {job["sites"] for job in jobs} == {512, 4096, 32768}
    assert all(job["conditional"] and job["requires"] for job in production if job["sites"] == 32768)
    assert {job["timestep_fs"] for job in production} == {0.5, 1.0, 2.0}


def test_convergence_has_identifiable_response_and_rdf_conditions():
    jobs = [job for job in convergence_plan(load("convergence-v2.json")) if job["stage"] == "production"]
    response = [job for job in jobs if "thermal-expansion" in job["purposes"]]
    assert {job["temperature_K"] for job in response} == {288.15, 298.15, 308.15}
    assert {job["sites"] for job in response} == {512, 4096}
    assert all(job["ensemble"] == "npt" for job in response)
    rdf = [job for job in jobs if "rdf-295.15K" in job["purposes"]]
    assert len(rdf) == 6
    assert {job["sites"] for job in rdf} == {512, 4096}
    assert all(job["temperature_K"] == 295.15 and job["ensemble"] == "nvt" for job in rdf)
    central = [job for job in jobs if job["sites"] == 512 and job["ensemble"] == "npt" and job["temperature_K"] == 298.15 and job["timestep_fs"] == 1.0 and job["thermostat_damping_fs"] == 100.0 and job["barostat_damping_fs"] == 1000.0]
    assert len(central) == 3
    assert set(central[0]["purposes"]) == {"barostat-sensitivity", "finite-size-reference", "thermal-expansion", "thermostat-sensitivity", "timestep-sensitivity"}


def test_benchmark_is_seven_repetition_interleaved_schedule():
    benchmark = load("benchmark-v2.json")
    jobs = benchmark_plan(benchmark)
    assert len(jobs) == 3 * 7 * 3
    first = [job["model"] for job in jobs if job["sites"] == 512 and job["repetition"] == 0]
    second = [job["model"] for job in jobs if job["sites"] == 512 and job["repetition"] == 1]
    assert first == list(reversed(second))
    assert all(job["conditional_on_equivalence"] for job in jobs if job["model"] == "optimized-alias")
    assert all(job["equivalence_reference"] == "frozen-c34" for job in jobs if job["model"] == "optimized-alias")
    assert all(job["conditional_on_implementation"] for job in jobs if job["model"] == "optimized-alias")
    assert all(not job["conditional_on_implementation"] for job in jobs if job["model"] != "optimized-alias")
    assert all(not job["thermo_output"] and not job["trajectory_output"] for job in jobs)
    assert all(job["timestep_fs"] == 1.0 and job["warmup_steps"] == 3000 and job["measured_steps"] == 10000 for job in jobs)
    assert all(job["execution"]["integration"]["preparation"]["ensemble"] == "nvt" for job in jobs)
    assert all(job["execution"]["integration"]["measurement"]["ensemble"] == "nve" for job in jobs)
    assert all(job["model_execution"]["pair_style"] == "sw" for job in jobs if job["model"] == "native-mw")
    assert all(job["model_execution"]["pair_style"] == "cg/joint" for job in jobs if job["model"] == "frozen-c34")
    paired = [job for job in jobs if job["sites"] == 512 and job["repetition"] == 3]
    assert {job["initial_configuration"]["velocity_seed"] for job in paired} == {927422}
    assert {job["initial_configuration"]["coordinate_source_sha256"] for job in paired} == {"b81053ebf22244febe05d9a57cc8b358eff4cc362d8a1668d3bc99e274d51cc5"}
    feasibility = [
        job for job in convergence_plan(load("convergence-v2.json"))
        if job["stage"] == "feasibility" and job["ensemble"] == "nvt"
    ]
    assert len(feasibility) == 1
    required = [feasibility[0]["id"]]
    assert benchmark["large_size_gate"]["requires_job_ids"] == required
    assert all(job["conditional_on_feasibility"] and job["requires"] == required for job in jobs if job["sites"] == 32768)
    assert all(not job["conditional_on_feasibility"] and not job["requires"] for job in jobs if job["sites"] != 32768)
