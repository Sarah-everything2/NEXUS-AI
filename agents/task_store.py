import hashlib
import json
import os
import tempfile
import threading
import time
import secrets
import functools
from contextlib import contextmanager
if os.name == "nt":
    import msvcrt
else:
    import fcntl
from datetime import datetime, timezone
from pathlib import Path

TASK_FILE = Path(__file__).resolve().parents[1] / "data" / "signal_commander" / "agent_tasks.json"


_STORE_THREAD_LOCK = threading.RLock()


@contextmanager
def _store_lock():
    """Coordinate task-store access across threads and local processes."""
    TASK_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock_path = TASK_FILE.with_suffix(TASK_FILE.suffix + ".lock")

    with _STORE_THREAD_LOCK:
        with open(lock_path, "a+b") as lock_file:
            if os.name == "nt":
                lock_file.seek(0, os.SEEK_END)
                if lock_file.tell() == 0:
                    lock_file.write(b"\0")
                    lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _locked(function):
    """Serialize a public task-store operation."""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        with _store_lock():
            return function(*args, **kwargs)
    return wrapper


VALID_STATUSES = {"PREPARED", "IN_PROGRESS", "COMPLETED", "FAILED", "CANCELLED"}

ALLOWED_TRANSITIONS = {
    "PREPARED": {"IN_PROGRESS", "CANCELLED"},
    "IN_PROGRESS": {"FAILED", "CANCELLED"},
    "COMPLETED": set(),
    "FAILED": set(),
    "CANCELLED": set(),
}


class TaskStoreCorruptionError(RuntimeError):
    """Raised when the persistent task archive cannot be trusted."""


def _now():
    return datetime.now(timezone.utc).isoformat()


_LEASE_TTL_SECONDS = 120
_LEASE_ISSUER = object()
_ACTIVE_TASK_LEASES = {}


class _TaskExecutionLease:
    """Private, short-lived capability for one task execution result."""

    __slots__ = ("_nonce", "_issuer")

    def __init__(self, nonce, issuer):
        if issuer is not _LEASE_ISSUER:
            raise PermissionError("Execution leases cannot be constructed directly.")
        self._nonce = nonce
        self._issuer = issuer


def _load():
    TASK_FILE.parent.mkdir(parents=True, exist_ok=True)

    if not TASK_FILE.exists():
        return {"tasks": {}}

    try:
        data = json.loads(TASK_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise TaskStoreCorruptionError(
            "Task archive cannot be read; original file was preserved."
        ) from exc

    if not isinstance(data, dict) or not isinstance(data.get("tasks"), dict):
        raise TaskStoreCorruptionError(
            "Task archive has an invalid structure; original file was preserved."
        )

    for task_id, task in data["tasks"].items():
        if not isinstance(task_id, str) or not isinstance(task, dict):
            raise TaskStoreCorruptionError(
                "Task archive contains an invalid task record."
            )
        status = task.get("status", "PREPARED")
        if status not in VALID_STATUSES:
            raise TaskStoreCorruptionError(
                f"Task archive contains an invalid status for task {task_id}."
            )
        if task.get("task_id", task_id) != task_id:
            raise TaskStoreCorruptionError(
                f"Task ID mismatch in archive record {task_id}."
            )

    return data


def _save(data):
    TASK_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=TASK_FILE.parent,
            prefix=TASK_FILE.name + ".",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())

        os.replace(temp_path, TASK_FILE)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def _task_id(task):
    if not isinstance(task, dict):
        raise ValueError("Each task must be a dictionary.")

    opportunity = task.get("opportunity", {})
    if not isinstance(opportunity, dict):
        raise ValueError("Task opportunity must be a dictionary.")

    identity = (
        str(opportunity.get("source", "")).strip().lower()
        or str(opportunity.get("title", "")).strip().lower()
    )
    if not identity:
        raise ValueError("Task requires an opportunity title or source.")

    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]


@_locked
def save_tasks(tasks):
    if not isinstance(tasks, (list, tuple)):
        raise ValueError("Tasks must be a list.")

    data = _load()
    saved = []

    for task in tasks:
        if not isinstance(task, dict):
            continue

        task_id = _task_id(task)
        now = _now()
        existing = data["tasks"].get(task_id)

        if existing:
            existing["last_seen"] = now
            existing["discovery_count"] = existing.get("discovery_count", 1) + 1
            saved.append(existing)
            continue

        record = dict(task)
        record.update({
            "task_id": task_id,
            "status": "PREPARED",
            "created_at": now,
            "updated_at": now,
            "last_seen": now,
            "discovery_count": 1,
            "execution_started": False,
        })
        data["tasks"][task_id] = record
        saved.append(record)

    if saved:
        _save(data)

    return {"status": "SAVED", "tasks_saved": len(saved), "tasks": [_public_task(task) for task in saved]}


@_locked
def get_tasks(status=None, limit=100):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000.")

    if status is not None and (
        not isinstance(status, str) or status not in VALID_STATUSES
    ):
        raise ValueError("Invalid task status.")

    tasks = list(_load()["tasks"].values())

    if status:
        tasks = [task for task in tasks if task.get("status", "PREPARED") == status]

    tasks.sort(key=lambda task: task.get("updated_at", ""), reverse=True)
    selected = tasks[:limit]

    return {"status": "SUCCESS", "count": len(selected), "tasks": [_public_task(task) for task in selected]}


def _public_task(task):
    """Return a task record without internal execution capability metadata."""
    public = dict(task)
    public.pop("execution_lease_hash", None)
    public.pop("execution_lease_expires_at", None)
    return public


def _clean_execution_result(result):
    """Validate and bound a structured result from the trusted runner."""
    if not isinstance(result, dict):
        raise ValueError("Execution result must be a dictionary.")

    outcome = result.get("outcome")
    summary = result.get("summary")
    evidence = result.get("evidence")

    if outcome not in ("COMPLETED", "FAILED"):
        raise ValueError("Outcome must be COMPLETED or FAILED.")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 1000:
        raise ValueError("A summary of 1-1000 characters is required.")
    if not isinstance(evidence, dict):
        raise ValueError("Structured evidence is required.")

    clean_evidence = {}
    if outcome == "COMPLETED":
        if evidence.get("verified") is not True:
            raise ValueError("Completion requires verified evidence.")
        for key in ("type", "reference"):
            value = evidence.get(key)
            if not isinstance(value, str) or not value.strip() or len(value) > 500:
                raise ValueError(f"Completion evidence requires {key}.")
            clean_evidence[key] = value.strip()
        clean_evidence["verified"] = True
    else:
        for key in ("type", "reference"):
            value = evidence.get(key)
            if isinstance(value, str) and value.strip():
                clean_evidence[key] = value.strip()[:500]

    cleaned = {
        "outcome": outcome,
        "summary": summary.strip(),
        "evidence": clean_evidence,
    }
    encoded = json.dumps(cleaned, allow_nan=False)
    if len(encoded) > 4096:
        raise ValueError("Execution result exceeds 4 KB.")
    return cleaned


@_locked
def claim_task(task_id):
    """Atomically claim a prepared task and issue a process-local lease."""
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("A task ID is required.")

    data = _load()
    task = data["tasks"].get(task_id)
    if task is None:
        return {"status": "NOT_FOUND", "task_id": task_id}

    if task.get("status", "PREPARED") != "PREPARED":
        return {
            "status": "REJECTED",
            "task_id": task_id,
            "reason": "Only PREPARED tasks can be claimed.",
        }

    nonce = secrets.token_urlsafe(32)
    expires_at = time.time() + _LEASE_TTL_SECONDS
    lease_hash = hashlib.sha256(nonce.encode("utf-8")).hexdigest()

    task.update({
        "status": "IN_PROGRESS",
        "execution_started": True,
        "execution_started_at": _now(),
        "execution_lease_hash": lease_hash,
        "execution_lease_expires_at": expires_at,
        "updated_at": _now(),
    })
    _save(data)

    _ACTIVE_TASK_LEASES[nonce] = {
        "task_id": task_id,
        "expires_at": expires_at,
    }
    lease = _TaskExecutionLease(nonce, _LEASE_ISSUER)
    return {"status": "CLAIMED", "task": _public_task(task), "lease": lease}


@_locked
def record_execution_result(task_id, lease, result):
    """Consume a single-use lease and record a validated execution result."""
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("A task ID is required.")
    if not isinstance(lease, _TaskExecutionLease) or lease._issuer is not _LEASE_ISSUER:
        return {"status": "REJECTED", "reason": "A valid execution lease is required."}

    cleaned = _clean_execution_result(result)
    nonce = lease._nonce
    active = _ACTIVE_TASK_LEASES.get(nonce)

    if active is None or active.get("task_id") != task_id:
        return {"status": "REJECTED", "reason": "Lease is invalid or already used."}

    if time.time() >= active["expires_at"]:
        _ACTIVE_TASK_LEASES.pop(nonce, None)
        return {"status": "REJECTED", "reason": "Execution lease has expired."}

    data = _load()
    task = data["tasks"].get(task_id)
    if task is None or task.get("status") != "IN_PROGRESS":
        _ACTIVE_TASK_LEASES.pop(nonce, None)
        return {"status": "REJECTED", "reason": "Task is not in progress."}

    expected_hash = task.get("execution_lease_hash")
    supplied_hash = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
    if not isinstance(expected_hash, str) or not secrets.compare_digest(
        expected_hash, supplied_hash
    ):
        _ACTIVE_TASK_LEASES.pop(nonce, None)
        return {"status": "REJECTED", "reason": "Lease does not match the task."}

    _ACTIVE_TASK_LEASES.pop(nonce, None)
    task.update({
        "status": cleaned["outcome"],
        "execution_result": cleaned,
        "execution_lease_hash": None,
        "execution_lease_expires_at": None,
        "execution_finished_at": _now(),
        "updated_at": _now(),
    })
    _save(data)
    return {"status": "RECORDED", "task": _public_task(task)}


@_locked
def update_task(task_id, status):
    """Public task updates may cancel; execution results use a lease."""
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("A task ID is required.")
    if not isinstance(status, str) or status not in VALID_STATUSES:
        raise ValueError("Invalid task status.")

    data = _load()
    task = data["tasks"].get(task_id)
    if task is None:
        return {"status": "NOT_FOUND", "task_id": task_id}

    if status != "CANCELLED":
        return {
            "status": "REJECTED",
            "task_id": task_id,
            "requested_status": status,
            "reason": "Public task updates may only request cancellation.",
        }

    current = task.get("status", "PREPARED")
    if "CANCELLED" not in ALLOWED_TRANSITIONS.get(current, set()):
        return {
            "status": "REJECTED",
            "task_id": task_id,
            "current_status": current,
            "requested_status": status,
            "reason": "Task cannot be cancelled from its current state.",
        }

    for nonce, active in list(_ACTIVE_TASK_LEASES.items()):
        if active.get("task_id") == task_id:
            _ACTIVE_TASK_LEASES.pop(nonce, None)

    task.update({
        "status": "CANCELLED",
        "execution_lease_hash": None,
        "execution_lease_expires_at": None,
        "updated_at": _now(),
    })
    _save(data)
    return {"status": "UPDATED", "task": _public_task(task)}
