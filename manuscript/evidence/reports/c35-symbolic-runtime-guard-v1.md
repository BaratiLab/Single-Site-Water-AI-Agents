# c35 symbolic runtime-guard verification

This read-only audit tests the proposed coordination-dependent angular term. No campaign candidate was registered and no MD was launched.

## Main analytical result

The weighted angular expression is exactly the existing tetrahedral moment invariant `A_i`. The proposal therefore changes its stiffness to:

```text
L_eff(n) = 599.0125669 + a * (n - 2.5369194)  kJ/mol
```

| a | L_eff(0) | L_eff(16) | zero crossing n |
|---:|---:|---:|---:|
| -40 | 700.489 | 60.489 | 17.512233609734288 |
| -5 | 611.697 | 531.697 | 122.33943281223478 |
| 0 | 599.013 | 599.013 | none |
| 5 | 586.328 | 666.328 | -117.26559393633775 |
| 40 | 497.536 | 1137.536 | -12.438394733837278 |

All tested amplitudes keep the stiffness positive over the declared `0 <= n <= 16` domain. The positive quartic embedding term also preserves a local lower energy bound for every finite amplitude: the potentially negative correction grows cubically with occupancy, while the stabilizer grows quartically.

The full `[-40,+40]` range is not globally certified. At `a=-40`, the stiffness crosses zero at `n=17.512`. The runtime now fails closed above `n=16` and at nonpositive effective stiffness, rather than claiming safety outside the validated domain. Extremely short separations also prevent a universal practical force bound, as in the baseline angular model.

## Static execution

The frozen Tier 0 suite passed at all five amplitudes: -40.0, -5.0, 0.0, 5.0, 40.0. The enhanced triplet and occupancy scans were finite through smooth coordination 15.859. The runtime guard rejected 15 deliberately out-of-domain amplitude/configuration tests. Zero coupling reproduced the non-symbolic backend with maximum energy difference 0.000e+00 kJ/mol and force-vector difference 0.000e+00 kJ/mol/A.

Across deliberately extreme geometries, the peak-force ratios for `a=-5` and `a=+5` were 1.0266 and 1.0394. Large absolute energy/force differences occur only where the baseline itself is already extremely energetic; the full machine-readable report preserves the responsible configurations.

Analytic forces, six-component virials, invariance, cutoffs, normal/stressed configurations, and the existing pair/cluster/coordination/volume scans all passed for `a=-40,-5,0,+5,+40`.

## Execution integration

Symbolic parameter files now use format version 2. The compiled backend accumulates maximum smooth coordination and minimum effective angular stiffness, exposes both through the LAMMPS pair interface, and raises an immediate error when either guard is crossed. Tier 0 and Tier A preserve the values in their evidence; Tier B rejects results that omit them or violate their declared limits. The plugin retains read compatibility with unguarded version-1 symbolic bytecode, but newly materialized symbolic candidates must use the guarded version.

## Decision

The symmetric `-5,+5` pair is statically qualified for sensitivity testing, and the execution guard is now in place. This is not permission to run it: the frozen symbolic-unlock requirements and human gate remain unmet. The full `[-40,+40]` optimization bound remains unapproved until the campaign is eligible and sensitivity evidence demonstrates adequate runtime margins.

Signed evidence and campaign authorization changed: `False`.
