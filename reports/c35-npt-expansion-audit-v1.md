# c35 independent NPT expansion audit

This audit estimates thermal expansion directly from the archived 1-bar NPT
density simulations. It is independent of the NVT pressure-surface calculation
used for the reported EOS expansion.

## Result

The three state means are:

| Temperature | Density (g/cm3) |
|---:|---:|
| 288.15 K | 0.9988668 +/- 0.0003882 |
| 298.15 K | 0.9974135 +/- 0.0006024 |
| 308.15 K | 0.9953862 +/- 0.0004053 |

Using the endpoint slope normalized by the central density gives

```text
alpha_NPT = (1.7448 +/- 0.5515)e-4 K^-1  (95% half-width)
```

The experimental target is `2.5729e-4 K^-1`, and the lowest
zero-uncertainty passing value is `2.1869e-4 K^-1`.

The NPT central estimate is 32.2% low and fails the point-estimate accuracy
criterion. It agrees almost exactly with the independent EOS estimate of
`1.7529e-4 K^-1`; their difference is only 0.026 combined standard errors.

## What this establishes

The independent NPT density response corroborates the direction and magnitude
of the leader's expansion shortfall. All 27 combinations formed from one
replica point estimate at each temperature remain below the passing floor.

However, the NPT uncertainty is wider than the EOS uncertainty. Its nominal 95%
interval is `[1.1933e-4, 2.2963e-4] K^-1`, which overlaps the passing region.
The independent NPT evidence therefore does not by itself prove a formal
failure at the frozen confidence requirement, and its precision gate also does
not pass.

This audit does not alter the signed Tier B `inconclusive` disposition. It
supports treating the expansion deficit as a corroborated leader-specific
problem while retaining the remaining estimator and symbolic static-bound
audits.
