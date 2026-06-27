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
from obify.domain import EditorialBeat, EditorialPlan, EpisodePlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.research import evidence_packet_for_role, normalize_source_notes, research_briefing


@dataclass(frozen=True)
class EditorialStage:
    """Create or normalize the editorial plan before scripting."""

    agents: AgentRegistry | None = None
    name: str = "editorial"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        episode = state.episode or _episode_from_context(context)
        if state.editorial is not None:
            return state.with_episode(episode)

        brief = state.production_brief
        agent_editorial, diagnostic = self._agent_editorial(context, state, episode)
        if agent_editorial is not None:
            return state.with_episode(episode).with_editorial(agent_editorial)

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
        return state.with_episode(episode).with_editorial(editorial)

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
                task="Create the editorial structure for one Obify episode before scripting.",
                context={
                    "episode": episode,
                    "production_brief": state.production_brief,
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
                    "do not invent unsupported factual claims",
                    "preserve the production brief",
                    "create enough beats for the target duration; an 8 minute episode needs roughly 6 to 10 beats",
                    "each beat needs a concrete visual_anchor and a clear audience question, tension, or turn",
                    "when research is required but not collected, mark beats with source_notes placeholders instead of inventing sources",
                    "when research sources are supplied, attach source_notes, source_ids, or claim_ids to factual beats",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="story_editor")
            _validate_story_editor_intent(intent, research_supplied=_research_has_evidence(state))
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
    total = len(paragraphs)
    return tuple(
        EditorialBeat(
            beat_id=f"editorial-{index:03d}",
            summary=paragraph,
            purpose="intro" if index == 1 else "outro" if index == total and total > 1 else "body",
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


def _validate_story_editor_intent(intent: dict[str, Any], *, research_supplied: bool = False) -> None:
    beats = intent.get("beats")
    if not isinstance(beats, list) or not beats:
        raise AgentContractError("story_editor agent intent must include a non-empty beats list.")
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
                    "music_note",
                    "sfx_note",
                    "timing_risk",
                    "source_ids",
                    "claim_ids",
                    "viewer_question",
                    "tension",
                    "turn",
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


def _has_evidence_fields(value: dict[str, Any]) -> bool:
    return bool(
        _string_tuple(value.get("source_notes"))
        or _string_tuple(value.get("source_ids"))
        or _string_tuple(value.get("claim_ids"))
    )


def _research_has_evidence(state: PipelineState) -> bool:
    return bool(state.research and (state.research.sources or state.research.claims or state.research.quotes))
