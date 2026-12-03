# LLM-mW single-site water potential

LLM-mW is a classical coarse-grained water model that represents each molecule
as one neutral bead. The agent-guided search produced the c34 and c35
checkpoints and the final c36/K2 model (candidate `886c4b43`). This repository
contains the LAMMPS implementation, frozen parameters, and the protocols and
numerical evidence behind the manuscript's liquid and ice benchmarks.

## Install and run a smoke test

From the repository root, with Python 3.12 or newer:

```sh
python -m pip install -e '.[analysis,test]'
python -m pytest
```

For a reproducible Linux installation, use the locked environment and build
LAMMPS from the source revision listed in the environment guide. With that
shared library and the c34 plugin built, run the historical c34 and native mW
smoke cases from the repository root:

```sh
sh scripts/smoke_linux.sh
```

The c36 example checks the energy, pressure, and forces for a frozen
configuration. See the build and example commands in the model guide.
[Linux environment](environment/README.md) · [c34, c35, and c36 LAMMPS example](manuscript/potential/README.md)

## Rebuild the paper

Run the eight plotting scripts and compile `main.tex` and `si.tex` with
Tectonic using the manuscript guide. The plotting commands use the compact
evidence in this repository. Raw trajectories live outside Git.
[Manuscript and figure build](manuscript/README.md) · [Evidence inventory](manuscript/evidence/README.md)

Use the protocol index to find each campaign's frozen plan and result report.
The artifact policy explains where local run data and checksums live.
[Protocol index](protocols/README.md) · [Artifact and retention policy](docs/ARTIFACT_POLICY.md)

## Verify a number

Table IV gives a c36 melting interval of **292.5–295 K**. To trace the number:

1. Read `results_by_model.c36.Tm_interval_K` in the deviation-2 report.
   [Ice coexistence report](reports/ice-coexistence-v3-deviation-2.json)
2. Compare the report's `protocol_sha256` and `seed_manifest.sha256` with
   the SHA-256 digests of the base v3 protocol and seed manifest. The 282 K
   mW control is documented in the deviation-2 protocol.
   [Base protocol](protocols/ice-coexistence-v3.json) · [Seeds](protocols/ice-coexistence-v3-seeds.json) · [Deviation 2](protocols/ice-coexistence-v3-deviation-2.json)
3. Compare `models.c36.model_sha256` and `models.c36.parameter_sha256` in the
   report with the digests of the frozen inputs.
   [Model JSON](manuscript/evidence/models/c36.json) · [LAMMPS parameters](manuscript/evidence/models/c36.params)

Run `python manuscript/check_release.py` to check those links, the lineage
inputs, and the manuscript evidence manifest. Published and experimental
comparison values for Tables III and IV have a machine-readable source index.
[Literature values](reference/literature-values.json)

## Historical c34 reproduction

The Round 6 GitHub release holds 20 numbered data archives. Download them into
the repository root alongside `DATA_MANIFEST.json` and
`Campaign-source-and-audit.zip`. Then run:

```sh
python restore_campaign.py restored
python verify_results.py restored
```

The restore command verifies archive integrity. The second command uses NumPy
to reproduce the c34 density and five-state EOS estimates from the archived
arrays. The extracted campaign index is
`restored/outputs/cg_water/round6_summary/README.txt`.
[Round 6 release](https://github.com/BaratiLab/Single-Site-Water-AI-Agents/releases/tag/round6-reproduction) · [Reproduction notes](CAMPAIGN_REPRODUCTION.txt)

[Frozen c34 paper](archive/round6-c34/Manuscript.pdf) · [Supplement](archive/round6-c34/Supplement.pdf) · [Original Overleaf source](Overleaf-project.zip) · [Results](RESULTS.txt) · [Training](TRAINING.md) · [Validation](VALIDATION.md) · [Property comparison](PROPERTY_COMPARISON.csv)

The separate c34 baseline audit has its own planning and execution commands.
[c34 baseline audit runbook](docs/RUNBOOK.md)

See the license inventory for the LAMMPS plugin and third-party material.
[License information](LICENSE)
