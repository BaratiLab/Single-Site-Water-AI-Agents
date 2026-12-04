from pathlib import Path

from waterpot.track1_confirmation import (confirmation_logical_jobs, confirmation_plan,
                                          load_confirmation_authorization,
                                          load_confirmation_execution,
                                          load_confirmation_protocol, model_assessment)


ROOT = Path(__file__).parents[1]


def _results(jobs, *, standard_error, production_ps=600.0):
    protocol = load_confirmation_protocol()
    rho0 = protocol["eos"]["central_state"]["density_g_cm3"]
    kappa = protocol["mandatory_properties"]["compressibility"]["target"]
    density_slope = 1 / (rho0 * kappa)
    temperature_slope = protocol["mandatory_properties"]["pressure_temperature_slope"]["target"]
    output = {}
    for job in jobs:
        mean = (1.0 + density_slope * (job["density_g_cm3"] - rho0)
                + temperature_slope * (job["temperature_K"] - 298.15))
        output[job["id"]] = {
            "production_ps": production_ps,
            "integrated_ps": production_ps + 100.0,
            "observables": {"pressure": {
                "mean": mean, "standard_error": standard_error,
                "half_width": 1.96 * standard_error,
                "effective_sample_size": 200.0}},
            "safety_failure": False, "dangerous_neighbor_build": False,
        }
    return output


def test_frozen_protocol_authorization_and_job_matrix_are_consistent():
    protocol = load_confirmation_protocol()
    load_confirmation_execution()
    load_confirmation_authorization()
    jobs = confirmation_logical_jobs(protocol)
    assert len(jobs) == 108
    assert len({job["id"] for job in jobs}) == 108
    assert {job["purpose"] for job in jobs} == {"eos"}
    assert {job["production_ps"] for job in jobs} == {600.0}
    assert {job["maximum_production_ps"] for job in jobs} == {2000.0}
    labels = {job["model_label"] for job in jobs}
    assert labels == {"786c9e00", "0eed4e87", "67306bca", "mlbop"}
    seed_sets = [{job["seed"] for job in jobs if job["model_label"] == label}
                 for label in sorted(labels)]
    assert all(seeds == seed_sets[0] for seeds in seed_sets)
    assert len(seed_sets[0]) == 27


def test_prepare_only_plan_is_exactly_bounded_and_isolated():
    profiles = {label: {"sha256": f"profile-{label}",
                        "system": {"mass_g_mol": 18.01528},
                        "model": {"name": label}}
                for label in ("786c9e00", "0eed4e87", "67306bca", "mlbop")}
    plan = confirmation_plan(root=ROOT, profiles=profiles)
    assert len(plan["jobs"]) == 108
    assert plan["initial_integrated_ps"] == 75600.0
    assert {job["campaign_namespace"] for job in plan["jobs"]} == {"track1-confirmation"}
    assert not any(job["counts_toward_coefficient_tier_b"] for job in plan["jobs"])
    assert not any(job["counts_toward_symbolic_unlock"] for job in plan["jobs"])


def test_aggregate_variance_rule_extends_one_group_then_stops_at_ceiling():
    jobs = [job for job in confirmation_logical_jobs() if job["model_label"] == "mlbop"]
    precise = model_assessment(jobs, _results(jobs, standard_error=0.01))
    assert precise["disposition"] == "complete"
    noisy = model_assessment(jobs, _results(jobs, standard_error=14.0))
    assert noisy["disposition"] == "extend"
    assert noisy["reason"] == "aggregate-expansion-variance"
    assert len(noisy["actions"]) == 3
    assert len({action["group_id"] for action in noisy["actions"]}) == 1
    ceiling = model_assessment(
        jobs, _results(jobs, standard_error=14.0, production_ps=2000.0))
    assert ceiling["disposition"] == "inconclusive"
    assert ceiling["reason"] == "aggregate-expansion-ceiling"
