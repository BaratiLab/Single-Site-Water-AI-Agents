# Process cost

Time and integration describe the available records. Serial LAMMPS loop and attempt wall times approximate CPU core-hours. They include different amounts of startup and waiting depending on the source. The records cannot recover operating-system CPU time. New integrated MD includes equilibration and production when both are available. Reused trajectories and zero-step archive work do not add integrated ns. Candidate counts are stage-local and can repeat in later stages. The totals therefore use integrated work, with candidate counts and their definitions shown by stage.

## Totals

| Interval | Documented integrated MD, ns | Documented core-hours estimate | Root agent elapsed, h | Input / cached input / output tokens |
|---|---:|---:|---:|---|
| PNAS → c34 | 17.4008 | 0.66 | 9.602 | unavailable |
| c34 → c36 confirmation | 861.134 | 268.032 | 63.985 | 831,855,272 / 824,228,596 / 2,052,119 |
| Post-confirmation matched benchmark and addendum | 612.3 | 268.912 | 15.081 | 49,312,768 / 48,112,500 / 325,418 |

PNAS → c34 includes 16.9805 documented ns for the numbered single-bead campaigns. Its core-hour subtotal covers round-six training loops only. Its elapsed subtotal includes the original c34 manuscript turn. The explicit-site return includes a separately documented 1.8 ns production subtotal with incomplete equilibration accounting, excluded from the integrated sum.

The c34 → c36 confirmation subtotal excludes the later frozen-model comparisons. It includes the Baseline v0 / c34 audit, recovered from four compressed rollouts and the run store, and known c35 screening, Tier B, Track 1 and c36 work. Activity in the archive gap before Baseline v0 and some standalone qualification, exploratory runs and smoke tests have incomplete MD accounting. Earlier sessions and untimed stages make both core-hour and token totals partial.

## MD and candidates by stage

| Stage | Integrated ns | Core-hours estimate | Evaluated candidates or arms | Source and coverage |
|---|---:|---:|---|---|
| PNAS and explicit-site | 0.4203 | unavailable | unavailable | `Pasted text(1).txt:24,125,159` Documented excerpt subtotal: 3 × 100 fs pilots, 135 ps and 285 ps later totals. Full explicit-site integration and candidate count unavailable. Early transcript mentions 20 symbolic expressions at line 107, a different counting unit. |
| v5 electrostatics-free single site | unavailable | unavailable | unavailable | `Pasted text(1).txt:435–451` A 256-site validation campaign is reported. Total integration, candidate count and CPU timing are unavailable. |
| Explicit-site return | unavailable | unavailable | unavailable | `Pasted text(1).txt:537–571,1023` 1.8 ns production is an incomplete aggregate. Additional runs and a 500 ps OPC3 control are visible. Unknown overlap and equilibration prevent an integrated total. |
| Explicit-site manuscript and animation | unavailable | unavailable | unavailable |  |
| Single-bead round 1 | 0.0405 | unavailable | 2 (reported MD pilot variants) | `Pasted text(1).txt:1220–1233`  |
| Single-bead round 2 | unavailable | unavailable | 21 (transcript-reported campaign count) | `Pasted text(1).txt:1268–1296` Includes fixed-Hamiltonian friction calibration and cost tests. Full integrated budget is unavailable. |
| Single-bead round 3 | 2.94 | unavailable | 10 (transcript-reported MD candidates) | `Pasted text(1).txt:1313` Includes independent validation. The ledger lists count in its early search row, with this MD total supplied by the transcript. |
| Single-bead round 4 | 2.87 | unavailable | 0 (additional fit candidates reported) | `manuscript/evidence/campaign-ledger.csv:4; Pasted text(1).txt:1366–1390`  |
| Single-bead round 5 | 3.49 | unavailable | 22 (transcript-reported MD candidates) | `manuscript/evidence/campaign-ledger.csv:5; Pasted text(1).txt:1438`  |
| Single-bead round 6 | 7.64 | 0.66 | 35 (distinct reported search candidates) | `manuscript/evidence/campaign-ledger.csv:6–7; manuscript/evidence/historical/round6_fit/RUN_BUDGET.json:1–7` 7.04 ns training and 0.600 ns reserved c34 validation. One-core equivalent is training loop time only and excludes validation, reference runs and non-loop overhead. Forty LLM-SR trial registrations include repeats. |
| c34 manuscript | unavailable | unavailable | unavailable |  |
| Baseline v0 / c34 audit EOS | 76.6 | 10.585 | 1 (c34 only) | `.waterpot/index.sqlite3 attempts/runs; reports/eos-decision.json` 29 state replicas. Sum of stored successful chunk steps. Two interrupted attempts contribute to the one-core time proxy. Their completed integration is unavailable. |
| Baseline v0 / c34 audit feasibility and pilot | 0.004 | 0.106 | 2 (historical c34 and mW controls) | `.waterpot/index.sqlite3 attempts/runs` Only successful recorded steps are included. Attempt-time proxy includes failures. Production convergence plans remained unexecuted. |
| c35 sensitivity and Tier 0 | 3.72 | unavailable | 24 (distinct signed sensitivity MD candidates) | `.waterpot/c35/optimization/optimization.sqlite3 evaluations` 24 sensitivity and 2257 coefficient-phase Tier 0 static evaluations. Static evaluations contribute zero integrated MD. |
| c35 coefficient Tier A | 214.225 | unavailable | 2,253 (distinct coefficient-phase MD candidates) | `.waterpot/c35/optimization/optimization.sqlite3 evaluations` 2255 positive-duration Tier A records. 2281 registry entries and 2277 distinct MD candidates across sensitivity and all tiers. Exact elapsed candidate job time unavailable in signed evaluations. |
| c35 original Tier B | 206.1 | 83.346 | 3 (repeated finalist arms) | `.waterpot/c35/artifacts/index.sqlite3 attempts/runs` Sums incremental attempt eq and production, avoiding double-counted adaptive trajectories. Static rescoring is zero integrated MD. |
| ML-BOP benchmark qualification and adaptive evaluation | 46.5 | 17.517 | 1 (one published arm across four execution revisions) | `.waterpot/namespaces/benchmark/index.sqlite3 attempts/runs` Stored integrated attempts for execution v3 through v6. Earlier static and standalone qualification work may be missing. |
| Independent c35 and ML-BOP Track 1 | 226.8 | 98.222 | 4 (3 previously screened coefficient models and 1 published comparator) | `manuscript/evidence/campaign-ledger.csv:11` Three coefficient models and ML-BOP. Adaptive chunk records counted once by integrated budget. |
| Bounded symbolic Tier A | 0.465 | unavailable | 3 (evaluated new MD arms) | `reports/c35-bounded-symbolic-tier-a-checkpoint-v2.json:integrated_ps` Two signs and a fresh matched control. |
| Orthogonal symbolic Tier A | 0.31 | unavailable | 2 (evaluated new MD arms) | `reports/c35-symbolic-orthogonal-tier-a-checkpoint-v1.json:new_integrated_ps` Two signs. An already existing matched control is excluded. |
| Symbolic live response | 29.4 | 36.712 | 3 (three response arms including matched control) | `.waterpot/namespaces/symbolic-response-v1/index.sqlite3 attempts/runs`  |
| Coordination-response archive and live test | 0.155 | unavailable | 1 (evaluated new MD arms) | `reports/c35-coordination-response-v1-checkpoint.json:new_integrated_ps` Archive reweighting contributes zero integrated MD. |
| Shell screen and two-direction tail restoring | 0 | unavailable | unavailable | `protocols/c35-shell-angle-screen-v1.json:6–18; protocols/c35-tail-restoring-v1.json:6–25` Archive-only proposal/holdout checks and static run-0 validation. |
| K2 design and Tier A | 0.155 | unavailable | 1 (evaluated new MD arms) | `reports/c35-tail-restoring-k2-v1-checkpoint.json:new_integrated_ps` One nominee live screen. Archive design and static mechanics add no integrated MD. |
| c36 nine-state confirmation | 56.7 | 21.545 | 1 (frozen K2 only; c35 reused) | `manuscript/evidence/campaign-ledger.csv:12` Compares with c35 data already counted in Track 1. |
| New ambient comparator runs | 140.7 | 34.516 | 3 (mW, ML-mW and K2 new arms; frozen c35 and ML-BOP reused) | `manuscript/evidence/campaign-ledger.csv:13` Reused archive arms add no integration to this entry. |
| Extended five-model benchmark | 467.4 | 220.237 | 5 (frozen benchmark arms) | `manuscript/evidence/campaign-ledger.csv:14` Includes NPT density, diffusion and finite-size states. |
| c36 finite-size addendum | 4.2 | 14.159 | 1 (frozen K2 arm) | `manuscript/evidence/campaign-ledger.csv:15` Reuses the central 4096-site density state. |

The round-six early timing is from the aggregate LAMMPS loop record. Later core-hour estimates use single-core attempt elapsed time where the ledger or local store records it. Repeated failed attempts contribute measured time where available. Missing Tier A timings prevent inference of total c35 cost from Tier B alone.

## Agent elapsed time and tokens by stage

Early elapsed time sums visible “Worked for” intervals. Codex elapsed time sums stored completed or interrupted turn durations. Claude elapsed time estimates the union of assistant timestamp spans within human turns, which can include tool waits and omit compute before the first event. User idle time between turns is excluded. Separate review contexts can overlap the root. Version 2 includes all four compressed Baseline v0 rollouts. A recursive search found no other compressed sessions. Input includes cached input. Cached input is shown as a subset.

| Stage | Agent elapsed hours | Input | Cached input | Output | Timing source |
|---|---:|---:|---:|---:|---|
| PNAS and explicit-site | 1.655 | unavailable | unavailable | unavailable | `Pasted text(1).txt:8,39,100,140,304,352` |
| v5 electrostatics-free single site | 0.205 | unavailable | unavailable | unavailable | `Pasted text(1).txt:408` |
| Explicit-site return | 4.4 | unavailable | unavailable | unavailable | `Pasted text(1).txt:460,520,559,591,614,653,673,718,943,1002` |
| Explicit-site manuscript and animation | 0.61 | unavailable | unavailable | unavailable | `Pasted text(1).txt:1056,1087,1130,1155` |
| Single-bead round 1 | 0.165 | unavailable | unavailable | unavailable | `Pasted text(1).txt:1199` |
| Single-bead round 2 | 0.278 | unavailable | unavailable | unavailable | `Pasted text(1).txt:1251` |
| Single-bead round 3 | 0.168 | unavailable | unavailable | unavailable | `Pasted text(1).txt:1309` |
| Single-bead round 4 | 0.345 | unavailable | unavailable | unavailable | `Pasted text(1).txt:1359` |
| Single-bead round 5 | 0.563 | unavailable | unavailable | unavailable | `Pasted text(1).txt:1431` |
| Single-bead round 6 | 0.978 | unavailable | unavailable | unavailable | `Pasted text(1).txt:1494` |
| c34 manuscript | 0.236 | unavailable | unavailable | unavailable | `Pasted text(1).txt:1530` |
| Baseline v0 / c34 audit | 8.634 | 162,136,620 | 161,236,608 | 323,119 | `~/.codex/sessions/2026/11/13/rollout-2026-11-13T15-18-55-01a1d690-2e34-7752-9c1d-95f879058aa6.jsonl.zst` `~/.codex/sessions/2026/11/13/rollout-2026-11-13T15-52-47-01a1d6af-2e59-72e1-bb54-83a04ead48c0.jsonl.zst` `~/.codex/sessions/2026/11/13/rollout-2026-11-13T21-22-44-01a1d7dd-425a-75f2-b0b2-35ab2e04b2cb.jsonl.zst` `~/.codex/sessions/2026/11/14/rollout-2026-11-14T00-30-24-01a1d889-12d4-7f10-9683-8db3f8dcb86f.jsonl.zst` |
| c35 setup, sensitivity and pilot | 2.415 | 50,823,154 | 50,381,568 | 253,664 | `~/.codex/sessions/2026/11/15/rollout-2026-11-15T12-46-31-01a1e051-5e56-76f2-a101-286c15fc7b55.jsonl` |
| c35 coefficient optimization | 24.942 | 197,230,997 | 195,860,864 | 280,824 | `~/.codex/sessions/2026/11/15/rollout-2026-11-15T12-46-31-01a1e051-5e56-76f2-a101-286c15fc7b55.jsonl` |
| c35 Tier B and symbolic unlock | 5.017 | 121,233,625 | 120,277,504 | 398,811 | `~/.codex/sessions/2026/11/15/rollout-2026-11-15T12-46-31-01a1e051-5e56-76f2-a101-286c15fc7b55.jsonl` |
| c35 maintenance and handoff | 0.281 | 4,797,918 | 4,719,744 | 24,472 | `~/.codex/sessions/2026/11/15/rollout-2026-11-15T12-46-31-01a1e051-5e56-76f2-a101-286c15fc7b55.jsonl` |
| Tier B precision audit | 2.24 | 19,193,705 | 18,704,000 | 71,634 | `~/.codex/sessions/2026/11/19/rollout-2026-11-19T15-04-45-01a1f569-5dda-7663-9022-20d2c687c0f5.jsonl` |
| ML-BOP matched qualification and adaptive evaluation | 13.537 | 107,537,792 | 106,774,400 | 230,155 | `~/.codex/sessions/2026/11/19/rollout-2026-11-19T15-04-45-01a1f569-5dda-7663-9022-20d2c687c0f5.jsonl` |
| Track 1 matched confirmation | 0.691 | 22,309,203 | 21,457,792 | 84,059 | `~/.codex/sessions/2026/11/19/rollout-2026-11-19T15-04-45-01a1f569-5dda-7663-9022-20d2c687c0f5.jsonl` |
| Parallel publication and phase-test discussion | 0.162 | 2,341,686 | 2,203,136 | 18,586 | `~/.codex/sessions/2026/11/20/rollout-2026-11-20T23-34-16-01a1fc62-329f-7671-b79e-4ad7b181d1a6.jsonl` |
| Orthogonal symbolic basis and Tier A | 0.78 | 11,685,860 | 11,566,976 | 29,556 | `~/.codex/sessions/2026/11/21/rollout-2026-11-21T10-51-39-01a1fece-5c53-71f1-808b-85e9cbe42ead.jsonl` |
| Symbolic live response | 4.319 | 92,565,105 | 91,818,112 | 91,734 | `~/.codex/sessions/2026/11/21/rollout-2026-11-21T10-51-39-01a1fece-5c53-71f1-808b-85e9cbe42ead.jsonl` |
| Symbolic outcome and next design | 0.22 | 9,306,881 | 9,191,424 | 30,826 | `~/.codex/sessions/2026/11/21/rollout-2026-11-21T10-51-39-01a1fece-5c53-71f1-808b-85e9cbe42ead.jsonl` |
| Coordination and shell screens | 0.169 | 5,700,548 | 5,458,618 | 70,244 | `~/.claude/projects/-home-arz2-Single-site-water-potential/537a5224-7ba2-49a4-af8f-7e431b2f069c.jsonl` |
| Tail restoring | 0.07 | 2,875,061 | 2,839,885 | 27,940 | `~/.claude/projects/-home-arz2-Single-site-water-potential/537a5224-7ba2-49a4-af8f-7e431b2f069c.jsonl` |
| K2 design, Tier A and confirmation | 0.509 | 22,117,117 | 21,737,965 | 116,495 | `~/.claude/projects/-home-arz2-Single-site-water-potential/537a5224-7ba2-49a4-af8f-7e431b2f069c.jsonl` |
| Published ambient baseline | 2.703 | 15,918,213 | 15,492,374 | 107,834 | `~/.claude/projects/-home-arz2-Single-site-water-potential/537a5224-7ba2-49a4-af8f-7e431b2f069c.jsonl` |
| Extended five-model benchmark and reporting | 9.943 | 26,322,105 | 25,662,597 | 186,352 | `~/.claude/projects/-home-arz2-Single-site-water-potential/537a5224-7ba2-49a4-af8f-7e431b2f069c.jsonl` |
| c36 finite-size addendum | 2.436 | 7,072,450 | 6,957,529 | 31,232 | `~/.claude/projects/-home-arz2-Single-site-water-potential/537a5224-7ba2-49a4-af8f-7e431b2f069c.jsonl` |
| Codex specialist / literature reviews | 0.1 | 1,916,444 | 1,768,448 | 14,960 | Individual rollout citations and token counts in the JSON. |
| Claude published-reference reviews | 0.085 | 1,349,867 | 1,133,389 | 32,080 | Individual rollout citations and token counts in the JSON. |
