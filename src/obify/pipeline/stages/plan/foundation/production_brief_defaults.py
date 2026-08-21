from __future__ import annotations

from typing import Any

from obify.domain import ProductionBrief
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.plan.foundation.production_brief_metadata import (
    creative_brief_metadata,
    visual_click_object_from_text,
)
from obify.pipeline.stages.plan.foundation.production_brief_research import research_need


def default_brief(
    context: PipelineContext, diagnostics: tuple[dict[str, Any], ...] = ()
) -> ProductionBrief:
    title = str(context.settings.get("title") or context.episode_id).strip()
    premise = source_text(context) or title
    return ProductionBrief(
        title=title,
        premise=premise,
        audience=string_or_none(context.settings.get("audience")),
        hook=first_sentence(premise),
        format=None,
        tone=string_or_none(context.settings.get("tone")),
        target_duration_sec=float_or_none(context.settings.get("target_duration_sec")),
        research_need=research_need(context, premise),
        story_arc=story_arc_from_text(premise),
        source_constraints=source_constraints(context),
        visual_identity=visual_identity(context.settings),
        risks=risks_for_premise(premise),
        metadata={
            "stage": "production_brief",
            "source": "deterministic",
            "creative_brief": creative_brief_metadata(
                {
                    "viewer_promise": first_sentence(premise),
                    "click_trigger": first_sentence(premise),
                    "title_angle": title,
                    "thumbnail_angle": first_sentence(premise),
                    "visual_click_object": visual_click_object_from_text(premise),
                    "retention_promise": first_sentence(premise),
                },
                fallback_title=title,
                fallback_premise=premise,
            ),
            **({"agent_diagnostics": diagnostics} if diagnostics else {}),
        },
    )


def source_text(context: PipelineContext) -> str:
    value = (
        context.settings.get("source_prompt")
        or context.settings.get("prompt")
        or context.settings.get("story_text")
        or context.settings.get("editorial_text")
        or context.settings.get("script_text")
        or context.settings.get("title")
        or context.episode_id
    )
    return str(value).strip()


def source_constraints(context: PipelineContext) -> tuple[str, ...]:
    constraints = string_tuple(context.settings.get("source_constraints"))
    if constraints:
        return constraints
    return ("Preserve user intent.", "Do not invent unsupported factual claims.")


def visual_identity(settings: dict[str, Any]) -> dict[str, Any]:
    raw = settings.get("visual_identity")
    if not isinstance(raw, dict):
        return {}
    identity = {str(key): value for key, value in raw.items() if value not in (None, "", [], {})}
    for key in ("art_direction", "channel_rules"):
        nested = identity.get(key)
        if isinstance(nested, dict):
            identity[key] = {
                str(name): value
                for name, value in nested.items()
                if value not in (None, "", [], {})
            }
    return identity


def story_arc_from_text(text: str) -> tuple[str, ...]:
    sentences = [item.strip(" .") for item in text.replace("\n", " ").split(".") if item.strip()]
    if len(sentences) >= 3:
        return tuple(sentences[:3])
    if sentences:
        return tuple(sentences)
    return ("Introduce the promise.", "Develop the core idea.", "Resolve with a clear takeaway.")


def risks_for_premise(premise: str) -> tuple[str, ...]:
    risks = []
    if len(premise.split()) < 12:
        risks.append("Input is brief; creative development may need expansion.")
    if any(
        keyword in premise.lower()
        for keyword in ("news", "history", "documentary", "source", "claim")
    ):
        risks.append("Factual grounding required before final script.")
    return tuple(risks)


def first_sentence(text: str) -> str:
    sentence = text.strip().split(".", 1)[0].strip()
    return sentence or text.strip()


def string_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def float_or_none(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return None
    return None
