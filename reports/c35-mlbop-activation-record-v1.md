# c35 ML-BOP activation record v1

The numerically qualified ML-BOP path is activated for the separately
accounted, matched physical-model benchmark. The authorized initial matrix is
39 jobs and 11.7 ns total MD, with at most eight single-core jobs running at
once.

The canonical JSON record is
`reports/c35-mlbop-activation-record-v1.json`. Its canonical SHA-256, computed
with the `report_sha256` field omitted, is
`d37936c7ad8f0b1eb14982286fdccaa023af31bfe34f79a04085061863303d3c`.

## Boundary guarantees

- The jobs can register, execute, and be analyzed only in the physically
  isolated `benchmark` namespace.
- ML-BOP results do not count toward coefficient Tier B or symbolic unlock.
- The three signed candidate evaluations remain immutable.
- This authorization covers only the 39 initial jobs. Adaptive extensions
  require a separate decision after the initial assessment.
- No production MD ran while constructing or verifying this activation
  record.

Focused verification passed 26 tests; the complete suite passed 184 tests.
