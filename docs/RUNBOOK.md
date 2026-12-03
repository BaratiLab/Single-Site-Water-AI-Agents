# c34 baseline audit runbook

These commands cover the c34 baseline audit (Baseline v0). The protocol index
links to the later campaigns and their results. [Protocol index](../protocols/README.md)

```sh
python -m pip install -e .
waterpot env doctor
waterpot release verify
waterpot audit mechanics
mkdir -p runs
waterpot audit eos protocols/eos-v2.json --output runs/eos-plan.json
waterpot audit convergence protocols/convergence-v2.json --output runs/convergence-plan.json
waterpot benchmark cpu protocols/benchmark-v2.json --output runs/benchmark-plan.json
waterpot analyze RUN_ID
waterpot report baseline-v0
```

For this audit, the v2 EOS, convergence, and CPU benchmark protocols are the
production definitions and CLI defaults. Their v1 counterparts document
earlier audit plans. Campaign commands produce deterministic,
content-identifiable run plans. Stage 1 execution uses the official LAMMPS
Python interface.

```sh
waterpot campaign import runs/convergence-plan.json
waterpot campaign preflight runs/convergence-plan.json
waterpot campaign pilot
waterpot campaign run runs/convergence-plan.json --stage feasibility
waterpot campaign run PLAN.json --job JOB_ID
waterpot campaign run PLAN.json --all --confirm-plan-sha SHA256
waterpot campaign resume RUN_ID
waterpot campaign status
waterpot campaign report --output reports/stage1-qualification.json
```

Neither import nor preflight launches LAMMPS. `run` requires exactly one
selector. `--all` additionally requires the imported plan hash. Full EOS,
convergence, and seven-repetition benchmark production remain outside Stage 1
and require separate authorization. Simulation execution must use
the pinned serial shared LAMMPS build and the Linux plugin, record the complete
environment report, preflight expected output against the artifact cap, and
register checkpoints and metrics in the store. The optional 32,768-site jobs
must be marked inconclusive when the serial c34 implementation cannot support
them within the 2 ns ceiling; they must never be silently passed.

The benchmark plan alternates model order across seven repetitions. An
optimized alias is conditional and may enter timing only after energy, force,
and virial equivalence and after its implementation status becomes `ready`.
Each timing slot reloads the common coordinates, pairs its velocity seed across
models, performs an untimed 3 ps NVT preparation at 298.15 K, then measures one
uninterrupted 10 ps NVE call. Bind one physical core, disable trajectory/thermo
output during measured steps, and record affinity, frequency, system load,
neighbor statistics, peak RSS, LAMMPS memory, loop time, atom-steps/s, and
ns/day. Every
32,768-site timing slot additionally requires the concrete frozen-c34 NVT
feasibility job recorded in the convergence plan. Its `complete` status must be
read from the run store; the presence of its planned job ID is not sufficient.

EOS launch is refused until all eight qualification pilots and both feasibility
jobs are complete. Convergence launch is refused until the EOS decision report
has been reviewed and its exact bytes approved explicitly:

```sh
waterpot campaign eos-report runs/eos-execution-result.json \
  --output reports/eos-decision.json --markdown reports/eos-decision.md
sha256sum reports/eos-decision.json
waterpot campaign approve-eos reports/eos-decision.json --sha256 SHA256
```

If infrastructure policy prevents Docker access or exclusive-host timing, the
user may explicitly waive only those two qualifications. A waiver is preserved
as missing evidence and never represented as a pass:

```sh
waterpot campaign waive-qualification conda-container-parity --reason REASON
waterpot campaign waive-qualification exclusive-512-benchmark-pair --reason REASON
```

This produces `complete-with-waivers`, leaves environment parity and performance
comparability unestablished, and prevents a final `trusted baseline` disposition
from relying on those missing qualifications.

Scientific jobs use at most four worker processes bound to distinct physical
cores. Benchmark slots use one worker and require 30 seconds below 5% global
CPU utilization with a one-minute load average no greater than 1.0; the wait is
capped at 15 minutes. Feasibility children enforce 1,800 seconds and a 16 GiB
address-space limit.
