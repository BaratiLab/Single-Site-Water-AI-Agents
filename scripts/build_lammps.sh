#!/bin/sh
set -eu
src=${1:?usage: build_lammps.sh LAMMPS_SOURCE [PREFIX]}
prefix=${2:-"$PWD/build/lammps-install"}
if command -v ninja >/dev/null 2>&1; then
  generator=Ninja
  build_dir=build/lammps-ninja
else
  generator='Unix Makefiles'
  build_dir=build/lammps-make
fi
cmake -S "$src/cmake" -B "$build_dir" -G "$generator" \
  -D CMAKE_BUILD_TYPE=Release -D CMAKE_INSTALL_PREFIX="$prefix" \
  -D BUILD_SHARED_LIBS=ON -D BUILD_MPI=OFF -D BUILD_OMP=OFF \
  -D PKG_MANYBODY=ON -D PKG_PLUGIN=ON
cmake --build "$build_dir" --target install --parallel "${WATERPOT_BUILD_JOBS:-2}"
# Install the official Python interface from this exact source checkout.  The
# runner preloads the matching shared object by absolute path.
LAMMPS_VERSION_FILE="$src/src/version.h" \
  python -m pip install --no-deps --no-build-isolation "$src/python"
