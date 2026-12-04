# How much sampling does the c35 expansion comparison need?

The nine-state production fit projects **3.9 ns per replica per state** to reach the existing single-model expansion precision goal. The comparison against the locked parent has a separate uncertainty floor. For three replicas, its nine-state 95% half-width is already 27.0 × 10⁻⁶ K⁻¹. A candidate-only extension cannot resolve the campaign's minimum gain of 9.648 × 10⁻⁶ K⁻¹ by the independent-arm difference test.

## Replay of the existing trajectories

The input comprised all 540,000 pressure/temperature records in the 27 parent trajectories, covering 54 ns of production after equilibration. The analysis verified the content hashes and continuity of the production steps. It partitioned each trajectory into nonoverlapping windows, keeping state, seed and time order. For each window, it fitted the same linear pressure equation of state to either the five-state cross or the nine-state temperature–density grid. The production fit uses target temperatures. For the one-replica Tier A diagnostic we also fitted the recorded window-average temperatures, as the live sensitivity evaluator does.

For uncertainty, we used 1 ps pressure blocks, the existing autocorrelation rule within each trajectory, and the larger of within-replica and between-replica standard errors for each state. Propagation through the expansion fit reproduced both archived 2 ns estimates and their uncertainties. Each entry below is the median estimated 95% half-width for three replicas, in 10⁻⁶ K⁻¹. There is only one complete three-replica window at 2 ns.

| Production per replica per state | Three-replica windows | Five states | Nine states |
|---:|---:|---:|---:|
| 20 ps | 100 | 395 | 238 |
| 100 ps | 20 | 189 | 107 |
| 200 ps | 10 | 127 | 78 |
| 500 ps | 4 | 90 | 51 |
| 1 ns | 2 | 72 | 37 |
| 2 ns | 1 | 55.6 | 27.0 |

For the five-state, one-replica, 20 ps replay, 90 of 300 windows returned a negative expansion. The middle 95% of the point estimates ran from −478 to +870 × 10⁻⁶ K⁻¹. Central pressure fell outside 1 ± 50 bar in 61% of windows, and compressibility fell outside its accepted range in 51%. The better-sampled parent passes both of those gates. At 200 ps, the corresponding single-replica rates were 3% negative expansion, 23% pressure misses and 7% compressibility misses across 30 windows. These frequencies describe equilibrated parent windows. The live Tier A uses a different thermostat and a shorter warm-up, and any two adjacent windows can retain correlations.

## Sample size depends on the decision

The units below are **ns of production per state per replica**, with three independent replicas for each model. Projections use the observed 2 ns widths and assume a stationary variance inversely proportional to simulation time and a candidate with parent-like noise. On nine states, the observed median width times √(duration in ns) ranged from 34 to 38 × 10⁻⁶ K⁻¹ √ns across the tested lengths. Long extrapolations should be read as cost scales.

| Nine-state objective | Production needed |
|---|---:|
| Single-model 95% half-width ≤19.30 × 10⁻⁶ K⁻¹ | 3.90 ns per replica per state, about 105 ns total |
| Detect a true +75.30 × 10⁻⁶ K⁻¹ gain, enough to reach the target mean | 1.05 ns on each of two equally sampled models, or 0.71 ns on the candidate using the existing 2 ns parent |
| Detect a true +36.71 × 10⁻⁶ K⁻¹ gain, enough to reach the lower accuracy edge | 4.41 ns on each of two equally sampled models |
| Detect a true +9.648 × 10⁻⁶ K⁻¹ gain, the minimum meaningful effect | About 64 ns on each of two equally sampled models, about 3.45 μs total |

The difference rows give approximately 80% power for a two-sided 5% test against zero. Requiring only that the expected 95% difference half-width equal the effect yields about 50% power and would suggest just 31 ns in the last row. The full promotion decision also requires an observed minimum improvement and protected properties. If the true effect equals the minimum, the point-estimate cutoff alone caps the chance of passing that criterion near 50% under symmetric noise. A true mean at the accuracy edge likewise leaves no margin for a confidence interval entirely inside the acceptable band.

For a one-model half-width \(H_2\) observed at 2 ns, the projected width at \(t\) ns is \(H_2\sqrt{2/t}\). Difference widths add in quadrature. For 80% power, the true gain must be about \((1.96+0.842)/1.96\) times the difference half-width. With the nine-state parent fixed, the best possible 80%-power detection floor is **38.5 × 10⁻⁶ K⁻¹** even with arbitrarily long candidate sampling. With both models sampled equally at 2, 4 or 6 ns, the corresponding detectable gains are 54.5, 38.5 and 31.5 × 10⁻⁶ K⁻¹. On five states the fixed-parent floor is 79.5 × 10⁻⁶ K⁻¹, and the single-model precision target would take about 16.6 ns per replica per state.

As a check on pairing, the two previous linear candidates provided three matched seeds for each of the five states. In their common initial 200 ps, paired 20 ps differences had 1.06–1.17 times the standard deviation expected from independent arms. The 50 ps diagnostic also showed no gain. This small pilot gives no basis for budgeting a variance discount from matched seeds. At the corrected adaptive checkpoints, their reported independent-arm difference half-widths were 65.8 and 70.8 × 10⁻⁶ K⁻¹. Only selected temperature states had reached the 2 ns ceiling.

## Budget implication

Use the 20 ps production segments to check mechanics, structure and gross failures. A single short-window pressure or expansion miss provides weak evidence of an equilibrium regression. For a candidate expected to make a substantial change, use the nine-state design with three replicas and a 2 ns review. At that review, use the measured candidate variance and the locked parent's uncertainty to decide whether extending can answer the question.

For finalist precision, about 4 ns is the parent-based planning value. Across the four archived nine-state models the same projection ranges from 2.5 to 4.7 ns. In the parent, 99.8% of the propagated expansion variance came from the six states at 288.15 and 308.15 K. Keeping the three 298.15 K states at 2 ns and extending the six outer-temperature states to 4 ns projects a half-width of 19.08 × 10⁻⁶ K⁻¹ at 90 ns total per model. That leaves little margin against the 19.30 goal. Check the actual interval and the other property gates before using a 6 ns contingency. The hypothetical two-model budgets quantify the cost of small-effect confirmation. The existing parent stays locked.

The [machine-readable analysis](c35-sampling-precision-v1.json) includes every window length, both replica counts, variance shares, source fingerprints and power scenarios. Reproduce it with `python scripts/analyze_c35_sampling_precision.py` from the project root.
