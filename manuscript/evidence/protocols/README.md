# Baseline v0 protocol registry

The `*-v2.json` files are the frozen Stage 0 protocols for new execution. The
v1 files are retained as audit history but must not be used for production:
`convergence-v1.json` did not place temperature into generated jobs and could
not identify the requested 295.15 K RDF or thermal expansion calculation.

| Protocol | Planned jobs | Qualification |
|---|---:|---|
| `eos-v2.json` | 29 | 27 grid replicas plus two extra central replicas |
| `convergence-v2.json` | 68 | 66 production jobs plus two large-size feasibility checks |
| `benchmark-v2.json` | 63 slots | 42 required timings plus 21 equivalence-conditional alias timings |

Plans are deterministic: identical protocol content yields identical job IDs,
ordering, seeds, and dependencies. Physically identical convergence requests
are deduplicated and carry multiple analysis purposes. The 32,768-site
benchmark slots explicitly require the frozen-c34 NVT feasibility job; changing
that job therefore requires refreezing the benchmark dependency and hashes.
Benchmark jobs also carry their exact LAMMPS pair mapping, paired velocity seed,
3 ps NVT preparation, 10 ps NVE measurement, neighbor settings, output policy,
timing scope, validity rules, and metric definitions. The optimized alias is a
non-executable placeholder until both an implementation and equivalence record
exist.

No protocol file is evidence that a simulation ran. Execution status belongs
in the provenance database and content-addressed artifact store.
