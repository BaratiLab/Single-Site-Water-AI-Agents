"""Run and persist the unauthorized signed-response v2 experiment."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import tempfile
from pathlib import Path

import joblib
import numpy as np
import scipy
import sklearn

from .dataset import content_hash
from .dataset_v2 import load_signed_dataset
from .v2_validation import nested_validate


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def _markdown(report: dict, manifest: dict) -> str:
    checks = report["exploratory_checks"]
    lines = [
        "# c35 signed-response surrogate v2 experiment", "",
        "This is an **unauthorized offline experiment**. It cannot register candidates,",
        "schedule MD, or advise the coefficient campaign until a new prospective batch",
        "validates the already-frozen model.", "",
        "## Nested grouped validation", "",
        f"- Rows: {report['rows']}",
        f"- Outer folds: {report['outer_group_folds']}",
        ("- Selected/nearest-neighbor gate MAE ratio: "
         f"{report['selected_to_neighbor_gate_mae_ratio']:.4f}"),
        ("- Selected worst-gate Spearman: "
         f"{report['selected_gate_metrics']['worst_gate_spearman']:.4f}"),
        f"- Exploratory bars: {'pass' if report['exploratory_bars_pass'] else 'fail'}", "",
        ("- Cross-validated predicted passes: "
         f"{report['selected_gate_metrics']['predicted_passing']} of "
         f"{report['selected_gate_metrics']['actual_passing']} actual"),
        ("- Actual passes recovered in predicted top 25: "
         f"{report['selected_gate_metrics']['passing_in_top_25']}"), "",
        "## Exploratory checks", "",
    ]
    lines.extend(f"- `{name}`: {'pass' if passed else 'fail'}"
                 for name, passed in checks.items())
    lines.extend(["", "## Full-data property-specific selections", ""])
    for target, details in report["full_data_selection"].items():
        stability = report["selection_stability"][target]
        suffix = "stable" if stability["consistent"] else (
            f"unstable; outer majority `{stability['outer_majority']}`")
        lines.append(f"- `{target}`: `{details['selected']}` ({suffix})")
    lines.extend(["", "## Identity", "",
                  f"- Dataset: `{report['dataset_sha256']}`",
                  f"- Configuration: `{manifest['config_sha256']}`",
                  f"- Model: `{manifest['model_sha256']}`",
                  f"- Implementation: `{manifest['implementation_sha256']}`", "",
                  "## Interpretation", "",
                  "Nested cross-validation can indicate whether signed targets and",
                  "property-specific learners are promising on existing evidence. Because",
                  "the architecture was designed after v1's locked result was exposed, it",
                  "cannot supply final authorization. A prospectively frozen validation",
                  "batch is still required. The zero feasible predictions and poor recovery",
                  "of the three rare passing rows are explicit blockers despite strong global",
                  "ranking.", ""])
    return "\n".join(lines)


def run(registry: Path, config_path: Path, output: Path) -> dict:
    config = json.loads(config_path.read_text())
    if config["authorization"]["candidate_advice"] is not False:
        raise RuntimeError("v2 experiment must remain unauthorized")
    permissions = config["permissions"]
    for name in ("register_candidates", "schedule_md", "change_gates",
                 "access_blind_data"):
        if permissions.get(name) is not False:
            raise RuntimeError(f"v2 permission must be false: {name}")
    dataset = load_signed_dataset(registry)
    report, artifact = nested_validate(dataset, config)
    config_sha256 = content_hash(config)
    report["config_sha256"] = config_sha256

    output.mkdir(parents=True, exist_ok=True)
    model_path = output / "tier-a-signed-surrogate-v2.joblib"
    with tempfile.NamedTemporaryFile(prefix="tier-a-signed-v2-", suffix=".joblib",
                                     dir=output, delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        joblib.dump(artifact, temporary_path, compress=3)
        temporary_path.replace(model_path)
    finally:
        temporary_path.unlink(missing_ok=True)

    source_root = Path(__file__).resolve().parent
    source_names = ("dataset.py", "dataset_v2.py", "v2_validation.py", "v2_run.py",
                    "v2_config.json", "requirements.txt")
    implementation_files = {name: _sha256(source_root / name) for name in source_names}
    manifest = {
        "schema_version": 1,
        "kind": "c35-tier-a-signed-surrogate-v2-experimental-model",
        "dataset_sha256": dataset.sha256,
        "config_sha256": config_sha256,
        "model_path": model_path.name,
        "model_sha256": _sha256(model_path),
        "implementation_files": implementation_files,
        "implementation_sha256": content_hash(implementation_files),
        "authorized_for_candidate_advice": False,
        "authorization_blocker": "no untouched prospective validation batch",
        "versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "scipy": scipy.__version__,
            "scikit_learn": sklearn.__version__,
            "joblib": joblib.__version__,
        },
        "permissions": permissions,
    }
    _write_json(output / "v2-dataset-manifest.json", dataset.manifest())
    _write_json(output / "v2-validation-report.json", report)
    _write_json(output / "v2-model-manifest.json", manifest)
    (output / "v2-validation-report.md").write_text(_markdown(report, manifest))
    return {"dataset": dataset.manifest(), "validation": report, "model": manifest}


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path,
                        default=root / ".waterpot/c35/optimization/optimization.sqlite3")
    parser.add_argument("--config", type=Path,
                        default=Path(__file__).with_name("v2_config.json"))
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).with_name("output"))
    args = parser.parse_args(argv)
    result = run(args.registry, args.config, args.output)
    print(json.dumps({
        "dataset_sha256": result["dataset"]["sha256"],
        "exploratory_bars_pass": result["validation"]["exploratory_bars_pass"],
        "authorized_for_candidate_advice": False,
        "model_sha256": result["model"]["model_sha256"],
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
