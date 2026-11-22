import json

import numpy as np
import pytest

from waterpot.candidate_model import radial_mode_functions
from waterpot.tail_restoring import KNOTS, frame_basis, rdf_rmse, tail_mode

Q = np.array([.3, 1.2, -.4])
RC = 4.3065


def test_tail_mode_matches_candidate_model_definition():
    reference = radial_mode_functions(KNOTS)["radial_tail"]
    radius = np.linspace(1.5, 6.5, 2001)
    assert tail_mode(radius) == pytest.approx([reference(r)[0] for r in radius], abs=1e-14)


def test_tail_scaling_derivative_matches_analytic_pair_virial():
    rng = np.random.default_rng(3)
    box = np.full(3, 16.)
    x = rng.uniform(0, 16., size=(70, 3))
    _, db = frame_basis(x, box, Q, RC)
    reference = radial_mode_functions(KNOTS)["radial_tail"]
    d = x[:, None] - x[None]
    d -= box*np.rint(d/box)
    r = np.linalg.norm(d, axis=-1)[np.triu_indices(len(x), 1)]
    assert db[0] == pytest.approx(sum(ri*reference(ri)[1] for ri in r), rel=1e-6)


def test_uniform_rdf_rmse_matches_ideal_gas_normalization():
    edges = np.linspace(0, 4, 5)
    shells = 4*np.pi/3*np.diff(edges**3)
    volume, sites = 1000., 10
    ideal = sites*(sites - 1)/2*shells/volume
    histogram = np.vstack([ideal, ideal])
    target, mask = np.full(4, 1.5), np.ones(4, bool)
    assert rdf_rmse(histogram, np.array([.5, .5]), edges, target, mask, volume, sites) == pytest.approx(.5)
