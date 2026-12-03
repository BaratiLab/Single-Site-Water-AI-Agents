# C35 Track 1 confirmation activation

Track 1 is frozen and authorized as an isolated, fresh-seed EOS confirmation of `786c9e00`, `0eed4e87`, `67306bca`, and ML-BOP. The canonical JSON report hash, computed with `report_sha256` omitted, is `13a6294a6fc482730a1aae38f0755a209e86071c6930526c9b9acceec6c9dcff`.

The initial matrix contains 108 jobs: four models, nine common EOS states, and three fresh replicas. Each job uses 100 ps equilibration and 600 ps production. Automatic 200 ps extensions are allowed through a three-replica ceiling of 2000 ps; adding replicas requires a new decision.

Replica-level pressure SE, ESS, and compatibility gates are applied first. Once those pass, each unresolved model extends the single non-ceiling EOS state group contributing most to propagated expansion variance. The common expansion 95% half-width target is 0.00001929655725 K^-1.

The initial integrated boundary is 75.6 ns and the absolute three-replica ceiling is 226.8 ns across all four models. Density and structure simulations are excluded because their existing estimates already satisfy the common sampling gates.

The campaign uses the physically separate `track1-confirmation` namespace. It cannot alter the three immutable signed evaluations, count as coefficient Tier B, or contribute to symbolic unlock.

Prepare-only validation produced 108 unique jobs and initial plan hash `f2af36325e39a35850a6094af2b98c69ac9b6aad7c9876e8da04acf3b6429c95`. The targeted tests passed 32/32 and the complete repository suite passed 195/195.
