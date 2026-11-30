from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


OFFICIAL_SOURCES = {
    ("wan2_1", "text_to_video"):
        "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/text_to_video_wan.json",
    ("wan2_1", "image_to_video"):
        "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/image_to_video_wan.json",
}

MAX_TEMPLATE_BYTES = 10 * 1024 * 1024
MAX_NODES = 2000


def audit_official_workflow_template(
    path: str | Path,
    *,
    nexus_root: str | Path,
    model_id: str,
    mode: str,
    source_url: str,
) -> dict[str, Any]:
    """Audit an official UI workflow as a source template, never as an API job."""
    expected_url = OFFICIAL_SOURCES.get((model_id, mode))
    if expected_url is None or source_url != expected_url:
        raise ValueError("Workflow source is not in the official source allowlist.")

    root = Path(nexus_root).resolve(strict=True)
    allowed_root = (root / "workflows" / "video" / "source_templates").resolve(strict=True)
    candidate = Path(path).resolve(strict=True)

    try:
        candidate.relative_to(allowed_root)
    except ValueError as exc:
        raise ValueError("Template path is outside the source-template directory.") from exc

    if not candidate.is_file():
        raise ValueError("Template must be a regular file.")

    size = candidate.stat().st_size
    if size <= 0 or size > MAX_TEMPLATE_BYTES:
        raise ValueError("Template size is invalid.")

    raw = candidate.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()

    try:
        document = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Template is not valid UTF-8 JSON.") from exc

    if not isinstance(document, dict):
        raise ValueError("Workflow document must be a JSON object.")

    nodes = document.get("nodes")
    if not isinstance(nodes, list) or not nodes or len(nodes) > MAX_NODES:
        raise ValueError("UI workflow nodes are missing or exceed the limit.")

    node_ids: set[str] = set()
    node_types: set[str] = set()
    models: list[dict[str, str]] = []

    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("Workflow contains a malformed node.")

        node_id = node.get("id")
        node_type = node.get("type")

        if isinstance(node_id, bool) or not isinstance(node_id, (int, str)):
            raise ValueError("Workflow contains an invalid node ID.")

        normalized_id = str(node_id)
        if not normalized_id or normalized_id in node_ids:
            raise ValueError("Workflow contains a duplicate or empty node ID.")
        node_ids.add(normalized_id)

        if not isinstance(node_type, str) or not node_type.strip():
            raise ValueError("Workflow contains a node without a type.")
        node_types.add(node_type)

        properties = node.get("properties", {})
        if not isinstance(properties, dict):
            raise ValueError("Workflow node properties must be an object.")

        declared_models = properties.get("models", [])
        if not isinstance(declared_models, list):
            raise ValueError("Workflow model metadata must be a list.")

        for model in declared_models:
            if not isinstance(model, dict):
                raise ValueError("Workflow contains malformed model metadata.")

            name = model.get("name")
            directory = model.get("directory")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Workflow model name is missing.")
            if not isinstance(directory, str) or not directory.strip():
                raise ValueError("Workflow model directory is missing.")

            model_url = model.get("url")
            if model_url is not None:
                if not isinstance(model_url, str) or not model_url.startswith(
                    "https://huggingface.co/"
                ):
                    raise ValueError("Workflow contains a model URL outside the approved host.")

            models.append({
                "name": name,
                "directory": directory,
            })

    if not any(node_type in {"SaveVideo", "VHS_VideoCombine"} for node_type in node_types):
        raise ValueError("Workflow has no recognized video output node.")

    return {
        "model_id": model_id,
        "mode": mode,
        "format": "comfyui_ui_workflow",
        "executable": False,
        "source_url": source_url,
        "sha256": digest,
        "size_bytes": size,
        "node_count": len(nodes),
        "node_types": sorted(node_types),
        "models": models,
        "status": "source_audited_api_export_required",
    }
