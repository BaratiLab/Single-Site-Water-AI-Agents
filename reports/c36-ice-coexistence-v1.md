# C36 ice Ih–liquid coexistence at 1 bar

The frozen c36 model is K2, candidate `886c4b43`. The four controls are c35, original mW, ML-mW and plain ML-BOP. The c35 and c36 parameter files match their archived SHA-256 digests. The rebuilt serial LAMMPS plugin reproduced the archived single-frame energy, pressure and force norm for both models.

The [runner](../scripts/run_ice_coexistence.py) initializes a periodic orthorhombic oxygen lattice of ice Ih and prepares the solid and liquid independently. Bulk ice relaxes under an anisotropic NPT barostat. For the liquid, a dense 450 K melt supplies the starting configuration. The slab has two periodic ice–liquid interfaces. Its transverse cell lengths come from the relaxed solid, and only its length normal to the interface varies under the 1 bar barostat. All integration uses a 1 fs step. The analysis counts strict Ih and Ic sites from the four-neighbor [CHILL+ bond criteria](https://doi.org/10.1021/jp510289t). The remaining labels are left unassigned.

## Basal smoke run

All five models completed at 273.15 K. Each used one seed, 384 sites per bulk phase and 768 sites in the joined slab. Each stage had 10 ps equilibration and 10 ps production. The liquid also had a 30 ps melt before cooling to the target. The smoke checks that starting phases can be prepared and tracked. Its time series and manifest are in `.waterpot/ice-coexistence/smoke/`.

| Model | Bulk ice fraction, first → last | Bulk liquid ice fraction, first → last | Slab ice fraction, first → last |
|---|---:|---:|---:|
| c36 | 0.995 → 1.000 | 0.003 → 0.000 | 0.392 → 0.400 |
| c35 | 1.000 → 1.000 | 0.000 → 0.000 | 0.383 → 0.418 |
| mW | 0.990 → 1.000 | 0.000 → 0.003 | 0.336 → 0.297 |
| ML-mW | 1.000 → 1.000 | 0.000 → 0.000 | 0.421 → 0.428 |
| ML-BOP | 1.000 → 0.969 | 0.000 → 0.000 | 0.382 → 0.395 |

## Prism temperature scout

The scout uses 288 sites per bulk phase and 576 sites per slab. It uses two independent replicas per state, 25 ps target-temperature equilibration per stage, 20 ps of bulk sampling and 100 ps of slab sampling. The liquid has an additional 30 ps melt and 20 ps cool before isothermal equilibration. The grid spans 235.15–295.15 K for c35 and c36 and brackets literature melting points for the three controls. The generated inputs, trajectories, engine and parameter hashes, and individual time series are under `.waterpot/ice-coexistence/prism-scout/`.

All 34 state replicas completed. The bulk ice fraction averaged at least 0.991 in every solid run and at most 0.0063 in every liquid run. The table reports the change in slab ice fraction from the first to last frame and the slope fit after the first quarter of slab production. Each pair lists replica 0 followed by replica 1. Bulk densities and enthalpy differences use the latter 10 ps of the two independently sampled bulk phases.

| Model | T (K) | Change in slab ice fraction (percentage points) | Slab ice fraction slope (fraction/ns) | Ice density (g/cm³) | Liquid density (g/cm³) | Liquid minus ice enthalpy (kJ/mol) |
|---|---:|---:|---:|---:|---:|---:|
| c36 | 235.15 | +0.7, +8.9 | −0.03, +0.88 | 0.9141 | 0.9697 | 4.41 |
| c36 | 255.15 | +21.7, +10.9 | +0.97, +1.60 | 0.9150 | 1.0035 | 4.79 |
| c36 | 275.15 | +34.2, +15.5 | +3.21, +1.86 | 0.9155 | 1.0146 | 5.36 |
| c36 | 295.15 | −4.9, −6.6 | −0.05, −0.95 | 0.9165 | 0.9973 | 5.45 |
| c35 | 235.15 | +18.1, +13.0 | +2.14, +1.49 | 0.9157 | 0.9638 | 4.39 |
| c35 | 255.15 | +31.1, +26.4 | +3.30, +3.12 | 0.9158 | 0.9954 | 4.94 |
| c35 | 275.15 | +27.4, +22.4 | +3.51, +2.01 | 0.9168 | 0.9995 | 5.27 |
| c35 | 295.15 | −1.6, +4.3 | +1.38, +0.53 | 0.9173 | 1.0026 | 5.44 |
| mW | 258.15 | +50.3, +11.6 | +6.14, +1.16 | 0.9800 | 0.9993 | 5.06 |
| mW | 273.15 | +11.5, +16.3 | +0.87, +1.62 | 0.9791 | 1.0036 | 5.33 |
| mW | 288.15 | −15.8, −21.5 | −1.76, −2.35 | 0.9776 | 1.0038 | 5.45 |
| ML-mW | 274.15 | +19.4, +33.0 | +1.28, +3.74 | 0.9292 | 0.9955 | 5.72 |
| ML-mW | 289.15 | +8.0, +10.8 | +1.28, +1.29 | 0.9284 | 1.0038 | 5.93 |
| ML-mW | 304.15 | −0.2, −5.2 | −0.35, −0.86 | 0.9272 | 0.9935 | 6.09 |
| ML-BOP | 258.15 | +10.9, +14.4 | +1.38, +1.92 | 0.9296 | 0.9963 | 5.03 |
| ML-BOP | 273.15 | −2.3, −2.1 | +0.16, −0.03 | 0.9294 | 0.9959 | 5.03 |
| ML-BOP | 288.15 | −3.8, +1.0 | −0.46, +0.46 | 0.9290 | 0.9908 | 5.17 |

C36 grew ice at 275.15 K and lost ice at 295.15 K in both small-slab replicas. One 295.15 K replica had a nearly flat late slope. The mW and ML-mW runs give direction changes around their respective published melting ranges, while ML-BOP has weak or mixed late slopes near and above its published melting point. The signs are a guide to follow-up temperatures. They lack the sampling and finite-size checks needed for a confidence interval on equilibrium melting.

A 3.5 Å connectivity check on the c36 end frames at 275.15 and 295.15 K placed at least 98.5% of strict ice sites in the largest cluster. The ice counts therefore mostly tracked growth or loss of the seeded crystal. The short slab trajectories also showed substantial stress fluctuations. The fixed transverse lengths came from individual solid snapshots, so residual transverse strain can shift the interface drift.

The c36 Ih density near 275 K was close to the experimental 0.917 g/cm³ near melting. C35 showed similar agreement. The short c36 liquid density at 275.15 K is higher than the earlier liquid density curve in [benchmark v2](c35-benchmark-v2.md). The values above characterize short initial-phase trajectories. Equilibrated bulk averages at the measured melting temperature are needed for the density jump and latent heat. [Reference phase properties](https://pmc.ncbi.nlm.nih.gov/articles/PMC6342926/#Tab5)

## C36 refinement and larger slabs

Fresh seeds were used at 280.15, 285.15 and 290.15 K for the 576-site refinement. The larger 960-site slabs were run at 275.15, 285.15 and 295.15 K. Both follow-ups use the same prism orientation, target equilibration and bulk sampling as the scout. The larger slabs run 150 ps, compared with 100 ps at 576 sites.

| Slab sites | T (K) | Change in ice fraction (percentage points) | Late slope (fraction/ns) |
|---:|---:|---:|---:|
| 576 | 280.15 | −2.4, +10.4 | +0.50, +0.20 |
| 576 | 285.15 | +6.9, +1.2 | −0.01, +1.05 |
| 576 | 290.15 | +5.0, +2.4 | +0.89, −0.45 |
| 960 | 275.15 | +12.1, +17.8 | +0.66, +1.26 |
| 960 | 285.15 | +9.1, +11.7 | +1.17, +1.03 |
| 960 | 295.15 | +3.8, −0.6 | +0.80, +0.10 |

The 960-site replicas reproduced the growth at 275.15 K and both grew ice at 285.15 K. The 295.15 K direction disagreed across sizes and observation windows. At 275.15 K the larger-cell bulk preparations gave 0.9153 g/cm³ for ice and 1.0013 g/cm³ for liquid. This supports the ice-density agreement and places the liquid near the previous benchmark density curve.

The manifests record the grids, seeds, durations and checksums. The current runner computes the same $q_3$ correlations using the spherical-harmonic addition theorem. It reproduced the stored strict Ih/Ic fractions on all 1,054 frames of the five-model scout. [Refinement results](../.waterpot/ice-coexistence/c36-prism-refinement/results.json) · [Size check results](../.waterpot/ice-coexistence/c36-prism-size-check/results.json)

## Warmer 960-site check

The disagreement at 295.15 K motivated fresh 960-site replicas at 305.15 and 315.15 K, with 100 ps of slab production per replica. The bulk and slab preparation geometry was the same as in the 960-site size check. The trajectories, inputs and manifests are in `.waterpot/ice-coexistence/c36-prism-warm-check/`.

| T (K) | Change in ice fraction (percentage points) | Late slope (fraction/ns) |
|---:|---:|---:|
| 305.15 | −5.5, −15.8 | −0.71, −1.37 |
| 315.15 | −31.9, −28.2 | −2.92, −2.55 |

Both replicas lost ice at 305.15 K. Ice had almost completely disappeared from both slabs by the end of the 315.15 K runs. The 960-site trajectories therefore give a provisional growth-to-melting window of 285.15–305.15 K. The equilibrium melting point remains unresolved. Two seeds, 100–150 ps production windows and the transverse stress sensitivity limit the precision. A longer calculation with better-equilibrated solid cell lengths can resolve the transition and support a comparison of coexistence densities and latent heat. [Warm check results](../.waterpot/ice-coexistence/c36-prism-warm-check/results.json)

Across preparations, the c36 Ih density near 275 K was closer to the experimental value than either mW variant in the scout. The c36 growth signal at 285.15 K points to melting above experiment, where original mW already gives a good result. [Published phase-property comparison](https://pmc.ncbi.nlm.nih.gov/articles/PMC6342926/#Tab5)

## Repeat the five-model scout

Build the plugin against the repository's serial LAMMPS installation and supply the corresponding serial MPI header directory. Then run the scout into a fresh output directory.

```bash
sh scripts/build_c34_linux.sh build/lammps-install build/cg_joint_ice.so /path/to/lammps/src/STUBS
python scripts/run_ice_coexistence.py scout \
  --output .waterpot/ice-coexistence/replay-prism-scout \
  --face prism --repeats 3 4 3 --workers 28 --replicas 2 \
  --equil-ps 25 --bulk-prod-ps 20 --prod-ps 100 --seed-base 36200001
```
