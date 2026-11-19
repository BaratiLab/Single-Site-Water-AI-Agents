# Reproducible Linux runtime

The primary environment is Python 3.12 on `linux-64`. Create it from the exact
lock, then install the local package (kept outside the dependency solve):

```sh
conda-lock install -n waterpot-audit environment/conda-lock-linux-64.yml
conda run -n waterpot-audit python -m pip install -e . --no-deps
conda run -n waterpot-audit scripts/build_lammps.sh /path/to/lammps build/lammps-install
```

The build script installs the official Python package from that same pinned
LAMMPS source checkout. The runner preloads the matching project shared object
by absolute path; standalone LAMMPS commands may still require
`LD_LIBRARY_PATH=$PWD/build/lammps-install/lib`. The container bakes the
matching wheel and shared library into the final image.

Regenerate with `conda-lock lock -f environment/environment.yml -p linux-64
--lockfile environment/conda-lock-linux-64.yml`.

The archival CPU-only image builds serial shared-library LAMMPS
`stable_22Jul2025_update3`, enables MANYBODY (native mW), and builds the c34
plugin. Build and smoke test with:

```sh
docker build -f environment/Dockerfile -t waterpot-audit .
docker run --rm waterpot-audit waterpot env doctor
docker run --rm waterpot-audit waterpot audit mechanics
```

See `scripts/build_lammps.sh` and `scripts/build_c34_linux.sh` for host builds.
For a serial build, pass the matching LAMMPS `src/STUBS` directory as the
plugin build script's third argument; installed public headers depend on its
`mpi.h`, which upstream's serial install does not copy.
