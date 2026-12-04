# K2 nominee nine-state confirmation: unresolved

Protocol [c35-k2-confirmation-v1](../protocols/c35-k2-confirmation-v1.json), frozen in
`6da21ba` before any MD. Full record: [c35-k2-confirmation-v1.json](c35-k2-confirmation-v1.json).

## Run

27 NVT jobs (9 states × 3 fresh-seed replicas, base seed 35500000), each with
100 ps equilibration plus 2000 ps production: 56,700 ps in total. All 27 completed on
the first attempt with 16 concurrent workers, at a median of 0.73 ps/s. A 16-job scaling
smoke passed first ([smoke](c35-k2-confirmation-v1-smoke.json): median 0.714 ps/s).
There was no extension, as frozen.

## Result (candidate 886c4b43 vs. locked parent 786c9e00)

| Property | Candidate | Parent | Difference (95%) | Gate |
|---|---|---|---|---|
| Expansion (10⁻⁶ K⁻¹) | 199.0 ± 12.3 | 182.0 ± 13.8 | +17.0 (−19.1, +53.1) | 218.7–295.9: **both fail** |
| dP/dT (bar/K) | 4.29 ± 0.26 | 3.86 ± 0.30 | +0.43 (−0.34, +1.20) | pass / pass |
| Compressibility (10⁻⁶ bar⁻¹) | 46.39 ± 0.30 | 47.17 ± 0.32 | −0.78 (−1.64, +0.07) | pass / pass |
| Pressure (bar) | +2.28 ± 2.02 | −1.76 ± 2.31 | +4.0 (−2.0, +10.1) | pass / pass |
| Ambient density, EOS-derived (g/cm³) | 0.99699 | 0.99718 | −0.00019 | pass / pass |
| Cohesion (kJ/mol) | 44.489 | 44.360 | +0.129 | pass / pass |
| RDF RMSE | 0.1215 | 0.1252 | −0.0037 | pass / pass |

All values are mean ± SE. Difference SEs are combined in quadrature from independent arms.

**Classification: unresolved.** The expansion-difference interval includes zero.
No protected property regressed, and the candidate passes every gate except
expansion, as the parent does.

## Checks

- **Parent parity:** the comparison estimator applied to the parent's stored Track 1
  analyses reproduces the terminal report exactly, for all four EOS properties.
- **Structure offset:** the parent structure pass gives cohesion 44.36 and RDF 0.1252,
  against frozen benchmark values of 44.40 and 0.1265.
- **Replica gates:** both arms pass every replica-level gate. Both stop with
  "aggregate-expansion-ceiling": the expansion half-width (24.0 × 10⁻⁶ for the
  candidate) is above the 19.3 × 10⁻⁶ precision target at 2 ns.

## What it means

- **The archive design overpredicted the effect.** It predicted an expansion of about
  238 × 10⁻⁶ and a dP/dT gain of +1.2 bar/K. The live run measured 199 ± 12 and
  +0.43 ± 0.39. The predicted expansion is about 3 candidate SEs above the measurement.
- **Compressibility was not held at the parent value.** It came out 0.8 × 10⁻⁶ lower,
  which is marginal but still inside the gate. Because α = κ·dP/dT, this lower κ partly
  offset the slope gain.
- **The move is safe.** Pressure, density, cohesion and structure all stay within
  their gates, and RDF is slightly better.

## Next option (needs a decision)

The pre-registered next option is to extend the six outer-temperature states to 4 ns.
On its own this is unlikely to resolve the difference:
- The parent arm's SE (13.8) is fixed.
- Halving the candidate variance brings the combined SE only from 18.4 to about 16.3.
- That needs a true difference of about 32 × 10⁻⁶ to clear zero, and the measured
  difference is 17.

Even if confirmed, a 17 × 10⁻⁶ gain would leave expansion below the band
(lower edge 218.7). Paused.
