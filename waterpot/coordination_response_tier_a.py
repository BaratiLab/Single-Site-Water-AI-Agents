"""Run and retain the five matched Tier A states of the frozen screen nominee."""
from __future__ import annotations

import fcntl
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from .bounded_symbolic import _block_estimates, _passed, _read_parent, load_bounded_protocol
from .candidate_execution import candidate_execution_profile
from .candidate_model import materialize_candidate
from .coordination_response import NAME, ROOT, save
from .optimization import canonical_json, content_hash
from .sensitivity_workflow import evaluate_sensitivity, load_sensitivity_protocol
from .store import sha256_file
from .tier0 import evaluate_tier0
from .tier_a import LammpsTierARunner, load_tier_a_protocol


def verified(path, key):
    obj = json.loads(path.read_text())
    if obj[key] != content_hash({k:v for k,v in obj.items() if k != key}):
        raise ValueError(f"invalid checksum in {path}")
    return obj


def materialize(directory, candidate, parent_profile):
    m = materialize_candidate(candidate, json.loads((ROOT/"frozen-c34.json").read_text()))
    arts = {}
    for role, name, data in [("model-json","model.json",m["model_bytes"]),
                              ("parameter-file","model.params",m["parameter_bytes"])]:
        path = directory/name
        path.write_bytes(data)
        arts[role] = {"path":str(path),"sha256":sha256_file(path),"bytes":len(data)}
    profile = candidate_execution_profile(m["candidate_id"],m,arts["model-json"],arts["parameter-file"],
                                          parent_profile,ROOT)
    path = directory/"profile.json"
    path.write_bytes(canonical_json(profile)+b"\n")
    arts["execution-profile"] = {"path":str(path),"sha256":sha256_file(path),"bytes":path.stat().st_size}
    return m,profile,arts


def run_state(directory, profile, state, contract):
    key = state["purpose"]
    central = key == "central-structure-nve"
    protocol = {**load_tier_a_protocol(), **{field:contract[field] for field in
                ("seed","timestep_fs","thermostat_damping_fs","equilibration_ps","production_ps","nve_ps")},
                "temperature_K":state["temperature_K"]}
    identity = content_hash([profile["sha256"],state,protocol])
    path = directory/(key+".json")
    if not path.exists():
        # Exclusive reservation prevents a second integration after interruption.
        with (directory/(key+".start")).open("x") as f:
            f.write(identity)
        data = LammpsTierARunner(ROOT)(profile,state["density_g_cm3"],protocol,central=central)
        for field in ("frames_A","boxes_A"):
            data[field] = [v.tolist() for v in data[field]]
        record = {"identity":identity,"state":data}
        save(path,{**record,"sha256":content_hash(record)})
    record = verified(path,"sha256")
    if record["identity"] != identity:
        raise ValueError("cached state identity mismatch")
    return key, record["sha256"]


def campaign():
    reports = ROOT/"reports"
    stage = json.loads((ROOT/f"protocols/{NAME}.json").read_text())
    screen = verified(reports/f"{NAME}-screen.json","report_sha256")
    selected = verified(reports/f"{NAME}-selection.json","freeze_sha256")
    candidate = selected["candidate"]
    if (not screen["heldout_overlap_pass"] or selected["protocol_sha256"] != content_hash(stage)
            or selected["freeze_sha256"] != screen["selection_sha256"]
            or content_hash(candidate) != screen["candidate_id"] or candidate["parent_id"] != stage["parent_id"]):
        raise ValueError("screen or candidate mismatch")
    bounded = load_bounded_protocol()
    _, _, parent_profile, baseline = _read_parent(ROOT,bounded)
    control_report = verified(reports/"c35-bounded-symbolic-tier-a-checkpoint-v2.json","checkpoint_sha256")
    ctrl = control_report["tier_a"]["0.0"]
    p = load_sensitivity_protocol()
    if (ctrl["protocol_sha256"] != content_hash(p) or ctrl["design"]["matched_seed"] != p["seed"]
            or not control_report["zero_coupling_parity"]["passed"]
            or control_report["parent"]["candidate_id"] != candidate["parent_id"]
            or p["total_md_ps_per_candidate"] != stage["tier_a_new_md_cap_ps"]):
        raise ValueError("incompatible control or budget")
    directory = ROOT/".waterpot"/"namespaces"/NAME/screen["candidate_id"]
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/"campaign.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        m, profile, arts = materialize(directory,candidate,parent_profile)
        tier0 = evaluate_tier0(m["candidate_id"],candidate,m["model"],profile,arts,root=ROOT)
        save(reports/f"{NAME}-tier0.json",tier0)
        if tier0["status"] != "passed":
            raise RuntimeError("Tier 0 failed")
        completed = {}
        monitor = reports/f"{NAME}-monitor.json"
        def progress(status):
            save(monitor, {"candidate_id":screen["candidate_id"],"status":status,
                           "completed_states":list(sorted(completed)),"total_states":len(p["states"])})
        progress("running")
        try:
            with ProcessPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(run_state,directory,profile,s,p) for s in p["states"]]
                for future in as_completed(futures):
                    key,digest = future.result()
                    completed[key] = digest
                    progress("running")
        except BaseException:
            progress("interrupted")
            raise
        states = {}
        for state in p["states"]:
            data = verified(directory/(state["purpose"]+".json"),"sha256")["state"]
            for field in ("frames_A","boxes_A"):
                data[field] = [np.array(v) for v in data[field]]
            states[(state["temperature_K"],state["density_g_cm3"])] = data
        def replay(profile, density, protocol, *, central):
            return states[(protocol["temperature_K"],density)]
        result = evaluate_sensitivity(m["candidate_id"],m["model"],profile,baseline,root=ROOT,protocol=p,
                                      runner=replay,design_record=screen["spec"])
        if result["tier_a"] is None or result["integrated_ps"] != stage["tier_a_new_md_cap_ps"]:
            raise RuntimeError(f"incomplete evaluation: {result.get('failure')}")
        blocks = _block_estimates(list(states.values()),10)
        result["uncertainty_blocks"] = blocks
        diffs = np.array([b["expansion_K_inverse"]-c["expansion_K_inverse"]
                          for b,c in zip(blocks,ctrl["uncertainty_blocks"],strict=True)])
        half = float(1.96*diffs.std(ddof=1)/np.sqrt(len(diffs)))
        s, old = result["sensitivity"],ctrl["sensitivity"]
        target = bounded["selection"]["expansion_target_K_inverse"]
        gain = abs(old["expansion"]-target)-abs(s["expansion"]-target)
        checks = {key:_passed(s[key],v) for key,v in bounded["selection"]["regression_gates"].items()}
        checks.update({"tier_a":result["status"]=="passed",
                       "runtime_guards":all(v["symbolic_runtime"]["guard_passed"]
                                            and v["dangerous_neighbor_builds"]==0 for v in states.values()),
                       "minimum_improvement":gain>=bounded["selection"]["minimum_expansion_improvement_K_inverse"],
                       "resolved":gain>half,"slope":s["pressure_temperature_slope"]>old["pressure_temperature_slope"]})
        checkpoint = {"status":"tier-a-complete-paused","candidate_id":screen["candidate_id"],"screen_sha256":screen["report_sha256"],
                      "control_sha256":control_report["checkpoint_sha256"],"tier0_sha256":content_hash(tier0),
                      "state_hashes":completed,"new_integrated_ps":result["integrated_ps"],"heldout_screen":screen["validation"],
                      "control":old,"evidence":result,"expansion_improvement":gain,"paired_half_width_95":half,
                      "checks":checks,"survives":all(checks.values()),"artifacts":arts,"tier_b_started":False}
        checkpoint["checkpoint_sha256"] = content_hash(checkpoint)
        save(reports/f"{NAME}-checkpoint.json",checkpoint)
        progress("tier-a-complete-paused")
        return {k:checkpoint[k] for k in ("status","survives","checks","expansion_improvement","paired_half_width_95")}


if __name__ == "__main__":
    print(json.dumps(campaign(),indent=2))
