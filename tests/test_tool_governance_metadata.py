import unittest
from unittest.mock import patch

from core.tool_governance import authorize_autonomous_tool


class FakeCoordinator:
    def __init__(self):
        self.checks = 0

    def _check_stop(self):
        self.checks += 1


class FakeAgent:
    def __init__(self, permitted=True):
        self.autonomy = FakeCoordinator()
        self.permitted = permitted

    def _tool_allowed(self, name):
        return self.permitted


class ToolGovernanceMetadataTests(unittest.TestCase):
    def setUp(self):
        self.policy = {
            "autonomy": {"autonomous_task_execution": True},
            "safety": {
                "require_existing_tool_permissions": True,
                "automatic_dangerous_tool_execution": False,
                "require_emergency_stop_check": True,
            },
        }
        self.metadata = {
            "risk_level": "read_only",
            "capabilities": ("filesystem.read",),
            "autonomous": True,
            "requires_approval": False,
            "idempotent": True,
        }

    def test_missing_metadata_fails_closed(self):
        with patch("tools.manager.get_available_tools", return_value=["read_file"]), \
             patch("tools.manager.get_tool_metadata", return_value=None), \
             patch("core.tool_governance._load_policy", return_value=self.policy):
            allowed, reason = authorize_autonomous_tool(FakeAgent(), "read_file")
        self.assertFalse(allowed)
        self.assertIn("metadata", reason.lower())

    def test_registered_low_risk_tool_passes_all_gates(self):
        agent = FakeAgent()
        with patch("tools.manager.get_available_tools", return_value=["read_file"]), \
             patch("tools.manager.get_tool_metadata", return_value=self.metadata), \
             patch("core.tool_governance._load_policy", return_value=self.policy):
            allowed, _reason = authorize_autonomous_tool(agent, "read_file")
        self.assertTrue(allowed)
        self.assertEqual(agent.autonomy.checks, 1)

    def test_consequential_capability_is_rejected(self):
        metadata = {
            **self.metadata,
            "capabilities": ("wallet.sign",),
        }
        with patch("tools.manager.get_available_tools", return_value=["read_file"]), \
             patch("tools.manager.get_tool_metadata", return_value=metadata), \
             patch("core.tool_governance._load_policy", return_value=self.policy):
            allowed, reason = authorize_autonomous_tool(FakeAgent(), "read_file")
        self.assertFalse(allowed)
        self.assertIn("consequential", reason.lower())

    def test_financial_capability_is_rejected_even_if_policy_flag_is_enabled(self):
        self.policy["safety"]["automatic_financial_actions"] = True
        metadata = {
            **self.metadata,
            "capabilities": ("financial.transfer",),
        }
        with patch("tools.manager.get_available_tools", return_value=["read_file"]), \
             patch("tools.manager.get_tool_metadata", return_value=metadata), \
             patch("core.tool_governance._load_policy", return_value=self.policy):
            allowed, reason = authorize_autonomous_tool(FakeAgent(), "read_file")
        self.assertFalse(allowed)
        self.assertIn("consequential", reason.lower())

    def test_account_permission_is_required(self):
        agent = FakeAgent(permitted=False)
        with patch("tools.manager.get_available_tools", return_value=["read_file"]), \
             patch("tools.manager.get_tool_metadata", return_value=self.metadata), \
             patch("core.tool_governance._load_policy", return_value=self.policy):
            allowed, reason = authorize_autonomous_tool(agent, "read_file")
        self.assertFalse(allowed)
        self.assertIn("permission", reason.lower())
        self.assertEqual(agent.autonomy.checks, 0)


if __name__ == "__main__":
    unittest.main()
