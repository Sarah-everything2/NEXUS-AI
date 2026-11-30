"""NEXUS local video-generation job tracking and tools."""

import ctypes
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

from . import client

ROOT = Path(__file__).resolve().parents[2]
JOB_FILE = ROOT / "data" / "media_generation" / "jobs.json"
_LOCK = threading.RLock()

TERMINAL_STATES = {"COMPLETED", "FAILED"}
VALID_STATES = {
    "SUBMITTING",
    "SUBMISSION_UNKNOWN",
    "QUEUED",
    "PROCESSING",
    "COMPLETED",
    "FAILED",
}


def _read_jobs():
    try:
        raw = JOB_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        # A missing file is normal on first use.
        return []

    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError(
            "Local video job history is corrupt; refusing to overwrite it."
        ) from exc

    if not isinstance(data, list):
        raise ValueError(
            "Local video job history must contain a JSON list."
        )

    if not all(isinstance(item, dict) for item in data):
        raise ValueError(
            "Local video job history contains an invalid record."
        )

    return data


def _save_jobs(jobs):
    if not isinstance(jobs, list) or not all(
        isinstance(item, dict) for item in jobs
    ):
        raise ValueError("Invalid local video job data.")

    JOB_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = JOB_FILE.with_name(
        JOB_FILE.name + "." + uuid.uuid4().hex + ".tmp"
    )
    try:
        temporary.write_text(
            json.dumps(jobs, indent=2), encoding="utf-8"
        )
        os.replace(temporary, JOB_FILE)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _find_job(jobs, job_id):
    return next(
        (item for item in jobs if item.get("job_id") == job_id),
        None,
    )


def _update_job(job_id, **changes):
    with _LOCK:
        jobs = _read_jobs()
        job = _find_job(jobs, job_id)
        if job is None:
            raise KeyError("Unknown local video job ID.")

        requested_status = changes.get("status")
        if requested_status is not None:
            current_status = job.get("status")
            allowed = {
                "SUBMITTING": {"QUEUED", "SUBMISSION_UNKNOWN"},
                "SUBMISSION_UNKNOWN": {"SUBMISSION_UNKNOWN"},
                "QUEUED": {"QUEUED", "PROCESSING", "COMPLETED", "FAILED"},
                "PROCESSING": {"PROCESSING", "COMPLETED", "FAILED"},
                "COMPLETED": {"COMPLETED"},
                "FAILED": {"FAILED"},
            }

            # Recheck against the latest persisted status while holding
            # the lock, preventing stale concurrent checks from regressing it.
            if requested_status not in allowed.get(current_status, set()):
                return dict(job)

        job.update(changes)
        job["updated_at"] = time.time()
        _save_jobs(jobs)
        return dict(job)


def _valid_job_id(job_id):
    return (
        isinstance(job_id, str)
        and re.fullmatch(r"[a-f0-9]{32}", job_id) is not None
    )


def _available_ram_gb():
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {
                "total_gb": round(status.ullTotalPhys / (1024 ** 3), 2),
                "available_gb": round(status.ullAvailPhys / (1024 ** 3), 2),
            }
    except (AttributeError, OSError):
        pass

    try:
        values = {}
        with open("/proc/meminfo", encoding="utf-8") as stream:
            for line in stream:
                key, value = line.split(":", 1)
                values[key] = int(value.strip().split()[0]) * 1024
        total = values["MemTotal"]
        available = values.get("MemAvailable", values.get("MemFree", 0))
        return {
            "total_gb": round(total / (1024 ** 3), 2),
            "available_gb": round(available / (1024 ** 3), 2),
        }
    except (OSError, KeyError, ValueError):
        return {"total_gb": None, "available_gb": None}


def local_video_engine_status():
    result = {
        "engine": "ComfyUI",
        "mode": "LOCAL_ONLY",
        "endpoint": client.get_endpoint(),
        "connected": False,
        "hardware": _available_ram_gb(),
        "minimum_recommended_system_ram_gb": 16,
        "generation_started": False,
    }

    try:
        stats = client.get_system_stats()
        result["connected"] = True
        result["comfyui"] = stats
        result["status"] = "READY_FOR_WORKFLOW_CHECK"
    except Exception as exc:
        result["status"] = "COMFYUI_UNAVAILABLE"
        result["message"] = str(exc)

    ram = result["hardware"]["total_gb"]
    if ram is not None and ram < result["minimum_recommended_system_ram_gb"]:
        result["hardware_warning"] = (
            "System RAM is below the general 16 GB readiness guideline. "
            "Actual requirements depend on the selected model and workflow."
        )

    return result


def local_video_generate(workflow_path):
    """Explicitly submit one workflow; never automatically retry submissions."""

    # Validate the workflow before creating a job or contacting ComfyUI.
    _, resolved_path = client.load_workflow(workflow_path)

    now = time.time()
    job = {
        "job_id": uuid.uuid4().hex,
        "client_id": uuid.uuid4().hex,
        "prompt_id": None,
        "workflow_path": resolved_path,
        "engine": "ComfyUI",
        "mode": "LOCAL_ONLY",
        "status": "SUBMITTING",
        "created_at": now,
        "updated_at": now,
    }

    # Durable intent record must exist before any network submission.
    with _LOCK:
        jobs = _read_jobs()
        jobs.append(job)
        _save_jobs(jobs)

    try:
        submitted = client.submit_workflow(
            resolved_path, job["client_id"]
        )
        prompt_id = submitted.get("prompt_id")

        if not isinstance(prompt_id, str) or not prompt_id:
            raise RuntimeError("ComfyUI returned an invalid prompt ID.")

    except Exception as exc:
        # A timeout or lost response may occur after ComfyUI accepted the job.
        # Therefore this job must never be automatically resubmitted.
        try:
            updated = _update_job(
                job["job_id"],
                status="SUBMISSION_UNKNOWN",
                submission_error=str(exc)[:1000],
            )
        except Exception as save_exc:
            updated = dict(job)
            updated["status"] = "SUBMISSION_UNKNOWN"
            updated["tracking_error"] = str(save_exc)[:500]

        return {
            "status": "SUBMISSION_UNKNOWN",
            "job": updated,
            "warning": (
                "Submission outcome is uncertain. Check the ComfyUI queue "
                "manually before creating another job. NEXUS will not retry."
            ),
        }

    try:
        updated = _update_job(
            job["job_id"],
            prompt_id=prompt_id,
            status="QUEUED",
        )
    except Exception as exc:
        # ComfyUI may already have accepted the job. The saved record remains
        # SUBMITTING, which is deliberately treated as an unknown outcome.
        return {
            "status": "SUBMISSION_UNKNOWN",
            "job": dict(job),
            "prompt_id": prompt_id,
            "warning": (
                "ComfyUI returned a prompt ID, but NEXUS could not persist it. "
                "Do not resubmit. Check ComfyUI manually."
            ),
            "tracking_error": str(exc)[:500],
        }

    return {"status": "QUEUED", "job": updated}


def _reported_status(entry):
    if not isinstance(entry, dict):
        return "QUEUED", {}, {}

    status_info = entry.get("status", {})
    if not isinstance(status_info, dict):
        status_info = {}

    status_str = status_info.get("status_str")
    if status_info.get("completed") is True or status_str == "success":
        state = "COMPLETED"
    elif status_str in {"error", "failed"}:
        state = "FAILED"
    elif entry:
        state = "PROCESSING"
    else:
        state = "QUEUED"

    outputs = entry.get("outputs", {})
    if not isinstance(outputs, dict):
        outputs = {}

    return state, status_info, outputs


def _safe_status_transition(old_status, new_status):
    # Terminal states cannot be reversed.
    if old_status in TERMINAL_STATES:
        return old_status

    # Uncertain submissions cannot be silently changed by polling.
    if old_status in {"SUBMITTING", "SUBMISSION_UNKNOWN"}:
        return old_status

    allowed = {
        "QUEUED": {"QUEUED", "PROCESSING", "COMPLETED", "FAILED"},
        "PROCESSING": {"PROCESSING", "COMPLETED", "FAILED"},
    }

    if new_status not in allowed.get(old_status, set()):
        return old_status

    return new_status


def local_video_job_status(job_id):
    if not _valid_job_id(job_id):
        raise ValueError("Invalid local video job ID.")

    with _LOCK:
        jobs = _read_jobs()
        job = _find_job(jobs, job_id)
        if job is None:
            raise KeyError("Unknown local video job ID.")
        job = dict(job)

    current_status = job.get("status", "SUBMISSION_UNKNOWN")

    if current_status not in VALID_STATES:
        raise ValueError("Stored video job has an invalid status.")

    result = dict(job)

    # Never poll or resubmit a job whose submission outcome is unknown.
    if current_status in {"SUBMITTING", "SUBMISSION_UNKNOWN"}:
        result["status"] = "SUBMISSION_UNKNOWN"
        result["warning"] = (
            "Submission outcome requires manual verification in ComfyUI. "
            "Automatic retries are disabled."
        )
        return result

    # Terminal jobs are immutable and need no further history polling.
    if current_status in TERMINAL_STATES:
        return result

    prompt_id = job.get("prompt_id")
    if not isinstance(prompt_id, str) or not prompt_id:
        result["status"] = "SUBMISSION_UNKNOWN"
        result["warning"] = "Job has no valid ComfyUI prompt ID."
        return result

    try:
        history = client.get_history(prompt_id)
        entry = history.get(prompt_id, {}) if isinstance(history, dict) else {}

        reported, status_info, outputs = _reported_status(entry)
        safe_status = _safe_status_transition(current_status, reported)

        result["status"] = safe_status
        result["outputs"] = outputs
        result["comfyui_status"] = status_info

        if safe_status != current_status:
            try:
                result = _update_job(job_id, status=safe_status)
                result["outputs"] = outputs
                result["comfyui_status"] = status_info
            except Exception as exc:
                result["status_persistence_error"] = str(exc)[:500]

    except Exception as exc:
        result["status_check_error"] = str(exc)[:500]

    return result


def local_video_list_jobs(limit=25):
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100.")

    with _LOCK:
        jobs = _read_jobs()

    jobs.sort(
        key=lambda item: (
            item.get("created_at", 0)
            if isinstance(item.get("created_at", 0), (int, float))
            else 0
        ),
        reverse=True,
    )
    return {"jobs": jobs[:limit], "total": len(jobs)}
