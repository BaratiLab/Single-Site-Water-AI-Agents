#!/bin/sh
set -eu
prefix=${1:-"$PWD/build/lammps-install"}
plugin=${2:-"$PWD/build/cg_joint_rebuilt.so"}
export LD_LIBRARY_PATH="$prefix/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$prefix/bin/lmp" -in tests/integration/native_mw_smoke.in -log build/native-mw-smoke.log
"$prefix/bin/lmp" -in example_nvt.in.template \
  -var PLUGIN "$plugin" -var START_DATA "$PWD/frozen_start512.data" \
  -var MODEL_PARAMS "$PWD/frozen_model.params" -log build/c34-smoke.log
