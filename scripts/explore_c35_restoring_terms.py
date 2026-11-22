"""Post-hoc exploration of pressure-restoring terms on fit replicas 0 and 1.

Run after the shell-angle screen returned no nominee and before the
c35-tail-restoring-v1 protocol was frozen.  The holdout replica is not read.
Responses are free-energy linear responses per unit amplitude.
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from waterpot.bounded_symbolic import _read_parent, load_bounded_protocol  # noqa: E402
from waterpot.coordination_response import (DENSITIES, ROOT, RT, TEMPS, checkpoint_records,  # noqa: E402
                                            estimate, save)
from waterpot.optimization import content_hash  # noqa: E402
from waterpot.shell_angle_screen import (_lammps_frame, angular_parameters, angular_weight,  # noqa: E402
                                         load_anchor, shell_window)
from waterpot.tier0 import _load_lammps  # noqa: E402

OUT = ROOT / "reports/c35-tail-restoring-exploration-v1.json"
parent, model, profile, _ = _read_parent(ROOT, load_bounded_protocol())
KNOTS = json.loads((ROOT/"frozen-c34.json").read_text())["pair_knots_A"]
MODES = json.loads((ROOT/"protocols/c35-radial-modes-v1.json").read_text())["modes"]
RD, N0 = float(model["embedding"]["rd"]), float(model["embedding"]["n0"])
NAMES = ["shell_linear", "radial_core", "radial_first_shell", "radial_shell_balance", "radial_tail",
         "embed_linear", "embed_quadratic", "angular_l0", "pair_second_shell"]
KEYS = ("pressure_bar", "slope_bar_K", "kappa_bar_inverse")


def lobe(r, left, peak, right, sign):
    a, b, c = KNOTS[left], KNOTS[peak], KNOTS[right]
    t = np.where(r <= b, np.clip((r-a)/(b-a), 0, 1), np.clip((c-r)/(c-b), 0, 1))
    return sign*(3*t*t - 2*t**3)*((r > a) & (r < c))


def frame(x, box, q, rc):
    edges = cKDTree(x % box, boxsize=box).query_pairs(6.0, output_type="ndarray")
    d = x[edges[:, 1]] - x[edges[:, 0]]
    d -= box*np.rint(d/box)
    r = np.linalg.norm(d, axis=1)
    i, rr = np.concatenate([edges[:, 0], edges[:, 1]]), np.concatenate([r, r])
    u = np.concatenate([d, -d])/rr[:, None]
    n = np.bincount(i, np.where(rr < RD, (1 - rr**2/RD**2)**3, 0), 512)
    w = np.where(rr < rc, angular_weight(np.minimum(rr, rc), q, rc), 0)
    nn, w2 = np.bincount(i, w, 512), np.bincount(i, w*w, 512)
    p = np.stack([np.bincount(i, w*u[:, a], 512) for a in range(3)], 1)
    Q = np.stack([np.bincount(i, w*u[:, a]*u[:, b], 512) for a in range(3) for b in range(3)], 1)
    A = .5*((Q*Q).sum(1) + 2*(p*p).sum(1)/3 + nn*nn/9 - 16*w2/9)
    radial = [sum(lobe(r, L["left_knot"], L["peak_knot"], L["right_knot"], L["sign"]) for L in MODES[m]["lobes"]).sum()
              for m in ("radial_core", "radial_first_shell", "radial_shell_balance", "radial_tail")]
    second = (np.clip(1 - ((r - 4.9)/0.6)**2, 0, None)**3).sum()  # pair bump 4.3-5.5 A
    return [2*shell_window(r).sum(), *radial, n.sum(), ((n - N0)**2).sum(), A.sum(), second]


def job(records):
    q, rc, _ = angular_parameters(ROOT/profile["model"]["parameter_file"])
    module = _load_lammps(ROOT)
    rows = []
    for t, rho, rep, path, _ in records:
        step, x, box, _ = _lammps_frame(module, path, profile["model"], [])
        rows.append((t, rho, rep, step, frame(x, box, q, rc)))
    return rows


def response(u, anchor, frames=None):
    """Linear (P, slope, kappa) response per unit amplitude from a symmetric small amplitude."""
    if frames is not None:
        u = np.take_along_axis(u, frames, -1)
    a = 0.02*RT[1]/u.std()
    plus, minus = estimate(a*u, anchor), estimate(-a*u, anchor)
    return np.array([(plus[k] - minus[k])/(2*a) for k in KEYS])


def main():
    groups = {}
    for record in checkpoint_records(parent["id"]):
        if record[2] != 2:
            groups.setdefault(tuple(record[:3]), []).append(record)
    B = np.full((3, 3, 2, 80, len(NAMES)), np.nan)
    with ProcessPoolExecutor(18) as pool:
        for rows in pool.map(job, groups.values()):
            for t, rho, rep, step, values in rows:
                B[list(TEMPS).index(t), list(DENSITIES).index(rho), rep, step//25000 - 1] = values
    if not np.isfinite(B).all():
        raise RuntimeError("incomplete fit-replica archive")
    anchor, _ = load_anchor()
    rng = np.random.default_rng(8843)
    blocks = [((rng.integers(80, size=(3, 3, 20, 1)) + np.arange(4)) % 80).reshape(3, 3, 80) for _ in range(400)]
    V = {name: {rep: np.array([response(B[:, :, rep, :, k], anchor, f) for f in [None, *blocks]])
                for rep in (0, 1)} for k, name in enumerate(NAMES)}
    terms = {}
    for name in NAMES:
        terms[name] = {}
        for rep in (0, 1):
            central, draws = V[name][rep][0], V[name][rep][1:]
            tail = V["radial_tail"][rep]
            entry = {"response_pressure_slope_kappa": central.tolist(),
                     "slope_95_percentile": np.quantile(draws[:, 1], [.025, .975]).tolist()}
            if name != "radial_tail":
                net = tail - (tail[:, :1]/V[name][rep][:, :1])*V[name][rep]  # pressure-neutral with radial_tail
                entry["pressure_neutral_with_radial_tail_slope_per_tail"] = [
                    float(net[0, 1]), *np.quantile(net[1:, 1], [.025, .975]).tolist()]
            terms[name][f"replica_{rep}"] = entry
    result = {"interpretation": "post-hoc free-energy linear response on fit replicas 0 and 1, per unit amplitude",
              "keys": list(KEYS), "terms": terms}
    result["report_sha256"] = content_hash(result)
    save(OUT, result)
    for name in NAMES:
        print(name, json.dumps({r: [round(v, 3) for v in e.get("pressure_neutral_with_radial_tail_slope_per_tail", [])]
                                for r, e in terms[name].items()}))


if __name__ == "__main__":
    main()
