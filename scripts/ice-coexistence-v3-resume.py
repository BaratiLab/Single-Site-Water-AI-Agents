#!/usr/bin/env python3
"""Recover the v3 queue while keeping the frozen simulation code and parameters."""
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
import fcntl
import importlib.util
import json
from multiprocessing import get_context
import os
from pathlib import Path
import subprocess
import sys
import time

spec = importlib.util.spec_from_file_location("ice_v3", Path(__file__).with_name("ice-coexistence-v3.py"))
v3 = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = v3
spec.loader.exec_module(v3)
OUT = v3.OUT
JOBS = OUT / "jobs"
DEVIATION = "protocols/ice-coexistence-v3-deviation-1.json"
LINEAGE = ".waterpot/c35-lineage-benchmark-v1/production-status.json"


def frozen_inputs():
    p = v3.read(v3.PROTOCOL)
    freeze = json.loads((OUT/"launch.json").read_text())["analysis_commit"]
    for path in (v3.PROTOCOL, p["seed_manifest"]["path"], "scripts/ice-coexistence-v3.py",
                 "scripts/ice-coexistence-smoke.py"):
        content = subprocess.check_output(["git", "show", f"{freeze}:{path}"], cwd=v3.ROOT)
        if (v3.ROOT/path).read_bytes() != content:
            raise RuntimeError(f"Frozen source changed: {path}")
    hashes = dict(p["engine"]["sha256"])
    for key in ("seed_manifest","benchmark_protocol","model_identity_source","liquid_density_source","supersedes"):
        row = p[key]
        hashes[row["path"]] = row["sha256"]
    profiles = {}
    original = v3.model_profiles(v3.load_protocol())
    for name, item in p["models"].items():
        profile = original[item["benchmark_label"]]
        if profile["sha256"] != item["execution_profile_sha256"]:
            raise RuntimeError(f"Execution profile changed: {name}")
        source = profile["model"]
        for field in ("model","parameter"):
            if f"{field}_path" in item:
                hashes[item[f"{field}_path"]] = hashes[source[f"{field}_file"]] = item[f"{field}_sha256"]
        params = item["parameter_path"]
        profiles[name] = {**profile,"model":{**source,"parameter_file":params,
            "pair_coeff":[params if value == source["parameter_file"] else value for value in source["pair_coeff"]]}}
    for path, digest in hashes.items():
        if v3.digest(path) != digest:
            raise RuntimeError(f"Frozen digest changed: {path}")
    return p, profiles, freeze


def identity(pid):
    try:
        fields = (Path("/proc")/str(pid)/"stat").read_text().rsplit(")",1)[1].split()
        return fields[19] if fields[0] != "Z" else None
    except (OSError, IndexError):
        return None


def legacy_active():
    """Identify still-open LAMMPS job logs in the original controller's workers."""
    proc = Path("/proc")
    controllers, parents = set(), {}
    for path in proc.iterdir():
        if not path.name.isdigit():
            continue
        try:
            if path.stat().st_uid != os.getuid():
                continue
            argv = (path/"cmdline").read_bytes().split(b"\0")
            if any(Path(os.fsdecode(arg)).name == "ice-coexistence-v3.py" for arg in argv[1:2]):
                controllers.add(int(path.name))
            stat = (path/"stat").read_text().rsplit(")",1)[1].split()
            if stat[0] != "Z":
                parents[int(path.name)] = int(stat[1])
        except (OSError,IndexError):
            continue
    active = {}
    for pid, parent in parents.items():
        if parent not in controllers:
            continue
        try:
            for fd in (proc/str(pid)/"fd").iterdir():
                try:
                    log = Path(os.readlink(fd))
                except OSError:
                    continue
                if log.name == "lammps.log" and log.parent.parent.parent == JOBS:
                    active[log.parent.parent.name] = pid
        except OSError:
            continue
    return active, controllers


def lineage_slots():
    try:
        status = v3.read(LINEAGE)
        if status.get("state") in {"complete","failed","stopped","disk-stopped"}:
            return 0
        n = status["stages"][status["current_stage"]]["status_counts"].get("running",0)
        return int(n)
    except (OSError, KeyError, ValueError, TypeError):
        return 10


def raw_results():
    items = {}
    for path in sorted(JOBS.glob("*/result.json")):
        item = json.loads(path.read_text())
        if item["id"] != path.parent.name:
            raise RuntimeError(f"Raw job identity mismatch: {path}")
        items[item["id"]] = item
    return items


def execute(p, seeds, profile, item):
    marker = OUT/"resume-active"/f"{item['id']}.json"
    v3.write(marker,{"pid":os.getpid(),"start_ticks":identity(os.getpid())})
    try:
        return v3.execute(p,seeds,profile,item)
    finally:
        marker.unlink(missing_ok=True)


def recovery_workers():
    active = {}
    for path in (OUT/"resume-active").glob("*.json"):
        row = json.loads(path.read_text())
        if identity(row["pid"]) == row["start_ticks"] and row["start_ticks"] is not None:
            active[path.stem] = row["pid"]
    return active


def coarse_jobs(p):
    c = p["coexistence"]
    grids = {"mW":c["temperature_plans"]["mW"]["temperature_K"],
             "c36":c["temperature_plans"]["c36"]["initial_temperature_K"]}
    return ([v3.job("coexistence",m,t,r) for m,temps in grids.items() for t in temps for r in (0,1)]
            +[v3.job("size_check","c36",295,0)]
            +[v3.job("density",m,273.15,r,"solid") for m in p["models"] for r in range(p["density"]["replicas"])]
            +[v3.job("fusion","mW",274.6,r,phase) for phase in ("solid","liquid") for r in (0,1)])


def tiebreak(items, results):
    temps = {(x["model"],x["temperature_K"]) for x in items if x["purpose"]=="coexistence"}
    needed = []
    for m,t in sorted(temps):
        pair = [results.get(v3.job("coexistence",m,t,r)["id"]) for r in (0,1)]
        if all(x and x["status"]=="complete" for x in pair) and pair[0]["outcome"]!=pair[1]["outcome"]:
            needed.append(v3.job("coexistence",m,t,2))
    return needed


def save_snapshot(stem, results):
    for suffix in (".json",".md"):
        target = OUT/f"{stem}{suffix}"
        if not target.exists():
            target.write_bytes(v3.REPORT.with_suffix(suffix).read_bytes())
        if stem == "first-round":
            public = v3.ROOT/"reports"/f"ice-coexistence-v3-first-round{suffix}"
            if not public.exists():
                public.write_bytes(target.read_bytes())
    print(stem, len(results), "terminal job records", flush=True)


def recover():
    p, profiles, freeze = frozen_inputs()
    d = v3.read(DEVIATION)
    seeds = v3.read(p["seed_manifest"]["path"])
    launch = json.loads((OUT/"launch.json").read_text())
    started = time.monotonic()-(time.time()-(OUT/"launch.json").stat().st_mtime)
    host = {**launch["host"],"slot_policy":"campaign slots only","recovery_pid":os.getpid()}
    plan = launch["planning"]
    (OUT/"resume-active").mkdir(exist_ok=True)
    coarse = coarse_jobs(p)
    todo = {}
    signature = None
    with ProcessPoolExecutor(max_workers=16,mp_context=get_context("spawn")) as pool:
        while True:
            for future in [x for x in todo if x.done()]:
                item = todo.pop(future)
                try:
                    outcome = future.result()
                    print(item["id"],outcome["status"],outcome.get("outcome"),flush=True)
                except Exception as exc:
                    root = JOBS/item["id"]
                    root.mkdir(exist_ok=True)
                    if not (root/"result.json").exists():
                        v3.write(root/"result.json",{**item,"status":"failed","failed_stage":"worker",
                            "reason":str(exc),"outcome":None,"integrated_ns":0,"stages":{}})
            raw = raw_results()
            old, old_controllers = legacy_active()
            foreign = recovery_workers()
            owned = {item["id"] for item in todo.values()}
            external = (set(old)|set(foreign))-owned-set(raw)
            mw_table = v3.votes(raw,"mW")
            mw_bound = v3.bracket(mw_table)
            first = coarse+tiebreak(coarse,raw)
            first_done = all(x["id"] in raw for x in first)
            grids_done = all(x["id"] in raw for x in first if x["purpose"]=="coexistence")
            state = "running first round"
            refinement, fusion = [], []
            if grids_done:
                c36_coarse = v3.bracket(v3.votes({x["id"]:raw[x["id"]] for x in first
                                                  if x["model"]=="c36" and x["purpose"]=="coexistence"},"c36"))
                known = p["coexistence"]["temperature_plans"]["c36"]["initial_temperature_K"]
                if c36_coarse:
                    temps = [t for t in seeds["coexistence_temperature_index_K"]["c36"]
                             if c36_coarse[0]<t<c36_coarse[1] and t not in known]
                    refinement = [v3.job("coexistence","c36",t,r) for t in temps for r in (0,1)]
                    refinement += tiebreak(refinement,raw)
                if all(x["id"] in raw for x in refinement):
                    bounds = v3.bracket(v3.votes(raw,"c36"))
                    if bounds:
                        fusion = [v3.job("fusion","c36",sum(bounds)/2,r,phase)
                                  for phase in ("solid","liquid") for r in (0,1)]
            all_work = first+refinement+fusion
            complete = first_done and all(x["id"] in raw for x in all_work)
            if complete:
                state = "production complete"
            elif first_done:
                state = "running refinement or c36 fusion"
            lineage = lineage_slots()
            ice = len(owned|external)
            host.update(active_ice=ice,active_lineage=lineage,combined_active=ice+lineage)
            update = (len(raw),state,tuple(sorted(external)),lineage)
            if update != signature:
                v3.report(p,freeze,host,raw,state,plan,started)
                signature = update
            if mw_bound and not (OUT/"first-round.md").exists():
                v3.report(p,freeze,host,raw,"mW bracket resolved during first round",plan,started)
                save_snapshot("first-round",raw)
                print("MW BRACKET",mw_bound,flush=True)
            if first_done and not (OUT/"first-round-complete.md").exists():
                v3.report(p,freeze,host,raw,"first round complete",plan,started)
                save_snapshot("first-round-complete",raw)
            if complete:
                v3.report(p,freeze,host,raw,state,plan,started)
                print("PRODUCTION COMPLETE",flush=True)
                return
            slot = max(0,min(16-ice, 26-ice-lineage))
            rank = {name:i for i,name in enumerate(d["priority"])}
            pending = sorted((x for x in all_work if x["id"] not in (set(raw)|owned|external)),
                             key=lambda x: rank.get(x["id"],len(rank)))
            for item in pending:
                if not slot:
                    break
                root = JOBS/item["id"]
                if root.exists():
                    if old_controllers:  # Do not touch any unowned legacy directory until its controller exits.
                        continue
                    archive = OUT/"interrupted-attempts"
                    archive.mkdir(exist_ok=True)
                    destination = archive/f"{item['id']}-{time.time_ns()}"
                    root.rename(destination)
                    print("Archived interrupted attempt",destination,flush=True)
                future = pool.submit(execute,p,seeds,profiles[item["model"]],item)
                todo[future] = item
                slot -= 1
                print("Submitted",item["id"],flush=True)
            if todo:
                wait(todo,timeout=20,return_when=FIRST_COMPLETED)
            else:
                time.sleep(20)


def main():
    with (OUT/"recovery.lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another v3 recovery controller owns the queue",flush=True)
            return
        v3.write(OUT/"recovery-controller.json",{"pid":os.getpid(),"start_ticks":identity(os.getpid()),
                  "started_at":datetime.now(timezone.utc).isoformat(),"runner_sha256":v3.digest(Path(__file__)),
                  "deviation_sha256":v3.digest(DEVIATION)})
        recover()


if __name__ == "__main__":
    main()
