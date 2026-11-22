import itertools

import numpy as np
import pytest

from waterpot.coordination_response import BAR
from waterpot.shell_angle_screen import (angular_weight, basis, correction_pressure, frame_basis,
                                         shell_window, site_terms)

Q = np.array([.3, 1.2, -.4])
RC = 4.3065


def _configuration(seed=4, n=60, length=14.):
    rng = np.random.default_rng(seed)
    return rng.uniform(0, length, size=(n, 3)), np.full(3, length)


def test_shell_window_is_smooth_with_fixed_support():
    assert shell_window(np.array([3.19, 3.2, 3.7, 3.71])) == pytest.approx(0.)
    assert shell_window(np.array([3.3, 3.45, 3.6])) == pytest.approx(1.)
    assert shell_window(np.array([3.25, 3.65])) == pytest.approx(.5)
    r, h = np.array([3.2, 3.3, 3.6, 3.7]), 1e-6
    slope = (shell_window(r + h) - shell_window(r - h)) / (2*h)
    assert slope == pytest.approx(0., abs=1e-5)


def test_site_terms_match_explicit_minimum_image_triplets():
    x, box = _configuration()
    m, A = site_terms(x, box, Q, RC)
    for i in range(len(x)):
        d = x - x[i]
        d -= box*np.rint(d/box)
        r = np.linalg.norm(d, axis=1)
        r[i] = np.inf
        assert m[i] == pytest.approx(shell_window(r[np.isfinite(r)]).sum())
        near = np.flatnonzero(r < RC)
        expected = sum(angular_weight(r[j], Q, RC)*angular_weight(r[k], Q, RC)
                       * (d[j] @ d[k]/(r[j]*r[k]) + 1/3)**2 for j, k in itertools.combinations(near, 2))
        assert A[i] == pytest.approx(expected, abs=1e-12)


def test_scaling_pressure_matches_analytic_pair_virial():
    x, box = _configuration(seed=9)
    b, db, *_ = frame_basis(x, box, Q, RC, 2.)
    d = x[:, None] - x[None]
    d -= box*np.rint(d/box)
    r = np.linalg.norm(d, axis=-1)[np.triu_indices(len(x), 1)]
    h = 1e-7
    derivative = (shell_window(r + h) - shell_window(r - h)) / (2*h)
    # Each pair is counted at both sites in sum_i m_i.  The tolerance reflects the
    # O(step^2) truncation of the frozen 1e-5 scaling step on 0.1 A window ramps.
    assert db[0] == pytest.approx(2*(r*derivative).sum(), rel=1e-5)
    assert correction_pressure(db[0], box.prod()) == pytest.approx(-BAR*db[0]/(3*box.prod()))


def test_basis_arms():
    m, A = np.array([0., 1., 3.]), np.array([.1, .2, .3])
    assert basis(m, A, 2.) == pytest.approx([4., 2*np.tanh(.5) + 2*np.tanh(1.5), 1.1])
