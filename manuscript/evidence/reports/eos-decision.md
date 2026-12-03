# c34 frozen EOS decision report

**Status:** review required. Convergence remains locked.

All 29 replicas and all nine states completed the frozen precision gates. No state reached the 2 ns ceiling.

| T (K) | density (g/cm³) | pressure (bar) | production (ps) | max replica z |
|---:|---:|---:|---:|---:|
| 288.15 | 0.98000 | -314.87 ± 7.94 | 1000 | 2.45 |
| 288.15 | 0.99705 | -3.85 ± 8.25 | 1000 | 0.26 |
| 288.15 | 1.01500 | 372.84 ± 7.52 | 1200 | 0.64 |
| 298.15 | 0.98000 | -305.88 ± 8.17 | 800 | 1.06 |
| 298.15 | 0.99705 | 20.67 ± 6.47 | 800 | 1.03 |
| 298.15 | 1.01500 | 441.89 ± 8.36 | 800 | 0.92 |
| 308.15 | 0.98000 | -275.27 ± 8.06 | 800 | 2.21 |
| 308.15 | 0.99705 | 83.36 ± 7.50 | 1000 | 2.30 |
| 308.15 | 1.01500 | 502.12 ± 7.77 | 1000 | 0.30 |

## Pressure adjudication

The direct central pressure is **20.67 ± 6.47 bar**. The global linear intercept is **51.56 bar**, and the overdetermined quadratic intercept is **27.73 bar**.

Historical direct-central sampling/protocol inconsistency is the primary cause; curvature and linear-model bias are real secondary contributors.

Curvature reduces RSS from 3832.85 to 194.44 bar² (descriptive partial F=18.71). The direct-to-fit difference falls from 30.89 bar for the plane to 7.06 bar for the quadratic.

The historical 182.65 bar direct central value is not reproduced. The historical 66.45 bar plane is much closer to the fresh linear result, while fresh curvature explains a secondary portion of the remaining direct-versus-linear difference.

## Physical accuracy

Numerical trustworthiness and physical accuracy are separate. Fresh pressure remains above the 1 bar reference; EOS kappa is close, while alpha and dP/dT are low.

## Qualification limitations

Stage 1 is complete with two user-authorized waivers: Conda/container parity and exclusive-host timing remain unestablished. These waivers are missing evidence, not passes.

## Decision gate

This is an EOS disposition, not the final trust decision. Review and explicitly approve the exact JSON bytes before any convergence job is launched.
