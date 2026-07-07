from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.domain import ProductionBrief, ResearchClaim, ResearchDossier, ResearchSource
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.research import evidence_packet_for_role, research_briefing


@dataclass(frozen=True)
class ProductionBriefStage:
    """Turn idea/source settings into a producer-level video strategy."""

    agents: AgentRegistry | None = None
    name: str = "production_brief"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.production_brief is not None:
            return state
        agent_result = self._agent_brief(context, state) if self.agents and self.agents.get("producer") else (None, None)
        brief, diagnostic = agent_result
        brief = brief or _default_brief(context, diagnostics=(diagnostic,) if diagnostic else ())
        updated = state.with_production_brief(brief)
        if state.research is None:
            supplied_research = _research_dossier_from_settings(context.settings.get("research_dossier"))
            if supplied_research is not None:
                updated = updated.with_research(supplied_research)
            elif brief.research_need != "none":
                updated = updated.with_research(_research_required_dossier(brief))
        return updated

    def _agent_brief(self, context: PipelineContext, state: PipelineState) -> tuple[ProductionBrief | None, dict[str, Any] | None]:
        assert self.agents is not None
        result = self.agents.run(
            AgentInput(
                role="producer",
                task="Create a production brief for one Obify episode.",
                context={
                    "title": context.settings.get("title") or context.episode_id,
                    "prompt": _source_text(context),
                    "channel_id": context.settings.get("channel_id"),
                    "audience": context.settings.get("audience"),
                    "tone": context.settings.get("tone"),
                    "visual_identity": _visual_identity(context.settings),
                    "target_duration_sec": context.settings.get("target_duration_sec"),
                    "production_mode": context.settings.get("production_mode"),
                    "research_need": context.settings.get("research_need"),
                    "research": research_briefing(state.research),
                    "research_packet": evidence_packet_for_role(
                        state.research,
                        "producer",
                        focus_text=_source_text(context),
                    ),
                },
                constraints=(
                    "return structured production strategy only",
                    "do not invent research facts",
                    "mark factual topics as needing research",
                    "honor explicit research_need settings: never means none; always means at least standard; auto means decide from the topic",
                    "when research is supplied, preserve its source and claim boundaries",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="producer", required_keys=("title", "premise"))
            _validate_producer_intent(intent)
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="producer",
                source="producer_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic production brief",
            )
        return (
            _brief_from_intent(
                context,
                intent,
                research=state.research,
                trace=agent_trace_metadata(result, role="producer", source="producer_agent"),
            ),
            None,
        )


def _default_brief(context: PipelineContext, diagnostics: tuple[dict[str, Any], ...] = ()) -> ProductionBrief:
    title = str(context.settings.get("title") or context.episode_id).strip()
    premise = _source_text(context) or title
    return ProductionBrief(
        title=title,
        premise=premise,
        audience=_string_or_none(context.settings.get("audience")),
        hook=_first_sentence(premise),
        format=_string_or_none(context.settings.get("format") or context.settings.get("default_format")),
        tone=_string_or_none(context.settings.get("tone")),
        target_duration_sec=_float_or_none(context.settings.get("target_duration_sec")),
        research_need=_research_need(context, premise),
        story_arc=_story_arc_from_text(premise),
        source_constraints=_source_constraints(context),
        visual_identity=_visual_identity(context.settings),
        risks=_risks_for_premise(premise),
        metadata={
            "stage": "production_brief",
            "source": "deterministic",
            **({"agent_diagnostics": diagnostics} if diagnostics else {}),
        },
    )


def _brief_from_intent(
    context: PipelineContext,
    intent: dict[str, Any],
    *,
    research: ResearchDossier | None = None,
    trace: dict[str, Any] | None = None,
) -> ProductionBrief:
    fallback = _default_brief(context)
    research_need = str(intent.get("research_need") or fallback.research_need).strip().lower()
    if research_need not in {"none", "quick", "standard", "deep"}:
        research_need = fallback.research_need
    research_need = _apply_research_need_setting(context, research_need, fallback=fallback.research_need)
    return ProductionBrief(
        title=_string_or_none(intent.get("title")) or fallback.title,
        premise=_string_or_none(intent.get("premise")) or fallback.premise,
        audience=_string_or_none(intent.get("audience")) or fallback.audience,
        hook=_string_or_none(intent.get("hook")) or fallback.hook,
        format=_string_or_none(intent.get("format")) or fallback.format,
        tone=_string_or_none(intent.get("tone")) or fallback.tone,
        target_duration_sec=_float_or_none(intent.get("target_duration_sec")) or fallback.target_duration_sec,
        research_need=research_need,  # type: ignore[arg-type]
        story_arc=_string_tuple(intent.get("story_arc")) or fallback.story_arc,
        source_constraints=_string_tuple(intent.get("source_constraints")) or fallback.source_constraints,
        visual_identity=_visual_identity({"visual_identity": intent.get("visual_identity")}) or fallback.visual_identity,
        risks=_string_tuple(intent.get("risks")) or fallback.risks,
        metadata={
            "stage": "production_brief",
            "source": "producer_agent",
            "research_status": _research_status(research),
            **(trace or {}),
        },
    )


def _research_status(research: ResearchDossier | None) -> str:
    if research is None:
        return "not_supplied"
    return str(research.metadata.get("status") or research.metadata.get("source") or "supplied")


def _validate_producer_intent(intent: dict[str, Any]) -> None:
    missing = [
        key
        for key in ("hook", "research_need", "story_arc", "source_constraints")
        if intent.get(key) in (None, "", [], {}, ())
    ]
    if missing:
        raise AgentContractError(
            "producer agent intent missing production strategy key(s): " + ", ".join(missing) + "."
        )
    research_need = str(intent.get("research_need") or "").strip().lower()
    if research_need not in {"none", "quick", "standard", "deep"}:
        raise AgentContractError("producer agent research_need must be one of: none, quick, standard, deep.")
    story_arc = _string_tuple(intent.get("story_arc"))
    if len(story_arc) < 2:
        raise AgentContractError("producer agent story_arc must include at least two beats.")
    source_constraints = _string_tuple(intent.get("source_constraints"))
    if not source_constraints:
        raise AgentContractError("producer agent source_constraints must include at least one constraint.")
    if "target_duration_sec" in intent and _float_or_none(intent.get("target_duration_sec")) is None:
        raise AgentContractError("producer agent target_duration_sec must be numeric when supplied.")
    if "visual_identity" in intent and intent.get("visual_identity") not in (None, {}, "") and not isinstance(intent.get("visual_identity"), dict):
        raise AgentContractError("producer agent visual_identity must be an object when supplied.")


def _research_required_dossier(brief: ProductionBrief) -> ResearchDossier:
    return ResearchDossier(
        topic=brief.title,
        summary="Research required before final source-grounded script development.",
        uncertainties=(
            "Research has not been collected yet.",
            "Do not treat this dossier as evidence.",
        ),
        metadata={
            "stage": "production_brief",
            "status": "required_not_collected",
            "research_need": brief.research_need,
        },
    )


def _research_dossier_from_settings(value: Any) -> ResearchDossier | None:
    if not isinstance(value, dict):
        return None
    topic = _string_or_none(value.get("topic") or value.get("title"))
    if topic is None:
        return None
    metadata = value.get("metadata") if isinstance(value.get("metadata"), dict) else {}
    return ResearchDossier(
        topic=topic,
        summary=_string_or_none(value.get("summary")),
        sources=tuple(_research_source_from_dict(item) for item in _dict_items(value.get("sources"))),
        claims=tuple(_research_claim_from_dict(item) for item in _dict_items(value.get("claims"))),
        timeline=tuple(_dict_items(value.get("timeline"))),
        quotes=tuple(_dict_items(value.get("quotes"))),
        uncertainties=_string_tuple(value.get("uncertainties")),
        visual_opportunities=_string_tuple(value.get("visual_opportunities")),
        metadata={**metadata, "source": metadata.get("source") or "settings"},
    )


def _research_source_from_dict(value: dict[str, Any]) -> ResearchSource:
    return ResearchSource(
        source_id=_string_or_none(value.get("source_id") or value.get("id")) or "source-001",
        title=_string_or_none(value.get("title")) or "Untitled source",
        url=_string_or_none(value.get("url")),
        publisher=_string_or_none(value.get("publisher")),
        published_at=_string_or_none(value.get("published_at")),
        source_type=_string_or_none(value.get("source_type") or value.get("type")),
        notes=_string_or_none(value.get("notes")),
    )


def _research_claim_from_dict(value: dict[str, Any]) -> ResearchClaim:
    status = str(value.get("status") or "verified").strip().lower()
    if status not in {"verified", "uncertain", "unsupported"}:
        status = "uncertain"
    return ResearchClaim(
        claim_id=_string_or_none(value.get("claim_id") or value.get("id")) or "claim-001",
        text=_string_or_none(value.get("text") or value.get("claim")) or "",
        status=status,  # type: ignore[arg-type]
        source_ids=_string_tuple(value.get("source_ids") or value.get("sources")),
        notes=_string_or_none(value.get("notes")),
    )


def _dict_items(value: Any) -> tuple[dict[str, Any], ...]:
    if isinstance(value, dict):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(item for item in value if isinstance(item, dict))
    return ()


def _source_text(context: PipelineContext) -> str:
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


def _research_need(context: PipelineContext, premise: str) -> str:
    explicit = context.settings.get("research_need")
    configured = _configured_research_need(explicit)
    if configured in {"none", "quick", "standard", "deep"}:
        return configured
    text = " ".join(
        str(value or "")
        for value in (
            premise,
            context.settings.get("title"),
            context.settings.get("content"),
            context.settings.get("mode"),
            context.settings.get("format"),
            context.settings.get("genre"),
            context.settings.get("category"),
            context.settings.get("topic_type"),
            context.settings.get("source_url"),
        )
    ).lower()
    if any(
        keyword in text
        for keyword in (
            "news",
            "breaking",
            "explainer",
            "history",
            "historical",
            "documentary",
            "research",
            "investigation",
            "case study",
            "war",
            "battle",
            "election",
            "biography",
            "true story",
            "fact",
            "claim",
        )
    ):
        return "standard"
    if any(keyword in text for keyword in ("bible", "biblical", "scripture", "source", "article", "report", "study")):
        return "quick"
    return "none"


def _apply_research_need_setting(context: PipelineContext, candidate: str, *, fallback: str) -> str:
    explicit = _configured_research_need(context.settings.get("research_need"))
    if explicit in {"none", "quick", "standard", "deep"}:
        return explicit
    if explicit == "always":
        return candidate if candidate in {"quick", "standard", "deep"} else "standard"
    if candidate in {"none", "quick", "standard", "deep"}:
        return candidate
    return fallback if fallback in {"none", "quick", "standard", "deep"} else "none"


def _configured_research_need(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    if normalized in {"never", "none", "off", "false", "no"}:
        return "none"
    if normalized in {"quick", "standard", "deep"}:
        return normalized
    if normalized in {"always", "required", "yes", "true"}:
        return "always"
    if normalized == "auto":
        return None
    return None


def _source_constraints(context: PipelineContext) -> tuple[str, ...]:
    constraints = _string_tuple(context.settings.get("source_constraints"))
    if constraints:
        return constraints
    return ("Preserve user intent.", "Do not invent unsupported factual claims.")


def _visual_identity(settings: dict[str, Any]) -> dict[str, Any]:
    raw = settings.get("visual_identity")
    if not isinstance(raw, dict):
        return {}
    identity = {str(key): value for key, value in raw.items() if value not in (None, "", [], {})}
    art_direction = identity.get("art_direction")
    if isinstance(art_direction, dict):
        identity["art_direction"] = {
            str(key): value for key, value in art_direction.items() if value not in (None, "", [], {})
        }
    channel_rules = identity.get("channel_rules")
    if isinstance(channel_rules, dict):
        identity["channel_rules"] = {
            str(key): value for key, value in channel_rules.items() if value not in (None, "", [], {})
        }
    return identity


def _story_arc_from_text(text: str) -> tuple[str, ...]:
    sentences = [item.strip(" .") for item in text.replace("\n", " ").split(".") if item.strip()]
    if len(sentences) >= 3:
        return tuple(sentences[:3])
    if sentences:
        return tuple(sentences)
    return ("Introduce the promise.", "Develop the core idea.", "Resolve with a clear takeaway.")


def _risks_for_premise(premise: str) -> tuple[str, ...]:
    risks = []
    if len(premise.split()) < 12:
        risks.append("Input is brief; creative development may need expansion.")
    if any(keyword in premise.lower() for keyword in ("news", "history", "documentary", "source", "claim")):
        risks.append("Factual grounding required before final script.")
    return tuple(risks)


def _first_sentence(text: str) -> str:
    sentence = text.strip().split(".", 1)[0].strip()
    return sentence or text.strip()


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _float_or_none(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return None
    return None
