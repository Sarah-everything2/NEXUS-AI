import sys
from core.settings import load_settings
from tools.github_tools import READ_ONLY_TOOLS


def _confirm_interactively(prompt, expected):
    """Never block a hosted service waiting for terminal input."""
    try:
        if not sys.stdin or not sys.stdin.isatty():
            print("BLOCKED: Interactive approval is unavailable.")
            return False
        return input(prompt).strip() == expected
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

    if tool_name == "github_publish_worktree":
        args = arguments if isinstance(arguments, dict) else {}
        print("GITHUB PUBLICATION REVIEW")
        print("Repository:", f"{args.get('owner', '?')}/{args.get('repo', '?')}")
        print("Branch:", args.get("branch", "?"))
        print("Commit:", " ".join(str(args.get("commit_message", "")).split())[:200])
        paths = args.get("paths", [])
        if isinstance(paths, list):
            print("Selected paths:")
            for item in paths[:100]:
                print(" -", str(item)[:240])
        print("Expected remote HEAD:", str(args.get("expected_remote_sha", ""))[:12])
        return _confirm_interactively(
            "Type PUBLISH to commit and push these selected files: ",
            "PUBLISH"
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