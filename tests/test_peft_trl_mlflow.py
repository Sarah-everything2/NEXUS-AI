import tempfile
import unittest
from pathlib import Path

from integrations.evolution.peft_trl_mlflow import (
    TrainingSafetyError,
    curate_training_examples,
    train_candidate,
    save_candidate,
    register_adapter_candidate,
    log_evaluation_report_to_mlflow,
)


class TrainingSafetyTests(unittest.TestCase):
    def test_unapproved_or_untrusted_data_is_excluded(self):
        examples = [
            {"prompt": "A", "response": "B", "approved": True, "trusted": True, "provenance": "test"},
            {"prompt": "C", "response": "D", "approved": False, "trusted": True, "provenance": "test"},
            {"prompt": "E", "response": "F", "approved": True, "trusted": False, "provenance": "test"},
        ]
        self.assertEqual(
            curate_training_examples(examples),
            [{"prompt": "A", "response": "B"}],
        )

    def test_secret_bearing_examples_are_excluded(self):
        examples = [{
            "prompt": "api_key=SECRET",
            "response": "unsafe",
            "approved": True,
            "trusted": True,
            "provenance": "test",
        }]
        self.assertEqual(curate_training_examples(examples), [])

    def test_training_requires_explicit_approval(self):
        class Trainer:
            called = False
            def train(self):
                self.called = True

        trainer = Trainer()
        with self.assertRaises(TrainingSafetyError):
            train_candidate(trainer, [{"prompt": "x"}], approved=False)
        self.assertFalse(trainer.called)

    def test_legacy_candidate_saving_is_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            with self.assertRaises(TrainingSafetyError):
                save_candidate(
                    "adapter-v1", "base-model", {"score": 1},
                    path, evaluated=True
                )
            self.assertFalse(path.exists())

    def test_adapter_uses_existing_evolution_engine(self):
        class FakeEngine:
            def register_adapter_candidate(self, candidate_id, metadata,
                                           baseline, candidate, metric):
                self.received = (candidate_id, metadata, baseline, candidate, metric)
                return {"candidate_id": candidate_id, "production_model_changed": False}

        engine = FakeEngine()
        baseline = lambda **kwargs: "baseline"
        candidate = lambda **kwargs: "candidate"
        metric = lambda expected, actual: 1.0

        result = register_adapter_candidate(
            engine, "adapter-v1", "base-model", "adapters/adapter-v1",
            baseline, candidate, metric, training_examples=12
        )
        self.assertEqual(result["candidate_id"], "adapter-v1")
        self.assertEqual(engine.received[1]["framework"], "peft")
        self.assertFalse(engine.received[1]["production_promotion"])
        self.assertEqual(engine.received[1]["training_examples"], 12)

    def test_adapter_requires_existing_engine_lifecycle(self):
        with self.assertRaises(TypeError):
            register_adapter_candidate(
                object(), "adapter-v1", "base-model", "adapter-path",
                lambda **kwargs: None, lambda **kwargs: None,
                lambda expected, actual: 1.0
            )

    def test_training_rejects_mixed_approved_and_unapproved_data(self):
        class Trainer:
            called = False
            def train(self):
                self.called = True

        trainer = Trainer()
        examples = [
            {"prompt": "safe", "response": "answer", "approved": True,
             "trusted": True, "provenance": "verified"},
            {"prompt": "unsafe", "response": "answer", "approved": False,
             "trusted": True, "provenance": "verified"},
        ]
        with self.assertRaises(TrainingSafetyError):
            train_candidate(trainer, examples, approved=True)
        self.assertFalse(trainer.called)


    def test_mlflow_rejects_unverified_evaluation_report(self):
        with self.assertRaises(TrainingSafetyError):
            log_evaluation_report_to_mlflow(
                {"candidate_id": "candidate-1", "passed": True},
                "base-model"
            )

    def test_mlflow_rejects_passed_report_with_incomplete_cases(self):
        report = {
            "candidate_id": "candidate-1",
            "passed": True,
            "baseline_score": 0.8,
            "candidate_score": 0.9,
            "improvement": 0.1,
            "cases": 10,
            "cases_evaluated": 9,
            "errors": [],
            "evaluation_dataset_sha256": "a" * 64,
            "evaluation_integrity": {
                "approved_cases_only": True,
                "training_overlap_checked": True,
                "dataset_fingerprint_recorded": True,
                "dataset_unchanged_during_evaluation": True,
            },
        }
        with self.assertRaises(TrainingSafetyError):
            log_evaluation_report_to_mlflow(report, "base-model")

    def test_mlflow_logs_integrity_checked_report(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        report = {
            "candidate_id": "candidate-1",
            "passed": True,
            "baseline_score": 0.80,
            "candidate_score": 0.90,
            "improvement": 0.10,
            "cases": 10,
            "cases_evaluated": 10,
            "errors": [],
            "evaluation_dataset_sha256": "a" * 64,
            "evaluation_integrity": {
                "approved_cases_only": True,
                "training_overlap_checked": True,
                "dataset_fingerprint_recorded": True,
                "dataset_unchanged_during_evaluation": True,
            },
        }
        fake_mlflow = MagicMock()
        fake_mlflow.start_run.return_value.__enter__ = MagicMock()
        fake_mlflow.start_run.return_value.__exit__ = MagicMock(return_value=False)

        with patch.dict(sys.modules, {"mlflow": fake_mlflow}):
            result = log_evaluation_report_to_mlflow(report, "base-model")

        self.assertTrue(result["logged"])
        self.assertTrue(result["evaluation_passed"])
        self.assertFalse(result["production_model_changed"])
        fake_mlflow.log_metrics.assert_called_once()
        logged = fake_mlflow.log_metrics.call_args.args[0]
        self.assertEqual(logged["candidate_score"], 0.90)


if __name__ == "__main__":
    unittest.main()
