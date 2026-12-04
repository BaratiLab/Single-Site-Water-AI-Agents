import pytest

from waterpot.eos_report import analyze


def test_replicated_eos_analysis_is_overdetermined_and_deterministic():
    states = []
    for temperature in (288.15, 298.15, 308.15):
        for density in (0.98, 0.99705, 1.015):
            dr, dt = density - 0.99705, temperature - 298.15
            pressure = 5 + 20000 * dr + 3 * dt + 1000 * dr * dr
            states.append({"temperature_K": temperature, "density_g_cm3": density,
                           "production_ps": 200, "disposition": "complete",
                           "replicas": [{"mean": pressure, "standard_error": 2,
                                         "effective_sample_size": 100, "n": 100,
                                         "tau_int": .5}] * 3})
    result = analyze(states)
    assert result["global_linear"]["residual_degrees_of_freedom"] == 6
    assert result["quadratic"]["residual_degrees_of_freedom"] == 3
    assert result["quadratic"]["intercept_bar"] == pytest.approx(5)
    assert result["anchored_linear"]["residual_degrees_of_freedom"] == 6
    assert result["direct_vs_linear"]["covariance_accounted"] is True
    assert len(result["leave_one_state_out"]) == 9
    assert len(result["local_density_slopes"]) == 3
