# c35 Tier B v2 counterfactual rescore

Protocol v2 removes the generic pressure half-width check and retains the explicit
pressure standard-error limits (15 bar ordinary, 10 bar finalist). No MD was run,
the registry was opened read-only, and the signed v1 evaluations remain unchanged.

The canonical JSON record is
`reports/c35-tier-b-v2-counterfactual-rescore-v1.json`. Its canonical SHA-256,
computed with the `report_sha256` field omitted, is
`79e9d99f5f40093ad0d958b982ff3f0807dc64a34c108a83541d5f05b74da27f`.

## Results

| Evaluation | Original | v2 adaptive | v2 status | Accuracy failures | Precision failures |
|---|---|---|---|---|---|
| `786c9e...` | inconclusive | complete | inconclusive | expansion | expansion:uncertainty |
| `0eed4e...` | inconclusive | complete | inconclusive | pressure, expansion | expansion:uncertainty |
| `67306b...` | inconclusive | complete | inconclusive | pressure, expansion | expansion:uncertainty |

All three evaluations clear adaptive pressure precision under v2 and reach aggregate
analysis. All three remain counterfactually inconclusive because thermal-expansion
precision fails. The leader `786c9e...` has expansion as its sole accuracy failure;
`0eed4e...` and `67306b...` fail pressure and expansion accuracy.

These diagnostic counterfactuals do not replace signed v1 outcomes, change campaign
counts, or unlock symbolic search.
