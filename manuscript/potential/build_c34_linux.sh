#!/bin/sh
set -eu
prefix=${1:?usage: build_c34_linux.sh LAMMPS_PREFIX [OUTPUT] [MPI_STUB_INCLUDE]}
output=${2:-build/cg_joint_rebuilt.so}
stub=${3:-${LAMMPS_MPI_STUB_INCLUDE:-}}
stub_flag=
if [ ! -f "$prefix/include/lammps/mpi.h" ]; then
  if [ -z "$stub" ] || [ ! -f "$stub/mpi.h" ]; then
    echo "serial LAMMPS mpi.h stub required as argument 3 or LAMMPS_MPI_STUB_INCLUDE" >&2
    exit 2
  fi
  stub_flag="-I$stub"
fi
mkdir -p "$(dirname "$output")"
${CXX:-c++} -O3 -std=c++17 -fPIC -shared \
  -I"$prefix/include/lammps" $stub_flag -I. cg_moment.cpp \
  -L"$prefix/lib" -Wl,-rpath,"$prefix/lib" -llammps -o "$output"
printf '%s\n' "$output"
