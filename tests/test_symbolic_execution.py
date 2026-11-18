import math

import pytest

from waterpot.symbolic_execution import compile_symbolic_form


def test_radial_form_evaluates_value_and_exact_derivative():
    form = compile_symbolic_form(
        {"op": "add", "args": ["baseline", {"op": "mul", "args": ["amplitude", {
            "op": "exp", "args": [{"op": "neg", "args": [{"op": "pow", "args": [
                {"op": "sub", "args": ["r", 2.8]}, 2]}]}]}]}]},
        parameters={"amplitude"},
    )
    result = form.evaluate(baseline=4.0, r=3.0, coordination=2.5, cos_theta=-1 / 3,
                           coefficients={"amplitude": -0.5})
    expected_exp = math.exp(-0.2**2)
    assert form.scope == "radial"
    assert result.value == pytest.approx(4.0 - 0.5 * expected_exp)
    assert result.derivative("r") == pytest.approx(0.2 * expected_exp)
    assert result.derivative("coordination") == 0
    correction = form.evaluate_correction(r=3.0, coordination=2.5, cos_theta=-1 / 3,
                                          coefficients={"amplitude": -0.5})
    assert correction.value == pytest.approx(-0.5 * expected_exp)
    assert form.contract()["sum"] == "unique-pairs"
    assert form.bytecode({"amplitude": -0.5})[-1][0] == 12


def test_coordination_and_angular_scopes_are_distinct():
    coordination = compile_symbolic_form(
        {"op": "add", "args": ["baseline", {"op": "mul", "args": ["a", "coordination"]}]},
        parameters={"a"},
    )
    angular = compile_symbolic_form(
        {"op": "add", "args": ["baseline", {"op": "mul", "args": ["a", "coordination", "cos_theta"]}]},
        parameters={"a"},
    )
    assert coordination.scope == "coordination"
    assert angular.scope == "angular"
    assert coordination.aggregation == "sum-over-central-sites"
    assert angular.contract()["term_weight"] == "w(r_ij) * w(r_ik)"
    result = angular.evaluate(baseline=1, r=2.8, coordination=3, cos_theta=-0.25,
                              coefficients={"a": 2})
    assert result.value == pytest.approx(-0.5)
    assert result.derivative("coordination") == pytest.approx(-0.5)
    assert result.derivative("cos_theta") == pytest.approx(6)


def test_reference_executor_rejects_ambiguous_or_unsafe_forms():
    with pytest.raises(ValueError, match="baseline exactly once"):
        compile_symbolic_form({"op": "mul", "args": ["a", "r"]}, parameters={"a"})
    with pytest.raises(ValueError, match="mixed symbolic scope"):
        compile_symbolic_form(
            {"op": "add", "args": ["baseline", {"op": "mul", "args": ["r", "coordination"]}]},
            parameters=set(),
        )
    with pytest.raises(ValueError, match="direct additive"):
        compile_symbolic_form({"op": "mul", "args": ["baseline", "r"]}, parameters=set())
    with pytest.raises(ValueError, match="depend on"):
        compile_symbolic_form({"op": "add", "args": ["baseline", 2]}, parameters=set())
    with pytest.raises(ValueError, match="denominator cannot depend"):
        compile_symbolic_form(
            {"op": "add", "args": ["baseline", {"op": "div", "args": [1, {
                "op": "sub", "args": ["r", 2]}]}]}, parameters=set())
    with pytest.raises(ValueError, match="literal integer"):
        compile_symbolic_form(
            {"op": "add", "args": ["baseline", {"op": "pow", "args": ["r", 0.5]}]},
            parameters=set())


def test_reference_executor_enforces_complexity_limit():
    node = "r"
    for _ in range(65):
        node = {"op": "neg", "args": [node]}
    with pytest.raises(ValueError, match="exceeds"):
        compile_symbolic_form({"op": "add", "args": ["baseline", node]}, parameters=set())
