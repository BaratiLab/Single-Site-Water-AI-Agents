# c35 Tier B review reconciliation

Three independent read-only reviews examined the final coefficient-leader
evidence. They used three Codex tasks and no MD time. The exact task records,
resolved models, prompts, responses, and evidence IDs are preserved in the
adjacent JSON review files.

## Decision

The reconciled action is **audit**. No candidate is promoted, no symbolic form is
registered, and the signed Tier B result remains `inconclusive`.

All reviewers agree that the selected leader has a persistent thermal-response
shortfall. They also agree that this one leader does not establish a barrier
across the complete coefficient family and that symbolic unlock is not formally
eligible.

The structural reviewer supports continuing after eligibility and matched
falsification tests. The thermodynamic and numerical reviewers require an audit
first. The conservative audit decision controls because estimator and
numerical-safety questions could invalidate a downstream symbolic choice.

## Important correction to the interpretation

The diagnostic expansion is exactly

```text
compressibility * constant-density pressure-temperature slope
```

for the fitted EOS. Expansion and `dP/dT` are therefore the same response viewed
through the fitted compressibility, not independent evidence. The archived 1-bar
NPT density curve is the appropriate independent cross-check.

The reviews also found that a good scalar RDF RMSE and cohesion at one state can
hide compensating populations of open and compact environments. Coordination
and tetrahedral-order distributions across temperature are more informative for
the proposed mechanism than their single-state means.

## Symbolic proposal status

Coordination-dependent angular stiffness remains physically plausible, but its
sign and benefit are unknown. The earlier `[-40,40]` coefficient interval is not
approved: the symbolic correction is outside the baseline angular-polynomial
positivity check and can grow rapidly with local occupancy. Static total-energy
and force analysis must establish a safe bound first.

## Required audit sequence

1. Compute an independent NPT expansion estimate with replica-level uncertainty.
2. Audit EOS stationarity, block-size sensitivity, replica statistics, fit
   conditioning, and uncertainty propagation.
3. Audit energy and force bounds for both signs of the symbolic correction.

None of these steps launches MD or changes the frozen signed evidence.
