# c35 post-audit campaign decision v1

The campaign should continue in the frozen **coefficient phase**. The audits
corroborate the current leader's thermal-expansion deficit, but one completed
Tier B candidate is not enough to show that the complete coefficient space is
exhausted. Symbolic search remains locked.

The canonical record is
`reports/c35-post-audit-campaign-decision-v1.json`, SHA-256
`93fbe071c0b01879bd09d38cf93ddce9bd965e7e8b1b66f805b97d778845bf8d`.

## What the audits established

- The leader's expansion coefficient is approximately `1.75e-4 1/K`, below
  the zero-uncertainty passing floor of `2.187e-4 1/K`.
- The independent NPT estimate agrees with the EOS estimate.
- Block-size, bootstrap, and quadratic-fit checks do not remove the deficit.
- The global linear-EOS intercept masks the directly measured central-state
  pressure, so future evaluator reporting must keep those quantities separate.
- The proposed coordination-dependent angular term now has fail-closed runtime
  guards. Only the symmetric `a = -5` and `+5` sensitivity amplitudes are
  statically qualified; the full `[-40, +40]` interval is not approved.

These findings justify the symbolic hypothesis as a future falsifiable test.
They do not authorize that test yet.

## Why symbolic search is still locked

| Frozen requirement | Current state | Result |
|---|---|---|
| 30 eligible coefficient Tier B results or 1.75 microseconds exhausted | 1 terminal result; 0.306 microseconds consumed or reserved | fail |
| 20 consecutive eligible candidates without Pareto expansion | not established | fail |
| conflict unresolved across coefficient bounds | shown for one leader only | fail |
| three independent reviews | recorded | pass |
| human approval of an eligible barrier-report hash | no approval; no formal barrier report | fail |

Tier A rejections do not count as eligible Tier B stagnation evidence.

## Budget and storage position

The coefficient phase has consumed `282,325 ps` and reserved another
`23,400 ps` for the two queued evaluations. This leaves `1,444,275 ps`
uncommitted inside the `1,750,000 ps` coefficient allocation. Total charged MD
is `309,445 ps` of the `5,000,000 ps` global cap.

The artifact catalog contains 1.30 GB in 17,052 objects. The filesystem has
22.95 GB free and no active artifact-byte reservations. This is sufficient for
the next initial Tier B plan, subject to the normal per-job preflight checks.

## Next deterministic work

The two previously promoted evaluations have no registered runs and no imported
plans, so they are not bound to stale evaluator code. Fresh plans resolve to the
current Tier B implementation SHA-256
`f9ce1e90f738d43f1907a6f6af2b64dee037bcbe58aff0e93c4c9af87af114f9`.

1. Run the exact c34 sentinel, evaluation
   `0eed4e87a60db3c625b23ba495f781d3bb4c3d303277f7ab2e8ff3ef54b2109e`.
2. Then run the `radial_core = +0.1` candidate, evaluation
   `67306bcaaadb3de14276286ee0a5babdfb103893544b7775a79e18f2cc3ac082`.

Each initial plan contains 39 jobs and has `11,700 ps` already reserved. The
adaptive supervisor may request deterministic 200 ps extensions only after
atomically reserving their additional MD budget.

The older workflow row still says `coefficients-running` even though its linked
optimizer campaign is complete. This is stale bookkeeping, not a blocker for
the existing Tier B queue; it must be reconciled before launching another
coefficient optimizer campaign.

No simulations were launched, no campaign records were changed, and no approval
was inferred while producing this decision.
