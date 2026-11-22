# K2 nominee 886c4b43: Tier 0 and Tier A checkpoint

**Status: tier-a-complete-paused; all gates pass after the baseline fix.** The
original evaluation recorded `passed: false` on `tier_a_status` (commit `d403fe3`);
that failure came from an evaluator bug, fixed in `6133d1c`, and the stored states
were re-scored without new MD. No confirmation MD was started.
New MD: 155 ps. Candidate frozen in `9f8920c` under
[deviation 1](../protocols/c35-tail-restoring-k2-v1-deviation-1.json).

| Coefficient | Parent | Nominee |
|---|---:|---:|
| `radial_tail` | −0.00237 | 0.03969 |
| `l0` (kJ/mol) | 599.013 | 597.548 |
| `K2` (kJ/mol) | −2.766 | −2.693 |

## Tier 0

All 15 checks passed ([record](c35-tail-restoring-k2-v1-tier0.json)).

## Tier A (five states, 20 ps production, matched seed)

| Property | Matched parent control | Nominee | Archive prediction (replica mean) |
|---|---:|---:|---:|
| Pressure (bar) | 58.4 | −31.7 | −1.8 |
| Compressibility (10⁻⁶ bar⁻¹) | 36.2 | 43.9 | 47.2 |
| Expansion (10⁻⁶ K⁻¹) | −211.7 | 791.4 | 238 |
| dP/dT (bar/K) | −5.85 | 18.02 | 5.06 |
| Cohesion (kJ/mol) | 44.28 | 44.51 | 44.58 |
| RDF RMSE | 0.1275 | 0.1287 | 0.127 |
| Tetrahedral order q | 0.7275 | 0.7239 | — |

The paired expansion difference is +1003 × 10⁻⁶ K⁻¹ with a 95% half-width of
1963 × 10⁻⁶, so Tier A says nothing about expansion, as expected for 20 ps windows.

## Gates

| Gate | Result |
|---|:---:|
| `tier_a_status` | fail before the fix; **pass** after (pressure-screen ratio 0.88) |
| No dangerous neighbor builds | pass |
| Cohesion within 43.99 ± 2 | pass |
| RDF RMSE ≤ 0.15 | pass |
| Pressure within 150 bar of control (Δ = −90) | pass |
| Compressibility 0.5–1.5 × control (ratio 1.21) | pass |

The protocol described `tier_a_status` as "mechanics and safety". The evaluator's
status also includes a three-density pressure screen relative to c34 (limit 1.25).
That screen is the only failing Tier A criterion: the nominee scored 2.49, while
the matched parent control scored 2.86 and also fails, as do every earlier
candidate and control. Every mechanics and safety metric passed: no safety
failure, NVE range 1.5 × 10⁻⁴ kJ/mol per bead (limit 2 × 10⁻³), minimum pair
distance 2.25 Å (limit 1.5), temperature 297.8 K, central pressure error 32.7 bar
(limit 75).

## Evaluator bug and re-score

`evaluate_sensitivity` ran its states with the sensitivity seed (351001) but
validated and scored them against the c34 baseline calibrated with the Tier A
seed (35129815): it passed the base protocol to the summary, so the baseline
identity check succeeded against the wrong protocol. The pressure screen therefore
compared unrelated 20 ps trajectories. Exact c34 run with the sensitivity seed
gives a pressure-screen RMSE of 107.6 bar, versus 37.9 bar for the other seed
([matched baseline](c35-sensitivity-c34-baseline-v1.json)).

After the fix, the nominee's ratio is 0.88 and every Tier A criterion passes. Using
the recorded RMSEs, the matched parent control would score 1.01 (pass).

Effect on earlier campaigns, from their recorded pressure-screen RMSEs: bounded
symbolic −5/0/+5 become 1.38/1.01/1.59; orthogonal −40/0/+40 become 1.07/1.01/0.58;
the coordination candidate becomes 0.79. None of those campaigns' decisions
changes: their selections used the regression gates, and the coordination
candidate also failed pressure, compressibility and resolution.
