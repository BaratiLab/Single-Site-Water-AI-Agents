# Benchmark v2: ρ(T), density maximum, 1000 bar, diffusion and finite size

- **Run:** 2026-11-22 19:47 to 2026-11-23 09:38 EST. 237/237 jobs complete, none failed, no extensions.
- **Frozen inputs:** protocol [c35-benchmark-v2](../protocols/c35-benchmark-v2.json) (freeze `8cf7d9c`), plan `916d628a`, authorization `84cdb20`.
- **Machine-readable report:** [c35-benchmark-v2.json](c35-benchmark-v2.json) (`report_sha256` 1fe5e478…).
- **Labels:** "parent" is 786c9e00 and "K2" is 886c4b43.
- **Units:** densities are in g/cm³, α in 10⁻⁶ K⁻¹, D in 10⁻⁵ cm²/s.

## Headline

1. **Density maximum.** The parent (281.1 K) and K2 (278.5 K) have a density maximum near experiment (277 K), as do ML-mW and ML-BOP.
   - Their TMD was never a fitting target. The parent and K2 were optimized only at 298 K states.
   - mW has no maximum above 253 K.
2. **1000 bar density.** The parent and K2 are the only models within 0.0025 g/cm³ of NIST.
   - ML-BOP overshoots by +0.0046.
   - ML-mW and mW are too incompressible, short by 0.016 and 0.022.
3. **Thermal expansion.** No model reaches experiment at 298 K (α ≈ 257). The parent is closest by the ρ(T) fit (218).
   - However, the parent's α_NPT falls by 26 ± 12 at 4096 sites (2.2 SE). This is the only flagged finite-size effect.
   - K2's α_NPT is size-stable (205 → 212 ± 13 at 4096 sites, addendum), so at 4096 sites K2 has the highest α of our models.
4. **Diffusion.** The parent and K2 diffuse about 2× faster than experiment (D∞ 4.5 and 5.0 vs 2.3), similar to ML-mW (4.7).
   - Only ML-BOP (3.0) is close to experiment.
5. **Reproduction.** All seven pre-registered checks pass. The mW TMD check passes only as a bound (see below).

## Model comparison

| | Exp. | Parent | K2 | ML-mW | mW | ML-BOP |
|---|---|---|---|---|---|---|
| TMD (K), 95% CI | 277 | **281.1** [280.4, 281.8] | **278.5** [277.4, 279.8] | 280.1 [279.1, 281.1] | < 253 (bound) | 280.5 [278.9, 282.1] |
| ρ_max | 0.99997 | 1.00036 | 1.00021 | 0.99830 | ≥ 1.00352 (edge) | 0.99743 |
| α(298 K), ρ(T) fit | 257 | 218 | 210 | 125 | 204 | 202 |
| α_NPT 288–308 K, 512 sites | — | 211 | 205 | 123 | 203 | 197 |
| α(323 K), ρ(T) fit | 457 | 322 | 340 | 229 | 246 | 336 |
| Held-out ρ RMSE, 273–333 K | — | 0.0023 | 0.0020 | 0.0032 | 0.0029 | **0.0018** |
| ρ(298 K, 1000 bar) | 1.0379 | **1.0358** | **1.0355** | 1.0215 | 1.0155 | 1.0425 |
| Secant κ, ln(ρ₁₀₀₀/ρ₁)/999 bar (10⁻⁶ bar⁻¹) | 40.2 | 37.0 | 37.2 | 24.1 | 17.6 | 46.0 |
| D, 512 sites | 2.3 | 4.06 ± 0.33 | 4.10 ± 0.11 | 3.99 ± 0.17 | 5.92 ± 0.30 | 2.72 ± 0.24 |
| D, 4096 sites | | 4.30 ± 0.15 | 4.52 ± 0.17 | 4.32 ± 0.11 | 6.46 ± 0.06 | 2.84 ± 0.04 |
| D∞ (1/L extrapolation) | | 4.54 ± 0.45 | 4.95 ± 0.35 | 4.65 ± 0.28 | 7.01 ± 0.32 | 2.96 ± 0.25 |

### Notes on the comparison table

- **Experimental α** comes from NIST densities by central difference: 293/303 K at 298 K, and 313/333 K at 323 K.
- **Experimental secant κ** is ln(1.037872/0.997047)/999 bar, the same formula used for the models.
- **Held-out RMSE** is against NIST at the eight temperatures from 273 to 333 K. 298.15 K is included, as frozen, even though it was a training state for the parent and K2.

### Signed density errors

Model minus NIST, in g/cm³:

| T (K) | Parent | K2 | ML-mW | mW | ML-BOP |
|---|---|---|---|---|---|
| 273.15 | +0.0001 | −0.0001 | −0.0017 | +0.0020 | −0.0026 |
| 283.15 | +0.0002 | +0.0002 | −0.0016 | +0.0007 | −0.0026 |
| 293.15 | +0.0011 | +0.0009 | −0.0005 | +0.0005 | −0.0021 |
| 298.15 | +0.0012 | +0.0007 | +0.0002 | +0.0007 | −0.0014 |
| 303.15 | +0.0010 | +0.0011 | +0.0006 | +0.0010 | −0.0015 |
| 313.15 | +0.0025 | +0.0018 | +0.0024 | +0.0022 | −0.0005 |
| 323.15 | +0.0034 | +0.0029 | +0.0046 | +0.0039 | +0.0004 |
| 333.15 | +0.0047 | +0.0042 | +0.0070 | +0.0064 | +0.0020 |

Every model's error grows above 300 K. This is the same α deficit seen at 298 K: the curves are too flat on the warm side.
- **The parent and K2** are nearly exact at 273–283 K.
- **ML-BOP** has a nearly constant offset, so it has the best curve shape.

## Reproduction checks (pre-registered)

| Model | Property | Measured | Published | Tolerance | Result |
|---|---|---|---|---|---|
| mW | TMD | < 253 K (fit edge) | 250 (M&M 2009); 251 (Chan 2019) | ±5 K | Passes as a bound |
| mW | ρ_max | ≥ 1.0035 (edge value) | 1.003 (M&M); 1.0038 (Chan) | ±0.003 | Passes as a bound |
| mW | D∞ | 7.01 | 6.5 (M&M); 6.4 (Chan) | ±15% | Pass (+8%) |
| ML-mW | TMD | 280.1 | 279 | ±5 K | Pass |
| ML-mW | D∞ | 4.65 | 4.7 | ±15% | Pass |
| ML-BOP | TMD | 280.5 | 276 | ±5 K | Pass (+4.5 K, near the limit) |
| ML-BOP | D∞ | 2.96 | 3.0 | ±15% | Pass |

**Verifying the Chan 2019 values.** On 2026-11-23 the Chan 2019 values were re-read from Table 5 of PMC6342926: TMD 251 / 279 / 276 K, and D at 298 K of 6.4 / 4.7 / 3.0 for mW / ML-mW / ML-BOP. These match the frozen protocol. The "4.8 at 300 K" text note in the protocol could not be confirmed verbatim. It does not affect the check, which uses the Table 5 value.

**Why the mW rows pass only as bounds.** mW's ρ(T) rises monotonically down to the coldest state (1.00351 at 253.15 K), so the quartic maximum sits on the range edge and the protocol's `tmd_below_range` flag is set.
- The frozen protocol reports this case as "TMD < 253 K". The automated check scored the edge value 253.15 as within 5 K of 250 and marked it reproduced.
- A bound is consistent with the published 250 K, but it is not a measurement. We report it as **consistent, not reproduced**. ρ_max likewise is only the edge value, a lower bound.
- Measuring mW's TMD directly would need states below 253 K, which were not in the frozen design.

## Finite size (4096 vs 512 sites, NPT 1 bar)

| Model | Δρ(298 K) | Flagged (> 2 SE) |
|---|---|---|
| Parent | −0.00038 | no |
| K2 | −0.00012 | no |
| ML-mW | −0.00018 | no |
| mW | −0.00001 | no |
| ML-BOP | −0.00016 | no |

**α_NPT from 288–308 K at both sizes:**
- **mW:** 203 at 512 sites and 207 at 4096 sites (Δ +4 ± 5). Not flagged.
- **Parent:** 211 ± 7 at 512 sites and 185 ± 9 at 4096 sites (Δ −26 ± 12, 2.2 SE). **Flagged**, but only just past the threshold.
  - The main contribution is ρ(288 K), which is 0.00076 lower at 4096 sites.
  - So the parent's 512-site α is size-inflated by about 12%.
  - The larger-system value (185) agrees with the earlier EOS estimate (182 ± 27).
- **K2 (addendum, [c35-benchmark-v2-addendum-k2](c35-benchmark-v2-addendum-k2.json)):** 205 ± 5 at 512 sites and 212 ± 13 at 4096 sites (Δ +6 ± 14). Not flagged.
  - Δρ vs the 512-site fit is −0.0002 (288 K) and −0.0003 (308 K), so the K2 curve shifts almost rigidly.
  - At 4096 sites K2's α exceeds the parent's by 27 ± 16 (1.7 SE, not significant).
- **Implication:** any α comparison involving the parent should quote the 4096-site value or state the size. The 512-site ρ(T) ranking of α overstates the parent's lead.

## Caveats

- **Diffusion temperature.** The NVE production runs do not sit exactly at 298.15 K. Replica-mean temperatures were 297.2–302.1 K: mW at 512 sites 302.1, ML-BOP at 512 sites 301.0, parent at 512 sites 300.3, others 297–300.
  - No temperature correction was pre-registered, so D is reported uncorrected and is descriptive, as frozen.
  - A 4 K excess raises D by a few percent. This is smaller than the factor-of-two gaps to experiment.
- **Crystallization guard.** No replica was flagged. All 3 replicas were kept at every state, including 253 and 263 K.
- **Melting point.** Not measured; this is deferred as a stated limitation.
- **Timing.** The one-core timing is still not run. Another user's processes kept the host from being idle. Relative speeds from the production logs (ps/s, 512 sites) are: parent 0.67, K2 0.67, ML-BOP 0.73, mW 0.90, ML-mW 1.41. These are indicative only, because the host was shared.

## What this changes for the paper

- **Out-of-sample claims the agent-built models now support:**
  - A density maximum within 1.5–4 K of experiment.
  - The best 1000 bar density of the five models.
  - Held-out ρ(T) comparable to ML-BOP, which was trained on ρ(T).
- **Weaknesses that are now quantified:**
  - α remains about 15–30% low.
  - The warm-side density error grows to about 0.005 at 333 K.
  - D is about 2× experiment.
  - The parent's α carries a finite-size dependence.
- **For the temperature-dependent-term campaign:**
  - The warm-side curvature deficit is the concrete target.
  - α targets should be evaluated at 4096 sites, or with a size check.
