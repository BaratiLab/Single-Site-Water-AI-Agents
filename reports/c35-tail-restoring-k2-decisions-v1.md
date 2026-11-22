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
