# c35 signed-response surrogate v2 experiment

This is an **unauthorized offline experiment**. It cannot register candidates,
schedule MD, or advise the coefficient campaign until a new prospective batch
validates the already-frozen model.

## Nested grouped validation

- Rows: 2253
- Outer folds: 4
- Selected/nearest-neighbor gate MAE ratio: 0.5462
- Selected worst-gate Spearman: 0.9352
- Exploratory bars: pass

- Cross-validated predicted passes: 0 of 3 actual
- Actual passes recovered in predicted top 25: 0

## Exploratory checks

- `gate_mae_improvement`: pass
- `worst_gate_ranking`: pass
- `signed_pressure_ranking`: pass

## Full-data property-specific selections

- `pressure_residual_low_scaled`: `quadratic_ridge` (stable)
- `pressure_residual_central_scaled`: `hist_gradient_boosting` (unstable; outer majority `quadratic_ridge`)
- `pressure_residual_high_scaled`: `hist_gradient_boosting` (unstable; outer majority `quadratic_ridge`)
- `cohesion_signed_relative_scaled`: `quadratic_ridge` (stable)
- `rdf_log_gate_ratio`: `hist_gradient_boosting` (stable)
- `nve_log_gate_ratio`: `quadratic_ridge` (stable)
- `minimum_distance_log_gate_ratio`: `quadratic_ridge` (stable)

## Identity

- Dataset: `8583790052fe0ab69d1cd2d4042fb37735a67da5d28f70805be757caff447ab0`
- Configuration: `fa2f89d1aa184daef13e74da317440c2cdb8e4bd640ac6221b72235539943554`
- Model: `aa06ece8f29bf0f2a5ee073204d6feaccbc74f1f29b530e807c2f5ccd936f760`
- Implementation: `24239d997345b4f073a1c0752e1f2fdd24aaeeea3f5c268d1b1ed3128faa0c60`

## Interpretation

Nested cross-validation can indicate whether signed targets and
property-specific learners are promising on existing evidence. Because
the architecture was designed after v1's locked result was exposed, it
cannot supply final authorization. A prospectively frozen validation
batch is still required. The zero feasible predictions and poor recovery
of the three rare passing rows are explicit blockers despite strong global
ranking.
