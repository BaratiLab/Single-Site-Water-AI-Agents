"""Train, validate, and persist the read-only diagnostic surrogate."""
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

from .dataset import canonical_json, content_hash, load_dataset
from .model import SurrogateModel
from .validation import validate


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def _markdown(report: dict, manifest: dict) -> str:
    verdict = "accepted" if report["accepted_for_candidate_advice"] else "rejected"
    lines = [
        "# c35 Tier A diagnostic surrogate", "",
        f"The held-out validation verdict is **{verdict}** for Tier A candidate advice.",
        "The model is not authorized to register candidates, schedule MD, change gates,",
        "or predict thermal expansion.", "",
        "## Identity", "",
        f"- Dataset SHA-256: `{report['dataset_sha256']}`",
        f"- Configuration SHA-256: `{manifest['config_sha256']}`",
        f"- Model SHA-256: `{manifest['model_sha256']}`", "",
        "## Locked test", "",
        f"- Development rows: {report['partitions']['development_rows']}",
        f"- Locked rows: {report['partitions']['locked_test_rows']}",
        f"- Primary mean absolute error: {report['primary']['mean_mae']:.6f}",
        ("- Primary/best-baseline MAE ratio: "
         f"{report['primary_to_best_baseline_mean_mae_ratio']:.6f}"),
        f"- Worst-gate Spearman correlation: {report['primary']['worst_gate_spearman']:.6f}",
        ("- Calibrated interval coverage: "
         f"{report['uncertainty']['locked_test_coverage']:.6f}"), "",
        "## Acceptance checks", "",
    ]
    for name, passed in report["acceptance_checks"].items():
        lines.append(f"- `{name}`: {'pass' if passed else 'fail'}")
    lines.extend(["", "## Scope", "",
                  "Predictions are continuous log gate ratios: zero is the frozen boundary,",
                  "negative values predict a pass, and positive values predict a failure.",
                  "Every proposed vector would still require real Tier 0 and Tier A evaluation.",
                  "No campaign state was changed by this diagnostic.", ""])
    return "\n".join(lines)


def train(registry: Path, config_path: Path, output: Path) -> dict:
    config = json.loads(Path(config_path).read_text())
    permissions = config.get("permissions", {})
    required = {"registry_access": "read-only", "register_candidates": False,
                "schedule_md": False, "change_gates": False,
                "access_blind_data": False}
    if any(permissions.get(key) != value for key, value in required.items()):
        raise RuntimeError("surrogate configuration violates the read-only boundary")
    config_sha256 = content_hash(config)
    dataset = load_dataset(registry)
    report, multipliers = validate(dataset, config)
    report["config_sha256"] = config_sha256

    model = SurrogateModel.fit(
        dataset, config, conformal_multipliers=multipliers,
        config_sha256=config_sha256,
        accepted_for_candidate_advice=report["accepted_for_candidate_advice"])
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    model_path = output / "tier-a-surrogate.joblib"
    with tempfile.NamedTemporaryFile(prefix="tier-a-surrogate-", suffix=".joblib",
                                     dir=output, delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        joblib.dump(model, temporary_path, compress=3)
        temporary_path.replace(model_path)
    finally:
        temporary_path.unlink(missing_ok=True)

    model_sha256 = sha256_file(model_path)
    source_root = Path(__file__).resolve().parent
    implementation_files = {}
    for name in ("__init__.py", "dataset.py", "model.py", "validation.py",
                 "run.py", "predict.py", "config.json", "requirements.txt"):
        implementation_files[name] = sha256_file(source_root / name)
    implementation_sha256 = content_hash(implementation_files)
    manifest = {
        "schema_version": 1,
        "kind": "c35-tier-a-surrogate-model",
        "model_path": model_path.name,
        "model_sha256": model_sha256,
        "dataset_sha256": dataset.sha256,
        "config_sha256": config_sha256,
        "implementation_sha256": implementation_sha256,
        "implementation_files": implementation_files,
        "accepted_for_candidate_advice": report["accepted_for_candidate_advice"],
        "advisory_only": True,
        "versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "scipy": scipy.__version__,
            "scikit_learn": sklearn.__version__,
            "joblib": joblib.__version__,
        },
        "permissions": required,
    }
    _write_json(output / "dataset-manifest.json", dataset.manifest())
    _write_json(output / "validation-report.json", report)
    _write_json(output / "model-manifest.json", manifest)
    (output / "validation-report.md").write_text(_markdown(report, manifest))
    return {"dataset": dataset.manifest(), "validation": report, "model": manifest}


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    command.add_argument(
        "--registry", type=Path,
        default=root / ".waterpot/c35/optimization/optimization.sqlite3")
    command.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    command.add_argument("--output", type=Path, default=Path(__file__).with_name("output"))
    return command


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    result = train(args.registry, args.config, args.output)
    print(json.dumps({
        "dataset_sha256": result["dataset"]["sha256"],
        "accepted_for_candidate_advice": result["validation"]["accepted_for_candidate_advice"],
        "model_sha256": result["model"]["model_sha256"],
        "output": str(args.output),
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
