"""Small deterministic prompt builders for timed visual clips."""

from __future__ import annotations

from typing import Any

from obify.domain import Clip, ScenePlan


def build_clip_prompt(
    clip: Clip,
    *,
    scene: ScenePlan | None,
    tone: str | None,
    visual_language: dict[str, Any],
    character_names: tuple[str, ...] = (),
    previous_clip: dict[str, Any] | None = None,
    next_clip: dict[str, Any] | None = None,
) -> str:
    """Build one focused generation prompt from one timed clip."""
    viewer_takeaway = clip.viewer_takeaway or clip.metadata.get("viewer_takeaway")
    visual_purpose = clip.visual_purpose or clip.metadata.get("visual_purpose") or clip.metadata.get("clip_purpose")
    visual_moment = clip.metadata.get("visual_moment")
    source_ids = tuple(clip.metadata.get("source_ids") or ())
    claim_ids = tuple(clip.metadata.get("claim_ids") or ())
    evidence = ", ".join((*map(str, source_ids), *map(str, claim_ids)))
    parts = [
        f"viewer takeaway: {viewer_takeaway}" if viewer_takeaway else None,
        f"visual purpose: {visual_purpose}" if visual_purpose else None,
        f"visual moment: {visual_moment}" if visual_moment else None,
        f"evidence focus: {evidence}" if evidence else None,
        clip.visual_brief,
        f"narration meaning: {clip.narration}" if clip.narration else None,
        f"scene: {scene.title}" if scene is not None else None,
        f"tone: {tone}" if tone else None,
        f"characters: {', '.join(character_names)}" if character_names else None,
        _neighbor_instruction("previous clip", previous_clip),
        _neighbor_instruction("next clip", next_clip),
        _language_instruction(visual_language),
        "no modern objects unless explicitly required",
    ]
    return ", ".join(str(part).strip() for part in parts if part and str(part).strip())


def apply_prompt_style(
    prompt: str, visual_language: dict[str, Any], *, include_human: bool = False
) -> str:
    """Append configured style constraints without rewriting the creative intent."""
    instruction = _language_instruction(visual_language, include_human=include_human)
    if not instruction or instruction.lower() in prompt.lower():
        return prompt.strip()
    return f"{prompt.strip()}, {instruction}"


def _language_instruction(language: dict[str, Any], *, include_human: bool = False) -> str | None:
    human_style = _text(language.get("human_style"))
    values = [
        _text(language.get("style_anchor")),
        f"human rendering: {human_style}" if include_human and human_style else None,
        _text(language.get("medium")),
        _text(language.get("palette")),
        _text(language.get("lighting")),
        _text(language.get("composition")),
    ]
    negatives = language.get("negative_constraints")
    if isinstance(negatives, (list, tuple)) and negatives:
        values.append(f"avoid: {', '.join(str(item) for item in negatives)}")
    return ", ".join(value for value in values if value) or None


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def compile_visual_language(settings: dict[str, Any]) -> dict[str, Any]:
    """Compile the configured visual identity into prompt-ready values."""
    identity = settings.get("visual_identity") if isinstance(settings.get("visual_identity"), dict) else {}
    direction = identity.get("art_direction") if isinstance(identity.get("art_direction"), dict) else {}
    rules = identity.get("channel_rules") if isinstance(identity.get("channel_rules"), dict) else {}

    def value(key: str) -> str | None:
        return _text(direction.get(key) if key in direction else identity.get(key))

    preset = _text(identity.get("preset"))
    variant = _text(identity.get("variant"))
    anchor = ", ".join(item for item in (
        f"preset {preset}" if preset else None,
        f"variant {variant}" if variant else None,
        value("medium"), value("linework"), value("lighting"), value("palette"), value("composition"),
    ) if item)
    avoid = list(_string_values(direction.get("avoid"))) + list(_string_values(rules.get("avoid")))
    if rules.get("no_readable_text") is True:
        avoid.append("readable text, labels, captions, logos, and watermarks")
    return {
        "preset": preset,
        "variant": variant,
        "style_anchor": anchor,
        "human_style": value("character_style") or "",
        "negative_constraints": tuple(dict.fromkeys(avoid)),
        "channel_rules": {key: rules[key] for key in ("no_readable_text", "use_split_panels", "use_symbolic_props") if key in rules},
    }


def _string_values(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _neighbor_instruction(label: str, clip: dict[str, Any] | None) -> str | None:
    if not clip:
        return None
    values = [
        _text(clip.get("narration")),
        _text(clip.get("viewer_takeaway")),
        _text(clip.get("visual_purpose")),
        _text(clip.get("visual_moment")),
    ]
    summary = "; ".join(value for value in values if value)
    if not summary:
        return None
    transition = "transition across a scene boundary" if clip.get("scene_changed") else "continue visual logic"
    return f"{label}: {summary} ({transition})"
