import pytest

from waterpot.eos import discrepancy, fit


def states():
    result = []
    for temperature in (288.15, 298.15, 308.15):
        for density in (0.98, 0.99705, 1.015):
            dr = density - 0.99705
            dt = temperature - 298.15
            result.append({"temperature_K": temperature, "density_g_cm3": density, "pressure_bar": 5 + 20000 * dr + 3 * dt})
    return result


def test_overdetermined_linear_fit():
    result = fit(states())
    assert result.intercept_bar == pytest.approx(5)
    assert result.coefficients[1] == pytest.approx(20000)
    assert result.coefficients[2] == pytest.approx(3)
    assert result.residual_degrees_of_freedom == 6
    assert result.residual_sum_squares == pytest.approx(0, abs=1e-20)


def test_quadratic_has_residual_degrees_of_freedom():
    result = fit(states(), "quadratic")
    assert result.residual_degrees_of_freedom == 3


def test_underpowered_fit_rejected_and_discrepancy_quantified():
    with pytest.raises(ValueError, match="residual degrees"):
        fit(states()[:3])
    result = discrepancy(182.65, 66.45, 10, 20)
    assert result["delta_bar"] == pytest.approx(116.2)
    assert result["z_score"] == pytest.approx(116.2 / (500**0.5))
