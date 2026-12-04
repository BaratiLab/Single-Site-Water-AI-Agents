# c35 Tier B shadow concurrency benchmark

This provisional benchmark ran outside campaign evidence while the live c34
evaluation continued with four workers. It does not change the active protocol.

| Mode | Execution time | Throughput | Retained artifacts |
|---|---:|---:|---:|
| 4 workers | 834.79 s | 248.40 ns/day | 32.1 MiB |
| 8 workers | 427.05 s | 485.56 ns/day | 32.1 MiB |

Observed speedup: **1.955x**
Scaling efficiency from 4 to 8: **97.7%**
Exact observable equivalence: **pass**

Duplicate benchmark MD: 4800 ps
This compute is charged to the recovery contingency by this report, not the live registry.
Temporary execution artifacts were deleted after the signed summary was written.

Recommendation: **prepare-versioned-eight-worker-protocol**

Eight workers achieved at least 1.6x speedup with exact matched observables; a versioned execution-only protocol may be prepared after c34 finishes.
