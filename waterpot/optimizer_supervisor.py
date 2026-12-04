"""Bounded unattended execution for the deterministic c35 coefficient optimizer."""
from __future__ import annotations

import fcntl
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Mapping

from .numerical_optimizer import OptimizerCampaign
from .optimization import OptimizationRegistry, SearchController
from .optimization_launch import OptimizationEvaluatorWorker
from .store import Store


class InitialPopulationSupervisor:
    """Keep <=4 coefficient workers occupied and stop before DE generation one."""
    def __init__(self, registry: OptimizationRegistry, store: Store, *, root: Path,
                 campaign_id: str, baseline: Mapping[str, object], maximum_workers: int = 4,
                 worker_factory: Callable[..., object] = OptimizationEvaluatorWorker):
        if maximum_workers < 1 or maximum_workers > 4:
            raise ValueError("c35 supervisor requires one to four workers")
        self.registry, self.store, self.root = registry, store, Path(root)
        self.campaign_id, self.baseline = campaign_id, dict(baseline)
        self.maximum_workers, self.worker_factory = maximum_workers, worker_factory
        self.controller = SearchController(registry)
        self.lock_path = registry.path.parent / f"optimizer-{campaign_id}.lock"

    def progress(self) -> dict:
        state = OptimizerCampaign(self.registry, self.campaign_id).state()
        population = [entry for search in state["searches"] for entry in search["population"]]
        counts = {status: sum(entry["status"] == status for entry in population)
                  for status in ("planned", "asked", "complete")}
        with self.registry.connect() as db:
            evaluations = [dict(row) for row in db.execute(
                "SELECT tier,status,COUNT(*) AS count,"
                "SUM(reserved_ps) AS reserved_ps,SUM(COALESCE(used_ps,0)) AS used_ps "
                "FROM evaluations WHERE phase='coefficients' GROUP BY tier,status ORDER BY tier,status")]
        nm = state.get("nelder_mead")
        nm_progress = None
        if nm is not None:
            entries = nm.get("simplex", []) + nm.get("pending", [])
            nm_progress = {
                "iteration": nm["iteration"], "stage": nm["stage"],
                "planned": sum(item["status"] == "planned" for item in entries),
                "asked": sum(item["status"] == "asked" for item in entries),
                "complete": sum(item["status"] == "complete" for item in entries),
            }
        return {"population_total": len(population), "population": counts,
                "nelder_mead": nm_progress,
                "completed_evaluations": state["completed_evaluations"],
                "evaluations": evaluations, "artifact_usage_bytes": self.store.usage_bytes()}

    def _queued(self, tier: str) -> int:
        with self.registry.connect() as db:
            return db.execute(
                "SELECT COUNT(*) FROM evaluations WHERE phase='coefficients' AND tier=? AND status='queued'",
                (tier,)).fetchone()[0]

    def _drain_one_wave(self, tier: str, cycle: int) -> list[dict]:
        count = min(self.maximum_workers, self._queued(tier))
        if count == 0:
            return []

        def run(slot: int):
            worker = self.worker_factory(
                self.registry, self.store, root=self.root,
                worker_id=f"initial-population-{cycle}-{tier}-{slot}", baseline=self.baseline)
            return worker.run_next(tier, phase="coefficients")

        with ThreadPoolExecutor(max_workers=count) as pool:
            return [result for result in pool.map(run, range(count)) if result is not None]

    def _run_locked(self, maximum_cycles: int) -> dict:
        campaign = OptimizerCampaign(self.registry, self.campaign_id)
        for cycle in range(1, maximum_cycles + 1):
            if self.store.usage_bytes() > self.store.cap_bytes:
                raise RuntimeError("artifact cap exceeded before supervisor cycle")
            transition = campaign.step(self.controller, stop_after_initial_population=True)
            if transition["status"] == "initial-population-complete":
                return {"status": "initial-population-complete", "cycles": cycle,
                        "campaign_id": self.campaign_id, "progress": self.progress()}
            if transition["status"] in {"audit-required", "complete"}:
                return {"status": transition["status"], "cycles": cycle,
                        "campaign_id": self.campaign_id, "transition": transition,
                        "progress": self.progress()}
            tier_0 = self._drain_one_wave("0", cycle)
            tier_a = self._drain_one_wave("A", cycle)
            if not transition.get("submitted") and not tier_0 and not tier_a:
                raise RuntimeError("supervisor made no progress with an incomplete initial population")
        raise RuntimeError("supervisor maximum cycle count reached")

    def run(self, *, maximum_cycles: int = 1000) -> dict:
        if maximum_cycles < 1:
            raise ValueError("maximum_cycles must be positive")
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("another optimizer supervisor holds the campaign lock") from exc
            try:
                return self._run_locked(maximum_cycles)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


class DifferentialEvolutionGenerationSupervisor(InitialPopulationSupervisor):
    """Run through one requested DE generation and stop before the next."""
    def __init__(self, *args, target_generation: int, **kwargs):
        if target_generation < 1:
            raise ValueError("target_generation must be positive")
        super().__init__(*args, **kwargs)
        self.target_generation = target_generation

    def _run_locked(self, maximum_cycles: int) -> dict:
        campaign = OptimizerCampaign(self.registry, self.campaign_id)
        checkpoint = f"de-generation-{self.target_generation}-complete"
        for cycle in range(1, maximum_cycles + 1):
            if self.store.usage_bytes() > self.store.cap_bytes:
                raise RuntimeError("artifact cap exceeded before supervisor cycle")
            transition = campaign.step(
                self.controller, stop_after_de_generation=self.target_generation)
            if transition["status"] == checkpoint:
                return {"status": checkpoint, "cycles": cycle,
                        "campaign_id": self.campaign_id, "progress": self.progress(),
                        "promotions": transition.get("promotions", [])}
            if transition["status"] in {"audit-required", "complete"}:
                return {"status": transition["status"], "cycles": cycle,
                        "campaign_id": self.campaign_id, "transition": transition,
                        "progress": self.progress()}
            tier_0 = self._drain_one_wave("0", cycle)
            tier_a = self._drain_one_wave("A", cycle)
            if not transition.get("submitted") and not tier_0 and not tier_a:
                raise RuntimeError("supervisor made no progress before the DE generation checkpoint")
        raise RuntimeError("supervisor maximum cycle count reached")


class NelderMeadSupervisor(InitialPopulationSupervisor):
    """Run the frozen local refinement until its deterministic stopping rule."""
    def _run_locked(self, maximum_cycles: int) -> dict:
        campaign = OptimizerCampaign(self.registry, self.campaign_id)
        for cycle in range(1, maximum_cycles + 1):
            if self.store.usage_bytes() > self.store.cap_bytes:
                raise RuntimeError("artifact cap exceeded before supervisor cycle")
            transition = campaign.step(self.controller)
            if transition["status"] == "complete":
                state = campaign.state()
                return {"status": "nelder-mead-complete", "cycles": cycle,
                        "campaign_id": self.campaign_id,
                        "result": state.get("result"), "progress": self.progress()}
            if transition["status"] == "audit-required":
                return {"status": "audit-required", "cycles": cycle,
                        "campaign_id": self.campaign_id, "transition": transition,
                        "progress": self.progress()}
            tier_0 = self._drain_one_wave("0", cycle)
            tier_a = self._drain_one_wave("A", cycle)
            if not transition.get("submitted") and not tier_0 and not tier_a:
                raise RuntimeError("supervisor made no progress before Nelder-Mead completion")
        raise RuntimeError("supervisor maximum cycle count reached")
