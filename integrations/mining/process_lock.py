"""Shared cross-process lock and exclusive miner coordination."""

import json
import os
import shutil
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path

_THREAD_LOCK = threading.RLock()
_LOCAL = threading.local()


@contextmanager
def process_lock(lock_path):
    """Serialize miner operations across threads and operating-system processes."""
    path = Path(lock_path).expanduser().resolve()

    with _THREAD_LOCK:
        depth = getattr(_LOCAL, "depth", 0)

        if depth:
            if getattr(_LOCAL, "path", None) != path:
                raise RuntimeError(
                    "Nested mining operation requested a different process lock."
                )
            _LOCAL.depth = depth + 1
            try:
                yield
            finally:
                _LOCAL.depth -= 1
            return

        path.parent.mkdir(parents=True, exist_ok=True)

        with path.open("a+b") as lock_file:
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"0")
                lock_file.flush()
            lock_file.seek(0)

            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)

            _LOCAL.path = path
            _LOCAL.depth = 1

            try:
                yield
            finally:
                _LOCAL.depth = 0
                _LOCAL.path = None

                if os.name == "nt":
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)



def _discover_windows_miner_processes():
    """Use Windows CIM to discover miners, including untracked installations."""
    powershell = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
    if not powershell:
        return "UNKNOWN", [], "PowerShell executable is unavailable."

    script = r"""
$ErrorActionPreference = 'Stop'
$filter = "Name LIKE 'cpuminer%.exe' OR Name='SRBMiner-MULTI.exe' OR Name='xmrig.exe'"
$items = @(Get-CimInstance -ClassName Win32_Process -Filter $filter -ErrorAction Stop)
if ($items.Count -eq 0) {
    Write-Output '[]'
} else {
    $items |
        Select-Object `
            @{Name='pid'; Expression={$_.ProcessId}}, `
            @{Name='name'; Expression={$_.Name}}, `
            @{Name='executable'; Expression={$_.ExecutablePath}} |
        ConvertTo-Json -Compress
}
"""

    try:
        result = subprocess.run(
            [
                powershell,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except Exception as exc:
        return "UNKNOWN", [], f"Windows process query failed: {exc}"

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "No error details").strip()
        return "UNKNOWN", [], f"Windows CIM query failed: {detail}"

    output = (result.stdout or "").strip()
    if not output:
        return "UNKNOWN", [], "Windows CIM query returned no parseable result."

    try:
        records = json.loads(output)
    except (ValueError, TypeError) as exc:
        return "UNKNOWN", [], f"Windows CIM response was invalid JSON: {exc}"

    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list):
        return "UNKNOWN", [], "Windows CIM response was not a process list."

    engine_by_name = {
        "srbminer-multi.exe": "srbminer-multi",
        "xmrig.exe": "xmrig",
    }

    found = []
    for record in records:
        if not isinstance(record, dict):
            return "UNKNOWN", found, "Windows CIM returned a malformed process record."

        name = str(record.get("name") or "").casefold()
        if name.startswith("cpuminer") and name.endswith(".exe"):
            engine = "cpuminer-opt"
        else:
            engine = engine_by_name.get(name)

        if engine is None:
            return "UNKNOWN", found, f"Windows CIM returned an unexpected miner name: {name!r}."

        pid = record.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return "UNKNOWN", found, f"Windows CIM returned an invalid PID for {engine}."

        executable = record.get("executable")
        if not isinstance(executable, str) or not executable.strip():
            return "UNKNOWN", found, f"Executable path is inaccessible for {engine} PID {pid}."

        if Path(executable).name.casefold() != name:
            return "UNKNOWN", found, f"Executable path does not match process name for {engine} PID {pid}."

        found.append({
            "engine": engine,
            "pid": pid,
            "executable": executable,
        })

    if found:
        return "RUNNING", found, None
    return "STOPPED", [], None


def _discover_known_miner_processes():
    """Find known miners using native Windows CIM or psutil on other systems."""
    if os.name == "nt":
        return _discover_windows_miner_processes()

    try:
        import psutil
    except ImportError:
        return "UNKNOWN", [], "psutil is unavailable."

    try:
        from integrations.mining.adapters.cpuminer_opt import CpuMinerOptAdapter
        from integrations.mining.adapters.srbminer import SRBMinerAdapter
        from integrations.xmrig import client as xmrig_client

        expected = {
            "cpuminer-opt": Path(CpuMinerOptAdapter().executable).resolve(),
            "srbminer-multi": Path(SRBMinerAdapter().executable).resolve(),
            "xmrig": Path(xmrig_client.EXE).resolve(),
        }
        expected = {
            engine: os.path.normcase(str(path))
            for engine, path in expected.items()
        }
        known_names = {
            Path(path).name.casefold(): engine
            for engine, path in expected.items()
        }
    except Exception as exc:
        return "UNKNOWN", [], f"Miner executable paths could not be resolved: {exc}"

    found = []
    try:
        for process in psutil.process_iter(["pid", "name", "exe"]):
            try:
                info = process.info
                if not isinstance(info, dict):
                    return "UNKNOWN", found, "Process information is malformed."

                pid = info.get("pid")
                name = str(info.get("name") or "").casefold()
                executable = info.get("exe")

                if not executable:
                    if name in known_names:
                        return "UNKNOWN", found, f"Executable path is inaccessible for {known_names[name]}."
                    continue

                actual = os.path.normcase(str(Path(executable).resolve()))
                for engine, expected_path in expected.items():
                    if actual == expected_path:
                        found.append({
                            "engine": engine,
                            "pid": pid,
                            "executable": str(Path(executable)),
                        })
                        break

            except psutil.NoSuchProcess:
                continue
            except (psutil.AccessDenied, psutil.Error, OSError, ValueError) as exc:
                return "UNKNOWN", found, f"Process inspection was incomplete: {exc}"

    except (psutil.Error, OSError, RuntimeError, TypeError) as exc:
        return "UNKNOWN", found, f"Process enumeration failed: {exc}"

    if found:
        return "RUNNING", found, None
    return "STOPPED", [], None


def ensure_no_other_miner_running(current_engine):
    """Block launches unless registered miners and system processes are clear."""
    from .registry import create_default_registry

    # Discover system-wide processes first so untracked miners and discovery
    # failures produce precise diagnostics before adapter status checks.
    state, processes, reason = _discover_known_miner_processes()

    if state == "UNKNOWN":
        raise RuntimeError(
            "Mining blocked: system-wide miner process discovery is uncertain. "
            + str(reason)
        )

    if state == "RUNNING":
        details = ", ".join(
            f"{item['engine']} PID {item['pid']}"
            for item in processes
        )
        raise RuntimeError(
            "Mining blocked: a known miner process is already running "
            f"({details}). Stop it through its verified owner before starting another."
        )

    registry = create_default_registry()

    # Discovery confirmed no known miner processes. Now verify every other
    # registered adapter is positively STOPPED; UNKNOWN must still block.
    for engine in ("cpuminer-opt", "srbminer-multi", "xmrig"):
        if engine == current_engine:
            continue

        adapter = registry.get(engine)
        if adapter is None:
            raise RuntimeError(
                f"Mining blocked: {engine} adapter is unavailable; "
                "exclusive ownership cannot be confirmed."
            )

        result = adapter.status()
        status = result.get("status") if isinstance(result, dict) else None

        if status != "STOPPED":
            raise RuntimeError(
                f"Mining blocked: {engine} status is {status}; "
                "exclusive ownership cannot be confirmed."
            )
