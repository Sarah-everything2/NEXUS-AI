import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from integrations.agents import AgentRuntime
from integrations.agents.framework_adapters import _invoke, run_framework


class FrameworkAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_frameworks_are_disabled_by_default(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = AgentRuntime(Path(folder) / "missing.json", environ={})
            with self.assertRaisesRegex(RuntimeError, "disabled"):
                await runtime.run_framework("smolagents", object(), "task", object())
            with self.assertRaisesRegex(RuntimeError, "disabled"):
                await runtime.run_framework("pydanticai", object(), "task", object())

    async def test_unknown_framework_is_rejected(self):
        with self.assertRaises(ValueError):
            await run_framework("unknown", object(), "task", object())

    async def test_tool_without_governance_permission_is_rejected(self):
        agent = type("FakeAgent", (), {
            "autonomy": type(
                "FakeCoordinator", (),
                {"_check_stop": lambda self: None}
            )(),
            "_tool_allowed": lambda self, name: True,
            "use_tool": AsyncMock(return_value="should-not-run"),
        })()
        with patch("core.tool_governance.get_autonomous_tools", return_value=["read_file"]), \
             patch("integrations.agents.framework_adapters._autonomy_policy_enabled", return_value=True):
            with self.assertRaises(PermissionError):
                await _invoke(agent, "delete_file", {})
        agent.use_tool.assert_not_awaited()

    async def test_permitted_tool_uses_existing_nexus_executor(self):
        agent = type("FakeAgent", (), {
            "autonomy": type(
                "FakeCoordinator", (),
                {"_check_stop": lambda self: None}
            )(),
            "_tool_allowed": lambda self, name: name == "read_file",
            "use_tool": AsyncMock(return_value="contents"),
        })()
        with patch("core.tool_governance.get_autonomous_tools", return_value=["read_file"]), \
             patch("integrations.agents.framework_adapters._autonomy_policy_enabled", return_value=True):
            result = await _invoke(agent, "read_file", {"path": "README.md"})
        self.assertEqual(result, "contents")
        agent.use_tool.assert_awaited_once_with(
            "read_file", _autonomous=True, path="README.md"
        )


    async def test_emergency_stop_blocks_permitted_tool(self):
        coordinator = type(
            "FakeCoordinator", (),
            {"_check_stop": lambda self: (_ for _ in ()).throw(
                RuntimeError("Autonomous cycle stopped.")
            )}
        )()
        agent = type("FakeAgent", (), {
            "autonomy": coordinator,
            "_tool_allowed": lambda self, name: True,
            "use_tool": AsyncMock(return_value="should-not-run"),
        })()

        with patch("core.tool_governance.get_autonomous_tools", return_value=["read_file"]), \
             patch("integrations.agents.framework_adapters._autonomy_policy_enabled", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "stopped"):
                await _invoke(agent, "read_file", {"path": "README.md"})

        agent.use_tool.assert_not_awaited()

    async def test_emergency_stop_is_checked_before_tool_execution(self):
        class FakeCoordinator:
            def __init__(self):
                self.checks = 0

            def _check_stop(self):
                self.checks += 1
                if self.checks >= 3:
                    raise RuntimeError("Autonomous cycle stopped.")

        coordinator = FakeCoordinator()
        agent = type("FakeAgent", (), {
            "autonomy": coordinator,
            "_tool_allowed": lambda self, name: name == "read_file",
            "use_tool": AsyncMock(return_value="should-not-run"),
        })()

        with patch("core.tool_governance.get_autonomous_tools", return_value=["read_file"]), \
             patch("integrations.agents.framework_adapters._autonomy_policy_enabled", return_value=True):
            with self.assertRaises((RuntimeError, PermissionError)):
                await _invoke(agent, "read_file", {"path": "README.md"})

        agent.use_tool.assert_not_awaited()

    async def test_role_denial_blocks_tool(self):
        agent = type("FakeAgent", (), {
            "autonomy": type(
                "FakeCoordinator", (),
                {"_check_stop": lambda self: None}
            )(),
            "_tool_allowed": lambda self, name: False,
            "use_tool": AsyncMock(return_value="should-not-run"),
        })()
        with patch("core.tool_governance.get_autonomous_tools", return_value=["read_file"]), \
             patch("integrations.agents.framework_adapters._autonomy_policy_enabled", return_value=True):
            with self.assertRaises(PermissionError):
                await _invoke(agent, "read_file", {})
        agent.use_tool.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
