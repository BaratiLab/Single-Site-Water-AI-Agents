import pytest

from waterpot.optimization import content_hash
from waterpot.symbolic_response import (AMPLITUDES, load_response_protocol,
                                        projected_response_resolvable,
                                        response_candidate, response_logical_jobs)


def _parent():
    return {"id": "a" * 64, "coefficients": {"K2": -2.7},
            "bounds": {"K2": [-4.0, -1.0]}}


def test_protocol_reuses_locked_parent_and_freezes_adaptive_limits():
    protocol = load_response_protocol()
    assert protocol["parent"]["new_parent_md_authorized"] is False
    assert protocol["parent"]["source_production_ps"] == 2000
    assert protocol["initial_production_ps"] == 200
    assert protocol["decision_checkpoint_ps"] == 2000
    assert protocol["normal_maximum_production_ps"] == 4000
    assert protocol["exceptional_maximum_production_ps"] == 6000
    assert protocol["handoff"]["plus_minus_2_automatic_launch"] is False


def test_response_candidates_are_limited_to_plus_minus_one():
    for amplitude in AMPLITUDES:
        candidate = response_candidate(_parent(), amplitude)
        assert candidate["coefficients"]["angular_coordination_coupling"] == amplitude
    with pytest.raises(ValueError, match="only amplitudes"):
        response_candidate(_parent(), 2.0)


def test_response_matrix_has_fifteen_jobs_per_amplitude_and_parent_seeds():
    protocol = load_response_protocol()
    jobs = response_logical_jobs("b" * 64, -1.0, protocol)
    assert len(jobs) == 15
    assert len({job["id"] for job in jobs}) == 15
    assert {job["production_ps"] for job in jobs} == {200.0}
    assert {job["maximum_production_ps"] for job in jobs} == {6000.0}
    assert {job["seed"] for job in jobs} == {
        seed for state in protocol["states"] for seed in state["seeds"]}


def test_locked_parent_uncertainty_floor_can_block_longer_candidate_sampling():
    assert projected_response_resolvable(
        3.0e-5, 1.0e-6, current_ps=2000, target_ps=4000,
        effect=5.0e-5) is True
    assert projected_response_resolvable(
        3.0e-5, 2.8e-5, current_ps=2000, target_ps=4000,
        effect=1.5e-5) is False
    with pytest.raises(ValueError):
        projected_response_resolvable(1, 1, current_ps=2000, target_ps=2000, effect=1)
