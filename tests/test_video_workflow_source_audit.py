import json
import tempfile
import unittest
from pathlib import Path

from integrations.media_generation.workflow_source_audit import (
    OFFICIAL_SOURCES,
    audit_official_workflow_template,
)


class WorkflowSourceAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source_dir = self.root / "workflows" / "video" / "source_templates"
        self.source_dir.mkdir(parents=True)
        self.path = self.source_dir / "template.json"
        self.source = OFFICIAL_SOURCES[("wan2_1", "text_to_video")]

    def tearDown(self):
        self.temp.cleanup()

    def write_template(self, nodes=None):
        document = {
            "nodes": nodes or [
                {
                    "id": 1,
                    "type": "SaveVideo",
                    "properties": {
                        "models": [{
                            "name": "example.safetensors",
                            "directory": "diffusion_models",
                            "url": "https://huggingface.co/example/model",
                        }]
                    },
                }
            ]
        }
        self.path.write_text(json.dumps(document), encoding="utf-8")

    def audit(self, **overrides):
        args = {
            "path": self.path,
            "nexus_root": self.root,
            "model_id": "wan2_1",
            "mode": "text_to_video",
            "source_url": self.source,
        }
        args.update(overrides)
        return audit_official_workflow_template(**args)

    def test_valid_template_is_audited_as_non_executable(self):
        self.write_template()
        result = self.audit()
        self.assertEqual(result["format"], "comfyui_ui_workflow")
        self.assertFalse(result["executable"])
        self.assertEqual(result["status"], "source_audited_api_export_required")
        self.assertEqual(len(result["sha256"]), 64)

    def test_unapproved_source_is_rejected(self):
        self.write_template()
        with self.assertRaises(ValueError):
            self.audit(source_url="https://example.invalid/workflow.json")

    def test_wrong_model_and_mode_pair_is_rejected(self):
        self.write_template()
        with self.assertRaises(ValueError):
            self.audit(model_id="ltx_2_5")

    def test_path_outside_source_directory_is_rejected(self):
        outside = self.root / "outside.json"
        outside.write_text('{"nodes":[{"id":1,"type":"SaveVideo"}]}')
        with self.assertRaises(ValueError):
            self.audit(path=outside)

    def test_duplicate_node_ids_are_rejected(self):
        self.write_template([
            {"id": 1, "type": "KSampler", "properties": {}},
            {"id": 1, "type": "SaveVideo", "properties": {}},
        ])
        with self.assertRaises(ValueError):
            self.audit()

    def test_model_url_outside_huggingface_is_rejected(self):
        self.write_template([{
            "id": 1,
            "type": "SaveVideo",
            "properties": {
                "models": [{
                    "name": "model.safetensors",
                    "directory": "diffusion_models",
                    "url": "https://evil.invalid/model",
                }]
            },
        }])
        with self.assertRaises(ValueError):
            self.audit()

    def test_missing_video_output_node_is_rejected(self):
        self.write_template([{
            "id": 1, "type": "KSampler", "properties": {}
        }])
        with self.assertRaises(ValueError):
            self.audit()

    def test_invalid_json_is_rejected(self):
        self.path.write_text("{invalid", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.audit()


if __name__ == "__main__":
    unittest.main()
