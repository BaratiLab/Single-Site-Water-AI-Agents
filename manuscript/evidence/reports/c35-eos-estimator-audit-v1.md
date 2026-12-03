# c35 EOS estimator audit

This read-only audit recomputes the completed 3x3 NVT pressure surface from
the immutable 2 ns trajectories. It does not change the signed Tier B result.

## Reproduction and stationarity

All 27 terminal EOS replicas and 297 source artifacts were verified. The archived pressure means, standard errors, and effective sample sizes were reproduced.

The largest first-half versus second-half difference was 3.000 sigma; 0 of 27 exceeded 3 sigma. The largest first-quarter versus last-quarter difference was 2.529 sigma; 0 exceeded 3 sigma.

## Estimator sensitivity

The frozen 1 ps blocking estimate gives alpha = 0.00017528584 K^-1. Changing the analysis block duration from 0.5 to 16 ps leaves the fitted alpha in [0.00017528584, 0.00017528584] K^-1. Blocking changes uncertainty, not the pressure means, so the central EOS fit is effectively unchanged.

The first and second trajectory halves give 0.00018272195 and 0.00016785248 K^-1. Leaving out one replica globally gives [0.00016795774, 0.00018044556] K^-1. The maximum pairwise replica discrepancy is 1.977 sigma.

## Fit and bootstrap

The design has full rank. Its raw condition number is 571.4, but the standardized condition number is 1.021; the apparent raw conditioning is caused by unlike density and temperature units, not collinearity.

However, the global linear surface has real lack of fit: 4 of nine state residuals exceed 3 sigma, with a maximum of 7.794 sigma. Its 0.576 bar intercept masks a direct central-state pressure of -27.214 +/- 7.241 bar. The quadratic fit absorbs most of this curvature but still gives essentially the same low expansion.

A deterministic hierarchical 10 ps block bootstrap gives alpha = 0.00017534251 K^-1 with a 95% percentile interval [0.0001443775, 0.00020589656] K^-1. The zero-uncertainty passing floor is 0.00021869432 K^-1.

## Conclusion

No threshold-crossing stationarity, replica-compatibility, or rank-deficiency problem explains the low expansion; one half-trajectory comparison is borderline at 3.000 sigma. Reasonable blocking, replica omission, weighted fitting, quadratic fitting, and trajectory resampling leave the deficit in place. Because the frozen per-replica precision gate still failed, the signed Tier B disposition remains `inconclusive`; this audit strengthens the diagnostic conclusion that the selected leader has a real expansion shortfall. It also identifies a separate evaluator defect: a future versioned protocol should not use only the global-linear intercept as central pressure when the pressure surface has significant curvature.
