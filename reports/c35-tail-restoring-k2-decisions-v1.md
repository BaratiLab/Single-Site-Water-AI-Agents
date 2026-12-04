# Compressibility-held tail move (K2): decisions

Recorded 2026-11-22, before the K2 design was computed. The protocol is
[c35-tail-restoring-k2-v1](../protocols/c35-tail-restoring-k2-v1.json).

## Origin

The `radial_tail` + `l0` nominee of [c35-tail-restoring-v1](c35-tail-restoring-v1.md)
put predicted expansion inside the accuracy band in all three archive replicas
and preserved pressure, cohesion and RDF, but failed the replica-2 compressibility
gate (51.87 vs. 49.77 × 10⁻⁶ bar⁻¹). In the exploration record, `K2` moves
compressibility strongly with little effect on pressure or dP/dT.

## Decisions (approved by the project owner)

1. **Add `K2` as a third existing coefficient** to hold compressibility at the
   locked parent value while keeping pressure neutral and raising dP/dT.
2. **Proceed to live tests:** archive design, then Tier 0 and the five-state
   Tier A (155 ps), then pause. The nine-state confirmation needs a new decision.

## Choices made with those decisions

- The design uses all three archive replicas. Replica 2 was spent by the
  predecessor holdout, so live MD is the independent test, not the archive.
- The slope target and fallback are carried over from the predecessor
  (+1.2 bar/K, stepping down by 0.1 to 0.8).
- Compressibility is held at the locked parent value (47.17 × 10⁻⁶ bar⁻¹), not the
  gate center, to preserve what the parent already gets right.
- Tier A gates only stability, cohesion, RDF and gross EOS changes. Expansion is
  reported but not gated, because 20 ps windows cannot resolve it.

## Outcome (appended after the design)

No nominee: replica 2's predicted compressibility exceeded the gate at every
slope target (49.8–50.8 vs. 49.77), while replica-mean compressibility was held
at the parent value. Tier 0 and Tier A were not run. See
[report](c35-tail-restoring-k2-v1.md).

## Deviation 1 (approved after the no-nominee result)

The design compressibility gate is applied to the replica mean instead of each
replica ([deviation record](../protocols/c35-tail-restoring-k2-v1-deviation-1.json)).
This was decided with knowledge of the result. Live MD, not the archive, is the
independent test of compressibility. All other gates are unchanged.

## Tier A outcome (appended)

Tier 0 passed. Tier A passed every gate except `tier_a_status`, which is driven
by a pressure screen that the matched parent control also fails. See
[checkpoint](c35-tail-restoring-k2-v1-checkpoint.md). Paused before confirmation.

## Evaluator fix and re-score (appended)

The `tier_a_status` failure was an evaluator bug (unmatched c34 baseline seed),
fixed in `6133d1c`. Re-scored from the stored states without new MD, the nominee
passes every Tier 0 and Tier A gate. Paused before confirmation.

## Confirmation decision (appended 2026-11-22, before any confirmation MD)

The project owner approved the nine-state confirmation of nominee `886c4b43`
with up to 16 concurrent workers. The run is frozen in
[c35-k2-confirmation-v1](../protocols/c35-k2-confirmation-v1.json), with its
[execution](../protocols/c35-k2-confirmation-execution-v1.json),
[seed](../protocols/c35-k2-confirmation-seeds-v1.json) and
[authorization](../protocols/c35-k2-confirmation-active-v1.json) records.

- Design: 9 NVT states × 3 fresh-seed replicas (base 35500000), 100 ps equilibration
  plus 2000 ps production, 56,700 ps total, with no adaptive extension.
- Comparison arm: the parent's Track 1 terminal values, hash-verified and not rerun.
  The difference SE is computed in quadrature.
- Ambient density is EOS-derived (where the fit gives 1 bar at 298.15 K) for both arms,
  because NVT runs cannot measure it directly. Cohesion and RDF come from `run 0` on the
  central-state restarts of both arms, using the same code.
- Concurrency: 16 workers if a 16-job, 20 ps scaling smoke keeps the median speed at
  or above 70% of 0.73 ps/s. Otherwise 8.
- Outcome classes: confirmed, improved-not-confirmed, unresolved or regression. The
  run pauses after the report in every case.

## Confirmation outcome (appended)

**Unresolved.** Expansion is 199 ± 12 × 10⁻⁶ K⁻¹ against the parent's 182 ± 14.
The difference is +17, with a 95% interval of (−19, +53). No protected property
regressed, and the candidate stays below the expansion band. The archive prediction
of about 238 was too high: the measured dP/dT gain was +0.43 bar/K against the
designed +1.2. See [report](c35-k2-confirmation-v1.md). Paused. Any extension or new
direction needs a new decision.
