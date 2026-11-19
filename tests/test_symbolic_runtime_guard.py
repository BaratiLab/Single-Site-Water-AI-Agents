import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from waterpot.candidate_execution import candidate_execution_profile
from waterpot.candidate_model import materialize_candidate
from waterpot.runtime import symbolic_runtime_diagnostics
from waterpot.symbolic_bound_audit import PARAMETER, SYMBOLIC_FORM, _golden_shell
from waterpot.tier0 import ClusterProbe


ROOT = Path(__file__).parents[1]


class FakeLammps:
    def __init__(self, values):
        self.values = values

    def extract_pair(self, name):
        return self.values.get(name)


def guarded_model():
    return {
        "symbolic_bytecode_version": 2,
        "symbolic_runtime_guard": {
            "fail_closed": True,
            "coordination_guard": True,
            "maximum_coordination": 16.0,
            "effective_angular_stiffness_guard": True,
            "minimum_effective_angular_stiffness_kJ_mol": 0.0,
        },
    }


def test_runtime_diagnostics_are_required_and_checked():
    values = {
        "symbolic_max_coordination_observed": 4.2,
        "symbolic_min_effective_angular_stiffness": 580.0,
        "symbolic_coordination_limit": 16.0,
        "symbolic_stiffness_floor": 0.0,
    }
    result = symbolic_runtime_diagnostics(FakeLammps(values), guarded_model())
    assert result["guard_passed"] is True
    assert result["maximum_coordination"] == 4.2
    with pytest.raises(RuntimeError, match="did not expose"):
        symbolic_runtime_diagnostics(FakeLammps({}), guarded_model())


def symbolic_profile(tmp_path, amplitude=-5.0):
    candidate = {
        "parent_id": "c34",
        "coefficients": {PARAMETER: amplitude},
        "symbolic_form": SYMBOLIC_FORM,
        "hypothesis": "runtime guard integration test",
        "bounds": {PARAMETER: [min(-40.0, amplitude), max(40.0, amplitude)]},
    }
    baseline = json.loads((ROOT / "frozen-c34.json").read_text())
    baseline_profile = json.loads((ROOT / "protocols/execution-c34-v1.json").read_text())
    materialized = materialize_candidate(candidate, baseline)
    model_path, parameter_path = tmp_path / "model.json", tmp_path / "model.params"
    model_path.write_bytes(materialized["model_bytes"])
    parameter_path.write_bytes(materialized["parameter_bytes"])

    def artifact(path):
        data = path.read_bytes()
        return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}

    model_artifact, parameter_artifact = artifact(model_path), artifact(parameter_path)
    return candidate_execution_profile(
        materialized["candidate_id"], materialized, model_artifact,
        parameter_artifact, baseline_profile, ROOT)


def executable_environment():
    return (importlib.util.find_spec("lammps") is not None
            and (ROOT / "build/cg_joint_symbolic_v1.so").is_file())


@pytest.mark.skipif(not executable_environment(), reason="symbolic LAMMPS backend is unavailable")
def test_backend_exposes_observed_coordination_and_stiffness(tmp_path):
    profile = symbolic_profile(tmp_path)
    positions = _golden_shell(12, 2.8)
    with ClusterProbe(ROOT, profile, positions, 30.0) as probe:
        diagnostics = probe.symbolic_diagnostics()
    expected_coordination = 12 * (1 - 2.8**2 / 5.5**2) ** 3
    assert diagnostics["maximum_coordination"] == pytest.approx(expected_coordination)
    assert diagnostics["coordination_limit"] == 16.0
    expected_stiffness = 599.4640644 - 5.0 * (expected_coordination - 2.536919437948505)
    assert diagnostics["minimum_effective_angular_stiffness_kJ_mol"] == pytest.approx(
        expected_stiffness)


@pytest.mark.skipif(not executable_environment(), reason="symbolic LAMMPS backend is unavailable")
def test_backend_fails_closed_above_coordination_domain(tmp_path):
    profile = symbolic_profile(tmp_path)
    positions = _golden_shell(24, 1.5)
    with pytest.raises(Exception, match="Symbolic coordination domain exceeded"):
        ClusterProbe(ROOT, profile, positions, 30.0)


@pytest.mark.skipif(not executable_environment(), reason="symbolic LAMMPS backend is unavailable")
def test_backend_fails_closed_when_effective_stiffness_is_nonpositive(tmp_path):
    profile = symbolic_profile(tmp_path, amplitude=-100.0)
    positions = _golden_shell(12, 1.5)
    with pytest.raises(Exception, match="Symbolic effective angular stiffness guard failed"):
        ClusterProbe(ROOT, profile, positions, 30.0)
