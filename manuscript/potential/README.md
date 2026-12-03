# Potential energy and force reproduction

This archive contains c34, c35 and c36 with full-precision parameter files,
the LAMMPS pair-style plugin, and a 512-site example. Each neutral site is
one molecule. The plugin implements analytic forces and the global virial.

Use serial LAMMPS stable_22Jul2025_update3, with a shared library and PLUGIN
support. The tested build also enables MANYBODY for the published reference
models. Use matching headers, library and executable. Supply the matching
LAMMPS src/STUBS include directory if the serial installation omits mpi.h.

From the extracted directory:
    export LD_LIBRARY_PATH=/path/to/lammps-install/lib

    sh build_c34_linux.sh /path/to/lammps-install ./cg_joint.so /path/to/lammps/src/STUBS
    python3 check_example.py /path/to/lammps-install/bin/lmp ./cg_joint.so

The example checks the energy, global pressure, and force norm for the same
frozen configuration in all three variants. It uses LAMMPS real units (energy
in kcal/mol, pressure in atm, and force in kcal/mol/angstrom). The scientific
tables use the state points, replicas, and analysis described in the paper.

See build-info.txt for the verified compiler, engine release and build flags,
and models.json for the model and parameter fingerprints.

An ambient c36 replica input is also supplied. For the benchmark integration
budget, run three replicas in separate copies of the extracted directory
with SEED values 35500100, 35500101 and 35500102:

    /path/to/lmp -in ambient_density.in -var PLUGIN ./cg_joint.so -var SEED 35500100 -var EQ_STEPS 100000 -var PROD_STEPS 1200000

The production series gives the density at 298.15 K and 1 bar. The compact
evidence package contains the standalone replica-analysis records and the
frozen aggregate. Integration can differ across builds or restart histories.
Compare the equilibrium result with the replica uncertainty in Table I.

For a short input sanity check, use EQ_STEPS=100 and PROD_STEPS=200.
The verified density series is included as ambient_smoke_expected.tsv.
