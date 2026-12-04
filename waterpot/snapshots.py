"""Deterministic replication and isotropic density scaling of LAMMPS data."""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Snapshot:
    text: str
    sites: int
    box_A: tuple[float, float, float]
    sha256: str


def _parse_atomic_data(path: Path) -> tuple[list[tuple[int, int, float, float, float]], tuple[float, float, float], float]:
    lines = Path(path).read_text().splitlines()
    bounds = []
    for axis in "xyz":
        line = next((line for line in lines if re.search(rf"\b{axis}lo\s+{axis}hi\b", line)), None)
        if line is None:
            raise ValueError("snapshot must have an orthogonal x/y/z box")
        lo, hi = map(float, line.split()[:2])
        if lo != 0.0:
            raise ValueError("snapshot construction requires zero-origin boxes")
        bounds.append(hi - lo)
    mass_index = lines.index("Masses")
    mass_line = next(line for line in lines[mass_index + 1:] if line.strip())
    mass = float(mass_line.split()[1])
    atoms_index = next(i for i, line in enumerate(lines) if line.startswith("Atoms"))
    atoms = []
    for line in lines[atoms_index + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        fields = line.split()
        if len(fields) < 5 or not fields[0].isdigit():
            break
        atoms.append((int(fields[0]), int(fields[1]), *map(float, fields[2:5])))
    if not atoms:
        raise ValueError("snapshot contains no atomic coordinates")
    return atoms, tuple(bounds), mass


def prepare_snapshot(source: Path, factors: tuple[int, int, int] | list[int] = (1, 1, 1), *,
                     density_g_cm3: float | None = None) -> Snapshot:
    atoms, box, mass = _parse_atomic_data(source)
    factors = tuple(int(x) for x in factors)
    if len(factors) != 3 or any(x <= 0 for x in factors):
        raise ValueError("replication factors must be three positive integers")
    replicated = []
    atom_id = 1
    for iz in range(factors[2]):
        for iy in range(factors[1]):
            for ix in range(factors[0]):
                for _, atom_type, x, y, z in atoms:
                    replicated.append((atom_id, atom_type, x + ix * box[0], y + iy * box[1], z + iz * box[2]))
                    atom_id += 1
    new_box = tuple(box[i] * factors[i] for i in range(3))
    if density_g_cm3 is not None:
        if density_g_cm3 <= 0:
            raise ValueError("density must be positive")
        # g/mol / Avogadro converted from cm^3 to A^3.
        target_volume = len(replicated) * mass / (6.02214076e23 * density_g_cm3) * 1e24
        scale = (target_volume / math.prod(new_box)) ** (1 / 3)
        new_box = tuple(length * scale for length in new_box)
        replicated = [(i, t, x * scale, y * scale, z * scale) for i, t, x, y, z in replicated]
    lines = ["Waterpot deterministic snapshot", "", f"{len(replicated)} atoms", "1 atom types", ""]
    lines += [f"0 {new_box[0]:.15g} xlo xhi", f"0 {new_box[1]:.15g} ylo yhi", f"0 {new_box[2]:.15g} zlo zhi", "", "Masses", "", f"1 {mass:.15g}", "", "Atoms # atomic", ""]
    lines += [f"{i} {t} {x:.15g} {y:.15g} {z:.15g}" for i, t, x, y, z in replicated]
    text = "\n".join(lines) + "\n"
    return Snapshot(text, len(replicated), new_box, hashlib.sha256(text.encode()).hexdigest())


def write_snapshot(snapshot: Snapshot, destination: Path) -> None:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".partial")
    temporary.write_text(snapshot.text)
    if hashlib.sha256(temporary.read_bytes()).hexdigest() != snapshot.sha256:
        temporary.unlink(missing_ok=True)
        raise IOError("prepared snapshot checksum mismatch")
    temporary.replace(destination)
