from skills.manager import list_skills
from tools.filesystem import list_files, read_file
from tools.web_research import fetch_page


SKILL_EXECUTORS = {
    "file_management": {
        "list": list_files,
        "read": read_file,
    }
}


def execute_skill(skill_name, action, **kwargs):
    if skill_name not in list_skills():
        raise ValueError("Unknown skill.")

    if skill_name not in SKILL_EXECUTORS:
        raise NotImplementedError(
            f"{skill_name} requires asynchronous execution or is not operational."
        )

    actions = SKILL_EXECUTORS[skill_name]

    if action not in actions:
        raise ValueError("Action not permitted for this skill.")

    return actions[action](**kwargs)


async def execute_openmausbot(action, **kwargs):
    if action not in ("list_tools", "call_tool"):
        raise ValueError("Action not permitted for OpenMausBot.")

    server_name = kwargs.get("server_name")
    if server_name != "openmausbot":
        raise PermissionError(
            "The OpenMausBot skill can access only its configured MCP server."
        )

    # Centralize discovery, allowlist, approval and capability enforcement.
    from tools import manager as tool_manager

    if action == "list_tools":
        return await tool_manager.execute_openmausbot_list_tools()

    tool_name = kwargs.get("tool_name")
    arguments = kwargs.get("arguments")

    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ValueError("A valid OpenMausBot tool name is required.")
    if arguments is not None and not isinstance(arguments, dict):
        raise ValueError("MCP arguments must be a dictionary.")

    return await tool_manager.execute_openmausbot_call_tool(
        tool_name,
        arguments=arguments or {},
    )


async def execute_skill_async(skill_name, action, **kwargs):
    if skill_name not in list_skills():
        raise ValueError("Unknown skill.")

    if skill_name == "openmausbot":
        return await execute_openmausbot(action, **kwargs)

    if skill_name == "web_research":
        if action != "fetch":
            raise ValueError("Action not permitted for this skill.")

        return await fetch_page(**kwargs)

    return execute_skill(skill_name, action, **kwargs)


if __name__ == "__main__":
    print("NEXUS AI SKILLS EXECUTION ENGINE")
    print("--------------------------------")
    print("Registered skills:", len(list_skills()))
    print("File Management: READY")
    print("Web Research: READY")
    print("OpenMausBot MCP: READY")
    print("MCP approval: REQUIRED")
