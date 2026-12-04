# Bounded symbolic Tier A checkpoint

## Outcome

The checkpoint is **linear-coupling-falsified**. No amplitude was selected and no coefficient recalibration or Tier B work was started.

Checkpoint SHA-256: `78a723d386e4100e19c0d1f6f8a457845d9cdb664382e5fe221fcb2a19994a5d`. 
Decision SHA-256: `9af46b961ad0c5e579c012a7900dfec0f3fa40480c2257ceb0053231ee51178f`. 
Integrated Tier A time: `465.0 ps`.

## Method

The frozen `786c9e…` coefficient candidate was used as the parent. Only the guarded coordination-dependent angular amplitude changed, at `a = -5, 0, +5`; every existing coefficient remained frozen. Each amplitude first ran the complete Tier 0 mechanics and runtime-guard suite. An enhanced static matrix separately compared `a=0` with the parent backend for exact energy/force parity.

Each amplitude then ran the same five-state, matched-seed sensitivity protocol: 10 ps equilibration plus 20 ps production at each state, with a 5 ps central-state NVE segment (`155 ps` per amplitude, `465 ps` total). Ten aligned production blocks estimated the paired expansion-difference uncertainty. A sign could survive only if it was numerically safe, improved expansion by at least `9.648e-6 K^-1`, exceeded its paired 95% difference half-width, moved `dP/dT` upward, and introduced no failure in pressure, compressibility, cohesion, or RDF relative to the protected frozen-parent gates.

## Tier 0

All three amplitudes passed invariance, analytic-force, six-component virial, cutoff, short-range, configuration, coordination, and runtime-guard checks. Zero coupling had maximum absolute energy and force-vector differences of `0.000e+00 kJ/mol` and `0.000e+00 kJ/mol/A`.

## Tier A central estimates

| a | P (bar) | kappa (bar^-1) | alpha (K^-1) | dP/dT (bar/K) | cohesion (kJ/mol) | RDF RMSE | energy (kJ/mol) | q | max n | min L_eff (kJ/mol) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| -5 | -198.152 | 4.8316009e-05 | 0.00068861889 | 14.252 | 44.387 | 0.1272 | -45.007 | 0.7321 | 3.5532 | 593.931 |
| +0 | 58.377 | 3.6216893e-05 | -0.00021170633 | -5.846 | 44.283 | 0.1275 | -44.883 | 0.7275 | 3.5487 | 599.013 |
| +5 | 167.802 | 3.8134108e-05 | 0.0004750718 | 12.458 | 44.378 | 0.1196 | -44.990 | 0.7306 | 3.5251 | 593.431 |

The short live `a=0` trajectory is the matched control for differences and uncertainty; it does not replace the better-sampled frozen-parent property classification.

## Sign assessments

### `a = -5`

Expansion improvement toward target: `3.7662296e-05 K^-1`. 
Paired 95% difference half-width: `0.0011677572 K^-1`. 
Standardized improvement: `0.0632`. 
New failures among protected parent gates: `pressure`. 
Failed survival checks: `improvement_exceeds_95_percent_difference_uncertainty, no_new_regression_gate_failure`.

### `a = +5`

Expansion improvement toward target: `0.00025120939 K^-1`. 
Paired 95% difference half-width: `0.001084018 K^-1`. 
Standardized improvement: `0.4542`. 
New failures among protected parent gates: `pressure, compressibility`. 
Failed survival checks: `improvement_exceeds_95_percent_difference_uncertainty, no_new_regression_gate_failure`.

## Decision

Neither sign satisfied the complete survival rule. Both changes were larger than the minimum central expansion effect and moved `dP/dT` upward, but neither exceeded its paired 95% uncertainty. Both also produced a clear pressure failure against the protected parent gate. The bounded linear coupling is therefore falsified at Tier A under this protocol. A quadratic term is not authorized automatically.

The campaign is paused. Continuing to calibration, Tier B, or ambient benchmarking requires a new explicit decision.
