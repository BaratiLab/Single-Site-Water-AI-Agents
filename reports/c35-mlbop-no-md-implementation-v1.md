# c35 ML-BOP no-MD implementation v1

The matched ML-BOP benchmark now has a deterministic, unit-aware planning
path and a physically isolated benchmark registry. It remains deliberately
non-executable until numerical qualification is separately authorized and
passes.

The canonical JSON record is
`reports/c35-mlbop-no-md-implementation-v1.json`. Its canonical SHA-256,
computed with the `report_sha256` field omitted, is
`8325740584d526e7079fa34883f0de71ecebf1e548361a27c21a9d1d53f5236e`.

## Unit boundary

The implementation converts all canonical Tier B inputs to LAMMPS `metal`
units:

- 1 fs timestep becomes 0.001 ps.
- 100 fs thermostat damping becomes 0.1 ps.
- 1000 fs barostat damping becomes 1 ps.
- Pressure stays in bar.
- Energy emitted in eV is normalized to the existing kcal/mol runtime field
  using 23.06054783061903 kcal mol-1 eV-1.

The same mapping applies to initial and restart execution paths. Existing
`real`-unit behavior remains unchanged and is covered by the full regression
suite.

## Deterministic boundary

The frozen ordinary plan contains 39 unique jobs: 27 EOS, 9 density, and 3
structure replicas. Its plan SHA-256 is
`0ebe94028b72df8032fcbf285a687496a3a201269b355ffa900bf438688ee47d`.
Its implementation SHA-256 is
`4a3afaebf2679ece4010552e8a46bdd5b8ef44e6b91a1ca25942bb616f35b936`.

Every job is marked qualification-pending and imports as `skipped`. The
planner cannot register into the coefficient campaign store. It requires
`Store.for_namespace(root, "benchmark")`, which places the SQLite registry and
objects under `namespaces/benchmark/`.

## Verification and remaining gate

The focused suite passed 28 tests and the full suite passed 181 tests. No MD
ran, no campaign registry was mutated, no protocol was activated, and no
signed evaluation changed.

Production remains blocked. The next step is bounded numerical qualification:
energy/force/virial parity, finite-difference and cutoff checks,
restart/repeatability checks, 1 fs NVE drift, and short NPT/NVT smoke tests.
That step requires explicit permission and does not include the 39-job
production matrix.
