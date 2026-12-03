# LLM-mW manuscript

The JCP paper and its supplementary information describe c36/K2 and the
benchmarks that compare it with earlier checkpoints and published models.

## Figures

After installing the repository's analysis dependencies, run these commands
from the repository root:

```sh
for figure in workflow terms lineage rdf diagnosis density ice_coexistence response_si; do
  python "manuscript/plot_${figure}.py" || exit 1
done
```

The scripts write figures under `manuscript/figures/`. The ice script writes
`ice-coexistence.pdf` and the SI response script writes `response-si.pdf`.
Several plots read frozen data from the repository's `reports/` directory.
`plot_rdf.py` checks its tracked `generated/rdf-298K.npz` cache against the
published-baselines report. The optional `--recompute` modes in `plot_rdf.py`
and `plot_terms.py` use local archived simulation files in `.waterpot/`.
The RDF recomputation also needs the matching LAMMPS build.

The current SI tables live in `generated/si/`. Run these commands from the
repository root to rebuild them:

```sh
python manuscript/prepare_si_tables.py
python manuscript/prepare_si.py
```

The first command prepares the transfer table from `generated/transfer.tex`.
The second generates the seven other tables from the frozen evidence and
implementation reports. To regenerate the transfer-table source, use a
separate output directory because the legacy script also writes older figures:

```sh
mkdir -p /path/to/separate-output
python manuscript/prepare_legacy_assets.py --out /path/to/separate-output
```

The regenerated source is `generated/transfer.tex` in that directory.

## Paper and supplementary information

With Tectonic on your executable path, run from the repository root:

```sh
(
  cd manuscript &&
  mkdir -p build &&
  tectonic --keep-logs --outdir build main.tex &&
  tectonic --keep-logs --outdir build si.tex
) && python manuscript/check_release.py --check-tex
```

The outputs are `manuscript/build/main.pdf` and `manuscript/build/si.pdf`.
The release check rejects overfull boxes and unresolved references or
citations in either build log. Before submission, the manuscript owner also
needs to resolve the marked placeholders and add the Zenodo version DOI.

## Evidence

Use the evidence guide to check the subset manifest and find the canonical
campaign reports. The tagged GitHub release is the snapshot archived on Zenodo.
[Evidence and hashes](evidence/README.md) · [Potential energy and force example](potential/README.md)

## Tagged release

Run the figure and paper checks from a clean copy of the release commit.
Review the creator and license metadata, then publish the approved GitHub
tag with the repository's Zenodo integration enabled. Verify that the
Zenodo record points to that tag and cite its version DOI in the paper.
[Citation metadata](../CITATION.cff) · [Zenodo metadata](../.zenodo.json)
