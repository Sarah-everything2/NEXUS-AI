"""Curated local video model catalogue.

Records are informational until model files, node dependencies and real
ComfyUI API workflows have been independently verified.
"""

from copy import deepcopy


_MODELS = {
    "wan2_1": {
        "name": "Wan 2.1",
        "publisher": "Wan-Video",
        "repository": "https://github.com/Wan-Video/Wan2.1",
        "generation_modes": ["text_to_video", "image_to_video"],
        "license": "Apache-2.0",
        "license_status": "verified_repository_license",
        "commercial_use": "Subject to Apache-2.0 terms.",
        "hardware_status": "requires_hardware_profile_review",
        "workflow_status": "not_yet_imported_or_validated",
        "required_custom_nodes": "Must be checked against the selected official ComfyUI workflow.",
        "automatic_download": False,
        "approved_for_generation": False,
    },
    "ltx_2_5": {
        "name": "LTX-2.5",
        "publisher": "Lightricks",
        "repository": "https://github.com/Lightricks/LTX-Video",
        "comfyui_extension": "https://github.com/Lightricks/ComfyUI-LTXVideo",
        "generation_modes": ["text_to_video", "image_to_video"],
        "license": "LTX-2.x Community License",
        "license_status": "separate_model_license_review_required",
        "commercial_use": "Review the model licence and commercial terms before use.",
        "hardware_status": "official_integration_guidance_lists_32gb_plus_vram_and_100gb_plus_disk",
        "workflow_status": "official_examples_available_not_yet_imported_or_validated",
        "required_custom_nodes": "ComfyUI core support plus version-compatible LTXVideo components where required.",
        "automatic_download": False,
        "approved_for_generation": False,
    },
    "hunyuan_video": {
        "name": "HunyuanVideo",
        "publisher": "Tencent",
        "repository": "https://github.com/Tencent-Hunyuan/HunyuanVideo",
        "generation_modes": ["text_to_video"],
        "license": "Repository-specific HunyuanVideo licence",
        "license_status": "review_required_before_adoption",
        "commercial_use": "Do not assume commercial permission; review the current licence.",
        "hardware_status": "official_examples_report_45gb_to_60gb_gpu_memory",
        "workflow_status": "not_yet_imported_or_validated",
        "required_custom_nodes": "Must be checked against a versioned ComfyUI workflow.",
        "automatic_download": False,
        "approved_for_generation": False,
    },
}


def list_video_models():
    """Return an isolated copy of all curated model records."""
    return deepcopy(list(_MODELS.values()))


def get_video_model(model_id):
    """Return one model record or raise KeyError for an unknown ID."""
    if not isinstance(model_id, str) or model_id not in _MODELS:
        raise KeyError("Unknown video model ID.")
    return deepcopy(_MODELS[model_id])


def get_video_models_for_mode(mode):
    """Return records that advertise a generation mode."""
    if mode not in {"text_to_video", "image_to_video"}:
        raise ValueError("Unsupported video generation mode.")

    return [
        model for model in list_video_models()
        if mode in model["generation_modes"]
    ]


def validate_catalogue():
    """Fail closed if catalogue records lose required safety metadata."""
    required = {
        "name",
        "publisher",
        "repository",
        "generation_modes",
        "license",
        "license_status",
        "commercial_use",
        "hardware_status",
        "workflow_status",
        "automatic_download",
        "approved_for_generation",
    }

    for model_id, model in _MODELS.items():
        if not isinstance(model_id, str) or not model_id:
            raise ValueError("Catalogue contains an invalid model ID.")

        if not isinstance(model, dict) or not required.issubset(model):
            raise ValueError(f"Catalogue record {model_id} is incomplete.")

        if model["automatic_download"] is not False:
            raise ValueError(f"Automatic downloads must remain disabled: {model_id}")

        if model["approved_for_generation"] is not False:
            raise ValueError(f"Unverified models cannot be generation-approved: {model_id}")

        if not model["generation_modes"]:
            raise ValueError(f"Model has no supported generation modes: {model_id}")

    return True
