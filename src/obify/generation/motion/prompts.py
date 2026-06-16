from __future__ import annotations

from typing import Any

from obify.generation.models import GenerationJob


def motion_prompt(job: GenerationJob) -> str:
    prompt = _template_adapted_prompt(job)
    intent = _motion_intent(job.params.get("motion_intent"))
    if not intent:
        return prompt

    instructions = [
        "Animate the provided still image without changing its subject, identity, composition, era, lighting, or style.",
        _camera_instruction(intent),
        _pacing_instruction(intent),
        "Preserve all important visual details from the source image; do not add cuts, new events, text, logos, captions, subtitles, or watermarks.",
    ]
    if prompt:
        instructions.insert(1, f"Source image description: {prompt}")
    return " ".join(part for part in instructions if part)


def _template_adapted_prompt(job: GenerationJob) -> str:
    prompt = (job.prompt or "").strip()
    direction = job.params.get("template_direction")
    if not isinstance(direction, dict):
        return prompt
    visual = direction.get("visual_style_brief")
    motion = direction.get("motion_plan")
    parts = [prompt] if prompt else []
    if isinstance(visual, dict) and visual.get("prompt_guidance"):
        parts.append("Template visual adaptation: " + str(visual["prompt_guidance"]))
    if isinstance(motion, dict) and motion.get("generated_motion_guidance"):
        parts.append("Template motion adaptation: " + str(motion["generated_motion_guidance"]))
    adaptation = job.params.get("template_adaptation")
    if isinstance(adaptation, dict):
        if adaptation.get("safe_areas"):
            parts.append(f"Preserve safe-area composition: {adaptation['safe_areas']}.")
        if adaptation.get("palette"):
            parts.append("Maintain palette: " + ", ".join(str(item) for item in adaptation["palette"]) + ".")
        if adaptation.get("avoid_rules"):
            parts.append("Avoid: " + "; ".join(str(item) for item in adaptation["avoid_rules"]) + ".")
    if len(parts) == 1:
        return prompt
    parts.append("Preserve the scene meaning exactly and do not add unsupported facts.")
    return " ".join(parts)


def _motion_intent(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    return {
        "move": str(raw.get("move") or "push"),
        "direction": str(raw.get("direction") or "in"),
        "intensity": str(raw.get("intensity") or "subtle"),
        "anchor": str(raw.get("anchor") or "center"),
        "settle_last_sec": raw.get("settle_last_sec") or 0.0,
        "zoom_scale": raw.get("zoom_scale") or 1.08,
        "parallax_strength": raw.get("parallax_strength") or 0.35,
    }


def _camera_instruction(intent: dict[str, Any]) -> str:
    move = intent["move"]
    direction = intent["direction"]
    intensity = intent["intensity"]
    anchor = intent["anchor"]
    strength = _strength_phrase(intensity)
    anchor_phrase = _anchor_phrase(anchor)

    if move == "locked":
        return f"Keep the camera nearly locked on {anchor_phrase}, with only minimal natural image stabilization."
    if move == "push":
        return f"Use a {strength} slow push-in toward {anchor_phrase}."
    if move == "pull":
        return f"Use a {strength} slow pull-back from {anchor_phrase}, revealing slightly more of the frame."
    if move == "pan":
        return f"Use a {strength} slow pan {direction.replace('_', ' ')} while keeping {anchor_phrase} visually stable."
    if move == "diagonal_pan":
        return f"Use a {strength} slow diagonal pan {direction.replace('_', ' ')} with gentle parallax."
    if move == "push_pan":
        return f"Use a {strength} slow push-in combined with a subtle pan {direction.replace('_', ' ')}."
    if move == "drift":
        return f"Use a {strength} atmospheric drift {direction.replace('_', ' ')} with gentle parallax depth."
    if move == "settle":
        return f"Use a {strength} settling move toward {anchor_phrase}, easing into a steady final frame."
    if move == "orbit":
        return f"Use a {strength} slight orbit around {anchor_phrase}, preserving the original composition."
    if move == "dolly_zoom":
        return f"Use a {strength} controlled dolly-zoom effect centered on {anchor_phrase}."
    if move == "rack_focus":
        return f"Use a {strength} rack-focus style depth shift centered on {anchor_phrase}."
    return f"Use a {strength} slow cinematic camera move centered on {anchor_phrase}."


def _pacing_instruction(intent: dict[str, Any]) -> str:
    settle = _float(intent.get("settle_last_sec"), default=0.0)
    zoom = _float(intent.get("zoom_scale"), default=1.08)
    parallax = _float(intent.get("parallax_strength"), default=0.35)
    parts = [
        "Keep movement smooth, continuous, and documentary-realistic.",
        f"Use about {zoom:g}x zoom scale and {parallax:g} parallax strength as a guide.",
    ]
    if settle > 0:
        parts.append(f"Settle into a still final frame for the last {settle:g} seconds.")
    return " ".join(parts)


def _strength_phrase(intensity: str) -> str:
    if intensity == "dramatic":
        return "dramatic but controlled"
    if intensity == "normal":
        return "moderate"
    return "subtle"


def _anchor_phrase(anchor: str) -> str:
    phrases = {
        "center": "the center of the frame",
        "face_left_third": "the face or subject on the left third",
        "object_right": "the object on the right side of the frame",
        "horizon": "the horizon line",
    }
    return phrases.get(anchor, anchor.replace("_", " "))


def _float(value: Any, *, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
