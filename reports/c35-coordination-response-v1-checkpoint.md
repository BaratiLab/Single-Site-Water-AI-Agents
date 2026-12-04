# Local coordination candidate, Tier A checkpoint

**Decision.** Retain the locked c35 parent, evaluation `786c9e00`. Candidate `b5c2204c` passed Tier 0. Its live Tier A expansion improvement was smaller than its paired uncertainty, and its ambient pressure and compressibility fell outside the protected intervals. The campaign reached the Tier A pause after 155 ps of new dynamics.

## Potential and selection

The new site energy is

\[
U=U_{\rm parent}+0.05\ {\rm kJ/mol}\sum_i [G(n_i)-G(0)],\qquad
G(n)=\exp[-(n-2.55)^2/(2\times0.50^2)].
\]

Here \(n_i\) is the parent's smooth coordination count. This correction makes environments around coordination 2.55 slightly more costly. It is bounded at high coordination, gives zero correction to an isolated site and retains the parent's angular stiffness.

The search compared 120 single Gaussians and differences of Gaussians using 2,160 parent snapshots across nine NVT states. Each replica supplied 80 snapshots at 25 ps spacing. We estimated the change in Helmholtz free energy by exponential reweighting and used derivatives across box volumes and temperatures to predict changes in pressure, compressibility and expansion. The absolute property estimates use the common locked Track 1 parent as their reference.

Replicas 0 and 1 determined the ranking. Four forms met the overlap, pressure and compressibility criteria in each training replica. We froze the form with the best worst-replica expansion improvement before evaluating its response on replica 2. Candidate selection used the pressure and compressibility intervals and allowed a sub-threshold training effect to receive a live diagnostic. The point gains for the selected form were 8.2 and 9.5 in units of \(10^{-6}\ {\rm K}^{-1}\), compared with a minimum meaningful gain of 9.648.

## Evidence from the reserved replica

| Estimator, using the same 720 snapshots | Predicted expansion (10⁻⁶ K⁻¹) | Improvement toward target (10⁻⁶ K⁻¹) | 95% bootstrap interval for improvement |
|---|---:|---:|---:|
| Volume derivatives of reweighted free energies | 193.0 | +11.0 | +3.4 to +18.4 |
| Reweighted simulator virial | 164.6 | −17.4 | −55.3 to +19.4 |

The minimum effective weight count was 99.1% of the 80 frames per state. The independent implementation of the energy agreed with the simulator to within \(7.3\times10^{-11}\) kJ/mol for the entire box. The sign disagreement persisted across estimators despite this agreement. The bootstrap intervals describe repeated blocks within the reserved replica conditional on the locked parent anchor. They exclude uncertainty in the anchor and systematic error from volume interpolation.

## Matched live dynamics

The candidate passed all 15 Tier 0 checks. We ran the frozen 512-site, five-state protocol using the archived control's seed and initial configuration. Each state received 10 ps of equilibration and 20 ps of NVT production. The central state also received 5 ps of NVE. We reused the 155 ps zero-amplitude control with verified parent parity. Each completed state was saved before the final analysis.

| Property | Locked parent¹ | Matched short control | Live candidate | Acceptance target |
|---|---:|---:|---:|---:|
| Pressure (bar) | −1.76 | 58.38 | −96.96 | 1 ± 50 |
| Compressibility (10⁻⁶ bar⁻¹) | 47.17 | 36.22 | 39.69 | 45.25 ± 10% |
| Expansion (10⁻⁶ K⁻¹) | 181.99 | −211.71 | 49.85 | 257.29 ± 15% |
| Pressure–temperature slope (bar/K) | 3.858 | −5.846 | 1.256 | Increasing toward 5.686 |
| Cohesion (kJ/mol) | 44.397 | 44.283 | 44.219 | 43.9875 ± 2 |
| RDF RMSE | 0.12645 | 0.12749 | 0.12692 | ≤ 0.15 |

¹ Locked parent EOS results use three 2 ns replicas per state. Its cohesion and RDF values come from the existing matched non-EOS benchmark. The short control defines the paired comparison.

Both live expansion estimates were below target, so the movement toward target was +261.56 × 10⁻⁶ K⁻¹. The paired 95% half-width from ten matched blocks was 1,137.82 × 10⁻⁶ K⁻¹. The candidate passed the runtime guards, cohesion and RDF criteria. Its recorded energy was −44.847 kJ/mol per site and tetrahedral order was 0.72733. The short control also missed the pressure and compressibility intervals, limiting what can be inferred about equilibrium values from this test.

The locked parent remains about 37 × 10⁻⁶ K⁻¹ below the lower edge of the acceptable expansion interval. Even the favorable archived point prediction closes only about 11 × 10⁻⁶ K⁻¹ of that gap. Before another live search, the stored parent trajectories can be used to measure how consistently the screening estimator recovers the known parent EOS as the sampling window changes.

Checkpoint checksum `297a077ffdc556fc36e05e30addfd91cf3d0dae29becf9f3afa66dc14348e050`. The [selection record](c35-coordination-response-v1-selection.json), [archive screen](c35-coordination-response-v1-screen.json), [virial cross-check](c35-coordination-response-v1-virial.json) and [live checkpoint](c35-coordination-response-v1-checkpoint.json) contain the full estimates and provenance.
