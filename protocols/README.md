# Campaign protocol index

## Manuscript campaigns

| Campaign | Scientific protocol | Results |
|---|---|---|
| c35 Track 1 confirmation | [Confirmation plan](c35-track1-confirmation-v1.json) | [Terminal comparison](../reports/c35-track1-terminal-comparison-v1.json) |
| c36/K2 confirmation | [Confirmation plan](c35-k2-confirmation-v1.json) | [K2 confirmation report](../reports/c35-k2-confirmation-v1.json) |
| Published baselines | [Baseline comparison plan](c35-published-baselines-v1.json) | [Published baselines report](../reports/c35-published-baselines-v1.json) |
| Extended scientific benchmark | [Benchmark v2 plan](c35-benchmark-v2.json) | [Benchmark v2 report](../reports/c35-benchmark-v2.json) |
| Lineage benchmark | [Lineage comparison plan](c35-lineage-benchmark-v1.json) | [Lineage benchmark report](../reports/c35-lineage-benchmark-v1.json) |
| Ice coexistence | [Base v3 plan](ice-coexistence-v3.json) · [Deviation 1](ice-coexistence-v3-deviation-1.json) · [Deviation 2](ice-coexistence-v3-deviation-2.json) | [v3 report with deviation 2](../reports/ice-coexistence-v3-deviation-2.json) |

Execution profiles specify how jobs run. Seed manifests record the seeds
assigned to jobs and replicas. Activation records identify the frozen inputs
and scope of an authorized launch. Deviation records document changes to a
frozen plan and preserve the original for comparison. Read those companion
records alongside the scientific protocol when reproducing a campaign.

Reports and the run store record execution status. The artifact policy
explains how the store connects runs with model, protocol, and output
checksums. [Artifact and retention policy](../docs/ARTIFACT_POLICY.md)

## c34 baseline audit (Baseline v0)

The three v2 files below are the frozen Stage 0 protocols and CLI defaults
for the c34 baseline audit. Their v1 counterparts are retained for audit
history. For example, `convergence-v1.json` omitted temperature from generated
jobs, so it could not identify the requested 295.15 K RDF or thermal expansion
calculation. [c34 baseline audit runbook](../docs/RUNBOOK.md)

| Protocol | Planned jobs | Qualification |
|---|---:|---|
| [EOS v2](eos-v2.json) | 29 | 27 grid replicas plus two extra central replicas |
| [Convergence v2](convergence-v2.json) | 68 | 66 production jobs plus two large-size feasibility checks |
| [CPU timing v2](benchmark-v2.json) | 63 slots | 42 required timings plus 21 equivalence-conditional alias timings |

`benchmark-v2.json` defines the c34 CPU timing audit.
`c35-benchmark-v2.json` defines the later scientific benchmark linked above.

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
