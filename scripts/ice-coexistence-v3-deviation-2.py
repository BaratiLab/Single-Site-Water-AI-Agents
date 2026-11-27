#!/usr/bin/env python3
"""Run only the additional mW control and apply the unchanged v3 analysis."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
import fcntl
import importlib.util
import json
from multiprocessing import get_context
import os
from pathlib import Path
import subprocess
import sys
import time

spec = importlib.util.spec_from_file_location(
    "ice_v3_recovery", Path(__file__).with_name("ice-coexistence-v3-resume.py")
)
recovery = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = recovery
spec.loader.exec_module(recovery)
v3 = recovery.v3
PATH = "protocols/ice-coexistence-v3-deviation-2.json"


def execute(p, seeds, profile, item):
    return v3.execute(p, seeds, profile, item)


def main():
    with (v3.OUT/"recovery.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run()


def run():
    p, profiles, analysis_commit = recovery.frozen_inputs()
    d = v3.read(PATH)
    commit = subprocess.check_output(["git","log","-1","--format=%H","--",PATH],cwd=v3.ROOT,text=True).strip()
    for path in (PATH, str(Path(__file__).relative_to(v3.ROOT))):
        if (v3.ROOT/path).read_bytes() != subprocess.check_output(["git","show",f"{commit}:{path}"],cwd=v3.ROOT):
            raise RuntimeError(f"Amendment input differs from its committed bytes: {path}")
    old = d["pre_amendment_evidence"]
    if v3.digest(old["report"]) != old["report_sha256"]:
        raise RuntimeError("Original analysis changed")
    state = d["new_state"]
    model, temp = state["model"], state["temperature_K"]
    items = [v3.job(state["purpose"],model,temp,r) for r in (0,1,2)]
    new_ids = {x["id"] for x in items}
    paths = {f.parent.name:v3.digest(f) for f in recovery.JOBS.glob("*/result.json") if f.parent.name not in new_ids}
    digest = sha256(json.dumps(paths,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if len(paths)!=old["raw_job_count"] or digest!=old["raw_job_id_to_sha256_map_sha256"]:
        raise RuntimeError("Pre-amendment raw records changed")
    active, old_controllers = recovery.legacy_active()
    if active or old_controllers or recovery.recovery_workers():
        raise RuntimeError("An existing v3 worker or controller is active")
    seeds = v3.read(p["seed_manifest"]["path"])
    seeds["coexistence_temperature_index_K"][model].append(temp)
    for item in items:
        expected = state["stage_seeds"][str(item["replica"])]
        for stage, seed in expected.items():
            if v3.seed_for(seeds,item,stage)!=seed:
                raise RuntimeError("Amendment seed drift")
    raw = recovery.raw_results()
    used = {row["seed"] for name in paths for row in raw[name]["stage_accounting"]}
    fresh = {n for entry in state["stage_seeds"].values() for n in entry.values()}
    if len(fresh)!=9 or fresh & used:
        raise RuntimeError("Amendment seeds are not unique and fresh")
    count = min(d["execution"]["maximum_workers"],d["execution"]["planned_concurrency"])
    host = {"workers":count,"maximum_workers":d["execution"]["maximum_workers"],"lineage_reserved":10,
            "load_1_5_15":os.getloadavg(), "online_cpus":len(os.sched_getaffinity(0))}
    print("Deviation 2 launch",commit,"workers",count,"host load",host["load_1_5_15"],flush=True)
    v3.REPORT = v3.ROOT/d["output"]["report_stem"]
    started = time.monotonic()

    def batch(queue, pool):
        pending = {}
        for item in queue:
            name = item["id"]
            if name in raw:
                continue
            if (recovery.JOBS/name).exists():
                raise RuntimeError(f"Existing nonterminal attempt requires inspection: {name}")
            task = pool.submit(execute,p,seeds,profiles[model],item)
            pending[task] = item
            print("Submitted",name,flush=True)
        for task in as_completed(pending):
            value = task.result()  # v3.execute persists LAMMPS failures as terminal records.
            raw[value["id"]] = value
            print(value["id"],value["status"],value.get("outcome"),flush=True)

    with ProcessPoolExecutor(max_workers=count,mp_context=get_context("spawn")) as pool:
        batch(items[:2],pool)
        pair = [raw[x["id"]] for x in items[:2]]
        if all(x["status"]=="complete" for x in pair) and pair[0]["outcome"]!=pair[1]["outcome"]:
            batch(items[2:],pool)
    launch = json.loads((v3.OUT/"launch.json").read_text())
    v3.report(p,analysis_commit,host,raw,"production complete with deviation 2",launch["planning"],started)
    report_path = v3.REPORT.with_suffix(".json")
    report = json.loads(report_path.read_text())
    new_results = {key:raw[key] for key in sorted(new_ids & set(raw))}
    report.update(amendment={"path":PATH,"commit":commit,"sha256":v3.digest(PATH),
                            "original_raw_records":old["raw_job_count"],"disclosure":d["disclosure"],
                            "new_job_count":len(new_results),
                            "new_integrated_ns":sum(x["integrated_ns"] for x in new_results.values())})
    v3.write(report_path,report)
    with v3.REPORT.with_suffix(".md").open("a") as out:
        out.write(f"\n## Deviation 2\n\n{d['disclosure']} Amendment commit `{commit}`. "
                  f"{len(new_results)} mW replicas ran at 282 K, adding {report['amendment']['new_integrated_ns']:.3f} ns. "
                  "The original v3 report is preserved. The table above uses the original analysis and gate.\n")
    print("MW GATE",report["mW_gate_passed"],report["mW_gate_details"],flush=True)
    if report["mW_gate_passed"]:
        print("C36 TABLE ROW",json.dumps(report["results_by_model"]["c36"]),flush=True)
    print("DEVIATION 2 COMPLETE",flush=True)


if __name__ == "__main__":
    main()
