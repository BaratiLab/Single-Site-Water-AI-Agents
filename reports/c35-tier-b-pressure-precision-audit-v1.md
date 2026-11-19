# c35 Tier B pressure-precision audit v1

The contradiction is confirmed. Across the three immutable Tier B evaluations,
all 81 EOS pressure replicas satisfy the explicit non-finalist limit of
standard error <= 15 bar. None satisfies the additional implemented limit of
95% half-width <= 15 bar. All 81 would satisfy a 25-bar half-width limit.

The canonical JSON record is
`reports/c35-tier-b-pressure-precision-audit-v1.json`. Its canonical SHA-256,
computed with the `report_sha256` field omitted, is
`bae3b0d3b915025921fd98a7bff09846f51a34662b9c1ebc479c83df9af3a1fe`.

## Source comparison

| Layer | Recorded rule | Audit result |
|---|---|---|
| Frozen specification | Pressure within +/-50 bar with sufficient precision; absolute deviation plus uncertainty margin must fit inside the tolerance | Does not uniquely define a fixed precision half-width |
| Frozen protocol | Pressure SE <= 15 bar; confidence multiplier 1.96; pressure scalar tolerance 30 bar; mandatory pressure tolerance 50 bar | Contains overlapping 15-bar SE, 30-bar scalar, and 50-bar accuracy values without defining their relationship |
| Adaptive evaluator | Half-width <= scalar tolerance / 2 and pressure SE <= 15 bar | Requires half-width <= 15 bar and therefore SE <= 7.653 bar |
| Aggregate evaluator | The same generic half-width and pressure-SE checks | Repeats the overconstraint after aggregation |

If the generic half-tolerance convention was intended to derive from the
mandatory 50-bar pressure tolerance, it would produce a 25-bar half-width.
That is a plausible correction, but the frozen prose does not uniquely mandate
it. A literal acceptance-margin rule instead gives a state-dependent bound:
`half_width <= 50 - abs(mean - target)`.

## Immutable evaluation evidence

| Evaluation | EOS replicas | SE range (bar) | Half-width range (bar) | SE <=15 | HW <=15 | HW <=25 | Signed status |
|---|---:|---:|---:|---:|---:|---:|---|
| `786c9e...` | 27 | 8.430-10.739 | 16.523-21.048 | 27 | 0 | 27 | inconclusive |
| `0eed4e...` | 27 | 8.374-10.191 | 16.414-19.974 | 27 | 0 | 27 | inconclusive |
| `67306b...` | 27 | 8.328-10.896 | 16.323-21.355 | 27 | 0 | 27 | inconclusive |

For each evaluation, the adaptive assessment contains exactly nine failures:
all nine EOS state groups report only `pressure:uncertainty`. Every EOS replica
had reached the 2000 ps production ceiling. The signed metric signatures and
the registered evidence and supervisor artifact hashes were verified.

## Disposition

This audit does not reinterpret the three v1 signed outcomes: they remain
immutable and inconclusive. Any correction must be a new versioned protocol
and evaluator. A subsequent counterfactual rescore should consume the existing
immutable artifacts and must not run MD or overwrite the v1 records.

Step 2 has not started and requires explicit permission.
