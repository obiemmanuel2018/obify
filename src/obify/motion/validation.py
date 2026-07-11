from __future__ import annotations

from typing import Any

from obify.motion.contracts import MotionProviderCapabilities
from obify.motion.providers.depthflow.presets import DepthFlowPresetError, resolve_depthflow_preset


class MotionDirectionValidationError(ValueError):
    """Raised when Motion Director output cannot be trusted."""


DEPTHFLOW_CAMERA_LIMITS: dict[str, tuple[float, float]] = {
    "zoom_start": (0.96, 1.04),
    "zoom_end": (0.96, 1.14),
    "offset_x": (-0.06, 0.06),
    "offset_y": (-0.04, 0.04),
    "steady": (0.65, 1.0),
}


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
        reason = item.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            fallback_reason = item.get("camera_behavior") or item.get("motion_intent")
            item["reason"] = str(fallback_reason).strip() if fallback_reason else "Provider-aware motion choice."
        if item.get("negative_prompt") is not None and not capabilities.supports_negative_prompts:
            raise MotionDirectionValidationError(
                f"motion_director clip {clip_id} supplied a negative_prompt for provider {capabilities.provider_id}"
            )
        provider_params = item.get("provider_params", {})
        if provider_params is not None and not isinstance(provider_params, dict):
            raise MotionDirectionValidationError(
                f"motion_director clip {clip_id} provider_params must be a mapping"
            )
        if capabilities.provider_id == "depthflow":
            if isinstance(provider_params, dict) and provider_params:
                raise MotionDirectionValidationError(
                    f"motion_director clip {clip_id} must not include provider_params for provider depthflow"
                )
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
            item.pop("provider_params", None)
        elif capabilities.provider_id == "fal":
            _required_string(item, "prompt")
            options = item.get("options")
            if options is not None and not isinstance(options, dict):
                raise MotionDirectionValidationError(
                    f"motion_director clip {clip_id} options must be a mapping"
                )
            if isinstance(provider_params, dict) and provider_params:
                item["options"] = {**provider_params, **(options if isinstance(options, dict) else {})}
                item.pop("provider_params", None)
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
    unknown_params = sorted(set(provider_params) - {"camera"})
    if unknown_params:
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} provider_params has unsupported key(s): "
            + ", ".join(unknown_params)
        )
    camera = provider_params.get("camera")
    if camera is None:
        raise MotionDirectionValidationError(f"motion_director clip {clip_id} must include camera")
    if not isinstance(camera, dict):
        raise MotionDirectionValidationError(f"motion_director clip {clip_id} provider_params.camera must be a mapping")
    allowed = {"zoom_start", "zoom_end", "offset_x", "offset_y", "steady"}
    unknown = sorted(set(camera) - allowed)
    if unknown:
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} provider_params.camera has unsupported key(s): "
            + ", ".join(unknown)
        )
    for key, (minimum, maximum) in DEPTHFLOW_CAMERA_LIMITS.items():
        _optional_number(camera, key, clip_id, minimum=minimum, maximum=maximum)


def _normalize_depthflow_params(provider_params: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(provider_params)
    raw_camera = normalized.get("camera")
    camera = dict(raw_camera) if isinstance(raw_camera, dict) else None
    for key in tuple(normalized):
        if not key.startswith("camera."):
            continue
        camera_key = key.split(".", 1)[1]
        if camera_key:
            if camera is None:
                camera = {}
            camera[camera_key] = normalized.pop(key)
    for key in tuple(normalized):
        if key not in DEPTHFLOW_CAMERA_LIMITS:
            continue
        if camera is None:
            camera = {}
        camera[key] = normalized.pop(key)
    if camera is not None:
        normalized["camera"] = camera
    return normalized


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
