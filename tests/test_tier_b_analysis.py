import json
import os
from pathlib import Path

import numpy as np
import pytest

from waterpot.store import Store
from waterpot.tier_b import load_tier_b_protocol
from waterpot.tier_b_analysis import (_structure_observables, _trajectory_frames,
                                      analyze_tier_b_job,
                                      load_tier_b_analysis_protocol)
from waterpot.tier_b_execution import (register_tier_b_execution_plan,
                                       register_tier_b_extension_plan, run_tier_b_job,
                                       tier_b_execution_plan, tier_b_extension_plan)


ROOT = Path(__file__).parents[1]
PROFILE = json.loads((ROOT / "protocols/execution-c34-v1.json").read_text())


class AnalysisBackend:
    def __init__(self, root, work):
        self.work = Path(work)

    def run(self, job, *, checkpoint=None):
        start = int(Path(checkpoint).read_text()) if checkpoint else 0
        target = int(job["production_ps"] * 1000 / job["timestep_fs"])
        interval = int(job["thermo_interval_steps"])
        thermo = self.work / f"thermo-{start + 1:09d}-{target:09d}.jsonl"
        with thermo.open("w") as stream:
            for step in range(start + interval, target + 1, interval):
                pressure = 4.0 if (step // interval) % 2 else 6.0
                stream.write(json.dumps({"step": step, "temperature_K": job["temperature_K"],
                                         "pressure_bar": pressure,
                                         "potential_energy_kcal_mol": -1000.0,
                                         "volume_A3": 15360.0}, sort_keys=True) + "\n")
        checkpoint_path = self.work / f"checkpoint-{target}.restart"
        checkpoint_path.write_text(str(target))
        (self.work / "lammps.log").write_text("Dangerous builds = 0\n")
        return {"start_step": start, "steps": target, "finite_state": True,
                "dangerous_neighbor_builds": 0, "temperature_K": job["temperature_K"],
                "pressure_bar": 5.0, "potential_energy_kcal_mol": -1000.0,
                "checkpoint": str(checkpoint_path)}

    def close(self):
        pass


def _core():
    return min(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else 0


def _complete_job(tmp_path, purpose):
    store = Store(tmp_path / "store")
    plan = tier_b_execution_plan("evaluation", "candidate", PROFILE)
    register_tier_b_execution_plan(store, plan)
    job = next(item for item in plan["jobs"] if item["purpose"] == purpose)
    result = run_tier_b_job(
        store, job["id"], ROOT, core=_core(), backend_factory=AnalysisBackend,
        preflight=lambda *args, **kwargs: {"test": True},
        environment_provider=lambda root: {"test": True})
    assert result["status"] == "complete"
    return store, job


def test_eos_analysis_is_deterministic_correlated_and_content_addressed(tmp_path):
    store, job = _complete_job(tmp_path, "eos")
    first = analyze_tier_b_job(store, job["id"], ROOT)
    second = analyze_tier_b_job(store, job["id"], ROOT)
    pressure = first["analysis"]["observables"]["pressure"]
    assert pressure["mean"] == pytest.approx(5.0)
    assert pressure["raw_samples"] == 2000
    assert pressure["analysis_blocks"] == 200
    assert 0 < pressure["effective_sample_size"] <= 200
    assert first["analysis"] == second["analysis"]
    assert first["artifact"]["sha256"] == second["artifact"]["sha256"]
    assert second["artifact"]["reused"] is True
    assert len(store.artifacts_for_run(job["id"], "tier-b-analysis")) == 1


def test_npt_volume_is_converted_to_mass_density(tmp_path):
    store, job = _complete_job(tmp_path, "density")
    result = analyze_tier_b_job(store, job["id"], ROOT)["analysis"]
    expected = 512 * 18.01528 / 6.02214076e23 / (15360.0e-24)
    density = result["observables"]["density"]
    assert density["mean"] == pytest.approx(expected)
    assert density["standard_error"] == 0.0


def test_conflicting_thermo_evidence_is_rejected(tmp_path):
    store, job = _complete_job(tmp_path, "eos")
    conflict = tmp_path / "conflicting.jsonl"
    conflict.write_text(json.dumps({"step": 100, "temperature_K": 298.15,
                                    "pressure_bar": 999.0,
                                    "potential_energy_kcal_mol": -1000.0,
                                    "volume_A3": 15360.0}) + "\n")
    artifact = store.add_artifact(conflict)
    store.attach_artifact(job["id"], artifact["sha256"], "thermo-chunk")
    with pytest.raises(ValueError, match="conflicting thermodynamic evidence"):
        analyze_tier_b_job(store, job["id"], ROOT)


def test_extension_job_resumes_parent_and_analyzes_the_full_chain(tmp_path):
    store, initial = _complete_job(tmp_path, "eos")
    analyze_tier_b_job(store, initial["id"], ROOT)
    action = {"job_id": initial["logical_job_id"], "group_id": initial["group_id"],
              "action": "extend", "production_ps": 200.0, "reserve_ps": 200.0,
              "from_production_ps": 200.0, "target_production_ps": 400.0}
    plan = tier_b_extension_plan(
        "evaluation", "candidate", {initial["logical_job_id"]: initial}, [action])
    register_tier_b_extension_plan(store, plan)
    extension = plan["jobs"][0]
    extension = plan["jobs"][0]
    execution = run_tier_b_job(
        store, extension["id"], ROOT, core=_core(), backend_factory=AnalysisBackend,
        preflight=lambda *args, **kwargs: {"test": True},
        environment_provider=lambda root: {"test": True})
    assert execution["md_accounting"]["attempt_equilibration_ps"] == 0.0
    assert execution["md_accounting"]["attempt_production_ps"] == 200.0
    result = analyze_tier_b_job(store, extension["id"], ROOT)["analysis"]
    assert result["production_ps"] == 400.0
    assert result["integrated_ps"] == 500.0
    assert result["observables"]["pressure"]["raw_samples"] == 4000
    assert len(result["input_artifact_sha256"]) == 3  # result plus two thermo chunks


def test_trajectory_parser_sorts_atoms_and_reads_orthogonal_box(tmp_path):
    trajectory = tmp_path / "frame.lammpstrj"
    trajectory.write_text(
        "ITEM: TIMESTEP\n1000\nITEM: NUMBER OF ATOMS\n5\n"
        "ITEM: BOX BOUNDS pp pp pp\n0 10\n0 10\n0 10\n"
        "ITEM: ATOMS id type x y z\n"
        "5 1 5 5 5\n1 1 1 1 1\n3 1 3 3 3\n2 1 2 2 2\n4 1 4 4 4\n")
    [(step, coordinates, box)] = list(_trajectory_frames(trajectory))
    assert step == 1000
    assert coordinates[:, 0].tolist() == [1, 2, 3, 4, 5]
    assert box.tolist() == [10, 10, 10]


def test_structural_observables_are_finite_and_reproducible():
    rng = np.random.default_rng(35295)
    base = rng.uniform(0.0, 12.0, size=(16, 3))
    frames = [np.mod(base + 0.01 * index, 12.0) for index in range(4)]
    boxes = [np.asarray([12.0, 12.0, 12.0])] * 4
    analysis = load_tier_b_analysis_protocol()
    scientific = load_tier_b_protocol()
    first = _structure_observables(frames, boxes, scientific, analysis, ROOT)
    second = _structure_observables(frames, boxes, scientific, analysis, ROOT)
    assert first == second
    for name in ("rdf_rmse", "coordination", "tetrahedral_order"):
        assert np.isfinite(first[name]["mean"])
        assert np.isfinite(first[name]["standard_error"])
