# Lineage benchmark Task 2 checkpoint

All three historical reproductions and the isolated benchmark smoke passed. Production remains paused pending explicit user approval. v5 is unavailable and outside the authorized three-model scope. This campaign covers the liquid benchmark only.

## Reproduction gate

| Model | Historical observable | Archive estimate ± SE | Linux replay estimate ± SE | Result |
|---|---|---:|---:|---|
| c21 | N=64 mean NVT pressure (bar) | -227.11 ± 93.16 | -138.19 ± 61.72 | Pass |
| mW-polynomial | N=64 mean NVT pressure (bar) | -254.21 ± 140.97 | -66.14 ± 179.45 | Pass |
| c34 | Experimental O–O RDF RMSE | 0.12371 ± 0.00159 | 0.12532 ± 0.00246 | Pass |

The replay used archived initial coordinates, parameters, seeds, and the historical Langevin coefficient of 5 ps⁻¹. The original Update 4 macOS logs and the Update 3 Linux logs match at printed precision at step 0 for temperature, potential and kinetic energies, pressure, and volume. The production comparisons require the absolute difference to stay within twice the quadrature sum of the descriptive standard errors. The two N=64 runs have broad pressure uncertainty. The c34 comparison uses the archived Skinner shell estimator at 295.15 K and the eight-block RDF jackknife. [Replay record](lineage-reproduction-v1.json)

## Frozen workload

| Block | Jobs | Integrated ns |
|---|---:|---:|
| eos | 81 | 170.1 |
| density | 27 | 35.1 |
| rho_t | 99 | 243.9 |
| high_pressure | 9 | 11.7 |
| diffusion | 18 | 13.5 |
| finite_size | 9 | 6.3 |
| **Total** | **243** | **480.6** |

All six blocks retain their source protocols' integration and analysis settings. The ambient NPT block uses the published mW and ML-mW three-temperature grid for each lineage model. The finite-size block uses the original three-temperature comparison for c34. The production diffusion density fields remain deferred to each model's measured ambient 298.15 K, 1 bar, 512-site NPT mean. Diffusion equilibrates in NVT and uses conservative NVE production. The seed manifest separates every production replica and smoke job. [Protocol](../protocols/c35-lineage-benchmark-v1.json) · [Seed manifest](../protocols/c35-lineage-benchmark-v1-seeds.json)

## Smoke and timing

The smoke completed 43 jobs (0.86 ns) using up to 10 workers. It covered every ambient EOS state, one ambient NPT state per model, the liquid density and high-pressure executors, NVE diffusion at both sizes, and c34 finite-size NPT. It applied the existing per-replica analysis and verified restart-based energy and RDF evaluation for each model. Smoke diffusion uses the common provisional 0.99705 g/cm³. Its short-window estimates are for execution checks. [Smoke record](c35-lineage-benchmark-v1-smoke.json)

| Workers | Wall-clock estimate | Smoke-rate sensitivity |
|---:|---:|---:|
| 10 | 17.5 h | 17.2–18.8 h |
| 16 (hypothetical) | 11.1 h | 10.9–11.9 h |

Timing uses median integrated ps per attempt wall second by model and box size, with a balanced queue for each stage. The range substitutes observed maximum and minimum smoke rates. It measures sensitivity to the short smoke rates and omits separate postprocessing and future resource contention. The worker limit is 10.

Comparable stored runs project approximately 8.3 GiB of retained production artifacts. Free disk space after smoke was 9.4 GiB. The executor also reserves space for active jobs and retains 1 GiB of filesystem headroom, so available space is close to the estimated requirement.
