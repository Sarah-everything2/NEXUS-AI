from pathlib import Path as _Path
"""Governed smolagents and PydanticAI adapters for NEXUS.

All tool execution remains inside the NEXUS permission-controlled executor.
No generated Python-code execution is enabled.
"""
import asyncio
import inspect
import json
import os


def _validate_framework_request(nexus_agent, task):
    if nexus_agent is None:
        raise ValueError("A NEXUS agent instance is required.")
    if not isinstance(task, str) or not task.strip() or len(task) > 16384:
        raise ValueError("Framework task must be a non-empty string of at most 16384 characters.")


def _autonomy_policy_enabled():
    """Fail closed unless NEXUS explicitly permits autonomous execution."""
    from pathlib import Path

    policy_path = _Path(__file__).resolve().parents[2] / "config" / "autonomy_policy.json"
    try:
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        autonomy = policy.get("autonomy", {})
        safety = policy.get("safety", {})
        return bool(
            isinstance(autonomy, dict)
            and isinstance(safety, dict)
            and autonomy.get("autonomous_task_execution") is True
            and safety.get("require_existing_tool_permissions") is True
            and safety.get("automatic_dangerous_tool_execution") is False
            and safety.get("require_emergency_stop_check") is True
        )
    except Exception:
        return False



def _check_emergency_stop(nexus_agent):
    """Honor the existing autonomous-cycle cancellation mechanism."""
    policy_path = _Path(__file__).resolve().parents[2] / "config" / "autonomy_policy.json"
    try:
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        safety = policy.get("safety", {})
        if not isinstance(safety, dict):
            raise RuntimeError("Invalid NEXUS safety policy.")

        if safety.get("require_emergency_stop_check") is not True:
            raise RuntimeError("NEXUS emergency-stop enforcement must remain enabled.")
        coordinator = getattr(nexus_agent, "autonomy", None)
        checker = getattr(coordinator, "_check_stop", None)
        if not callable(checker):
            raise RuntimeError("NEXUS emergency-stop checker is unavailable.")
        checker()
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError("Unable to verify NEXUS emergency-stop state.") from exc

def _safe_tools(nexus_agent):
    """Expose only registered, allowlisted tools permitted by NEXUS policy."""
    if not _autonomy_policy_enabled():
        return []

    try:
        _check_emergency_stop(nexus_agent)
    except Exception:
        return []

    try:
        from core import agent as core_agent

        allowed = getattr(core_agent, "AUTONOMOUS_SAFE_TOOLS", ())
        available = core_agent.get_available_tools()
        if not isinstance(allowed, (set, frozenset, list, tuple)):
            return []
        if not isinstance(available, (set, frozenset, list, tuple)):
            return []
        permitted = set(allowed) & set(available)
        checker = getattr(nexus_agent, "_tool_allowed", None)
        if not callable(checker):
            return []

        from core.tool_governance import authorize_autonomous_tool

        approved = []
        for name in sorted(permitted):
            if not isinstance(name, str) or not name or not checker(name):
                continue
            try:
                allowed, _reason = authorize_autonomous_tool(nexus_agent, name)
            except Exception:
                continue
            if allowed is True:
                approved.append(name)
        return approved[:3]
    except Exception:
        return []


async def _invoke(nexus_agent, name, arguments):
    if not isinstance(name, str) or not name:
        raise TypeError("Tool name must be a non-empty string.")
    if not isinstance(arguments, dict):
        raise TypeError("Tool arguments must be an object.")
    if any(not isinstance(key, str) for key in arguments):
        raise TypeError("Tool argument names must be strings.")
    if "_autonomous" in arguments:
        raise ValueError("Reserved NEXUS execution argument is not permitted.")

    try:
        encoded = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise TypeError("Tool arguments must contain JSON-compatible values.") from exc

    if len(encoded.encode("utf-8")) > 16384:
        raise ValueError("Tool arguments exceed the 16 KiB limit.")

    _check_emergency_stop(nexus_agent)

    if name not in _safe_tools(nexus_agent):
        raise PermissionError("Tool is not in the permitted NEXUS tool set.")

    # Recheck immediately before crossing into the NEXUS executor.
    _check_emergency_stop(nexus_agent)
    result = nexus_agent.use_tool(name, _autonomous=True, **arguments)
    return await result if inspect.isawaitable(result) else result


def build_framework_model(framework, config=None):
    """Build a framework-specific model using NEXUS's configured Ollama endpoint."""
    if framework not in ("pydanticai", "smolagents"):
        raise ValueError("Unsupported agent framework.")
    if config is None:
        cfg = {}
    elif isinstance(config, dict):
        cfg = config
    else:
        raise ValueError("Framework model configuration must be an object.")

    model_id = cfg.get("model", "ollama_chat/qwen2.5:1.5b")
    api_base = cfg.get("api_base", "http://localhost:11434")
    if not isinstance(model_id, str) or not model_id.strip() or len(model_id) > 256:
        raise ValueError("Framework model ID must be a non-empty string of at most 256 characters.")
    if not isinstance(api_base, str) or not api_base.strip():
        raise ValueError("Framework API base must be a non-empty URL.")
    from urllib.parse import urlsplit
    parsed = urlsplit(api_base)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Framework API base must be an HTTP(S) URL.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Framework API base must not contain credentials, query, or fragment.")
    api_base = api_base.rstrip("/")
    api_key = os.environ.get("OLLAMA_API_KEY") or "ollama"

    if framework == "pydanticai":
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        model_name = model_id
        for prefix in ("ollama_chat/", "ollama/"):
            if model_name.startswith(prefix):
                model_name = model_name[len(prefix):]
                break

        base_url = api_base if api_base.endswith("/v1") else api_base + "/v1"
        provider = OpenAIProvider(base_url=base_url, api_key=api_key)
        return OpenAIChatModel(model_name=model_name, provider=provider)

    if framework == "smolagents":
        from smolagents import LiteLLMModel

        litellm_model = model_id
        if not litellm_model.startswith(("ollama_chat/", "ollama/")):
            litellm_model = "ollama_chat/" + litellm_model

        return LiteLLMModel(
            model_id=litellm_model,
            api_base=api_base,
            api_key=api_key,
        )

    raise ValueError("Unsupported agent framework.")


async def run_pydanticai(nexus_agent, task, model):
    _validate_framework_request(nexus_agent, task)
    from pydantic_ai import Agent, UsageLimits

    if model is None:
        model = build_framework_model("pydanticai")

    agent = Agent(
        model,
        instructions=(
            "You are a NEXUS task assistant. Use only provided tools. "
            "Never publish, trade, mine, delete files, access credentials, "
            "change accounts, or promote production models. "
            "Never claim an operation succeeded unless its tool result confirms it."
        ),
        tool_timeout=60,
    )

    for tool_name in _safe_tools(nexus_agent):
        def make_pydantic_tool(name):
            async def nexus_tool(arguments: dict[str, object]) -> str:
                result = await _invoke(nexus_agent, name, arguments)
                return str(result)

            nexus_tool.__name__ = "nexus_" + name
            nexus_tool.__doc__ = "Call the permitted NEXUS " + name + " operation."
            return nexus_tool

        agent.tool_plain(
            make_pydantic_tool(tool_name),
            name="nexus_" + tool_name,
            description="Call the permitted NEXUS " + tool_name + " operation.",
            timeout=60,
        )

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
    _validate_framework_request(nexus_agent, task)
    import asyncio as _asyncio
    from smolagents import Tool, ToolCallingAgent

    if model is None:
        model = build_framework_model("smolagents")

    tools = []

    for tool_name in _safe_tools(nexus_agent):
        def make_tool_type(name):
            def forward(self, arguments: dict) -> str:
                return str(_run_sync_tool(nexus_agent, name, arguments))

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
                            "description": "JSON object containing arguments accepted by this NEXUS tool.",
                        }
                    },
                    "output_type": "string",
                    "forward": forward,
                },
            )

        tools.append(make_tool_type(tool_name)())

    agent = ToolCallingAgent(
        tools=tools,
        model=model,
        max_steps=3,
        max_tool_threads=1,
        stream_outputs=False,
    )
    return str(await _asyncio.to_thread(agent.run, str(task)))


async def run_framework(framework, nexus_agent, task, model):
    if framework not in ("pydanticai", "smolagents"):
        raise ValueError("Unsupported agent framework.")
    _validate_framework_request(nexus_agent, task)
    if framework == "pydanticai":
        return await run_pydanticai(nexus_agent, task, model)
    if framework == "smolagents":
        return await run_smolagents(nexus_agent, task, model)
    raise ValueError("Unsupported agent framework.")
