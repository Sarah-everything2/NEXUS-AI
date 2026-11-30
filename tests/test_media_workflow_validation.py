import unittest
from integrations.media_generation.client import validate_api_workflow

class TestWorkflowValidation(unittest.TestCase):
    def test_valid_api_workflow(self):
        workflow = {"1": {"class_type": "TestNode", "inputs": {}}}
        self.assertEqual(validate_api_workflow(workflow), workflow)

    def test_empty_workflow_rejected(self):
        with self.assertRaises(ValueError):
            validate_api_workflow({})

    def test_ui_workflow_rejected(self):
        with self.assertRaises(ValueError):
            validate_api_workflow({"nodes": [], "links": []})

    def test_missing_class_type_rejected(self):
        with self.assertRaises(ValueError):
            validate_api_workflow({"1": {"inputs": {}}})

    def test_missing_inputs_rejected(self):
        with self.assertRaises(ValueError):
            validate_api_workflow({"1": {"class_type": "TestNode"}})

    def test_invalid_node_rejected(self):
        with self.assertRaises(ValueError):
            validate_api_workflow({"1": "invalid"})

    def test_invalid_node_id_rejected(self):
        with self.assertRaises(ValueError):
            validate_api_workflow({
                "../1": {"class_type": "TestNode", "inputs": {}}
            })

if __name__ == "__main__":
    unittest.main()
