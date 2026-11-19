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

To inspect one advisory prediction, provide all eight active coefficients:

```bash
python -m surrogate.predict coefficients.json --allow-rejected-diagnostic
```

The explicit flag permits inspection of the rejected model; it does not
authorize candidate advice. The prediction command cannot add the vector to the
campaign.
