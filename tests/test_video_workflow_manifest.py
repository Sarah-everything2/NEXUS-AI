import tempfile
import unittest
from pathlib import Path

from integrations.media_generation.workflow_manifest import (
    evaluate_workflow_readiness,
    get_workflow_manifest,
    list_workflow_manifests,
    validate_manifest_registry,
)


class WorkflowManifestTests(unittest.TestCase):
    def test_registry_integrity(self):
        self.assertTrue(validate_manifest_registry())

    def test_all_initial_models_are_unapproved(self):
        for manifest in list_workflow_manifests():
            self.assertIs(manifest["approved"], False)
            self.assertEqual(manifest["compatibility_status"], "not_imported")

    def test_manifest_records_are_copies(self):
        manifest = get_workflow_manifest("wan2_1")
        manifest["approved"] = True
        self.assertFalse(get_workflow_manifest("wan2_1")["approved"])

    def test_unknown_model_rejected(self):
        with self.assertRaises(KeyError):
            get_workflow_manifest("unknown")

    def test_unverified_workflow_is_blocked(self):
        manifest = get_workflow_manifest("wan2_1")
        with tempfile.TemporaryDirectory() as temp:
            result = evaluate_workflow_readiness(
                manifest, nexus_root=temp, mode="text_to_video"
            )
        self.assertFalse(result["ready"])
        self.assertTrue(result["reasons"])

    def test_unapproved_model_is_blocked(self):
        manifest = get_workflow_manifest("wan2_1")
        manifest["compatibility_status"] = "validated"
        manifest["approved"] = False
        with tempfile.TemporaryDirectory() as temp:
            result = evaluate_workflow_readiness(
                manifest, nexus_root=temp, mode="text_to_video"
            )
        self.assertFalse(result["ready"])
        self.assertTrue(any("approval" in reason.lower() for reason in result["reasons"]))

    def test_unsupported_mode_is_blocked(self):
        manifest = get_workflow_manifest("wan2_1")
        with tempfile.TemporaryDirectory() as temp:
            result = evaluate_workflow_readiness(
                manifest, nexus_root=temp, mode="audio_to_video"
            )
        self.assertFalse(result["ready"])
        self.assertTrue(any("mode" in reason.lower() for reason in result["reasons"]))

    def test_missing_custom_node_blocks_readiness(self):
        manifest = get_workflow_manifest("wan2_1")
        manifest["required_custom_nodes"] = [{
            "repository": "https://example.invalid/custom-node",
            "revision": "abc123",
        }]
        with tempfile.TemporaryDirectory() as temp:
            result = evaluate_workflow_readiness(
                manifest, nexus_root=temp, mode="text_to_video"
            )
        self.assertFalse(result["ready"])
        self.assertTrue(any("custom node" in reason.lower() for reason in result["reasons"]))

    def test_unpinned_comfyui_version_blocks_readiness(self):
        manifest = get_workflow_manifest("wan2_1")
        with tempfile.TemporaryDirectory() as temp:
            result = evaluate_workflow_readiness(
                manifest, nexus_root=temp, mode="text_to_video",
                comfyui_version="latest",
            )
        self.assertFalse(result["ready"])
        self.assertTrue(any("version" in reason.lower() for reason in result["reasons"]))

    def test_workflow_path_traversal_is_blocked(self):
        manifest = get_workflow_manifest("wan2_1")
        manifest["workflow_files"] = {
            "text_to_video": "workflows/video/../../../../outside.json"
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "workflows" / "video").mkdir(parents=True)
            result = evaluate_workflow_readiness(
                manifest, nexus_root=root, mode="text_to_video"
            )
        self.assertFalse(result["ready"])
        self.assertTrue(any("path" in reason.lower() for reason in result["reasons"]))


if __name__ == "__main__":
    unittest.main()
