import asyncio
import base64
import json
import os
import re
import subprocess
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import keyring
from github import Auth, Github
from fastmcp import Client


CONFIG = Path(__file__).resolve().parent.parent / "config" / "mcp_servers.json"
REPO_ROOT = Path(__file__).resolve().parent.parent

GITHUB_KEYRING_SERVICE = "NEXUS-AI-GITHUB"
GITHUB_KEYRING_ACCOUNT = "GITHUB_PERSONAL_ACCESS_TOKEN"

READ_ONLY_TOOLS = {
    "get_commit", "get_file_contents", "get_label",
    "get_latest_release", "get_me", "get_release_by_tag",
    "get_tag", "get_team_members", "get_teams",
    "issue_read", "list_branches", "list_commits",
    "list_issue_fields", "list_issue_types", "list_issues",
    "list_pull_requests", "list_releases",
    "list_repository_collaborators", "list_tags",
    "pull_request_read", "search_code", "search_commits",
    "search_issues", "search_pull_requests",
    "search_repositories", "search_users", "ui_get"
}

# Write operations are registered separately from the read-only MCP tools.
WRITE_TOOLS = {"publish_worktree"}
ALLOWED_TOOLS = READ_ONLY_TOOLS | WRITE_TOOLS


def _github_token():
    """Retrieve the GitHub credential from Windows Credential Manager."""
    token = keyring.get_password(
        GITHUB_KEYRING_SERVICE,
        GITHUB_KEYRING_ACCOUNT
    )
    if not token:
        # Compatibility fallback for existing deployments.
        token = os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN")

    if not token or not token.strip():
        raise RuntimeError(
            "GitHub credential is not installed in NEXUS secure storage."
        )
    return token.strip()


def _validate_publish_request(arguments):
    if not isinstance(arguments, dict):
        raise ValueError("GitHub publishing arguments must be an object.")

    owner = arguments.get("owner")
    repo = arguments.get("repo")
    branch = arguments.get("branch")
    message = arguments.get("commit_message")
    expected_sha = arguments.get("expected_remote_sha")
    paths = arguments.get("paths")

    if not isinstance(owner, str) or not re.fullmatch(
        r"[A-Za-z0-9_.-]{1,100}", owner
    ):
        raise ValueError("Invalid GitHub repository owner.")

    if not isinstance(repo, str) or not re.fullmatch(
        r"[A-Za-z0-9_.-]{1,100}", repo
    ):
        raise ValueError("Invalid GitHub repository name.")

    if not isinstance(branch, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}", branch
    ):
        raise ValueError("Invalid target branch.")

    if (
        ".." in branch
        or "//" in branch
        or branch.endswith(("/", "."))
        or "@{" in branch
        or any(part.startswith(".") or part.endswith(".lock")
               for part in branch.split("/"))
    ):
        raise ValueError("Unsafe target branch name.")

    if not isinstance(message, str) or not message.strip() or len(message) > 200:
        raise ValueError("Commit message must contain 1 to 200 characters.")

    if any(ord(char) < 32 and char not in "\t" for char in message):
        raise ValueError("Commit message contains invalid control characters.")

    if not isinstance(expected_sha, str) or not re.fullmatch(
        r"[0-9a-fA-F]{40}", expected_sha
    ):
        raise ValueError(
            "A verified 40-character expected_remote_sha is required."
        )

    if not isinstance(paths, list) or not 1 <= len(paths) <= 100:
        raise ValueError("Supply between 1 and 100 explicit file paths.")

    normalized = []
    seen = set()
    root = REPO_ROOT.resolve()

    forbidden_directories = {
        ".git", ".venv", "__pycache__", "node_modules"
    }
    forbidden_names = {
        "credentials.json", "service-account.json", "secrets.json",
        "token.txt", "id_rsa", "id_ed25519", "wallet.json",
        "private_key", "privatekey"
    }
    forbidden_suffixes = {
        ".pem", ".key", ".p12", ".pfx", ".jks", ".keystore",
        ".sqlite", ".sqlite3", ".db", ".log"
    }

    for raw_path in paths:
        if not isinstance(raw_path, str) or not raw_path:
            raise ValueError("Every publish path must be a non-empty string.")

        if (
            raw_path != raw_path.strip()
            or "\\" in raw_path
            or ":" in raw_path
            or raw_path.startswith("/")
            or any(char in raw_path for char in "*?[]")
        ):
            raise ValueError("Unsafe or ambiguous file path.")

        parts = raw_path.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise ValueError("Path traversal is not allowed.")

        lower_parts = [part.lower() for part in parts]
        basename = lower_parts[-1]

        if any(part in forbidden_directories for part in lower_parts):
            raise ValueError("Protected directory cannot be published.")

        if (
            basename in forbidden_names
            or basename == ".env"
            or basename.startswith(".env.")
            or basename.endswith(tuple(forbidden_suffixes))
        ):
            raise ValueError("Credential, secret or runtime data file blocked.")

        candidate = REPO_ROOT.joinpath(*parts).resolve(strict=False)
        if not candidate.is_relative_to(root):
            raise ValueError("File path resolves outside the NEXUS repository.")

        normalized_path = PurePosixPath(*parts).as_posix()
        if normalized_path in seen:
            raise ValueError("Duplicate file paths are not allowed.")

        seen.add(normalized_path)
        normalized.append(normalized_path)

    return {
        "owner": owner,
        "repo": repo,
        "branch": branch,
        "commit_message": message.strip(),
        "expected_remote_sha": expected_sha.lower(),
        "paths": normalized,
    }


def _remote_repository_identity(remote):
    if remote.startswith("git@github.com:"):
        path = remote.split(":", 1)[1]
    elif remote.startswith("ssh://git@github.com/"):
        path = urlparse(remote).path.strip("/")
    else:
        parsed = urlparse(remote)
        if parsed.scheme != "https" or parsed.hostname != "github.com":
            raise RuntimeError("Git origin must point to github.com over HTTPS or SSH.")
        if parsed.username or parsed.password:
            raise RuntimeError(
                "Remove embedded credentials from the Git origin URL."
            )
        path = parsed.path.strip("/")

    path = path.removesuffix(".git")
    parts = path.split("/")
    if len(parts) != 2 or not all(parts):
        raise RuntimeError("Could not identify owner/repository from Git origin.")

    return parts[0], parts[1]


def _git_environment(token):
    env = os.environ.copy()
    credential = base64.b64encode(
        f"x-access-token:{token}".encode("utf-8")
    ).decode("ascii")

    # Supply credentials only to this process and its Git child processes.
    # Do not write the token to .git/config or the remote URL.
    index = int(env.get("GIT_CONFIG_COUNT", "0"))
    env[f"GIT_CONFIG_KEY_{index}"] = "http.https://github.com/.extraheader"
    env[f"GIT_CONFIG_VALUE_{index}"] = f"AUTHORIZATION: basic {credential}"
    env["GIT_CONFIG_COUNT"] = str(index + 1)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "Never"
    return env


def _run_git(args, env, allowed_return_codes=(0,)):
    result = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90
    )

    if result.returncode not in allowed_return_codes:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        message = detail[0][:240] if detail else f"exit code {result.returncode}"
        raise RuntimeError(f"Git {args[0]} failed: {message}")

    return result


def _publish_worktree(arguments):
    request = _validate_publish_request(arguments)
    token = _github_token()

    # Verify that the installed GitHub credential has repository write access.
    client = Github(auth=Auth.Token(token), timeout=20)
    try:
        github_repo = client.get_repo(
            f"{request['owner']}/{request['repo']}"
        )

        if github_repo.full_name.lower() != (
            f"{request['owner']}/{request['repo']}".lower()
        ):
            raise RuntimeError("GitHub repository identity mismatch.")

        permissions = github_repo.permissions
        if permissions is None or getattr(permissions, "push", None) is not True:
            raise PermissionError(
                "GitHub API did not confirm repository push permission."
            )
    finally:
        client.close()

    env = _git_environment(token)

    remote = _run_git(
        ["remote", "get-url", "origin"], env
    ).stdout.strip()

    remote_owner, remote_repo = _remote_repository_identity(remote)
    if (
        remote_owner.lower() != request["owner"].lower()
        or remote_repo.lower() != request["repo"].lower()
    ):
        raise RuntimeError(
            "Git origin does not match the requested GitHub repository."
        )

    current_branch = _run_git(
        ["branch", "--show-current"], env
    ).stdout.strip()

    if current_branch != request["branch"]:
        raise RuntimeError(
            "Checked-out local branch does not match the requested target branch."
        )

    remote_result = _run_git(
        ["ls-remote", "origin", f"refs/heads/{request['branch']}"],
        env
    )
    remote_lines = remote_result.stdout.strip().splitlines()

    if not remote_lines:
        raise RuntimeError("Target GitHub branch does not exist.")

    remote_sha = remote_lines[0].split()[0].lower()
    if remote_sha != request["expected_remote_sha"]:
        raise RuntimeError(
            "GitHub branch changed since it was reviewed. Refresh before publishing."
        )

    local_sha = _run_git(["rev-parse", "HEAD"], env).stdout.strip().lower()
    if local_sha != remote_sha:
        raise RuntimeError(
            "Local HEAD differs from GitHub. Synchronize and review before publishing."
        )

    changed = _run_git(
        ["status", "--porcelain", "--", *request["paths"]],
        env
    ).stdout.strip()

    if not changed:
        raise RuntimeError("None of the selected paths has pending changes.")

    # Stage only the selected paths. Other staged changes are left untouched.
    _run_git(["add", "--", *request["paths"]], env)

    diff_check = _run_git(
        ["diff", "--cached", "--quiet", "--", *request["paths"]],
        env,
        allowed_return_codes=(0, 1)
    )
    if diff_check.returncode == 0:
        raise RuntimeError("Selected paths contain no staged changes.")

    _run_git(
        [
            "commit", "--only",
            "-m", request["commit_message"],
            "--", *request["paths"]
        ],
        env
    )

    commit_sha = _run_git(
        ["rev-parse", "HEAD"], env
    ).stdout.strip().lower()

    try:
        _run_git(
            ["push", "origin", f"HEAD:refs/heads/{request['branch']}"],
            env
        )
    except Exception as exc:
        raise RuntimeError(
            f"Local commit {commit_sha[:12]} was created, but GitHub push "
            f"was not confirmed. Inspect the local commit before retrying. "
            f"Reason: {type(exc).__name__}"
        ) from None

    verification = _run_git(
        ["ls-remote", "origin", f"refs/heads/{request['branch']}"],
        env
    )
    verified_lines = verification.stdout.strip().splitlines()

    if not verified_lines or verified_lines[0].split()[0].lower() != commit_sha:
        raise RuntimeError(
            f"Push returned successfully, but remote verification did not "
            f"confirm commit {commit_sha[:12]}."
        )

    return {
        "status": "published",
        "repository": f"{request['owner']}/{request['repo']}",
        "branch": request["branch"],
        "commit_sha": commit_sha,
        "commit_url": (
            f"https://github.com/{request['owner']}/"
            f"{request['repo']}/commit/{commit_sha}"
        ),
        "published_paths": request["paths"],
        "other_staged_changes_preserved": True,
        "remote_verified": True,
    }


async def github_call(tool_name, arguments):
    if tool_name == "publish_worktree":
        return await asyncio.to_thread(_publish_worktree, arguments)

    if tool_name not in READ_ONLY_TOOLS:
        raise PermissionError("GitHub tool not allowed.")

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    server = config["mcpServers"]["github"]
    token = _github_token()

    server_env = server.get("env")
    if not isinstance(server_env, dict):
        server_env = {}
    server["env"] = {
        **server_env,
        "GITHUB_PERSONAL_ACCESS_TOKEN": token
    }

    async with Client({"mcpServers": {"github": server}}) as client:
        async def skip_schema_validation(name, result):
            return None

        client.session.validate_tool_result = skip_schema_validation
        return await client.call_tool_mcp(tool_name, arguments)