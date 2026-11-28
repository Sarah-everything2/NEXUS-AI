"""Optional smolagents and PydanticAI adapters for NEXUS."""
import asyncio
import inspect


def _safe_tools(nexus_agent):
    from core import agent as core_agent

    allowed = set(getattr(core_agent, "AUTONOMOUS_SAFE_TOOLS", ()))
    available = set(core_agent.get_available_tools())
    return sorted(
        name for name in allowed & available
        if nexus_agent._tool_allowed(name)
    )[:3]


async def _invoke(nexus_agent, name, arguments):
    if not isinstance(arguments, dict):
        raise TypeError("Tool arguments must be an object.")
    if name not in _safe_tools(nexus_agent):
        raise PermissionError("Tool is not in the permitted NEXUS tool set.")
    result = nexus_agent.use_tool(name, _autonomous=True, **arguments)
    return await result if inspect.isawaitable(result) else result


async def run_pydanticai(nexus_agent, task, model):
    from pydantic_ai import Agent, UsageLimits

    agent = Agent(
        model,
        instructions=(
            "You are a NEXUS task assistant. Use only provided tools. "
            "Never publish, trade, mine, delete files, access credentials, "
            "change accounts, or promote production models."
        ),
    )

    def make_tool(tool_name):
        async def nexus_tool(arguments: dict[str, object]) -> str:
            result = await _invoke(nexus_agent, tool_name, arguments)
            return str(result)

        nexus_tool.__name__ = "nexus_" + tool_name
        nexus_tool.__doc__ = "Call the permitted NEXUS " + tool_name + " operation."
        return nexus_tool

    for name in _safe_tools(nexus_agent):
        agent.tool(make_tool(name))

    result = await agent.run(
        str(task),
        usage_limits=UsageLimits(tool_calls_limit=3),
    )
    return str(result.output)


def _run_sync_tool(nexus_agent, tool_name, arguments):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_invoke(nexus_agent, tool_name, arguments))
    raise RuntimeError("smolagents tool execution requires its worker thread.")


async def run_smolagents(nexus_agent, task, model):
    import asyncio as _asyncio
    from smolagents import CodeAgent, Tool

    tools = []

    for tool_name in _safe_tools(nexus_agent):
        def make_tool_type(name):
            def forward(self, arguments):
                return _run_sync_tool(nexus_agent, name, arguments)

            class_name = "Nexus" + "".join(
                part.title() for part in name.split("_")
            ) + "Tool"

            return type(
                class_name,
                (Tool,),
                {
                    "name": "nexus_" + name,
                    "description": "Call the permitted NEXUS " + name + " operation.",
                    "inputs": {
                        "arguments": {
                            "type": "object",
                            "description": "Arguments accepted by this NEXUS tool.",
                        }
                    },
                    "output_type": "string",
                    "forward": forward,
                },
            )

        tools.append(make_tool_type(tool_name)())

    agent = CodeAgent(tools=tools, model=model, max_steps=3)
    return str(await _asyncio.to_thread(agent.run, str(task)))


async def run_framework(framework, nexus_agent, task, model):
    if framework == "pydanticai":
        return await run_pydanticai(nexus_agent, task, model)
    if framework == "smolagents":
        return await run_smolagents(nexus_agent, task, model)
    raise ValueError("Unsupported agent framework.")
