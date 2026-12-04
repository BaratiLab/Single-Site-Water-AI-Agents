import copy
import json
from pathlib import Path

import pytest

from waterpot.candidate_execution import persist_candidate_artifacts
from waterpot.candidate_model import materialize_candidate
from waterpot.optimization import OptimizationRegistry
from waterpot.store import Store
from waterpot.tier0 import ClusterProbe


ROOT = Path(__file__).parents[1]
BASELINE = json.loads((ROOT / "frozen-c34.json").read_text())
REAL_PROFILE = json.loads((ROOT / "protocols/execution-c34-v1.json").read_text())
PROFILE = {
    "schema_version": 1, "kind": "execution-profile", "name": "fixture",
    "backend": "lammps-python-library", "lammps": {}, "system": {},
    "model": {"name": "frozen-c34", "model_file": "frozen-c34.json",
              "model_sha256": "x", "parameter_file": "frozen_model.params",
              "parameter_sha256": "y", "pair_coeff": ["*", "*", "frozen_model.params"],
              "plugin": "build/cg_joint_rebuilt.so"},
    "neighbor": {}, "output": {}, "limits": {},
}


def proposal():
    return {"parent_id": "c34", "coefficients": {"K1": -.18, "radial_core": .1},
            "symbolic_form": "c34", "hypothesis": "artifact persistence test",
            "bounds": {"K1": [-.3, .1], "radial_core": [-1, 1]}}


def test_candidate_artifacts_and_profile_are_content_addressed_and_idempotent(tmp_path):
    store = Store(tmp_path / "store")
    registry = OptimizationRegistry(tmp_path / "optimization")
    identifier, _ = registry.register_candidate(proposal())
    first = persist_candidate_artifacts(proposal(), BASELINE, PROFILE, root=tmp_path,
                                        store=store, registry=registry)
    second = persist_candidate_artifacts(proposal(), BASELINE, PROFILE, root=tmp_path,
                                         store=store, registry=registry)
    assert first["candidate_id"] == identifier
    assert first["reused"] is False
    assert second["reused"] is True
    assert {item["role"] for item in registry.candidate_artifacts(identifier)} == {
        "model-json", "parameter-file", "execution-profile"}
    model = first["execution_profile"]["model"]
    assert model["name"] == f"c35-{identifier}"
    assert model["parameter_sha256"] == first["artifacts"]["parameter-file"]["sha256"]
    assert (tmp_path / model["parameter_file"]).is_file()


def test_candidate_artifact_role_is_immutable(tmp_path):
    registry = OptimizationRegistry(tmp_path)
    identifier, _ = registry.register_candidate(proposal())
    registry.record_candidate_artifact(identifier, "model-json",
                                       {"sha256": "a" * 64, "bytes": 1, "path": "/one"})
    with pytest.raises(RuntimeError, match="immutable"):
        registry.record_candidate_artifact(identifier, "model-json",
                                           {"sha256": "b" * 64, "bytes": 1, "path": "/two"})


def test_symbolic_candidate_requires_the_dedicated_md_backend(tmp_path):
    store = Store(tmp_path / "store")
    registry = OptimizationRegistry(tmp_path / "optimization")
    candidate = {
        "parent_id": "c34", "coefficients": {"amplitude": 0.1},
        "symbolic_form": {"op": "add", "args": ["baseline", {
            "op": "mul", "args": ["amplitude", "r"]}]},
        "hypothesis": "reference-only symbolic candidate",
        "bounds": {"amplitude": [-1, 1]},
    }
    registry.register_candidate(candidate, phase="symbolic")
    with pytest.raises(RuntimeError, match="MD backend is not built"):
        persist_candidate_artifacts(candidate, BASELINE, PROFILE, root=tmp_path,
                                    store=store, registry=registry)
    assert not store.root.exists()


@pytest.mark.skipif(not (ROOT / "build/cg_joint_symbolic_v1.so").is_file(),
                    reason="symbolic LAMMPS plugin is not built")
def test_radial_symbolic_backend_matches_reference_energy_and_force(tmp_path):
    store = Store(tmp_path / "store")
    registry = OptimizationRegistry(tmp_path / "optimization")
    candidate = {
        "parent_id": "c34", "coefficients": {"amplitude": 0.5},
        "symbolic_form": {"op": "add", "args": ["baseline", {
            "op": "mul", "args": ["amplitude", {"op": "pow", "args": [
                {"op": "sub", "args": [6.0, "r"]}, 2.0]}]}]},
        "hypothesis": "cutoff-safe radial backend integration test",
        "bounds": {"amplitude": [-1, 1]},
    }
    identifier, _ = registry.register_candidate(candidate, phase="symbolic")
    persisted = persist_candidate_artifacts(candidate, BASELINE, REAL_PROFILE, root=ROOT,
                                            store=store, registry=registry)
    positions = [[13.5, 15, 15], [16.5, 15, 15]]
    # Keep both DSOs resident while comparing their distinct registered styles.
    with (ClusterProbe(ROOT, REAL_PROFILE, positions, 30) as baseline_probe,
          ClusterProbe(ROOT, persisted["execution_profile"], positions, 30) as symbolic_probe):
        baseline_state = baseline_probe.evaluate(positions)
        symbolic_state = symbolic_probe.evaluate(positions)
    assert persisted["candidate_id"] == identifier
    assert symbolic_state.energy_kj_mol - baseline_state.energy_kj_mol == pytest.approx(4.5, abs=1e-11)
    force_delta = symbolic_state.forces_kj_mol_A[0][0] - baseline_state.forces_kj_mol_A[0][0]
    assert force_delta == pytest.approx(-3.0, abs=1e-11)


@pytest.mark.skipif(not (ROOT / "build/cg_joint_symbolic_v1.so").is_file(),
                    reason="symbolic LAMMPS plugin is not built")
def test_coordination_symbolic_backend_matches_analytic_energy_and_force(tmp_path):
    store = Store(tmp_path / "store")
    registry = OptimizationRegistry(tmp_path / "optimization")
    candidate = {
        "parent_id": "c34", "coefficients": {"amplitude": 0.5},
        "symbolic_form": {"op": "add", "args": ["baseline", {
            "op": "mul", "args": ["amplitude", "coordination"]}]},
        "hypothesis": "coordination backend integration test",
        "bounds": {"amplitude": [-1, 1]},
    }
    registry.register_candidate(candidate, phase="symbolic")
    persisted = persist_candidate_artifacts(candidate, BASELINE, REAL_PROFILE, root=ROOT,
                                            store=store, registry=registry)
    positions = [[13.5, 15, 15], [16.5, 15, 15]]
    with (ClusterProbe(ROOT, REAL_PROFILE, positions, 30) as baseline_probe,
          ClusterProbe(ROOT, persisted["execution_profile"], positions, 30) as symbolic_probe):
        baseline_state = baseline_probe.evaluate(positions)
        symbolic_state = symbolic_probe.evaluate(positions)
    radius, cutoff, amplitude = 3.0, 5.5, 0.5
    switch = 1 - radius**2 / cutoff**2
    expected_energy = 2 * amplitude * switch**3
    expected_force = -12 * amplitude * radius * switch**2 / cutoff**2
    assert symbolic_state.energy_kj_mol - baseline_state.energy_kj_mol == pytest.approx(expected_energy, abs=1e-11)
    force_delta = symbolic_state.forces_kj_mol_A[0][0] - baseline_state.forces_kj_mol_A[0][0]
    assert force_delta == pytest.approx(expected_force, abs=1e-11)


@pytest.mark.skipif(not (ROOT / "build/cg_joint_symbolic_v1.so").is_file(),
                    reason="symbolic LAMMPS plugin is not built")
def test_angular_symbolic_backend_matches_weighted_triplet_energy(tmp_path):
    store = Store(tmp_path / "store")
    registry = OptimizationRegistry(tmp_path / "optimization")
    candidate = {
        "parent_id": "c34", "coefficients": {"amplitude": 0.5},
        "symbolic_form": {"op": "add", "args": ["baseline", {
            "op": "mul", "args": ["amplitude", "cos_theta"]}]},
        "hypothesis": "angular backend integration test",
        "bounds": {"amplitude": [-1, 1]},
    }
    registry.register_candidate(candidate, phase="symbolic")
    persisted = persist_candidate_artifacts(candidate, BASELINE, REAL_PROFILE, root=ROOT,
                                            store=store, registry=registry)
    root3 = 3**0.5
    positions = [[15, 15, 15], [18, 15, 15], [13.5, 15 + 1.5 * root3, 15]]
    with (ClusterProbe(ROOT, REAL_PROFILE, positions, 30) as baseline_probe,
          ClusterProbe(ROOT, persisted["execution_profile"], positions, 30) as symbolic_probe):
        baseline_state = baseline_probe.evaluate(positions)
        symbolic_state = symbolic_probe.evaluate(positions)
    radius, cutoff, cosine, amplitude = 3.0, BASELINE["angular_cutoff_A"], -0.5, 0.5
    switch = 1 - radius**2 / cutoff**2
    polynomial = sum(value * switch**degree for degree, value in enumerate(
        BASELINE["angular_weight"]["coefficients_ascending"]))
    weight = switch**3 * polynomial**2
    expected_energy = amplitude * weight**2 * cosine
    assert symbolic_state.energy_kj_mol - baseline_state.energy_kj_mol == pytest.approx(expected_energy, abs=2e-11)


@pytest.mark.skipif(not (ROOT / "build/cg_joint_symbolic_v1.so").is_file(),
                    reason="symbolic LAMMPS plugin is not built")
def test_symbolic_plugin_rejects_malformed_bytecode_at_load(tmp_path):
    candidate = {
        "parent_id": "c34", "coefficients": {"amplitude": 0.5},
        "symbolic_form": {"op": "add", "args": ["baseline", {
            "op": "mul", "args": ["amplitude", "r"]}]},
        "hypothesis": "malformed bytecode load test",
        "bounds": {"amplitude": [-1, 1]},
    }
    lines = materialize_candidate(candidate, BASELINE)["parameter_bytes"].decode().splitlines()
    lines[-1] = "99 0"
    parameter_path = tmp_path / "malformed.params"
    parameter_path.write_text("\n".join(lines) + "\n")
    profile = copy.deepcopy(REAL_PROFILE)
    profile["model"].update({
        "plugin": "build/cg_joint_symbolic_v1.so",
        "pair_style": "cg/joint/symbolic",
        "parameter_file": str(parameter_path),
    })
    with pytest.raises(Exception, match="Unknown symbolic bytecode opcode"):
        ClusterProbe(ROOT, profile, [[13.5, 15, 15], [16.5, 15, 15]], 30)
