import copy

import pytest

from waterpot.bounded_symbolic import (AMPLITUDES, bounded_candidate,
                                       load_bounded_protocol, select_sign)


def _evidence(amplitude, expansion, slope, block_shift=0.0):
    return {
        "status": "passed", "sensitivity": {
            "pressure": 1.0, "compressibility": 0.000045246326,
            "expansion": expansion, "pressure_temperature_slope": slope,
            "cohesion": 43.98748, "rdf": 0.1, "energy": -40.0,
            "structural_order": 0.7,
        },
        "tier_a": {"metrics": {"safety_failure": False, "dangerous_neighbor_build": False},
                   "diagnostics": {"symbolic_runtime": {"guard_passed": True,
                       "maximum_coordination": 5.0,
                       "minimum_effective_angular_stiffness_kJ_mol": 500.0}}},
        "uncertainty_blocks": [{"expansion_K_inverse": expansion + block_shift * (index - 4.5)}
                               for index in range(10)],
    }


def test_protocol_freezes_three_amplitudes_budget_and_pause():
    protocol = load_bounded_protocol()
    assert tuple(protocol["amplitudes_kJ_mol_per_coordination"]) == AMPLITUDES
    assert protocol["tier_a"]["aggregate_budget_ps"] == 465
    assert protocol["handoff"]["requires_explicit_continue"] is True
    assert protocol["future_ambient_baselines"]["matched_comparison_only"] is True
    assert protocol["future_ambient_baselines"]["published_reproduction_lane"] is False


def test_amplitude_restriction_rejects_full_bound_values():
    parent = {"id": "a" * 64, "coefficients": {"K2": -2.7},
              "bounds": {"K2": [-4.0, -1.0]}}
    for amplitude in AMPLITUDES:
        assert bounded_candidate(parent, amplitude)["coefficients"]["angular_coordination_coupling"] == amplitude
    with pytest.raises(ValueError, match="only amplitudes"):
        bounded_candidate(parent, 40.0)


def test_sign_selection_requires_effect_size_uncertainty_and_slope():
    protocol = load_bounded_protocol()
    control = _evidence(0, 0.000175, 4.0, 1e-7)
    evidence = {
        "0.0": control,
        "-5.0": _evidence(-5, 0.000200, 4.5, 2e-7),
        "5.0": _evidence(5, 0.000205, 3.5, 2e-7),
    }
    result = select_sign(evidence, protocol)
    assert result["status"] == "sign-selected"
    assert result["selected_amplitude_kJ_mol_per_coordination"] == -5.0
    assert result["requires_explicit_continue"] is True
    plus = next(item for item in result["sign_assessments"]
                if item["amplitude_kJ_mol_per_coordination"] == 5.0)
    assert plus["checks"]["pressure_temperature_slope_direction"] is False


def test_sign_selection_falsifies_when_improvement_is_too_small():
    protocol = load_bounded_protocol()
    evidence = {"0.0": _evidence(0, 0.000175, 4.0, 1e-7),
                "-5.0": _evidence(-5, 0.000180, 4.5, 1e-7),
                "5.0": _evidence(5, 0.000170, 4.5, 1e-7)}
    result = select_sign(evidence, protocol)
    assert result["status"] == "linear-coupling-falsified"
    assert result["selected_amplitude_kJ_mol_per_coordination"] is None
    assert result["quadratic_term_authorized"] is False


def test_new_failure_blocks_otherwise_good_sign():
    protocol = load_bounded_protocol()
    evidence = {"0.0": _evidence(0, 0.000175, 4.0),
                "-5.0": _evidence(-5, 0.000205, 4.5),
                "5.0": _evidence(5, 0.000170, 4.5)}
    evidence["-5.0"] = copy.deepcopy(evidence["-5.0"])
    evidence["-5.0"]["sensitivity"]["pressure"] = 60.0
    result = select_sign(evidence, protocol)
    minus = result["sign_assessments"][0]
    assert minus["checks"]["no_new_regression_gate_failure"] is False
    assert minus["newly_failed_properties"] == ["pressure"]


def test_live_control_noise_does_not_erase_frozen_parent_gate_status():
    protocol = load_bounded_protocol()
    evidence = {"0.0": _evidence(0, 0.000175, 4.0),
                "-5.0": _evidence(-5, 0.000205, 4.5),
                "5.0": _evidence(5, 0.000170, 4.5)}
    evidence["0.0"]["sensitivity"]["pressure"] = 60.0
    evidence["-5.0"]["sensitivity"]["pressure"] = 70.0
    result = select_sign(evidence, protocol)
    assert result["sign_assessments"][0]["newly_failed_properties"] == ["pressure"]
