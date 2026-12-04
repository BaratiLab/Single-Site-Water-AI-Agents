from pathlib import Path

import numpy as np

from waterpot.symbolic_basis_screen import (load_basis_protocol, polynomial_ast,
                                             solve_pressure_orthogonal, symbolic_form)


ROOT = Path(__file__).resolve().parents[1]


def test_protocol_is_locked_and_read_only():
    protocol = load_basis_protocol(ROOT / "protocols/c35-symbolic-basis-screen-v1.json")
    assert protocol["parent"]["new_md_authorized"] is False
    assert protocol["handoff"] == {"tier_a_automatic_launch": False,
                                    "tier_b_authorized": False,
                                    "production_authorized": False}


def test_polynomial_form_is_angular_and_bounded_size():
    assert polynomial_ast([1.0, 0.0, -0.25, 0.0])["op"] == "add"
    form = symbolic_form([1.0, 0.0, -0.25, 0.0])
    assert form["op"] == "add"
    assert "baseline" in form["args"]


def test_solver_enforces_two_constraints_and_normalizes_domain():
    rows, values = [], []
    rng = np.random.default_rng(7103)
    ambient = np.array([2.0, -1.0, 0.5, 3.0])
    density = np.array([1.0, 2.0, -1.0, 0.25])
    thermal = np.array([0.5, -0.25, 2.0, 1.0])
    for temperature in (288.15, 298.15, 308.15):
        for rho in (0.98, 0.99705, 1.015):
            for replica in range(3):
                rows.append({"temperature_K": temperature, "density_g_cm3": rho, "replica": replica})
                values.append(ambient + density * (rho - 0.99705) + thermal * (temperature - 298.15)
                              + rng.normal(0.0, 1e-12, 4))
    result = solve_pressure_orthogonal(rows, np.asarray(values))
    coefficients = np.asarray(result["coefficients_degree_1_to_4"])
    assert abs(ambient @ coefficients) < 1e-8
    assert abs(density @ coefficients) < 1e-8
    grid = np.linspace(0.0, 16.0, 65537)
    x = grid - 2.536919437948505
    shape = sum(coefficients[d - 1] * x**d for d in range(1, 5)) * np.exp(-0.5 * x**2)
    np.testing.assert_allclose(np.max(np.abs(shape)), 1.0, atol=2e-14)
