"""Offline tests for cpuminer-opt and SRBMiner adapters."""

import pytest

from integrations.mining.adapters.cpuminer_opt import CpuMinerOptAdapter
from integrations.mining.adapters.srbminer import SRBMinerAdapter
from integrations.mining.external import validate_config
from integrations.mining.registry import create_default_registry


CONFIG = {
    "coin": "TEST",
    "algorithm": "test-algo",
    "pool": "stratum+tcp://pool.example:3333",
    "wallet": "test-wallet",
    "password": "x",
    "threads": 1,
}


def test_cpuminer_opt_command_uses_documented_cpu_options():
    adapter = CpuMinerOptAdapter()
    command = adapter.build_command(CONFIG)

    assert command[1:] == [
        "-a", "test-algo",
        "-o", "stratum+tcp://pool.example:3333",
        "-u", "test-wallet",
        "-p", "x",
        "-t", "1",
    ]


def test_srbminer_command_explicitly_disables_gpu():
    adapter = SRBMinerAdapter()
    command = adapter.build_command(CONFIG)

    assert "--algorithm-cpu" in command
    assert "--cpu-threads" in command
    assert "--disable-gpu" in command
    assert "--disable-cpu" not in command


def test_registry_registers_all_three_engines():
    registry = create_default_registry()

    assert registry.get("xmrig") is not None
    assert registry.get("cpuminer-opt") is not None
    assert registry.get("srbminer-multi") is not None


def test_new_engines_do_not_claim_unverified_algorithms():
    registry = create_default_registry()

    assert registry.compatible("test-algo") == []


def test_valid_configuration_is_normalized():
    assert validate_config(CONFIG) == CONFIG


@pytest.mark.parametrize("bad_pool", [
    "pool.example:3333",
    "file://pool.example:3333",
    "stratum+tcp://pool.example",
    "stratum+tcp://",
])
def test_invalid_pool_is_rejected(bad_pool):
    config = dict(CONFIG, pool=bad_pool)
    with pytest.raises(ValueError):
        validate_config(config)


def test_invalid_thread_count_is_rejected():
    config = dict(CONFIG, threads=0)
    with pytest.raises(ValueError):
        validate_config(config)


def test_invalid_algorithm_is_rejected():
    config = dict(CONFIG, algorithm="algo;--unexpected")
    with pytest.raises(ValueError):
        validate_config(config)

def test_external_process_lock_creates_shared_lock_file(tmp_path, monkeypatch):
    from integrations.mining import external

    monkeypatch.setattr(external, "CONFIG_DIR", tmp_path)
    adapter = CpuMinerOptAdapter()

    with adapter._process_lock():
        lock_path = tmp_path / ".external-miners.lock"
        assert lock_path.is_file()
        assert lock_path.stat().st_size >= 1


def test_external_start_coordination_blocks_unknown_other_engine(monkeypatch):
    from integrations.mining import external
    from integrations.mining import registry as registry_module

    class FakeOther:
        def status(self):
            return {"status": "UNKNOWN"}

    class FakeRegistry:
        def get(self, name):
            return FakeOther() if name == "srbminer-multi" else None

    monkeypatch.setattr(
        registry_module,
        "create_default_registry",
        lambda: FakeRegistry(),
    )

    adapter = CpuMinerOptAdapter()

    with pytest.raises(RuntimeError, match="status is UNKNOWN"):
        adapter._ensure_no_other_external_miner()




def _prepare_external_recovery_test(tmp_path, monkeypatch):
    from integrations.mining import external
    from integrations.mining.adapters.cpuminer_opt import CpuMinerOptAdapter

    monkeypatch.setattr(external, "ROOT", tmp_path)
    monkeypatch.setattr(external, "CONFIG_DIR", tmp_path / "config" / "mining")
    monkeypatch.setattr(external, "STATE_DIR", tmp_path / "config" / "mining" / "state")

    policy_path = tmp_path / "config" / "xmrig.policy.json"
    policy_path.parent.mkdir(parents=True, exist_ok=True)
    external.save_json(policy_path, {
        "mining_enabled": True,
        "autonomous_execution_enabled": True,
        "autonomous_restart_enabled": True,
        "stop_when_unprofitable": True,
        "maximum_restarts_per_hour": 3,
    })

    adapter = CpuMinerOptAdapter()
    adapter.state_path.parent.mkdir(parents=True, exist_ok=True)
    external.save_json(adapter.state_path, {
        "engine": adapter.engine,
        "pid": 45678,
        "executable": str(adapter.executable),
        "started_at": 1.0,
    })

    monkeypatch.setattr(adapter, "load_config", lambda: {
        "coin": "TEST",
        "algorithm": "test-algo",
        "pool": "stratum+tcp://pool.example:3333",
        "wallet": "test-wallet",
        "password": "x",
        "threads": 1,
    })
    monkeypatch.setattr(adapter, "_inspect_process", lambda pid: ("EXITED", None))
    monkeypatch.setattr(adapter, "_validate_decision", lambda decision, config: None)
    monkeypatch.setattr(adapter, "_safety_check", lambda: {"telemetry_complete": True})
    return external, adapter


def test_external_recovery_records_attempt_and_preserves_old_state(tmp_path, monkeypatch):
    external, adapter = _prepare_external_recovery_test(tmp_path, monkeypatch)
    decision = {"test": True}
    observed = {}

    def fake_start(received):
        observed["state_exists"] = adapter.state_path.is_file()
        observed["decision"] = received
        return {"status": "MOCK_STARTED", "engine": adapter.engine}

    monkeypatch.setattr(adapter, "start", fake_start)

    result = adapter.recover(decision)

    assert result["status"] == "MOCK_STARTED"
    assert observed["state_exists"] is True
    assert observed["decision"] is decision
    history = external.read_json(
        external.STATE_DIR / f"{adapter.engine}.recovery.json", {}
    )
    assert len(history["attempts"]) == 1
    assert external.read_json(adapter.state_path, {})["pid"] == 45678


def test_external_recovery_counts_failed_launch_and_preserves_state(tmp_path, monkeypatch):
    external, adapter = _prepare_external_recovery_test(tmp_path, monkeypatch)

    def failed_start(_decision):
        raise RuntimeError("Mock launch failure")

    monkeypatch.setattr(adapter, "start", failed_start)

    try:
        adapter.recover({"test": True})
    except RuntimeError as exc:
        assert "Mock launch failure" in str(exc)
    else:
        raise AssertionError("Expected mocked launch failure.")

    history = external.read_json(
        external.STATE_DIR / f"{adapter.engine}.recovery.json", {}
    )
    assert len(history["attempts"]) == 1
    assert external.read_json(adapter.state_path, {})["pid"] == 45678


def test_external_recovery_blocks_when_restart_policy_disabled(tmp_path, monkeypatch):
    external, adapter = _prepare_external_recovery_test(tmp_path, monkeypatch)
    policy_path = tmp_path / "config" / "xmrig.policy.json"
    policy = external.read_json(policy_path, {})
    policy["autonomous_restart_enabled"] = False
    external.save_json(policy_path, policy)

    result = adapter.recover({"test": True})

    assert result["status"] == "RESTART_BLOCKED"
    assert "autonomous restart" in result["reason"]
    assert external.read_json(adapter.state_path, {})["pid"] == 45678


def test_external_recovery_blocks_unknown_previous_process(tmp_path, monkeypatch):
    external, adapter = _prepare_external_recovery_test(tmp_path, monkeypatch)
    monkeypatch.setattr(adapter, "_inspect_process", lambda pid: ("UNKNOWN", None))

    result = adapter.recover({"test": True})

    assert result["status"] == "RECOVERY_BLOCKED"
    assert "verified" in result["reason"].lower() or "uncertain" in result["reason"].lower()
    assert not (external.STATE_DIR / f"{adapter.engine}.recovery.json").exists()
    assert external.read_json(adapter.state_path, {})["pid"] == 45678



def test_external_recovery_blocks_when_hourly_limit_is_reached(tmp_path, monkeypatch):
    external, adapter = _prepare_external_recovery_test(tmp_path, monkeypatch)
    recovery_path = external.STATE_DIR / f"{adapter.engine}.recovery.json"
    now = external.time.time()
    external.save_json(recovery_path, {
        "engine": adapter.engine,
        "attempts": [now - 100, now - 200, now - 300],
    })

    def unexpected_start(_decision):
        raise AssertionError("Recovery must not launch after the hourly limit.")

    monkeypatch.setattr(adapter, "start", unexpected_start)
    result = adapter.recover({"test": True})

    assert result["status"] == "RESTART_BLOCKED"
    assert "Hourly restart limit" in result["reason"]
    assert len(external.read_json(recovery_path, {})["attempts"]) == 3
    assert external.read_json(adapter.state_path, {})["pid"] == 45678


def test_external_recovery_blocks_malformed_history(tmp_path, monkeypatch):
    external, adapter = _prepare_external_recovery_test(tmp_path, monkeypatch)
    recovery_path = external.STATE_DIR / f"{adapter.engine}.recovery.json"
    external.save_json(recovery_path, {"engine": adapter.engine, "attempts": "invalid"})

    def unexpected_start(_decision):
        raise AssertionError("Recovery must not launch with malformed history.")

    monkeypatch.setattr(adapter, "start", unexpected_start)
    result = adapter.recover({"test": True})

    assert result["status"] == "RESTART_BLOCKED"
    assert "malformed" in result["reason"].lower()
    assert external.read_json(recovery_path, {})["attempts"] == "invalid"
    assert external.read_json(adapter.state_path, {})["pid"] == 45678


def test_external_recovery_blocks_when_policy_is_missing(tmp_path, monkeypatch):
    external, adapter = _prepare_external_recovery_test(tmp_path, monkeypatch)
    policy_path = tmp_path / "config" / "xmrig.policy.json"
    policy_path.unlink()

    def unexpected_start(_decision):
        raise AssertionError("Recovery must not launch without policy.")

    monkeypatch.setattr(adapter, "start", unexpected_start)
    result = adapter.recover({"test": True})

    assert result["status"] == "RESTART_BLOCKED"
    assert "policy" in result["reason"].lower()
    assert external.read_json(adapter.state_path, {})["pid"] == 45678


def test_coordination_blocks_untracked_miner_process(monkeypatch):
    from integrations.mining import process_lock

    monkeypatch.setattr(
        process_lock,
        "_discover_known_miner_processes",
        lambda: ("RUNNING", [{
            "engine": "xmrig",
            "pid": 9876,
            "executable": "C:/miners/xmrig.exe",
        }], None),
    )

    with pytest.raises(RuntimeError, match="PID 9876"):
        process_lock.ensure_no_other_miner_running("cpuminer-opt")


def test_coordination_blocks_when_process_discovery_is_unknown(monkeypatch):
    from integrations.mining import process_lock

    monkeypatch.setattr(
        process_lock,
        "_discover_known_miner_processes",
        lambda: ("UNKNOWN", [], "Access denied"),
    )

    with pytest.raises(RuntimeError, match="discovery is uncertain"):
        process_lock.ensure_no_other_miner_running("xmrig")


def test_coordination_allows_launch_only_after_empty_process_scan(monkeypatch):
    from integrations.mining import process_lock
    from integrations.mining import registry as registry_module

    class FakeAdapter:
        def status(self):
            return {"status": "STOPPED"}

    class FakeRegistry:
        def get(self, name):
            return FakeAdapter()

    monkeypatch.setattr(
        process_lock,
        "_discover_known_miner_processes",
        lambda: ("STOPPED", [], None),
    )
    monkeypatch.setattr(
        registry_module,
        "create_default_registry",
        lambda: FakeRegistry(),
    )

    process_lock.ensure_no_other_miner_running("xmrig")


def test_windows_cim_detects_untracked_miners(monkeypatch):
    import json
    from types import SimpleNamespace
    from integrations.mining import process_lock

    monkeypatch.setattr(process_lock.shutil, "which", lambda name: "powershell.exe")
    monkeypatch.setattr(
        process_lock.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout=json.dumps([
                {
                    "pid": 2468,
                    "name": "xmrig.exe",
                    "executable": "D:/External/xmrig.exe",
                },
                {
                    "pid": 1357,
                    "name": "SRBMiner-MULTI.exe",
                    "executable": "D:/External/SRBMiner-MULTI.exe",
                },
            ]),
            stderr="",
        ),
    )

    state, found, reason = process_lock._discover_windows_miner_processes()
    assert state == "RUNNING"
    assert {item["pid"] for item in found} == {2468, 1357}
    assert reason is None


def test_windows_cim_reports_empty_process_list(monkeypatch):
    from types import SimpleNamespace
    from integrations.mining import process_lock

    monkeypatch.setattr(process_lock.shutil, "which", lambda name: "powershell.exe")
    monkeypatch.setattr(
        process_lock.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout="[]", stderr=""
        ),
    )

    assert process_lock._discover_windows_miner_processes() == ("STOPPED", [], None)


def test_windows_cim_blocks_when_executable_path_is_missing(monkeypatch):
    import json
    from types import SimpleNamespace
    from integrations.mining import process_lock

    monkeypatch.setattr(process_lock.shutil, "which", lambda name: "powershell.exe")
    monkeypatch.setattr(
        process_lock.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout=json.dumps([{
                "pid": 2468,
                "name": "xmrig.exe",
                "executable": None,
            }]),
            stderr="",
        ),
    )

    state, found, reason = process_lock._discover_windows_miner_processes()
    assert state == "UNKNOWN"
    assert "path is inaccessible" in reason


def test_windows_cim_blocks_when_query_fails(monkeypatch):
    from types import SimpleNamespace
    from integrations.mining import process_lock

    monkeypatch.setattr(process_lock.shutil, "which", lambda name: "powershell.exe")
    monkeypatch.setattr(
        process_lock.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="Access denied"
        ),
    )

    state, found, reason = process_lock._discover_windows_miner_processes()
    assert state == "UNKNOWN"
    assert "Access denied" in reason


def _valid_external_decision(timestamp=1000.0, profit=1.0, authorized=True):
    return {
        "status": "RECOMMENDATION_READY",
        "execution_authorized": authorized,
        "evaluated_at": timestamp,
        "selected": {
            "coin": CONFIG["coin"],
            "algorithm": CONFIG["algorithm"],
            "estimated_net_profit_per_day": profit,
        },
    }


def test_external_validator_accepts_selector_profit_field(monkeypatch):
    from integrations.mining import external

    monkeypatch.setattr(external.time, "time", lambda: 1000.0)
    adapter = CpuMinerOptAdapter()

    assert adapter._validate_decision(
        _valid_external_decision(), CONFIG
    ) is None


@pytest.mark.parametrize("authorized", [False, None, 1])
def test_external_validator_requires_explicit_authorization(
    monkeypatch, authorized
):
    from integrations.mining import external

    monkeypatch.setattr(external.time, "time", lambda: 1000.0)
    adapter = CpuMinerOptAdapter()

    decision = _valid_external_decision(authorized=authorized)
    if authorized is None:
        decision.pop("execution_authorized")

    with pytest.raises(RuntimeError, match="authorized"):
        adapter._validate_decision(decision, CONFIG)


@pytest.mark.parametrize("timestamp", [879.0, 1001.0])
def test_external_validator_rejects_stale_or_future_decision(
    monkeypatch, timestamp
):
    from integrations.mining import external

    monkeypatch.setattr(external.time, "time", lambda: 1000.0)
    adapter = CpuMinerOptAdapter()

    with pytest.raises(RuntimeError, match="stale or from the future"):
        adapter._validate_decision(
            _valid_external_decision(timestamp=timestamp), CONFIG
        )


@pytest.mark.parametrize("profit", [
    True, float("nan"), float("inf"), 0, -1
])
def test_external_validator_rejects_invalid_profit(monkeypatch, profit):
    from integrations.mining import external

    monkeypatch.setattr(external.time, "time", lambda: 1000.0)
    adapter = CpuMinerOptAdapter()

    with pytest.raises(RuntimeError):
        adapter._validate_decision(
            _valid_external_decision(profit=profit), CONFIG
        )


@pytest.mark.parametrize("executable_name", [
    "cpuminer.exe",
    "cpuminer-avx.exe",
    "cpuminer-avx2.exe",
    "cpuminer-avx2-sha.exe",
    "cpuminer-aes-sse42.exe",
    "cpuminer-sse2.exe",
])
def test_windows_cim_detects_cpuminer_opt_variants(monkeypatch, executable_name):
    import json
    from types import SimpleNamespace
    from integrations.mining import process_lock

    monkeypatch.setattr(process_lock.shutil, "which", lambda name: "powershell.exe")

    def fake_run(args, **kwargs):
        script = args[-1]
        assert "Name LIKE 'cpuminer%.exe'" in script
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps([{
                "pid": 3210,
                "name": executable_name,
                "executable": f"D:/External/{executable_name}",
            }]),
            stderr="",
        )

    monkeypatch.setattr(process_lock.subprocess, "run", fake_run)

    state, found, reason = process_lock._discover_windows_miner_processes()

    assert state == "RUNNING"
    assert reason is None
    assert len(found) == 1
    assert found[0]["engine"] == "cpuminer-opt"
    assert found[0]["pid"] == 3210


def test_windows_cim_rejects_cpuminer_process_path_name_mismatch(monkeypatch):
    import json
    from types import SimpleNamespace
    from integrations.mining import process_lock

    monkeypatch.setattr(process_lock.shutil, "which", lambda name: "powershell.exe")
    monkeypatch.setattr(
        process_lock.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout=json.dumps([{
                "pid": 3211,
                "name": "cpuminer-avx2-sha.exe",
                "executable": "D:/External/xmrig.exe",
            }]),
            stderr="",
        ),
    )

    state, found, reason = process_lock._discover_windows_miner_processes()

    assert state == "UNKNOWN"
    assert "does not match process name" in reason


@pytest.mark.parametrize("field,value", [
    ("pool", "stratum+tcp://pool.example:3333\nmalicious"),
    ("pool", " stratum+tcp://pool.example:3333"),
    ("wallet", "wallet\n--unexpected-option"),
    ("password", "x\r\n--unexpected-option"),
])
def test_external_config_rejects_control_characters(field, value):
    config = dict(CONFIG)
    config[field] = value

    with pytest.raises(ValueError):
        validate_config(config)
