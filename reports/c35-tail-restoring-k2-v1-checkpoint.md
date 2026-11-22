# K2 nominee 886c4b43: Tier 0 and Tier A checkpoint

**Status: tier-a-complete-paused.** The checkpoint records `passed: false` because
of the `tier_a_status` gate; see below. No confirmation MD was started.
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
| `tier_a_status` | **fail** |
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
(limit 75). The gate was mis-specified when the protocol was written.
