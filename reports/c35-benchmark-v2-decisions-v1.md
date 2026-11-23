# Benchmark v2: decisions

Recorded 2026-11-22, before any benchmark-v2 MD. The protocol is
[c35-benchmark-v2](../protocols/c35-benchmark-v2.json).

## Origin

The matched ambient benchmark ([report](c35-published-baselines-v1.md)) shows our two
models are the only single-site models that pass κ, ρ, cohesion and RDF at 298 K.
None of the five models reaches the α band. Those properties are the ones we
optimized. Benchmark v2 adds the properties the published models were built for,
together with held-out states, finite size and cost, so the paper reports our
failures as well as our wins.

## Decisions (approved by the project owner)

1. **Models:** parent 786c9e00, K2 886c4b43, mW, ML-mW and ML-BOP.
2. **Melting:** deferred. The paper states it as a limitation.
3. **Temperature-dependent term:** a separate pre-registered campaign after this one.

## Design

- **ρ(T):** NPT at 1 bar, 512 sites, 11 temperatures from 253.15 to 333.15 K.
  - 2 ns production; the supercooled 253 and 263 K points get 4 ns.
  - Gives the density maximum (TMD), α(T) and held-out densities.
- **1000 bar:** NPT at 298.15 K, 1.2 ns.
- **Diffusion:** at each model's measured NPT ρ(298 K) from the published-baselines report.
  - NVT for 100 ps, then NVE.
  - Production is 1 ns at 512 sites and 0.3 ns at 4096 sites.
  - The MSD comes from LAMMPS `compute msd`.
  - D∞ is extrapolated linearly in 1/L.
- **Finite size:** NPT at 4096 sites (2×2×2 replica of the 512 start), 0.6 ns.
  - All models at 298.15 K.
  - The parent and mW also at 288.15 and 308.15 K, for α_NPT.
- **Timing:** matched one-core measurement on an exclusive host, run before the main batch.
- **Size:** 237 jobs and 467,400 integrated ps. Fresh seeds from 35800000, disjoint from
  every stored run. No extensions.

## Reference values (sources read 2026-11-22)

- **NIST WebBook water densities.**
  - At 1 bar, 273.15–333.15 K in 10 K steps. The rows are listed at +0.01 K, which
    changes ρ by less than 3e-6 g/cm³.
  - 1.037872 g/cm³ at 298.15 K and 1000 bar.
  - The page does not name its formulation.
- **Experimental TMD, ρ_max and D** (277 K, 0.99997 g/cm³, 2.3e-5 cm²/s): Molinero &
  Moore 2009, Table 1, experimental row.
- **mW:** TMD 250 K, ρ_max 1.003 g/cm³, D 6.5e-5 cm²/s (Molinero & Moore 2009,
  Table 1). Chan 2019 Table 5 gives 251 K and 6.4e-5 cm²/s.
- **ML-mW:** TMD 279 K, D 4.7e-5 cm²/s. **ML-BOP:** TMD 276 K, D 3.0e-5 cm²/s.
  - Source: Chan 2019 Table 5, read from PMC6342926 by a subagent earlier in this
    session.
  - The Nature page was not reachable today, so these values are re-checked against
    the paper before the report.

## Implementation choices

- **Diffusion backend.** Diffusion jobs use a backend subclass in
  `waterpot/benchmark_v2.py`. It swaps the equilibration integrator to NVT and adds the
  MSD compute.
  - The shared `waterpot/runtime.py` is left unchanged, because every earlier
    implementation manifest pins it.
  - A diffusion job does not resume from a checkpoint, since that would break the MSD
    origin. It fails visibly instead, and wall limits are set so this should not
    happen.
- **Dispatch.** `waterpot/tier_b_execution.py` must register the new execution protocol
  and namespace.
  - This changes the implementation hash of earlier manifests that pin that file, as
    happened for K2.
  - Stored results are unaffected. Rebuilding an older plan by job ID, such as
    published-baselines `--compare`, would no longer find its runs, so those reports
    stay as committed.
- **Wall limits by size:** 3 h at 512 sites and 8 h at 4096 sites.

## Outcome (2026-11-23)

- **Run:** 237/237 jobs complete with no failures, no extensions and no flagged replicas. Report: [c35-benchmark-v2](c35-benchmark-v2.md) (`report_sha256` 1fe5e478…).
- **Chan 2019 values verified.** Table 5 of PMC6342926 was re-read on 2026-11-23. It gives TMD 251 / 279 / 276 K and D at 298 K of 6.4 / 4.7 / 3.0 ×10⁻⁵ cm²/s (mW / ML-mW / ML-BOP), matching the frozen values. The "4.8 at 300 K" text note could not be verified verbatim; it is unused.
- **mW TMD decision.** The fit maximum lies on the 253.15 K edge (`tmd_below_range`). The automated check marked it reproduced. We report it as "TMD < 253 K, consistent with 250 K", not as a reproduction. ρ_max is reported as a lower bound.
- **Parent finite size.** The finite-size α_NPT check is flagged: −26 ± 12 ×10⁻⁶ K⁻¹ at 4096 sites (2.2 SE). The paper quotes the parent's α with its system size.
- **Diffusion temperatures.** NVE replica means were 297–302 K. No correction was pre-registered, so D is reported uncorrected.
- **Timing.** Not run, because the host was never idle. It still needs an exclusive window.

## Addendum: K2 finite-size α (2026-11-23)

- **Request:** the user asked for K2 at 4096 sites at 288.15 and 308.15 K, so K2's α_NPT can be compared across sizes like the parent's and mW's.
- **Protocol:** [c35-benchmark-v2-addendum-k2-v1](../protocols/c35-benchmark-v2-addendum-k2-v1.json).
  - 6 jobs, 3 replicas per temperature, at the frozen finite-size settings: NPT, 1 bar, 100 ps equilibration plus 600 ps production.
  - Seeds 35800237–35800242.
  - α_4096 uses the existing K2 4096-site state at 298 K. α_512 is the K2 quartic-fit value; the flag rule is unchanged.
- **Code:** `waterpot/benchmark_v2_addendum.py` and `scripts/run_c35_benchmark_v2_addendum.py` only plan and summarize. Execution and analysis use the hashed benchmark-v2 code unchanged, so the main plan (`916d628a`) and its `--compare` remain reproducible. The two new files' hashes are recorded in the addendum plan.

### Addendum outcome (2026-11-23)

- **Run:** 6/6 MD jobs complete, no failures, no flagged replicas.
- **Analysis plumbing fix.** The addendum supervisor passed the main benchmark-v2 scientific protocol to the analyzer. The jobs record the addendum protocol, so analysis refused them after MD had finished. They were analyzed with `scripts/analyze_c35_benchmark_v2_addendum.py`, which calls the same `bv2.analyze_job` with the addendum protocol. No hashed or frozen source changed: addendum plan `8fa74178`, main plan still `916d628a`.
- **Result:** [c35-benchmark-v2-addendum-k2](c35-benchmark-v2-addendum-k2.json) (`report_sha256` 4df701b4…).
  - ρ(288.15) = 0.99943 ± 0.00024, ρ(308.15) = 0.99520 ± 0.00011, ρ(298.15) = 0.99765 ± 0.00010 g/cm³ at 4096 sites.
  - α_4096 = 212 ± 13 vs α_512 = 205 ± 5 ×10⁻⁶ K⁻¹; Δ +6 ± 14. **Not flagged.**
- **Interpretation:** K2's α is size-stable; unlike the parent's, its 512-site α is not inflated. At 4096 sites K2 (212 ± 13) exceeds the parent (185 ± 9) by 27 ± 16 (1.7 SE). Descriptive only.
