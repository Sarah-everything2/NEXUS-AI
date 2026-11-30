import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from integrations.media_generation import engine


class TestMediaEngineLifecycle(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.job_file = Path(self.temp_dir.name) / "jobs.json"
        self.file_patch = patch.object(engine, "JOB_FILE", self.job_file)
        self.file_patch.start()

    def tearDown(self):
        self.file_patch.stop()
        self.temp_dir.cleanup()

    def seed_job(self, status="QUEUED", prompt_id="prompt-123"):
        job = {
            "job_id": "a" * 32,
            "client_id": "b" * 32,
            "prompt_id": prompt_id,
            "workflow_path": "test-workflow.json",
            "engine": "ComfyUI",
            "mode": "LOCAL_ONLY",
            "status": status,
            "created_at": 1000,
            "updated_at": 1000,
        }
        engine._save_jobs([job])
        return job

    def test_submission_saves_queued_job(self):
        with patch.object(
            engine.client, "load_workflow",
            return_value=({}, "test-workflow.json")
        ), patch.object(
            engine.client, "submit_workflow",
            return_value={"prompt_id": "prompt-123"}
        ) as submit:
            result = engine.local_video_generate("workflow.json")

        self.assertEqual(result["status"], "QUEUED")
        self.assertEqual(result["job"]["prompt_id"], "prompt-123")
        self.assertEqual(engine._read_jobs()[0]["status"], "QUEUED")
        submit.assert_called_once()

    def test_uncertain_submission_is_not_retried(self):
        with patch.object(
            engine.client, "load_workflow",
            return_value=({}, "test-workflow.json")
        ), patch.object(
            engine.client, "submit_workflow",
            side_effect=TimeoutError("simulated timeout")
        ) as submit:
            result = engine.local_video_generate("workflow.json")

        self.assertEqual(result["status"], "SUBMISSION_UNKNOWN")
        self.assertEqual(engine._read_jobs()[0]["status"], "SUBMISSION_UNKNOWN")
        submit.assert_called_once()

        with patch.object(engine.client, "get_history") as history:
            status = engine.local_video_job_status(
                result["job"]["job_id"]
            )

        self.assertEqual(status["status"], "SUBMISSION_UNKNOWN")
        history.assert_not_called()

    def test_no_submission_if_initial_job_save_fails(self):
        with patch.object(
            engine.client, "load_workflow",
            return_value=({}, "test-workflow.json")
        ), patch.object(
            engine, "_save_jobs",
            side_effect=OSError("simulated disk failure")
        ), patch.object(
            engine.client, "submit_workflow"
        ) as submit:
            with self.assertRaises(OSError):
                engine.local_video_generate("workflow.json")

        submit.assert_not_called()

    def test_queued_job_can_become_processing(self):
        job = self.seed_job("QUEUED")

        with patch.object(
            engine.client, "get_history",
            return_value={
                "prompt-123": {
                    "status": {"status_str": "running"},
                    "outputs": {},
                }
            }
        ):
            result = engine.local_video_job_status(job["job_id"])

        self.assertEqual(result["status"], "PROCESSING")
        self.assertEqual(engine._read_jobs()[0]["status"], "PROCESSING")

    def test_processing_job_can_become_completed(self):
        job = self.seed_job("PROCESSING")

        with patch.object(
            engine.client, "get_history",
            return_value={
                "prompt-123": {
                    "status": {
                        "status_str": "success",
                        "completed": True,
                    },
                    "outputs": {"1": {"videos": []}},
                }
            }
        ):
            result = engine.local_video_job_status(job["job_id"])

        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(engine._read_jobs()[0]["status"], "COMPLETED")

    def test_completed_job_cannot_revert(self):
        job = self.seed_job("COMPLETED")

        with patch.object(engine.client, "get_history") as history:
            result = engine.local_video_job_status(job["job_id"])

        self.assertEqual(result["status"], "COMPLETED")
        history.assert_not_called()

    def test_failed_job_cannot_revert(self):
        job = self.seed_job("FAILED")

        with patch.object(engine.client, "get_history") as history:
            result = engine.local_video_job_status(job["job_id"])

        self.assertEqual(result["status"], "FAILED")
        history.assert_not_called()

    def test_invalid_job_id_rejected(self):
        with self.assertRaises(ValueError):
            engine.local_video_job_status("../invalid")

    def test_unknown_job_rejected(self):
        with self.assertRaises(KeyError):
            engine.local_video_job_status("a" * 32)

    def test_boolean_limit_rejected(self):
        with self.assertRaises(ValueError):
            engine.local_video_list_jobs(True)

    def test_job_list_limit_works(self):
        engine._save_jobs([
            {"job_id": "1", "created_at": 1},
            {"job_id": "2", "created_at": 2},
        ])

        result = engine.local_video_list_jobs(1)

        self.assertEqual(result["total"], 2)
        self.assertEqual(len(result["jobs"]), 1)
        self.assertEqual(result["jobs"][0]["job_id"], "2")


    def test_stale_status_update_cannot_regress_processing(self):
        job = self.seed_job("PROCESSING")

        result = engine._update_job(job["job_id"], status="QUEUED")

        self.assertEqual(result["status"], "PROCESSING")
        self.assertEqual(engine._read_jobs()[0]["status"], "PROCESSING")

    def test_terminal_status_cannot_be_overwritten(self):
        job = self.seed_job("COMPLETED")

        result = engine._update_job(job["job_id"], status="FAILED")

        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(engine._read_jobs()[0]["status"], "COMPLETED")



    def test_missing_job_file_returns_empty_history(self):
        self.assertFalse(self.job_file.exists())
        self.assertEqual(engine._read_jobs(), [])

    def test_corrupt_job_file_fails_closed(self):
        self.job_file.write_text("{broken json", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "corrupt"):
            engine._read_jobs()

    def test_non_list_job_history_fails_closed(self):
        self.job_file.write_text('{"job": "record"}', encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "JSON list"):
            engine._read_jobs()

    def test_invalid_job_record_fails_closed(self):
        self.job_file.write_text(
            '[{"job_id": "valid"}, "invalid-record"]',
            encoding="utf-8",
        )

        with self.assertRaisesRegex(ValueError, "invalid record"):
            engine._read_jobs()


if __name__ == "__main__":
    unittest.main()
