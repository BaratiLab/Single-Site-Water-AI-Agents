import json
from pathlib import Path
from types import SimpleNamespace

from waterpot.campaigns import eos_plan
import pytest

from waterpot.execution import (_container_parity_pilot, PILOT_NAMES,
                                qualification_complete, waive_qualification_pilot)
from waterpot.store import Store


ROOT = Path(__file__).parents[1]


def test_unavailable_docker_daemon_is_recorded_without_bypass(tmp_path, monkeypatch):
    def unavailable(*args, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="permission denied on docker.sock")

    monkeypatch.setattr("waterpot.execution.subprocess.run", unavailable)
    base = eos_plan(json.loads((ROOT / "protocols/eos-v2.json").read_text()))[4]
    store = Store(tmp_path / "store")
    result = _container_parity_pilot(store, ROOT, base)
    assert result["status"] == "planned"
    assert result["failure_class"] == "docker-daemon-unavailable"
    record = store.get_run("pilot-conda-container-parity")
    assert record["status"] == "planned"
    assert record["failure"] == "docker-daemon-unavailable"


def test_only_infrastructure_pilots_can_be_explicitly_waived(tmp_path):
    store = Store(tmp_path / "store")
    for index, name in enumerate(PILOT_NAMES):
        store.register_run({"schema_version": 1, "kind": "run", "id": f"pilot-{index}",
                            "status": "planned", "qualification_pilot": True,
                            "pilot_name": name})
        if name not in {"conda-container-parity", "exclusive-512-benchmark-pair"}:
            store.update_run(f"pilot-{index}", "complete")
    for index in range(2):
        store.register_run({"schema_version": 1, "kind": "run", "id": f"feas-{index}",
                            "status": "complete", "stage": "feasibility"}, independent=index)
    waive_qualification_pilot(store, "conda-container-parity", reason="daemon unavailable")
    waive_qualification_pilot(store, "exclusive-512-benchmark-pair", reason="shared host")
    assert qualification_complete(store)
    assert store.get_run("pilot-conda-container-parity")["waiver"]["evidence"] == "not-collected"
    with pytest.raises(ValueError, match="not waivable"):
        waive_qualification_pilot(store, "c34-short-nvt", reason="no")
