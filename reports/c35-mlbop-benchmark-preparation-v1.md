# c35 matched ML-BOP benchmark preparation v1

The matched ML-BOP comparator is now defined, but it is deliberately not
executable. No MD ran, no protocol was activated, the campaign registry was
not mutated, and no signed evaluation changed.

The canonical JSON record is
`reports/c35-mlbop-benchmark-preparation-v1.json`. Its canonical SHA-256,
computed with the `report_sha256` field omitted, is
`201223e23fc16cad25e7c18b0311d1ede6d1c9c095a925371ac58c4cf2b1647e`.

## Frozen comparator identity

- The selected comparator is plain ML-BOP, not the distinct ML-BOPdih model.
- The source is the official supplementary software for Chan et al.,
  DOI `10.1038/s41467-018-08222-6`, PMC `PMC6342926`.
- The official archive SHA-256 is
  `31d5f352821ebbb9ffa5a93a4581da94fff306370120c0c2e361f440827600ae`.
- The committed `WT_ML-BOP.tersoff` file is byte-identical to the archive
  member and has SHA-256
  `6c1fb1677b0f17bcc1ba451307b0c4d3cfaf280ed6adc5d1dd50bec1a27482a1`.
- Plain ML-BOP uses standard LAMMPS `pair_style tersoff`; the current pinned
  LAMMPS build exposes that pair style.

## Matched Tier B design

The scientific protocol matches all 14 relevant `c35-tier-b-v2` fields:
system size, starting coordinates, timestep, adaptive schedule, replica
counts, EOS matrix, density matrix, structure state, precision policy, and
property targets. An ordinary comparison consists of 39 jobs: 27 EOS, 9
density, and 3 structure. That is 11.7 ns initially and 81.9 ns at the
per-replica ceiling.

ML-BOP remains an external physical-model benchmark. Its runs cannot count
toward coefficient Tier B totals or symbolic-unlock gates, and its results
cannot replace or rescore signed candidate evaluations.

## Blocking implementation boundary

The published parameter file uses LAMMPS `metal` units. The existing shared
Tier B runtime assumes `real` units, converts pressure from atmospheres to bar,
and labels energy as kcal/mol. Running ML-BOP through that path would silently
misinterpret both pressure and energy.

Before any production run, a tested model-specific adapter must preserve
pressure in bar and convert energy from eV to kJ/mol. A deterministic ML-BOP
job generator and isolated benchmark registry namespace are also required.
After those no-MD changes, numerical qualification must establish
energy/force/virial parity, force and cutoff correctness, restart and repeat
parity, 1 fs NVE stability, and short NPT/NVT smoke behavior. Qualification MD
requires separate permission.
