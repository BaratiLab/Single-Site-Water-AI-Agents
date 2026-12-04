"""Post-hoc small-amplitude response of each shell-angle arm on fit replicas 0 and 1.

Diagnostic only: run after the frozen screen returned no nominee.  The holdout
replica is not touched.
"""
import json

import numpy as np

from waterpot.coordination_response import ROOT, save
from waterpot.optimization import content_hash
from waterpot.shell_angle_screen import ARMS, NAME, WORK, evaluate, load_anchor

STEP = {"shell_linear": .01, "shell_saturating": .01, "shell_angle": .1}
KEYS = {"pressure_bar": "pressure", "slope_bar_K": "slope", "kappa_bar_inverse": "kappa", "alpha_K_inverse": "alpha"}


def response(features, k, a, replica, anchor, frames=None):
    plus, minus = (evaluate(features, k, s*a, replica, anchor, frames) for s in (1, -1))
    return {e: {name: (plus[e][key] - minus[e][key])/(2*a) for key, name in KEYS.items()} for e in plus}


def main():
    data = np.load(WORK/"features.npz")
    features = {k: data[k] for k in ("p", "b", "db")}
    anchor, _ = load_anchor()
    rng = np.random.default_rng(8843)
    blocks = [((rng.integers(80, size=(3, 3, 20, 1)) + np.arange(4)) % 80).reshape(3, 3, 80) for _ in range(1000)]
    report = {"interpretation": "post-hoc diagnostic on fit replicas; per unit amplitude, symmetric difference",
              "steps": STEP, "arms": {}}
    for k, arm in enumerate(ARMS):
        report["arms"][arm] = {}
        for replica in (0, 1):
            central = response(features, k, STEP[arm], replica, anchor)
            draws = [response(features, k, STEP[arm], replica, anchor, f) for f in blocks]
            entry = {}
            for e in central:
                for name in KEYS.values():
                    lo, hi = np.quantile([d[e][name] for d in draws], [.025, .975])
                    entry[f"{e}.{name}"] = [central[e][name], lo, hi]
                # Ambient-pressure shift that accompanies +1 bar/K of slope.
                entry[f"{e}.pressure_per_slope_bar_per_bar_K"] = central[e]["pressure"]/central[e]["slope"]
            report["arms"][arm][f"replica_{replica}"] = entry
    report["report_sha256"] = content_hash(report)
    save(ROOT/f"reports/{NAME}-response-diagnostic.json", report)
    for arm, reps in report["arms"].items():
        for rep, entry in reps.items():
            for e in ("free_energy", "virial"):
                p, s = entry[f"{e}.pressure"], entry[f"{e}.slope"]
                print(f"{arm:16s} {rep} {e:11s} dP/da {p[0]:9.1f} [{p[1]:9.1f},{p[2]:9.1f}]  dS/da {s[0]:8.2f} [{s[1]:8.2f},{s[2]:8.2f}]  P per +1 bar/K {entry[e+'.pressure_per_slope_bar_per_bar_K']:8.1f}")


if __name__ == "__main__":
    main()
