# Shell-angle archive screen

**Outcome: no nominee.** None of the 72 frozen trials (3 arms × 24 amplitudes)
met the eligibility rules on fit replicas 0 and 1. No holdout evaluation, plugin
work or MD was performed. Replica 2 remains unused.

Protocol: [c35-shell-angle-screen-v1](../protocols/c35-shell-angle-screen-v1.json)
(frozen in commit `1c4a4eb`). Decisions: [decision record](c35-shell-angle-screen-decisions-v1.md).
Selection SHA-256 `baf2fe68…`; screen SHA-256 `e0d59751…`.

## Implementation check

Raising the parent l0 by 10 kJ/mol in LAMMPS was compared with the numpy angular
invariant on one replica-0 frame per state. Maximum errors were
1.2 × 10⁻¹⁰ kJ/mol per box in energy and 8.4 × 10⁻⁵ bar in pressure, inside the
frozen tolerances ([validation](c35-shell-angle-screen-v1-validation.json)).

## What the archive shows

The shell count does track temperature: at the central density the mean per-site
count rises from 1.405 at 288 K to 1.446 at 298 K and 1.491 at 308 K (about 6%).

Small-amplitude responses on the fit replicas, per unit amplitude, with 95%
block-bootstrap intervals (post-hoc diagnostic,
[JSON](c35-shell-angle-screen-v1-response-diagnostic.json)):

| Arm | Replica | Free-energy dP/da (bar) | Free-energy d(dP/dT)/da (bar/K) | Virial d(dP/dT)/da (bar/K) | Ambient pressure change per +1 bar/K (free energy) |
|---|---|---:|---:|---:|---:|
| Linear shell | 0 | 3059 [2666, 3457] | −16.1 [−40.9, 9.3] | 97.9 [−98.9, 284.0] | −190 bar |
| Linear shell | 1 | 3404 [3070, 3724] | −30.6 [−56.5, −4.1] | −12.2 [−168.4, 153.4] | −111 bar |
| Saturating shell | 0 | 1711 [1495, 1929] | −10.4 [−23.1, 2.6] | 30.2 [−68.2, 124.8] | −165 bar |
| Saturating shell | 1 | 1848 [1676, 2018] | −20.1 [−33.9, −6.8] | −14.6 [−91.4, 71.0] | −92 bar |
| Shell × angle | 0 | 132 [120, 144] | −0.47 [−1.25, 0.31] | 3.5 [−2.7, 9.3] | −282 bar |
| Shell × angle | 1 | 144 [132, 155] | −0.94 [−1.76, −0.09] | −1.1 [−5.6, 3.7] | −153 bar |

Three findings:

1. **The slope gain costs too much ambient pressure.** The free-energy estimator
   says a negative amplitude (favoring an occupied gap) raises dP/dT. But every
   arm lowers ambient pressure by roughly 90–280 bar per +1 bar/K gained. The
   needed +0.8 to +1.6 bar/K would cost on the order of 70–450 bar, against a
   ±50 bar gate. Small amplitudes that stay inside the gate give too little slope.
2. **Coupling to the angle term buys nothing measurable.** Per bar of pressure
   cost, shell × angle is no better than shell occupancy alone, and the
   saturating arm behaves like a rescaled linear arm. On this evidence the shell
   effect is essentially a pair-potential effect. All three arms point in nearly
   the same direction in (pressure, slope) space, so combining them cannot cancel
   the pressure shift without also cancelling the slope gain.
3. **The virial estimator cannot resolve the slope with the stored frames.** Its
   slope intervals are 5–10 times wider than the free-energy intervals and
   straddle zero in every arm. The sign-agreement rule therefore cannot be met
   with 80 restarts per run, whatever the true effect. The pressure response
   itself is resolved and agrees in sign between estimators.

## Implication

Raising the slope through shell occupancy needs a second, pressure-restoring term
whose own effect on the slope is small or favorable. Neither this screen nor the
earlier coordination screens identified such a term. Any continuation needs a new
explicit decision.
