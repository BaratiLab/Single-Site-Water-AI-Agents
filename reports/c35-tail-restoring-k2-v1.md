# Compressibility-held tail + K2 move: archive design

**Outcome: no nominee; campaign paused before Tier 0.** No MD was run.
Protocol [c35-tail-restoring-k2-v1](../protocols/c35-tail-restoring-k2-v1.json),
frozen in `0a49b3f`; [decision record](c35-tail-restoring-k2-decisions-v1.md);
[design record](c35-tail-restoring-k2-v1-design.json).

## Implementation check

A probe move (`radial_tail` +0.03, `l0` −1.0, `K2` +0.1) materialized through the
standard candidate path agreed with LAMMPS within 2.0 × 10⁻¹⁰ kJ/mol per box and
1.1 × 10⁻⁵ bar ([validation](c35-tail-restoring-k2-v1-validation.json)).

## Design

The three equations (replica-mean pressure, dP/dT and compressibility) solved
exactly at every slope target. Each attempt failed only because replica 2's
predicted compressibility exceeded the 49.77 × 10⁻⁶ bar⁻¹ gate:

| Slope target (bar/K) | `radial_tail` | `l0` | `K2` | Compressibility per replica (10⁻⁶ bar⁻¹) | Expansion per replica (10⁻⁶ K⁻¹) |
|---:|---:|---:|---:|---|---|
| +1.2 | 0.0397 | 597.55 | −2.693 | 42.2 / 48.6 / **50.8** | 221 / 258 / 234 |
| +1.0 | 0.0327 | 597.80 | −2.707 | 43.1 / 48.1 / **50.4** | 215 / 245 / 226 |
| +0.8 | 0.0258 | 598.04 | −2.720 | 44.0 / 47.7 / **49.8** | 209 / 232 / 218 |

In every attempt, pressure (−13 to +9 bar), cohesion (44.50–44.60 kJ/mol),
RDF RMSE (0.126–0.128) and overlap (≥ 0.57) passed in all replicas, and the
replica-mean compressibility equalled the parent's 47.17 by construction.

## Reading the result

The failure reflects archive noise in compressibility, not the size of the move.
The predicted compressibility differs by about 8 × 10⁻⁶ bar⁻¹ between replicas at
the same coefficients, a standard error of about 2.5 × 10⁻⁶ on the mean. That is
comparable to the 2.6 × 10⁻⁶ gap between the parent and the upper gate. A rule
requiring every replica inside the gate therefore rejects almost any
non-trivial move, even one whose mean sits at the parent value. The parent's own
MD compressibility is 47.17 ± 0.6 × 10⁻⁶, so live MD can measure what the
archive cannot. This gate was set before checking the replica spread; that was a
protocol-design error.
