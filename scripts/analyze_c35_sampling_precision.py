"""Reconstruct parent EOS sampling precision from immutable thermodynamic histories."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from waterpot.optimization import content_hash
from waterpot.stats import correlated_estimate
from waterpot.store import Store
from waterpot.tier_b_analysis import _thermo_rows

PARENT = "24426b7adf8aac74c1873f014146c0021ebccebba2bbd40beb4b02f19124c8ac"
LENGTHS = (20, 50, 100, 200, 400, 500, 1000, 2000)
RHO = 0.99705
Z = 1.96
POWER_FACTOR = (Z + NormalDist().inv_cdf(.8)) / Z


class Archive(Store):
    def connect(self):
        db = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        return db


def load_parent():
    store = Archive.for_namespace(ROOT / ".waterpot", "track1-confirmation")
    with store.connect() as db:
        runs = db.execute("""
            SELECT id FROM runs WHERE status='complete'
            AND json_extract(record_json,'$.candidate_id')=?
            AND json_extract(record_json,'$.campaign_id')='c35-track1-confirmation-v1'
            AND json_extract(record_json,'$.production_ps')=2000
        """, (PARENT,)).fetchall()
    series, seeds, manifest = {}, {}, []
    for row in runs:
        job = store.get_run(row["id"])
        records, digests = _thermo_rows(store, row["id"], job)
        key = job["temperature_K"], job["density_g_cm3"], job["replica"]
        if key in series or len(records) != 20000 or job["thermo_interval_steps"]*job["timestep_fs"] != 100:
            raise ValueError(f"invalid or duplicate parent series {key}")
        values = np.array([[r["pressure_bar"], r["temperature_K"]] for r in records])
        series[key] = values.reshape(2000, 10, 2).mean(axis=1)
        seeds[key] = job["seed"]
        manifest.append([*key, row["id"], sorted(digests)])
    states = [(t,r) for t in (288.15,298.15,308.15) for r in (.98,RHO,1.015)]
    if set(series) != {(*s,i) for s in states for i in range(3)}:
        raise ValueError("incomplete EOS matrix")
    data = np.array([[series[*s,i] for i in range(3)] for s in states])
    return states, data, seeds, content_hash(sorted(manifest))


def design(states, temperatures=None):
    t, r = np.transpose(states)
    if temperatures is not None:
        t = temperatures
    return np.linalg.pinv(np.stack([np.ones(len(t)), r-RHO, t-298.15],axis=1))


def expansion(p, transform):
    _, density, thermal = transform @ p
    alpha = thermal / (RHO*density)
    gradient = (transform[2] - thermal/density*transform[1]) / (RHO*density)
    return float(alpha), gradient


def evaluate_windows(states, data):
    # Data dimensions: state, independent replica, production ps, observable.
    transform = design(states)
    results = {}
    for duration in LENGTHS:
        points = {1:[], 3:[]}
        widths = {1:[], 3:[]}
        measured_temp_points = []
        ambient_pressures, compressibilities = [], []
        for start in range(0, 2000, duration):
            chunk = data[:,:,start:start+duration]
            means = chunk.mean(axis=2)
            errors = np.array([[correlated_estimate(rep[:,0]).standard_error for rep in state]
                               for state in chunk])
            for i in range(3):
                p = means[:,i,0]
                value, gradient = expansion(p, transform)
                points[1].append(value)
                widths[1].append(Z*np.linalg.norm(gradient*errors[:,i]))
                kinetic_fit = design(states, means[:,i,1])
                measured_temp_points.append(expansion(p, kinetic_fit)[0])
                ambient_pressures.append(p[states.index((298.15,RHO))])
                compressibilities.append(1/(RHO*(kinetic_fit @ p)[1]))
            p = means[:,:,0]
            value, gradient = expansion(p.mean(axis=1),transform)
            # Match the locked rule: larger of within-chain and between-replica SE.
            pressure_se = np.maximum(np.linalg.norm(errors,axis=1)/3, p.std(axis=1,ddof=1)/np.sqrt(3))
            contributions = (gradient*pressure_se)**2
            points[3].append(value)
            widths[3].append(Z*np.sqrt(contributions.sum()))
        record = {}
        for n in (1,3):
            record[str(n)] = {
                "window_count":len(points[n]), "median_half_width":float(np.median(widths[n])),
                "median_alpha":float(np.median(points[n])),
                "fraction_negative":float(np.mean(np.array(points[n])<0)),
                "point_p025_p975":np.quantile(points[n],[.025,.975]).tolist(),
            }
        record["single_replica_measured_temperature_fit"] = {
            "fraction_negative":float(np.mean(np.array(measured_temp_points)<0)),
            "point_p025_p975":np.quantile(measured_temp_points,[.025,.975]).tolist(),
            "fraction_outside_pressure_interval":float(np.mean(np.abs(np.array(ambient_pressures)-1)>50)),
            "fraction_outside_compressibility_interval":float(np.mean(np.abs(np.array(compressibilities)/.000045246326-1)>.1)),
        }
        results[str(duration)] = record
    return results, [
        {"temperature_K": t,"density_g_cm3": r,"fraction": float(v/contributions.sum())}
        for (t,r),v in zip(states,contributions,strict=True)
    ]


def projections(width, effect_sizes, precision):
    # Reference width is for ONE model, three replicas, two ns each in every state.
    estimates = []
    for label, gain in effect_sizes.items():
        acceptable_width = gain / POWER_FACTOR
        residual = acceptable_width**2-width**2
        estimates.append({
            "effect":label,"delta_K_inverse":gain,
            "both_models_ns_each_95_width_equals_gain":4*(width/gain)**2,
            "both_models_ns_each_80_percent_power":4*(width/acceptable_width)**2,
            "candidate_ns_with_locked_parent_80_percent_power":2*width**2/residual if residual>0 else None,
        })
    return {
        "single_model_ns_for_production_precision":2*(width/precision)**2,
        "fixed_parent_80_percent_minimum_detectable_gain":width*POWER_FACTOR,
        "both_models_minimum_detectable_gain_80_percent":{
            str(t):POWER_FACTOR*np.sqrt(2)*width*np.sqrt(2/t) for t in (2,4,6)},
        "gain_scenarios":estimates,
    }


def paired_pilot(states, parent_data, seeds):
    """Compare matched-seed window differences with independent-arm noise."""
    store = Archive.for_namespace(ROOT / ".waterpot", "symbolic-response-v1")
    transform = design(states)
    result = {}
    for amplitude in (-1, 1):
        with store.connect() as db:
            ids = db.execute("""
                SELECT id FROM runs WHERE status='complete' AND json_extract(record_json,'$.amplitude')=?
                AND json_extract(record_json,'$.campaign_id')='c35-symbolic-response-v1'
                AND json_extract(record_json,'$.production_ps')=200
            """, (amplitude,)).fetchall()
        candidate = np.full((5,3,200), np.nan)
        manifest = []
        for row in ids:
            job = store.get_run(row["id"])
            state = job["temperature_K"], job["density_g_cm3"]
            replica = job["replica"]
            if seeds[*state,replica] != job["seed"]:
                raise ValueError("mismatched pilot seed")
            rows, hashes = _thermo_rows(store, row["id"], job)
            candidate[states.index(state),replica] = np.array([r["pressure_bar"] for r in rows]).reshape(200,10).mean(axis=1)
            manifest.append([row["id"],sorted(hashes)])
        if len(ids) != 15 or not np.isfinite(candidate).all():
            raise ValueError("incomplete candidate pilot")
        diagnostics = {}
        for duration in (20,50):
            fits = []
            for traces in (parent_data[:,:,:200,0], candidate):
                means = traces.reshape(5,3,-1,duration).mean(axis=-1).reshape(5,-1)
                slopes = transform @ means
                fits.append(slopes[2]/(RHO*slopes[1]))
            old, new = fits
            diagnostics[str(duration)] = {
                "matched_window_pairs":len(new),
                "pearson_r":float(np.corrcoef(old,new)[0,1]),
                "paired_to_independent_sd_ratio":float(np.std(new-old)/np.hypot(np.std(old),np.std(new))),
            }
        result[str(amplitude)] = {"windows_ps":diagnostics,"archive_sha256":content_hash(sorted(manifest))}
    return result


def read_report(name, digest_field):
    report = json.loads((ROOT/"reports"/name).read_text())
    if report[digest_field] != content_hash({k:v for k,v in report.items() if k!=digest_field}):
        raise ValueError(f"invalid reference report {name}")
    return report


def analyze():
    track = read_report("c35-track1-terminal-comparison-v1.json","report_sha256")
    response = read_report("c35-symbolic-response-checkpoint-v1.json","checkpoint_sha256")
    audit = read_report("c35-symbolic-response-protocol-deviation-v1.json","audit_sha256")
    precision = json.loads((ROOT/"protocols/c35-track1-confirmation-v1.json").read_text())["precision"]
    precision = precision["aggregate_expansion_half_width_K_inverse"]
    minimum = json.loads((ROOT/"protocols/c35-symbolic-response-v1.json").read_text())["precision"]["minimum_expansion_response_K_inverse"]
    expansion_data = track["mandatory_properties"]["expansion_K_inverse"]
    full_parent = expansion_data["786c9e00"]
    cross_parent = response["assessment"]["parent"]["properties"]["expansion"]
    lower = expansion_data["target"] - expansion_data["tolerance"]
    states, data, seeds, manifest = load_parent()
    cross = [i for i,(t,r) in enumerate(states) if r==RHO or t==298.15]
    results = {}
    for label, indices, ref in [
        ("five", cross, cross_parent),
        ("nine", list(range(9)), full_parent),
    ]:
        windows, fractions = evaluate_windows([states[i] for i in indices], data[indices])
        terminal = windows["2000"]["3"]
        if not np.allclose([terminal["median_alpha"],terminal["median_half_width"]],
                           [ref["mean"],ref["half_width"]],rtol=1e-7,atol=1e-13):
            raise ValueError(f"{label}-state endpoint does not reproduce the locked analysis")
        gains = {"minimum_effect":minimum,"parent_to_passing_edge":lower-ref["mean"],
                 "parent_to_target":expansion_data["target"]-ref["mean"]}
        outer = sum(s["fraction"] for s in fractions if s["temperature_K"] != 298.15)
        results[label] = {"windows_ps": windows, "terminal_variance_share":fractions,
                          "outer_temperatures_variance_fraction":outer,
                          "projected_single_model_half_width_outer_4ns_middle_2ns":
                              ref["half_width"] * np.sqrt(1-outer/2),
                          "projection_per_state_per_replica":projections(ref["half_width"],gains,precision)}
    archive_models = {k: {"width_2ns":v["half_width"],
                           "projected_ns_for_precision":2*(v["half_width"]/precision)**2}
                      for k,v in expansion_data.items() if isinstance(v,dict) and "half_width" in v}
    result = {"kind":"c35-retrospective-sampling-precision","parent_id":PARENT,"archive_sha256":manifest,
              "series":27,"raw_thermo_rows":540000,"production_ns":54,"precision_target":precision,
              "minimum_gain":minimum,"designs":results,"nine_state_archived_model_sensitivity":archive_models,
              "short_window_matched_seed_pilot":paired_pilot([states[i] for i in cross],data[cross],seeds),
              "prior_five_state_difference_width":{
                  k:v["difference_from_locked_parent"]["expansion"]["half_width"]
                  for k,v in audit["corrected_2ns_evidence"].items()},
              "assumptions":["Balanced independent models with parent-like stationary variance for power planning",
                             "Three independent replicas per state and model; production durations exclude equilibration",
                             "Two-sided 5% significance and 80% power to exclude zero for a positive effect",
                             "Sampling beyond 2 ns is a projection; property accuracy and the minimum point-effect gate are separate"]}
    result["report_sha256"] = content_hash(result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write the reproducible diagnostic to this JSON file")
    args = parser.parse_args()
    result = analyze()
    payload = json.dumps(result,indent=2,sort_keys=True,allow_nan=False)
    if args.output:
        args.output.write_text(payload+"\n")
    else:
        print(payload)
