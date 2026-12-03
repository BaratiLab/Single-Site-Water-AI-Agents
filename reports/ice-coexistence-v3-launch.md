# Ice coexistence v3 launch

V2 production had not started. V3 supersedes it in commit `2cf8f48498f11f13ace30a4ee05b30b58ef60780`. The launch load was 0.59 on 64 available CPUs. The worker cap is 16 for ice, with 10 reserved for lineage and a combined ceiling of 28. [Frozen v3 protocol](../protocols/ice-coexistence-v3.json) · [Seed manifest](../protocols/ice-coexistence-v3-seeds.json)

The first round queues both models' full coarse grids, the 9,216-site c36 size check at 295 K, all five density arms at 273.15 K, and both mW bulk phases at the published 274.6 K reference. The mW melting and fusion checks gate c36 interpretation. The controller writes a snapshot when it completes the first round. [Live report](ice-coexistence-v3.md) · [First-round snapshot](../.waterpot/ice-coexistence-v3/first-round.md)

| Scenario | MD integrations | Integrated ns | Projected elapsed time |
|---|---:|---:|---:|
| First round with 1 ns slab production and no tie-breaks | 70 | 49.4 | About 10 h |
| First round at the 1.5 ns cap with all tie-breaks | 94 | 78.3 | About 18 h |
| Full cap with all four refinement temperatures, all tie-breaks and c36 fusion | 134 | 112.2 | About 32 h |

These are planning estimates from the v1 smoke times. They model the order jobs enter the 16-worker pool, the later arrival of tie-breaks, and the sequential refinement and fusion rounds. Time at 9,216 or 1,024 sites is scaled by site count from the measured stage size. The 6-hour first-round CPU-work estimate divided all work by 16 and omitted the long-running size-check chain. Time under shared load may differ.

Two background launch attempts exited before MD started. The persistent launch started the 16 job chains and verified the frozen input hashes. Both earlier attempts created no simulation jobs.
