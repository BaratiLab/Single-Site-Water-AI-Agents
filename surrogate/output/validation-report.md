# c35 Tier A diagnostic surrogate

The held-out validation verdict is **rejected** for Tier A candidate advice.
The model is not authorized to register candidates, schedule MD, change gates,
or predict thermal expansion.

## Identity

- Dataset SHA-256: `62ac4b6e3c2b2bd583d20e42c6677961f1e994b16c611591a86c5c239960bef1`
- Configuration SHA-256: `8fda20f682b726e906fe7ab7a67b3293362289a2053c198ec2415739553e14be`
- Model SHA-256: `03cdd40a0be6016ca7302cb7e88dc51bfe192de95cdc5ea4bc51cd53b3750244`

## Locked test

- Development rows: 1869
- Locked rows: 384
- Primary mean absolute error: 0.354352
- Primary/best-baseline MAE ratio: 0.992454
- Worst-gate Spearman correlation: 0.633613
- Calibrated interval coverage: 0.943142

## Acceptance checks

- `mae_improvement`: fail
- `worst_gate_ranking`: fail
- `interval_coverage`: pass

## Scope

Predictions are continuous log gate ratios: zero is the frozen boundary,
negative values predict a pass, and positive values predict a failure.
Every proposed vector would still require real Tier 0 and Tier A evaluation.
No campaign state was changed by this diagnostic.
