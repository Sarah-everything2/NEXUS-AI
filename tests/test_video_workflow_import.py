import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from integrations.media_generation import workflow_import as importer


class WorkflowImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.api_root = self.root / "api"
        self.api_root.mkdir()
        self.models = self.root / "models"
        self.models.mkdir()

        self.model_dir = self.models / "diffusion_models"
        self.model_dir.mkdir()
        (self.model_dir / "test_model.safetensors").write_bytes(b"model")

        self.api_file = self.api_root / "test_api.json"
        self.api_file.write_text(json.dumps({
            "1": {
                "class_type": "UNETLoader",
                "inputs": {"unet_name": "test_model.safetensors"},
            },
            "2": {
                "class_type": "SaveVideo",
                "inputs": {"images": ["1", 0]},
            },
        }), encoding="utf-8")

        self.source_file = self.root / "source.json"
        self.source_file.write_text('{"nodes":[]}', encoding="utf-8")

        self.original_api_root = importer.API_ROOT
        self.original_source_root = importer.SOURCE_ROOT
        self.original_root = importer.ROOT
        self.original_sources = importer.SOURCE_FILES
        self.original_hashes = importer.EXPECTED_SOURCE_HASHES

        importer.API_ROOT = self.api_root
        importer.SOURCE_ROOT = self.root
        importer.ROOT = self.root
        importer.SOURCE_FILES = {
            ("wan2_1", "text_to_video"): "source.json"
        }
        importer.EXPECTED_SOURCE_HASHES = {
            ("wan2_1", "text_to_video"): "a" * 64
        }

        self.audit_report = {
            "sha256": "a" * 64,
            "models": [{
                "name": "test_model.safetensors",
                "directory": "diffusion_models",
            }],
        }

        self.audit_patch = patch.object(
            importer,
            "audit_official_workflow_template",
            return_value=self.audit_report,
        )
        self.audit_patch.start()

        self.source_patch = patch.dict(
            importer.OFFICIAL_SOURCES,
            {("wan2_1", "text_to_video"): "https://example.invalid/source"},
        )
        self.source_patch.start()

    def tearDown(self):
        self.audit_patch.stop()
        self.source_patch.stop()
        importer.API_ROOT = self.original_api_root
        importer.SOURCE_ROOT = self.original_source_root
        importer.ROOT = self.original_root
        importer.SOURCE_FILES = self.original_sources
        importer.EXPECTED_SOURCE_HASHES = self.original_hashes
        self.temp.cleanup()

    def validate(self, **overrides):
        args = {
            "api_path": self.api_file,
            "model_id": "wan2_1",
            "mode": "text_to_video",
            "model_root": self.models,
            "comfyui_version": "test-version",
        }
        args.update(overrides)
        return importer.validate_api_export(**args)

    def test_valid_export_is_validated_but_not_approved(self):
        report = self.validate()
        self.assertEqual(report["compatibility_status"], "validated")
        self.assertFalse(report["approved"])
        self.assertFalse(report["executable"])
        self.assertFalse(report["submission_permitted"])
        self.assertEqual(len(report["required_models"]), 1)

    def test_api_file_outside_approved_directory_is_rejected(self):
        outside = self.root / "outside.json"
        outside.write_text(self.api_file.read_text(), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.validate(api_path=outside)

    def test_missing_version_is_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(comfyui_version="")

    def test_unknown_model_mode_pair_is_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(model_id="unknown")

    def test_changed_source_fingerprint_is_rejected(self):
        self.audit_report["sha256"] = "b" * 64
        with self.assertRaises(ValueError):
            self.validate()

    def test_api_workflow_without_video_output_is_rejected(self):
        self.api_file.write_text(json.dumps({
            "1": {"class_type": "UNETLoader", "inputs": {}}
        }), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.validate()

    def test_missing_required_model_is_rejected(self):
        (self.model_dir / "test_model.safetensors").unlink()
        with self.assertRaises((ValueError, FileNotFoundError)):
            self.validate()

    def test_api_graph_must_reference_required_model(self):
        self.api_file.write_text(json.dumps({
            "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "other.safetensors"}},
            "2": {"class_type": "SaveVideo", "inputs": {}},
        }), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.validate()

    def test_ui_workflow_is_not_accepted_as_api_workflow(self):
        self.api_file.write_text(json.dumps({
            "nodes": [{"id": 1, "type": "SaveVideo"}]
        }), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.validate()


if __name__ == "__main__":
    unittest.main()
