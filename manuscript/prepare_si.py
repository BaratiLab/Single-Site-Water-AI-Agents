"""Generate the SI tables for EOS, pressure, finite size, model parameters,
reweighting, and implementation checks. Uncertainties are one SE."""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE/"evidence"
OUT = HERE/"generated"/"si"
MODELS = {"mW": "mW", "ML-mW": "ML-mW", "mlbop": "ML-BOP", "886c4b43": "LLM-mW"}


def read(name):
    return json.loads((EVIDENCE/"reports"/name).read_text())


def table(headers, rows, layout=None):
    layout = layout or ("l" + "r"*(len(headers) - 1))
    lines = [rf"\begin{{tabular}}{{{layout}}}", r"\toprule", " & ".join(headers) + r" \\", r"\midrule"]
    lines += [" & ".join(row) + r" \\" for row in rows]
    return "\n".join([*lines, r"\bottomrule", r"\end{tabular}", ""])


def pm(mean, se, scale=1, digits=1, signed=False):
    return rf"\({mean*scale:{'+' if signed else ''}.{digits}f}\pm{se*scale:.{digits}f}\)"


def eos(ambient):
    arms, summaries = ambient["arms"], ambient["eos_summaries"]
    rows = [
        ("Direct pressure (bar)", "1", lambda k: pm(**se(arms[k]["central_pressure_direct"]))),
        ("$P_0$, linear (bar)", "1", lambda k: pm(**se(arms[k]["pressure"]))),
        ("$P_0$, quadratic (bar)", "", lambda k: f"{summaries[k]['quadratic']['pressure']:.1f}"),
        (r"$\kappa_T$, linear ($10^{-6}$ bar$^{-1}$)", "45.25", lambda k: pm(**se(arms[k]["compressibility"], 1e6, 2))),
        (r"$\kappa_T$, quadratic ($10^{-6}$ bar$^{-1}$)", "", lambda k: f"{summaries[k]['quadratic']['compressibility']*1e6:.2f}"),
        (r"$\alpha_P$, linear ($10^{-6}$ K$^{-1}$)", "257.3", lambda k: pm(**se(arms[k]["expansion"], 1e6, 0))),
        (r"$\alpha_P$, quadratic ($10^{-6}$ K$^{-1}$)", "", lambda k: f"{summaries[k]['quadratic']['expansion']*1e6:.0f}"),
        (r"$(\partial P/\partial T)_\rho$, linear (bar K$^{-1}$)", "5.69",
         lambda k: pm(**se(arms[k]["pressure_temperature_slope"], 1, 2))),
    ]
    return table(["", "Water", *MODELS.values()], [[title, ref, *(get(k) for k in MODELS)] for title, ref, get in rows])


def se(value, scale=1, digits=1):
    return {"mean": value["mean"], "se": value["standard_error"], "scale": scale, "digits": digits}


def pressures(ambient):
    states = {k: ambient["eos_summaries"][k]["states"] for k in MODELS}
    rows = []
    for i, state in enumerate(states["886c4b43"]):
        cells = []
        for k in MODELS:
            s = states[k][i]
            assert (s["temperature_K"], s["density_g_cm3"]) == (state["temperature_K"], state["density_g_cm3"])
            cells.append(pm(s["pressure_bar"], s["standard_error"]))
        rows.append([f"{state['temperature_K']:.2f}", f"{state['density_g_cm3']:.5f}", *cells])
    return table(["$T$ (K)", r"$\rho$ (g\,cm$^{-3}$)", *MODELS.values()], rows, "ll" + "r"*len(MODELS))


def finite_size(benchmark, addendum):
    sources = {"mW": benchmark["models"]["mW"]["finite_size"]["alpha_npt"], "LLM-mW": addendum["alpha_npt"]}
    rows = []
    for label, d in sources.items():
        rows.append([label, pm(d["alpha_512"], d["alpha_512_se"], 1e6, 0), pm(d["alpha_4096"], d["alpha_4096_se"], 1e6, 0),
                     pm(d["difference"], d["difference_se"], 1e6, 0, True), f"{d['difference']/d['difference_se']:+.1f}"])
    return table(["Model", "512 beads", "4096 beads", "Difference", "Difference/SE"], rows)


# Checkpoint 1 has no embedding or undercoordination terms, so those getters return None for it.
def coordination(get):
    return lambda d: get(d) if d["embedding"]["K2"] else None


PARAMETERS = [
    (r"$K_1$", "embedding", "kJ\\,mol$^{-1}$", coordination(lambda d: d["embedding"]["K1"])),
    (r"$K_2$", "embedding", "kJ\\,mol$^{-1}$", coordination(lambda d: d["embedding"]["K2"])),
    (r"$h_4$", "embedding", "kJ\\,mol$^{-1}$", coordination(lambda d: d["embedding"]["h4"])),
    (r"$n_0$", "embedding", "--", coordination(lambda d: d["embedding"]["n0"])),
    (r"$r_d$", "coordination cutoff", "\\AA", coordination(lambda d: d["embedding"]["rd"])),
    (r"$A_4$", "undercoordination", "kJ\\,mol$^{-1}$", coordination(lambda d: d["undercoordination"]["A4"])),
    (r"$n_*$", "undercoordination", "--", coordination(lambda d: d["undercoordination"]["nstar"])),
    (r"$r_\phi$", "pair cutoff", "\\AA", lambda d: d["pair_knots_A"][-1]),
    (r"$\ell_0$", "angular", "kJ\\,mol$^{-1}$", lambda d: d.get("angular_polynomial", {}).get("l0", d["lambda_kJ_mol"])),
    (r"$r_c$", "angular cutoff", "\\AA", lambda d: d["angular_cutoff_A"]),
    (r"$s$", "angular scale", "--", lambda d: d.get("c35_materialization", {}).get("angular_scale", 1.0)),
]
RADIAL = [("core", "core", "radial_core"), ("1", "first shell", "radial_first_shell"),
          ("sb", "shell balance", "radial_shell_balance"), ("tail", "tail", "radial_tail")]


def coefficients():
    models = {name: json.loads((EVIDENCE/"models"/f"{name}.json").read_text()) for name in ("mW-polynomial", "c34", "c35", "c36")}
    values = [(symbol, term, unit, [get(d) for d in models.values()]) for symbol, term, unit, get in PARAMETERS]
    for symbol, label, key in RADIAL:
        values.append((rf"$a_\mathrm{{{symbol}}}$", f"radial {label}", "kJ\\,mol$^{-1}$",
                       [d.get("c35_materialization", {}).get("radial_amplitudes_kJ_mol", {}).get(key, 0.0) for d in models.values()]))
    # Bold marks a value that differs from the previous model, and a dash a term the model lacks.
    def cell(v, previous):
        if v is None:
            return "--"
        changed = previous is not False and (previous is None or abs(v - previous) > 1e-9)
        return rf"\textbf{{{v:.6f}}}" if changed else f"{v:.6f}"
    rows = [[symbol, term, unit, *(cell(x, v[i - 1] if i else False) for i, x in enumerate(v))] for symbol, term, unit, v in values]
    return table(["", "Term", "Unit", "Checkpoint 1", "Checkpoint 2", "Checkpoint 3", "LLM-mW"], rows, "lllrrrr")


def reweight(design):
    rows = [[str(r["replica"]), f"{r['free_energy']['alpha_K_inverse']*1e6:.0f}", f"{r['virial']['alpha_K_inverse']*1e6:.0f}",
             f"{r['free_energy']['minimum_ess_fraction']:.2f}"] for r in design["nominee"]["replicas"]]
    return table(["Replica", "Free energy", "Virial", r"$f_\mathrm{min}$"], rows)


CHECKPOINTS = (("mW-polynomial", "Checkpoint 1"), ("c34", "Checkpoint 2"), ("c35", "Checkpoint 3"), ("c36", "LLM-mW"))


def check(name, suffix=""):
    return json.loads((HERE.parent/"reports"/"implementation-check-v1"/f"{name}{suffix}.json").read_text())


def scaled(headers, columns, signed=()):
    """One power of ten per column, given in the header, so the cells hold short mantissas."""
    cells = []
    for i, (header, values) in enumerate(zip(headers, columns)):
        exponent = math.floor(math.log10(min(abs(v) for v in values if v)))
        headers[i] = rf"{header} ($10^{{{exponent}}}$)"
        cells.append([f"{v/10**exponent:{'+' if i in signed else ''}.1f}" for v in values])
    return headers, [list(row) for row in zip(*cells)]


def implementation():
    data = [check(name) for name, _ in CHECKPOINTS]
    columns = [[d["force_fd"]["h=0.0001"]["max_abs_kJ_mol_A"] for d in data], [d["force_fd"]["h=0.0001"]["rel_rms"] for d in data],
               [abs(d["volume_fd"]["eps=1e-05"]["err_iso_bar"]) for d in data], [d["volume_fd"]["eps=1e-05"]["max_err_diag_bar"] for d in data],
               [d["nve"]["drift_slope_kJ_mol_bead_ns"] for d in data], [d["nve"]["std_kJ_mol_bead"] for d in data]]
    headers, rows = scaled([r"$|\Delta F|$", r"RMS $\Delta F/F$", r"$|\Delta P|$", r"$|\Delta P_{\alpha\alpha}|$",
                            "Drift", "SD of $E$"], columns, signed=(4,))
    return table(["Model", *headers], [[label, *row] for (_, label), row in zip(CHECKPOINTS, rows)])


def edge_cases():
    data = [check(name, "-edge") for name, _ in CHECKPOINTS]
    clusters = [max([d["pentamer"]["max_abs_kJ_mol_A"], *(v["max_abs_kJ_mol_A"] for v in (*d["dimers"].values(), *d["trimers"].values()))])
                for d in data]
    columns = [[d[case][key] for d in data] for case in ("compressed", "ice") for key in ("max_abs_kJ_mol_A", "max_err_diag_bar")]
    headers, rows = scaled([r"$|\Delta F|$", r"$|\Delta P_{\alpha\alpha}|$", r"$|\Delta F|$", r"$|\Delta P_{\alpha\alpha}|$",
                            r"$|\Delta F|$", r"$|E_1-E_0|$"],
                           [*columns, clusters, [abs(d["monomer"]["difference_kJ_mol"]) for d in data]])
    text = table(["Model", *headers], [[label, *row] for (_, label), row in zip(CHECKPOINTS, rows)])
    groups = (r" & \multicolumn{2}{c}{Repulsive wall} & \multicolumn{2}{c}{Ice} & Clusters & Isolated bead \\"
              "\n" r"\cmidrule(lr){2-3}\cmidrule(lr){4-5}")
    return text.replace("\\toprule\n", "\\toprule\n" + groups + "\n", 1)


def main():
    ambient = read("c35-published-baselines-v1.json")
    benchmark, addendum = read("c35-benchmark-v2.json"), read("c35-benchmark-v2-addendum-k2.json")
    design = read("c35-tail-restoring-k2-v1-design-deviation-1.json")
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in (("eos", eos(ambient)), ("pressures", pressures(ambient)),
                       ("finite-size", finite_size(benchmark, addendum)), ("coefficients", coefficients()), ("reweight", reweight(design)), ("implementation", implementation()),
                       ("edge-cases", edge_cases())):
        (OUT/f"{name}.tex").write_text(text)
        print(OUT/f"{name}.tex")


if __name__ == "__main__":
    main()
