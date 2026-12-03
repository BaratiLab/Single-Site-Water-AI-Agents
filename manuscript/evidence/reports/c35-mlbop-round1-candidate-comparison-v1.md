# ML-BOP round-1 comparison with the three candidates

The first ML-BOP extension round completed cleanly: 39/39 jobs, one attempt
each, 7.8 ns additional production, no additional equilibration, and zero
dangerous neighbor builds. ML-BOP now has 400 ps production per replica.

The canonical JSON report is
`reports/c35-mlbop-round1-candidate-comparison-v1.json`. Its canonical SHA-256,
computed with `report_sha256` omitted, is
`dbe104031b7101df9b9741a4a290645ed28d6c4be5405bf3c02c6bdf3733cbcb`.

## Sampling uncertainty

All models are judged with the same v2 gates: pressure SE at most 15 bar, ESS
at least 100, replica compatibility z at most 3, and scalar 95% half-width no
larger than half the relevant tolerance.

The three candidates pass their replica-level adaptive gates under the v2
diagnostic rescore, although all remain aggregate-precision-limited on thermal
expansion. ML-BOP is not yet sampling-matched: all 27 EOS replicas have
pressure SE between 19.49 and 33.64 bar, and all nine density replicas have ESS
between 59.85 and 91.76 with excessive half-widths. Its three structure
replicas now pass.

## Provisional tradeoffs

Using mean absolute target error normalized by each mandatory tolerance:

1. `0eed4e87…` — best overall and thermodynamic score; best expansion,
   pressure-temperature slope, and cohesion balance.
2. `786c9e00…` — nearly tied overall; strongest pressure, compressibility, and
   ambient-density balance.
3. `67306bca…` — best RDF RMSE by a very small margin, but weaker aggregate
   thermodynamics.
4. ML-BOP — Pareto-dominated by `786c9e00…` on all seven mandatory point-error
   dimensions; its largest deficits are cohesion and RDF RMSE.

This ranking is provisional because ML-BOP has not passed the common sampling
gates. The clean next action is to extend only its 27 EOS and nine density
replicas to 600 ps, adding 7.2 ns. No further structure MD is indicated.

The signed candidate records remain unchanged; the v2 comparison is
diagnostic only.
