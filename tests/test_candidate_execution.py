import json
from pathlib import Path

import pytest

from waterpot.candidate_execution import persist_candidate_artifacts
from waterpot.optimization import OptimizationRegistry
from waterpot.store import Store


ROOT = Path(__file__).parents[1]
BASELINE = json.loads((ROOT / "frozen-c34.json").read_text())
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
