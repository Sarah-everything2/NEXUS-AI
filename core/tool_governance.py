"""Shared NEXUS CORE tool-governance definitions.

Only bounded, routine operations belong in this autonomous allowlist.
Consequential actions remain subject to their dedicated approval controls.
"""

AUTONOMOUS_SAFE_TOOLS = frozenset({
    "list_files",
    "read_file",
    "trend_discovery",
    "web3_status",
    "web3_chain_health",
    "web3_chain_head",
    "web3_scan_evm_events",
    "web3_scan_solana_events",
    "web3_token_market",
    "trading_calculate_position_size",
    "trading_score_market_signal",
    "trading_analyze_wallet_event",

    "signal_commander_discover",
    "signal_commander_dashboard",
    "signal_commander_memory",
    "signal_commander_insights",
    "signal_commander_report_search",
    "signal_commander_registry_audit",

    "xmrig_status",
    "xmrig_health",
    "xmrig_logs",

    "video_probe",
    "video_transcribe",
    "video_detect_highlights",
    "video_extract_clip",
    "video_create_vertical_short",
    "video_create_subtitles",
    "video_burn_subtitles",

    "youtube_status",
    "youtube_channel",

    "x_status",
    "x_account",
    "x_analytics",
    "x_search_trends",
    "x_account_timeline",

    "mt5_get_account",
    "mt5_get_price",
    "mt5_get_positions",
    "mt5_get_history",
    "mt5_get_strategy_signal",
})


def authorize_autonomous_tool(agent, tool_name):
    """Fail-closed authorization for every autonomous CORE tool call."""
    import json
    from pathlib import Path

    if tool_name not in AUTONOMOUS_SAFE_TOOLS:
        return False, "Tool is not authorized for autonomous execution."

    policy_path = Path(__file__).resolve().parents[1] / "config" / "autonomy_policy.json"

    try:
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        autonomy = policy.get("autonomy", {})
        safety = policy.get("safety", {})

        if not autonomy.get("autonomous_task_execution", False):
            return False, "Autonomous execution is disabled by policy."

        if not safety.get("require_existing_tool_permissions", False):
            return False, "Existing tool permissions are not enforced."

        if safety.get("automatic_dangerous_tool_execution", True):
            return False, "Dangerous automatic execution is prohibited."

        if not safety.get("require_emergency_stop_check", False):
            return False, "Emergency-stop enforcement is not enabled."

        coordinator = getattr(agent, "autonomy", None)
        stop_check = getattr(coordinator, "_check_stop", None)

        if not callable(stop_check):
            return False, "Emergency-stop mechanism is unavailable."

        stop_check()

        if not agent._tool_allowed(tool_name):
            return False, "Tool permission denied for this account."

        return True, "Authorized by shared CORE governance."

    except Exception as exc:
        return False, f"Autonomous execution blocked: {exc}"
