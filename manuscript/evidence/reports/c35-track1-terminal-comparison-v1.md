# C35 Track 1 terminal four-model comparison

Track 1 finished at the frozen 2,000 ps ceiling for every EOS replica.
All 864 registered runs completed and all 864 terminal analyses are present.
No signed candidate evaluation was modified, and this isolated benchmark does
not count toward coefficient Tier B or symbolic unlock.

The canonical JSON record is
`reports/c35-track1-terminal-comparison-v1.json`. Its canonical SHA-256,
computed with the `report_sha256` field omitted, is
`338f72b83f47261e433e9491e99d30d8ce5421dfd521b9367e44ccaacae79484`.

## Terminal uncertainty result

The common expansion 95% half-width limit was `0.00001929655725 K^-1`.
The three candidates passed every replica-level gate but reached the aggregate
precision ceiling. ML-BOP also retained a central-state pressure replica
compatibility failure (`z = 3.275 > 3`).

| Model | Replica result | Expansion half-width | Terminal reason |
|---|---|---:|---|
| `786c9e00` | complete | 0.00002696 | aggregate-expansion-ceiling |
| `0eed4e87` | complete | 0.00002173 | aggregate-expansion-ceiling |
| `67306bca` | complete | 0.00002242 | aggregate-expansion-ceiling |
| `mlbop` | inconclusive | 0.00002955 | replica-level-ceiling |

All four expansion confidence intervals remain below the accuracy floor, so
additional sampling is not expected to rescue the present coefficient forms.

## Combined mandatory properties

EOS values below are the terminal fresh-seed Track 1 estimates. Density,
cohesion, and RDF are the frozen matched non-EOS estimates. Values are mean
+/- 95% half-width.

| Property | 786c9e00 | 0eed4e87 | 67306bca | ML-BOP |
|---|---:|---:|---:|---:|
| Pressure (bar) | -1.757 +/- 4.534 | 54.457 +/- 4.146 | 51.887 +/- 3.877 | 38.759 +/- 5.104 |
| Compressibility (1e-5/bar) | 4.717 +/- 0.062 | 4.826 +/- 0.064 | 4.743 +/- 0.058 | 5.319 +/- 0.076 |
| Expansion (1e-4/K) | 1.820 +/- 0.270 | 1.903 +/- 0.217 | 1.906 +/- 0.224 | 1.809 +/- 0.295 |
| dP/dT (bar/K) | 3.858 +/- 0.580 | 3.944 +/- 0.452 | 4.018 +/- 0.470 | 3.401 +/- 0.552 |
| Density (g/cm3) | 0.997414 +/- 0.001181 | 0.995624 +/- 0.001414 | 0.995481 +/- 0.000997 | 0.995136 +/- 0.000784 |
| Cohesion (kJ/mol) | 44.397 +/- 0.009 | 44.040 +/- 0.009 | 44.041 +/- 0.009 | 37.919 +/- 0.012 |
| RDF RMSE | 0.126450 +/- 0.000976 | 0.127864 +/- 0.000981 | 0.126361 +/- 0.001626 | 0.278944 +/- 0.001129 |

| Model | Central accuracy failures |
|---|---|
| `786c9e00` | expansion_K_inverse |
| `0eed4e87` | pressure_bar, expansion_K_inverse |
| `67306bca` | pressure_bar, expansion_K_inverse |
| `mlbop` | compressibility_bar_inverse, expansion_K_inverse, cohesion_kJ_mol, rdf_rmse |

## Tradeoff ranking

The descriptive score is the mean absolute central error divided by each
mandatory tolerance. Lower is better.

| Rank | Model | Score | Diagnostic probability of rank 1 |
|---:|---|---:|---:|
| 1 | `786c9e00` | 0.6062 | 93.64% |
| 2 | `67306bca` | 0.7442 | 4.62% |
| 3 | `0eed4e87` | 0.7768 | 1.74% |
| 4 | `mlbop` | 1.5468 | 0.00% |

The rank probabilities are only a sensitivity calculation: they use 200,000
independent Gaussian draws and do not represent within-model EOS correlations.
They support ranking stability, not a formal posterior probability.

`786c9e00` centrally Pareto-dominates the tested plain ML-BOP variant across
all seven errors. That dominance is not uncertainty-robust: its probability is
44.4% under the diagnostic independence approximation.

## Publication interpretation

The strongest defensible contribution is a provenance-locked, uncertainty-gated
methods case study showing that evaluator semantics, replica consistency, and a
common stopping rule materially constrain model qualification. The results also
provide a useful negative result: the current coefficient family preserves strong
pressure/density/cohesion/RDF behavior but does not reproduce thermal expansion.

This supports a scoped ambient-state statement about the tested observables. It
does not establish a comprehensive benchmark or general superiority over ML-BOP
across phase behavior, dynamics, interfaces, or transferability.

## Next step

Use this terminal comparison as the frozen baseline for the coordination-dependent
angular-stiffness symbolic hypothesis. Add held-out states and established mW-family
baselines before making a new-potential accuracy claim. New replica batches require
separate approval and should be used only if exact rank precision is necessary.
