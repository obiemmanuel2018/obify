from __future__ import annotations

from typing import Any

from obify.motion.contracts import MotionProviderCapabilities


class MotionDirectionValidationError(ValueError):
    """Raised when Motion Director output cannot be trusted."""


def validate_motion_director_intent(
    intent: dict[str, Any],
    *,
    capabilities: MotionProviderCapabilities,
    expected_clip_ids: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Validate provider-aware Motion Director intent."""

    if not isinstance(intent, dict):
        raise MotionDirectionValidationError("motion_director intent must be a mapping")
    provider = _required_string(intent, "provider")
    if provider != capabilities.provider_id:
        raise MotionDirectionValidationError(
            f"motion_director provider must remain {capabilities.provider_id}; got {provider!r}"
        )
    directions = intent.get("clip_directions")
    if not isinstance(directions, list) or not directions:
        raise MotionDirectionValidationError("motion_director intent must include clip_directions")
    seen: set[str] = set()
    for item in directions:
        if not isinstance(item, dict):
            raise MotionDirectionValidationError("motion_director clip_directions items must be mappings")
        clip_id = _required_string(item, "clip_id")
        if clip_id in seen:
            raise MotionDirectionValidationError(f"motion_director returned duplicate clip_id {clip_id!r}")
        seen.add(clip_id)
        item_provider = _required_string(item, "provider")
        if item_provider != capabilities.provider_id:
            raise MotionDirectionValidationError(
                f"motion_director clip {clip_id} provider must be {capabilities.provider_id}; got {item_provider!r}"
            )
        _required_string(item, "motion_intent")
        if capabilities.supports_prompts:
            _required_string(item, "prompt")
        if item.get("negative_prompt") is not None and not capabilities.supports_negative_prompts:
            raise MotionDirectionValidationError(
                f"motion_director clip {clip_id} supplied a negative_prompt for provider {capabilities.provider_id}"
            )
        _optional_string_list(item, "action_constraints", clip_id)
        _optional_string_list(item, "continuity_notes", clip_id)
        provider_params = item.get("provider_params", {})
        if provider_params is not None and not isinstance(provider_params, dict):
            raise MotionDirectionValidationError(
                f"motion_director clip {clip_id} provider_params must be a mapping"
            )
        if capabilities.provider_id == "depthflow":
            _validate_depthflow_params(clip_id, provider_params if isinstance(provider_params, dict) else {})
    if expected_clip_ids:
        missing = tuple(clip_id for clip_id in expected_clip_ids if clip_id not in seen)
        extra = tuple(clip_id for clip_id in seen if clip_id not in set(expected_clip_ids))
        if missing:
            raise MotionDirectionValidationError(
                "motion_director did not return directions for clip_id(s): " + ", ".join(missing)
            )
        if extra:
            raise MotionDirectionValidationError(
                "motion_director returned unexpected clip_id(s): " + ", ".join(extra)
            )
    return intent


def _required_string(mapping: dict[str, Any], key: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise MotionDirectionValidationError(f"motion_director intent missing {key}")
    return value.strip()


def _optional_string_list(mapping: dict[str, Any], key: str, clip_id: str) -> None:
    value = mapping.get(key, [])
    if value is None:
        return
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} {key} must be a list of strings"
        )


def _validate_depthflow_params(clip_id: str, provider_params: dict[str, Any]) -> None:
    preset = provider_params.get("preset")
    if preset is not None and (not isinstance(preset, str) or not preset.strip()):
        raise MotionDirectionValidationError(f"motion_director clip {clip_id} provider_params.preset must be a string")
    camera = provider_params.get("camera")
    if camera is None:
        return
    if not isinstance(camera, dict):
        raise MotionDirectionValidationError(f"motion_director clip {clip_id} provider_params.camera must be a mapping")
    allowed = {"zoom_start", "zoom_end", "offset_x", "offset_y", "steady", "focus"}
    unknown = sorted(set(camera) - allowed)
    if unknown:
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} provider_params.camera has unsupported key(s): "
            + ", ".join(unknown)
        )
    _optional_number(camera, "zoom_start", clip_id, minimum=0.5, maximum=2.0)
    _optional_number(camera, "zoom_end", clip_id, minimum=0.5, maximum=2.0)
    _optional_number(camera, "offset_x", clip_id, minimum=-1.0, maximum=1.0)
    _optional_number(camera, "offset_y", clip_id, minimum=-1.0, maximum=1.0)
    _optional_number(camera, "steady", clip_id, minimum=0.0, maximum=1.0)
    focus = camera.get("focus")
    if focus is not None and (not isinstance(focus, str) or not focus.strip()):
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} provider_params.camera.focus must be a string"
        )


def _optional_number(
    mapping: dict[str, Any],
    key: str,
    clip_id: str,
    *,
    minimum: float,
    maximum: float,
) -> None:
    value = mapping.get(key)
    if value is None:
        return
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} provider_params.camera.{key} must be a number"
        )
    if not minimum <= float(value) <= maximum:
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} provider_params.camera.{key} must be between {minimum} and {maximum}"
        )
