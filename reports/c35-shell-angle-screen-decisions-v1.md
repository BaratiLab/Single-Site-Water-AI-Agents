# Shell-angle screen: decisions before the screen

Recorded 2026-11-21, before any screen result was computed. The protocol is
[c35-shell-angle-screen-v1](../protocols/c35-shell-angle-screen-v1.json).

## Motivation

The locked c35 parent expands too little (182 vs. 257 × 10⁻⁶ K⁻¹, band 219–296).
At its accepted compressibility the pressure–temperature slope must rise from
3.86 to at least 4.64 bar/K. Earlier corrections acted through the smooth
coordination count, which barely changes with temperature (2.558 at 288 K vs.
2.562 at 308 K at the central density), and produced effects near 10 × 10⁻⁶ K⁻¹.

On the archived central-density configurations, the 4th-to-5th neighbor
distance gap is larger at 288 K than at 308 K by 0.0157 Å (replica 0) and
0.0181 Å (replica 1) after matching sites by smooth coordination. The hard
count of neighbors in 3.2–3.7 Å rises from about 1.79 to about 1.90. The parent
g(r) has its first maximum near 2.85 Å and its first minimum near 3.35–3.40 Å.

## Decisions (approved by the project owner)

1. **Shell window: fixed, 3.2–3.7 Å.** Chosen from the parent g(r) before the
   screen, not tuned on cold–hot differences. Smooth C² window with plateau
   3.3–3.6 Å.
2. **Angular coupling: modulate the whole parent angular penalty.** The shell
   count multiplies the existing A_i. Restricting the coupling to angles that
   involve the interloper is deferred unless the simple form shows promise.
   Note: the parent angular weight is still 30–45% of its 2.9 Å value at
   3.3–3.4 Å, so this arm mixes shell occupancy with the interloper's own angles.
3. **Baseline commit.** Codex-era files were committed as `5c65769` before this
   campaign.

## Additional design choices made with those decisions

- Three arms: linear shell count (pair-equivalent control), saturating shell
  count (many-body, no angles), and shell × angle.
- Both free-energy and virial estimators must agree on the direction of the
  expansion change and both must keep pressure and compressibility in their
  gates. Last campaign's estimators disagreed in sign.
- Rank on replicas 0 and 1, freeze one nominee, then evaluate replica 2.
- A screen gain worth confirming is at least 50 × 10⁻⁶ K⁻¹ in the worst fit
  replica and estimator.
- No plugin work, Tier 0, Tier A, or other MD without a new explicit decision.

## Outcome (appended after the screen)

No nominee; see [screen report](c35-shell-angle-screen-v1.md). The campaign is
paused at `no-nominee`. Replica 2 was not evaluated.
