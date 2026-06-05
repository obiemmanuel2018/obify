from __future__ import annotations

from dataclasses import replace
from typing import Any

from obify.core.settings import PlanningSettings
from obify.editorial.profiles import default_presentation_for_content_mode
from obify.planning.development.agents.base import RoleAgentError, RoleSpec
from obify.planning.development.agents.presentation_director.constraints import (
    contextual_constraints
)
from obify.planning.development.pipeline.context import (
    DevelopmentChainContext,
    StageResult,
    artifact_data,
)
from obify.presentation.loader import load_builtin_catalog
from obify.presentation.models import (
    EpisodeTreatment,
    MAX_EVENT_ANCHOR_WORDS,
    PresentationError,
    PresentationEventIntent,
    PresentationEventTrigger,
    PresentationIntent,
    ScenePresentationEventIntent,
    ScenePresentationIntent,
    sanitize_voiceover_anchor,
)
from obify.presentation.validation import validate_intent_against_catalog
from obify.presentation.validation import validate_pattern_props

_MALFORMED_PROPS_MARKER = "__obify_malformed_props__"


SPEC = RoleSpec(
    role="presentation_director",
    title="Presentation Director",
    instructions=(
        "Choose semantic presentation intent for each locked Scene Writer scene. Use only "
        "registered template families, style packs, scene patterns, intensities, and props "
        "from production_constraints.presentation. Match each scene_id exactly once. "
        "For each scene, choose one base pattern for the whole-scene visual bed and keep "
        "base props sparse: stable labels or structural context only. Put text, quotes, "
        "statistics, dates, list items, locations, and emphasis that should appear at a "
        "specific spoken moment into scene.events instead. "
        "Each event must use a registered component and an anchor copied exactly from that "
        "scene's voiceover: 2-6 words preferred, 8 words maximum, preserving punctuation "
        "and quotation marks when they are part of the spoken phrase. The event count is "
        "editorial: use none, one, or several as the voiceover warrants, especially for "
        "evidence, chronology, news, lists, or explainers. For events, choose semantic "
        "overlay direction: variant, placement, and weight. Use "
        "lower_left/lower_right/center_low for quotes, right_rail for evidence, "
        "top_right for data, lower_left for identity/source labels, and "
        "bottom_strip for section bridges. Use strong/climax sparingly. Do not invent "
        "content; copy factual text only from locked artifacts. For news treatments, "
        "prefer headline_card for editorial resets, source_lower_third for source labels, "
        "fact_card for one verified value, comparison_card for two verified values, and "
        "simple_chart only for verified numeric series. Format simple_chart items as "
        "'Label: numeric value'. "
        "Do not return JSX, CSS, asset paths, renderer instructions, animation code, frame "
        "numbers, transitions, or visual-generation prompts."
    ),
    expected_data={
        "version": 1,
        "treatment": {
            "template_family": "registered template family id",
            "style_pack": "registered style pack id",
            "mood": "short semantic mood or null",
            "visual_rhythm": "short semantic rhythm or null",
            "motif": "short recurring visual idea or null",
        },
        "scenes": [
            {
                "scene_id": "exact Scene Writer scene id",
                "pattern": "registered media-first scene pattern id for the whole-scene visual bed",
                "intensity": "restrained|low|medium|high",
                "purpose": "short semantic reason for this presentation choice or null",
                "props": "sparse stable context only; do not place phrase-timed spoken text here",
                "events": [
                    {
                        "id": "stable event id unique within the episode",
                        "anchor": "exact 2-6 word phrase copied from this scene's voiceover",
                        "component": "registered scene pattern id to show briefly",
                        "variant": (
                            "whisper|revelation|scripture|interrogation|mourning|"
                            "evidence|record|identity|detail|chapter or null"
                        ),
                        "placement": (
                            "lower_left|lower_right|center_low|right_rail|top_right|"
                            "bottom_strip or null"
                        ),
                        "weight": "subtle|normal|strong|climax or null",
                        "props": "registered semantic props for the component, or {}",
                    }
                ],
            }
        ],
    },
    contextual_constraints_factory=contextual_constraints,
)

def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    presentation = _default_presentation(context, settings)
    scenes = artifact_data(context, "scene_writer").get("scenes", [])
    scene_ids = [
        item.get("id")
        for item in scenes
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]
    artifact = StageResult(
        stage="presentation_director",
        summary=f"Applied the default {presentation['template_family']} presentation treatment.",
        data={
            "version": 1,
            "treatment": {
                "template_family": presentation["template_family"],
                "style_pack": presentation["style_pack"],
                "mood": _default_mood(presentation["template_family"]),
                "visual_rhythm": "measured build",
            },
            "scenes": [
                {
                    "scene_id": scene_id,
                    "pattern": "full_frame_visual",
                    "intensity": "medium",
                    "purpose": "Use the default immersive documentary treatment.",
                }
                for scene_id in scene_ids
            ],
        },
    )
    return normalize_artifact(artifact, context)


def normalize_artifact(
    artifact: StageResult,
    context: DevelopmentChainContext,
) -> StageResult:
    """Validate and canonicalize semantic intent before downstream stages see it."""

    if artifact.stage != "presentation_director":
        raise RoleAgentError("presentation director artifact has an invalid stage")
    expected_scene_ids = _scene_writer_ids(context)
    try:
        intent = _intent_from_data(artifact.data)
        intent = _repair_treatment(intent, context)
        intent = _repair_optional_presentation_fields(intent)
        _validate_catalog_references(intent)
        _validate_scene_assignments(intent, expected_scene_ids)
    except (PresentationError, ValueError) as exc:
        raise RoleAgentError(f"invalid presentation_director artifact: {exc}") from exc
    return StageResult(
        stage=artifact.stage,
        summary=artifact.summary,
        data=intent.to_dict(),
    )


def _intent_from_data(data: Any) -> PresentationIntent:
    _require_mapping(data, "data")
    _require_only_keys(
        data,
        {
            "version",
            "treatment",
            "episode_treatment",
            "scenes",
            "events",
            "metadata",
            "cache_version",
        },
        "data",
    )
    if "treatment" in data and "episode_treatment" in data:
        raise PresentationError("data must not contain both treatment and episode_treatment")
    treatment_data = data.get("treatment", data.get("episode_treatment"))
    _require_mapping(treatment_data, "data.treatment")
    _require_only_keys(
        treatment_data,
        {"template_family", "style_pack", "mood", "visual_rhythm", "motif", "metadata"},
        "data.treatment",
    )
    treatment_metadata = treatment_data.get("metadata", {})
    treatment_metadata = _optional_mapping(treatment_metadata)
    scene_data = data.get("scenes")
    if not isinstance(scene_data, list):
        raise PresentationError("data.scenes must be a list")
    event_data = data.get("events", [])
    if not isinstance(event_data, list):
        event_data = []
    metadata = data.get("metadata", {})
    metadata = _optional_mapping(metadata)
    return PresentationIntent(
        version=data.get("version", 1),
        treatment=EpisodeTreatment(
            template_family=_required_text(treatment_data, "template_family"),
            style_pack=_required_text(treatment_data, "style_pack"),
            mood=_optional_text(treatment_data, "mood"),
            visual_rhythm=_optional_text(treatment_data, "visual_rhythm"),
            motif=_optional_text(treatment_data, "motif"),
            metadata=treatment_metadata,
        ),
        scenes=tuple(_scene_from_data(item, index) for index, item in enumerate(scene_data)),
        events=tuple(
            event
            for index, item in enumerate(event_data)
            if (event := _event_from_data(item, index)) is not None
        ),
        metadata=metadata,
    )


def _scene_from_data(data: Any, index: int) -> ScenePresentationIntent:
    label = f"data.scenes[{index}]"
    _require_mapping(data, label)
    _require_only_keys(
        data,
        {"scene_id", "pattern", "intensity", "purpose", "reason", "props", "events"},
        label,
    )
    props = _props_mapping(data.get("props", {}))
    event_data = data.get("events", [])
    if not isinstance(event_data, list):
        event_data = []
    return ScenePresentationIntent(
        scene_id=_required_text(data, "scene_id"),
        pattern=_required_text(data, "pattern"),
        intensity=data.get("intensity", "medium"),
        purpose=_optional_text(data, "purpose", fallback_key="reason"),
        props=props,
        events=tuple(
            event
            for index, item in enumerate(event_data)
            if (event := _scene_event_from_data(item, index, label=label)) is not None
        ),
    )


def _scene_event_from_data(
    data: Any,
    index: int,
    *,
    label: str,
) -> ScenePresentationEventIntent | None:
    event_label = f"{label}.events[{index}]"
    if not isinstance(data, dict):
        return None
    _require_only_keys(
        data,
        {
            "id",
            "anchor",
            "component",
            "variant",
            "placement",
            "weight",
            "props",
            "metadata",
        },
        event_label,
    )
    props = _props_mapping(data.get("props", {}))
    metadata = data.get("metadata", {})
    metadata = _optional_mapping(metadata)
    anchor = _sanitized_anchor(data, "anchor")
    if not anchor:
        return None
    return ScenePresentationEventIntent(
        id=_required_text(data, "id"),
        component=_required_text(data, "component"),
        anchor=anchor,
        variant=_optional_text(data, "variant"),
        placement=_optional_text(data, "placement"),
        weight=_optional_text(data, "weight"),
        props=props,
        metadata=metadata,
    )


def _event_from_data(data: Any, index: int) -> PresentationEventIntent | None:
    label = f"data.events[{index}]"
    if not isinstance(data, dict):
        return None
    _require_only_keys(
        data,
        {
            "id",
            "scene_id",
            "component",
            "trigger",
            "anchor",
            "variant",
            "placement",
            "weight",
            "duration_sec",
            "props",
            "metadata",
        },
        label,
    )
    trigger = data.get("trigger")
    anchor = data.get("anchor")
    if trigger is None and isinstance(anchor, str):
        phrase = sanitize_voiceover_anchor(anchor)
        if not phrase:
            return None
        trigger = {"kind": "phrase", "phrase": phrase}
    _require_mapping(trigger, f"{label}.trigger")
    _require_only_keys(
        trigger,
        {
            "kind",
            "phrase",
            "start_sec",
            "sentence_index",
            "word_start",
            "word_end",
            "clip_id",
            "clip_index",
        },
        f"{label}.trigger",
    )
    props = _props_mapping(data.get("props", {}))
    metadata = data.get("metadata", {})
    metadata = _optional_mapping(metadata)
    phrase = _optional_sanitized_anchor(trigger, "phrase")
    if trigger.get("kind") == "phrase" and not phrase:
        return None
    return PresentationEventIntent(
        id=_required_text(data, "id"),
        scene_id=_required_text(data, "scene_id"),
        component=_required_text(data, "component"),
        trigger=PresentationEventTrigger(
            kind=_required_text(trigger, "kind"),
            phrase=phrase,
            start_sec=_optional_number(trigger, "start_sec"),
            sentence_index=_optional_int(trigger, "sentence_index"),
            word_start=_optional_int(trigger, "word_start"),
            word_end=_optional_int(trigger, "word_end"),
            clip_id=_optional_text(trigger, "clip_id"),
            clip_index=_optional_int(trigger, "clip_index"),
        ),
        variant=_optional_text(data, "variant"),
        placement=_optional_text(data, "placement"),
        weight=_optional_text(data, "weight"),
        duration_sec=_optional_number(data, "duration_sec"),
        props=props,
        metadata=metadata,
    )


def _sanitized_anchor(data: dict[str, Any], key: str) -> str:
    return _bounded_anchor(_required_text(data, key))


def _optional_sanitized_anchor(data: dict[str, Any], key: str) -> str | None:
    value = _optional_text(data, key)
    return _bounded_anchor(value) if value is not None else None


def _bounded_anchor(value: str) -> str:
    anchor = sanitize_voiceover_anchor(value)
    words = [word for word in anchor.split() if word]
    if len(words) > MAX_EVENT_ANCHOR_WORDS:
        return ""
    return anchor


def _validate_catalog_references(intent: PresentationIntent) -> None:
    catalog = load_builtin_catalog(intent.treatment.template_family)
    validate_intent_against_catalog(intent, catalog)


def _repair_treatment(
    intent: PresentationIntent,
    context: DevelopmentChainContext,
) -> PresentationIntent:
    template_family = intent.treatment.template_family
    try:
        catalog = load_builtin_catalog(template_family)
    except Exception:
        template_family = _fallback_template_family(context)
        catalog = load_builtin_catalog(template_family)
    if catalog.template_family(template_family) is None:
        template_family = _fallback_template_family(context)
        catalog = load_builtin_catalog(template_family)
    style_pack = intent.treatment.style_pack
    style = catalog.style_pack(style_pack)
    if style is None or (
        style.template_families and template_family not in style.template_families
    ):
        style_pack = _fallback_style_pack(catalog, template_family)
    return replace(
        intent,
        treatment=replace(
            intent.treatment,
            template_family=template_family,
            style_pack=style_pack,
        ),
    )


def _fallback_template_family(context: DevelopmentChainContext) -> str:
    return _default_presentation(context)["template_family"]


def _default_presentation(
    context: DevelopmentChainContext,
    settings: PlanningSettings | None = None,
) -> dict[str, str]:
    channel_presentation = context.request.channel_presentation
    template_family = _optional_text_value(channel_presentation, "template_family")
    style_pack = _optional_text_value(channel_presentation, "style_pack")
    if template_family:
        return {
            "template_family": template_family,
            "style_pack": style_pack or _fallback_style_pack(
                load_builtin_catalog(template_family),
                template_family,
            ),
        }
    if context.request.content_mode != "documentary":
        return default_presentation_for_content_mode(context.request.content_mode)
    if settings is not None:
        return {
            "template_family": settings.presentation.template_family,
            "style_pack": settings.presentation.style_pack,
        }
    return default_presentation_for_content_mode(context.request.content_mode)


def _optional_text_value(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _fallback_style_pack(catalog, template_family: str) -> str:
    preferred = {
        "documentary": "documentary_editorial",
        "news": "news_editorial",
    }.get(template_family)
    if preferred is not None:
        style = catalog.style_pack(preferred)
        if style is not None and (
            not style.template_families or template_family in style.template_families
        ):
            return preferred
    for style in catalog.style_packs:
        if not style.template_families or template_family in style.template_families:
            return style.id
    return template_family


def _repair_optional_presentation_fields(intent: PresentationIntent) -> PresentationIntent:
    catalog = load_builtin_catalog(intent.treatment.template_family)
    family = catalog.template_family(intent.treatment.template_family)
    if family is None:
        return intent
    fallback_pattern = _fallback_scene_pattern(catalog, tuple(family.patterns))
    scenes = tuple(
        _repair_scene_presentation(scene, catalog, tuple(family.patterns), fallback_pattern)
        for scene in intent.scenes
    )
    events = tuple(
        event
        for event in (
            _repair_top_level_event(event, catalog, tuple(family.patterns))
            for event in intent.events
        )
        if event is not None
    )
    return replace(intent, scenes=scenes, events=events)


def _repair_scene_presentation(
    scene: ScenePresentationIntent,
    catalog,
    family_patterns: tuple[str, ...],
    fallback_pattern: str | None,
) -> ScenePresentationIntent:
    pattern = catalog.pattern(scene.pattern) if scene.pattern in family_patterns else None
    if pattern is not None and _props_were_malformed(scene.props):
        if fallback_pattern is not None:
            scene = replace(scene, pattern=fallback_pattern, props={})
    events = tuple(
        event
        for event in (
            _repair_scene_event(event, catalog, family_patterns)
            for event in scene.events
        )
        if event is not None
    )
    return replace(scene, events=events)


def _repair_scene_event(
    event: ScenePresentationEventIntent,
    catalog,
    family_patterns: tuple[str, ...],
) -> ScenePresentationEventIntent | None:
    pattern = catalog.pattern(event.component) if event.component in family_patterns else None
    if pattern is None:
        return None
    if _props_were_malformed(event.props):
        return None
    return event


def _repair_top_level_event(
    event: PresentationEventIntent,
    catalog,
    family_patterns: tuple[str, ...],
) -> PresentationEventIntent | None:
    pattern = catalog.pattern(event.component) if event.component in family_patterns else None
    if pattern is None:
        return None
    if _props_were_malformed(event.props):
        return None
    return event


def _fallback_scene_pattern(catalog, family_patterns: tuple[str, ...]) -> str | None:
    for pattern_id in ("full_frame_visual", "archive_focus", "ambient_particles"):
        pattern = catalog.pattern(pattern_id) if pattern_id in family_patterns else None
        if pattern is not None and not _required_props(pattern):
            return pattern_id
    for pattern_id in family_patterns:
        pattern = catalog.pattern(pattern_id)
        if pattern is not None and not _required_props(pattern):
            return pattern_id
    return None


def _props_are_valid(scope: str, props: dict[str, Any], pattern) -> bool:
    try:
        validate_pattern_props(scope, props, pattern)
    except PresentationError:
        return False
    return True


def _props_were_malformed(props: dict[str, Any]) -> bool:
    return props.get(_MALFORMED_PROPS_MARKER) is True


def _required_props(pattern) -> list[str]:
    return [
        name
        for name, prop in pattern.props.fields.items()
        if prop.required
    ]


def _default_mood(template_family: str) -> str:
    if template_family == "news":
        return "clear reported context"
    return "restrained editorial"


def _validate_scene_assignments(
    intent: PresentationIntent,
    expected_scene_ids: tuple[str, ...],
) -> None:
    actual = {scene.scene_id for scene in intent.scenes}
    expected = set(expected_scene_ids)
    missing = sorted(expected - actual)
    unknown = sorted(actual - expected)
    if missing:
        raise PresentationError(f"missing scene assignments: {', '.join(missing)}")
    if unknown:
        raise PresentationError(f"unknown scene assignments: {', '.join(unknown)}")


def _scene_writer_ids(context: DevelopmentChainContext) -> tuple[str, ...]:
    scenes = artifact_data(context, "scene_writer").get("scenes")
    if not isinstance(scenes, list):
        raise RoleAgentError("scene_writer artifact scenes must be a list")
    scene_ids: list[str] = []
    for index, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            raise RoleAgentError(f"scene_writer scene {index} must be an object")
        scene_ids.append(_required_text(scene, "id"))
    if len(scene_ids) != len(set(scene_ids)):
        raise RoleAgentError("scene_writer artifact contains duplicate scene ids")
    return tuple(scene_ids)


def _require_mapping(value: Any, label: str) -> None:
    if not isinstance(value, dict):
        raise PresentationError(f"{label} must be an object")


def _optional_mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _props_mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {_MALFORMED_PROPS_MARKER: True}


def _require_only_keys(data: dict[str, Any], allowed: set[str], label: str) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise PresentationError(f"{label} contains unsupported fields: {', '.join(unknown)}")


def _required_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PresentationError(f"{key} must be a non-empty string")
    return value.strip()


def _optional_text(
    data: dict[str, Any],
    key: str,
    *,
    fallback_key: str | None = None,
) -> str | None:
    value = data.get(key)
    if value is None and fallback_key is not None:
        value = data.get(fallback_key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise PresentationError(f"{key} must be a non-empty string or null")
    return value.strip()


def _optional_number(data: dict[str, Any], key: str) -> float | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise PresentationError(f"{key} must be a number or null")
    return float(value)


def _optional_int(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise PresentationError(f"{key} must be an integer or null")
    return value
