# c35 ML-BOP numerical qualification v1

ML-BOP passes the bounded numerical qualification. Production activation was
not performed, no production-matrix job ran, and no campaign or symbolic MD
budget was charged.

The canonical JSON record is
`reports/c35-mlbop-numerical-qualification-v1.json`. Its canonical SHA-256,
computed with `report_sha256` omitted, is
`4a5fcbec7ba2f6f2d972cedfd59b8bb2e40f47c962a5aad7f4e21d87c1a40133`.

## Results

- LAMMPS 31Mar17 and the pinned 22Jul2025 target agree exactly in potential
  energy and forces on the 512-site frozen configuration. The largest pressure
  tensor difference is `1.00e-11` bar.
- The finite-difference force error is `1.00e-7` eV/A.
- At one microangstrom inside the outer cutoff, the energy magnitude is
  `8.01e-13` eV and maximum force is `1.60e-6` eV/A; both are zero outside.
- Independent serial runs are byte-identical at the recorded state.
- The 10 ps NVE segment has maximum relative energy drift `2.34e-5`, or
  `7.81e-6` eV per site.
- Short NVT and NPT smoke checks remain finite and inside the frozen safety
  bounds. The NPT tail mean is 1.86 bar and final density is 1.00334 g/cm3.

## Restart evidence correction

The primary restart analysis reported a one-box-length position difference
because default LAMMPS dumps used six significant digits and wrapped several
boundary-crossing atoms onto opposite periodic images. Energy and velocities
already agreed exactly.

A frozen supplemental check changed only the evidence representation to
17-digit unwrapped coordinates. It retained the original trajectory and
tolerances. The corrected maximum position difference is `1.38e-14` A, the
maximum velocity difference is `3.41e-13` A/ps, and the energy difference is
zero. Restart parity therefore passes.

## Accounting and boundary

The primary suite integrated 19.8 ps and the supplemental restart check 0.4
ps, for 20.2 ps total qualification MD. The parser halt reused all completed
evidence and did not repeat trajectories. No member of the 39-job matched
benchmark was launched.

All 181 repository tests pass. The execution profile remains
qualification-pending and production-nonexecutable. Activating the qualified
path or registering the production plan requires a separate approval.
