"""Screen bounded site energies using locked NVT free-energy differences."""
from __future__ import annotations

import itertools
import json
import sqlite3
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree
from scipy.special import logsumexp

from .bounded_symbolic import _read_parent, load_bounded_protocol
from .optimization import canonical_candidate, content_hash
from .store import sha256_file
from .symbolic_basis_screen import _op
from .tier0 import _load_lammps

ROOT = Path(__file__).resolve().parents[1]
NAME = "c35-coordination-response-v1"
TEMPS = np.array([288.15, 298.15, 308.15])
DENSITIES = np.array([.98, .99705, 1.015])
RT = .00831446261815324 * TEMPS
VOLUMES = 512 * 18.01528 / .602214076 / DENSITIES
BAR = 1e28 / 6.02214076e23  # (kJ/mol)/angstrom^3 to bar
PARAMETER = "site_coordination_amplitude"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n")
    tmp.replace(path)


def local_values(coordinates, box, rd, centers, widths):
    """Same smooth coordination as the parent, with each edge counted at both ends."""
    edges = cKDTree(coordinates % box, boxsize=box).query_pairs(rd, output_type="ndarray")
    delta = coordinates[edges[:, 0]] - coordinates[edges[:, 1]]
    delta -= box * np.rint(delta / box)
    weights = (1 - (delta * delta).sum(axis=1) / rd**2)**3
    n = np.bincount(edges.ravel(), weights=np.repeat(weights, 2), minlength=len(coordinates))
    if not np.isfinite(n).all() or n.max() > 16:
        raise ValueError("configuration outside coordination domain")
    return np.array([(np.exp(-.5*((n-c)/w)**2) - np.exp(-.5*(c/w)**2)).sum()
                     for w in widths for c in centers])


def checkpoint_records(parent_id):
    store = ROOT / ".waterpot/namespaces/track1-confirmation"
    with sqlite3.connect(f"file:{store}/index.sqlite3?mode=ro", uri=True) as db:
        return db.execute("""
            SELECT json_extract(r.record_json,'$.temperature_K'),json_extract(r.record_json,'$.density_g_cm3'),
                   json_extract(r.record_json,'$.replica'),a.path,a.sha256
            FROM runs r JOIN run_artifacts ra ON r.id=ra.run_id JOIN artifacts a ON ra.sha256=a.sha256
            WHERE ra.role='checkpoint' AND r.status='complete'
            AND json_extract(r.record_json,'$.candidate_id')=?
            AND json_extract(r.record_json,'$.campaign_id')='c35-track1-confirmation-v1'
            ORDER BY 1,2,3,5""", (parent_id,)).fetchall()


def archive_features(protocol, profile, rd):
    records = checkpoint_records(protocol["parent_id"])
    features = np.full((3,3,3,80,len(protocol["widths"])*len(protocol["centers"])), np.nan)
    manifest = []
    module = _load_lammps(ROOT)
    for t,rho,rep,path,digest in records:
        if sha256_file(Path(path)) != digest:
            raise ValueError(f"archive checksum mismatch for {path}")
        lmp = module.lammps(cmdargs=["-screen","none","-log","none"])
        try:
            for cmd in ["units real", "atom_style atomic", f"plugin load {ROOT / profile['model']['plugin']}",
                        f"read_restart {path}"]:
                lmp.command(cmd)
            step = int(lmp.extract_global("ntimestep"))
            lo, hi, xy, yz, xz, *_ = lmp.extract_box()
            box = np.subtract(hi, lo)
            if (lmp.get_natoms() != 512 or any((xy,yz,xz))
                    or not np.isclose(box.prod(), VOLUMES[list(DENSITIES).index(rho)], rtol=1e-6)
                    or step % 25000 or not 25000 <= step <= 2000000):
                raise ValueError("unexpected archive configuration")
            x = np.ctypeslib.as_array(lmp.gather_atoms("x",1,3), shape=(1536,)).reshape(512,3)
            ix = (list(TEMPS).index(t), list(DENSITIES).index(rho), rep, step//25000-1)
            if np.isfinite(features[ix]).any():
                raise ValueError("duplicate restart step")
            features[ix] = local_values(x, box, rd, protocol["centers"], protocol["widths"])
            manifest.append([t,rho,rep,step,digest])
        finally:
            lmp.close()
    if not np.isfinite(features).all():
        raise RuntimeError("incomplete parent archive")
    return features, content_hash(sorted(manifest))


def shapes(protocol):
    for w in protocol["widths"]:
        centers = protocol["centers"]
        for count in (1, 2):
            for cs in itertools.combinations(centers, count):
                yield {"width": w, "centers": list(cs)}


def energy(features, protocol, shape):
    base = protocol["widths"].index(shape["width"]) * len(protocol["centers"])
    cols = [base + protocol["centers"].index(c) for c in shape["centers"]]
    delta = features[...,cols[0]]
    return delta if len(cols)==1 else delta - features[...,cols[1]]


def proposal(parent, spec):
    w = spec["width"]
    def gaussian(c):
        normalized = _op("div", _op("sub", "coordination", c), w)
        return _op("sub", _op("exp", _op("mul", -.5, _op("pow", normalized, 2))),
                   float(np.exp(-.5*(c/w)**2)))
    terms = [gaussian(c) for c in spec["centers"]]
    shape = terms[0] if len(terms)==1 else _op("sub", *terms)
    return canonical_candidate({
        "parent_id": parent["id"], "coefficients": {**parent["coefficients"], PARAMETER: spec["amplitude"]},
        "bounds": {**parent["bounds"], PARAMETER: [-1.,1.]},
        "hypothesis": "bounded local coordination energy changes the temperature dependence of pressure",
        "symbolic_form": _op("add","baseline",_op("mul",PARAMETER,shape))}, phase="symbolic")


def estimate(delta_u, parent):
    """Quadratic interpolation in box volume; all energies refer to the entire box."""
    u = delta_u.reshape(3,3,-1)
    log_w = -u / RT[:,None,None]
    norm = logsumexp(log_w,axis=-1)
    free = -(norm - np.log(u.shape[-1])) * RT[:,None]
    weights = np.exp(log_w - norm[...,None])
    overlap = 1 / (u.shape[-1] * np.sum(weights**2, axis=-1))
    v = VOLUMES - VOLUMES[1]
    poly = np.linalg.solve(np.array([np.ones(3),v,v*v]).T,free.T)
    dp = -BAR * poly[1]
    bulk = 1/parent["kappa"] + 2*BAR*VOLUMES[1]*poly[2,1]
    kappa = 1/bulk
    slope = parent["slope"] + (dp[2]-dp[0])/(TEMPS[2]-TEMPS[0])
    alpha = kappa*slope
    target = parent["target"]
    return {"pressure_bar": float(parent["pressure"]+dp[1]), "kappa_bar_inverse": float(kappa),
            "slope_bar_K": float(slope), "alpha_K_inverse": float(alpha),
            "expansion_improvement": float(abs(parent["alpha"]-target)-abs(alpha-target)),
            "minimum_ess_fraction": float(overlap.min())}


def in_support(p, protocol):
    return (p["minimum_ess_fraction"] >= protocol["minimum_state_weight_ess_fraction"]
            and abs(p["pressure_bar"]-1) <= 50 and abs(p["kappa_bar_inverse"]/.000045246326-1) <= .1)


def screen():
    protocol = json.loads((ROOT / f"protocols/{NAME}.json").read_text())
    parent, model, profile, _ = _read_parent(ROOT,load_bounded_protocol())
    if protocol["parent_id"] != parent["id"]:
        raise ValueError("wrong parent")
    track = json.loads((ROOT/"reports/c35-track1-terminal-comparison-v1.json").read_text())
    if track["report_sha256"] != content_hash({k:v for k,v in track.items() if k!="report_sha256"}):
        raise ValueError("parent report checksum mismatch")
    props = track["mandatory_properties"]
    anchor = {key: props[name]["786c9e00"]["mean"] for key,name in [
        ("pressure","pressure_bar"), ("alpha","expansion_K_inverse"),
        ("slope","pressure_temperature_slope_bar_K"), ("kappa","compressibility_bar_inverse")]}
    anchor["target"] = props["expansion_K_inverse"]["target"]
    features, manifest = archive_features(protocol,profile,float(model["embedding"]["rd"]))
    trials = []
    for shape in shapes(protocol):
        basis = energy(features,protocol,shape)
        for a in protocol["amplitudes_kJ_mol"]:
            training = [estimate(a*basis[:,:,r],anchor) for r in protocol["fit_replicas"]]
            trials.append({"spec": {**shape,"amplitude": a}, "fit": training,
                           "eligible": all(in_support(t,protocol) for t in training),
                           "score": min(t["expansion_improvement"] for t in training)})
    eligible = [t for t in trials if t["eligible"]]
    if not eligible:
        raise RuntimeError("no fit candidate within overlap and protected property intervals")
    leader = max(eligible,key=lambda t:t["score"])
    candidate = proposal(parent, leader["spec"])
    freeze = {"training": trials, "leader":leader, "candidate":candidate, "archive_sha256":manifest,
              "parent_report_sha256": track["report_sha256"], "protocol_sha256":content_hash(protocol)}
    freeze["freeze_sha256"] = content_hash(freeze)
    save(ROOT/f"reports/{NAME}-selection.json",freeze)
    u = leader["spec"]["amplitude"] * energy(features,protocol,leader["spec"])[:,:,protocol["holdout_replica"]]
    validation = estimate(u,anchor)
    rng = np.random.default_rng(8843)
    draws = []
    for _ in range(1000):
        starts = rng.integers(80,size=(3,3,20,1))
        indices = ((starts + np.arange(4))%80).reshape(3,3,80)
        draws.append(estimate(np.take_along_axis(u,indices,axis=-1),anchor)["expansion_improvement"])
    result = {"selection_sha256":freeze["freeze_sha256"], "spec":leader["spec"],
              "candidate_id":content_hash(candidate), "training_candidates":len(trials), "eligible":len(eligible),
              "parent":anchor, "training_replicas":leader["fit"], "validation":validation,
              "validation_improvement_95_percentile":np.quantile(draws,[.025,.975]).tolist(),
              "heldout_overlap_pass":validation["minimum_ess_fraction"]>=protocol["minimum_state_weight_ess_fraction"],
              "archive_frames":int(np.prod(features.shape[:-1])), "archive_sha256":manifest}
    result["report_sha256"] = content_hash(result)
    save(ROOT/f"reports/{NAME}-screen.json",result)
    return result


if __name__ == "__main__":
    print(json.dumps(screen(),indent=2))
