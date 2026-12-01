import unittest
from unittest.mock import patch

from tools import mcp_approval


class MCPApprovalCapabilityTests(unittest.TestCase):
    def setUp(self):
        mcp_approval._ACTIVE_CAPABILITIES.clear()
        self.config = {
            "enabled": True,
            "type": "stdio",
            "command": "mock-server",
            "args": [],
        }

    def tearDown(self):
        mcp_approval._ACTIVE_CAPABILITIES.clear()

    def issue(self, operation="call_tool", tool_name="lookup", arguments=None):
        with patch.object(mcp_approval, "approve_tool_call", return_value=True):
            return mcp_approval.issue_mcp_approval(
                operation, "test-server", self.config,
                tool_name, arguments if arguments is not None else {},
            )

    def consume(self, capability, operation="call_tool",
                tool_name="lookup", arguments=None):
        return mcp_approval.consume_mcp_approval(
            capability, operation, "test-server", self.config,
            tool_name, arguments if arguments is not None else {},
        )

    def test_missing_capability_rejected(self):
        with self.assertRaises(PermissionError):
            self.consume(None)

    def test_forged_capability_rejected(self):
        class ForgedCapability:
            _nonce = "not-issued"
        with self.assertRaises(PermissionError):
            self.consume(ForgedCapability())

    def test_expired_capability_rejected(self):
        with patch.object(mcp_approval.time, "monotonic", return_value=100.0):
            capability = self.issue()
        with patch.object(mcp_approval.time, "monotonic", return_value=190.0):
            with self.assertRaises(PermissionError):
                self.consume(capability)

    def test_wrong_operation_rejected(self):
        capability = self.issue()
        with self.assertRaises(PermissionError):
            self.consume(capability, operation="list_tools")

    def test_wrong_server_rejected(self):
        capability = self.issue()
        with self.assertRaises(PermissionError):
            mcp_approval.consume_mcp_approval(
                capability, "call_tool", "other-server",
                self.config, "lookup", {},
            )

    def test_changed_config_rejected(self):
        capability = self.issue()
        changed = {**self.config, "command": "different-server"}
        with self.assertRaises(PermissionError):
            mcp_approval.consume_mcp_approval(
                capability, "call_tool", "test-server",
                changed, "lookup", {},
            )

    def test_changed_tool_name_rejected(self):
        capability = self.issue()
        with self.assertRaises(PermissionError):
            self.consume(capability, tool_name="different-tool")

    def test_changed_arguments_rejected(self):
        capability = self.issue(arguments={"query": "original"})
        with self.assertRaises(PermissionError):
            self.consume(capability, arguments={"query": "modified"})

    def test_capability_is_single_use(self):
        capability = self.issue()
        self.assertTrue(self.consume(capability))
        with self.assertRaises(PermissionError):
            self.consume(capability)

    def test_denied_approval_issues_no_capability(self):
        with patch.object(mcp_approval, "approve_tool_call", return_value=False):
            capability = mcp_approval.issue_mcp_approval(
                "call_tool", "test-server", self.config, "lookup", {},
            )
        self.assertIsNone(capability)

    def test_list_tools_capability(self):
        with patch.object(mcp_approval, "approve_tool_call", return_value=True):
            capability = mcp_approval.issue_mcp_approval(
                "list_tools", "test-server", self.config,
            )
        self.assertTrue(
            mcp_approval.consume_mcp_approval(
                capability, "list_tools", "test-server", self.config,
            )
        )

    def test_call_tool_capability_is_argument_bound(self):
        arguments = {"symbol": "XAUUSD"}
        capability = self.issue(arguments=arguments)
        self.assertTrue(self.consume(capability, arguments=arguments))


if __name__ == "__main__":
    unittest.main()
