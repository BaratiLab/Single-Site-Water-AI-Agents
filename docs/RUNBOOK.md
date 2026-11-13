# Baseline audit runbook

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

The v2 protocols are the production definitions; v1 is retained only as audit
history. Campaign commands currently produce deterministic, content-identifiable run
plans. Simulation execution is deliberately separate: production work must use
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
