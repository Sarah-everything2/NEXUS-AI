"""Local-only ComfyUI API client. No cloud or paid-provider fallback."""

import ipaddress
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_URL = "http://127.0.0.1:8188"
MAX_WORKFLOW_BYTES = 20 * 1024 * 1024
MAX_RESPONSE_BYTES = 20 * 1024 * 1024


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


HTTP = urllib.request.build_opener(NoRedirectHandler())


def get_endpoint():
    return os.environ.get("NEXUS_COMFYUI_URL", DEFAULT_URL).strip()


def validate_local_endpoint(endpoint=None):
    endpoint = get_endpoint() if endpoint is None else endpoint

    if not isinstance(endpoint, str) or not endpoint:
        raise ValueError("ComfyUI endpoint must be a non-empty URL.")

    if any(char.isspace() for char in endpoint) or "\\" in endpoint:
        raise ValueError("ComfyUI endpoint contains invalid characters.")

    try:
        parsed = urllib.parse.urlsplit(endpoint)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("ComfyUI endpoint has an invalid URL or port.") from exc

    if parsed.scheme.lower() != "http" or not parsed.hostname:
        raise ValueError("ComfyUI must use a local HTTP endpoint.")

    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("ComfyUI endpoint contains unsupported URL components.")

    if parsed.path not in ("", "/") or "%" in parsed.netloc:
        raise ValueError("ComfyUI endpoint must contain only a local host and port.")

    if parsed.netloc.endswith(":"):
        raise ValueError("ComfyUI endpoint has an invalid port.")

    if port is not None and not 1 <= port <= 65535:
        raise ValueError("ComfyUI port must be between 1 and 65535.")

    host = parsed.hostname.lower()

    if host == "localhost":
        return endpoint.rstrip("/")

    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError(
            "Only localhost and numeric loopback IP addresses are allowed."
        ) from exc

    if not address.is_loopback:
        raise ValueError("Only loopback ComfyUI addresses are allowed.")

    return endpoint.rstrip("/")


def request_json(path, method="GET", payload=None, timeout=10):
    # Validate the path BEFORE creating or sending any network request.
    if not isinstance(path, str):
        raise ValueError("Invalid ComfyUI API path.")

    segments = path.split("/")

    if (
        not path.startswith("/")
        or path.startswith("//")
        or any(segment in (".", "..") for segment in segments)
        or not re.fullmatch(r"/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", path)
    ):
        raise ValueError("Invalid ComfyUI API path.")

    base = validate_local_endpoint()

    method = str(method).upper()
    if method not in ("GET", "POST"):
        raise ValueError("Unsupported ComfyUI HTTP method.")

    if not isinstance(timeout, (int, float)) or not 0 < timeout <= 120:
        raise ValueError("Request timeout must be between 0 and 120 seconds.")

    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}

    if data is not None:
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(
        base + path,
        data=data,
        headers=headers,
        method=method,
    )

    try:
        with HTTP.open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = exc.read(1000).decode("utf-8", errors="replace")
        raise RuntimeError(
            f"ComfyUI returned HTTP {exc.code}: {detail}"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ConnectionError(
            "Local ComfyUI is unavailable. No external fallback was attempted."
        ) from exc

    if len(raw) > MAX_RESPONSE_BYTES:
        raise RuntimeError("ComfyUI response exceeded the size limit.")

    try:
        return json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError("ComfyUI returned invalid JSON.") from exc


def validate_api_workflow(workflow):
    """Validate the basic ComfyUI API prompt-graph structure."""
    if not isinstance(workflow, dict) or not workflow:
        raise ValueError("Workflow must be a non-empty ComfyUI API graph.")

    if len(workflow) > 10000:
        raise ValueError("Workflow contains too many nodes.")

    for node_id, node in workflow.items():
        if (
            not isinstance(node_id, str)
            or not node_id
            or len(node_id) > 128
            or not re.fullmatch(r"[A-Za-z0-9_-]+", node_id)
        ):
            raise ValueError("Workflow contains an invalid node ID.")

        if not isinstance(node, dict):
            raise ValueError(f"Workflow node {node_id} must be an object.")

        class_type = node.get("class_type")
        inputs = node.get("inputs")

        if not isinstance(class_type, str) or not class_type.strip():
            raise ValueError(
                f"Workflow node {node_id} is missing a valid class_type."
            )

        if len(class_type) > 200:
            raise ValueError(f"Workflow node {node_id} has an invalid class_type.")

        if not isinstance(inputs, dict):
            raise ValueError(
                f"Workflow node {node_id} must contain an inputs object."
            )

    return workflow


def load_workflow(workflow_path):
    path = Path(workflow_path).expanduser().resolve()

    try:
        path.relative_to(ROOT)
    except ValueError as exc:
        raise ValueError(
            "Workflow must be stored inside the NEXUS project."
        ) from exc

    if not path.is_file():
        raise FileNotFoundError(f"Workflow not found: {path}")

    if path.stat().st_size > MAX_WORKFLOW_BYTES:
        raise ValueError("Workflow file exceeds the 20 MB size limit.")

    try:
        workflow = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("Workflow file is not valid JSON.") from exc

    validate_api_workflow(workflow)
    return workflow, str(path)


def submit_workflow(workflow_path, client_id):
    workflow, resolved_path = load_workflow(workflow_path)

    result = request_json(
        "/prompt",
        method="POST",
        payload={"prompt": workflow, "client_id": client_id},
        timeout=30,
    )

    prompt_id = result.get("prompt_id") if isinstance(result, dict) else None

    if not isinstance(prompt_id, str) or not prompt_id:
        raise RuntimeError(
            "ComfyUI did not return a valid prompt ID. Check workflow compatibility."
        )

    return {
        "prompt_id": prompt_id,
        "workflow_path": resolved_path,
        "comfyui_response": result,
    }


def get_history(prompt_id):
    if not isinstance(prompt_id, str) or not prompt_id or len(prompt_id) > 128:
        raise ValueError("Invalid ComfyUI prompt ID.")

    return request_json(
        "/history/" + urllib.parse.quote(prompt_id, safe="")
    )


def get_system_stats():
    return request_json("/system_stats")


def get_queue():
    return request_json("/queue")
