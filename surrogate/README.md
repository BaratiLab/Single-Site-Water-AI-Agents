# c35 Tier A surrogate

This directory contains a read-only diagnostic model for the frozen c35
coefficient campaign. It learns six continuous Tier A gate residuals from the
existing eight-dimensional coefficient evidence.

It does **not** predict thermal expansion, register candidates, schedule MD,
change accuracy gates, or access blind data. A separate versioned protocol and
human approval are required before model-suggested vectors can enter the
campaign.
## Model

The primary estimator is a 384-tree `ExtraTreesRegressor`. Each target is the
natural logarithm of its value divided by its frozen gate (with the ratio
inverted for minimum pair distance), so every property passes at values less
than or equal to zero. Individual tree predictions provide an ensemble spread;
grouped out-of-fold residuals conformally scale that spread.

Nearest-neighbor, mean, and quadratic-ridge models are evaluated as baselines.
Generations 9 and 10 are locked before fitting and used only for the final
validation verdict. Development validation holds out complete generation
groups, not random rows.

## Reproduce

From the repository root:

```bash
python -m surrogate.run
python -m pytest surrogate/tests -q
```

The training command writes the dataset identity, validation report, model
manifest, and compressed model to `surrogate/output/`. The registry is opened
with SQLite `mode=ro`.

## Current diagnostic result

The frozen v1 model is **not accepted for candidate advice**. It achieved
calibrated 90% interval coverage, but its mean absolute error was only 0.75%
better than the nearest-neighbor baseline and its worst-gate Spearman
correlation was 0.634 rather than the required 0.8. These criteria were not
changed after observing the result.

The post hoc `output/error-analysis.md` explains the failure without retuning
the model. Pressure-screen ranking is limiting, the tree ensemble is worse than
nearest neighbor for RDF, and the locked set contains no candidates within twice
the worst-property gate. All 2,255 original evidence artifacts retain signed
three-density pressures that a future v2 could use instead of absolute errors.

To inspect one advisory prediction, provide all eight active coefficients:

```bash
python -m surrogate.predict coefficients.json --allow-rejected-diagnostic
```

The explicit flag permits inspection of the rejected model; it does not
authorize candidate advice. The prediction command cannot add the vector to the
campaign.

## Signed-response v2 experiment

`python -m surrogate.v2_run` reconstructs signed pressure residuals at all
three Tier A densities and a signed cohesion residual from the immutable
evidence artifacts. Nested generation-group validation independently selects
Extra Trees, histogram gradient boosting, nearest-neighbor, or quadratic ridge
for each property. Its artifact is always marked unauthorized because v1's test
results were already exposed; only a future prospective batch can validate v2.

## Local trust-region v3 experiment

`python -m surrogate.local_experiment` restricts training to the dense c34
basin and holds out Nelder–Mead iteration bins. It also freezes a 32-point Sobol
validation batch selected geometrically without model ranking. The current v3
fails all exploratory checks, so the batch is unregistered and explicitly marked
do not launch.
