# c35 ML-BOP extension-round-2 result

Round 2 completed cleanly: 36/36 jobs, one attempt each, 7.2 ns additional
production, no equilibration, no structure jobs, and zero dangerous neighbor
builds.

The canonical JSON report is
`reports/c35-mlbop-extension-round2-result-v1.json`. Its canonical SHA-256,
computed with `report_sha256` omitted, is
`adb4bde70e73779fdc66f81a836fffe1c1c0a740752fd3c69d462268fbc1aa87`.

ML-BOP is closer to the common sampling gates but does not yet pass them. EOS
replica pressure SE ranges from 15.96 to 23.11 bar against the 15-bar limit.
Density half-width ranges from 0.00160 to 0.00224 g/cm3 against the 0.0015
limit; the 288 K density group also remains ESS-limited.

The candidate tradeoff order is unchanged: `0eed4e87…`, `786c9e00…`,
`67306bca…`, then ML-BOP. This remains provisional until ML-BOP passes the
common gates or reaches its sampling ceiling.

The next bounded round would again extend only the 27 EOS and nine density
replicas, from 600 to 800 ps, adding 7.2 ns with no structure or equilibration
MD. It requires explicit permission.
