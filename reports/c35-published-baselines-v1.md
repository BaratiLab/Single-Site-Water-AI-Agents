# Matched published-model benchmark: results

Campaign `c35-published-baselines-v1`, run 2026-11-22. Protocol:
[c35-published-baselines-v1](../protocols/c35-published-baselines-v1.json).
Decisions: [c35-published-baselines-decisions-v1.md](c35-published-baselines-decisions-v1.md).
Data: [c35-published-baselines-v1.json](c35-published-baselines-v1.json)
(report_sha256 `c929703a…`, plan `ba056d01…`).

All 75 jobs completed (54 NVT EOS and 21 NPT density, 140,700 ps, 16 workers, no
extension). Every arm was analyzed with the same estimator and structure code:
the parent, K2 and ML-BOP from their archives, and mW and ML-mW new.

## Five-model table (298.15 K; mean ± 1.96 SE)

| Property (target, gate) | 786c9e00 parent | 886c4b43 K2 | ML-BOP | mW | ML-mW |
|---|---|---|---|---|---|
| α, 10⁻⁶ K⁻¹ (257.3; 218.7–295.9) | 182 ± 27 ✗ | 199 ± 24 ✗ | 181 ± 30 ✗ | 214 ± 9 ✗ | 114 ± 15 ✗ |
| α from NPT ρ(T), 10⁻⁶ K⁻¹ | — | — | 191 ± 53 | 212 ± 21 | 124 ± 30 |
| κ_T, 10⁻⁶ bar⁻¹ (45.25; ±10%) | 47.17 ± 0.62 ✓ | 46.39 ± 0.59 ✓ | 53.19 ± 0.76 ✗ | 19.51 ± 0.09 ✗ | 27.03 ± 0.21 ✗ |
| (∂P/∂T)_V, bar/K (5.69; ±50%) | 3.86 ± 0.58 ✓ | 4.29 ± 0.51 ✓ | 3.40 ± 0.55 ✓ | 10.95 ± 0.47 ✗ | 4.22 ± 0.54 ✓ |
| P, linear fit, bar (1 ± 50) | −1.8 ± 4.5 ✓ | 2.3 ± 4.0 ✓ | 38.8 ± 5.1 ✓ | 12.2 ± 3.6 ✓ | 35.2 ± 4.3 ✓ |
| P, direct central state, bar | −27.3 ± 15.3 | −32.0 ± 10.1 | 30.9 ± 27.2 | −42.6 ± 9.9 | −2.0 ± 13.0 |
| ρ, NPT 1 bar, g/cm³ (0.99705; ±0.3%) | 0.9974 ± 0.0012 ✓ | 0.9979 ± 0.0013 ✓ | 0.9951 ± 0.0008 ✓ | 0.9978 ± 0.0003 ✓ | 0.9969 ± 0.0004 ✓ |
| Cohesion, kJ/mol (43.99 ± 2) | 44.36 ✓ | 44.49 ✓ | 37.88 ✗ | 44.65 ✓ | 43.28 ✓ |
| RDF RMSE vs Skinner (≤ 0.15) | 0.125 ✓ | 0.122 ✓ | 0.278 ✗ | 0.131 ✓ | 0.193 ✗ |
| Tradeoff score (lower is better) | 0.60 | **0.52** | 1.55 | 1.48 | 1.52 |
| Gates failed | α | α | α, κ, cohesion, RDF | α, κ, dP/dT | α, κ, RDF |

Notes:
- The cohesion and RDF SEs are below 0.03 kJ/mol and 0.002, so they are omitted.
- The parent and ML-BOP densities are the frozen Track 1 NPT values. The others are
  from this campaign's NPT block.
- The quadratic fit form changes α by at most 1.1 × 10⁻⁶ K⁻¹ and κ by at most
  0.24 × 10⁻⁶ bar⁻¹ in any arm. Its intercept agrees with the direct central
  pressure. This repeats the pre-freeze check A.

## Reproduction checks (pre-registered): 5/5 reproduced

| Model | Property | Published | Ours | Tolerance | Verdict |
|---|---|---|---|---|---|
| mW | ρ | 0.997 (MM09) | 0.9978 | ± 0.003 | ✓ |
| mW | κ_T | 18.75 × 10⁻⁶ bar⁻¹ (MM09, 300 K) | 19.51 | ± 15% | ✓ (+4%) |
| mW | cohesion | 44.56 kJ/mol (MM09) | 44.65 | ± 0.5 | ✓ |
| ML-mW | ρ | 0.9970 (Chan 2019) | 0.9969 | ± 0.003 | ✓ |
| ML-mW | cohesion | 43.10 kJ/mol (Chan 2019) | 43.28 | ± 0.5 | ✓ |

Our pipeline reproduces the published numbers for both published models. The
ML-BOP cohesion disagreement (ours 37.9, Chan 41.9) is therefore not a pipeline
problem: check B confirmed our energy path on that model too.

## Cross-checks

- **NPT and NVT α agree** for every model with both. mW: 212 ± 21 vs 214 ± 9.
  ML-mW: 124 ± 30 vs 114 ± 15. ML-BOP: 191 ± 53 vs 181 ± 30. The NVT EOS route
  is 2–3× more precise.
- **The linear-fit intercept is biased high.** The linear intercept sits above
  the directly measured central pressure in every model, because P(ρ) is convex.
  The gap is 26–55 bar for four models and 8 bar for ML-BOP. The pressure gate passes on both measures in every arm, but mW's
  direct value (−42.6) is close to the gate edge. The paper should quote the
  direct value.

## Pre-registered interpretation rule (descriptive only)

- **No model meets both α and κ.** No fixed-potential model, published or ours,
  has α inside the band.
- **The models with the right κ have low α.** The parent and K2 are the only
  models with κ inside ±10%, and both have α of 180–200.
- **The model closest to the α band is far too stiff.** mW comes nearest at
  214 ± 9, about 5 × 10⁻⁶ below the band edge. It gets there with κ 2.3× too
  stiff and dP/dT about 2× too high.

Under the rule, this pattern supports a fixed-potential α–κ trade-off and does not
weaken the rationale for a temperature-dependent term. Strictly, the first half of
the rule is met vacuously, because no model reaches the band. The evidence is the
second half: every model with the right κ has low α.

**The decomposition shows where the deficit lies.** α = κ·(∂P/∂T)_V, and the
experimental value of (∂P/∂T)_V is 5.69 bar/K.
- Models with roughly realistic κ have (∂P/∂T)_V of only 3.4–4.3 bar/K: ML-BOP,
  the parent and K2.
- ML-mW has a similar dP/dT (4.2) but is too stiff, so its α is the lowest.
- mW has a high dP/dT but a very stiff κ, so it reaches α of 214 for the wrong
  reason.

So in every single-site model tested, the missing quantity is the thermal-pressure
coefficient, not compressibility. A temperature-dependent energy term adds to
(∂P/∂T)_V directly, without moving κ to first order.

## Implications for the paper

- **Our models are the best overall.** The parent and K2 have the best tradeoff
  scores of the five, with K2 at 0.52 and the parent at 0.60, against about 1.5
  for the published models. They are the only models that pass κ, cohesion and
  RDF together.
- **mW**: α is closer to the band, but κ is 57% too stiff, dP/dT fails, and the
  pressure is near the gate edge.
- **ML-mW**: the automated refit of mW improves κ over mW (27 vs 19.5) at the cost
  of α (114) and RDF (0.19).
- **ML-BOP**: κ, cohesion and RDF fail at its published parameters.
- **Novelty of the values is not established.** mW's density curve ρ(T) and its
  response functions have been published (e.g. Molinero & Moore 2009; Moore &
  Molinero 2011), so α for mW is not new. What is new is the matched, reproduced,
  same-evaluator comparison of all five models. A literature search is needed
  before any "first" claim.

## Status

Paused. Whether to pursue a temperature-dependent term is the project owner's
decision. No MD or protocol changes follow automatically.
