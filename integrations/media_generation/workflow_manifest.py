from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any


_MANIFESTS: dict[str, dict[str, Any]] = {
    "wan2_1": {
        "model_id": "wan2_1",
        "name": "Wan 2.1",
        "source_url": "https://github.com/Wan-Video/Wan2.1",
        "license": "Apache-2.0",
        "license_status": "verified",
        "supported_modes": ["text_to_video", "image_to_video"],
        "model_revision": None,
        "model_hash": None,
        "required_comfyui_version": None,
        "required_custom_nodes": [],
        "workflow_files": {},
        "compatibility_status": "not_imported",
        "approved": False,
    },
    "ltx_2_5": {
        "model_id": "ltx_2_5",
        "name": "LTX-2.5",
        "source_url": "https://github.com/Lightricks/LTX-Video",
        "license": "LTX Community License",
        "license_status": "review_required",
        "supported_modes": ["text_to_video", "image_to_video"],
        "model_revision": None,
        "model_hash": None,
        "required_comfyui_version": None,
        "required_custom_nodes": [],
        "workflow_files": {},
        "compatibility_status": "not_imported",
        "approved": False,
    },
    "hunyuan_video": {
        "model_id": "hunyuan_video",
        "name": "HunyuanVideo",
        "source_url": "https://github.com/Tencent-Hunyuan/HunyuanVideo",
        "license": "Review required",
        "license_status": "review_required",
        "supported_modes": ["text_to_video", "image_to_video"],
        "model_revision": None,
        "model_hash": None,
        "required_comfyui_version": None,
        "required_custom_nodes": [],
        "workflow_files": {},
        "compatibility_status": "not_imported",
        "approved": False,
    },
}


def list_workflow_manifests() -> list[dict[str, Any]]:
    return deepcopy(list(_MANIFESTS.values()))


def get_workflow_manifest(model_id: str) -> dict[str, Any]:
    if not isinstance(model_id, str) or model_id not in _MANIFESTS:
        raise KeyError(f"Unknown video model: {model_id!r}")
    return deepcopy(_MANIFESTS[model_id])


def evaluate_workflow_readiness(
    manifest: dict[str, Any],
    *,
    nexus_root: str | Path,
    mode: str,
    comfyui_version: str | None = None,
    installed_custom_nodes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Fail-closed compatibility check. This function never launches anything."""
    reasons: list[str] = []

    if not isinstance(manifest, dict):
        return {"ready": False, "reasons": ["Manifest must be an object."]}

    if manifest.get("compatibility_status") != "validated":
        reasons.append("Workflow has not been imported and validated.")

    if manifest.get("approved") is not True:
        reasons.append("Model has not received explicit approval.")

    if manifest.get("license_status") != "verified":
        reasons.append("Model licence requires review.")

    if mode not in manifest.get("supported_modes", []):
        reasons.append("Requested generation mode is not supported.")

    required_version = manifest.get("required_comfyui_version")
    if not isinstance(required_version, str) or not required_version.strip():
        reasons.append("Required ComfyUI version has not been pinned.")
    elif comfyui_version != required_version:
        reasons.append("Installed ComfyUI version does not match the pinned version.")

    files = manifest.get("workflow_files")
    workflow_path = files.get(mode) if isinstance(files, dict) else None

    if not isinstance(workflow_path, str) or not workflow_path.strip():
        reasons.append("No verified workflow file is registered for this mode.")
    else:
        try:
            root = Path(nexus_root).resolve(strict=True)
            workflow_root = (root / "workflows" / "video").resolve(strict=True)
            candidate = (root / workflow_path).resolve(strict=True)
            candidate.relative_to(workflow_root)

            if not candidate.is_file():
                reasons.append("Registered workflow is not a regular file.")
        except (OSError, RuntimeError, ValueError):
            reasons.append("Workflow path is missing or outside the approved workflow directory.")

    nodes = manifest.get("required_custom_nodes")
    if not isinstance(nodes, list):
        reasons.append("Custom-node requirements are malformed.")
    else:
        installed = installed_custom_nodes or {}
        for node in nodes:
            if not isinstance(node, dict):
                reasons.append("A custom-node requirement is malformed.")
                continue

            repository = node.get("repository")
            revision = node.get("revision")

            if not isinstance(repository, str) or not repository.strip():
                reasons.append("A custom-node repository is missing.")
            elif not isinstance(revision, str) or not revision.strip():
                reasons.append(f"Custom-node revision is not pinned: {repository}.")
            elif installed.get(repository) != revision:
                reasons.append(f"Custom node missing or revision mismatch: {repository}.")

    return {"ready": not reasons, "reasons": reasons}


def validate_manifest_registry() -> bool:
    required = {
        "model_id", "name", "source_url", "license", "license_status",
        "supported_modes", "model_revision", "model_hash",
        "required_comfyui_version", "required_custom_nodes",
        "workflow_files", "compatibility_status", "approved",
    }

    for key, manifest in _MANIFESTS.items():
        if not isinstance(manifest, dict) or not required.issubset(manifest):
            return False
        if manifest["model_id"] != key:
            return False
        if manifest["approved"] is not False:
            return False
        if manifest["compatibility_status"] != "not_imported":
            return False
        if manifest["workflow_files"] != {}:
            return False
        if not isinstance(manifest["supported_modes"], list):
            return False
        if not isinstance(manifest["required_custom_nodes"], list):
            return False

    return True
