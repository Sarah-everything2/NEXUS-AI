import json
import pytest

from agents import task_store


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    archive = tmp_path / "agent_tasks.json"
    monkeypatch.setattr(task_store, "TASK_FILE", archive)
    task_store._ACTIVE_TASK_LEASES.clear()
    yield archive
    task_store._ACTIVE_TASK_LEASES.clear()



def sample_task(title="Test opportunity"):
    return {
        "opportunity": {
            "title": title,
            "source": "test:" + title.lower(),
        },
        "agent_id": "intelligence_agent",
    }


def test_missing_archive_starts_empty(isolated_store):
    assert task_store.get_tasks()["tasks"] == []


def test_save_and_retrieve_task(isolated_store):
    result = task_store.save_tasks([sample_task()])
    assert result["tasks_saved"] == 1
    assert result["tasks"][0]["status"] == "PREPARED"
    assert task_store.get_tasks()["count"] == 1


def test_duplicate_discovery_updates_existing_record(isolated_store):
    first = task_store.save_tasks([sample_task()])
    second = task_store.save_tasks([sample_task()])
    assert second["tasks_saved"] == 1
    assert second["tasks"][0]["task_id"] == first["tasks"][0]["task_id"]
    assert second["tasks"][0]["discovery_count"] == 2
    assert task_store.get_tasks()["count"] == 1


def test_prepared_can_start(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    result = task_store.claim_task(record["task_id"])
    assert result["status"] == "CLAIMED"
    assert result["task"]["status"] == "IN_PROGRESS"
    assert result["lease"] is not None



def test_prepared_cannot_be_completed(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    result = task_store.update_task(record["task_id"], "COMPLETED")
    assert result["status"] == "REJECTED"
    assert task_store.get_tasks()["tasks"][0]["status"] == "PREPARED"


def test_in_progress_cannot_be_completed_without_trusted_runner(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    claimed = task_store.claim_task(record["task_id"])
    assert claimed["status"] == "CLAIMED"

    result = task_store.update_task(record["task_id"], "COMPLETED")
    assert result["status"] == "REJECTED"
    assert task_store.get_tasks()["tasks"][0]["status"] == "IN_PROGRESS"



def test_terminal_task_cannot_be_reopened(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    task_store.update_task(record["task_id"], "CANCELLED")
    result = task_store.update_task(record["task_id"], "IN_PROGRESS")
    assert result["status"] == "REJECTED"


def test_invalid_json_fails_closed_and_preserves_archive(isolated_store):
    original = "{invalid json"
    isolated_store.write_text(original, encoding="utf-8")
    with pytest.raises(task_store.TaskStoreCorruptionError):
        task_store.get_tasks()
    assert isolated_store.read_text(encoding="utf-8") == original


def test_invalid_archive_structure_fails_closed(isolated_store):
    original = json.dumps({"unexpected": {}})
    isolated_store.write_text(original, encoding="utf-8")
    with pytest.raises(task_store.TaskStoreCorruptionError):
        task_store.get_tasks()
    assert json.loads(isolated_store.read_text(encoding="utf-8")) == {
        "unexpected": {}
    }


def test_invalid_task_status_is_rejected(isolated_store):
    with pytest.raises(ValueError):
        task_store.update_task("some-id", "UNKNOWN")


def test_unknown_task_returns_not_found(isolated_store):
    assert task_store.update_task("missing-task", "IN_PROGRESS")["status"] == "NOT_FOUND"


def test_failed_task_cannot_be_reopened(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    claimed = task_store.claim_task(record["task_id"])
    assert claimed["status"] == "CLAIMED"

    result = task_store.record_execution_result(
        record["task_id"],
        claimed["lease"],
        {
            "outcome": "FAILED",
            "summary": "The task could not complete.",
            "evidence": {},
        },
    )
    assert result["status"] == "RECORDED"
    assert result["task"]["status"] == "FAILED"
    assert task_store.claim_task(record["task_id"])["status"] == "REJECTED"

def _successful_result():
    return {
        "outcome": "COMPLETED",
        "summary": "Task completed and evidence was checked.",
        "evidence": {
            "verified": True,
            "type": "test",
            "reference": "test://evidence/123",
        },
    }


def test_forged_lease_is_rejected(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    task_store.claim_task(record["task_id"])
    result = task_store.record_execution_result(
        record["task_id"], object(), _successful_result()
    )
    assert result["status"] == "REJECTED"


def test_lease_cannot_be_constructed_without_issuer(isolated_store):
    with pytest.raises(PermissionError):
        task_store._TaskExecutionLease("forged", object())


def test_lease_cannot_be_used_for_another_task(isolated_store):
    first = task_store.save_tasks([sample_task("First")])["tasks"][0]
    second = task_store.save_tasks([sample_task("Second")])["tasks"][0]
    claimed = task_store.claim_task(first["task_id"])

    wrong = task_store.record_execution_result(
        second["task_id"], claimed["lease"], _successful_result()
    )
    assert wrong["status"] == "REJECTED"

    correct = task_store.record_execution_result(
        first["task_id"], claimed["lease"], _successful_result()
    )
    assert correct["status"] == "RECORDED"


def test_expired_lease_is_rejected(isolated_store, monkeypatch):
    monkeypatch.setattr(task_store.time, "time", lambda: 1000.0)
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    claimed = task_store.claim_task(record["task_id"])

    monkeypatch.setattr(task_store.time, "time", lambda: 1121.0)
    result = task_store.record_execution_result(
        record["task_id"], claimed["lease"], _successful_result()
    )
    assert result["status"] == "REJECTED"
    assert "expired" in result["reason"].lower()


def test_lease_is_single_use(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    claimed = task_store.claim_task(record["task_id"])

    first = task_store.record_execution_result(
        record["task_id"], claimed["lease"], _successful_result()
    )
    second = task_store.record_execution_result(
        record["task_id"], claimed["lease"], _successful_result()
    )
    assert first["status"] == "RECORDED"
    assert second["status"] == "REJECTED"


def test_cancellation_invalidates_active_lease(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    claimed = task_store.claim_task(record["task_id"])

    cancelled = task_store.update_task(record["task_id"], "CANCELLED")
    assert cancelled["status"] == "UPDATED"

    result = task_store.record_execution_result(
        record["task_id"], claimed["lease"], _successful_result()
    )
    assert result["status"] == "REJECTED"
    assert task_store.get_tasks()["tasks"][0]["status"] == "CANCELLED"


def test_in_progress_task_is_not_reclaimed_after_lease_registry_loss(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    claimed = task_store.claim_task(record["task_id"])
    assert claimed["status"] == "CLAIMED"

    # Simulate a process restart: persisted task remains, process-local
    # capabilities disappear. IN_PROGRESS must not be executed again.
    task_store._ACTIVE_TASK_LEASES.clear()

    result = task_store.claim_task(record["task_id"])
    assert result["status"] == "REJECTED"
    assert task_store.get_tasks()["tasks"][0]["status"] == "IN_PROGRESS"


def test_completion_requires_verified_evidence(isolated_store):
    record = task_store.save_tasks([sample_task()])["tasks"][0]
    claimed = task_store.claim_task(record["task_id"])

    invalid = _successful_result()
    invalid["evidence"]["verified"] = False

    with pytest.raises(ValueError):
        task_store.record_execution_result(
            record["task_id"], claimed["lease"], invalid
        )

    assert task_store.get_tasks()["tasks"][0]["status"] == "IN_PROGRESS"

def test_public_task_responses_hide_internal_lease_metadata(isolated_store):
    internal_fields = {
        "execution_lease_hash",
        "execution_lease_expires_at",
    }

    saved = task_store.save_tasks([sample_task()])
    record = saved["tasks"][0]
    assert internal_fields.isdisjoint(record)

    claimed = task_store.claim_task(record["task_id"])
    assert claimed["status"] == "CLAIMED"
    assert internal_fields.isdisjoint(claimed["task"])

    listed = task_store.get_tasks()
    assert internal_fields.isdisjoint(listed["tasks"][0])

    recorded = task_store.record_execution_result(
        record["task_id"], claimed["lease"], _successful_result()
    )
    assert recorded["status"] == "RECORDED"
    assert internal_fields.isdisjoint(recorded["task"])
