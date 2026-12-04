from pathlib import Path

import pytest

from waterpot.schemas import validate_record
from waterpot.store import Store


def test_artifact_dedup_and_cap(tmp_path):
    source = tmp_path / "evidence.dat"
    source.write_bytes(b"evidence")
    store = Store(tmp_path / "store", cap_bytes=16)
    first = store.add_artifact(source)
    second = store.add_artifact(source)
    assert first["sha256"] == second["sha256"]
    assert first["reused"] is False
    assert second["reused"] is True
    assert store.usage_bytes() == 8
    too_large = tmp_path / "large.dat"
    too_large.write_bytes(b"x" * 9)
    with pytest.raises(RuntimeError, match="cap"):
        store.add_artifact(too_large)


def test_run_dedup_and_independent_replica(tmp_path):
    store = Store(tmp_path / "store")
    record = {"schema_version": 1, "kind": "run", "id": "run-a", "status": "planned", "model": "c34", "seed": 1}
    validate_record(record)
    assert store.register_run(record) == ("run-a", False)
    same = dict(record, id="run-b")
    assert store.register_run(same) == ("run-a", True)
    assert store.register_run(same, independent=1) == ("run-b", False)
    assert store.get_run("run-a")["seed"] == 1
    failed = store.update_run("run-a", "failed", failure="unstable temperature")
    assert failed["failure"] == "unstable temperature"
    resumed = store.update_run("run-a", "running", checkpoint_sha256="a" * 64)
    assert resumed["checkpoint_sha256"] == "a" * 64
    with pytest.raises(ValueError, match="uncertainty"):
        store.record_metric("run-a", "pressure", 1.0, "bar", uncertainty=None, ess=10, analysis_revision="test")



def test_schema_rejects_bad_hash_and_status():
    with pytest.raises(ValueError):
        validate_record({"schema_version": 1, "kind": "artifact", "id": "x", "sha256": "bad"})
    with pytest.raises(ValueError):
        validate_record({"schema_version": 1, "kind": "run", "id": "x", "status": "magic"})


def test_store_reserves_filesystem_headroom(tmp_path, monkeypatch):
    store = Store(tmp_path / "store", cap_bytes=10_000, filesystem_headroom_bytes=1_000)
    monkeypatch.setattr("waterpot.store.shutil.disk_usage",
                        lambda path: type("Usage", (), {"free": 1_500})())
    store.preflight(500)
    with pytest.raises(RuntimeError, match="filesystem headroom"):
        store.preflight(501)


def test_usage_tolerates_atomic_partial_rename(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.objects.mkdir(parents=True)
    stable = store.objects / "stable"
    stable.write_bytes(b"1234")
    transient = store.objects / "moving.partial"
    transient.write_bytes(b"12345678")
    original = Path.stat

    def racing_stat(path, *args, **kwargs):
        if path == transient:
            raise FileNotFoundError(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", racing_stat)
    assert store.usage_bytes() == 4


def test_checkpoint_state_is_not_part_of_request_identity():
    record = {"schema_version": 1, "kind": "run", "id": "run-a",
              "status": "planned", "model": "c34", "seed": 1}
    completed = {**record, "status": "complete", "checkpoint_sha256": "a" * 64}
    assert Store.request_hash(record) == Store.request_hash(completed)
