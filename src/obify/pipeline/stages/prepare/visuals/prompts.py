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
    recent_shot_history: tuple[dict[str, Any], ...] = (),
    storyboard_shot: Any | None = None,
) -> str:
    """Build one focused generation prompt from one timed clip."""
    viewer_takeaway = clip.viewer_takeaway or clip.metadata.get("viewer_takeaway")
    visual_purpose = clip.visual_purpose or clip.metadata.get("visual_purpose") or clip.metadata.get("clip_purpose")
    source_ids = tuple(clip.metadata.get("source_ids") or ())
    claim_ids = tuple(clip.metadata.get("claim_ids") or ())
    evidence = ", ".join((*map(str, source_ids), *map(str, claim_ids)))
    parts = [
        f"Make this clear: {viewer_takeaway}" if viewer_takeaway else None,
        shot_direction_for_clip(visual_purpose, previous_clip),
        clip.visual_brief,
        f"Show this narration: {clip.narration}" if clip.narration else None,
        f"Evidence focus: {evidence}" if evidence else None,
        f"Setting: {scene.title}" if scene is not None else None,
        f"Tone: {tone}" if tone else None,
        f"Visible characters: {', '.join(character_names)}" if character_names else None,
        _neighbor_instruction("Continue from", previous_clip),
        _neighbor_instruction("Lead into", next_clip),
        _recent_history_instruction(recent_shot_history, visual_purpose),
        _storyboard_instruction(storyboard_shot),
        (
            "Create a new shot for this clip; use character references for identity and surrounding "
            "clip context for continuity, not as a composition to copy. Change the "
            "action, framing, camera distance, or focal emphasis unless this is an intentional hold."
        ),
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


def build_style_lock(language: dict[str, Any]) -> str:
    """Build the short, fixed style contract sent to the image provider."""
    configured = _text(language.get("provider_style_contract"))
    if configured:
        return configured
    values = [
        _text(language.get("style_anchor")),
        _first_sentence(language.get("medium")),
        _first_sentence(language.get("linework")),
        _first_sentence(language.get("provider_palette")) or _text(language.get("palette")),
        _first_sentence(language.get("provider_lighting")) or _text(language.get("lighting")),
        "never photorealistic or live action",
    ]
    return "; ".join(value for value in values if value)


def _language_instruction(language: dict[str, Any], *, include_human: bool = False) -> str | None:
    human_style = _text(language.get("human_style"))
    values = [
        _text(language.get("style_anchor")),
        f"human rendering: {human_style}" if include_human and human_style else None,
        (
            "if people are shown: anatomically coherent human form, natural proportions, "
            "believable posture, limbs, joints, and facial features"
        ),
        _text(language.get("palette")),
        _text(language.get("lighting")),
    ]
    negatives = language.get("negative_constraints")
    if isinstance(negatives, (list, tuple)) and negatives:
        selected = [str(item) for item in negatives]
        if not include_human:
            selected = [item for item in selected if item != "cloned faces"]
        values.append(f"avoid: {', '.join(selected)}")
    return ", ".join(value for value in values if value) or None


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _first_sentence(value: object) -> str | None:
    text = _text(value)
    if not text:
        return None
    return text.split(".", maxsplit=1)[0].strip() or None


def compile_visual_language(settings: dict[str, Any]) -> dict[str, Any]:
    """Compile the configured visual identity into prompt-ready values."""
    identity = settings.get("visual_identity") if isinstance(settings.get("visual_identity"), dict) else {}
    direction = identity.get("art_direction") if isinstance(identity.get("art_direction"), dict) else {}
    rules = identity.get("channel_rules") if isinstance(identity.get("channel_rules"), dict) else {}

    def value(key: str) -> str | None:
        return _text(direction.get(key) if key in direction else identity.get(key))

    preset = _text(identity.get("preset"))
    variant = _text(identity.get("variant"))
    anchor = _style_anchor(preset, variant, value("medium"))
    avoid = list(_string_values(direction.get("avoid"))) + list(_string_values(rules.get("avoid")))
    if rules.get("no_readable_text") is True:
        avoid.append("readable text, labels, captions, logos, and watermarks")
    return {
        "preset": preset,
        "variant": variant,
        "style_anchor": anchor,
        "provider_style_contract": _text(identity.get("provider_style_contract")),
        "medium": value("medium") or "",
        "human_style": "believable illustrated people with period-appropriate appearance"
        if value("character_style")
        else "",
        "linework": value("linework") or "",
        "palette": "cinematic palette fitted to the documented period and setting"
        if value("palette")
        else "",
        "lighting": "cinematic lighting with clear subject separation" if value("lighting") else "",
        # Keep the full channel language at the provider boundary.  The compact
        # values above are for planning prompts, where they should not overwhelm
        # the clip's editorial direction.
        "provider_palette": value("palette") or "",
        "provider_lighting": value("lighting") or "",
        "composition": "one dominant subject with generous negative space"
        if value("composition")
        else "",
        "negative_constraints": _essential_negative_constraints(avoid),
        "channel_rules": {key: rules[key] for key in ("no_readable_text", "use_split_panels", "use_symbolic_props") if key in rules},
    }


def _string_values(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _style_anchor(preset: str | None, variant: str | None, medium: str | None) -> str | None:
    values = []
    if preset and preset != "custom_later":
        values.append(preset.replace("_", " "))
    if variant:
        values.append(variant.replace("_", " "))
    if medium:
        values.append("illustrated historical reconstruction")
    return ", ".join(values) or None


def _essential_negative_constraints(values: list[str]) -> tuple[str, ...]:
    """Keep only generation-safe constraints that materially change the image."""
    source = " ".join(value.lower() for value in values)
    constraints = []
    if any(marker in source for marker in ("readable text", "logo", "watermark")):
        constraints.append("readable text, logos, or watermarks")
    if any(marker in source for marker in ("photoreal", "uncanny")):
        constraints.append("photorealism or uncanny realism")
    if "invented evidence" in source:
        constraints.append("invented evidence artifacts")
    if any(marker in source for marker in ("modern", "anachron")):
        constraints.append("anachronistic objects or clothing")
    if "busy background" in source:
        constraints.append("visually busy backgrounds")
    if "cloned" in source:
        constraints.append("cloned faces")
    constraints.append(
        "distorted or malformed human anatomy, implausible proportions, duplicated or "
        "misaligned body parts"
    )
    return tuple(constraints)


def shot_direction_for_clip(
    visual_purpose: object, previous_clip: dict[str, Any] | None
) -> str | None:
    """Make each editorial beat advance the visual rather than repeat it."""
    purpose = _text(visual_purpose)
    directions = {
        "hook": "Use one bold, immediately readable opening image.",
        "question": "Make the uncertainty or question visible.",
        "evidence": "Make the strongest truthful evidence the dominant subject.",
        "turn": (
            "Make the shift in meaning visible through action or consequence, not another "
            "static evidence macro."
        ),
        "consequence": "Show the human or material consequence, not just its cause.",
        "absence": "Make what is missing or withheld visually legible.",
        "hold": "Use a simple, emotionally readable hold image.",
        "develop": "Advance the idea with a new action, detail, or relationship.",
        "payoff": "Deliver the promised answer or consequence clearly.",
    }
    direction = directions.get(purpose.lower()) if purpose else None
    if previous_clip and not previous_clip.get("scene_changed"):
        variation = (
            "Use the previous clip only for identity and continuity. Change the focal relationship, "
            "action, framing, camera distance, or focal emphasis to create a different shot."
        )
        return f"{direction} {variation}" if direction else variation
    return direction


def _neighbor_instruction(label: str, clip: dict[str, Any] | None) -> str | None:
    if not clip:
        return None
    values = [
        _text(clip.get("visual_purpose")),
        _text(clip.get("visual_moment")),
    ]
    summary = "; ".join(value for value in values if value)
    if not summary:
        return None
    transition = "transition across a scene boundary" if clip.get("scene_changed") else "continue visual logic"
    return f"{label}: {summary} ({transition})"


def _recent_history_instruction(
    history: tuple[dict[str, Any], ...], visual_purpose: object
) -> str | None:
    if not history:
        return None
    if _text(visual_purpose) == "hold":
        return "Recent-shot continuity may be preserved because this clip is an intentional hold."
    summaries = []
    for shot in history:
        values = [
            _text(shot.get("dominant_subject")),
            _text(shot.get("primary_action")),
            _text(shot.get("framing")),
        ]
        summary = " / ".join(value for value in values if value)
        if summary:
            summaries.append(summary)
    if not summaries:
        return None
    return (
        "Recent shots already used: "
        + " | ".join(summaries)
        + ". Do not repeat their dominant subject and composition; choose a different visual "
        "strategy that still explains the current narration."
    )


def _storyboard_instruction(shot: Any | None) -> str | None:
    """Keep prompt direction bound to the planned visual sequence."""
    if shot is None:
        return None
    values = [
        _text(getattr(shot, "story_function", None)),
        _text(getattr(shot, "subject", None)),
        _text(getattr(shot, "action", None)),
        _text(getattr(shot, "shot_size", None)),
        _text(getattr(shot, "camera_angle", None)),
        _text(getattr(shot, "composition", None)),
        _text(getattr(shot, "evidence_class", None)),
    ]
    details = "; ".join(value for value in values if value)
    changes = getattr(shot, "required_change", ())
    change_text = ", ".join(str(value) for value in changes if str(value).strip())
    if not details:
        return None
    suffix = f" Required change from prior shot: {change_text}." if change_text else ""
    return f"Binding storyboard direction: {details}.{suffix} Execute this shot, do not replace it with a generic illustration."
