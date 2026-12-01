from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport

from tools.mcp_approval import consume_mcp_approval


def build_transport(config: dict[str, Any]):
    if not isinstance(config, dict) or config.get("enabled") is not True:
        raise ValueError("MCP server is missing or disabled.")

    if config.get("type") == "http":
        url = config.get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ValueError("A valid HTTPS MCP URL is required.")
        headers = config.get("headers") or {}
        if not isinstance(headers, dict):
            raise ValueError("MCP HTTP headers must be an object.")
        return StreamableHttpTransport(url=url, headers=headers)

    command = config.get("command")
    args = config.get("args") or []
    if not isinstance(command, str) or not command or not isinstance(args, list):
        raise ValueError("Invalid STDIO MCP configuration.")

    env = config.get("env") or {}
    if not isinstance(env, dict):
        raise ValueError("MCP STDIO environment must be an object.")

    return StdioTransport(command=command, args=args, env=env)


async def list_tools(config: dict[str, Any], *, server_name: str, capability):
    consume_mcp_approval(
        capability,
        "list_tools",
        server_name,
        config,
    )
    async with Client(build_transport(config)) as client:
        return await client.list_tools()


async def call_tool(
    config: dict[str, Any],
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    *,
    server_name: str,
    capability,
):
    if not isinstance(tool_name, str) or not tool_name:
        raise ValueError("A valid tool name is required.")
    if arguments is not None and not isinstance(arguments, dict):
        raise ValueError("MCP arguments must be an object.")

    safe_arguments = arguments or {}

    consume_mcp_approval(
        capability,
        "call_tool",
        server_name,
        config,
        tool_name,
        safe_arguments,
    )

    async with Client(build_transport(config)) as client:
        return await client.call_tool(tool_name, safe_arguments)
