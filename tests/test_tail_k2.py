import numpy as np
import pytest

from waterpot.tail_k2 import frame_basis
from waterpot.tail_restoring import frame_basis as tail_basis

Q = np.array([.3, 1.2, -.4])
RC, RD, N0 = 4.3065, 5.4987, 2.5369


def _configuration(seed=5, n=70, length=16.):
    rng = np.random.default_rng(seed)
    return rng.uniform(0, length, size=(n, 3)), np.full(3, length)


def test_first_two_columns_match_tail_restoring_basis():
    x, box = _configuration()
    b, db = frame_basis(x, box, Q, RC, RD, N0)
    b2, db2 = tail_basis(x, box, Q, RC)
    assert b[:2] == pytest.approx(b2) and db[:2] == pytest.approx(db2)


def test_embedding_column_matches_brute_force_and_its_scaling():
    x, box = _configuration(seed=8)
    b, db = frame_basis(x, box, Q, RC, RD, N0)
    d = x[:, None] - x[None]
    d -= box*np.rint(d/box)
    r = np.linalg.norm(d, axis=-1)
    np.fill_diagonal(r, np.inf)
    n = np.where(r < RD, (1 - r**2/RD**2)**3, 0).sum(axis=1)
    assert b[2] == pytest.approx(((n - N0)**2).sum())
    # d/d ln(lambda) of sum (n-n0)^2 = sum_i 2(n_i-n0) sum_j r_ij dw/dr
    dw = np.where(r < RD, -6*r**2/RD**2*(1 - r**2/RD**2)**2, 0)
    assert db[2] == pytest.approx((2*(n - N0)*dw.sum(axis=1)).sum(), rel=1e-6)
