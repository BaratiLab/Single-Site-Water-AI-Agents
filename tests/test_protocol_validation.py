import json
from pathlib import Path

import pytest

from waterpot.schemas import validate_protocol
from waterpot.store import sha256_file
from waterpot.cli import main

ROOT = Path(__file__).parents[1]


def protocol(name):
    return json.loads((ROOT / "protocols" / name).read_text())


@pytest.mark.parametrize("name,kind", [
    ("eos-v2.json", "eos"),
    ("convergence-v2.json", "convergence"),
    ("benchmark-v2.json", "benchmark")
])
def test_v2_protocols_validate(name, kind):
    assert validate_protocol(protocol(name), kind)["protocol_version"] == 2


def test_eos_rejects_central_state_outside_grid():
    config = protocol("eos-v2.json")
    config["central_state"]["temperature_K"] = 300.0
    with pytest.raises(ValueError, match="central EOS"):
        validate_protocol(config, "eos")


def test_convergence_rejects_missing_rdf_size():
    config = protocol("convergence-v2.json")
    config["rdf"]["sites"] = [512]
    with pytest.raises(ValueError, match="RDF"):
        validate_protocol(config, "convergence")


def test_convergence_rejects_incorrect_replication_factor():
    config = protocol("convergence-v2.json")
    config["initial_configuration"]["replication_factors"]["4096"] = [1, 1, 1]
    with pytest.raises(ValueError, match="4096"):
        validate_protocol(config, "convergence")


def test_convergence_rejects_unbounded_feasibility_check():
    config = protocol("convergence-v2.json")
    config["feasibility"]["maximum_wall_seconds"] = 0
    with pytest.raises(ValueError, match="wall-time and memory"):
        validate_protocol(config, "convergence")


def test_benchmark_rejects_measured_output():
    config = protocol("benchmark-v2.json")
    config["execution"]["output"]["periodic_thermo"] = True
    with pytest.raises(ValueError, match="output"):
        validate_protocol(config, "benchmark")


def test_benchmark_rejects_ambiguous_timed_ensemble():
    config = protocol("benchmark-v2.json")
    config["execution"]["integration"]["measurement"]["ensemble"] = "nvt"
    with pytest.raises(ValueError, match="timed NVE"):
        validate_protocol(config, "benchmark")


def test_benchmark_rejects_unpaired_velocities():
    config = protocol("benchmark-v2.json")
    config["initial_configuration"]["velocity_policy"] = "independent-model-seeds"
    with pytest.raises(ValueError, match="paired across models"):
        validate_protocol(config, "benchmark")


def test_benchmark_rejects_nonconcrete_large_size_gate():
    config = protocol("benchmark-v2.json")
    config["large_size_gate"]["requires_job_ids"] = []
    with pytest.raises(ValueError, match="concrete convergence"):
        validate_protocol(config, "benchmark")


def test_frozen_protocol_hashes_counts_and_expansions(tmp_path):
    manifest = json.loads((ROOT / "provenance/protocol-freeze-v2.json").read_text())
    assert manifest["execution_status"] == "not-run"
    assert {entry["job_count"] for entry in manifest["protocols"].values()} == {29, 63, 68}
    for relative, entry in manifest["protocols"].items():
        assert sha256_file(ROOT / relative) == entry["sha256"]
    commands = {
        "protocols/eos-v2.json": ["audit", "eos"],
        "protocols/convergence-v2.json": ["audit", "convergence"],
        "protocols/benchmark-v2.json": ["benchmark", "cpu"]
    }
    for relative, command in commands.items():
        output = tmp_path / (Path(relative).stem + "-plan.json")
        assert main([*command, "--output", str(output)]) == 0
        assert sha256_file(output) == manifest["protocols"][relative]["expanded_plan_sha256"]
