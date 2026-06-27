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
from obify.domain import EditorialPlan, EpisodePlan, ScriptPlan, ScriptSegment
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.research import evidence_packet_for_role, normalize_source_notes, research_briefing


@dataclass(frozen=True)
class ScriptStage:
    """Create or normalize the episode script plan."""

    agents: AgentRegistry | None = None
    name: str = "script"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        episode = state.episode or _episode_from_context(context)
        if state.script is not None:
            return state.with_episode(episode)

        agent_script, diagnostic = self._agent_script(context, state, episode)
        if agent_script is not None:
            return state.with_episode(episode).with_script(agent_script)

        editorial = state.editorial
        segments = _segments_from_editorial_or_text(
            editorial=editorial,
            text=str(
                context.settings.get("script_text")
                or (editorial.premise if editorial is not None else None)
                or episode.source_prompt
                or context.settings.get("prompt")
                or episode.title
            ).strip(),
        )
        script = ScriptPlan(
            title=episode.title,
            synopsis=editorial.premise if editorial is not None else episode.source_prompt,
            segments=segments,
            metadata={
                "source": "editorial" if editorial is not None else "settings" if context.settings.get("script_text") else "episode",
                "production_brief_id": state.production_brief.title if state.production_brief is not None else None,
                "research_status": _research_status(state),
                **({"agent_diagnostics": (diagnostic,)} if diagnostic else {}),
            },
        )
        script = _with_script_quality_metadata(script, target_duration_sec=episode.target_duration_sec)
        return state.with_episode(episode).with_script(script)

    def _agent_script(
        self,
        context: PipelineContext,
        state: PipelineState,
        episode: EpisodePlan,
    ) -> tuple[ScriptPlan | None, dict[str, Any] | None]:
        if self.agents is None or self.agents.get("scene_writer") is None:
            return None, None
        result = self.agents.run(
            AgentInput(
                role="scene_writer",
                task="Create source-aware scene narration and production notes for one Obify episode.",
                context={
                    "episode": episode,
                    "production_brief": state.production_brief,
                    "research": research_briefing(state.research),
                    "research_packet": evidence_packet_for_role(
                        state.research,
                        "scene_writer",
                        focus_text=_script_focus_text(context, state, episode),
                    ),
                    "editorial": state.editorial,
                    "settings": context.settings,
                },
                constraints=(
                    "base the script on ProductionBrief and ResearchDossier when available",
                    "return scene-level narration, visual anchors, characters, source notes, source IDs, claim IDs, copy, sound, and timing risk",
                    "each segment must include a visual_anchor",
                    "write toward the requested target_duration_sec; keep total estimated_duration_sec within about 15 percent",
                    "for an 8 minute documentary, produce enough narration and scene turns to support the full runtime",
                    "when research is required but not collected, use uncertainty language and source_notes placeholders instead of inventing facts",
                    "when research sources are supplied, at least one factual segment must include source_notes, source_ids, or claim_ids",
                    "do not invent unsupported factual claims",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="scene_writer")
            _validate_scene_writer_intent(intent, research_supplied=_research_has_evidence(state))
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="scene_writer",
                source="scene_writer_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic script plan",
            )
        return (
            _with_script_quality_metadata(
                _script_from_intent(
                episode,
                state,
                intent,
                trace=agent_trace_metadata(result, role="scene_writer", source="scene_writer_agent"),
                ),
                target_duration_sec=episode.target_duration_sec,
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


def _script_focus_text(context: PipelineContext, state: PipelineState, episode: EpisodePlan) -> str:
    editorial_text = " ".join(beat.summary for beat in state.editorial.beats) if state.editorial is not None else ""
    return " ".join(
        str(value or "")
        for value in (
            episode.title,
            episode.source_prompt,
            state.production_brief.premise if state.production_brief is not None else None,
            editorial_text,
            context.settings.get("script_text"),
            context.settings.get("prompt"),
        )
    ).strip()


def _segments_from_editorial_or_text(*, editorial: EditorialPlan | None, text: str) -> tuple[ScriptSegment, ...]:
    if editorial is not None and editorial.beats:
        return tuple(
            ScriptSegment(
                segment_id=f"seg-{index:03d}",
                scene_id=f"scene-{index:03d}",
                text=beat.summary,
                estimated_duration_sec=_estimate_spoken_duration(beat.summary),
                metadata=_production_metadata_for_beat(beat, research_status=_research_status_from_editorial(editorial)),
            )
            for index, beat in enumerate(editorial.beats, start=1)
        )
    return _segments_from_text(text)


def _segments_from_text(text: str) -> tuple[ScriptSegment, ...]:
    paragraphs = [paragraph.strip() for paragraph in text.splitlines() if paragraph.strip()]
    if not paragraphs:
        paragraphs = ["Untitled episode."]
    return tuple(
        ScriptSegment(
            segment_id=f"seg-{index:03d}",
            scene_id=f"scene-{index:03d}",
            text=paragraph,
            estimated_duration_sec=_estimate_spoken_duration(paragraph),
        )
        for index, paragraph in enumerate(paragraphs, start=1)
    )


def _script_from_intent(
    episode: EpisodePlan,
    state: PipelineState,
    intent: dict[str, Any],
    *,
    trace: dict[str, Any] | None = None,
) -> ScriptPlan:
    segments = _segments_from_intent(intent.get("segments") or intent.get("scenes"), research=state.research)
    if not segments:
        editorial = state.editorial
        text = (editorial.premise if editorial is not None else episode.source_prompt) or episode.title
        segments = _segments_from_editorial_or_text(editorial=editorial, text=text)
    return ScriptPlan(
        title=_string_or_none(intent.get("title")) or episode.title,
        synopsis=_string_or_none(intent.get("synopsis")) or (state.editorial.premise if state.editorial else episode.source_prompt),
        segments=segments,
        metadata={
            "source": "scene_writer_agent",
            "agent_used": True,
            **(trace or {}),
            "production_brief_id": state.production_brief.title if state.production_brief is not None else None,
            "research_status": _research_status(state),
        },
    )


def _validate_scene_writer_intent(intent: dict[str, Any], *, research_supplied: bool) -> None:
    raw_segments = intent.get("segments") or intent.get("scenes")
    if not isinstance(raw_segments, (list, tuple)) or not raw_segments:
        raise AgentContractError("scene_writer agent intent must include non-empty segments or scenes.")
    has_evidence = False
    for index, item in enumerate(raw_segments, start=1):
        if not isinstance(item, dict):
            raise AgentContractError(f"scene_writer segment {index} must be an object.")
        text = _string_or_none(item.get("text") or item.get("narration"))
        if text is None:
            raise AgentContractError(f"scene_writer segment {index} must include text or narration.")
        if _string_or_none(item.get("visual_anchor")) is None:
            raise AgentContractError(f"scene_writer segment {index} must include visual_anchor.")
        if item.get("source_notes") or item.get("source_ids") or item.get("claim_ids"):
            has_evidence = True
    if research_supplied and not has_evidence:
        raise AgentContractError("scene_writer output must include source_notes, source_ids, or claim_ids when research is supplied.")


def _segments_from_intent(value: Any, *, research=None) -> tuple[ScriptSegment, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    segments: list[ScriptSegment] = []
    for index, item in enumerate(value, start=1):
        if isinstance(item, str):
            text = item.strip()
            metadata: dict[str, Any] = {}
        elif isinstance(item, dict):
            text = _string_or_none(item.get("text") or item.get("narration")) or ""
            metadata = {
                key: item[key]
                for key in (
                    "visual_anchor",
                    "character_ids",
                    "source_notes",
                    "source_ids",
                    "claim_ids",
                    "lower_third",
                    "title_card",
                    "music_note",
                    "sfx_note",
                    "timing_risk",
                    "template_tags",
                )
                if key in item
            }
            normalized_sources = normalize_source_notes(metadata.get("source_notes"), research)
            metadata["source_notes"] = normalized_sources["source_notes"]
            metadata["source_ids"] = _merge_string_values(metadata.get("source_ids"), normalized_sources["source_ids"])
            metadata["claim_ids"] = _merge_string_values(metadata.get("claim_ids"), normalized_sources["claim_ids"])
            metadata = {key: value for key, value in metadata.items() if value not in (None, (), "")}
        else:
            continue
        if not text:
            continue
        segment_id = _string_or_none(item.get("segment_id")) if isinstance(item, dict) else None
        scene_id = _string_or_none(item.get("scene_id")) if isinstance(item, dict) else None
        estimated_duration = _float_or_none(item.get("estimated_duration_sec")) if isinstance(item, dict) else None
        segments.append(
            ScriptSegment(
                segment_id=segment_id or f"seg-{index:03d}",
                scene_id=scene_id or f"scene-{index:03d}",
                text=text,
                estimated_duration_sec=estimated_duration or _estimate_spoken_duration(text),
                speaker=_string_or_none(item.get("speaker")) if isinstance(item, dict) else None,
                metadata=metadata,
            )
        )
    return tuple(segments)


def _production_metadata_for_beat(beat, *, research_status: str | None) -> dict[str, Any]:
    metadata = {
        "editorial_beat_id": beat.beat_id,
        "editorial_purpose": beat.purpose,
        "visual_anchor": beat.metadata.get("visual_anchor") or beat.summary,
        "source_notes": beat.metadata.get("source_notes") or (),
        "source_ids": beat.metadata.get("source_ids") or (),
        "claim_ids": beat.metadata.get("claim_ids") or (),
        "character_ids": beat.metadata.get("character_ids") or (),
        "lower_third": beat.metadata.get("lower_third"),
        "title_card": beat.metadata.get("title_card") if beat.purpose == "intro" else None,
        "music_note": beat.metadata.get("music_note"),
        "sfx_note": beat.metadata.get("sfx_note"),
        "timing_risk": beat.metadata.get("timing_risk") or _timing_risk(beat.summary),
        "research_status": research_status,
    }
    return {key: value for key, value in metadata.items() if value not in (None, (), "")}


def _research_status(state: PipelineState) -> str:
    if state.research is None:
        return "not_required_or_not_supplied"
    return str(state.research.metadata.get("status") or state.research.metadata.get("source") or "supplied")


def _research_status_from_editorial(editorial: EditorialPlan | None) -> str | None:
    if editorial is None:
        return None
    return str(editorial.metadata.get("research_status")) if editorial.metadata.get("research_status") else None


def _timing_risk(text: str) -> str | None:
    word_count = len(text.split())
    if word_count > 45:
        return "long_narration"
    if word_count < 6:
        return "short_narration"
    return None


def _estimate_spoken_duration(text: str) -> float:
    word_count = len(text.split())
    return max(3.0, round(word_count / 2.6, 2))


def _with_script_quality_metadata(script: ScriptPlan, *, target_duration_sec: float | None) -> ScriptPlan:
    duration = round(sum(float(segment.estimated_duration_sec or 0.0) for segment in script.segments), 2)
    metadata = dict(script.metadata)
    metadata["estimated_duration_sec"] = duration
    if target_duration_sec:
        ratio = round(duration / float(target_duration_sec), 3)
        metadata["target_duration_sec"] = float(target_duration_sec)
        metadata["duration_ratio"] = ratio
        if ratio < 0.85:
            metadata["duration_fit"] = "short"
        elif ratio > 1.15:
            metadata["duration_fit"] = "long"
        else:
            metadata["duration_fit"] = "fit"
    return ScriptPlan(title=script.title, synopsis=script.synopsis, segments=script.segments, metadata=metadata)


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _float_or_none(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _merge_string_values(*values: Any) -> tuple[str, ...]:
    merged: list[str] = []
    for value in values:
        if isinstance(value, str) and value.strip():
            merged.append(value.strip())
        elif isinstance(value, (list, tuple)):
            merged.extend(str(item).strip() for item in value if str(item).strip())
    return tuple(dict.fromkeys(merged))


def _research_has_evidence(state: PipelineState) -> bool:
    return bool(state.research and (state.research.sources or state.research.claims or state.research.quotes))
