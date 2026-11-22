"""Cross-check the frozen prediction using run-0 energies and virials on replica 2."""
import json

import numpy as np
from scipy.special import softmax

from .bounded_symbolic import _read_parent, load_bounded_protocol
from .coordination_response import (DENSITIES, NAME, ROOT, RT, TEMPS, VOLUMES,
                                    checkpoint_records, local_values, save)
from .coordination_response_tier_a import verified
from .optimization import content_hash
from .store import sha256_file
from .tier0 import _load_lammps
from pathlib import Path


def pressure_response(data, anchor):
    p, dp, du = np.moveaxis(data,-1,0)
    weights = softmax(-du/RT[:,None,None], axis=-1)
    difference = np.sum(weights*(p + dp - p.mean(axis=-1,keepdims=True)), axis=-1)
    # Local derivative at the middle volume, including the slight asymmetry of the grid.
    v = VOLUMES - VOLUMES[1]
    slope_v = np.linalg.solve(np.stack([np.ones(3),v,v*v],axis=1),difference[1])[1]
    kappa = 1 / (1/anchor["kappa"] - VOLUMES[1]*slope_v)
    slope = anchor["slope"] + (difference[2,1]-difference[0,1]) / (TEMPS[2]-TEMPS[0])
    return {"kappa_bar_inverse": float(kappa), "pressure_bar":float(anchor["pressure"]+difference[1,1]),
            "slope_bar_K":float(slope), "alpha_K_inverse":float(slope*kappa),
            "expansion_improvement":float(abs(anchor["alpha"]-anchor["target"])-abs(slope*kappa-anchor["target"]))}


def run():
    reports = ROOT/"reports"
    screen = verified(reports/f"{NAME}-screen.json","report_sha256")
    parent, model, profile, _ = _read_parent(ROOT,load_bounded_protocol())
    spec = screen["spec"]
    nominee = json.loads((ROOT/".waterpot"/"namespaces"/NAME/screen["candidate_id"]/"profile.json").read_text())
    profiles = [profile["model"], nominee["model"]]
    protocol = json.loads((ROOT/f"protocols/{NAME}.json").read_text())
    data = np.full((3,3,80,3),np.nan)
    errors = []
    module = _load_lammps(ROOT)
    for t,rho,rep,path,digest in checkpoint_records(parent["id"]):
        if rep != protocol["holdout_replica"]:
            continue
        if sha256_file(Path(path)) != digest:
            raise ValueError("archive checksum mismatch")
        lmp = module.lammps(cmdargs=["-screen","none","-log","none"])
        try:
            lmp.commands_list(["units real","atom_style atomic",*[f"plugin load {ROOT/m['plugin']}" for m in profiles],
                               f"read_restart {path}","compute pv all pressure NULL virial",
                               "thermo_style custom step pe c_pv"])
            step = int(lmp.extract_global("ntimestep"))
            lo,hi,*_ = lmp.extract_box()
            xyz = np.ctypeslib.as_array(lmp.gather_atoms("x",1,3),shape=(1536,)).reshape(512,3)
            features = local_values(xyz,np.subtract(hi,lo),model["embedding"]["rd"],spec["centers"],[spec["width"]])
            expected = spec["amplitude"]*(features[0] if len(features)==1 else features[0]-features[1])
            samples = []
            for m in profiles:
                lmp.commands_list([f"pair_style {m['pair_style']}",f"pair_coeff * * {ROOT/m['parameter_file']}",
                                   "run 0 post no"])
                samples.append((lmp.extract_compute("pv",0,0)*1.01325,lmp.get_thermo("pe")*4.184))
            dp,du = np.subtract(samples[1],samples[0])
            errors.append(abs(du-expected))
            data[list(TEMPS).index(t),list(DENSITIES).index(rho),step//25000-1] = [samples[0][0],dp,du]
        finally:
            lmp.close()
    if not np.isfinite(data).all() or max(errors)>1e-6:
        raise RuntimeError("archive or symbolic energy verification failed")
    anchor = screen["parent"]
    central = pressure_response(data,anchor)
    rng = np.random.default_rng(8843)
    draws = []
    for _ in range(1000):
        indices = ((rng.integers(80,size=(3,3,20,1)) + np.arange(4))%80).reshape(3,3,80,1)
        draws.append(pressure_response(np.take_along_axis(data,indices,axis=2),anchor)["expansion_improvement"])
    report = {"candidate_id":screen["candidate_id"], "screen_sha256":screen["report_sha256"],
              "frames":len(errors), "maximum_energy_error_kJ_mol_box":max(errors),
              "run0_reweighted_virial":central, "improvement_95_percentile":np.quantile(draws,[.025,.975]).tolist(),
              "interpretation":"Second estimator on the same held-out frames. This is a diagnostic after the candidate freeze."}
    save(reports/f"{NAME}-virial.json",{**report,"report_sha256":content_hash(report)})
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    run()
