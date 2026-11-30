import json

import pytest

from integrations.mining import process_lock
from integrations.mining.adapters.cpuminer_opt import CpuMinerOptAdapter
from integrations.mining.adapters.srbminer import SRBMinerAdapter
from integrations.xmrig import client


def record(engine, pid=45678, executable=r"C:\\miners\\miner.exe"):
    return {"engine": engine, "pid": pid, "executable": executable}


@pytest.mark.parametrize("adapter_class", [CpuMinerOptAdapter, SRBMinerAdapter])
def test_external_missing_state_and_empty_discovery_is_stopped(
    adapter_class, tmp_path, monkeypatch
):
    adapter = adapter_class()
    adapter.state_path = tmp_path / "missing.json"
    monkeypatch.setattr(
        process_lock, "_discover_known_miner_processes",
        lambda: ("STOPPED", [], None),
    )

    result = adapter.status()

    assert result["status"] == "STOPPED"
    assert result["tracked"] is False


@pytest.mark.parametrize(
    "adapter_class,engine",
    [
        (CpuMinerOptAdapter, "cpuminer-opt"),
        (SRBMinerAdapter, "srbminer-multi"),
    ],
)
def test_external_status_detects_untracked_process(
    adapter_class, engine, tmp_path, monkeypatch
):
    adapter = adapter_class()
    adapter.state_path = tmp_path / "missing.json"
    discovered = record(engine, executable=str(adapter.executable))
    monkeypatch.setattr(
        process_lock, "_discover_known_miner_processes",
        lambda: ("RUNNING", [discovered], None),
    )

    result = adapter.status()

    assert result["status"] == "RUNNING"
    assert result["pid"] == 45678
    assert result["tracked"] is False


def test_external_status_is_unknown_when_discovery_fails(
    tmp_path, monkeypatch
):
    adapter = CpuMinerOptAdapter()
    adapter.state_path = tmp_path / "missing.json"
    monkeypatch.setattr(
        process_lock, "_discover_known_miner_processes",
        lambda: ("UNKNOWN", [], "CIM failed"),
    )

    assert adapter.status()["status"] == "UNKNOWN"


def test_external_status_finds_replacement_after_saved_process_exits(
    tmp_path, monkeypatch
):
    adapter = CpuMinerOptAdapter()
    adapter.state_path = tmp_path / "state.json"
    adapter.state_path.write_text(
        json.dumps({"pid": 12345}), encoding="utf-8"
    )
    monkeypatch.setattr(
        adapter, "_inspect_process", lambda pid: ("EXITED", None)
    )
    monkeypatch.setattr(
        process_lock, "_discover_known_miner_processes",
        lambda: (
            "RUNNING",
            [record("cpuminer-opt", executable=str(adapter.executable))],
            None,
        ),
    )

    result = adapter.status()

    assert result["status"] == "RUNNING"
    assert result["pid"] == 45678
    assert result["tracked"] is False


def test_xmrig_missing_state_and_empty_discovery_is_stopped(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(client, "STATE", tmp_path / "missing.json")
    monkeypatch.setattr(
        process_lock, "_discover_known_miner_processes",
        lambda: ("STOPPED", [], None),
    )

    assert client.status()["status"] == "STOPPED"


def test_xmrig_status_detects_untracked_process(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "STATE", tmp_path / "missing.json")
    monkeypatch.setattr(
        process_lock, "_discover_known_miner_processes",
        lambda: (
            "RUNNING",
            [record("xmrig", executable=str(client.EXE))],
            None,
        ),
    )

    result = client.status()

    assert result["status"] == "RUNNING"
    assert result["pid"] == 45678
    assert result["tracked"] is False


def test_xmrig_status_is_unknown_when_discovery_fails(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(client, "STATE", tmp_path / "missing.json")
    monkeypatch.setattr(
        process_lock, "_discover_known_miner_processes",
        lambda: ("UNKNOWN", [], "CIM failed"),
    )

    assert client.status()["status"] == "UNKNOWN"


def test_xmrig_status_finds_replacement_after_saved_process_exits(
    tmp_path, monkeypatch
):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"pid": 12345}), encoding="utf-8")
    monkeypatch.setattr(client, "STATE", state)
    monkeypatch.setattr(
        client, "_inspect_process", lambda pid: ("EXITED", None)
    )
    monkeypatch.setattr(
        process_lock, "_discover_known_miner_processes",
        lambda: (
            "RUNNING",
            [record("xmrig", executable=str(client.EXE))],
            None,
        ),
    )

    result = client.status()

    assert result["status"] == "RUNNING"
    assert result["pid"] == 45678
    assert result["tracked"] is False
