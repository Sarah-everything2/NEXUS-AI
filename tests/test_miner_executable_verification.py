import hashlib

import pytest

from integrations.mining import executable_verification as verification


def test_empty_manifest_blocks_all_default_miners(tmp_path):
    executable = tmp_path / "miner.exe"
    executable.write_bytes(b"test executable")

    for engine in ("xmrig", "cpuminer-opt", "srbminer-multi"):
        with pytest.raises(RuntimeError, match="no executable has been approved"):
            verification.verify_miner_executable(engine, executable)


def test_approved_sha256_is_accepted(tmp_path, monkeypatch):
    executable = tmp_path / "miner.exe"
    content = b"safe test fixture; never executed"
    executable.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()

    monkeypatch.setitem(
        verification.APPROVED_EXECUTABLE_SHA256,
        "xmrig",
        frozenset({digest}),
    )

    assert verification.verify_miner_executable("xmrig", executable) == digest


def test_modified_executable_is_rejected(tmp_path, monkeypatch):
    executable = tmp_path / "miner.exe"
    executable.write_bytes(b"modified content")

    monkeypatch.setitem(
        verification.APPROVED_EXECUTABLE_SHA256,
        "xmrig",
        frozenset({"0" * 64}),
    )

    with pytest.raises(RuntimeError, match="SHA-256.*not approved"):
        verification.verify_miner_executable("xmrig", executable)


def test_malformed_manifest_is_rejected(tmp_path, monkeypatch):
    executable = tmp_path / "miner.exe"
    executable.write_bytes(b"test")

    monkeypatch.setitem(
        verification.APPROVED_EXECUTABLE_SHA256,
        "xmrig",
        frozenset({"not-a-valid-sha256"}),
    )

    with pytest.raises(RuntimeError, match="invalid SHA-256"):
        verification.verify_miner_executable("xmrig", executable)


def test_non_frozenset_manifest_is_rejected(tmp_path, monkeypatch):
    executable = tmp_path / "miner.exe"
    executable.write_bytes(b"test")

    monkeypatch.setitem(
        verification.APPROVED_EXECUTABLE_SHA256,
        "xmrig",
        ["0" * 64],
    )

    with pytest.raises(RuntimeError, match="manifest is malformed"):
        verification.verify_miner_executable("xmrig", executable)


def test_missing_executable_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setitem(
        verification.APPROVED_EXECUTABLE_SHA256,
        "xmrig",
        frozenset({"0" * 64}),
    )

    with pytest.raises(RuntimeError, match="cannot safely inspect"):
        verification.verify_miner_executable("xmrig", tmp_path / "missing.exe")


def test_directory_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setitem(
        verification.APPROVED_EXECUTABLE_SHA256,
        "xmrig",
        frozenset({"0" * 64}),
    )

    with pytest.raises(RuntimeError, match="regular file"):
        verification.verify_miner_executable("xmrig", tmp_path)


def test_unknown_engine_is_rejected(tmp_path):
    executable = tmp_path / "miner.exe"
    executable.write_bytes(b"test")

    with pytest.raises(RuntimeError, match="unknown engine"):
        verification.verify_miner_executable("unknown-miner", executable)



def test_verifier_rejects_symlink_executable(tmp_path, monkeypatch):
    target = tmp_path / "target.exe"
    target.write_bytes(b"safe test fixture; never executed")
    link = tmp_path / "linked.exe"

    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this Windows account.")

    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    monkeypatch.setitem(
        verification.APPROVED_EXECUTABLE_SHA256,
        "xmrig",
        frozenset({digest}),
    )

    with pytest.raises(RuntimeError, match="symbolic links"):
        verification.verify_miner_executable("xmrig", link)


def test_verifier_rejects_symlinked_parent_directory(tmp_path, monkeypatch):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    target = real_dir / "miner.exe"
    target.write_bytes(b"safe test fixture; never executed")
    linked_dir = tmp_path / "linked"

    try:
        linked_dir.symlink_to(real_dir, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlink creation is unavailable.")

    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    monkeypatch.setitem(
        verification.APPROVED_EXECUTABLE_SHA256,
        "xmrig",
        frozenset({digest}),
    )

    with pytest.raises(RuntimeError, match="symbolic links"):
        verification.verify_miner_executable(
            "xmrig", linked_dir / "miner.exe"
        )


def test_reparse_point_attribute_is_detected():
    from types import SimpleNamespace

    attributes = getattr(
        verification.stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400
    )
    fake_stat = SimpleNamespace(st_file_attributes=attributes)

    assert verification._is_reparse_point(fake_stat) is True



def test_external_miner_launch_is_blocked_when_verification_fails(
    tmp_path, monkeypatch
):
    from unittest.mock import Mock
    from integrations.mining import external
    from integrations.mining.adapters.cpuminer_opt import CpuMinerOptAdapter

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    monkeypatch.setattr(external, "CONFIG_DIR", config_dir)

    adapter = CpuMinerOptAdapter()
    executable = tmp_path / "cpuminer.exe"
    executable.write_bytes(b"test fixture; never executed")
    adapter.executable = executable

    monkeypatch.setattr(
        adapter, "load_config",
        lambda: {
            "coin": "TEST",
            "algorithm": "test-algo",
            "pool": "stratum+tcp://pool.example:3333",
            "wallet": "test-wallet",
            "password": "x",
            "threads": 1,
        },
    )
    monkeypatch.setattr(adapter, "_validate_decision", lambda *args: None)
    monkeypatch.setattr(
        adapter, "status", lambda: {"status": "STOPPED"}
    )
    monkeypatch.setattr(
        adapter, "_ensure_no_other_external_miner", lambda: None
    )
    monkeypatch.setattr(adapter, "_psutil", lambda: object())
    monkeypatch.setattr(adapter, "_safety_check", lambda: None)

    def reject_verification(*args, **kwargs):
        raise RuntimeError("test verification rejection")

    monkeypatch.setattr(
        external.executable_verification
        if hasattr(external, "executable_verification")
        else __import__(
            "integrations.mining.executable_verification",
            fromlist=["verify_miner_executable"],
        ),
        "verify_miner_executable",
        reject_verification,
    )

    popen_spy = Mock()
    monkeypatch.setattr(external.subprocess, "Popen", popen_spy)

    with pytest.raises(RuntimeError, match="test verification rejection"):
        adapter.start({"test": True})

    popen_spy.assert_not_called()


def test_xmrig_launch_is_blocked_when_verification_fails(
    tmp_path, monkeypatch
):
    import json
    from unittest.mock import Mock
    from integrations.xmrig import client
    from integrations.mining import process_lock
    from integrations.mining import executable_verification

    root = tmp_path / "project"
    config_dir = root / "config"
    config_dir.mkdir(parents=True)

    executable = tmp_path / "xmrig.exe"
    executable.write_bytes(b"test fixture; never executed")

    runtime_config = tmp_path / "config.json"
    runtime_config.write_text(
        json.dumps({
            "pools": [{
                "user": "test-wallet",
                "url": "stratum+tcp://pool.example:3333",
                "coin": "monero",
                "algo": "rx/0",
            }]
        }),
        encoding="utf-8",
    )

    (config_dir / "xmrig.policy.json").write_text(
        json.dumps({
            "mining_enabled": True,
            "autonomous_execution_enabled": True,
            "stop_when_unprofitable": True,
            "minimum_available_ram_gb": 1.5,
        }),
        encoding="utf-8",
    )

    monkeypatch.setattr(client, "ROOT", root)
    monkeypatch.setattr(client, "EXE", executable)
    monkeypatch.setattr(client, "RUNTIME_CONFIG", runtime_config)
    monkeypatch.setattr(
        client, "health",
        lambda: {"available_ram_gb": 8.0},
    )
    monkeypatch.setattr(
        client, "_validate_profitability_decision",
        lambda decision: {"coin": "monero", "algorithm": "rx/0"},
    )
    monkeypatch.setattr(
        client, "status", lambda: {"status": "STOPPED"}
    )
    monkeypatch.setattr(
        process_lock, "ensure_no_other_miner_running", lambda engine: None
    )

    def reject_verification(*args, **kwargs):
        raise RuntimeError("test verification rejection")

    monkeypatch.setattr(
        executable_verification,
        "verify_miner_executable",
        reject_verification,
    )

    popen_spy = Mock()
    monkeypatch.setattr(client.subprocess, "Popen", popen_spy)

    with pytest.raises(RuntimeError, match="test verification rejection"):
        client._start_locked({"test": True})

    popen_spy.assert_not_called()
