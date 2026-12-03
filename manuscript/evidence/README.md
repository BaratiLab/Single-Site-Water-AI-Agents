# Manuscript evidence

This directory is a hash-verified subset of the evidence in the tagged
repository. `SHA256.json` maps paths relative to this directory to SHA-256
digests of their exact bytes. It covers historical records, model inputs,
protocol and report snapshots, per-replica analysis, and reference arrays.
Run `python manuscript/check_release.py` from the repository root to verify it.

The copies here record the evidence exported when the subset was assembled.
Follow paper citations to the canonical repository paths for the later or
amended evidence. In particular, the lineage and ice results, process-cost
and agent records, and timing report are under `reports/`. Their protocol
and seed files are under `protocols/`. The figure cache is at
`manuscript/generated/rdf-298K.npz`, and the literature values are indexed at
`reference/literature-values.json`.

For approved additions to this subset, run
`python manuscript/check_release.py --refresh-evidence-manifest`. The
command checks all pre-existing entries before adding new paths. The
historical collector can rebuild records from the original research
checkout and should be run only in a separate working copy.

[Lineage benchmark](../../reports/c35-lineage-benchmark-v1.json) · [Ice coexistence with deviation 2](../../reports/ice-coexistence-v3-deviation-2.json) · [RDF cache](../generated/rdf-298K.npz) · [Literature values](../../reference/literature-values.json)
