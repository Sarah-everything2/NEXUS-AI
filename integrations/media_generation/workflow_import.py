from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from integrations.media_generation import client
from integrations.media_generation.workflow_source_audit import (
    OFFICIAL_SOURCES,
    audit_official_workflow_template,
)

ROOT = Path(__file__).resolve().parents[2]
API_ROOT = ROOT / "workflows" / "video" / "api"
SOURCE_ROOT = ROOT / "workflows" / "video" / "source_templates"

SOURCE_FILES = {
    ("wan2_1", "text_to_video"): "wan2_1_text_to_video.ui.json",
    ("wan2_1", "image_to_video"): "wan2_1_image_to_video.ui.json",
}

EXPECTED_SOURCE_HASHES = {
    ("wan2_1", "text_to_video"):
        "6cfcb2bcc842926d462667f1858651a7a73d698591013e4d0370bdc2984a6fea",
    ("wan2_1", "image_to_video"):
        "e0940c33343a96b70ac51ea44ed06ddef87dbc15bb35d998f8330b20c593c9c2",
}

MAX_API_WORKFLOW_BYTES = 20 * 1024 * 1024
VIDEO_OUTPUT_NODES = {
    "SaveVideo",
    "VHS_VideoCombine",
}


def _contained_file(path: str | Path, allowed_root: Path) -> Path:
    candidate = Path(path).expanduser().resolve(strict=True)
    root = allowed_root.resolve(strict=True)

    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError("File is outside its approved directory.") from exc

    if not candidate.is_file():
        raise ValueError("Expected a regular file.")

    return candidate


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def validate_api_export(
    api_path: str | Path,
    *,
    model_id: str,
    mode: str,
    model_root: str | Path,
    comfyui_version: str,
) -> dict[str, Any]:
    """
    Validate a manually exported ComfyUI API workflow.

    This function does not approve, execute, launch, download, or submit anything.
    """
    key = (model_id, mode)

    if key not in SOURCE_FILES:
        raise ValueError("No audited official source template exists for this model and mode.")

    if not isinstance(comfyui_version, str) or not comfyui_version.strip():
        raise ValueError("A pinned ComfyUI version is required.")

    api_file = _contained_file(api_path, API_ROOT)

    if api_file.stat().st_size <= 0:
        raise ValueError("API workflow file is empty.")

    if api_file.stat().st_size > MAX_API_WORKFLOW_BYTES:
        raise ValueError("API workflow exceeds the 20 MB size limit.")

    source_file = _contained_file(
        SOURCE_ROOT / SOURCE_FILES[key],
        SOURCE_ROOT,
    )

    source_report = audit_official_workflow_template(
        source_file,
        nexus_root=ROOT,
        model_id=model_id,
        mode=mode,
        source_url=OFFICIAL_SOURCES[key],
    )

    expected_hash = EXPECTED_SOURCE_HASHES[key]
    if source_report.get("sha256") != expected_hash:
        raise ValueError("Official source template hash does not match the audited fingerprint.")

    try:
        raw = api_file.read_bytes()
        workflow = json.loads(raw.decode("utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("API workflow is not readable valid JSON.") from exc

    client.validate_api_workflow(workflow)

    class_types = {
        node["class_type"]
        for node in workflow.values()
    }

    if not class_types.intersection(VIDEO_OUTPUT_NODES):
        raise ValueError("API workflow has no recognized video output node.")

    model_directory = Path(model_root).expanduser().resolve(strict=True)
    if not model_directory.is_dir():
        raise ValueError("ComfyUI model root must be a directory.")

    graph_strings = set(_strings(workflow))
    verified_models = []

    for item in source_report.get("models", []):
        if not isinstance(item, dict):
            raise ValueError("Source audit returned malformed model metadata.")

        filename = item.get("name")
        directory = item.get("directory")

        if (
            not isinstance(filename, str)
            or not filename
            or Path(filename).name != filename
            or not isinstance(directory, str)
            or not directory
        ):
            raise ValueError("Source model metadata is incomplete or unsafe.")

        relative_directory = Path(directory)
        if relative_directory.is_absolute() or ".." in relative_directory.parts:
            raise ValueError("Source model directory is unsafe.")

        if filename not in graph_strings:
            raise ValueError(
                f"Exported API workflow does not reference required model: {filename}"
            )

        model_file = (model_directory / relative_directory / filename).resolve(strict=True)

        try:
            model_file.relative_to(model_directory)
        except ValueError as exc:
            raise ValueError("Model file resolves outside the configured model directory.") from exc

        if not model_file.is_file():
            raise ValueError(f"Required model is not a regular file: {filename}")

        verified_models.append({
            "name": filename,
            "directory": relative_directory.as_posix(),
            "size_bytes": model_file.stat().st_size,
        })

    return {
        "model_id": model_id,
        "mode": mode,
        "api_workflow_path": str(api_file),
        "api_workflow_sha256": hashlib.sha256(raw).hexdigest(),
        "source_template_path": str(source_file),
        "source_template_sha256": source_report["sha256"],
        "comfyui_version": comfyui_version.strip(),
        "api_node_count": len(workflow),
        "api_node_types": sorted(class_types),
        "required_models": verified_models,
        "compatibility_status": "validated",
        "approved": False,
        "executable": False,
        "submission_permitted": False,
    }
