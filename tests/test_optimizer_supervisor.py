import json
from pathlib import Path

from waterpot.numerical_optimizer import OptimizerCampaign
from waterpot.optimization import OptimizationRegistry, SearchController, TIER_0_CHECKS
from waterpot.optimizer_supervisor import (DifferentialEvolutionGenerationSupervisor,
                                           InitialPopulationSupervisor, NelderMeadSupervisor)
from waterpot.store import Store

from test_numerical_optimizer import campaign_setup


class MockWorker:
    maximum_active = 0
    active = 0

    def __init__(self, registry, store, *, root, worker_id, baseline):
        self.registry, self.controller, self.worker_id = registry, SearchController(registry), worker_id

    def run_next(self, tier, *, phase=None):
        claim = self.registry.claim_evaluation(tier, self.worker_id, phase=phase)
        if claim is None:
            return None
        try:
            type(self).active += 1
            type(self).maximum_active = max(type(self).maximum_active, type(self).active)
            if tier == "0":
                return self.controller.record_tier_0(
                    claim["id"], {name: True for name in TIER_0_CHECKS}, evaluator="mock-supervisor")
            metrics = {"central_pressure_abs_error_bar": 20.0,
                       "pressure_screen_relative_to_c34": 1.0,
                       "cohesion_relative_error": .01, "rdf_rmse": .1,
                       "nve_range_kj_mol_bead": .001, "minimum_pair_distance_A": 2.0,
                       "temperature_K": 298.15, "safety_failure": False,
                       "dangerous_neighbor_build": False}
            return self.controller.record_tier_a(
                claim["id"], metrics, used_ps=95, evaluator="mock-supervisor")
        finally:
            type(self).active -= 1
            self.registry.release_evaluation_claim(claim["id"], self.worker_id)


def test_supervisor_completes_initial_populations_and_stops_before_trials(tmp_path):
    registry, _, _, campaign = campaign_setup(tmp_path)
    store = Store(tmp_path / "store")
    supervisor = InitialPopulationSupervisor(
        registry, store, root=Path(__file__).parents[1], campaign_id=campaign.id,
        baseline={}, maximum_workers=4, worker_factory=MockWorker)
    result = supervisor.run(maximum_cycles=100)
    assert result["status"] == "initial-population-complete"
    assert result["progress"]["population"] == {"planned": 0, "asked": 0, "complete": 48}
    state = campaign.state()
    assert all(search["generation"] == 0 and search["trials"] is None for search in state["searches"])
    assert not any(item["context"].get("phase") == "de-trial"
                   for search in state["searches"] for item in search["population"])
    assert supervisor.run(maximum_cycles=1)["status"] == "initial-population-complete"


def test_phase_filtered_claim_does_not_take_sensitivity_work(tmp_path):
    registry = OptimizationRegistry(tmp_path / "optimization")
    controller = SearchController(registry)
    coefficient, _ = controller.submit_candidate({"parent_id": "c34", "coefficients": {"K1": -.1},
                                                   "symbolic_form": "c34", "hypothesis": "coefficient",
                                                   "bounds": {"K1": [-.3, .1]}}, phase="coefficients")
    sensitivity, _ = controller.submit_candidate({"parent_id": "c34", "coefficients": {"K1": -.2},
                                                   "symbolic_form": "c34", "hypothesis": "sensitivity",
                                                   "bounds": {"K1": [-.3, .1]}}, phase="sensitivity")
    claim = registry.claim_evaluation("0", "filtered", phase="coefficients")
    assert claim["candidate_id"] == coefficient
    registry.release_evaluation_claim(claim["id"], "filtered")
    with registry.connect() as db:
        assert db.execute("SELECT status FROM evaluations WHERE candidate_id=? AND tier='0'",
                          (sensitivity,)).fetchone()[0] == "queued"


def test_generation_supervisor_stops_before_next_generation(tmp_path):
    registry, _, _, campaign = campaign_setup(tmp_path)
    store = Store(tmp_path / "store")
    common = {"root": Path(__file__).parents[1], "campaign_id": campaign.id,
              "baseline": {}, "maximum_workers": 4, "worker_factory": MockWorker}
    InitialPopulationSupervisor(registry, store, **common).run(maximum_cycles=100)
    result = DifferentialEvolutionGenerationSupervisor(
        registry, store, target_generation=1, **common).run(maximum_cycles=100)
    assert result["status"] == "de-generation-1-complete"
    state = campaign.state()
    assert all(search["generation"] == 1 and search["trials"] is None
               for search in state["searches"])
    assert len(state["generation_history"]) == 3
    assert not any(item["context"].get("generation") == 2
                   for search in state["searches"] for item in search["population"])


def test_nelder_mead_supervisor_reaches_deterministic_completion(tmp_path):
    registry, _, _, campaign = campaign_setup(tmp_path)
    store = Store(tmp_path / "store")
    common = {"root": Path(__file__).parents[1], "campaign_id": campaign.id,
              "baseline": {}, "maximum_workers": 4, "worker_factory": MockWorker}
    InitialPopulationSupervisor(registry, store, **common).run(maximum_cycles=100)
    row, state = campaign._row(), campaign.state()
    for search in state["searches"]:
        search["generation"], search["complete"], search["trials"] = 10, True, None
    state["phase"] = "de"
    campaign._save(state, row["status"], "test-fast-forward", {})
    result = NelderMeadSupervisor(registry, store, **common).run(maximum_cycles=1000)
    assert result["status"] == "nelder-mead-complete"
    assert result["result"]["fitness"] < 1_000_000
    assert campaign.state()["phase"] == "complete"
