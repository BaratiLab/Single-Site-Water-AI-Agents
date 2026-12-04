# radial_tail + l0 restoring move: archive design and holdout

**Outcome: holdout failed on compressibility; campaign paused.** No MD was run.
Protocol [c35-tail-restoring-v1](../protocols/c35-tail-restoring-v1.json),
frozen in `aee738f`; [decision record](c35-tail-restoring-decisions-v1.md).

## Implementation check

The probe move (`radial_tail` +0.03, `l0` −1.0) was materialized through the
standard candidate path and run in LAMMPS on one replica-0 frame per state. The
numpy energy change agreed within 1.9 × 10⁻¹⁰ kJ/mol per box and the pressure
change within 5.6 × 10⁻⁶ bar ([validation](c35-tail-restoring-v1-validation.json)).

## Design on fit replicas 0 and 1

The +1.2 bar/K target solved exactly, but replica 1 predicted compressibility
49.91 × 10⁻⁶ bar⁻¹, just above the 49.77 gate. The pre-registered fallback to
+1.1 bar/K passed every fit gate and was frozen as the nominee
([design record](c35-tail-restoring-v1-design.json)).

| | `radial_tail` | `l0` (kJ/mol) |
|---|---:|---:|
| Locked parent | −0.00237 | 599.013 |
| Nominee | +0.03001 | 597.960 |

| Fit replica | Pressure (bar) | Compressibility (10⁻⁶ bar⁻¹) | dP/dT (bar/K) | Expansion (10⁻⁶ K⁻¹) | Overlap |
|---|---:|---:|---:|---:|---:|
| 0 | 3.0 | 44.77 | 4.92 | 220.2 | 0.73 |
| 1 | −6.5 | 49.57 | 5.00 | 247.8 | 0.74 |

## Holdout, replica 2

| Quantity | Estimate | Gate | Result |
|---|---:|---|:---:|
| Free-energy pressure | 8.2 bar | 1 ± 50 | pass |
| Free-energy compressibility | 51.87 × 10⁻⁶ bar⁻¹ | 40.72–49.77 | **fail** |
| Free-energy expansion | 232.8 × 10⁻⁶ K⁻¹ (gain +50.8; 95% interval +1 to +74) | gain ≥ 36.71 | pass |
| Free-energy dP/dT | 4.49 bar/K | reported | — |
| Virial pressure | −30.3 bar | 1 ± 50 | pass |
| Virial expansion | 121.2 × 10⁻⁶ K⁻¹ (gain −60.8; 95% interval −247 to +68) | reported only | — |
| Cohesion | 44.17 kJ/mol (95%: 44.15–44.19) | 43.99 ± 2 | pass |
| RDF RMSE | 0.1267 (95%: 0.124–0.130) | ≤ 0.15 | pass |
| Overlap | 0.77 | ≥ 0.35 | pass |

[Holdout record](c35-tail-restoring-v1-holdout.json).

## Reading the result

- The free-energy estimator puts expansion inside the accuracy band in all three
  replicas (220, 248, 233 × 10⁻⁶ K⁻¹) with pressure, cohesion and structure
  preserved.
- Compressibility is the weak point. The predicted change is −2.4, +2.4 and
  +4.7 × 10⁻⁶ bar⁻¹ across the three replicas, so the archive cannot pin it
  down, but two of three replicas end at or above the gate. In replica 2 the
  slope gain was smaller than designed (+0.63 vs. +1.1 bar/K), and the higher
  compressibility carried part of the expansion gain.
- The virial estimator remains too noisy to confirm or refute the expansion
  change, as anticipated in decision 3.
- Replica 2 has now been used. Any revised design can no longer be checked on an
  unused archive replica; fresh MD would be its holdout.
