"""Regenerate the earlier draft's figures and tables, including the transfer-table source."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

MODELS = {
    "786c9e00": ("c35", "#285080", "o"),
    "886c4b43": ("c36", "#007b70", "s"),
    "mW": ("mW", "#a34127", "^"),
    "ML-mW": ("ML-mW", "#856000", "D"),
    "mlbop": ("ML-BOP", "#754d89", "v"),
}
PARENT, FINAL = tuple(MODELS)[:2]
plt.rcParams.update({
    "font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "pdf.fonttype": 42, "savefig.bbox": "tight",
})


def read(path, verify=False):
    report = json.loads(path.read_text())
    if verify:
        digest = report.pop("report_sha256")
        payload = dict(report)
        if report.get("kind") == "c35-benchmark-v2-timing":
            # The runner hashes this field with integer keys before writing JSON.
            payload["measured_steps"] = {int(key): val for key, val in report["measured_steps"].items()}
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(canonical).hexdigest() != digest:
            raise ValueError(f"Report checksum mismatch: {path}")
        report["report_sha256"] = digest
    return report


def table(headers, rows, environment="tabular", layout=None):
    layout = layout or ("l" + "r" * (len(headers) - 1))
    lines = [rf"\begin{{{environment}}}{{{layout}}}", r"\toprule",
             " & ".join(headers) + r" \\", r"\midrule"]
    if environment == "longtable":
        lines += [r"\endhead"]
    lines.extend(" & ".join(row) + r" \\" for row in rows)
    return "\n".join([*lines, r"\bottomrule", rf"\end{{{environment}}}", ""])


def save(fig, path):
    fig.savefig(path, metadata={"CreationDate": None, "ModDate": None})
    plt.close(fig)


def with_error(mean, se, scale=1, digits=1, multiplier=1, signed=False):
    sign = "+" if signed else ""
    return rf"\({mean*scale:{sign}.{digits}f}\pm{se*scale*multiplier:.{digits}f}\)"


def ambient_value(data, scale=1, digits=1):
    return with_error(data["mean"], data["standard_error"], scale, digits, 1.96)


def lineage(path):
    fig, ax = plt.subplots(figsize=(7.05, 2.28))
    ax.set(xlim=(0, 3), ylim=(0, 2))
    ax.axis("off")
    entries = [
        ("Explicit-site models", "Polynomial interactions\nand short MD"),
        ("Early single-site search", "Radial and coordination terms\nPressure and expansion gaps"),
        ("c34 · round six", "Experimental RDF and LLM-SR\nFreeze and EOS audit"),
        ("c35 · coefficient search", "Sensitivity and numerical fit\nLonger replicated EOS"),
        ("c36 · targeted refit", "Three coefficients and an\nindependent expansion test"),
        ("Five-model benchmark", "Density, response, diffusion,\ncell size and throughput"),
    ]
    locations = [(0.10, 1.52), (1.10, 1.52), (2.10, 1.52),
                 (2.10, .52), (1.10, .52), (.10, .52)]
    for (title, detail), (x, y) in zip(entries, locations, strict=True):
        ax.text(x, y + .19, title, color="#16384b", fontsize=8.6, fontweight="bold")
        ax.text(x, y + .04, detail, fontsize=7.7, va="top", linespacing=1.34)
    for start, end in [((.83, 1.62), (1.02, 1.62)), ((1.83, 1.62), (2.02, 1.62)),
                       ((2.48, 1.18), (2.48, .85)), ((1.90, .62), (1.78, .62)),
                       ((.90, .62), (.78, .62))]:
        ax.annotate("", end, start, arrowprops={"arrowstyle": "->", "color": "#748b96"})
    save(fig, path)


def plot_response(arms, difference, archive_gain, path):
    fig, (left, right) = plt.subplots(1, 2, figsize=(7, 2.65),
                                      gridspec_kw={"width_ratios": [1.45, 1]}, layout="constrained")
    left.axhspan(218.694, 295.880, color="#e5efed")
    left.axvspan(40.722, 49.771, color="#e4ebf3", alpha=.55)
    left.axhline(257.287, ls="--", color=".35", lw=.8)
    left.axvline(45.246, ls="--", color=".35", lw=.8)
    for model, (label, color, marker) in MODELS.items():
        kappa, alpha = (arms[model][key] for key in ("compressibility", "expansion"))
        left.errorbar(kappa["mean"]*1e6, alpha["mean"]*1e6,
                      xerr=kappa["standard_error"]*1.96e6, yerr=alpha["standard_error"]*1.96e6,
                      color=color, marker=marker, label=label, capsize=2, ls="none", ms=4)
    left.set(xlabel=r"$\kappa_T$ ($10^{-6}$ bar$^{-1}$)", ylabel=r"$\alpha_P$ ($10^{-6}$ K$^{-1}$)",
             title="Ambient EOS")
    left.legend(ncol=5, loc="upper center", fontsize=7, columnspacing=.55, handletextpad=.15)
    left.set_ylim(88, 335)
    right.axvline(0, color=".35", ls="--", lw=.8)
    right.plot(archive_gain*1e6, 1, "D", color="#757575", ms=5)
    right.errorbar(difference["difference"]*1e6, 0, xerr=1.96e6*difference["standard_error"],
                   marker="s", capsize=3, color=MODELS[FINAL][1])
    right.set(yticks=[0, 1], yticklabels=["Fresh MD", "Archive design"], ylim=(-.55, 1.55),
              xlabel=r"c36 minus c35 ($10^{-6}$ K$^{-1}$)", title="Expansion change")
    save(fig, path)


def plot_density(models, references, path):
    fig, (curve, residual, pressure) = plt.subplots(
        1, 3, figsize=(7.05, 2.85), gridspec_kw={"width_ratios": [1.25, 1.05, .87]},
        layout="constrained")
    ref = references["density_1bar_g_cm3"]
    curve.plot(list(map(float, ref)), list(ref.values()), "o", mfc="white", mec="black",
               ms=3, zorder=3, label="NIST")
    residual.axhline(0, color=".45", ls="--", lw=.8)
    pressure.axvline(0, color=".45", ls="--", lw=.8)
    for index, (model, (label, color, marker)) in enumerate(MODELS.items()):
        data = models[model]
        rho_t = data["rho_t"]
        t = np.array(list(rho_t), dtype=float)
        rho = np.array([row["mean"] for row in rho_t.values()])
        se = np.array([row["standard_error"] for row in rho_t.values()])
        x = np.linspace(t[0], t[-1], 301)
        fit = np.polyfit(t-298.15, rho, 4, w=1/se)
        curve.plot(x, np.polyval(fit, x-298.15), color=color, lw=1)
        curve.errorbar(t, rho, yerr=se, marker=marker, color=color, ms=2.7, lw=.65,
                       ls="none", label=label)
        if data["fit"]["tmd_below_range"]:
            curve.annotate("", (t[0]-.7, np.polyval(fit, t[0]-298.15)),
                           (t[0]+4, np.polyval(fit, t[0]-298.15)),
                           arrowprops={"arrowstyle": "->", "color": color, "lw": 1})
        residual.errorbar(list(map(float, ref)), [1000*(rho_t[key]["mean"]-ref[key]) for key in ref],
                          yerr=[1000*rho_t[key]["standard_error"] for key in ref],
                          color=color, marker=marker, ms=2.7, lw=.8)
        high = data["high_pressure"]
        pressure.errorbar(1000*(high["mean"]-references["density_298K_1000bar_g_cm3"]), index,
                          xerr=1000*high["standard_error"], marker=marker, color=color, ms=4, capsize=2)
    curve.set(xlabel="Temperature (K)", ylabel=r"$\rho$ (g cm$^{-3}$)", title="1 bar density",
              xticks=[255, 275, 295, 315, 335])
    curve.legend(ncol=3, fontsize=7, loc="lower left", columnspacing=.5, handletextpad=.12)
    residual.set(xlabel="Temperature (K)", ylabel=r"$\Delta\rho$ ($10^{-3}$ g cm$^{-3}$)",
                 title="1 bar error", xticks=[275, 295, 315, 335])
    pressure.set(yticks=range(len(MODELS)), yticklabels=[val[0] for val in MODELS.values()],
                 xlabel=r"$\Delta\rho$ ($10^{-3}$ g cm$^{-3}$)", title="1000 bar error")
    pressure.invert_yaxis()
    save(fig, path)


def plot_diffusion(models, reference, path):
    fig, ax = plt.subplots(figsize=(3.25, 2.6), layout="constrained")
    ax.axhline(reference*1e5, color=".35", ls="--", lw=.8)
    for model, (label, color, marker) in MODELS.items():
        rows = models[model]["diffusion"]
        x = [0, *(1/rows[n]["box_length_A"] for n in ("4096", "512"))]
        vals = [rows[n]["mean"]*1e5 for n in ("inf", "4096", "512")]
        errors = [rows[n]["standard_error"]*1e5 for n in ("inf", "4096", "512")]
        ax.plot(x, vals, color=color, lw=.8, label=label)
        ax.errorbar(x[1:], vals[1:], yerr=errors[1:], color=color, marker=marker,
                    ls="none", capsize=2, ms=3)
        ax.errorbar(0, vals[0], yerr=errors[0], color=color, marker=marker,
                    mfc="white", ls="none", capsize=2, ms=4)
    ax.set(xlabel=r"Inverse box length ($\AA^{-1}$)", ylabel=r"$D$ ($10^{-5}$ cm$^2$ s$^{-1}$)",
           xlim=(-.004,.047))
    ax.legend(ncol=2, fontsize=7, loc="center right")
    save(fig, path)


def timing_content(report, figures):
    if report is None:
        return ("The controlled five-model timing was pending at this draft cutoff. "
                "The protocol specifies seven repeats on one core at both cell sizes. "
                "The historical c34 comparisons are reported in the supplementary material.\n")
    if not report["idle_check"]["passed"] or report["idle_check"]["forced"]:
        raise ValueError("Timing evidence must pass the idle-host check without override")
    summary = report["summary"]
    keys = {f"{model}/N{n}" for model in MODELS for n in (512, 4096)}
    if (set(summary) != keys or set(report["samples"]) != keys
            or any(len(samples) != 7 for samples in report["samples"].values())):
        raise ValueError("Timing evidence must contain seven repeats of all ten cases")
    fig, axes = plt.subplots(1, 2, figsize=(6.85, 2.38), layout="constrained", sharey=True)
    for sites, ax in zip((512, 4096), axes, strict=True):
        ax.axvline(1, color=".45", ls="--", lw=.8)
        for i, (model, (label, color, marker)) in enumerate(MODELS.items()):
            entry = summary[f"{model}/N{sites}"]
            baseline = summary[f"mW/N{sites}"]["median_ns_per_day"]
            median, low, high = [entry[key] for key in ("median_ns_per_day", "min_ns_per_day", "max_ns_per_day")]
            ax.errorbar(median/baseline, i, xerr=[[(median-low)/baseline], [(high-median)/baseline]],
                        color=color, marker=marker, capsize=2, ls="none")
        ax.set(title=f"{sites} sites", xlabel="Throughput relative to mW", yticks=range(len(MODELS)),
               yticklabels=[val[0] for val in MODELS.values()])
    axes[0].invert_yaxis()
    save(fig, figures/"timing.pdf")
    rows = []
    for model, (label, _, _) in MODELS.items():
        row = [label]
        for n in (512, 4096):
            entry = summary[f"{model}/N{n}"]
            row += [f'{entry["median_ns_per_day"]:.2f} ({entry["min_ns_per_day"]:.2f}--{entry["max_ns_per_day"]:.2f})']
        rows.append(row)
    ratio = [summary[f"{FINAL}/N{n}"]["relative_to_mW"] for n in (512, 4096)]
    directions = ("higher" if r > 1 else "lower" for r in ratio)
    d512, d4096 = directions
    return (rf"""The controlled timing used one pinned hardware thread of an AMD Ryzen Threadripper PRO 5975WX, serial LAMMPS (22 July 2025, Update 3), and each model's ambient density. The host passed the idle check before launch. We prepared each case with 2,000 NVT steps and measured NVE throughput over 5,000 integration steps at 512 sites or 1,000 at 4096 sites. All runs used a 1 fs step and suppressed trajectory and thermo output within the timed interval. We rotated the case order across seven repeats. c36 throughput was {abs(ratio[0]-1)*100:.0f}\% {d512} than mW at 512 sites and {abs(ratio[1]-1)*100:.0f}\% {d4096} at 4096 sites. These rates characterize this implementation and workload.
\begin{{figure*}}[t]
\fig{{timing}}
\caption{{Controlled single-core throughput relative to mW. Points show medians and bars show the observed range, each scaled by the mW median at that size.}}
\label{{fig:runtime}}
\end{{figure*}}
\begin{{table}}[t]
\caption{{Controlled throughput in ns/day, median (minimum--maximum).}}
\resizebox{{\linewidth}}{{!}}{{% 
""" + table(["Model", "512 sites", "4096 sites"], rows) + "}\n\\end{table}\n")


def generate(evidence, directory):
    dest = directory / "generated"
    figures = directory / "figures"
    dest.mkdir(exist_ok=True)
    figures.mkdir(exist_ok=True)
    reports = evidence / "reports"
    ambient = read(reports/"c35-published-baselines-v1.json", True)
    extended = read(reports/"c35-benchmark-v2.json", True)
    addendum = read(reports/"c35-benchmark-v2-addendum-k2.json", True)
    confirm = read(reports/"c35-k2-confirmation-v1.json", True)
    design = read(reports/"c35-tail-restoring-k2-v1-design-deviation-1.json")
    arms, models, refs = ambient["arms"], extended["models"], extended["references"]
    diff = confirm["differences"]["expansion"]
    fs = addendum["alpha_npt"]
    parent_fs = models[PARENT]["finite_size"]["alpha_npt"]
    tmd = models[FINAL]["fit"]["tmd_K"]
    diffusion = models[FINAL]["diffusion"]["inf"]
    final_high = models[FINAL]["high_pressure"]["mean"]
    inputs = {name: read(evidence/"models"/f"{name}.json") for name in ("c34", "c35", "c36")}
    vals = {
        "ExpansionGain": rf"\({diff['difference']*1e6:+.0f}\times10^{{-6}}\ \mathrm{{K^{{-1}}}}\)",
        "ExpansionGainInterval": rf"\([{diff['lower_95']*1e6:.0f},\,{diff['upper_95']*1e6:.0f}]\times10^{{-6}}\ \mathrm{{K^{{-1}}}}\)",
        "FinalExpansion": ambient_value(arms[FINAL]["expansion"], 1e6, 0) + r"\(\times10^{-6}\ \mathrm{K^{-1}}\)",
        "ParentExpansion": ambient_value(arms[PARENT]["expansion"], 1e6, 0) + r"\(\times10^{-6}\ \mathrm{K^{-1}}\)",
        "FinalKappa": ambient_value(arms[FINAL]["compressibility"], 1e6, 2) + r"\(\times10^{-6}\ \mathrm{bar^{-1}}\)",
        "FinalTmd": f"{tmd['point']:.1f}~K",
        "FinalTmdInterval": f"{tmd['lower_95']:.1f}--{tmd['upper_95']:.1f}~K",
        "FinalHighDensity": rf"\({final_high:.4f}\ \mathrm{{g\,cm^{{-3}}}}\)",
        "ReferenceHighDensity": rf"\({refs['density_298K_1000bar_g_cm3']:.4f}\ \mathrm{{g\,cm^{{-3}}}}\)",
        "DiffusionRatio": f"{diffusion['mean']/refs['diffusion_298K_cm2_s']:.1f}",
        "FinalDiffusion": with_error(diffusion["mean"], diffusion["standard_error"], 1e5, 2)
                          + r"\(\times10^{-5}\ \mathrm{cm^2\,s^{-1}}\)",
        "FinalCoordinationCutoff": rf"{inputs['c36']['embedding']['rd']:.4f}~\AA",
        "FinalDirectPressure": ambient_value(arms[FINAL]["central_pressure_direct"]) + " bar",
        "FinalFittedPressure": ambient_value(arms[FINAL]["pressure"]) + " bar",
    }
    for macro, row, key in (("SmallExpansion", fs, "alpha_512"), ("LargeExpansion", fs, "alpha_4096"),
                            ("SizeDifference", fs, "difference"), ("ParentSizeDifference", parent_fs, "difference")):
        vals[macro] = (with_error(row[key], row[key+"_se"], 1e6, 0, signed=key=="difference")
                       + r"\(\times10^{-6}\ \mathrm{K^{-1}}\)")
    (dest/"results.tex").write_text("".join(rf"\newcommand{{\{key}}}{{{value}}}"+"\n" for key, value in vals.items()))
    fields = [
        (r"NVT direct pressure (bar)", "central_pressure_direct", 1, 1, "1"),
        (r"Linear EOS intercept (bar)", "pressure", 1, 1, "1"),
        (r"$\kappa_T$ ($10^{-6}$ bar$^{-1}$)", "compressibility", 1e6, 2, "45.25"),
        (r"$\alpha_P$ ($10^{-6}$ K$^{-1}$)", "expansion", 1e6, 0, "257.3"),
        (r"Thermal-pressure slope (bar/K)", "pressure_temperature_slope", 1, 2, "5.69"),
        (r"NPT density (g cm$^{-3}$)", "ambient_density", 1, 5, "0.99705"),
        (r"Cohesion (kJ mol$^{-1}$)", "cohesion", 1, 3, "43.99"),
        (r"RDF RMSE", "rdf_rmse", 1, 3, r"\textemdash"),
    ]
    headers = ["Observable", "Water", *(val[0] for val in MODELS.values())]
    rows = [[title, reference, *(ambient_value(arms[key][field], scale, digits) for key in MODELS)]
            for title, field, scale, digits, reference in fields]
    (dest/"ambient.tex").write_text(table(headers, rows))

    rows = []
    for key, (label, _, _) in MODELS.items():
        data = models[key]
        fit, high, dif = (data[name] for name in ("fit", "high_pressure", "diffusion"))
        t = fit["tmd_K"]
        tmd_cell = r"\(<253.15\)" if fit["tmd_below_range"] else f"{t['point']:.1f} [{t['lower_95']:.1f}, {t['upper_95']:.1f}]"
        rows.append([label, tmd_cell, f"{data['held_out']['rmse_g_cm3']:.5f}",
                     with_error(high["mean"], high["standard_error"], digits=5),
                     with_error(dif["inf"]["mean"], dif["inf"]["standard_error"], 1e5, 2)])
    (dest/"transfer.tex").write_text(table(
        ["Model", "TMD (K)", r"Density RMSE (g cm$^{-3}$)", r"$\rho$ at 1000 bar (g cm$^{-3}$)",
         r"$D_\infty$ ($10^{-5}$ cm$^2$ s$^{-1}$)"], rows))
    coefficients = [
        (r"$K_1$", lambda d: d["embedding"]["K1"]),
        (r"$K_2$", lambda d: d["embedding"]["K2"]),
        (r"$h_4$", lambda d: d["embedding"]["h4"]),
        (r"$A_4$", lambda d: d["undercoordination"]["A4"]),
        (r"$\ell_0$", lambda d: d["angular_polynomial"]["l0"]),
        (r"$n_0$", lambda d: d["embedding"]["n0"]),
        (r"$r_d$", lambda d: d["embedding"]["rd"]),
        (r"$r_c$", lambda d: d["angular_cutoff_A"]),
        (r"$n_*$", lambda d: d["undercoordination"]["nstar"]),
        ("Radial-tail amplitude", lambda d: d.get("c35_materialization", {}).get("radial_amplitudes_kJ_mol", {}).get("radial_tail", 0)),
    ]
    (dest/"coefficients.tex").write_text(table(["Coefficient", *inputs],
        [[key, *(f"{getter(data):.6f}" for data in inputs.values())] for key, getter in coefficients]))
    quadratic_rows, state_rows = [], []
    for model, (label, _, _) in MODELS.items():
        summary = ambient["eos_summaries"][model]
        q = summary["quadratic"]
        quadratic_rows.append([label, f"{q['pressure']:.2f}", f"{q['compressibility']*1e6:.2f}",
                               f"{q['expansion']*1e6:.1f}", f"{ambient['tradeoff_score'][model]:.3f}"])
        state_rows.extend([label, f"{row['temperature_K']:.2f}", f"{row['density_g_cm3']:.5f}",
                           f"{row['pressure_bar']:.2f}", f"{row['standard_error']:.2f}"]
                          for row in summary["states"])
    (dest/"eos-sensitivity.tex").write_text(table(
        ["Model", "Pressure (bar)", r"$\kappa_T$ ($10^{-6}$ bar$^{-1}$)", r"$\alpha_P$ ($10^{-6}$ K$^{-1}$)", "Score"],
        quadratic_rows))
    (dest/"eos-states.tex").write_text(table(
        ["Model", "$T$ (K)", r"$\rho$ (g cm$^{-3}$)", "$P$ (bar)", "Pressure SE (bar)"], state_rows, "longtable"))
    size_rows = []
    for name, data in (("c35", parent_fs), ("c36", fs), ("mW", models["mW"]["finite_size"]["alpha_npt"])):
        size_rows.append([name, *(with_error(data[key], data[key+"_se"], 1e6, 0, signed=key=="difference")
                                  for key in ("alpha_512", "alpha_4096", "difference")),
                          "Yes" if data["flagged"] else "No"])
    (dest/"finite-size.tex").write_text(table(["Model", "512 sites", "4096 sites", "4096 minus 512", "Flag"], size_rows))
    with (evidence/"campaign-ledger.csv").open() as stream:
        ledger = csv.DictReader(stream)
        rows = [[r["stage"], r["jobs"], r["integrated_ns"]] for r in ledger if r["table"]=="yes"]
    (dest/"campaigns.tex").write_text(table(["Campaign", "Recorded scope", "Integrated MD (ns)"], rows))
    lineage(figures/"lineage.pdf")
    archive_alpha = np.mean([r["free_energy"]["alpha_K_inverse"] for r in design["nominee"]["replicas"]])
    plot_response(arms, diff, archive_alpha-design["anchor"]["alpha"], figures/"response.pdf")
    plot_density(models, refs, figures/"density.pdf")
    plot_diffusion(models, refs["diffusion_298K_cm2_s"], figures/"diffusion.pdf")
    timing = reports/"c35-benchmark-v2-timing.json"
    (dest/"timing.tex").write_text(timing_content(read(timing, True) if timing.exists() else None, figures))
    protocol = read(evidence/"protocols/c35-benchmark-v2.json")
    starting_density = protocol["blocks"]["diffusion"]["density_g_cm3"]
    model_dir = evidence/"models"
    cutoffs = {model: inputs[name]["pair_knots_A"][-1] for model, name in ((PARENT, "c35"), (FINAL, "c36"))}

    def potential_fields(filename):
        return " ".join(line.split("#", 1)[0] for line in (model_dir/filename).read_text().splitlines()).split()

    for model, filename in (("mW", "mW.sw"), ("ML-mW", "ML-mW.sw")):
        sw = potential_fields(filename)
        cutoffs[model] = float(sw[4]) * float(sw[5])
    bop = potential_fields("WT_ML-BOP.tersoff")
    cutoffs["mlbop"] = float(bop[13]) + float(bop[14])
    (dest/"timing-settings.tex").write_text(table(
        ["Model", r"Starting density (g cm$^{-3}$)", r"Outer force cutoff (\AA)"],
        [[label, f"{starting_density[key]:.6f}", f"{cutoffs[key]:.4f}"]
         for key, (label, _, _) in MODELS.items()]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, default=Path(__file__).resolve().parent/"evidence")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    generate(args.evidence, args.out)
