import json
import hashlib
import time
import inspect

from tools.filesystem import list_files, read_file, write_file, delete_file
from tools.web_research import fetch_page
from tools.trend_discovery import discover_trends
from tools.mcp_manager import MCPManager
from tools.github_tools import github_call, ALLOWED_TOOLS
from tools.approval import approve_tool_call
from tools.mcp_approval import issue_mcp_approval

from integrations.mt5.client import (
    get_account as mt5_get_account,
    get_price as mt5_get_price,
    get_positions as mt5_get_positions,
    get_history as mt5_get_history,
    get_strategy_signal as mt5_get_strategy_signal,
)
from integrations.openmausbot.client import (
    list_tools as mcp_list_tools,
    call_tool as mcp_call_tool,
)


# Dynamic tool registry. Governance metadata is attached at registration time;
# tools without explicit metadata remain unavailable to autonomous execution.
TOOLS = {}
TOOL_METADATA = {}


def register_tool(
    name,
    handler,
    *,
    risk_level,
    capabilities,
    autonomous=False,
    requires_approval=True,
    idempotent=False,
):
    if not isinstance(name, str) or not name.strip() or not callable(handler):
        raise ValueError("A tool registration requires a name and callable handler.")
    if risk_level not in {"read_only", "low", "moderate", "high", "critical"}:
        raise ValueError("Unsupported tool risk level.")
    if not isinstance(capabilities, (list, tuple, set, frozenset)):
        raise TypeError("Tool capabilities must be a collection of strings.")
    normalized = tuple(sorted(set(capabilities)))
    if not normalized or any(not isinstance(item, str) or not item for item in normalized):
        raise ValueError("Tool capabilities must contain non-empty strings.")
    if not isinstance(autonomous, bool) or not isinstance(requires_approval, bool):
        raise TypeError("Tool governance flags must be booleans.")
    if not isinstance(idempotent, bool):
        raise TypeError("Tool idempotency metadata must be boolean.")
    if autonomous and (risk_level not in {"read_only", "low"} or requires_approval):
        raise ValueError("Autonomous tools must be low-risk and not require approval.")

    TOOLS[name] = handler
    TOOL_METADATA[name] = {
        "risk_level": risk_level,
        "capabilities": normalized,
        "autonomous": autonomous,
        "requires_approval": requires_approval,
        "idempotent": idempotent,
        "_handler": handler,
    }
    return handler


def get_tool_metadata(name):
    metadata = TOOL_METADATA.get(name)
    if not isinstance(metadata, dict) or TOOLS.get(name) is not metadata.get("_handler"):
        return None
    return {key: value for key, value in metadata.items() if key != "_handler"}


# Explicit metadata is declared alongside each registration. Unannotated tools
# remain available to ordinary governed use but default to non-autonomous.
register_tool(
    "list_files", list_files, risk_level="read_only",
    capabilities=("filesystem.read",), autonomous=True,
    requires_approval=False, idempotent=True,
)
register_tool(
    "read_file", read_file, risk_level="read_only",
    capabilities=("filesystem.read",), autonomous=True,
    requires_approval=False, idempotent=True,
)
TOOLS.update({"write_file": write_file, "delete_file": delete_file})
register_tool(
    "web_research", fetch_page, risk_level="read_only",
    capabilities=("network.read",), autonomous=True,
    requires_approval=False, idempotent=True,
)
register_tool(
    "trend_discovery", discover_trends, risk_level="read_only",
    capabilities=("network.read",), autonomous=True,
    requires_approval=False, idempotent=True,
)

for _name, _handler in {
    "mt5_get_account": mt5_get_account,
    "mt5_get_price": mt5_get_price,
    "mt5_get_positions": mt5_get_positions,
    "mt5_get_history": mt5_get_history,
    "mt5_get_strategy_signal": mt5_get_strategy_signal,
}.items():
    register_tool(
        _name, _handler, risk_level="read_only",
        capabilities=("mt5.read",), autonomous=True,
        requires_approval=False, idempotent=True,
    )

def make_github_executor(mcp_tool_name):
    async def execute(**kwargs):
        registered_name = f"github_{mcp_tool_name}"
        approved = approve_tool_call(registered_name, kwargs)

        if not approved:
            return "GitHub action cancelled. Permission denied."

        return await github_call(mcp_tool_name, kwargs)
    return execute


for github_name in ALLOWED_TOOLS:
    TOOLS[f"github_{github_name}"] = make_github_executor(github_name)


async def execute_mcp_list_tools(server_name, **kwargs):
    manager = MCPManager()
    config = manager.config.get("mcpServers", {}).get(server_name)

    if not isinstance(config, dict) or config.get("enabled") is not True:
        raise PermissionError("MCP server is missing or disabled.")

    transport_type = "http" if "url" in config else "stdio"
    transport_config = {**config, "type": transport_type}

    capability = issue_mcp_approval(
        "list_tools",
        server_name,
        transport_config,
    )
    if capability is None:
        return "MCP action cancelled. Permission denied."

    validation = manager.validate_server(server_name, approved=True)
    if validation["status"] != "VALID":
        raise PermissionError(validation["message"])

    return await mcp_list_tools(
        transport_config,
        server_name=server_name,
        capability=capability,
    )


async def _execute_mcp_call_tool(
    server_name,
    tool_name,
    arguments=None,
    **kwargs,
):
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ValueError("A valid MCP tool name is required.")
    if arguments is not None and not isinstance(arguments, dict):
        raise ValueError("MCP arguments must be a dictionary.")

    safe_arguments = arguments or {}
    manager = MCPManager()
    config = manager.config.get("mcpServers", {}).get(server_name)

    if not isinstance(config, dict) or config.get("enabled") is not True:
        raise PermissionError("MCP server is missing or disabled.")

    transport_type = "http" if "url" in config else "stdio"
    transport_config = {**config, "type": transport_type}

    capability = issue_mcp_approval(
        "call_tool",
        server_name,
        transport_config,
        tool_name,
        safe_arguments,
    )
    if capability is None:
        return "MCP action cancelled. Permission denied."

    validation = manager.validate_server(server_name, approved=True)
    if validation["status"] != "VALID":
        raise PermissionError(validation["message"])

    return await mcp_call_tool(
        transport_config,
        tool_name,
        safe_arguments,
        server_name=server_name,
        capability=capability,
    )


async def execute_mcp_call_tool(
    server_name,
    tool_name,
    arguments=None,
    **kwargs,
):
    # OpenMausBot must use its dedicated discovery and allowlist gate.
    if server_name == "openmausbot":
        raise PermissionError(
            "OpenMausBot calls must use the dedicated allowlisted execution route."
        )
    return await _execute_mcp_call_tool(
        server_name, tool_name, arguments, **kwargs
    )


# Dedicated OpenMausBot integration.
# Uses the existing MCP transport, validation and approval controls.
async def execute_openmausbot_list_tools(**kwargs):
    return await execute_mcp_list_tools(
        server_name="openmausbot",
        **kwargs
    )


_OPENMAUSBOT_DISCOVERED_TOOLS = set()
_OPENMAUSBOT_DISCOVERY_TIME = 0.0
_OPENMAUSBOT_DISCOVERY_TTL = 300
_OPENMAUSBOT_DISCOVERY_CONFIG_FINGERPRINT = None


def _openmausbot_config_fingerprint(config):
    fields = ("enabled", "transport", "type", "url", "command", "args", "env", "headers", "cwd", "timeout", "allowed_tools", "require_approval")
    payload = {key: config.get(key) for key in fields if key in config}
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _mcp_metadata_value(item, key, default=None):
    if isinstance(item, dict):
        return item.get(key, default)

    value = getattr(item, key, default)
    if value is not default:
        return value

    dump = getattr(item, "model_dump", None)
    if callable(dump):
        try:
            return dump().get(key, default)
        except Exception:
            return default

    return default


def _safe_mcp_schema(value, depth=0):
    if depth > 8:
        return "[maximum schema depth reached]"

    sensitive = (
        "password", "secret", "token", "api_key",
        "apikey", "credential", "authorization",
        "private_key", "access_key"
    )

    if isinstance(value, dict):
        result = {}
        for key, item in list(value.items())[:100]:
            key_text = str(key)
            if any(word in key_text.lower() for word in sensitive):
                result[key_text] = "[REDACTED]"
            else:
                result[key_text] = _safe_mcp_schema(item, depth + 1)
        return result

    if isinstance(value, list):
        return [_safe_mcp_schema(item, depth + 1) for item in value[:100]]

    if isinstance(value, str):
        return value[:2000]

    if value is None or isinstance(value, (bool, int, float)):
        return value

    return str(value)[:500]


async def execute_openmausbot_catalogue(**kwargs):
    global _OPENMAUSBOT_DISCOVERED_TOOLS
    global _OPENMAUSBOT_DISCOVERY_TIME
    global _OPENMAUSBOT_DISCOVERY_CONFIG_FINGERPRINT

    manager = MCPManager()
    config = manager.config.get("mcpServers", {}).get("openmausbot")
    if not isinstance(config, dict) or config.get("enabled") is not True:
        raise PermissionError("OpenMausBot MCP server is not enabled.")

    fingerprint = _openmausbot_config_fingerprint(config)
    discovered = await execute_mcp_list_tools(
        server_name="openmausbot"
    )

    refreshed = MCPManager().config.get("mcpServers", {}).get("openmausbot")
    if (
        not isinstance(refreshed, dict)
        or refreshed.get("enabled") is not True
        or _openmausbot_config_fingerprint(refreshed) != fingerprint
    ):
        _OPENMAUSBOT_DISCOVERED_TOOLS = set()
        _OPENMAUSBOT_DISCOVERY_TIME = 0.0
        _OPENMAUSBOT_DISCOVERY_CONFIG_FINGERPRINT = None
        raise PermissionError("OpenMausBot configuration changed during discovery.")

    # Normalize supported MCP ListToolsResult response formats.
    if isinstance(discovered, dict):
        discovered_tools = discovered.get("tools")
    elif isinstance(discovered, (list, tuple)):
        discovered_tools = discovered
    else:
        discovered_tools = getattr(discovered, "tools", None)

    if not isinstance(discovered_tools, (list, tuple)):
        raise TypeError("Unexpected MCP discovery response: missing tools list.")

    catalogue = []
    for item in discovered_tools[:200]:
        name = _mcp_metadata_value(item, "name")
        if not isinstance(name, str) or not name:
            continue

        description = _mcp_metadata_value(item, "description", "")
        schema = _mcp_metadata_value(item, "inputSchema", None)

        catalogue.append({
            "name": name[:200],
            "description": (
                description[:2000]
                if isinstance(description, str) else ""
            ),
            "input_schema": _safe_mcp_schema(schema),
            "execution_authorized": False,
            "requires_explicit_allowlist": True,
            "requires_human_approval": True,
        })

    _OPENMAUSBOT_DISCOVERED_TOOLS = {
        item["name"] for item in catalogue
    }
    _OPENMAUSBOT_DISCOVERY_TIME = time.monotonic()
    _OPENMAUSBOT_DISCOVERY_CONFIG_FINGERPRINT = fingerprint

    return {
        "status": "SUCCESS",
        "server": "openmausbot",
        "trusted": False,
        "tools_discovered": len(catalogue),
        "tools": catalogue,
        "notice": "External metadata is untrusted. Discovery does not authorize execution."
    }


async def execute_openmausbot_call_tool(
    tool_name,
    arguments=None,
    **kwargs
):
    # Default-deny: discovery never grants execution permission.
    manager = MCPManager()
    servers = manager.config.get("mcpServers", {})
    config = servers.get("openmausbot")

    if not isinstance(config, dict) or config.get("enabled") is not True:
        raise PermissionError("OpenMausBot MCP server is not enabled.")

    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ValueError("A valid OpenMausBot tool name is required.")

    current_fingerprint = _openmausbot_config_fingerprint(config)
    if (
        _OPENMAUSBOT_DISCOVERY_TIME <= 0.0
        or time.monotonic() - _OPENMAUSBOT_DISCOVERY_TIME
        > _OPENMAUSBOT_DISCOVERY_TTL
        or _OPENMAUSBOT_DISCOVERY_CONFIG_FINGERPRINT != current_fingerprint
        or tool_name not in _OPENMAUSBOT_DISCOVERED_TOOLS
    ):
        raise PermissionError(
            "OpenMausBot tool must be discovered within the last five minutes."
        )

    allowed = config.get("allowed_tools", [])
    if not isinstance(allowed, list) or tool_name not in allowed:
        raise PermissionError(
            "OpenMausBot tool is not explicitly allowlisted."
        )

    if config.get("require_approval", True) is not True:
        raise PermissionError(
            "OpenMausBot execution must retain human approval."
        )

    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise TypeError("OpenMausBot arguments must be an object.")

    try:
        encoded = json.dumps(arguments, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("OpenMausBot arguments must be JSON serializable.") from exc

    if len(encoded.encode("utf-8")) > 65536:
        raise ValueError("OpenMausBot arguments exceed the 64 KB limit.")

    def check_depth(value, depth=0):
        if depth > 8:
            raise ValueError("OpenMausBot arguments exceed maximum nesting depth.")
        if isinstance(value, dict):
            if len(value) > 100:
                raise ValueError("Too many OpenMausBot argument fields.")
            for child in value.values():
                check_depth(child, depth + 1)
        elif isinstance(value, list):
            if len(value) > 100:
                raise ValueError("OpenMausBot argument list is too large.")
            for child in value:
                check_depth(child, depth + 1)

    check_depth(arguments)

    result = await _execute_mcp_call_tool(
        server_name="openmausbot",
        tool_name=tool_name,
        arguments=arguments,
        **kwargs
    )

    try:
        response_size = len(
            json.dumps(result, ensure_ascii=False, default=str).encode("utf-8")
        )
    except Exception as exc:
        raise ValueError(
            "OpenMausBot returned an unserializable response."
        ) from exc

    if response_size > 1_048_576:
        raise ValueError(
            "OpenMausBot response exceeded the 1 MB safety limit."
        )

    return result


TOOLS["openmausbot_list_tools"] = execute_openmausbot_list_tools
TOOLS["openmausbot_call_tool"] = execute_openmausbot_call_tool
TOOLS["openmausbot_catalogue"] = execute_openmausbot_catalogue

TOOLS["mcp_list_tools"] = execute_mcp_list_tools
TOOLS["mcp_call_tool"] = execute_mcp_call_tool



from tools.xmrig_tools import (
    xmrig_status, xmrig_health, xmrig_logs,
    xmrig_configure_pool, xmrig_start, xmrig_stop, xmrig_recovery_check,
)

for _name, _handler in {
    "xmrig_status": xmrig_status,
    "xmrig_health": xmrig_health,
    "xmrig_logs": xmrig_logs,
}.items():
    register_tool(
        _name, _handler, risk_level="read_only",
        capabilities=("mining.status_read",), autonomous=True,
        requires_approval=False, idempotent=True,
    )

TOOLS.update({
    "xmrig_configure_pool": xmrig_configure_pool,
    "xmrig_start": xmrig_start,
    "xmrig_stop": xmrig_stop,
    "xmrig_recovery_check": xmrig_recovery_check,
})

from integrations.video_clipping.engine import (
    probe_video,
    extract_clip,
    create_vertical_short,
)

register_tool(
    "video_probe", probe_video, risk_level="read_only",
    capabilities=("video.metadata_read",), autonomous=True,
    requires_approval=False, idempotent=True,
)
TOOLS.update({
    "video_extract_clip": extract_clip,
    "video_create_vertical_short": create_vertical_short,
})


from integrations.video_clipping.engine import create_subtitles

TOOLS["video_create_subtitles"] = create_subtitles


from integrations.video_clipping.engine import burn_subtitles

TOOLS["video_burn_subtitles"] = burn_subtitles
from integrations.video_clipping.engine import detect_highlights

register_tool(
    "video_detect_highlights", detect_highlights, risk_level="read_only",
    capabilities=("video.analysis",), autonomous=True,
    requires_approval=False, idempotent=True,
)


def get_available_tools():
    return list(TOOLS.keys())


def get_mcp_servers():
    return MCPManager().list_servers()


async def execute_tool(
    registered_tool_name,
    *,
    _agent=None,
    _autonomous=False,
    **kwargs,
):
    """Central execution boundary for registered NEXUS tools.

    Agent calls carry their authenticated agent context. Autonomous calls
    are independently re-authorized here. Direct non-agent execution is
    restricted to the existing GitHub allowlist wrappers, which perform
    their own approval check before contacting GitHub.
    """
    if registered_tool_name not in TOOLS:
        raise ValueError(f"Unknown tool: {registered_tool_name}")

    handler = TOOLS[registered_tool_name]

    if _agent is None:
        # Preserve the existing direct GitHub approval-wrapper interface.
        # Do not extend this exception to arbitrary tools or name prefixes.
        is_approved_github_wrapper = (
            isinstance(registered_tool_name, str)
            and registered_tool_name.startswith("github_")
            and registered_tool_name[len("github_"):] in ALLOWED_TOOLS
        )
        if not is_approved_github_wrapper:
            raise PermissionError(
                "Direct tool execution requires an authenticated agent context."
            )
    else:
        try:
            if not callable(getattr(_agent, "_tool_allowed", None)):
                return "Action denied. Agent permission context is invalid."

            if not _agent._tool_allowed(registered_tool_name):
                return "Action denied. This tool is not available to your account role."

            if _autonomous:
                from core.tool_governance import authorize_autonomous_tool

                allowed, reason = authorize_autonomous_tool(
                    _agent, registered_tool_name
                )
                if not allowed:
                    return f"Autonomous action blocked. {reason}"

        except Exception:
            return "Action denied. Execution governance could not be verified."

    result = handler(**kwargs)

    if inspect.isawaitable(result):
        result = await result

    return result

if __name__ == "__main__":
    print("NEXUS AI TOOL EXECUTION ENGINE")
    print("--------------------------------")

    print("\nAVAILABLE TOOLS:")
    for tool in get_available_tools():
        print("-", tool)

    print("\nMCP CONNECTIONS:")
    print(get_mcp_servers())

    print("\nStatus: READY")

from integrations.youtube.tools import (
    youtube_status,
    youtube_channel,
    youtube_controls,
    youtube_upload,
    youtube_upload_autonomous,
)

for _name, _handler in {
    "youtube_status": youtube_status,
    "youtube_channel": youtube_channel,
}.items():
    register_tool(
        _name, _handler, risk_level="read_only",
        capabilities=("youtube.read",), autonomous=True,
        requires_approval=False, idempotent=True,
    )

TOOLS.update({
    "youtube_controls": youtube_controls,
    "youtube_upload": youtube_upload,
    "youtube_upload_autonomous": youtube_upload_autonomous,
})





from integrations.video_clipping.engine import transcribe_video

TOOLS["video_transcribe"] = transcribe_video

from integrations.x_platform.tools import (
    x_status,
    x_account,
    x_analytics,
)

for _name, _handler in {
    "x_status": x_status,
    "x_account": x_account,
    "x_analytics": x_analytics,
}.items():
    register_tool(
        _name, _handler, risk_level="read_only",
        capabilities=("x.read",), autonomous=True,
        requires_approval=False, idempotent=True,
    )


from integrations.x_platform.tools import (
    x_search_trends,
    x_account_timeline,
)

for _name, _handler in {
    "x_search_trends": x_search_trends,
    "x_account_timeline": x_account_timeline,
}.items():
    register_tool(
        _name, _handler, risk_level="read_only",
        capabilities=("x.read",), autonomous=True,
        requires_approval=False, idempotent=True,
    )


from integrations.x_platform.tools import x_post, x_thread

TOOLS.update({
    "x_post": x_post,
    "x_thread": x_thread,
})

# NEXUS X Growth Agent
import skills.x_growth.tool_registration



# Signal Commander — unified research and opportunity discovery
from skills.signal_commander.discovery_orchestrator import run_discovery


async def signal_commander_discover(root_niche="Artificial Intelligence"):
    if not isinstance(root_niche, str) or not root_niche.strip():
        raise ValueError("A valid root niche is required.")
    if len(root_niche) > 120:
        raise ValueError("Root niche must not exceed 120 characters.")
    return await run_discovery(root_niche=root_niche.strip())


register_tool(
    "signal_commander_discover", signal_commander_discover,
    risk_level="low", capabilities=("research.read", "local_state.write"),
    autonomous=True, requires_approval=False, idempotent=False,
)

# NEXUS persistent intelligence task management
from agents.task_store import get_tasks, update_task

def nexus_list_agent_tasks(status=None, limit=100):
    return get_tasks(status=status, limit=limit)

def nexus_update_agent_task(task_id, status):
    """Public task management may cancel tasks, but cannot control execution."""
    if status != "CANCELLED":
        return {
            "status": "REJECTED",
            "task_id": task_id,
            "requested_status": status,
            "reason": (
                "Public task updates may only request cancellation. "
                "Starting, failing, and completing tasks are reserved "
                "for the trusted execution lifecycle."
            ),
        }
    return update_task(task_id, status)

def nexus_agent_workload():
    records = get_tasks(limit=1000)["tasks"]
    workload = {}
    for task in records:
        agent_id = task.get("agent_id", "unknown")
        entry = workload.setdefault(agent_id, {
            "agent_id": agent_id,
            "agent_name": task.get("agent_name", "Unknown"),
            "total": 0,
            "statuses": {}
        })
        entry["total"] += 1
        current = task.get("status", "UNKNOWN")
        entry["statuses"][current] = entry["statuses"].get(current, 0) + 1
    return {"status": "SUCCESS", "total_tasks": len(records),
            "agent_workloads": list(workload.values())}

TOOLS["nexus_list_agent_tasks"] = nexus_list_agent_tasks
TOOLS["nexus_update_agent_task"] = nexus_update_agent_task
TOOLS["nexus_agent_workload"] = nexus_agent_workload

# SIGNAL_COMMANDER_INTELLIGENCE_TOOLS
from skills.signal_commander.intelligence_dashboard import (
    get_intelligence_dashboard,
    get_discovery_memory_insights,
    get_signal_commander_insights,
    search_discovery_reports,
    audit_central_tool_registry,
)

for _name, _handler in {
    "signal_commander_dashboard": get_intelligence_dashboard,
    "signal_commander_memory": get_discovery_memory_insights,
    "signal_commander_insights": get_signal_commander_insights,
    "signal_commander_report_search": search_discovery_reports,
    "signal_commander_registry_audit": audit_central_tool_registry,
}.items():
    register_tool(
        _name, _handler, risk_level="read_only",
        capabilities=("research.read",), autonomous=True,
        requires_approval=False, idempotent=True,
    )

# NEXUS local-only ComfyUI video generation
from integrations.media_generation import (
    local_video_engine_status,
    local_video_generate,
    local_video_job_status,
    local_video_list_jobs,
)

TOOLS.update({
    "local_video_engine_status": local_video_engine_status,
    "local_video_generate": local_video_generate,
    "local_video_job_status": local_video_job_status,
    "local_video_list_jobs": local_video_list_jobs,
})

# NEXUS local ComfyUI process controls
from integrations.media_generation import (
    comfyui_installation_status,
    comfyui_launch,
    comfyui_stop,
    comfyui_open_ui,
)

TOOLS.update({
    "comfyui_installation_status": comfyui_installation_status,
    "comfyui_launch": comfyui_launch,
    "comfyui_stop": comfyui_stop,
    "comfyui_open_ui": comfyui_open_ui,
})


# NEXUS READ-ONLY WEB3 INTELLIGENCE TOOLS
from integrations.web3.tools import (
    web3_status,
    web3_chain_health,
    web3_token_market,
    web3_chain_head,
    web3_scan_evm_events,
    web3_scan_solana_events,
)

for _name, _handler in {
    "web3_status": web3_status,
    "web3_chain_health": web3_chain_health,
    "web3_token_market": web3_token_market,
    "web3_chain_head": web3_chain_head,
    "web3_scan_evm_events": web3_scan_evm_events,
    "web3_scan_solana_events": web3_scan_solana_events,
}.items():
    register_tool(
        _name, _handler, risk_level="read_only",
        capabilities=("web3.read",), autonomous=True,
        requires_approval=False, idempotent=True,
    )


# NEXUS SHARED TRADING INTELLIGENCE (READ-ONLY ANALYSIS)
from integrations.trading_intelligence.tools import (
    trading_calculate_position_size,
    trading_score_market_signal,
    trading_analyze_wallet_event,
)
for _name, _handler in {
    "trading_calculate_position_size": trading_calculate_position_size,
    "trading_score_market_signal": trading_score_market_signal,
    "trading_analyze_wallet_event": trading_analyze_wallet_event,
}.items():
    register_tool(
        _name, _handler, risk_level="read_only",
        capabilities=("trading.analysis",), autonomous=True,
        requires_approval=False, idempotent=True,
    )

# NEXUS UNIFIED CHAIN-EVENT TRADING INTELLIGENCE
from integrations.trading_intelligence.pipeline import analyze_chain_events


def trading_analyze_chain_events(
    chain,
    stream,
    watchlist,
    limit=100,
    market_observations=None,
):
    return analyze_chain_events(
        chain,
        stream,
        watchlist,
        limit=limit,
        market_observations=market_observations,
    )


TOOLS.update({
    "trading_analyze_chain_events": trading_analyze_chain_events,
})


from integrations.trading_intelligence.tools import (
    trading_analyze_solana_wallet_events,
)

TOOLS.update({
    "trading_analyze_solana_wallet_events":
        trading_analyze_solana_wallet_events,
})


from integrations.trading_intelligence.tools import (
    trading_register_wallet,
    trading_list_wallets,
    trading_get_wallet_history,
)

TOOLS.update({
    "trading_register_wallet": trading_register_wallet,
    "trading_list_wallets": trading_list_wallets,
    "trading_get_wallet_history": trading_get_wallet_history,
})


# Read-only cross-chain wallet transfer history.
from integrations.trading_intelligence.tools import trading_get_wallet_transfers
TOOLS["trading_get_wallet_transfers"] = trading_get_wallet_transfers

# NEXUS_WALLET_EVIDENCE_PROFILE_REGISTRATION
from integrations.trading_intelligence.tools import (
    trading_get_wallet_profile,
    trading_rank_wallet_profiles,
)

TOOLS["trading_get_wallet_profile"] = trading_get_wallet_profile
TOOLS["trading_rank_wallet_profiles"] = trading_rank_wallet_profiles

# Unified NEXUS market assessment; analysis only, no order execution.
from integrations.trading_intelligence.tools import trading_analyze_market_setup

TOOLS["trading_analyze_market_setup"] = trading_analyze_market_setup


# NEXUS_READ_ONLY_TRADING_METADATA_V2
# These existing handlers perform analysis or wallet-history reads.
# No signing, order submission, or transaction execution is introduced.
_NEXUS_READ_ONLY_TOOL_NAMES = (
    "trading_analyze_chain_events",
    "trading_analyze_solana_wallet_events",
    "trading_list_wallets",
    "trading_get_wallet_history",
    "trading_get_wallet_transfers",
    "trading_get_wallet_profile",
    "trading_rank_wallet_profiles",
    "trading_analyze_market_setup",
)

for _nexus_name in _NEXUS_READ_ONLY_TOOL_NAMES:
    _nexus_handler = TOOLS.get(_nexus_name)
    if _nexus_handler is not None and _nexus_name not in TOOL_METADATA:
        register_tool(
            _nexus_name,
            _nexus_handler,
            risk_level="read_only",
            capabilities=("trading.analysis", "wallet.read"),
            autonomous=True,
            requires_approval=False,
            idempotent=True,
        )

# Registering a wallet watchlist changes local state; retain approval.
_nexus_watchlist_handler = TOOLS.get("trading_register_wallet")
if (
    _nexus_watchlist_handler is not None
    and "trading_register_wallet" not in TOOL_METADATA
):
    register_tool(
        "trading_register_wallet",
        _nexus_watchlist_handler,
        risk_level="low",
        capabilities=("wallet.watchlist.write",),
        autonomous=False,
        requires_approval=True,
        idempotent=True,
    )

# NEXUS_EXTERNAL_HUB_REGISTRATION
try:
    from integrations.external_hub.tools import EXTERNAL_TOOLS
    if isinstance(TOOLS, dict):
        TOOLS.update(EXTERNAL_TOOLS)
except Exception:
    # Optional integrations must not prevent core NEXUS startup.
    pass
# END_NEXUS_EXTERNAL_HUB_REGISTRATION
