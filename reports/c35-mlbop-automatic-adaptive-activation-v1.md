# c35 ML-BOP automatic adaptive activation

Automatic adaptive continuation is authorized from the current 600 ps state.
The supervisor reassesses after every 200 ps increment, drops resolved groups,
and stops when all common precision gates pass or the frozen 2000 ps ceiling
is reached.

The canonical JSON report is
`reports/c35-mlbop-automatic-adaptive-activation-v1.json`. Its canonical
SHA-256, computed with `report_sha256` omitted, is
`7be873efb0efc84eb130693aa9a1a649785a544a03c99d6c0cdb27b9a79f1262`.

Only EOS and density continuations are allowed. Structure remains stopped,
equilibration is never repeated, and the maximum remaining production is 50.4
ns if every unresolved replica reaches the ceiling. ML-BOP remains outside
coefficient and symbolic-unlock accounting.

Focused verification passed 30 tests and the full suite passed 192 tests. No
MD ran while constructing this activation record.
