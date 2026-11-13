import json
from pathlib import Path

from waterpot.cli import main


def test_cli_plans_and_report(tmp_path):
    eos = tmp_path / "eos.json"
    assert main(["audit", "eos", "--output", str(eos)]) == 0
    assert json.loads(eos.read_text())["job_count"] == 29
    convergence = tmp_path / "convergence.json"
    assert main(["audit", "convergence", "--output", str(convergence)]) == 0
    assert json.loads(convergence.read_text())["job_count"] == 68
    benchmark = tmp_path / "benchmark.json"
    assert main(["benchmark", "cpu", "--output", str(benchmark)]) == 0
    assert json.loads(benchmark.read_text())["job_count"] == 63
    report = tmp_path / "report.md"
    assert main(["report", "baseline-v0", "--output", str(report)]) == 0
    assert "**Repair**" in report.read_text()


def test_store_status_cli(tmp_path, capsys):
    assert main(["store", "status", "--store", str(tmp_path / "store")]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["usage_bytes"] == 0
    assert result["cap_bytes"] == 25 * 1024**3
