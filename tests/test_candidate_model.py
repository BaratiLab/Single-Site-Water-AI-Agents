import json
import hashlib
from pathlib import Path

import pytest

from waterpot.candidate_model import (
    RADIAL_NAMES, load_mode_spec, materialize_candidate, radial_mode_coefficients,
    radial_mode_functions, serialize_parameter_file,
)
from waterpot.optimization import canonical_json


ROOT = Path(__file__).parents[1]
BASELINE = json.loads((ROOT / "frozen-c34.json").read_text())


def proposal(coefficients):
    bounds = {}
    safe = {
        "K1": [-.3, .1], "K2": [-4, -1], "h4": [.1, .5], "A4": [3, 9],
        "l0": [450, 750], "n0": [2.3, 2.8], "rd": [4.8, 6],
        "angular_scale": [.8, 1.2], **{name: [-1, 1] for name in RADIAL_NAMES},
    }
    for name in coefficients:
        bounds[name] = safe[name]
    return {"parent_id": "c34", "coefficients": coefficients, "symbolic_form": "c34",
            "hypothesis": "materialization test", "bounds": bounds}


def polynomial(coefficients, z):
    return ((coefficients[0] * z + coefficients[1]) * z + coefficients[2]) * z + coefficients[3]


def derivative(coefficients, z):
    return (3 * coefficients[0] * z + 2 * coefficients[1]) * z + coefficients[2]


def test_frozen_mode_spec_and_basis_are_bounded_and_c1():
    spec = load_mode_spec()
    knots = BASELINE["pair_knots_A"]
    functions = radial_mode_functions(knots, spec)
    coefficients = radial_mode_coefficients(knots, spec)
    for name in RADIAL_NAMES:
        samples = [functions[name](knots[0] + i * (knots[-1] - knots[0]) / 10000)[0]
                   for i in range(10001)]
        assert max(abs(value) for value in samples) <= 1.0 + 1e-12
        for index, knot in enumerate(knots[1:-1], 1):
            left = coefficients[name][index - 1]
            right = coefficients[name][index]
            assert polynomial(left, knot - knots[index - 1]) == pytest.approx(polynomial(right, 0), abs=2e-11)
            assert derivative(left, knot - knots[index - 1]) == pytest.approx(derivative(right, 0), abs=2e-10)
        assert functions[name](knots[-1]) == (0.0, 0.0)


def test_four_radial_modes_are_linearly_independent():
    knots = BASELINE["pair_knots_A"]
    functions = radial_mode_functions(knots)
    rows = [[functions[name](radius)[0] for name in RADIAL_NAMES]
            for radius in [2.1, 2.8, 3.1, 3.8, 4.3065]]
    # Deterministic Gaussian elimination without adding NumPy as a base dependency.
    rank, column = 0, 0
    while rank < len(rows) and column < len(RADIAL_NAMES):
        pivot = next((index for index in range(rank, len(rows))
                      if abs(rows[index][column]) > 1e-12), None)
        if pivot is None:
            column += 1
            continue
        rows[rank], rows[pivot] = rows[pivot], rows[rank]
        scale = rows[rank][column]
        rows[rank] = [value / scale for value in rows[rank]]
        for index in range(len(rows)):
            if index != rank:
                factor = rows[index][column]
                rows[index] = [left - factor * right for left, right in zip(rows[index], rows[rank])]
        rank += 1
        column += 1
    assert rank == 4


def test_zero_radial_modes_preserve_baseline_coefficients():
    result = materialize_candidate(proposal({name: 0 for name in RADIAL_NAMES}), BASELINE)
    assert result["model"]["pair_coefficients_descending"] == BASELINE["pair_coefficients_descending"]
    assert result["parameter_bytes"] == serialize_parameter_file(result["model"])
    assert result["model"]["c35_materialization"]["mode_spec_sha256"] == hashlib.sha256(
        canonical_json(load_mode_spec())).hexdigest()


def test_scalar_and_radial_parameters_are_materialized_deterministically():
    coefficients = {"K1": -.2, "K2": -2, "h4": .3, "A4": 7, "l0": 620,
                    "n0": 2.6, "rd": 5.8, "angular_scale": 1.1,
                    "radial_core": .5, "radial_first_shell": -.4,
                    "radial_shell_balance": .2, "radial_tail": -.1}
    first = materialize_candidate(proposal(coefficients), BASELINE)
    second = materialize_candidate(proposal(dict(reversed(list(coefficients.items())))), BASELINE)
    assert first["model_sha256"] == second["model_sha256"]
    assert first["parameter_sha256"] == second["parameter_sha256"]
    assert first["model"]["embedding"]["K1"] == -.2
    assert first["model"]["undercoordination"]["A4"] == 7
    assert first["model"]["angular_polynomial"]["l0"] == 620
    ratio = (first["model"]["angular_weight"]["coefficients_ascending"][1] /
             BASELINE["angular_weight"]["coefficients_ascending"][1])
    assert ratio == pytest.approx(1.1 ** .25)


def test_each_unit_radial_mode_changes_energy_by_at_most_one_kj_mol():
    knots = BASELINE["pair_knots_A"]
    for name in RADIAL_NAMES:
        result = materialize_candidate(proposal({name: 1}), BASELINE)["model"]
        baseline_segments = list(zip(*BASELINE["pair_coefficients_descending"]))
        changed_segments = list(zip(*result["pair_coefficients_descending"]))
        maximum = 0.0
        for index, (left, right) in enumerate(zip(knots, knots[1:])):
            for sample in range(101):
                z = (right - left) * sample / 100
                delta = polynomial(changed_segments[index], z) - polynomial(baseline_segments[index], z)
                maximum = max(maximum, abs(delta))
        assert maximum <= 1.0 + 1e-9
        assert maximum == pytest.approx(1.0, abs=1e-9)


def test_parameter_tokens_match_plugin_shape():
    data = serialize_parameter_file(BASELINE).decode().splitlines()
    knot_count = int(data[0].split()[0])
    assert knot_count == len(data[1].split()) == 31
    assert len(data[2].split()) == 4 * (knot_count - 1)
    assert len(data[3].split()) == 4
    assert len(data[4].split()) == 5
    assert int(data[5].split()[0]) + 1 == len(data[5].split()) - 1
    assert len(data[6].split()) == 7
