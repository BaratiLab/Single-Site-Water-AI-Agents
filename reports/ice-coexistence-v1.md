# Ice–liquid coexistence at 1 bar

**Uncertainty.** Mean ± one standard error across independent replicas for production quantities. Use propagated one standard error for derived thermodynamic quantities and density ratios. Label the melting range as a deterministic grid bracket. Smoke point values have one seed and no SE.

**Status.** Paused after the smoke test. Full production awaits explicit go.

The [frozen protocol](../protocols/ice-coexistence-v1.json) and [seed manifest](../protocols/ice-coexistence-v1-seeds.json) were committed at `45b553d8135c47bdab19f3533c8c88273d89410d`. The [machine-readable report](ice-coexistence-v1.json) records the SHA-256 digests of the model files, parameters, execution profiles, engine, plugin and seed manifest. The engine is serial LAMMPS 22 Jul 2025 Update 3.

## Smoke test

Host launch load was 0.45 on 64 available CPUs. The smoke used 5 workers, the campaign cap is six, and ten are reserved for lineage.
15 of 15 jobs passed, with 0 failures and 0 skips. The smoke integrated 0.210 ns in 5.0 minutes. Each chain prepared 2,400-site bulk ice and liquid and assembled a 4,800-site basal slab.

| Model | T (K) | Bulk ice final Ih fraction | Bulk liquid final Ih + Ic fraction | Slab initial Ih + Ic fraction | Slab final Ih + Ic fraction |
|---|---:|---:|---:|---:|---:|
| c36 | 295 | 0.997 | 0.001 | 0.378 | 0.380 |
| c35 | 295 | 0.998 | 0.001 | 0.390 | 0.398 |
| mW | 272.5 | 0.998 | 0.003 | 0.372 | 0.382 |
| ML-mW | 289 | 0.999 | 0.001 | 0.381 | 0.392 |
| ML-BOP | 273.15 | 0.996 | 0.002 | 0.394 | 0.396 |

The smoke duration checks integration, phase preparation and fixed lateral dimensions. The mW melting and fusion gates apply to production measurements.

## Estimated full budget at six workers

Each 4,800-site base state and 9,216-site size check uses three replicas. The budget includes the five-model density series and two-model fusion runs when both melting brackets and the mW gates allow them.

| Coverage | Slab production assumption | Jobs | Integrated ns | Estimated wall at six workers |
|---|---:|---:|---:|---:|
| Coarse grid | 1 ns per replica | 198 | 141.0 | 43 h |
| Coarse grid | 2 ns per replica | 198 | 183.0 | 64 h |
| All reserved refinement states | 1 ns per replica | 234 | 165.6 | 53 h |
| All reserved refinement states | 2 ns per replica | 234 | 219.6 | 81 h |

The 1 ns row is a planning scenario. The 2 ns row uses the frozen cap. Wall estimates scale the measured smoke times by phase and site count, then divide by six. Staged mW checks, scheduling imbalance and trajectory I/O may add time.

C35 coexistence would add about 59% to the capped required CPU budget. The frozen threshold is 30%. C35 remains in the five-model density series.

## Production results pending

| Model | Tm interval (K) | ΔHₘ (kJ/mol) | ΔSₘ (J/mol K) | ΔVₘ (cm³/mol) | dTm/dP (K/bar) | Crystal | ρ at 233.15 K | ρ at 253.15 K | ρ at 263.15 K | ρ at 273.15 K | Prior scout ice density (g/cm³) |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---|
| c36 | — | — | — | — | — | — | — | — | — | — | 0.9155 and 0.9153 at 275.15 K |
| c35 | — | — | — | — | — | — | — | — | — | — | 0.9168 at 275.15 K |
| mW | — | — | — | — | — | — | — | — | — | — | 0.9791 at 273.15 K |
| ML-mW | — | — | — | — | — | — | — | — | — | — | 0.9292 at 274.15 K |
| ML-BOP | — | — | — | — | — | — | — | — | — | — | 0.9294 at 273.15 K |
| Experiment | 273.15 | 6.01 | 22.0 | — | −0.0074 | Ih | 0.92222 | 0.91957 | 0.91817 | 0.91672 | — |

Density units are g/cm³. Experimental densities are evaluated from the IAPWS ice Ih equation of state at 0.1 MPa. The implementation of its pressure derivative reproduced the density check in Table 6. The published mW fusion enthalpy is 5.27 kJ/mol. The frozen liquid denominators at 273.15 K are in the JSON. [IAPWS ice equation of state](https://iapws.org/technical-guidance/release/Ice-2009) · [IAPWS melting curve](https://iapws.org/technical-guidance/release/MeltSub) · [Published water and mW fusion values](https://doi.org/10.1021/jp903439a) · [Frozen liquid densities](c35-benchmark-v2.json) · [Prior scout](c36-ice-coexistence-v1.md)

## Open items

- Production melting intervals and model interpretation await explicit go, mW controls, and unanimous replica outcomes.
- Fusion enthalpy, entropy, phase densities, volume and Clapeyron slope require independent bulk runs at a measured bracket midpoint.
- Crystal assignments for grown ice and validated bulk ice require production endpoint analysis.
- The full ice density series and its 273.15 K ratios require three independent bulk replicas per model and temperature.
