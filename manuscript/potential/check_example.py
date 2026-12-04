"""Verify energy, pressure and force norm against the archived serial smoke run."""
import argparse
import json
import math
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent


def run(lmp, plugin, model):
    result = subprocess.run(
        [str(Path(lmp).resolve()), "-log", "none", "-in", "example.in",
         "-var", "PLUGIN", str(Path(plugin).resolve()), "-var", "PARAMS", f"{model}.params"],
        cwd=HERE, capture_output=True, check=False, text=True)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    matches = re.findall(r"^PES_RESULT (.+)$", result.stdout, re.M)
    if len(matches) != 1:
        raise ValueError("Expected one fixed-configuration result")
    sites, energy, pressure, force = matches[0].split()
    return {"sites": int(sites), "energy_kcal_mol_box": float(energy), "pressure_atm": float(pressure),
            "force_norm_kcal_mol_angstrom": float(force)}


def check(actual, expected):
    if actual["sites"] != expected["sites"]:
        raise ValueError("Incorrect number of sites")
    for name in ("energy_kcal_mol_box", "pressure_atm", "force_norm_kcal_mol_angstrom"):
        if not math.isclose(actual[name], expected[name], rel_tol=1e-7, abs_tol=1e-6):
            raise ValueError(f"{name}: observed {actual[name]}, expected {expected[name]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lmp", help="Path to the serial LAMMPS executable")
    parser.add_argument("plugin", help="Path to the compiled plugin")
    args = parser.parse_args()
    expected = json.loads((HERE/"expected.json").read_text())
    for model, reference in expected.items():
        values = run(args.lmp, args.plugin, model)
        check(values, reference)
        print(model, json.dumps(values, sort_keys=True))


if __name__ == "__main__":
    main()
