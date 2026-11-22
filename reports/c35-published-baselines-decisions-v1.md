# Matched published-model benchmark: decisions

Recorded 2026-11-22, before any benchmark MD. The protocol is
[c35-published-baselines-v1](../protocols/c35-published-baselines-v1.json).

## Origin

The K2 nine-state confirmation was unresolved ([report](c35-k2-confirmation-v1.md)).
Before deciding on a temperature-dependent term, the project owner asked for the
published single-site models to be benchmarked with exactly our protocol and
evaluator, so the results are directly comparable in a proof-of-concept paper on
agentic potential search.

## Decisions (approved by the project owner)

1. **Benchmark mW and ML-mW.** ML-BOP is already in Track 1. ML-mW was included
   because it is mW's form refit by an earlier automated search (Chan et al. 2019),
   the closest prior art. ML-BOPdih (needs a custom pair style) and mW_UQ (no
   identifiable published set) are skipped.
2. **Add NPT density runs** (298.15 K, 1 bar) for K2, so every arm's density is
   measured the same way as Track 1's.
3. **Freeze and implement now; launch only after a separate go.**

## Literature basis (sources read 2026-11-22)

- **mW** (Molinero & Moore, J. Phys. Chem. B 113, 4008 (2009); arXiv:0809.2811):
  - κ_T comes from an NVT finite difference at ρ ± 1% with 10 ns runs at 300 K, the
    same method as our EOS fit. It gives about 1.9e-5 atm⁻¹, about 2.4× too stiff.
  - ΔHvap = −⟨U⟩/N + RT − pV with an ideal-gas vapor, the same as our cohesion
    with E_iso = 0.
  - Density comes from NPT at p = 0 (4096 particles, 10 ns, Nosé–Hoover, 10 fs step).
  - Table 1: ρ(298 K) 0.997 g/cm³, ΔHvap 10.65 kcal/mol, TMD 250 K.
- **Chan et al., Nat. Commun. 10, 379 (2019):**
  - ML-mW parameters are from Supplementary Table 1 and transcribed verbatim
    (eV/Å) into `potentials/ML-mW.sw`. The same table's mW values match
    `potentials/mW.sw`, and Table 3 matches `potentials/WT_ML-BOP.tersoff`.
  - Table 5 (298 K, 1 atm): ρ mW 997.3, ML-mW 997.0, ML-BOP 995.6 kg/m³; ΔHvap
    10.66, 10.30 and 10.01 kcal/mol.
  - The paper tabulates no α or κ_T. Its liquid-property methods are not described.
- **α** is not tabulated at 298 K for mW, ML-mW or ML-BOP in these sources.
  α = κ·(∂P/∂T)_ρ is an exact identity. Pi et al. (Mol. Phys. 2009) show EOS and
  fluctuation routes agree for TIP4P/2005.
- **Reference values** (IAPWS-95 via NIST): α 2.5728e-4 K⁻¹, κ_T 45.24e-6 bar⁻¹,
  ρ 0.997048 g/cm³, ΔHvap(sat) 43.987 kJ/mol. These match our targets.

## Pre-freeze checks (stored data, no new MD)

- **Fit form.** Adding dρ·dT, dT² and dρ² terms changes α by at most 0.19 SE and κ
  by at most 0.9 SE in all five archived arms, so the estimator is kept.
  - The linear intercept is 25–35 bar above the directly measured central-state
    pressure, because P(ρ) is convex. Parent: direct −27.3 ± 7.8 bar, linear −1.8.
  - Both pressures are reported from now on.
- **NPT α cross-check (ML-BOP).** The 1 bar ρ(T) slope gives 191 ± 27 × 10⁻⁶ K⁻¹,
  against 181 ± 15 from the NVT EOS.
- **ML-BOP cohesion.**
  - A bare-LAMMPS rerun of 200 stored frames gives PE −35.45 kJ/mol, against the
    pipeline's −35.47. The isolated-atom energy is 0.
  - Our 37.9 kJ/mol stands. Chan's 41.9 kJ/mol is unexplained, and the paper
    reports it as is.

## Design summary

- **mW and ML-mW:** 9 NVT states × 3 replicas × (100 + 2000) ps, plus NPT 1 bar at
  288/298/308 K × 3 replicas × (100 + 1200) ps.
- **K2:** NPT at 298.15 K × 3 replicas.
- **Size:** 75 jobs, 140,700 ps, 16 workers. Fresh seeds, no extension.
- **Structure pass:** cohesion and RDF from `run 0` on central-state checkpoints,
  applied to all five arms with the same code.
- **Reproduction checks are pre-registered.** A failure marks the model "not
  reproduced"; parameters are never adjusted.
- **The interpretation rule is descriptive only.** The run pauses after the report.

## Outcome (2026-11-22)

- **The run completed.** All 75/75 jobs finished with no extension. The report is
  [c35-published-baselines-v1.md](c35-published-baselines-v1.md).
- **Reproduction: 5/5 checks pass.** mW: ρ 0.9978, κ 19.5 × 10⁻⁶ bar⁻¹, cohesion
  44.65. ML-mW: ρ 0.9969, cohesion 43.28.
- **No model has α in the band.** mW is closest at 214 ± 9, but its κ is 2.3× too
  stiff. The models with the right κ are the parent and K2, and their α is 182–199.
  The pre-registered rule is descriptive. It reads this as a fixed-potential α–κ
  trade-off, so the motivation for a temperature-dependent term is not weakened.
- **The deficit is in (∂P/∂T)_V.** Models with realistic κ have 3.4–4.3 bar/K
  against the 5.69 target.
- **Ranking.** K2 0.52 and the parent 0.60 have the best tradeoff scores, against
  about 1.5 for every published model.
- **Paused.** The decision on a temperature-dependent term rests with the project
  owner.
