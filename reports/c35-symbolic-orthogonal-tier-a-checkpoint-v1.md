# Pressure-orthogonal symbolic Tier A checkpoint

## Outcome

Status: **orthogonal-shape-falsified**. The campaign is paused; Tier B and production were not started.

Checkpoint SHA-256: `78b779f02751c3b49b91389e6ebcf4d0fe0620381a216e69a28aaabc0126c24d`. New integrated MD: `310.0 ps`.

## Method

A complete degree-1 through degree-4 Hermite–Gaussian coordination basis was evaluated on all 27 locked parent endpoints. The selected linear combination was constrained to have zero mean ambient pressure response and zero ambient density-slope response, then maximized for temperature-slope response. The full Tier-0 suite was run at both ±40 extrema before live MD. Tier A used the frozen five-state sensitivity protocol and reused the prior identical matched-seed zero control.

## Tier A estimates

| amplitude | pressure (bar) | kappa (bar^-1) | alpha (K^-1) | dP/dT (bar/K) | cohesion (kJ/mol) | RDF RMSE |
|---:|---:|---:|---:|---:|---:|---:|
| -40 | -19.886 | 4.7162257e-05 | -5.0157714e-05 | -1.064 | 44.339 | 0.1281 |
| +0 | 58.377 | 3.6216893e-05 | -0.00021170633 | -5.846 | 44.283 | 0.1275 |
| +40 | 36.754 | 5.2140917e-05 | 0.00047586233 | 9.126 | 44.384 | 0.1303 |

## Sign assessments

- `-40`: improvement `0.00016154862 K^-1`; paired 95% half-width `0.0010874146 K^-1`; new gate failures `none`; failed checks `improvement_exceeds_95_percent_difference_uncertainty`.
- `+40`: improvement `0.00025041886 K^-1`; paired 95% half-width `0.0012776732 K^-1`; new gate failures `compressibility`; failed checks `improvement_exceeds_95_percent_difference_uncertainty, no_new_regression_gate_failure`.

No continuation is authorized by this checkpoint.
