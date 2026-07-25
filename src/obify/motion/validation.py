from __future__ import annotations

from typing import Any

from obify.motion.contracts import MotionProviderCapabilities
from obify.motion.providers.depthflow.presets import DepthFlowPresetError, resolve_depthflow_preset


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
        _required_string(item, "reason")
        if item.get("negative_prompt") is not None and not capabilities.supports_negative_prompts:
            raise MotionDirectionValidationError(
                f"motion_director clip {clip_id} supplied a negative_prompt for provider {capabilities.provider_id}"
            )
        if capabilities.provider_id == "depthflow":
            if item.get("camera") is not None:
                raise MotionDirectionValidationError(
                    f"motion_director clip {clip_id} must choose preset, not raw camera values"
                )
            preset = _required_string(item, "preset")
            try:
                resolved_preset = resolve_depthflow_preset(preset)
            except DepthFlowPresetError as exc:
                raise MotionDirectionValidationError(
                    f"motion_director clip {clip_id} supplied invalid depthflow preset: {exc}"
                ) from exc
            item["preset"] = resolved_preset.name
        elif capabilities.provider_id == "fal":
            _required_string(item, "prompt")
            options = item.get("options")
            if options is not None and not isinstance(options, dict):
                raise MotionDirectionValidationError(
                    f"motion_director clip {clip_id} options must be a mapping"
                )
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
