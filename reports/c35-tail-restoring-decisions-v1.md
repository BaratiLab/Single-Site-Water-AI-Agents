# Tail-restoring move: decisions before the holdout

Recorded 2026-11-22, before replica 2 was evaluated. The protocol is
[c35-tail-restoring-v1](../protocols/c35-tail-restoring-v1.json).

## Origin

The shell-angle screen ([report](c35-shell-angle-screen-v1.md)) found that the
shell term raises dP/dT but lowers ambient pressure. A post-hoc exploration on
fit replicas 0 and 1 then measured nine candidate restoring terms
([exploration record](c35-tail-restoring-exploration-v1.json)). The existing
`radial_tail` coefficient raises dP/dT while raising pressure, so combining it
with a pressure-lowering partner keeps the slope gain. Paired with a small
`l0` reduction, the pressure-neutral net slope response excluded zero in both
fit replicas. Nine terms were examined on the same replicas, so selection bias is
possible; replica 2 was not used and serves as the holdout.

## Decisions (approved by the project owner)

1. **Family: `radial_tail` + `l0`.** Both are existing c35 coefficients inside
   their bounds; no symbolic term or plugin change is needed. The `radial_tail`
   + K1 and `radial_tail` + shell-count alternatives are not pursued.
2. **Target slope increase: +1.2 bar/K.** A compromise between reaching the
   expansion target (+1.6, where one fit replica predicted compressibility just
   outside its gate) and the band edge (+0.8, marginal expansion).
3. **Virial rule changed.** The virial estimator gates ambient pressure only.
   The shell-angle screen showed it cannot resolve the slope from 80 restarts per
   run, so the earlier "both estimators agree on the slope direction" rule is
   dropped for this campaign.

## Additions with those decisions

- Cohesion and RDF are reweighted on the archive at the central state so that
  structure is screened before any MD.
- The campaign pauses after the holdout. Tier 0, Tier A and the nine-state
  confirmation each need a new explicit decision.

## Outcome (appended after the holdout)

The +1.1 bar/K fallback nominee failed the replica-2 compressibility gate
(51.87 vs. 49.77 × 10⁻⁶ bar⁻¹) while passing expansion, pressure, cohesion and
RDF. Status `holdout-failed-paused`; see [report](c35-tail-restoring-v1.md).
