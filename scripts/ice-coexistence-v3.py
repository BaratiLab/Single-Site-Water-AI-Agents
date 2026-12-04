#!/usr/bin/env python3
"""Run the frozen v3 ice benchmark under a single bounded process pool."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
import json
from math import sqrt
from multiprocessing import get_context
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time
import traceback

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot.benchmark_v2 import load_protocol, model_profiles
from waterpot.commands import render_setup
from waterpot.profile import lammps_pressure_from_bar, lammps_time_from_fs, EV_TO_KJ_MOL
from waterpot.runtime import load_lammps_module

BASE = runpy.run_path(str(ROOT / "scripts/ice-coexistence-smoke.py"))
PROTOCOL = "protocols/ice-coexistence-v3.json"
OUT = ROOT / ".waterpot/ice-coexistence-v3"
REPORT = ROOT / "reports/ice-coexistence-v3"


def read(path):
    return json.loads((ROOT / path).read_text())


def digest(path):
    return sha256((ROOT / path).read_bytes()).hexdigest()


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def preflight():
    p = read(PROTOCOL)
    freeze = subprocess.check_output(["git", "log", "-1", "--format=%H", "--", PROTOCOL],
                                     cwd=ROOT, text=True).strip()
    paths = [PROTOCOL, p["seed_manifest"]["path"], str(Path(__file__).relative_to(ROOT)),
             "scripts/ice-coexistence-smoke.py"]
    for path in paths:
        assert (ROOT / path).read_bytes() == subprocess.check_output(["git", "show", f"{freeze}:{path}"], cwd=ROOT)
    for item in ("seed_manifest", "benchmark_protocol", "liquid_density_source", "model_identity_source", "supersedes"):
        record = p[item]
        assert digest(record["path"]) == record["sha256"], item
    for path, expected in p["engine"]["sha256"].items():
        assert digest(path) == expected, path
    old = model_profiles(load_protocol())
    profiles = {}
    for name, item in p["models"].items():
        profile = old[item["benchmark_label"]]
        assert profile["sha256"] == item["execution_profile_sha256"], name
        source = profile["model"]
        for key in ("model", "parameter"):
            if f"{key}_path" in item:
                for path in (item[f"{key}_path"], source[f"{key}_file"]):
                    assert digest(path) == item[f"{key}_sha256"], path
        params = item["parameter_path"]
        profiles[name] = {**profile, "model": {**source, "parameter_file": params, "pair_coeff":
            [params if v == source["parameter_file"] else v for v in source["pair_coeff"]]}}
    workers = p["engine"]["max_workers"]
    reserved = p["engine"]["reserved_workers_for_lineage"]
    online = len(os.sched_getaffinity(0))
    load = os.getloadavg()
    active_lineage = reserved
    if active_lineage + workers > p["engine"]["max_combined_workers"] or load[0] + active_lineage + workers > online:
        raise RuntimeError(f"Shared host capacity unavailable: load {load}, {online} CPUs")
    return p, profiles, freeze, {"load_1_5_15": load, "online_cpus": online, "workers": workers,
                                  "lineage_reserved": reserved, "combined": workers + reserved}


def job(purpose, model, temperature, replica, phase=None):
    return {"purpose": purpose, "model": model, "temperature_K": temperature, "replica": replica,
            "phase": phase, "id": f"{purpose}-{model}-{temperature:g}-r{replica}" + (f"-{phase}" if phase else "")}


def seed_for(s, item, phase):
    model, purpose = item["model"], item["purpose"]
    idx = s["coexistence_temperature_index_K"][model].index(item["temperature_K"]) if purpose == "coexistence" else 0
    return s["base"] + s["model_offset"][model] + s["purpose_offset"][purpose] + 32*idx + 4*item["replica"] + s["stage_offset"][phase]


def snapshot(lmp):
    lo, hi, *_ = lmp.extract_box()
    box = np.asarray(hi) - lo
    n = lmp.get_natoms()
    pos = lmp.numpy.extract_atom("x")[:n].copy()
    ids = lmp.numpy.extract_atom("id")[:n]
    return (pos[np.argsort(ids)] - lo) % box, box


def crystal(pos, box):
    ih, ic = BASE["ice_labels"](pos, box)
    strict = ih | ic
    fraction = float(strict.mean())
    result = {"Ih_fraction": float(ih.mean()), "Ic_fraction": float(ic.mean()),
              "unassigned_fraction": 1-fraction, "strict_ice_fraction": fraction}
    if not strict.any():
        return {**result, "morphology": "unassigned", "largest_crystal_sites": 0}
    xyz = pos[strict]
    pairs = cKDTree(xyz, boxsize=box).query_pairs(3.5, output_type="ndarray")
    graph = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(xyz), len(xyz)))
    _, labels = connected_components(graph, directed=False)
    biggest = labels == np.bincount(labels).argmax()
    kinds = ic[strict][biggest]
    ic_fraction = float(kinds.mean())
    morphology = "Ih" if ic_fraction < 0.05 else "Ic" if ic_fraction >= 0.95 else "mixed Ih/Ic, stacking unresolved"
    if 0.05 <= ic_fraction < 0.95:
        # Compare registry across independent lateral quadrants in each bilayer.
        coord = xyz[biggest]
        planes = max(1, round(box[2] / 3.68))
        for shift in (0, 0.25, 0.5, 0.75):
            layer = ((coord[:, 2]/box[2]*planes+shift).astype(int)) % planes
            quadrant = (coord[:, 0] >= box[0]/2).astype(int) + 2*(coord[:, 1] >= box[1]/2)
            stamp = 4*layer+quadrant
            sizes = np.bincount(stamp,minlength=planes*4).reshape(-1,4)
            cubic = np.bincount(stamp,weights=kinds,minlength=planes*4).reshape(-1,4)
            ratios = cubic / np.maximum(1, sizes)
            full = (sizes >= 4).all(axis=1)
            if (full & (ratios >= 0.75).all(axis=1)).any() and (full & (ratios <= 0.25).all(axis=1)).any():
                morphology = "stacking-disordered Ih/Ic"
                break
    return {**result, "morphology": morphology, "largest_crystal_sites": int(biggest.sum()),
            "Ic_fraction_in_largest_crystal": ic_fraction, "non_Ih_flag": ic_fraction >= 0.05}


def run_stage(p, item, profile, stage, directory, positions, box, seed, eq, duration):
    directory.mkdir()
    initial = directory / "start.data"
    BASE["write_data"](initial, positions, box)
    sysinfo = profile["system"]
    units = sysinfo["units"]
    dt = p["timestep_fs"]
    nsteps = lambda ps: round(1000 * ps/dt)
    td = lammps_time_from_fs(p["thermostat_damping_fs"], units)
    pd = lammps_time_from_fs(p["barostat_damping_fs"], units)
    pressure = lammps_pressure_from_bar(p["pressure_bar"], units)
    axes = p["pressure_coupling"][stage]
    T = item["temperature_K"]
    settings = p["fusion"] if item["purpose"] == "fusion" else p["coexistence"]
    b = f"{axes} {pressure:.15g} {pressure:.15g} {pd:.15g}"
    commands = render_setup({"execution_profile": profile, "timestep_fs": dt}, initial, ROOT)
    commands += ["thermo 10000", "thermo_style custom step temp pxx pyy pzz density enthalpy lx ly lz",
                 "thermo_modify flush yes lost error"]
    hot = p["coexistence"]["liquid_melt_K"]
    commands += [f"velocity all create {hot if stage=='liquid' else T} {seed} mom yes rot no dist gaussian"]
    if stage == "liquid":
        commands += [f"fix hot all nvt temp {hot} {hot} {td}", f"run {nsteps(settings['liquid_melt_ps'])}",
                     "unfix hot", f"fix cool all npt temp {hot} {T} {td} {b}",
                     f"run {nsteps(settings['liquid_cool_ps'])}", "unfix cool"]
    commands += [f"fix bath all npt temp {T} {T} {td} {b}", f"run {nsteps(eq)}"]
    (directory / "setup.in").write_text("\n".join(commands)+"\n")
    engine = load_lammps_module(ROOT)
    lmp = engine.lammps(cmdargs=["-screen", "none", "-log", str(directory / "lammps.log")])
    elapsed = time.monotonic()
    try:
        lmp.commands_list(commands)
        n = lmp.get_natoms()
        start = snapshot(lmp)
        initial_type = crystal(*start)
        record = {"seed": seed, "sites": n, "initial_crystal": initial_type}
        if stage == "slab":
            budget = p["coexistence"]
            f0 = initial_type["strict_ice_fraction"]
            lo, hi = budget["decision"]["initial_fraction_range"]
            record["outcome"] = "unresolved"
            if not lo <= f0 <= hi:
                raise RuntimeError(f"Slab starts with strict ice fraction {f0:.4f}")
            period = budget["decision_check_interval_ps"]
            fraction = budget["decision"]["fractional_change_relative_to_initial_ice"]
            streak, since = None, None
            with (directory/"ice.tsv").open("w", buffering=1) as series:
                series.write("ps\tIh_plus_Ic\tPnormal_native\n")
                series.write(f"0\t{f0:.9g}\t{lmp.get_thermo('pzz'):.9g}\n")
                for ps in range(period, duration+1, period):
                    lmp.command(f"run {nsteps(period)} pre no post no")
                    pos, cell = snapshot(lmp)
                    labels = BASE["ice_labels"](pos, cell)
                    value = (labels[0] | labels[1]).mean()
                    series.write(f"{ps}\t{value:.9g}\t{lmp.get_thermo('pzz'):.9g}\n")
                    direction = "growth" if value >= f0*(1+fraction) else "melt" if value <= f0*(1-fraction) else None
                    if direction != streak:
                        streak, since = direction, ps
                    if ps < duration and direction and ps-since >= budget["decision"]["persistence_ps"]:
                        record.update(outcome=direction, threshold_crossing_ps=since)
                        break
                    if ps % 100 == 0:
                        np.savez_compressed(directory/"checkpoint.npz", positions=pos, box=cell, ps=ps)
                record["production_ps"] = ps
        else:
            target = directory/"bulk.tsv"
            fields = ["density", f"enthalpy/{n}", f"vol/{n}", "lx", "ly", "lz"]
            commands = [f"variable b{i} equal {field}" for i, field in enumerate(fields)]
            commands += [f"fix series all ave/time 100 10 1000 {' '.join('v_b'+str(i) for i in range(len(fields)))} file {target}",
                         f"run {nsteps(duration)}"]
            lmp.commands_list(commands)
            mean = np.loadtxt(target, ndmin=2)[:, 1:].mean(axis=0)
            record.update(production_ps=duration, density_g_cm3=float(mean[0]),
                          enthalpy_kJ_mol=float(mean[1])*(4.184 if units=="real" else EV_TO_KJ_MOL),
                          volume_cm3_mol=float(mean[2])*0.602214076, mean_lengths_A=mean[3:].tolist())
        final = snapshot(lmp)
        final_crystal = crystal(*final)
        record["final_crystal"] = final_crystal
        np.savez_compressed(directory/"final.npz", positions=final[0], box=final[1])
        if stage == "solid" and min(x["Ih_fraction"] for x in (initial_type,final_crystal)) < 0.90:
            raise RuntimeError("Bulk solid phase check failed")
        if stage == "liquid" and max(x["strict_ice_fraction"] for x in (initial_type,final_crystal)) > 0.10:
            raise RuntimeError("Bulk liquid phase check failed")
        if stage == "slab" and np.max(np.abs(final[1][:2]-box[:2])) > 1e-7:
            raise RuntimeError("Slab lateral dimensions drifted")
        return record, final
    finally:
        steps = int(lmp.extract_global("ntimestep"))
        write(directory/"progress.json", {"integrated_steps": steps, "wall_s": time.monotonic()-elapsed,
                                         "seed": seed, "sites": len(positions)})
        lmp.close()


def execute(p, s, profile, item):
    root = OUT/"jobs"/item["id"]
    root.mkdir()
    write(root/"job.json", item)
    c, d, f, g = (p[key] for key in ("coexistence","density","fusion","geometry"))
    purpose = item["purpose"]
    repeats = g["large_repeats"] if purpose=="size_check" else f["repeats"] if purpose=="fusion" else g["base_repeats"]
    stages = (item["phase"],) if item["phase"] else ("solid","liquid","slab")
    records, final = {}, {}
    try:
        for stage in stages:
            if stage == "slab":
                pos, box = final["solid"]
                lattice = box.copy()
                lattice[:2] = records["solid"]["mean_lengths_A"][:2]
                xy, cell = BASE["assemble"]((pos*(lattice/box),lattice),final["liquid"])
                eq, duration = c["slab_equilibration_ps"],c["slab_max_production_ps"]
            else:
                xy, cell = BASE["ideal_ice"](repeats)
                if purpose in ("density","fusion"):
                    schedule = d if purpose=="density" else f
                    eq,duration = schedule["equilibration_ps"],schedule["production_ps"]
                elif stage=="solid":
                    eq,duration = c["solid_equilibration_ps"],c["solid_lattice_average_ps"]
                else:
                    eq,duration = c["liquid_equilibration_ps"],c["liquid_production_ps"]
            records[stage],final[stage] = run_stage(p,item,profile,stage,root/stage,xy,cell,seed_for(s,item,stage),eq,duration)
            write(root/stage/"summary.json",records[stage])
        item = {**item, "status":"complete", "outcome":records.get("slab",{}).get("outcome")}
    except Exception as exc:
        item = {**item,"status":"failed","failed_stage":stage,"reason":str(exc)}
        (root/"exception.txt").write_text(traceback.format_exc())
    progress = [json.loads(path.read_text()) for path in root.glob("*/progress.json")]
    item.update(stages=records, integrated_ns=sum(x["integrated_steps"] for x in progress)*p["timestep_fs"]/1e6,
                stage_accounting=progress)
    write(root/"result.json",item)
    return item


def votes(results, model):
    grouped = {}
    for x in results.values():
        if x["purpose"]=="coexistence" and x["model"]==model:
            grouped.setdefault(x["temperature_K"],[]).append(x)
    table = {}
    for t, items in sorted(grouped.items()):
        outcomes = [x["outcome"] for x in items if x["status"]=="complete"]
        verdict = next((key for key in ("growth","melt") if outcomes.count(key)>=2),"unresolved")
        table[t] = {"verdict":verdict, "replicas":{x["replica"]:x.get("outcome") or x["status"] for x in items}}
    return table


def bracket(table):
    lower = max((t for t,x in table.items() if x["verdict"]=="growth"),default=None)
    upper = min((t for t,x in table.items() if x["verdict"]=="melt"),default=None)
    return [lower,upper] if lower is not None and upper is not None and lower<upper else None


def average(values):
    return {"mean":float(np.mean(values)), "se":float(np.std(values,ddof=1)/sqrt(len(values)))}


def phase_properties(results, model):
    phase_data = {phase:[x["stages"][phase] for x in results.values()
                        if x["purpose"]=="fusion" and x["model"]==model and x["phase"]==phase and x["status"]=="complete"]
                  for phase in ("solid","liquid")}
    if any(len(x)!=2 for x in phase_data.values()):
        return None
    liquid, solid = (np.array([[x[key] for key in ("enthalpy_kJ_mol","volume_cm3_mol","density_g_cm3")]
                              for x in phase_data[phase]]) for phase in ("liquid","solid"))
    temp = next(x["temperature_K"] for x in results.values() if x["purpose"]=="fusion" and x["model"]==model)
    dh,dv,_ = liquid.mean(axis=0)-solid.mean(axis=0)
    cov = (np.cov(liquid,rowvar=False)+np.cov(solid,rowvar=False))/2
    metric = lambda value, se: {"mean":float(value),"se":float(se)}
    gradient = np.array([-0.0001*temp*dv/dh**2,0.0001*temp/dh,0]) if dh else None
    return {"temperature_K":temp,"delta_H_kJ_mol":metric(dh,sqrt(cov[0,0])),
            "delta_H_J_molecule":metric(dh*1000/6.02214076e23,sqrt(cov[0,0])*1000/6.02214076e23),
            "delta_V_cm3_mol":metric(dv,sqrt(cov[1,1])),
            "delta_S_J_mol_K":metric(1000*dh/temp,1000*sqrt(cov[0,0])/temp),
            "dTm_dP_K_bar":None if gradient is None else metric(0.0001*temp*dv/dh,sqrt(max(0,gradient@cov@gradient))),
            "ice_density_g_cm3":average(solid[:,2]),"liquid_density_g_cm3":average(liquid[:,2])}


def report(p, freeze, host, results, state, expected, started):
    grids = {m:votes(results,m) for m in ("mW","c36")}
    bounds = {m:bracket(g) for m,g in grids.items()}
    props = {m:phase_properties(results,m) for m in grids}
    mw = bounds["mW"]
    gate = (mw is not None and mw[0] <= 274.6 <= mw[1] and props["mW"] is not None
            and abs(props["mW"]["delta_H_kJ_mol"]["mean"]-5.27)<=0.5)
    liquid = read(p["liquid_density_source"]["path"])["models"]
    rows = {}
    for name, model in p["models"].items():
        by_density = [x["stages"]["solid"]["density_g_cm3"] for x in results.values()
                      if x["purpose"]=="density" and x["model"]==name and x["status"]=="complete"]
        rho = average(by_density) if len(by_density)==3 else None
        den = liquid[model["benchmark_label"]]["rho_t"]["273.15"]
        ratio = None if rho is None else {"mean":rho["mean"]/den["mean"],"se":sqrt(
            (rho["se"]/den["mean"])**2+(rho["mean"]*den["standard_error"]/den["mean"]**2)**2)}
        allowed = name != "c36" or gate
        rows[name] = {"Tm_interval_K":bounds.get(name) if allowed else None,
                      "fusion":props.get(name) if allowed else None,"ice_density_g_cm3":rho if allowed else None,
                      "ice_liquid_density_ratio":ratio if allowed else None}
    failure = [x for x in results.values() if x["status"]=="failed"]
    payload = {"status":state,"elapsed_hours":(time.monotonic()-started)/3600,"analysis_commit":freeze,
               "protocol_sha256":digest(PROTOCOL),"site_pressure_bar":1,"host":host,
               "uncertainty":p["uncertainty"],"engine":p["engine"],"seed_manifest":p["seed_manifest"],
               "models":p["models"],"planning":expected,"mW_gate_passed":gate,
               "mW_gate_details":{"bracket_K":mw,"fusion_reference_K":274.6,"fusion_reference_kJ_mol":5.27},
               "replica_votes":grids,"results_by_model":rows,"jobs":list(results.values()),"failures":failure,
               "references":p["references"],"scout_report":"reports/c36-ice-coexistence-v1.md"}
    write(REPORT.with_suffix(".json"),payload)
    fmt = lambda x: "—" if x is None else f"{x['mean']:.5g} ± {x['se']:.2g}"
    lines = ["# Ice–liquid benchmark v3","", "**Uncertainty.** "+p["uncertainty"],"",
             f"**Status.** {state}. Analysis commit `{freeze}`. Worker cap {host['workers']} with {host['lineage_reserved']} reserved for lineage.","",
             f"{len(results)} job chains or bulk jobs finished, with {len(failure)} failures. Integrated {sum(x['integrated_ns'] for x in results.values()):.3f} ns in {payload['elapsed_hours']:.2f} hours.","",
             f"Estimated first round {expected['initial_md_jobs']} integrations, up to {expected['first_round_max_md_jobs']} with tie-breaks. Planning estimate {expected['first_round_expected_h']:.1f} hours at 16 workers with 1 ns slabs and no tie-breaks.","",
             f"mW interpretation gate {'passed' if gate else 'pending or unresolved' if state=='running first round' else 'failed or unresolved'}. C36 interpretation is withheld until the gate passes.","",
             "| Model | Tm interval (K) | ΔH (kJ/mol) | ΔS (J/mol K) | ΔV (cm³/mol) | dTm/dP (K/bar) | Ice density at 273.15 K (g/cm³) | Ice/liquid density ratio |",
             "|---|---|---|---|---|---|---|---|"]
    for name,row in rows.items():
        values = row["fusion"] or {}
        columns = [fmt(values.get(k)) for k in ("delta_H_kJ_mol","delta_S_J_mol_K","delta_V_cm3_mol","dTm_dP_K_bar")]
        lines.append("| "+" | ".join([name,str(row["Tm_interval_K"] or "—"),*columns,
                                      fmt(row["ice_density_g_cm3"]),fmt(row["ice_liquid_density_ratio"])])+" |")
    lines += ["","## Coarse and refinement outcomes","",
              "| Model | Temperature (K) | Replica outcomes | State vote |","|---|---:|---|---|"]
    for m,g in grids.items():
        for t,x in g.items():
            lines.append(f"| {m} | {t:g} | "+", ".join(f"{k} {v}" for k,v in sorted(x["replicas"].items()))+f" | {x['verdict']} |")
    lines += ["","## Crystal identification","",
              "| Job | Final bulk Ih | Final slab Ih | Final slab Ic | Slab morphology |","|---|---:|---:|---:|---|"]
    for item in sorted(results.values(),key=lambda x:x["id"]):
        stages = item["stages"]
        bulk = stages.get("solid",{}).get("final_crystal",{})
        slab = stages.get("slab",{}).get("final_crystal",{})
        if bulk or slab:
            fraction = lambda x,key: f"{x[key]:.3f}" if key in x else "—"
            name = slab.get("morphology","—") + (" (non-Ih flag)" if slab.get("non_Ih_flag") else "")
            lines.append(f"| {item['id']} | {fraction(bulk,'Ih_fraction')} | {fraction(slab,'Ih_fraction')} | {fraction(slab,'Ic_fraction')} | {name} |")
    if failure:
        lines += ["","## Failures","",*(f"- {x['id']} {x['failed_stage']} failed. {x['reason']}" for x in failure)]
    lines += ["","The immediate size check used 295 K. The mW bulk fusion runs started at its published reference of 274.6 K.",
              "","[Ice Ih reference equation](https://iapws.org/technical-guidance/release/Ice-2009) · [Melting properties](https://doi.org/10.1021/jp903439a) · [Prior scout](c36-ice-coexistence-v1.md) · [Machine-readable report](ice-coexistence-v3.json)"]
    tmp = REPORT.with_suffix(".md.tmp")
    tmp.write_text("\n".join(lines)+"\n")
    tmp.replace(REPORT.with_suffix(".md"))


def projection(p):
    rates = read("reports/ice-coexistence-v1.json")["smoke_rate_ps_per_s"]
    def chain(m, ps):
        row = rates[m]
        return 500/row["solid"] + 450/row["liquid"] + (100+ps)/row["slab"]
    density = sum(2250/rates[name]["solid"] for name in p["models"])
    def fusion(m):
        row = rates[m]
        return 2*1024/2400*(750/row["solid"]+900/row["liquid"])
    large = 9216/4800
    estimate = (6*chain("mW",1000)+(10+large)*chain("c36",1000)+density+fusion("mW"))/57600
    first_max = (9*chain("mW",1500)+(15+large)*chain("c36",1500)+density+fusion("mW"))/57600
    full_cap = first_max+(12*chain("c36",1500)+fusion("c36"))/57600
    return {"initial_md_jobs":70,"first_round_max_md_jobs":94,"first_round_expected_h":estimate,
            "first_round_max_ideal_h":first_max,"full_max_md_jobs":134,"full_cap_ideal_h":full_cap,
            "calculation":"Smoke rates phase-by-phase, approximate site scaling, divide CPU hours by 16. Pool tails and sequential rounds can add time."}


def main():
    p, profiles, freeze, host = preflight()
    s = read(p["seed_manifest"]["path"])
    OUT.mkdir()
    (OUT/"jobs").mkdir()
    expected = projection(p)
    started = time.monotonic()
    print(json.dumps({"status":"starting first round","freeze":freeze,"host":host,"planning":expected}),flush=True)
    write(OUT/"launch.json",{"analysis_commit":freeze,"host":host,"planning":expected})
    c = p["coexistence"]
    mw = [job("coexistence","mW",t,r) for t in c["temperature_plans"]["mW"]["temperature_K"] for r in (0,1)]
    c36 = [job("coexistence","c36",t,r) for t in c["temperature_plans"]["c36"]["initial_temperature_K"] for r in (0,1)]
    density = [job("density",name,273.15,r,"solid") for r in range(p["density"]["replicas"]) for name in profiles]
    fusion = [job("fusion","mW",274.6,r,phase) for phase in ("solid","liquid") for r in (0,1)]
    size = job("size_check","c36",295,0)
    first = [size,*mw[:2],*c36[:4],*fusion,*density[:5],*mw[2:],*c36[4:],*density[5:]]
    results = {}
    report(p,freeze,host,results,"running first round",expected,started)
    with ProcessPoolExecutor(max_workers=host["workers"],mp_context=get_context("spawn")) as pool:
        def batch(items, state):
            todo = {}
            def submit(item):
                future = pool.submit(execute,p,s,profiles[item["model"]],item)
                todo[future] = item
            for item in items:
                submit(item)
            while todo:
                future = next(as_completed(todo))
                source = todo.pop(future)
                try:
                    x = future.result()
                except Exception as exc:
                    x = {**source,"status":"failed","failed_stage":"worker","reason":str(exc),
                         "outcome":None,"integrated_ns":0,"stages":{}}
                results[x["id"]] = x
                print(x["id"],x["status"],x.get("outcome") or "",flush=True)
                if x["purpose"]=="coexistence" and x["replica"]<2:
                    other = results.get(job("coexistence",x["model"],x["temperature_K"],1-x["replica"])["id"])
                    if other and x["status"]==other["status"]=="complete" and x["outcome"]!=other["outcome"]:
                        submit(job("coexistence",x["model"],x["temperature_K"],2))
                report(p,freeze,host,results,state,expected,started)
        batch(first,"running first round")
        report(p,freeze,host,results,"first round complete",expected,started)
        for suffix in (".json",".md"):
            (OUT/f"first-round{suffix}").write_bytes(REPORT.with_suffix(suffix).read_bytes())
        print("FIRST ROUND COMPLETE",flush=True)
        grid = votes(results,"c36")
        bounds = bracket(grid)
        if bounds:
            refined = [t for t in s["coexistence_temperature_index_K"]["c36"] if bounds[0]<t<bounds[1] and t not in grid]
            batch([job("coexistence","c36",t,r) for t in refined for r in (0,1)],"running refinement")
            bounds = bracket(votes(results,"c36"))
            if bounds:
                midpoint = sum(bounds)/2
                batch([job("fusion","c36",midpoint,r,phase) for phase in ("solid","liquid") for r in (0,1)],"running c36 fusion")
    report(p,freeze,host,results,"production complete",expected,started)
    print("PRODUCTION COMPLETE",flush=True)


if __name__ == "__main__":
    main()
