# c35 ML-BOP extension-round-1 activation

The first adaptive continuation round is authorized for all 39 ML-BOP
replicas. Each job continues from its validated 200 ps checkpoint to 400 ps
production, adding 200 ps without rerunning equilibration. The bounded round
adds 7.8 ns production in the isolated `benchmark` registry.

The canonical JSON report is
`reports/c35-mlbop-extension-round1-activation-v1.json`. Its canonical SHA-256,
computed with `report_sha256` omitted, is
`eeaa7713bf227e2e004682ab77efcdbded65d66a5e7b1de0ba2c33791f47ee66`.

Two controller-only fixes are versioned into this execution identity: usage
scans tolerate atomic `.partial` renames, and terminal checkpoint state is
excluded from immutable request identity. Neither fix changes the model,
trajectory, observables, or scientific tolerances.

Focused verification passed 29 tests and the full suite passed 188 tests. No
MD ran while constructing this activation record. Later extension rounds
remain unauthorized.
