import numpy as np
import pytest

from waterpot.symbolic_bound_audit import (
    PIVOT,
    angular_invariant_direct,
    angular_invariant_moments,
    effective_angular_stiffness,
)


def test_proposed_sum_is_exactly_the_existing_moment_invariant():
    rng = np.random.default_rng(11)
    for count in range(2, 20):
        weights = rng.uniform(0.0, 1.0, count)
        vectors = rng.normal(size=(count, 3))
        vectors /= np.linalg.norm(vectors, axis=1)[:, None]
        assert angular_invariant_direct(weights, vectors) == pytest.approx(
            angular_invariant_moments(weights, vectors), abs=2e-14)


def test_effective_stiffness_and_negative_endpoint_crossing():
    l0 = 599.0125668714313
    assert effective_angular_stiffness(l0, 0.0, 100.0) == l0
    assert effective_angular_stiffness(l0, -40.0, 16.0) == pytest.approx(60.48934438937158)
    crossing = PIVOT + l0 / 40.0
    assert crossing == pytest.approx(17.512233609734288)
    assert effective_angular_stiffness(l0, -40.0, crossing) == pytest.approx(0.0, abs=1e-12)


def test_positive_endpoint_is_nonnegative_for_all_nonnegative_coordination():
    l0 = 599.0125668714313
    minimum = effective_angular_stiffness(l0, 40.0, 0.0)
    assert minimum == pytest.approx(497.5357893534911)
    assert minimum > 0
