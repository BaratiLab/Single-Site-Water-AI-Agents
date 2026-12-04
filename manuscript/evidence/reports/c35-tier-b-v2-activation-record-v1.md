# c35 Tier B v2 activation record v1

`c35-tier-b-v2` is now the default scientific protocol for future Tier B
evaluations. The activation is recorded by the immutable selection manifest
`protocols/c35-tier-b-active-v1.json`.

The canonical JSON record is
`reports/c35-tier-b-v2-activation-record-v1.json`. Its canonical SHA-256,
computed with the `report_sha256` field omitted, is
`b3d1267e8d3d110a9d4d024ad334a557f3e1c6c55720f541c1c14c17ec4581ff`.

## Boundary guarantees

- New default Tier B jobs carry protocol identity `c35-tier-b-v2`.
- `c35-tier-b-v1` remains explicitly loadable for historical verification.
- A normal evaluation rejects v1 job identities under the v2 evaluator.
- Only the explicit diagnostic counterfactual path may reuse v1 artifacts
  under v2 semantics.
- The three signed v1 records remain byte-for-byte unchanged and retain their
  original signatures and `inconclusive` statuses.
- No symbolic-unlock criterion changed.

The complete test suite passed: **176 tests**. No MD ran and the campaign
registry was not mutated.
