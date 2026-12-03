"""Check the paper's evidence and optional TeX logs without building a package."""

import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANUSCRIPT = ROOT / "manuscript"
EVIDENCE = MANUSCRIPT / "evidence"
MANIFEST = EVIDENCE / "SHA256.json"

FIGURES = (
    "workflow", "terms", "lineage", "rdf", "diagnosis", "density",
    "ice-coexistence", "response-si",
)
SI_TABLES = (
    "transfer", "coefficients", "eos", "pressures", "finite-size", "reweight", "implementation", "edge-cases",
)
ICE_PROTOCOLS = (
    "ice-coexistence-v1", "ice-coexistence-v1-seeds",
    "ice-coexistence-v2", "ice-coexistence-v2-seeds",
    "ice-coexistence-v3", "ice-coexistence-v3-seeds",
    "ice-coexistence-v3-deviation-1", "ice-coexistence-v3-deviation-2",
)
ICE_REPORTS = ("ice-coexistence-v1", "ice-coexistence-v3", "ice-coexistence-v3-deviation-2")
REQUIRED = (
    "manuscript/main.tex",
    "manuscript/si.tex",
    "manuscript/references.bib",
    "manuscript/placeholders.tex",
    "manuscript/generated/rdf-298K.npz",
    "reference/literature-values.json",
    "reports/agent-setup-v2.json",
    "reports/agent-setup-v2.md",
    "reports/human-input-log-v2.csv",
    "reports/process-cost-v2.json",
    "reports/c35-benchmark-v2-timing.json",
    "reports/c35-lineage-benchmark-v1.json",
    "reports/c36-ice-coexistence-v1.md",
    "reports/ice-coexistence-v3-launch.md",
    "scripts/run_ice_coexistence.py",
    *(f"manuscript/figures/{name}.pdf" for name in FIGURES),
    *(f"manuscript/generated/si/{name}.tex" for name in SI_TABLES),
    *(f"protocols/{name}.json" for name in ICE_PROTOCOLS),
    *(f"reports/{name}.{suffix}" for name in ICE_REPORTS for suffix in ("json", "md")),
)
TEX_FAILURE = re.compile(
    r"Overfull\s+\\[hv]box|undefined\s+(?:references?|citations?)|"
    r"(?:reference|citation)\s+.*?\bundefined\b",
    re.IGNORECASE,
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_digest(relative, expected):
    if digest(ROOT / relative) != expected:
        raise ValueError(f"SHA-256 mismatch for {relative}")


def check_evidence(refresh):
    recorded = read_json(MANIFEST)
    actual = {
        path.relative_to(EVIDENCE).as_posix(): digest(path)
        for path in sorted(EVIDENCE.rglob("*"))
        if path.is_file() and path != MANIFEST
    }
    changed = sorted(name for name, expected in recorded.items() if actual.get(name) != expected)
    if changed:
        raise ValueError("Missing or changed evidence: " + ", ".join(changed))
    added = sorted(actual.keys() - recorded.keys())
    if refresh:
        MANIFEST.write_text(json.dumps(actual, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif added:
        raise ValueError("Unlisted evidence: " + ", ".join(added))
    return len(actual)


def check_lineage():
    report = read_json(ROOT / "reports/c35-lineage-benchmark-v1.json")
    protocol = "protocols/c35-lineage-benchmark-v1.json"
    check_digest(protocol, report["protocol_sha256"])
    check_digest("protocols/c35-lineage-benchmark-v1-active.json", report["authorization_sha256"])
    spec = read_json(ROOT / protocol)
    seed_spec = spec["seeds"]
    seeds = read_json(ROOT / seed_spec["path"])
    canonical = json.dumps(seeds, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    seed_digest = hashlib.sha256(canonical).hexdigest()
    if seed_digest != report["seed_manifest_sha256"] or seed_digest != seed_spec["canonical_sha256"]:
        raise ValueError("Canonical SHA-256 mismatch for lineage seeds")
    for model in spec["models"].values():
        check_digest(model["model_file"], model["model_sha256"])
        check_digest(model["parameter_file"], model["parameter_sha256"])
    for name, expected in report["comparator_raw_sha256"].items():
        check_digest(f"reports/{name}", expected)


def check_ice():
    for name in ICE_REPORTS:
        report = read_json(ROOT / f"reports/{name}.json")
        base = "ice-coexistence-v1" if name.endswith("-v1") else "ice-coexistence-v3"
        check_digest(f"protocols/{base}.json", report["protocol_sha256"])
        seed = report["seed_manifest"]
        check_digest(seed["path"], seed["sha256"])
        if "amendment" in report:
            amendment = report["amendment"]
            check_digest(amendment["path"], amendment["sha256"])
        if "models" in report:
            for model in report["models"].values():
                for kind in ("model", "parameter"):
                    if model.get(f"{kind}_path"):
                        check_digest(model[f"{kind}_path"], model[f"{kind}_sha256"])


def check_tex(build):
    issues = []
    for name in ("main", "si"):
        pdf = build / f"{name}.pdf"
        log = build / f"{name}.log"
        if not pdf.is_file():
            issues.append(f"Missing {pdf.name}")
        if not log.is_file():
            issues.append(f"Missing {log.name}")
            continue
        for number, line in enumerate(log.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if TEX_FAILURE.search(line):
                issues.append(f"{log.name}:{number}: {line.strip()}")
    if issues:
        raise ValueError("\n".join(issues))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-evidence-manifest", action="store_true")
    parser.add_argument("--check-tex", action="store_true")
    parser.add_argument("--build-dir", type=Path, default=MANUSCRIPT / "build")
    args = parser.parse_args()

    missing = [name for name in REQUIRED if not (ROOT / name).is_file()]
    if missing:
        parser.exit(1, "Missing release inputs: " + ", ".join(missing) + "\n")
    try:
        check_lineage()
        check_ice()
        count = check_evidence(args.refresh_evidence_manifest)
        if args.check_tex:
            check_tex(args.build_dir)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Verified {count} evidence files and the lineage and ice report inputs.")


if __name__ == "__main__":
    main()
