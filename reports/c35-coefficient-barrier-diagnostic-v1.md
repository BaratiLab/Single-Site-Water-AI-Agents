# c35 coefficient-barrier diagnostic v1

This report records the diagnostic interpretation of the completed Tier B run for
candidate `24426b7adf8aac74c1873f014146c0021ebccebba2bbd40beb4b02f19124c8ac`.
It does not reclassify the signed `inconclusive` result and is deliberately not a
formal `coefficient-barrier-report`.

The canonical evidence is
`reports/c35-coefficient-barrier-diagnostic-v1.json`, SHA-256
`dd0001b3394facc338ad4ec84f042dde4b9dddad96437a09a15ac2d837893970`.

## Outcome

All 321 MD jobs completed without a simulation or safety failure. The campaign
used 68,100 ps for this Tier B evaluation. At the 2,000 ps ceiling, all nine EOS
groups remained formally inconclusive because at least one individual pressure
replica had a 95% half-width above 15 bar.

The individual pressure standard errors were 8.43--10.74 bar, all below the
explicit 15 bar limit. Effective sample sizes were 930--1,534 and the maximum
replica-compatibility statistic was 1.98. The formal failure therefore comes from
the additional half-width rule, not a failed trajectory, incompatible replica,
or low effective sample size.

## Diagnostic property result

The final matched aggregate is diagnostic only because the frozen evaluator does
not aggregate a precision-inconclusive run.

| Property | Final estimate | Target | Diagnostic accuracy |
|---|---:|---:|---|
| Pressure | 0.576 +/- 4.078 bar | 1 +/- 50 bar | pass |
| Compressibility | 4.688e-5 +/- 0.063e-5 1/bar | 4.525e-5 +/- 10% | pass |
| Expansion | 1.753e-4 +/- 0.241e-4 1/K | 2.573e-4 +/- 15% | **fail** |
| dP/dT | 3.739 +/- 0.505 bar/K | 5.686 +/- 50% | pass |
| Ambient density | 0.997414 +/- 0.001181 g/cm3 | 0.99705 +/- 0.3% | pass |
| RDF RMSE | 0.126450 +/- 0.000976 | <= 0.15 | pass |
| Cohesion | 44.3966 +/- 0.0094 kJ/mol | 43.9875 +/- 2 kJ/mol | pass |

Expansion is 31.9% below target. Its mean moved by only 0.32% between the 600 ps
and final estimates, while its uncertainty contracted. The final estimate is
3.53 standard errors below the lowest mean that could pass with zero uncertainty.
More sampling is therefore expected to confirm the coefficient-form conflict,
not rescue this candidate.

## Bounded symbolic hypothesis

The proposed first symbolic test makes tetrahedral angular stiffness depend on
smooth local coordination:

```text
delta_E = a * (coordination - 2.536919437948505)
            * (cos_theta + 1/3)^2
```

The existing angular aggregation supplies the smooth radial weights for each
unordered neighbor pair. The initial sensitivity values are `a = -5` and `+5`
kJ/mol per coordination unit, with a proposed search bound of `[-40, +40]`.
This introduces no new neighbor pass and no four-body term.

The hypothesis is that environment-dependent angular stiffness can increase the
temperature response of the open-versus-compact structural balance while
preserving the leader's ambient pressure, cohesion, and RDF accuracy.

The form is falsified at Tier A if both symmetric signs fail a hard gate or show
no material pressure/structure response after safe coefficient recalibration. It
is falsified scientifically at Tier B if expansion does not move toward its
passing interval without breaking a property that currently passes.

## Formal unlock status

Symbolic search is not formally unlocked:

- Coefficient-phase MD used is 282,325 ps, 16.1% of the 1.75 microsecond cap.
- One eligible Tier B evaluation is terminal; the frozen criterion requires 30
  unless the coefficient allocation is exhausted.
- Twenty consecutive eligible candidates without Pareto expansion have not been
  established.
- The required independent thermodynamic, structural, and numerical reviews
  have not been recorded.
- No human approval of a formally eligible barrier-report hash is recorded.

The next campaign action must therefore be an explicit choice between completing
the frozen unlock prerequisites and adopting a new versioned protocol with
different prerequisites. This diagnostic cannot be supplied to
`waterpot optimize unlock-symbolic`.
