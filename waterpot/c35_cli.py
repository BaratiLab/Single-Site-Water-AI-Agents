"""Operational CLI for c35 launch calibration, dry runs, preflight, and evaluator workers."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .optimization import OptimizationRegistry, SearchController
from .optimization_launch import (OptimizationEvaluatorWorker, calibrate_c34_tier_a,
                                  calibrated_baseline, end_to_end_mock_dry_run,
                                  launch_preflight)
from .optimizer_supervisor import (DifferentialEvolutionGenerationSupervisor,
                                   InitialPopulationSupervisor, NelderMeadSupervisor)
from .sensitivity_workflow import SensitivityCoefficientWorkflow
from .store import Store, sha256_file


ROOT = Path(__file__).resolve().parents[1]


def _emit(value: object, output: Path | None = None) -> None:
    rendered = json.dumps(value, indent=2, sort_keys=True) + "\n"
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered)
    else:
        sys.stdout.write(rendered)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="python -m waterpot.c35_cli")
    result.add_argument("--root", type=Path, default=ROOT)
    result.add_argument("--store", type=Path, default=ROOT / ".waterpot/c35")
    sub = result.add_subparsers(dest="command", required=True)
    dry = sub.add_parser("dry-run")
    dry.add_argument("--work-root", type=Path)
    dry.add_argument("--output", type=Path)
    calibrate = sub.add_parser("calibrate-c34")
    calibrate.add_argument("--output", type=Path)
    preflight = sub.add_parser("preflight")
    preflight.add_argument("--dry-report", type=Path, required=True)
    preflight.add_argument("--output", type=Path)
    worker = sub.add_parser("worker-once")
    worker.add_argument("--tier", choices=["0", "A"], required=True)
    worker.add_argument("--worker-id", required=True)
    worker.add_argument("--output", type=Path)
    sensitivity_start = sub.add_parser("sensitivity-start")
    sensitivity_start.add_argument("--handoff", choices=["pause", "continue"], default="pause")
    sensitivity_start.add_argument("--output", type=Path)
    sensitivity_step = sub.add_parser("sensitivity-step")
    sensitivity_step.add_argument("workflow")
    sensitivity_step.add_argument("--output", type=Path)
    sensitivity_continue = sub.add_parser("sensitivity-continue")
    sensitivity_continue.add_argument("workflow")
    sensitivity_continue.add_argument("--output", type=Path)
    supervise = sub.add_parser("optimizer-supervise")
    supervise.add_argument("campaign")
    supervise.add_argument("--until", choices=["initial-population", "de-generation", "nelder-mead"],
                           default="initial-population")
    supervise.add_argument("--generation", type=int)
    supervise.add_argument("--max-workers", type=int, default=4)
    supervise.add_argument("--maximum-cycles", type=int, default=1000)
    supervise.add_argument("--output", type=Path)
    sub.add_parser("status")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    root, campaign_root = args.root.resolve(), args.store.resolve()
    registry, store = OptimizationRegistry(campaign_root / "optimization"), Store(campaign_root / "artifacts")
    if args.command == "dry-run":
        report = end_to_end_mock_dry_run(root=root, work_root=args.work_root or campaign_root / "dry-run")
        _emit(report, args.output)
        return report["status"] != "passed"
    if args.command == "calibrate-c34":
        result = calibrate_c34_tier_a(root=root, registry=registry, store=store)
        _emit(result, args.output)
        return result["status"] not in {"calibrated", "reused"}
    if args.command == "preflight":
        report = launch_preflight(root=root, registry=registry, store=store,
                                  dry_run_report=json.loads(args.dry_report.read_text()))
        _emit(report, args.output)
        return report["status"] == "blocked"
    if args.command == "worker-once":
        baseline = calibrated_baseline(registry)
        if baseline is None:
            _emit({"status": "blocked", "reason": "run calibrate-c34 first"}, args.output)
            return 2
        worker = OptimizationEvaluatorWorker(registry, store, root=root,
                                             worker_id=args.worker_id, baseline=baseline)
        result = worker.run_next(args.tier)
        _emit(result or {"status": "idle", "tier": args.tier}, args.output)
        return 0
    if args.command == "sensitivity-start":
        baseline = calibrated_baseline(registry)
        if baseline is None:
            _emit({"status": "blocked", "reason": "run calibrate-c34 first"}, args.output)
            return 2
        with registry.connect() as db:
            row = db.execute(
                "SELECT record_json FROM evaluations WHERE candidate_id=? AND tier='A' AND generation=0 "
                "AND status='passed' ORDER BY created_at LIMIT 1", (baseline["candidate_id"],)).fetchone()
        if row is None:
            _emit({"status": "blocked", "reason": "signed c34 Tier A reference is missing"}, args.output)
            return 2
        reference = json.loads(row[0])["metrics"]["values"]
        workflow = SensitivityCoefficientWorkflow.create(
            registry, SearchController(registry),
            configuration_sha256=sha256_file(root / "frozen_start512.data"),
            sentinel_candidate_id=baseline["candidate_id"], sentinel_reference=reference,
            handoff=args.handoff)
        _emit(workflow.report(), args.output)
        return 0
    if args.command == "sensitivity-step":
        workflow = SensitivityCoefficientWorkflow(registry, args.workflow)
        result = workflow.advance()
        _emit({"transition": result, "report": workflow.report()}, args.output)
        return result.get("status") == "audit-required"
    if args.command == "sensitivity-continue":
        workflow = SensitivityCoefficientWorkflow(registry, args.workflow)
        result = workflow.continue_coefficients()
        _emit(result, args.output)
        return 0
    if args.command == "optimizer-supervise":
        baseline = calibrated_baseline(registry)
        if baseline is None:
            _emit({"status": "blocked", "reason": "run calibrate-c34 first"}, args.output)
            return 2
        common = {"root": root, "campaign_id": args.campaign,
                  "baseline": baseline, "maximum_workers": args.max_workers}
        if args.until == "de-generation":
            if args.generation is None:
                _emit({"status": "blocked", "reason": "--generation is required"}, args.output)
                return 2
            supervisor = DifferentialEvolutionGenerationSupervisor(
                registry, store, target_generation=args.generation, **common)
        elif args.until == "nelder-mead":
            supervisor = NelderMeadSupervisor(registry, store, **common)
        else:
            supervisor = InitialPopulationSupervisor(registry, store, **common)
        result = supervisor.run(maximum_cycles=args.maximum_cycles)
        _emit(result, args.output)
        expected = ("initial-population-complete" if args.until == "initial-population"
                    else "nelder-mead-complete" if args.until == "nelder-mead"
                    else f"de-generation-{args.generation}-complete")
        return result["status"] != expected
    baseline = calibrated_baseline(registry)
    _emit({"status": "initialized", "controller": registry.report(),
           "c34_tier_a_baseline": baseline is not None,
           "artifact_usage_bytes": store.usage_bytes(), "artifact_cap_bytes": store.cap_bytes})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
