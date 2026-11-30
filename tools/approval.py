import sys
from core.settings import load_settings
from tools.github_tools import READ_ONLY_TOOLS


def _confirm_interactively(prompt, expected):
    """Never block a hosted service waiting for terminal input."""
    try:
        if not sys.stdin or not sys.stdin.isatty():
            print("BLOCKED: Interactive approval is unavailable.")
            return False
        return input(prompt) == expected
    except (EOFError, OSError):
        return False


def approve_tool_call(tool_name, arguments):

    settings = load_settings()

    print("\nNEXUS AI PERMISSION MANAGER")
    print("---------------------------")
    print("Requested tool:", tool_name)

    # File deletion always requires explicit permission.
    if tool_name == "delete_file":

        if not settings.get("allow_file_deletion", False):
            print("BLOCKED: File deletion is disabled.")
            return False

        return _confirm_interactively(
            "Type DELETE to confirm file deletion: ",
            "DELETE"
        )

    # All other operations require explicit approval.
    # Never expose argument values: they may contain credentials or private data.
    if isinstance(arguments, dict):
        print("Argument names:", ", ".join(sorted(str(k) for k in arguments)))
    else:
        print("Arguments: [redacted]")

    return _confirm_interactively(
        "Allow this action? Type YES to confirm: ",
        "YES"
    )


if __name__ == "__main__":
    print("NEXUS AI PERMISSION MANAGER")
    print("Status: READY")