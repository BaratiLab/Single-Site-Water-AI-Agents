#!/usr/bin/env python3
"""Counterfactually rescore immutable c35 Tier B v1 artifacts under protocol v2."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from waterpot.optimization import content_hash, verify_signed_metric
from waterpot.tier_b import (PROTOCOL_V1_PATH, PROTOCOL_V2_PATH, evaluate_tier_b,
                             load_tier_b_protocol, tier_b_jobs)


EVALUATION_IDS = (
    "786c9e00912738370b5cdc5a77334bb5b3f2ff91dbc364765624dc20a2d91f0f",
    "0eed4e87a60db3c625b23ba495f781d3bb4c3d303277f7ab2e8ff3ef54b2109e",
    "67306bcaaadb3de14276286ee0a5babdfb103893544b7775a79e18f2cc3ac082",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact(db: sqlite3.Connection, evaluation_id: str, role: str) -> tuple[str, Path]:
    row = db.execute(
        "SELECT sha256,path FROM evaluation_artifacts WHERE evaluation_id=? AND role=?",
        (evaluation_id, role),
    ).fetchone()
    if row is None:
        raise RuntimeError(f"missing {role} for {evaluation_id}")
    sha256, path = str(row[0]), Path(row[1])
    if _sha256(path) != sha256:
        raise RuntimeError(f"artifact hash mismatch for {evaluation_id}:{role}")
    return sha256, path


def _summary(evidence: dict) -> dict:
    properties = {}
    for name in ("pressure", "compressibility", "expansion", "pressure_temperature_slope",
                 "ambient_density", "cohesion", "rdf_rmse"):
        value = evidence["properties"][name]
        properties[name] = {key: value[key] for key in ("mean", "standard_error", "half_width")}
    return {
        "adaptive_disposition": evidence["adaptive"]["disposition"],
        "adaptive_failures": evidence["adaptive"]["failures"],
        "counterfactual_status": evidence["status"],
        "integrated_ps_reused": evidence["integrated_ps"],
        "precision_failures": evidence["precision_failures"],
        "properties": properties,
        "property_failures": evidence["property_failures"],
        "counterfactual_evidence_sha256": content_hash(evidence),
    }


def build_report(root: Path, database: Path) -> dict:
    v1 = load_tier_b_protocol(PROTOCOL_V1_PATH)
    v2 = load_tier_b_protocol(PROTOCOL_V2_PATH)
    metadata = {"name", "status", "supersedes", "change_reason",
                "activation_requires_explicit_approval", "precision"}
    v1_simulation = {key: value for key, value in v1.items() if key not in metadata}
    v2_simulation = {key: value for key, value in v2.items() if key not in metadata}
    if v1_simulation != v2_simulation:
        raise RuntimeError("Tier B v2 changes simulation-design fields")
    uri = f"file:{database.resolve()}?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    evaluations = []
    try:
        for evaluation_id in EVALUATION_IDS:
            row = db.execute(
                "SELECT candidate_id,status,used_ps,record_json,signature FROM evaluations WHERE id=?",
                (evaluation_id,),
            ).fetchone()
            if row is None:
                raise RuntimeError(f"missing immutable evaluation {evaluation_id}")
            candidate_id, status, used_ps, record_json, signature = row
            signed = json.loads(record_json)
            if not verify_signed_metric(signed) or signed["signature"] != signature:
                raise RuntimeError(f"invalid signed metric {evaluation_id}")
            evidence_sha, _ = _artifact(db, evaluation_id, "tier-b-evidence")
            supervisor_sha, supervisor_path = _artifact(
                db, evaluation_id, "tier-b-supervisor-report")
            supervisor = json.loads(supervisor_path.read_text())
            jobs = tier_b_jobs(str(candidate_id), v1)
            if set(supervisor["results"]) != {job["id"] for job in jobs}:
                raise RuntimeError(f"supervisor result set mismatch for {evaluation_id}")
            counterfactual = evaluate_tier_b(
                str(candidate_id), jobs, supervisor["results"], protocol=v2,
                allow_protocol_mismatch=True)
            evaluations.append({
                "evaluation_id": evaluation_id,
                "candidate_id": candidate_id,
                "original_signed_status": status,
                "original_signature": signature,
                "original_record_json_sha256": hashlib.sha256(record_json.encode()).hexdigest(),
                "original_used_ps": used_ps,
                "tier_b_evidence_artifact_sha256": evidence_sha,
                "supervisor_artifact_sha256": supervisor_sha,
                **_summary(counterfactual),
            })
    finally:
        db.close()

    report = {
        "schema_version": 1,
        "kind": "c35-tier-b-v2-counterfactual-rescore",
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(),
        "source_audit": {
            "path": "reports/c35-tier-b-pressure-precision-audit-v1.json",
            "report_sha256": json.loads(
                (root / "reports/c35-tier-b-pressure-precision-audit-v1.json").read_text()
            )["report_sha256"],
        },
        "protocol": {
            "path": "protocols/c35-tier-b-v2.json",
            "name": v2["name"],
            "status": v2["status"],
            "activation_requires_explicit_approval": v2["activation_requires_explicit_approval"],
            "canonical_sha256": content_hash(v2),
            "raw_file_sha256": _sha256(root / "protocols/c35-tier-b-v2.json"),
            "pressure_precision_policy": v2["precision"]["pressure_precision_policy"],
            "pressure_standard_error_bar": v2["precision"]["pressure_standard_error_bar"],
            "finalist_pressure_standard_error_bar": v2["precision"]["finalist_pressure_standard_error_bar"],
        },
        "implementation": {
            "evaluator": "c35-tier-b-v2",
            "tier_b_source_sha256": _sha256(root / "waterpot/tier_b.py"),
            "optimization_source_sha256": _sha256(root / "waterpot/optimization.py"),
            "rescore_script_sha256": _sha256(root / "scripts/rescore_c35_tier_b_v2.py"),
        },
        "method": {
            "md_run": False,
            "registry_opened_read_only": True,
            "signed_evaluations_modified": False,
            "source_job_protocol": "c35-tier-b-v1",
            "rescore_protocol": "c35-tier-b-v2",
            "simulation_schedule_changed": False,
            "only_semantic_change": "Pressure precision uses the explicit SE limit without a generic half-width gate.",
        },
        "evaluations": evaluations,
        "result": {
            "adaptive_complete_count": sum(
                item["adaptive_disposition"] == "complete" for item in evaluations),
            "counterfactual_status_counts": {
                status: sum(item["counterfactual_status"] == status for item in evaluations)
                for status in sorted({item["counterfactual_status"] for item in evaluations})
            },
            "conclusion": "The v2 correction removes the pressure-precision blockade for all three evaluations. All remain counterfactually inconclusive because aggregate thermal-expansion precision fails; accuracy failures are reported but do not become terminal rejections while precision is inconclusive.",
            "symbolic_unlock_effect": "None by itself. Counterfactual records are diagnostic and do not replace signed v1 outcomes or alter the registry's eligible Tier B count.",
        },
    }
    report["report_sha256"] = content_hash(report)
    return report


def _markdown(report: dict) -> str:
    rows = []
    for item in report["evaluations"]:
        rows.append(
            f"| `{item['evaluation_id'][:6]}...` | {item['original_signed_status']} | "
            f"{item['adaptive_disposition']} | {item['counterfactual_status']} | "
            f"{', '.join(item['property_failures']) or 'none'} | "
            f"{', '.join(item['precision_failures']) or 'none'} |"
        )
    return "\n".join([
        "# c35 Tier B v2 counterfactual rescore", "",
        "Protocol v2 removes the generic pressure half-width check and retains the explicit",
        "pressure standard-error limits (15 bar ordinary, 10 bar finalist). No MD was run,",
        "the registry was opened read-only, and the signed v1 evaluations remain unchanged.", "",
        "The canonical JSON record is",
        "`reports/c35-tier-b-v2-counterfactual-rescore-v1.json`. Its canonical SHA-256,",
        "computed with the `report_sha256` field omitted, is",
        f"`{report['report_sha256']}`.", "", "## Results", "",
        "| Evaluation | Original | v2 adaptive | v2 status | Accuracy failures | Precision failures |",
        "|---|---|---|---|---|---|", *rows, "",
        "All three evaluations clear adaptive pressure precision under v2 and reach aggregate",
        "analysis. All three remain counterfactually inconclusive because thermal-expansion",
        "precision fails. The leader `786c9e...` has expansion as its sole accuracy failure;",
        "`0eed4e...` and `67306b...` fail pressure and expansion accuracy.", "",
        "These diagnostic counterfactuals do not replace signed v1 outcomes, change campaign",
        "counts, or unlock symbolic search.", "",
    ])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--root", type=Path, default=root)
    parser.add_argument("--database", type=Path,
                        default=root / ".waterpot/c35/optimization/optimization.sqlite3")
    parser.add_argument("--json", type=Path,
                        default=root / "reports/c35-tier-b-v2-counterfactual-rescore-v1.json")
    parser.add_argument("--markdown", type=Path,
                        default=root / "reports/c35-tier-b-v2-counterfactual-rescore-v1.md")
    args = parser.parse_args()
    report = build_report(args.root, args.database)
    args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    args.markdown.write_text(_markdown(report))
    print(json.dumps({
        "adaptive_complete": report["result"]["adaptive_complete_count"],
        "report_sha256": report["report_sha256"],
        "status_counts": report["result"]["counterfactual_status_counts"],
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
