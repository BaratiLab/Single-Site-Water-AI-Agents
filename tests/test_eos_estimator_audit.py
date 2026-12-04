import numpy as np
import pytest

from waterpot.eos_estimator_audit import (
    _bootstrap_properties,
    _combine_replica_estimates,
    _fit_properties,
    _series_estimate,
)


def test_replica_combination_uses_larger_uncertainty_component():
    estimates = [
        {"mean_bar": 0.0, "standard_error_bar": 1.0, "effective_sample_size": 100.0},
        {"mean_bar": 10.0, "standard_error_bar": 1.0, "effective_sample_size": 100.0},
        {"mean_bar": 20.0, "standard_error_bar": 1.0, "effective_sample_size": 100.0},
    ]
    combined = _combine_replica_estimates(estimates)
    assert combined["mean_bar"] == 10.0
    assert combined["between_standard_error_bar"] > combined["within_standard_error_bar"]
    assert combined["selected_standard_error_bar"] == combined["between_standard_error_bar"]


def test_blocking_changes_uncertainty_not_series_mean():
    values = np.sin(np.arange(200) / 7.0) + 3.0
    small = _series_estimate(values, 2)
    large = _series_estimate(values, 20)
    assert small["mean_bar"] == large["mean_bar"]
    assert small["analysis_blocks"] == 100
    assert large["analysis_blocks"] == 10


def test_seeded_hierarchical_bootstrap_is_deterministic_and_recovers_linear_surface():
    grouped = {}
    for temperature in (288.15, 298.15, 308.15):
        for density in (0.98, 0.99705, 1.015):
            pressure = 2.0 + 20_000.0 * (density - 0.99705) + 5.0 * (temperature - 298.15)
            grouped[(temperature, density)] = [
                [pressure + 0.01 * np.sin(index + replica) for index in range(200)]
                for replica in range(3)
            ]
    first = _bootstrap_properties(grouped, block_size=10, draws=200, seed=7,
                                  resample_replicas=True)
    second = _bootstrap_properties(grouped, block_size=10, draws=200, seed=7,
                                   resample_replicas=True)
    assert first == second
    expected = _fit_properties({state: float(np.mean(replicas))
                                for state, replicas in grouped.items()})
    assert first["expansion_K_inverse"]["mean"] == pytest.approx(
        expected["expansion_K_inverse"], rel=2e-4)
