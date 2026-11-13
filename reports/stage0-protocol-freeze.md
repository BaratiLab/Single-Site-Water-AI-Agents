# Stage 0 protocol freeze

Status: **complete for planning; no production simulations executed**.

## EOS v2

The pressure audit remains a 3×3 fixed-density NVT design with three replicas
per state and five at the center, for 29 runs. Jobs are ordered by replica
round rather than by state to reduce host-time confounding. A pressure target
uses absolute standard error (15 bar) instead of relative error, which is
ill-defined near the intended one-bar objective. Initial production is 200 ps,
extension occurs in 200 ps chunks, and the hard ceiling is 2 ns. The protocol
requires ESS, replica-compatibility, residual-degree-of-freedom, and
leave-one-state-out diagnostics.

## Convergence v2

The revised design has 22 unique physical production conditions with three
replicas each, plus two 32,768-site feasibility checks: 68 jobs total.

- Reference NVT and NPT finite-size conditions cover 512, 4,096, and
  conditionally 32,768 sites.
- Timestep, thermostat, and barostat sensitivities use a one-factor-at-a-time
  design at 512 sites.
- Thermal expansion is identifiable from NPT states at 288.15, 298.15, and
  308.15 K for 512 and 4,096 sites.
- RDF is explicitly sampled in NVT at 295.15 K for 512 and 4,096 sites.
- The six 32,768-site production replicas depend on successful ensemble-specific
  1,000-step feasibility checks with wall-time and memory limits.
- Larger cells are constructed deterministically from the frozen 512-site cell:
  2×2×2 for 4,096 sites and 4×4×4 for 32,768 sites. Statistical replicas share
  coordinates within a size but receive independently seeded velocities.

Identical reference conditions are reused across purposes. For example, the
512-site central NPT replicas support finite-size, timestep, thermostat,
barostat, and thermal-expansion analyses without duplicate integration.

## Benchmark v2

The matched schedule retains seven interleaved repetitions at three sizes.
Native mW and frozen c34 account for 42 required timing slots. The 21 optimized
alias slots are conditional on equivalence to frozen c34, with explicit energy,
force, and virial tolerances. One physical core, disabled measured-step output,
paired starting states, and complete host/build/neighbor recording are
mandatory. Each slot starts from the common coordinates, uses a repetition-wise
velocity seed shared by all models, prepares for 3 ps in NVT at 298.15 K with
100 fs damping, and times an uninterrupted 10 ps NVE segment. This reproduces
the archived timing structure while making the execution contract explicit.
All 21 slots at 32,768 sites also depend on successful completion of the
frozen-c34 NVT feasibility job. NVT is the relevant gate because the benchmark
uses a fixed starting cell; c34 is the limiting serial implementation. The
optimized alias remains not implemented and therefore cannot execute on an
equivalence claim alone.

## Gate to Stage 1

Stage 1 may implement rendering and execution only against v2 protocols. The
runner must preserve job IDs, honor dependencies, distinguish feasibility from
production, enforce feasibility wall-time and memory limits, enforce the 25 GiB
cap, implement the benchmark's NVT-to-NVE timing boundary exactly, and never
interpret a planned job as a completed run.
