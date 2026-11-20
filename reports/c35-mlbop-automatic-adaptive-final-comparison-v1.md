# C35 ML-BOP automatic adaptive final comparison

The bounded ML-BOP continuation finished automatically with replica-level sampling gates complete. It stopped after round 6, at a maximum of 1.4 ns production for the last unresolved density group, rather than using the authorized 2.0 ns ceiling.

This document summarizes `reports/c35-mlbop-automatic-adaptive-final-comparison-v1.json`. The canonical report SHA-256, computed with the `report_sha256` field omitted, is `146a8c66efcab604410f2f029483bebc8fb4bacdaff647692dcfcbc707e0d81f`.

## Execution and integrity

Rounds 3–6 added 19.8 ns of production without additional equilibration. The active set contracted from 36 jobs at 0.8 and 1.0 ns, to 24 jobs at 1.2 ns, and finally to the three 288.15 K density replicas at 1.4 ns. The terminal 39-job snapshot contains 46.5 ns integrated MD.

All 99 automatic runs and all 99 attempts completed on their first attempt and have analysis artifacts. Verification found no missing objects, hash mismatches, or partial objects among 1,287 referenced artifact records (1,189 unique objects). The automatic result snapshot has raw SHA-256 `db5200bfd6660960cea37d6bc8e575c9df06fbd9624f1139b312f1b12efd0ab5`.

## Common uncertainty result

The comparison applies the same v2 gates to every model: pressure SE at most 15 bar, ESS at least 100, replica compatibility z at most 3, and scalar 95% half-width at most one-half of the property tolerance.

All four models pass the adaptive replica gates. All four fail the aggregate expansion half-width limit of 0.00001929655725 K^-1:

| Model | Integrated MD (ns) | Expansion half-width (K^-1) | Aggregate precision |
|---|---:|---:|---|
| 786c9e00 | 68.1 | 0.000024109 | fail |
| 0eed4e87 | 69.3 | 0.000020820 | fail |
| 67306bca | 68.7 | 0.000023991 | fail |
| ML-BOP | 46.5 | 0.000039740 | fail |

The acceptance gates are identical, but numerical uncertainties and trajectory lengths are not. Thus the tradeoff ranking below is a descriptive central-value comparison, not a precision-complete Tier B verdict.

## Mandatory properties

Values are mean ± standard error.

| Property | Target | 786c9e00 | 0eed4e87 | 67306bca | ML-BOP |
|---|---:|---:|---:|---:|---:|
| Pressure (bar) | 1 | 0.576 ± 2.080 | 50.698 ± 1.937 | 52.423 ± 1.983 | 37.252 ± 2.923 |
| Compressibility (bar^-1) | 4.52463e-5 | 4.68794e-5 ± 3.237e-7 | 4.76025e-5 ± 3.022e-7 | 4.81360e-5 ± 3.300e-7 | 5.32226e-5 ± 5.826e-7 |
| Expansion (K^-1) | 2.57287e-4 | 1.75286e-4 ± 1.230e-5 | 2.19096e-4 ± 1.062e-5 | 1.92918e-4 ± 1.224e-5 | 2.00852e-4 ± 2.028e-5 |
| Pressure-temperature slope (bar/K) | 5.686 | 3.739 ± 0.257 | 4.603 ± 0.221 | 4.008 ± 0.259 | 3.774 ± 0.372 |
| Ambient density (g/cm3) | 0.99705 | 0.997414 ± 0.000602 | 0.995624 ± 0.000721 | 0.995481 ± 0.000509 | 0.995136 ± 0.000400 |
| Cohesion (kJ/mol) | 43.987 | 44.397 ± 0.0048 | 44.040 ± 0.0046 | 44.041 ± 0.0048 | 37.919 ± 0.0060 |
| RDF RMSE | 0 | 0.126450 ± 0.000498 | 0.127864 ± 0.000501 | 0.126361 ± 0.000830 | 0.278944 ± 0.000576 |

ML-BOP's additional structural diagnostics are energy -35.4646 ± 0.0060 kJ/mol-bead, coordination 4.9121 ± 0.0020, and tetrahedral order 0.67234 ± 0.00045. Its density curve is 0.997025 ± 0.000538, 0.995136 ± 0.000400, and 0.993232 ± 0.000364 g/cm3 at 288.15, 298.15, and 308.15 K respectively.

## Tradeoff ranking

Using mean absolute central-value error normalized by each mandatory tolerance, the overall ordering is:

1. `0eed4e87`: 0.6059
2. `786c9e00`: 0.6212
3. `67306bca`: 0.7599
4. ML-BOP: 1.4510

`0eed4e87` leads overall, expansion, slope, and cohesion. `786c9e00` leads pressure, compressibility, and density. `67306bca` has the best RDF RMSE by a very small margin. ML-BOP remains fourth because of its compressibility, cohesion, and RDF errors.

There are no strict Pareto-dominance relations across all seven mandatory central-value errors. ML-BOP is no longer dominated by `786c9e00`: it has lower expansion error than `786c9e00` and `67306bca`, and lower pressure error than `0eed4e87` and `67306bca`. That does not overturn its fourth-place aggregate rank.

## Recommendation

The next scientifically clean step is a fresh-seed, matched aggregate-expansion precision campaign with one target half-width, one ceiling, and one stopping rule for every model. It should not modify the immutable signed evaluations. Prioritize `0eed4e87` as the overall candidate and `786c9e00` as the pressure-density candidate; keep `67306bca` only if its marginal RDF advantage matters. Retain ML-BOP as a reference tradeoff model unless its cohesion and RDF deficits are acceptable for the intended application.

This benchmark remains isolated from coefficient Tier B and symbolic-unlock accounting. No signed candidate evaluation was modified.
