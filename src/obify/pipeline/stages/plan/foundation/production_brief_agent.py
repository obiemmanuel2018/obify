from __future__ import annotations

from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.domain import ProductionBrief, ResearchDossier
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.stages.plan.foundation.production_brief_defaults import (
    default_brief,
    float_or_none,
    source_text,
    string_or_none,
    string_tuple,
    visual_identity,
)
from obify.pipeline.stages.plan.foundation.production_brief_metadata import (
    creative_brief_metadata,
    research_status,
)
from obify.pipeline.stages.plan.foundation.production_brief_research import (
    apply_research_need_setting,
)
from obify.pipeline.stages.plan.strategy.handoff import (
    episode_strategy_from_state,
    episode_strategy_payload,
)
from obify.research import evidence_packet_for_role, research_briefing


def agent_brief(
    context: PipelineContext,
    state: PipelineState,
    agents: AgentRegistry,
    *,
    stage_name: str,
) -> tuple[ProductionBrief | None, dict[str, Any] | None]:
    result = agents.run(
        AgentInput(
            role="producer",
            creative_brief=creative_brief_for_role(context, state, "producer"),
            task="Create a production brief for one Obify episode.",
            context={
                "title": context.settings.get("title") or context.episode_id,
                "prompt": source_text(context),
                "channel_id": context.settings.get("channel_id"),
                "audience": context.settings.get("audience"),
                "tone": context.settings.get("tone"),
                "visual_identity": visual_identity(context.settings),
                "target_duration_sec": context.settings.get("target_duration_sec"),
                "production_mode": context.settings.get("production_mode"),
                "episode_strategy": episode_strategy_payload(episode_strategy_from_state(state)),
                "research_need": context.settings.get("research_need"),
                "research": research_briefing(state.research),
                "research_packet": evidence_packet_for_role(
                    state.research, "producer", focus_text=source_text(context)
                ),
            },
            constraints=(
                "return structured production strategy only",
                "do not invent research facts",
                "mark factual topics as needing research",
                "honor explicit research_need settings: never means none; always means at least standard; auto means decide from the topic",
                "when research is supplied, preserve its source and claim boundaries",
                "when episode_strategy is supplied, treat its target viewer, promise, opening, payoff, evidence, and packaging direction as authoritative",
            ),
        )
    )
    try:
        intent = validated_intent(result, role="producer", required_keys=("title", "premise"))
        validate_producer_intent(intent)
    except AgentContractError as exc:
        return None, agent_failure_diagnostic(
            result,
            role="producer",
            source="producer_agent",
            error=exc,
            stage=stage_name,
            fallback="deterministic production brief",
        )
    return (
        brief_from_intent(
            context,
            intent,
            research=state.research,
            trace=agent_trace_metadata(result, role="producer", source="producer_agent"),
        ),
        None,
    )


def brief_from_intent(
    context: PipelineContext,
    intent: dict[str, Any],
    *,
    research: ResearchDossier | None = None,
    trace: dict[str, Any] | None = None,
) -> ProductionBrief:
    fallback = default_brief(context)
    research_value = str(intent.get("research_need") or fallback.research_need).strip().lower()
    if research_value not in {"none", "quick", "standard", "deep"}:
        research_value = fallback.research_need
    research_value = apply_research_need_setting(
        context, research_value, fallback=fallback.research_need
    )
    return ProductionBrief(
        title=string_or_none(intent.get("title")) or fallback.title,
        premise=string_or_none(intent.get("premise")) or fallback.premise,
        audience=string_or_none(intent.get("audience")) or fallback.audience,
        hook=string_or_none(intent.get("hook")) or fallback.hook,
        format=string_or_none(intent.get("format")) or fallback.format,
        tone=string_or_none(intent.get("tone")) or fallback.tone,
        target_duration_sec=float_or_none(intent.get("target_duration_sec"))
        or fallback.target_duration_sec,
        research_need=research_value,  # type: ignore[arg-type]
        story_arc=string_tuple(intent.get("story_arc")) or fallback.story_arc,
        source_constraints=string_tuple(intent.get("source_constraints"))
        or fallback.source_constraints,
        visual_identity=visual_identity({"visual_identity": intent.get("visual_identity")})
        or fallback.visual_identity,
        risks=string_tuple(intent.get("risks")) or fallback.risks,
        metadata={
            "stage": "production_brief",
            "source": "producer_agent",
            "research_status": research_status(research),
            "creative_brief": creative_brief_metadata(
                intent, fallback_title=fallback.title, fallback_premise=fallback.premise
            ),
            **(trace or {}),
        },
    )


def validate_producer_intent(intent: dict[str, Any]) -> None:
    missing = [
        key
        for key in ("hook", "research_need", "story_arc", "source_constraints")
        if intent.get(key) in (None, "", [], {}, ())
    ]
    if missing:
        raise AgentContractError(
            "producer agent intent missing production strategy key(s): " + ", ".join(missing) + "."
        )
    research_value = str(intent.get("research_need") or "").strip().lower()
    if research_value not in {"none", "quick", "standard", "deep"}:
        raise AgentContractError(
            "producer agent research_need must be one of: none, quick, standard, deep."
        )
    story_arc = string_tuple(intent.get("story_arc"))
    if len(story_arc) < 2:
        raise AgentContractError("producer agent story_arc must include at least two beats.")
    source_constraints = string_tuple(intent.get("source_constraints"))
    if not source_constraints:
        raise AgentContractError(
            "producer agent source_constraints must include at least one constraint."
        )
    if "target_duration_sec" in intent and float_or_none(intent.get("target_duration_sec")) is None:
        raise AgentContractError("producer agent target_duration_sec must be numeric when supplied.")
    if (
        "visual_identity" in intent
        and intent.get("visual_identity") not in (None, {}, "")
        and not isinstance(intent.get("visual_identity"), dict)
    ):
        raise AgentContractError("producer agent visual_identity must be an object when supplied.")
