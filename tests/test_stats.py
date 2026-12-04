import math

import pytest

from waterpot.stats import autocorrelation, block_bootstrap_ci, block_means, correlated_estimate


def test_constant_and_independent_estimates():
    assert autocorrelation([2, 2, 2]) == [1.0, 0.0]
    result = correlated_estimate([-1, 1] * 50)
    assert result.mean == 0
    assert result.effective_sample_size == 100
    assert result.standard_error == pytest.approx(math.sqrt((100 / 99) / 100))


def test_positive_correlation_reduces_ess():
    values = [x for x in range(20) for _ in range(3)]
    result = correlated_estimate(values)
    assert 1 <= result.effective_sample_size < len(values)
    assert result.tau_int >= 0.5


def test_blocks_and_seeded_bootstrap():
    assert block_means(range(8), 2) == [0.5, 2.5, 4.5, 6.5]
    assert block_bootstrap_ci(range(20), 2, draws=100, seed=7) == block_bootstrap_ci(range(20), 2, draws=100, seed=7)
    with pytest.raises(ValueError):
        block_means([1], 0)
