"""Collect compact, hash-addressed evidence from the original research checkout."""
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from waterpot import benchmark_v2
from waterpot.track1_confirmation import _legacy_candidate_profile


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def export_models(evidence):
    models = evidence/"models"
    models.mkdir(exist_ok=True)
    shutil.copyfile(ROOT/"frozen-c34.json", models/"c34.json")
    shutil.copyfile(ROOT/"frozen_model.params", models/"c34.params")
    protocol = benchmark_v2.load_track1_protocol()
    parent = _legacy_candidate_profile(protocol["models"][0], ROOT)
    final = benchmark_v2.model_profiles(root=ROOT)["886c4b43"]
    identities = {}
    for name, profile in (("c35", parent), ("c36", final)):
        identities[name] = {"candidate_id": profile["candidate_id"], "execution_profile_sha256": profile["sha256"]}
        for filename, key, hash_key in (("json", "model_file", "model_sha256"),
                                        ("params", "parameter_file", "parameter_sha256")):
            spec = profile["model"]
            path = ROOT/spec[key]
            if digest(path) != spec[hash_key]:
                raise ValueError(f"Model file changed: {path}")
            shutil.copyfile(path, models/f"{name}.{filename}")
    identities["c34"] = {"campaign": "round six"}
    identities["c35"]["evaluation_id"] = protocol["models"][0]["source_evaluation_id"]
    identities["c36"]["campaign_alias"] = "K2"
    for name, values in identities.items():
        values.update({key: digest(models/f"{name}.{ext}") for key, ext in
                       (("model_sha256", "json"), ("parameter_sha256", "params"))})
    (models/"identities.json").write_text(json.dumps(identities, indent=2, sort_keys=True)+"\n")
    for file in (ROOT/"potentials").iterdir():
        if file.suffix in {".sw", ".tersoff"}:
            shutil.copy2(file, models/file.name)


def attempt_accounting(namespace, campaign):
    database = ROOT/".waterpot/namespaces"/namespace/"index.sqlite3"
    with sqlite3.connect(database.as_uri()+"?mode=ro", uri=True) as db:
        rows = db.execute("""
            SELECT a.status, a.started_at, a.finished_at
            FROM attempts AS a JOIN runs AS r ON r.id = a.run_id
            WHERE json_extract(r.record_json, '$.campaign_id') = ?
            """, (campaign,)).fetchall()
    finished = [(datetime.fromisoformat(start), datetime.fromisoformat(end))
                for _, start, end in rows if end]
    if not finished:
        raise ValueError(f"No stored attempt timings for {campaign}")
    elapsed = (max(e for _, e in finished) - min(s for s, _ in finished)).total_seconds() / 3600
    total = sum((e - s).total_seconds() for s, e in finished) / 3600
    return f"{elapsed:.3f}", f"{total:.3f}", sum(status == "failed" for status, _, _ in rows)


def export_ledger(evidence):
    rows = [
        ["Initial explicit-site work", "no", "", "", "", "", "", "", "", "Original transcript",
         "Project origin. Explicit-site work used a distinct representation."],
        ["Early single-site radial and coordination search", "no", "21 candidates in initial comparison; 10 in coordination fit",
         "", "", "", "", "", "", "Original transcript", "Candidate counts are historical reports. Runs and reuse are incompletely inventoried."],
        ["Early extended single-site checks", "no", "", "2.87", "", "", "", "", "", "Original transcript",
         "Historical reported additional MD. Integration split unavailable."],
        ["Single-site round five", "no", "22 candidates", "3.49", "", "", "", "", "",
         "Original transcript; archived round-five EOS and ambient reports",
         "Reported 2.96 ns training and 0.53 ns fresh validation. Equilibration split unavailable."],
        ["c34 round-six training", "yes", "35 candidates, 250 trajectories", "7.040", "", "", "", "", "",
         "round6_fit/RUN_BUDGET.json", "40 LLM-SR records include repeat candidates. Aggregate LAMMPS loop time 2376.3 s."],
        ["c34 reserved validation", "yes", "7 trajectories", "0.600", "0.090", "0.510", "", "", "",
         "round6_validation/PREDECLARED_PROTOCOL.json", "Candidate budget only. Native mW validation has a separate campaign record."],
        ["Later c34 EOS audit", "no", "29 replicas across 9 states", "", "", "", "", "", "", "eos-decision.json",
         "Adaptive pressure convergence audit."],
        ["Pre-c35 personal Codex project", "no", "", "", "", "", "", "", "", "Project named by author",
         "Primary project export unavailable in checkout. No numerical budget assigned."],
        ["c35 coefficient search", "no", "2281 registered candidates", "", "", "", "", "", "",
         "c35 optimization registry snapshot", "Registry candidates include generated numerical trials and are not LLM calls."],
    ]
    modern = [
        ("Independent c35 and ML-BOP comparison", "108 replicas, 864 run records", 226.8, 10.8, 216,
         "track1-confirmation", "c35-track1-confirmation-v1", "c35-track1-terminal-comparison-v1.json",
         "Three coefficient models and ML-BOP. Adaptive chunk records counted once by integrated budget."),
        ("c36 nine-state confirmation", "27 replicas", 56.7, 2.7, 54, "k2-confirmation",
         "c35-k2-confirmation-v1", "c35-k2-confirmation-v1.json", "Compares with c35 data already counted in Track 1."),
        ("New ambient comparator runs", "75 replicas", 140.7, 7.5, 133.2, "published-baselines",
         "c35-published-baselines-v1", "c35-published-baselines-v1.json", "Reused archive arms add no integration to this entry."),
        ("Extended five-model benchmark", "237 replicas", 467.4, 23.7, 443.7, "benchmark-v2",
         "c35-benchmark-v2", "c35-benchmark-v2.json", "Includes NPT density, diffusion and finite-size states."),
        ("c36 finite-size addendum", "6 replicas", 4.2, .6, 3.6, "benchmark-v2",
         "c35-benchmark-v2-addendum-k2", "c35-benchmark-v2-addendum-k2.json", "Reuses the central 4096-site density state."),
    ]
    for stage, jobs, total, equil, prod, namespace, campaign, source, note in modern:
        try:
            elapsed, wall, failures = attempt_accounting(namespace, campaign)
        except ValueError:
            elapsed, wall, failures = "", "", ""
        rows.append([stage, "yes", jobs, f"{total:.3f}", f"{equil:.3f}", f"{prod:.3f}",
                     elapsed, wall, failures, source, note])
    with (evidence/"campaign-ledger.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["stage", "table", "jobs", "integrated_ns", "equilibration_ns", "production_ns",
                         "elapsed_hours", "summed_attempt_wall_hours", "failed_attempts", "record", "coverage"])
        writer.writerows(rows)


def export_replica_records(evidence):
    records = evidence/"replicas"
    records.mkdir(exist_ok=True)
    for namespace in ("track1-confirmation", "k2-confirmation", "published-baselines", "benchmark-v2"):
        store = ROOT/".waterpot/namespaces"/namespace
        database = store/"index.sqlite3"
        with sqlite3.connect(database.as_uri()+"?mode=ro", uri=True) as db:
            rows = db.execute("""
                SELECT r.record_json, a.sha256
                FROM run_artifacts AS a JOIN runs AS r ON r.id = a.run_id
                WHERE a.role = 'tier-b-analysis' AND r.status = 'complete'
                ORDER BY r.id, a.sha256
                """).fetchall()
        if not rows:
            raise ValueError(f"No completed analysis records for {namespace}")
        fields = ("id", "logical_job_id", "campaign_id", "model_label", "candidate_id", "group_id",
                  "ensemble", "temperature_K", "density_g_cm3", "target_pressure_bar", "sites", "seed",
                  "replica", "timestep_fs", "equilibration_ps", "production_ps", "extension_ps",
                  "scientific_protocol_sha256", "execution_profile_sha256")
        with (records/f"{namespace}.jsonl").open("w") as stream:
            for run, sha in rows:
                data = json.loads(run)
                analysis = store/"objects"/sha[:2]/sha[2:]
                if digest(analysis) != sha:
                    raise ValueError(f"Replica analysis checksum mismatch: {namespace}/{sha}")
                record = {name: data.get(name) for name in fields}
                record.update(artifact_sha256=sha, analysis=json.loads(analysis.read_bytes()))
                stream.write(json.dumps(record, sort_keys=True, separators=(",", ":"))+"\n")


def collect():
    evidence = HERE/"evidence"
    figures = HERE/"figures"
    for folder in ("reports", "protocols", "historical", "reference", "environment"):
        (evidence/folder).mkdir(exist_ok=True, parents=True)
    figures.mkdir(exist_ok=True)
    export_models(evidence)
    export_ledger(evidence)
    export_replica_records(evidence)
    for folder in ("reports", "protocols", "environment"):
        for path in (ROOT/folder).iterdir():
            if path.is_file():
                shutil.copy2(path, evidence/folder/path.name)
    for name in ("TRAINING.md", "VALIDATION.md", "CAMPAIGN_REPRODUCTION.txt", "DATA_MANIFEST.json"):
        shutil.copy2(ROOT/name, evidence/"historical"/name)
    with ZipFile(ROOT/"Overleaf-project.zip") as original:
        for name, suffix in (("training", "pdf"), ("validation", "pdf"), ("cost", "png")):
            (figures/f"c34-{name}.{suffix}").write_bytes(original.read(f"figures/{name}.{suffix}"))
        for member in original.namelist():
            if member.startswith("evidence/") and not member.endswith("/"):
                path = evidence/"historical"/Path(member).relative_to("evidence")
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(original.read(member))
    with ZipFile(ROOT/"Campaign-source-and-audit.zip") as original:
        base = "outputs/cg_water/"
        members = {
            "round5_validation/COMPARISON.json": "historical/round5_comparison.json",
            "round6_fit/N512_RDF_34.npz": "reference/rdf_target_and_screen.npz",
            "round6_reference/Skinner2013_gOO_295p15K.npz": "reference/Skinner2013_gOO_295p15K.npz",
            "round6_llmsr/native_final/prompt_039.txt": "historical/round6_llmsr/example_prompt.txt",
            "round6_llmsr/native_final/proposal_039.json": "historical/round6_llmsr/example_proposal.json",
            "round6_llmsr/SNAPSHOT_MANIFEST.json": "historical/round6_llmsr/SNAPSHOT_MANIFEST.json",
        }
        for member, name in members.items():
            (evidence/name).write_bytes(original.read(base+member))
    manifest = {str(p.relative_to(evidence)): digest(p) for p in sorted(evidence.rglob("*"))
                if p.is_file() and p.name != "SHA256.json"}
    (evidence/"SHA256.json").write_text(json.dumps(manifest, indent=2)+"\n")


if __name__ == "__main__":
    collect()
