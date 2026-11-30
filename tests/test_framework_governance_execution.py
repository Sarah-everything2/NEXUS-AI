import unittest
from unittest.mock import AsyncMock, patch

from integrations.agents.framework_adapters import _invoke, build_framework_model


class FakeCoordinator:
    def __init__(self, stopped=False):
        self.stopped = stopped
        self.checks = 0

    def _check_stop(self):
        self.checks += 1
        if self.stopped:
            raise RuntimeError("Autonomous cycle stopped.")


class FakeNexusAgent:
    def __init__(self, stopped=False):
        self.autonomy = FakeCoordinator(stopped)
        self.use_tool = AsyncMock(return_value="MOCK_READ_ONLY_RESULT")

    def _tool_allowed(self, name):
        return name == "read_file"


class FrameworkGovernanceExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_permitted_read_only_tool_reaches_nexus_executor(self):
        agent = FakeNexusAgent()
        with patch("core.agent.AUTONOMOUS_SAFE_TOOLS", frozenset({"read_file"})), \
             patch("core.agent.get_available_tools", return_value=["read_file"]):
            with patch("integrations.agents.framework_adapters._autonomy_policy_enabled", return_value=True):
                result = await _invoke(agent, "read_file", {"path": "MOCK_ONLY.txt"})

        self.assertEqual(result, "MOCK_READ_ONLY_RESULT")
        agent.use_tool.assert_awaited_once_with(
            "read_file", _autonomous=True, path="MOCK_ONLY.txt"
        )
        self.assertGreaterEqual(agent.autonomy.checks, 2)

    async def test_unapproved_tool_never_reaches_executor(self):
        agent = FakeNexusAgent()
        with patch("core.agent.AUTONOMOUS_SAFE_TOOLS", frozenset({"delete_file"})), \
             patch("core.agent.get_available_tools", return_value=["delete_file"]):
            with patch("integrations.agents.framework_adapters._autonomy_policy_enabled", return_value=True):
                with self.assertRaises(PermissionError):
                    await _invoke(agent, "delete_file", {"path": "MOCK_ONLY.txt"})
        agent.use_tool.assert_not_awaited()

    async def test_emergency_stop_blocks_executor(self):
        agent = FakeNexusAgent(stopped=True)
        with patch("core.agent.AUTONOMOUS_SAFE_TOOLS", frozenset({"read_file"})), \
             patch("core.agent.get_available_tools", return_value=["read_file"]):
            with patch("integrations.agents.framework_adapters._autonomy_policy_enabled", return_value=True):
                with self.assertRaisesRegex(RuntimeError, "stopped"):
                    await _invoke(agent, "read_file", {"path": "MOCK_ONLY.txt"})
        agent.use_tool.assert_not_awaited()

    def test_model_builder_rejects_malformed_configuration(self):
        with self.assertRaises(ValueError):
            build_framework_model("pydanticai", {"model": ""})
        with self.assertRaises(ValueError):
            build_framework_model("smolagents", {"api_base": "file:///unsafe"})
        with self.assertRaises(ValueError):
            build_framework_model("unknown", {})


if __name__ == "__main__":
    unittest.main()
