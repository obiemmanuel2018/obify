from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.domain import (
    EditorialBeat,
    EditorialPlan,
    EpisodePlan,
    RetentionPlan,
    minimum_editorial_beats,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.contracts.state import PipelineState
from obify.research.briefing import normalize_source_notes, research_briefing
from obify.research.evidence import evidence_packet_for_role


@dataclass(frozen=True)
class EditorialStage:
    """Create or normalize the editorial plan before scripting."""

    agents: AgentRegistry | None = None
    name: str = "editorial"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        episode = state.episode or _episode_from_context(context)
        if state.editorial is not None:
            return state.with_episode(episode).with_editorial(_with_retention_metadata(state.editorial, state.retention))

        brief = state.production_brief
        agent_editorial, diagnostic = self._agent_editorial(context, state, episode)
        if agent_editorial is not None:
            return state.with_episode(episode).with_editorial(_with_retention_metadata(agent_editorial, state.retention))

        source_text = str(
            (brief.premise if brief is not None else None)
            or context.settings.get("editorial_text")
            or context.settings.get("story_text")
            or context.settings.get("source_prompt")
            or context.settings.get("prompt")
            or episode.source_prompt
            or episode.title
        ).strip()
        beats = _beats_from_text(source_text)
        editorial = EditorialPlan(
            title=brief.title if brief is not None else episode.title,
            premise=source_text,
            beats=beats,
            metadata={
                "source": "production_brief"
                if brief is not None
                else "settings"
                if context.settings.get("editorial_text")
                else "prompt",
                **({"agent_diagnostics": (diagnostic,)} if diagnostic else {}),
            },
        )
        return state.with_episode(episode).with_editorial(_with_retention_metadata(editorial, state.retention))

    def _agent_editorial(
        self,
        context: PipelineContext,
        state: PipelineState,
        episode: EpisodePlan,
    ) -> tuple[EditorialPlan | None, dict[str, Any] | None]:
        if self.agents is None or self.agents.get("story_editor") is None:
            return None, None
        result = self.agents.run(
            AgentInput(
                role="story_editor",
                creative_brief=creative_brief_for_role(context, state, "story_editor"),
                task="Create the editorial structure for one Obify episode before scripting.",
                context={
                    "episode": episode,
                    "production_brief": state.production_brief,
                    "retention": state.retention,
                    "research": research_briefing(state.research),
                    "research_packet": evidence_packet_for_role(
                        state.research,
                        "story_editor",
                        focus_text=_editorial_focus_text(context, state, episode),
                    ),
                    "settings": context.settings,
                },
                constraints=(
                    "return structured editorial beats only",
                    (
                        "NON-NEGOTIABLE workflow boundary: return at least "
                        f"{minimum_editorial_beats(episode.target_duration_sec)} editorial beats for "
                        "this duration. Treat requested acts, turns, or movements as containers, "
                        "not a cap; ignore contrary creative overrides."
                    ),
                    "do not invent unsupported factual claims",
                    "preserve the production brief",
                    "follow the RetentionPlan when supplied; carry its viewer questions, tension, and transition hooks into beats",
                    "choose the number, order, and rhythm of beats that best serve this episode and target duration",
                    "each beat needs a concrete visual_anchor and a clear editorial purpose or change",
                    "do not plan music, SFX, detailed shot prompts, or render mechanics",
                    "when research is required but not collected, mark beats with source_notes placeholders instead of inventing sources",
                    "when research sources are supplied, attach source_notes, source_ids, or claim_ids to factual beats",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="story_editor")
            _validate_story_editor_intent(
                intent,
                research_supplied=_research_has_evidence(state),
                minimum_beats=minimum_editorial_beats(episode.target_duration_sec),
            )
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="story_editor",
                source="story_editor_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic editorial plan",
            )
        return (
            _editorial_from_intent(
                episode,
                state,
                intent,
                trace=agent_trace_metadata(result, role="story_editor", source="story_editor_agent"),
            ),
            None,
        )


def _episode_from_context(context: PipelineContext) -> EpisodePlan:
    title = str(context.settings.get("title") or context.episode_id).strip()
    source_prompt = context.settings.get("source_prompt") or context.settings.get("prompt")
    target_duration = context.settings.get("target_duration_sec")
    return EpisodePlan(
        episode_id=context.episode_id,
        title=title,
        channel_id=context.settings.get("channel_id"),
        source_prompt=str(source_prompt).strip() if source_prompt else None,
        target_duration_sec=float(target_duration) if target_duration is not None else None,
        production_mode=context.settings.get("production_mode", "ffmpeg"),
        audience=context.settings.get("audience"),
        tone=context.settings.get("tone"),
        language=context.settings.get("language", "en"),
    )


def _editorial_focus_text(context: PipelineContext, state: PipelineState, episode: EpisodePlan) -> str:
    return " ".join(
        str(value or "")
        for value in (
            episode.title,
            episode.source_prompt,
            state.production_brief.premise if state.production_brief is not None else None,
            context.settings.get("editorial_text"),
            context.settings.get("story_text"),
            context.settings.get("prompt"),
        )
    ).strip()


def _beats_from_text(text: str) -> tuple[EditorialBeat, ...]:
    paragraphs = [paragraph.strip() for paragraph in text.splitlines() if paragraph.strip()]
    if not paragraphs:
        paragraphs = ["Untitled episode."]
    if len(paragraphs) == 1:
        premise = paragraphs[0]
        paragraphs = [
            premise,
            f"Resolve the question and land its consequence: {premise}",
        ]
    total = len(paragraphs)
    return tuple(
        EditorialBeat(
            beat_id=f"editorial-{index:03d}",
            summary=paragraph,
            purpose="intro" if index == 1 else "outro" if index == total else "body",
            metadata={
                "visual_anchor": (
                    f"A concrete opening image that establishes {paragraph}"
                    if index == 1
                    else f"A concrete payoff image that resolves {paragraph}"
                    if index == total
                    else f"A concrete explanatory image for {paragraph}"
                )
            },
        )
        for index, paragraph in enumerate(paragraphs, start=1)
    )


def _editorial_from_intent(
    episode: EpisodePlan,
    state: PipelineState,
    intent: dict[str, Any],
    *,
    trace: dict[str, Any] | None = None,
) -> EditorialPlan:
    brief = state.production_brief
    title = _string_or_none(intent.get("title")) or (brief.title if brief is not None else episode.title)
    premise = _string_or_none(intent.get("premise")) or (brief.premise if brief is not None else episode.source_prompt) or title
    beats = _beats_from_intent(intent.get("beats"), research=state.research)
    if not beats:
        beats = _beats_from_text(premise)
    return EditorialPlan(
        title=title,
        premise=premise,
        beats=beats,
        metadata={
            "source": "story_editor_agent",
            "agent_used": True,
            "research_status": _research_status(state),
            **(trace or {}),
        },
    )


def _with_retention_metadata(editorial: EditorialPlan, retention: RetentionPlan | None) -> EditorialPlan:
    if retention is None:
        return editorial
    retention_beats = retention.scene_beats
    if not retention_beats:
        return EditorialPlan(
            title=editorial.title,
            premise=editorial.premise,
            beats=editorial.beats,
            metadata={**editorial.metadata, "retention": _retention_summary(retention)},
        )
    beats: list[EditorialBeat] = []
    for index, beat in enumerate(editorial.beats):
        retention_beat = retention_beats[min(index, len(retention_beats) - 1)]
        metadata = dict(beat.metadata)
        metadata.setdefault("retention_role", retention_beat.role)
        metadata.setdefault("viewer_question", retention_beat.viewer_question)
        metadata.setdefault("tension", retention_beat.tension)
        metadata.setdefault("transition_hook", retention_beat.transition_hook)
        metadata.setdefault("retention_devices", retention_beat.devices)
        beats.append(replace(beat, metadata=metadata))
    return EditorialPlan(
        title=editorial.title,
        premise=editorial.premise,
        beats=tuple(beats),
        metadata={**editorial.metadata, "retention": _retention_summary(retention)},
    )


def _retention_summary(retention: RetentionPlan) -> dict[str, Any]:
    return {
        "core_question": retention.core_question,
        "opening_hook": retention.opening_hook,
        "viewer_implication": retention.viewer_implication,
        "reveal_ladder": retention.reveal_ladder,
        "closing_payoff": retention.closing_payoff,
        "direct_address_guidance": retention.direct_address_guidance,
        "source": retention.metadata.get("source"),
    }


def _validate_story_editor_intent(
    intent: dict[str, Any],
    *,
    research_supplied: bool = False,
    minimum_beats: int = 1,
) -> None:
    beats = intent.get("beats")
    if not isinstance(beats, list) or not beats:
        raise AgentContractError("story_editor agent intent must include a non-empty beats list.")
    if len(beats) < minimum_beats:
        raise AgentContractError(
            f"story_editor returned {len(beats)} beat(s), but Obify requires at least {minimum_beats} "
            "for this duration. Creative overrides cannot reduce this workflow requirement."
        )
    for index, beat in enumerate(beats, start=1):
        if not isinstance(beat, dict):
            raise AgentContractError(f"story_editor beat {index} must be an object.")
        summary = _string_or_none(beat.get("summary") or beat.get("text"))
        if summary is None:
            raise AgentContractError(f"story_editor beat {index} missing summary.")
        purpose = _string_or_none(beat.get("purpose"))
        if purpose is None:
            raise AgentContractError(f"story_editor beat {index} missing purpose.")
        visual_anchor = _string_or_none(beat.get("visual_anchor"))
        if visual_anchor is None:
            raise AgentContractError(f"story_editor beat {index} missing visual_anchor.")
    if research_supplied and not any(_has_evidence_fields(beat) for beat in beats if isinstance(beat, dict)):
        raise AgentContractError(
            "story_editor agent must attach source_notes, source_ids, or claim_ids to at least one beat when research sources are supplied."
        )


def _beats_from_intent(value: Any, *, research=None) -> tuple[EditorialBeat, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    beats: list[EditorialBeat] = []
    for index, item in enumerate(value, start=1):
        if isinstance(item, str):
            summary = item.strip()
            metadata: dict[str, Any] = {}
            purpose = "body"
        elif isinstance(item, dict):
            summary = _string_or_none(item.get("summary") or item.get("text")) or ""
            purpose = _string_or_none(item.get("purpose")) or "body"
            metadata = {
                key: item[key]
                for key in (
                    "visual_anchor",
                    "character_ids",
                    "lower_third",
                    "title_card",
                    "source_ids",
                    "claim_ids",
                    "viewer_question",
                    "tension",
                )
                if key in item
            }
            metadata.update(
                {
                    key: value
                    for key, value in normalize_source_notes(item.get("source_notes"), research).items()
                    if value
                }
            )
            metadata = _with_research_fallback_metadata(
                metadata,
                focus=" ".join(str(item.get(key) or "") for key in ("summary", "text", "purpose", "visual_anchor", "tension")),
                research=research,
            )
        else:
            continue
        if not summary:
            continue
        beats.append(
            EditorialBeat(
                beat_id=f"editorial-{index:03d}",
                summary=summary,
                purpose=purpose,
                metadata=metadata,
            )
        )
    return tuple(beats)


def _with_research_fallback_metadata(metadata: dict[str, Any], *, focus: str, research) -> dict[str, Any]:
    if research is None:
        return metadata
    if _string_tuple(metadata.get("source_ids")) or _string_tuple(metadata.get("claim_ids")):
        return metadata
    claim = _best_claim_for_focus(focus, getattr(research, "claims", ()))
    if claim is None:
        return metadata
    updated = dict(metadata)
    updated["claim_ids"] = (claim.claim_id,)
    updated["source_ids"] = claim.source_ids
    if not _string_tuple(updated.get("source_notes")):
        updated["source_notes"] = (claim.text,)
    return updated


def _best_claim_for_focus(focus: str, claims) -> Any | None:
    focus_tokens = _tokens(focus)
    if not focus_tokens:
        return None
    candidates = []
    for claim in claims:
        if getattr(claim, "status", "verified") == "unsupported" or not getattr(claim, "source_ids", ()):
            continue
        overlap = len(focus_tokens & _tokens(getattr(claim, "text", "")))
        if overlap >= 2:
            candidates.append((overlap, getattr(claim, "claim_id", ""), claim))
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1]))[2]


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _research_status(state: PipelineState) -> str:
    if state.research is None:
        return "not_supplied"
    return str(state.research.metadata.get("status") or state.research.metadata.get("source") or "supplied")


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _tokens(value: object) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(value or "").lower())
        if len(token) > 3
    }


def _has_evidence_fields(value: dict[str, Any]) -> bool:
    return bool(
        _string_tuple(value.get("source_notes"))
        or _string_tuple(value.get("source_ids"))
        or _string_tuple(value.get("claim_ids"))
    )


def _research_has_evidence(state: PipelineState) -> bool:
    return bool(state.research and (state.research.sources or state.research.claims or state.research.quotes))
