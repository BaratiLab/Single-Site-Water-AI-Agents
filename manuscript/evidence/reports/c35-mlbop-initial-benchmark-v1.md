# c35 ML-BOP initial benchmark v1

The authorized 39-job initial matrix completed and was analyzed: 3.9 ns of
equilibration plus 7.8 ns of production, or 11.7 ns total. All jobs completed
in one MD attempt, with zero dangerous neighbor builds. The evidence occupies
158,805,745 bytes in the isolated `benchmark` registry.

The canonical JSON report is
`reports/c35-mlbop-initial-benchmark-v1.json`. Its canonical SHA-256, computed
with the `report_sha256` field omitted, is
`1abc017318bc5f8923c2c6259a4b8b96eabfa9341826133a3f31cee37b2b136a`.

## Initial assessment

The frozen precision evaluator returns `extend` for all 39 replicas and asks
for another 7.8 ns of production. No extension was launched: adaptive work was
not part of the initial authorization.

These 200 ps aggregate values are preliminary, not terminal pass/fail results.
The mandatory-property point estimates already miss compressibility,
expansion, cohesion, and RDF RMSE. Pressure, pressure-temperature slope, and
ambient density are point-compatible with their tolerances, but their current
confidence intervals are not wholly inside those tolerances.

## Controller recovery

One completed structure job encountered a controller race during concurrent
artifact attachment. Its final result, thermo series, checkpoint, and all 200
trajectory frames validated. It was committed serially from staging without
rerunning MD. A redundant plan re-import also exposed a mutable-checkpoint
identity issue; recovery bypassed that re-import without changing the frozen
job or implementation.

The three signed candidate evaluations were not modified, and ML-BOP remains
excluded from coefficient Tier B and symbolic-unlock accounting.
