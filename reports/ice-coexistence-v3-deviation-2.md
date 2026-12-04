# Ice–liquid benchmark v3

**Uncertainty.** Mean ± one standard error across independent replicas for production quantities. Use propagated one standard error for derived thermodynamic quantities and density ratios. Label the melting range as a deterministic grid bracket. Smoke point values have one seed and no SE.

**Status.** production complete with deviation 2. Analysis commit `2cf8f48498f11f13ace30a4ee05b30b58ef60780`. Worker cap 2 with 10 reserved for lineage.

48 job chains or bulk jobs finished, with 0 failures. Integrated 60.220 ns in 2.13 hours.

Estimated first round 70 integrations, up to 94 with tie-breaks. Planning estimate 5.9 hours at 16 workers with 1 ns slabs and no tie-breaks.

mW interpretation gate passed. C36 interpretation is withheld until the gate passes.

| Model | Tm interval (K) | ΔH (kJ/mol) | ΔS (J/mol K) | ΔV (cm³/mol) | dTm/dP (K/bar) | Ice density at 273.15 K (g/cm³) | Ice/liquid density ratio |
|---|---|---|---|---|---|---|---|
| c36 | [292.5, 295] | 5.3549 ± 0.0035 | 18.229 ± 0.012 | -1.6105 ± 0.013 | -0.0088347 ± 6.8e-05 | 0.91579 ± 1.9e-05 | 0.91598 ± 0.00048 |
| c35 | — | — | — | — | — | 0.91682 ± 8.5e-06 | 0.91684 ± 0.00067 |
| mW | [274, 282] | 5.279 ± 0.0017 | 19.224 ± 0.0064 | -0.41961 ± 0.0021 | -0.0021827 ± 1e-05 | 0.97889 ± 2.4e-05 | 0.97712 ± 0.00017 |
| ML-mW | — | — | — | — | — | 0.92883 ± 8.9e-06 | 0.93058 ± 7.2e-05 |
| ML-BOP | — | — | — | — | — | 0.92942 ± 3.6e-05 | 0.93198 ± 0.00039 |

## Coarse and refinement outcomes

| Model | Temperature (K) | Replica outcomes | State vote |
|---|---:|---|---|
| mW | 270 | 0 growth, 1 growth | growth |
| mW | 274 | 0 unresolved, 1 growth, 2 growth | growth |
| mW | 278 | 0 melt, 1 unresolved, 2 unresolved | unresolved |
| mW | 282 | 0 melt, 1 melt | melt |
| c36 | 285 | 0 growth, 1 growth | growth |
| c36 | 290 | 0 growth, 1 unresolved, 2 growth | growth |
| c36 | 292.5 | 0 unresolved, 1 growth, 2 growth | growth |
| c36 | 295 | 0 melt, 1 melt | melt |
| c36 | 300 | 0 melt, 1 melt | melt |
| c36 | 305 | 0 melt, 1 melt | melt |

## Crystal identification

| Job | Final bulk Ih | Final slab Ih | Final slab Ic | Slab morphology |
|---|---:|---:|---:|---|
| coexistence-c36-285-r0 | 0.998 | 0.460 | 0.111 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-c36-285-r1 | 0.997 | 0.444 | 0.117 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-c36-290-r0 | 0.999 | 0.451 | 0.055 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-c36-290-r1 | 0.999 | 0.407 | 0.054 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-c36-290-r2 | 0.993 | 0.442 | 0.095 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-c36-292.5-r0 | 0.995 | 0.369 | 0.006 | Ih |
| coexistence-c36-292.5-r1 | 0.996 | 0.404 | 0.047 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-c36-292.5-r2 | 0.993 | 0.401 | 0.048 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-c36-295-r0 | 0.991 | 0.236 | 0.010 | Ih |
| coexistence-c36-295-r1 | 0.996 | 0.300 | 0.003 | Ih |
| coexistence-c36-300-r0 | 0.993 | 0.235 | 0.005 | Ih |
| coexistence-c36-300-r1 | 0.996 | 0.221 | 0.006 | Ih |
| coexistence-c36-305-r0 | 0.994 | 0.001 | 0.001 | Ic (non-Ih flag) |
| coexistence-c36-305-r1 | 0.992 | 0.025 | 0.001 | Ih |
| coexistence-mW-270-r0 | 1.000 | 0.460 | 0.059 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-mW-270-r1 | 0.995 | 0.447 | 0.074 | mixed Ih/Ic, stacking unresolved (non-Ih flag) |
| coexistence-mW-274-r0 | 0.990 | 0.410 | 0.084 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-mW-274-r1 | 0.998 | 0.445 | 0.050 | stacking-disordered Ih/Ic (non-Ih flag) |
| coexistence-mW-274-r2 | 1.000 | 0.497 | 0.027 | mixed Ih/Ic, stacking unresolved (non-Ih flag) |
| coexistence-mW-278-r0 | 0.985 | 0.227 | 0.005 | Ih |
| coexistence-mW-278-r1 | 0.998 | 0.340 | 0.004 | Ih |
| coexistence-mW-278-r2 | 0.994 | 0.350 | 0.004 | Ih |
| coexistence-mW-282-r0 | 0.994 | 0.235 | 0.007 | Ih |
| coexistence-mW-282-r1 | 0.993 | 0.225 | 0.004 | Ih |
| density-ML-BOP-273.15-r0-solid | 0.990 | — | — | — |
| density-ML-BOP-273.15-r1-solid | 1.000 | — | — | — |
| density-ML-BOP-273.15-r2-solid | 0.997 | — | — | — |
| density-ML-mW-273.15-r0-solid | 1.000 | — | — | — |
| density-ML-mW-273.15-r1-solid | 0.998 | — | — | — |
| density-ML-mW-273.15-r2-solid | 1.000 | — | — | — |
| density-c35-273.15-r0-solid | 0.997 | — | — | — |
| density-c35-273.15-r1-solid | 0.998 | — | — | — |
| density-c35-273.15-r2-solid | 0.997 | — | — | — |
| density-c36-273.15-r0-solid | 0.999 | — | — | — |
| density-c36-273.15-r1-solid | 0.997 | — | — | — |
| density-c36-273.15-r2-solid | 1.000 | — | — | — |
| density-mW-273.15-r0-solid | 0.995 | — | — | — |
| density-mW-273.15-r1-solid | 0.998 | — | — | — |
| density-mW-273.15-r2-solid | 0.995 | — | — | — |
| fusion-c36-293.75-r0-solid | 0.993 | — | — | — |
| fusion-c36-293.75-r1-solid | 0.991 | — | — | — |
| fusion-mW-274.6-r0-solid | 0.996 | — | — | — |
| fusion-mW-274.6-r1-solid | 1.000 | — | — | — |
| size_check-c36-295-r0 | 0.995 | 0.318 | 0.004 | Ih |

The immediate size check used 295 K. The mW bulk fusion runs started at its published reference of 274.6 K.

[Ice Ih reference equation](https://iapws.org/technical-guidance/release/Ice-2009) · [Melting properties](https://doi.org/10.1021/jp903439a) · [Prior scout](c36-ice-coexistence-v1.md) · [Machine-readable report](ice-coexistence-v3.json)

## Deviation 2

The c36 raw outcomes, including refinement and bulk measurements, were visible before this amendment. This post-outcome amendment touches only the mW control. Amendment commit `b057a55892b9f962ea7b2cdde807209d0cef9f4c`. 2 mW replicas ran at 282 K, adding 2.730 ns. The original v3 report is preserved. The table above uses the original analysis and gate.
