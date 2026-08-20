from __future__ import annotations

from typing import Any

from obify.motion.contracts import MotionProviderCapabilities
from obify.motion.providers.depthflow.presets import (
    DEPTHFLOW_RISK_FLAGS,
    DepthFlowPresetError,
    validate_depthflow_controls,
)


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
            _validate_depthflow_direction(item, clip_id=clip_id)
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


def _validate_depthflow_direction(item: dict[str, Any], *, clip_id: str) -> None:
    treatment = _required_string(item, "treatment")
    confidence = item.get("confidence")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} confidence must be between 0 and 1"
        )
    if not 0 <= float(confidence) <= 1:
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} confidence must be between 0 and 1"
        )
    risks = item.get("risk_flags", [])
    if not isinstance(risks, list) or any(not isinstance(flag, str) for flag in risks):
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} risk_flags must be an array of validated strings"
        )
    unknown_risks = tuple(flag for flag in risks if flag not in DEPTHFLOW_RISK_FLAGS)
    if unknown_risks:
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} supplied unknown risk_flags: "
            + ", ".join(unknown_risks)
        )
    if treatment == "still":
        forbidden = tuple(key for key in ("preset", "intensity", "direction") if item.get(key))
        if forbidden:
            raise MotionDirectionValidationError(
                f"motion_director clip {clip_id} still treatment cannot include: "
                + ", ".join(forbidden)
            )
        return
    if treatment != "depthflow":
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} treatment must be still or depthflow"
        )
    preset = _required_string(item, "preset")
    intensity = _required_string(item, "intensity")
    direction = _required_string(item, "direction")
    try:
        resolved = validate_depthflow_controls(
            preset,
            intensity=intensity,
            direction=direction,
            confidence=float(confidence),
            risk_flags=tuple(risks),
        )
    except DepthFlowPresetError as exc:
        raise MotionDirectionValidationError(
            f"motion_director clip {clip_id} supplied invalid depthflow controls: {exc}"
        ) from exc
    item["preset"] = resolved.name


def _required_string(mapping: dict[str, Any], key: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise MotionDirectionValidationError(f"motion_director intent missing {key}")
    return value.strip()
