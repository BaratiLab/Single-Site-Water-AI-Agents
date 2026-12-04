# Matched single-site water lineage benchmark

All 243 lineage jobs completed, totaling 480.6 ns of equilibration and production in 18.82 hours with up to 10 workers. The three lineage rows use the frozen c35 ambient and extended protocols. The five comparator rows come from the original frozen reports. [Protocol](../protocols/c35-lineage-benchmark-v1.json) · [Data and evidence](c35-lineage-benchmark-v1.json)

| Model | Direct P (bar) | EOS intercept (bar) | κT (10⁻⁶ bar⁻¹) | αP (10⁻⁶ K⁻¹) | (∂P/∂T)ρ (bar/K) | NPT ρ (g/cm³) | Cohesion (kJ/mol) | O–O RDF RMSE | TMD (K) | 8-state ρ RMSE (g/cm³) | ρ at 1000 bar (g/cm³) | D₅₁₂ | D₄₀₉₆ | D∞ |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| mW-polynomial (R5) | -42.7 ± 4.7 | 13.7 ± 1.6 | 19.48 ± 0.04 | 208.7 ± 4.0 | 10.71 ± 0.20 | 0.99776 ± 0.00017 | 44.64 ± 0.02 | 0.1319 ± 0.0016 | <253.15 (bound) | 0.00287 ± 0.00003 | 1.01542 ± 0.00006 | 5.64 ± 0.09 | 6.28 ± 0.13 | 6.93 ± 0.27 |
| c21 (R5) | -63.6 ± 2.3 | -52.0 ± 0.9 | 48.67 ± 0.15 | 995.9 ± 6.4 | 20.46 ± 0.11 | 0.99969 ± 0.00016 | 43.937 ± 0.006 | 0.1684 ± 0.0014 | <253.15 (bound) | 0.01334 ± 0.00002 | 1.04235 ± 0.00011 | 14.36 ± 0.22 | 14.96 ± 0.19 | 15.55 ± 0.44 |
| c34 (R6) | 25.0 ± 5.4 | 50.8 ± 2.1 | 47.20 ± 0.36 | 198.0 ± 13.8 | 4.20 ± 0.28 | 0.99501 ± 0.00046 | 43.982 ± 0.008 | 0.1247 ± 0.0018 | 281.43 [280.11, 282.82] | 0.00200 ± 0.00012 | 1.03424 ± 0.00019 | 3.92 ± 0.25 | 4.27 ± 0.03 | 4.62 ± 0.26 |
| c35 | -27.3 ± 7.8 | -1.8 ± 2.3 | 47.17 ± 0.32 | 182.0 ± 13.8 | 3.86 ± 0.30 | 0.99741 ± 0.00060 | 44.36 ± 0.01 | 0.1252 ± 0.0007 | 281.08 [280.40, 281.79] | 0.00233 ± 0.00010 | 1.03582 ± 0.00009 | 4.06 ± 0.33 | 4.30 ± 0.15 | 4.54 ± 0.45 |
| c36 (K2) | -32.0 ± 5.1 | 2.3 ± 2.0 | 46.39 ± 0.30 | 199.0 ± 12.3 | 4.29 ± 0.26 | 0.99786 ± 0.00067 | 44.489 ± 0.002 | 0.1215 ± 0.0020 | 278.54 [277.40, 279.83] | 0.00199 ± 0.00005 | 1.03553 ± 0.00004 | 4.09 ± 0.11 | 4.52 ± 0.16 | 4.95 ± 0.35 |
| mW | -42.6 ± 5.0 | 12.2 ± 1.8 | 19.51 ± 0.05 | 213.7 ± 4.6 | 10.95 ± 0.24 | 0.99782 ± 0.00013 | 44.654 ± 0.006 | 0.1313 ± 0.0016 | <253.15 (bound) | 0.00291 ± 0.00004 | 1.01549 ± 0.00005 | 5.92 ± 0.30 | 6.46 ± 0.05 | 7.01 ± 0.32 |
| ML-mW | -2.0 ± 6.6 | 35.2 ± 2.2 | 27.03 ± 0.11 | 114.0 ± 7.4 | 4.22 ± 0.28 | 0.99690 ± 0.00020 | 43.28 ± 0.02 | 0.1933 ± 0.0013 | 280.11 [279.13, 281.09] | 0.00318 ± 0.00003 | 1.02153 ± 0.00015 | 3.99 ± 0.17 | 4.32 ± 0.11 | 4.65 ± 0.28 |
| ML-BOP | 30.9 ± 13.9 | 38.8 ± 2.6 | 53.19 ± 0.39 | 180.9 ± 15.1 | 3.40 ± 0.28 | 0.99514 ± 0.00040 | 37.880 ± 0.003 | 0.2785 ± 0.0018 | 280.52 [278.88, 282.08] | 0.00182 ± 0.00015 | 1.04247 ± 0.00005 | 2.72 ± 0.24 | 2.84 ± 0.04 | 2.96 ± 0.25 |

Entries are estimates ± one standard error. TMD brackets are frozen parametric-bootstrap 95% intervals where a maximum is resolved. The 8-state density RMSE standard error propagates the independent state SEs by the delta method. All diffusion columns use 10⁻⁵ cm²/s. The D∞ estimator uses the observed 512- and 4096-site box lengths and a linear 1/L extrapolation.

Direct pressure and RDF are at 298.15 K and 0.99705 g/cm³. The EOS intercept and derivatives use the linear nine-state fit. Ambient NPT density is at 298.15 K and 1 bar. Cohesion uses the isolated-site energy minus the per-site liquid potential energy plus RT. For the three lineage models, NVE diffusion uses that model’s own measured ambient NPT density. The fit uses the frozen 20–200 ps window.

- c34 (R6) reached the frozen EOS run-length cap with a 95% expansion half-width of 27.1 × 10⁻⁶ K⁻¹. The precision target was 19.3 × 10⁻⁶ K⁻¹. The table retains the estimate and SE.
