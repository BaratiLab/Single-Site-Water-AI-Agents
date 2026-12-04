import numpy as np
import pytest

from waterpot.coordination_response import BAR, TEMPS, VOLUMES, estimate, local_values, proposal
from waterpot.symbolic_execution import compile_symbolic_form


def test_exact_thermodynamic_derivatives_and_overlap():
    anchor = {"alpha":.00016,"kappa":.00004,"slope":4.,"pressure":2.,"target":.000257}
    v = VOLUMES - VOLUMES[1]
    pressure = 7 + .25 * (TEMPS - TEMPS[1])
    # Prescribe a constant bulk-modulus shift of 500 bar and temperature slope +0.25 bar/K.
    free = (-pressure[:,None]*v + .5*500/VOLUMES[1]*v**2)/BAR + 100.
    result = estimate(np.repeat(free[:,:,None],80,axis=2),anchor)
    assert result["pressure_bar"] == pytest.approx(9.)
    assert result["slope_bar_K"] == pytest.approx(4.25)
    assert result["alpha_K_inverse"] == pytest.approx(4.25/25500)
    assert result["minimum_ess_fraction"] == pytest.approx(1.)


def test_periodic_feature_matches_executable_symbolic_energy():
    parent = {"id":"a"*64,"coefficients":{"K2":-2.7},"bounds":{"K2":[-4.,-1.]}}
    box = np.full(3,20.)
    xyz = np.array([[.1,4.,3.],[19.1,4.,3.],[10.,10.,10.]])
    centers, width, a, rd = [2.1,2.55], .5, .25, 5.49
    spec = {"centers":centers,"width":width,"amplitude":a}
    candidate = proposal(parent,spec)
    coeff = candidate["coefficients"]
    compiled = compile_symbolic_form(candidate["symbolic_form"],parameters=set(coeff))
    def site(n):
        return compiled.evaluate_correction(r=0.,coordination=n,cos_theta=0.,coefficients=coeff).value
    assert site(0) == pytest.approx(0.,abs=1e-14)
    n = (1.-1./rd**2)**3
    values = local_values(xyz,box,rd,centers,[width])
    assert a*(values[0]-values[1]) == pytest.approx(2*site(n))
