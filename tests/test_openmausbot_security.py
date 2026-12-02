import unittest
from unittest.mock import AsyncMock, patch

from tools import manager


class FakeMCPManager:
    def __init__(self, config):
        self.config = config

    def validate_server(self, server_name, approved=False):
        if not approved:
            return {"status": "INVALID", "message": "Approval required."}
        config = self.config.get("mcpServers", {}).get(server_name, {})
        if config.get("enabled") is not True:
            return {"status": "INVALID", "message": "Server disabled."}
        return {"status": "VALID", "type": config.get("transport", "STDIO")}


class OpenMausBotSecurityTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.config = {
            "mcpServers": {
                "openmausbot": {
                    "enabled": True,
                    "allowed_tools": ["safe_lookup"],
                    "require_approval": True,
                }
            }
        }
        self.manager_patch = patch.object(
            manager, "MCPManager",
            side_effect=lambda: FakeMCPManager(self.config)
        )
        self.manager_patch.start()
        self.addCleanup(self.manager_patch.stop)

        self.cache_patch = patch.multiple(
            manager,
            _OPENMAUSBOT_DISCOVERED_TOOLS={"safe_lookup"},
            _OPENMAUSBOT_DISCOVERY_TIME=__import__("time").monotonic(),
            _OPENMAUSBOT_DISCOVERY_TTL=300,
            _OPENMAUSBOT_DISCOVERY_CONFIG_FINGERPRINT=(
                manager._openmausbot_config_fingerprint(
                    self.config["mcpServers"]["openmausbot"]
                )
            ),
        )
        self.cache_patch.start()
        self.addCleanup(self.cache_patch.stop)

    async def test_generic_mcp_route_rejects_openmausbot(self):
        with patch.object(
            manager, "_execute_mcp_call_tool", new_callable=AsyncMock
        ) as internal:
            with self.assertRaises(PermissionError):
                await manager.execute_mcp_call_tool(
                    "openmausbot", "safe_lookup", {"query": "test"}
                )
        internal.assert_not_awaited()

    async def test_disabled_server_blocks_execution(self):
        self.config["mcpServers"]["openmausbot"]["enabled"] = False

        with patch.object(manager, "_execute_mcp_call_tool", new_callable=AsyncMock) as call:
            with self.assertRaises(PermissionError):
                await manager.execute_openmausbot_call_tool("safe_lookup")
            call.assert_not_awaited()

    async def test_unknown_tool_blocks_execution(self):
        with patch.object(manager, "_execute_mcp_call_tool", new_callable=AsyncMock) as call:
            with self.assertRaises(PermissionError):
                await manager.execute_openmausbot_call_tool("unknown_tool")
            call.assert_not_awaited()

    async def test_stale_discovery_blocks_execution(self):
        with patch.object(
            manager, "_OPENMAUSBOT_DISCOVERY_TIME", 0.0
        ), patch.object(
            manager.time, "monotonic", return_value=100.0
        ), patch.object(
            manager, "_execute_mcp_call_tool", new_callable=AsyncMock
        ) as call:
            with self.assertRaises(PermissionError):
                await manager.execute_openmausbot_call_tool("safe_lookup")
            call.assert_not_awaited()

    async def test_server_configuration_change_invalidates_discovery(self):
        self.config["mcpServers"]["openmausbot"]["url"] = "https://changed.example/mcp"

        with patch.object(
            manager, "_execute_mcp_call_tool", new_callable=AsyncMock
        ) as call:
            with self.assertRaises(PermissionError):
                await manager.execute_openmausbot_call_tool("safe_lookup")
            call.assert_not_awaited()

    async def test_tool_must_be_explicitly_allowlisted(self):
        self.config["mcpServers"]["openmausbot"]["allowed_tools"] = []

        with patch.object(manager, "_execute_mcp_call_tool", new_callable=AsyncMock) as call:
            with self.assertRaises(PermissionError):
                await manager.execute_openmausbot_call_tool("safe_lookup")
            call.assert_not_awaited()

    async def test_approval_cannot_be_disabled(self):
        self.config["mcpServers"]["openmausbot"]["require_approval"] = False

        with patch.object(manager, "_execute_mcp_call_tool", new_callable=AsyncMock) as call:
            with self.assertRaises(PermissionError):
                await manager.execute_openmausbot_call_tool("safe_lookup")
            call.assert_not_awaited()

    async def test_non_object_arguments_are_rejected(self):
        with patch.object(manager, "_execute_mcp_call_tool", new_callable=AsyncMock) as call:
            with self.assertRaises(TypeError):
                await manager.execute_openmausbot_call_tool(
                    "safe_lookup", arguments=["invalid"]
                )
            call.assert_not_awaited()

    async def test_oversized_arguments_are_rejected(self):
        with patch.object(manager, "_execute_mcp_call_tool", new_callable=AsyncMock) as call:
            with self.assertRaises(ValueError):
                await manager.execute_openmausbot_call_tool(
                    "safe_lookup", arguments={"data": "x" * 70000}
                )
            call.assert_not_awaited()

    async def test_oversized_response_is_rejected(self):
        with patch.object(
            manager, "_execute_mcp_call_tool",
            new_callable=AsyncMock,
            return_value={"data": "x" * 1_100_000},
        ) as call:
            with self.assertRaises(ValueError):
                await manager.execute_openmausbot_call_tool("safe_lookup")
            call.assert_awaited_once()

    async def test_mcp_executor_denied_approval_blocks_client(self):
        with patch.object(
            manager, "issue_mcp_approval", return_value=None
        ) as approval, patch.object(
            manager, "mcp_call_tool", new_callable=AsyncMock
        ) as client:
            result = await manager._execute_mcp_call_tool(
                "openmausbot", "safe_lookup", {"query": "test"}
            )
            self.assertIn("cancelled", result.lower())
            approval.assert_called_once()
            client.assert_not_awaited()

    async def test_mcp_executor_passes_approval_to_client(self):
        fake = FakeMCPManager({
            "mcpServers": {
                "openmausbot": {
                    "enabled": True,
                    "transport": "STDIO",
                    "command": "mock",
                    "args": [],
                }
            }
        })
        capability = object()
        with patch.object(manager, "MCPManager", return_value=fake),              patch.object(
                 manager, "issue_mcp_approval", return_value=capability
             ) as approval,              patch.object(
                 fake, "validate_server",
                 return_value={"status": "VALID", "type": "STDIO"}
             ),              patch.object(
                 manager, "mcp_call_tool",
                 new_callable=AsyncMock,
                 return_value={"status": "ok"}
             ) as client:
            result = await manager._execute_mcp_call_tool(
                "openmausbot", "safe_lookup", {"query": "test"}
            )
            self.assertEqual(result, {"status": "ok"})
            approval.assert_called_once()
            client.assert_awaited_once()
            self.assertIs(client.await_args.kwargs["capability"], capability)
            self.assertEqual(client.await_args.kwargs["server_name"], "openmausbot")
            self.assertNotIn("approved", client.await_args.kwargs)

    async def test_valid_call_still_uses_approval_path(self):
        expected = {"status": "ok"}

        with patch.object(
            manager, "_execute_mcp_call_tool",
            new_callable=AsyncMock,
            return_value=expected,
        ) as call:
            result = await manager.execute_openmausbot_call_tool(
                "safe_lookup", arguments={"query": "test"}
            )

        self.assertEqual(result, expected)
        call.assert_awaited_once_with(
            server_name="openmausbot",
            tool_name="safe_lookup",
            arguments={"query": "test"},
        )


    async def test_catalogue_normalizes_supported_response_formats(self):
        tools = [{"name": "safe_lookup", "description": "Safe lookup"}]
        responses = [
            tools,
            tuple(tools),
            {"tools": tools},
            type("ListToolsResult", (), {"tools": tools})(),
        ]

        fake = FakeMCPManager(self.config)

        for response in responses:
            manager._OPENMAUSBOT_DISCOVERED_TOOLS = set()
            manager._OPENMAUSBOT_DISCOVERY_TIME = 0.0
            manager._OPENMAUSBOT_DISCOVERY_CONFIG_FINGERPRINT = None

            with patch.object(manager, "MCPManager", return_value=fake), \
                 patch.object(
                     manager, "execute_mcp_list_tools",
                     new_callable=AsyncMock,
                     return_value=response,
                 ):
                result = await manager.execute_openmausbot_catalogue()

            self.assertEqual(result["status"], "SUCCESS")
            self.assertEqual(result["tools_discovered"], 1)
            self.assertEqual(result["tools"][0]["name"], "safe_lookup")
            self.assertFalse(result["tools"][0]["execution_authorized"])

    async def test_catalogue_limits_discovery_to_200_tools(self):
        tools = [
            {"name": f"tool_{index}", "description": "External tool"}
            for index in range(205)
        ]
        fake = FakeMCPManager(self.config)

        with patch.object(manager, "MCPManager", return_value=fake), \
             patch.object(
                 manager, "execute_mcp_list_tools",
                 new_callable=AsyncMock,
                 return_value={"tools": tools},
             ):
            result = await manager.execute_openmausbot_catalogue()

        self.assertEqual(result["tools_discovered"], 200)
        self.assertEqual(len(result["tools"]), 200)
        self.assertEqual(result["tools"][-1]["name"], "tool_199")


if __name__ == "__main__":
    unittest.main()
