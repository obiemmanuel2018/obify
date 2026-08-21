from __future__ import annotations

import re
from math import ceil
from dataclasses import dataclass, replace
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    AgentResult,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.agents.runtime import agent_timeout_sec, run_agent_with_timeout
from obify.domain import (
    EditorialPlan,
    EpisodePlan,
    ResearchClaim,
    ResearchDossier,
    RetentionPlan,
    ScriptPlan,
    ScriptSegment,
)
from obify.pipeline.shared.creative_brief import (
    creative_brief_for_role,
    promise_alignment_metadata,
    promise_alignment_payload,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import (
    episode_strategy_from_state,
    episode_strategy_payload,
    strategy_handoff_metadata,
)
from obify.research.briefing import normalize_source_notes, research_briefing
from obify.research.evidence import evidence_packet_for_role, evidence_packet_handoff_metadata
from obify.research.source_alignment import align_claims_to_focus


@dataclass(frozen=True)
class ScriptStage:
    """Create or normalize the episode script plan."""

    agents: AgentRegistry | None = None
    name: str = "script"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        episode = state.episode or _episode_from_context(context)
        if state.script is not None:
            script = _with_script_retention_metadata(state.script, state.retention)
            script = _with_script_promise_alignment_metadata(script, state.production_brief)
            script = _with_script_strategy_metadata(script, episode_strategy_from_state(state))
            return state.with_episode(episode).with_script(script)

        agent_script, diagnostic = self._agent_script(context, state, episode)
        if agent_script is not None:
            agent_script = _with_script_strategy_metadata(
                agent_script, episode_strategy_from_state(state)
            )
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
            target_duration_sec=episode.target_duration_sec,
            research=state.research,
        )
        script = ScriptPlan(
            title=episode.title,
            synopsis=_audience_synopsis(
                editorial.premise if editorial is not None else episode.source_prompt,
                episode=episode,
                segments=segments,
            ),
            segments=segments,
            metadata={
                "source": "editorial"
                if editorial is not None
                else "settings"
                if context.settings.get("script_text")
                else "episode",
                "production_brief_id": state.production_brief.title
                if state.production_brief is not None
                else None,
                "research_status": _research_status(state),
                **promise_alignment_metadata(state.production_brief),
                **({"agent_diagnostics": (diagnostic,)} if diagnostic else {}),
            },
        )
        script = _with_script_retention_metadata(script, state.retention)
        script = _with_script_promise_alignment_metadata(script, state.production_brief)
        script = _with_script_strategy_metadata(script, episode_strategy_from_state(state))
        script = _with_script_quality_metadata(
            script, target_duration_sec=episode.target_duration_sec
        )
        return state.with_episode(episode).with_script(script)

    def _agent_script(
        self,
        context: PipelineContext,
        state: PipelineState,
        episode: EpisodePlan,
    ) -> tuple[ScriptPlan | None, dict[str, Any] | None]:
        if self.agents is None or self.agents.get("scene_writer") is None:
            return None, None
        research_packet = evidence_packet_for_role(
            state.research,
            "scene_writer",
            focus_text=_script_focus_text(context, state, episode),
        )
        promise_alignment = promise_alignment_payload(state.production_brief)
        result = self._run_scene_writer(
            context,
            AgentInput(
                role="scene_writer",
                creative_brief=creative_brief_for_role(context, state, "scene_writer"),
                task="Create a clean YouTube-first spoken script for one Obify episode.",
                context={
                    "episode": episode,
                    "production_brief": state.production_brief,
                    "research": research_briefing(state.research),
                    "research_packet": research_packet,
                    "promise_alignment": promise_alignment,
                    "episode_strategy": episode_strategy_payload(
                        episode_strategy_from_state(state)
                    ),
                    "editorial": state.editorial,
                    "retention": state.retention,
                    "settings": context.settings,
                },
                constraints=(
                    "base the script on ProductionBrief and ResearchDossier when available",
                    "use the RetentionPlan when supplied: open strong, sustain viewer questions, and make each transition pull into the next segment",
                    "for documentary/explainer topics, open through the strongest channel-appropriate doorway: a specific evidenced person, object, decision, contradiction, document, place, number, or viewer problem",
                    "do not invent fake named historical characters; if using a composite, make it role-based and pivot quickly to the evidence",
                    "use promise_alignment when supplied: make the opening, visual anchors, and payoff answer the viewer promise without clickbait",
                    "when episode_strategy is supplied, cover its required evidence, visual proof, constraints, applicable lessons, and closing payoff",
                    "return narration first: text, simple visual anchors, recurring characters, optional lower_third/title_card, and retention metadata",
                    "do not add music_note, sfx_note, or timing_risk unless they are explicitly present upstream and essential to preserve",
                    "each segment must include a visual_anchor",
                    "the first segment should begin spoken narration quickly unless the user's input explicitly asks for a silent teaser",
                    "never place claim IDs or source IDs inside the spoken text",
                    "write toward the requested target_duration_sec; keep total estimated_duration_sec within about 15 percent",
                    "for an 8 minute documentary, produce enough narration and scene turns to support the full runtime",
                    "when research is required but not collected, use uncertainty language and source_notes placeholders instead of inventing facts",
                    "when research sources are supplied, at least one factual segment must include source_notes, source_ids, or claim_ids",
                    "do not invent unsupported factual claims",
                ),
            ),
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
        script = _with_script_quality_metadata(
            _with_script_retention_metadata(
                _script_from_intent(
                    episode,
                    state,
                    intent,
                    trace=agent_trace_metadata(
                        result, role="scene_writer", source="scene_writer_agent"
                    ),
                    research_packet=research_packet,
                    promise_alignment=promise_alignment,
                ),
                state.retention,
            ),
            target_duration_sec=episode.target_duration_sec,
        )
        repaired = self._repair_agent_script_duration(context, state, episode, script)
        return (repaired or script, None)

    def _run_scene_writer(
        self,
        context: PipelineContext,
        inputs: AgentInput,
    ) -> AgentResult:
        if self.agents is None:
            raise ValueError("Scene Writer agent registry is unavailable.")
        return run_agent_with_timeout(
            self.agents.require("scene_writer"),
            inputs,
            timeout_sec=agent_timeout_sec(context.settings),
        )

    def _repair_agent_script_duration(
        self,
        context: PipelineContext,
        state: PipelineState,
        episode: EpisodePlan,
        script: ScriptPlan,
    ) -> ScriptPlan | None:
        target = float(episode.target_duration_sec or 0.0)
        if target <= 0:
            return None
        duration = float(script.metadata.get("estimated_duration_sec") or 0.0)
        if duration <= target * 1.15:
            return None
        if self.agents is None or self.agents.get("scene_writer") is None:
            return None
        promise_alignment = promise_alignment_payload(state.production_brief)
        result = self._run_scene_writer(
            context,
            AgentInput(
                role="scene_writer",
                creative_brief=creative_brief_for_role(context, state, "scene_writer"),
                task="Revise the overlong script into a tighter source-grounded script that fits the target duration.",
                context={
                    "episode": episode,
                    "production_brief": state.production_brief,
                    "editorial": state.editorial,
                    "retention": state.retention,
                    "research": research_briefing(state.research),
                    "research_packet": evidence_packet_for_role(
                        state.research,
                        "scene_writer",
                        focus_text=_script_focus_text(context, state, episode),
                    ),
                    "promise_alignment": promise_alignment,
                    "episode_strategy": episode_strategy_payload(
                        episode_strategy_from_state(state)
                    ),
                    "original_script": _script_payload(script),
                    "duration_budget": _duration_budget_payload(target),
                    "settings": context.settings,
                },
                constraints=(
                    "rewrite the script, do not merely summarize the problem",
                    "preserve source_ids and claim_ids for every factual segment",
                    "keep total estimated_duration_sec at or below max_duration_sec",
                    "target the word_budget; remove repetition before removing evidence",
                    "keep a strong hook, clear turns, and a memorable ending",
                    "preserve or add a strong channel-appropriate opening doorway when the topic is documentary, history, biography, mystery, news, science, or explainer",
                    "do not invent fake named historical characters; use evidenced names only, otherwise use unnamed roles or composites",
                    "preserve the promise_alignment viewer promise, click trigger, and visual click object where they still fit",
                    "preserve every episode_strategy requirement while tightening duration",
                    "keep the first segment voice-led; do not convert the opening into a silent mood board",
                    "do not add production metadata such as music_note, sfx_note, or timing_risk",
                    "never place claim IDs or source IDs inside the spoken text",
                    "preserve retention roles, viewer questions, tension, and transition hooks where they still fit",
                    "do not invent unsupported factual claims",
                ),
            ),
        )
        try:
            intent = validated_intent(result, role="scene_writer")
            _validate_scene_writer_intent(intent, research_supplied=_research_has_evidence(state))
        except AgentContractError:
            return None
        repaired = _with_script_quality_metadata(
            _with_script_retention_metadata(
                _script_from_intent(
                    episode,
                    state,
                    intent,
                    trace=agent_trace_metadata(
                        result, role="scene_writer", source="scene_writer_duration_repair_agent"
                    ),
                    promise_alignment=promise_alignment,
                    research_packet=evidence_packet_for_role(
                        state.research,
                        "scene_writer",
                        focus_text=_script_focus_text(context, state, episode),
                    ),
                ),
                state.retention,
            ),
            target_duration_sec=episode.target_duration_sec,
        )
        repaired_duration = float(repaired.metadata.get("estimated_duration_sec") or 0.0)
        if repaired_duration >= duration:
            return None
        if repaired_duration > target * 1.15 or _script_word_count(repaired) > int(
            _duration_budget_payload(target)["max_words"]
        ):
            repaired = _fit_script_to_duration_budget(repaired, target_duration_sec=target)
        return ScriptPlan(
            title=repaired.title,
            synopsis=repaired.synopsis,
            segments=repaired.segments,
            metadata={
                **repaired.metadata,
                **promise_alignment_metadata(state.production_brief),
                "duration_repair": {
                    "source_duration_sec": round(duration, 2),
                    "repaired_duration_sec": round(repaired_duration, 2),
                    "target_duration_sec": target,
                    "source": "scene_writer_duration_repair_agent",
                },
            },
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
    editorial_text = (
        " ".join(beat.summary for beat in state.editorial.beats)
        if state.editorial is not None
        else ""
    )
    promise_alignment = promise_alignment_payload(state.production_brief)
    return " ".join(
        str(value or "")
        for value in (
            episode.title,
            episode.source_prompt,
            state.production_brief.premise if state.production_brief is not None else None,
            *promise_alignment.values(),
            editorial_text,
            context.settings.get("script_text"),
            context.settings.get("prompt"),
        )
    ).strip()


def _script_payload(script: ScriptPlan) -> dict[str, Any]:
    return {
        "title": script.title,
        "synopsis": script.synopsis,
        "metadata": script.metadata,
        "segments": tuple(
            {
                "segment_id": segment.segment_id,
                "scene_id": segment.scene_id,
                "text": segment.text,
                "estimated_duration_sec": segment.estimated_duration_sec,
                "metadata": segment.metadata,
            }
            for segment in script.segments
        ),
    }


def _duration_budget_payload(target_duration_sec: float) -> dict[str, Any]:
    narration_target = max(30.0, target_duration_sec * 0.92)
    max_duration = target_duration_sec * 1.05
    return {
        "target_duration_sec": round(target_duration_sec, 2),
        "narration_target_sec": round(narration_target, 2),
        "max_duration_sec": round(max_duration, 2),
        "word_budget": int(narration_target * 2.25),
        "max_words": int(max_duration * 2.35),
    }


def _script_word_count(script: ScriptPlan) -> int:
    return sum(_word_count(segment.text) for segment in script.segments)


def _fit_script_to_duration_budget(script: ScriptPlan, *, target_duration_sec: float) -> ScriptPlan:
    budget = _duration_budget_payload(target_duration_sec)
    max_words = int(budget["max_words"])
    current_words = _script_word_count(script)
    if max_words <= 0 or current_words <= max_words:
        return script
    ratio = max_words / current_words
    trimmed_segments = tuple(
        replace(
            segment,
            text=_trim_text_to_word_budget(
                segment.text,
                max_words=max(35, int(_word_count(segment.text) * ratio)),
            ),
        )
        for segment in script.segments
    )
    trimmed_segments = tuple(
        replace(segment, estimated_duration_sec=_estimate_spoken_duration(segment.text))
        for segment in trimmed_segments
    )
    fitted = ScriptPlan(
        title=script.title,
        synopsis=script.synopsis,
        segments=trimmed_segments,
        metadata={
            **script.metadata,
            "duration_guard": {
                "source": "deterministic_sentence_trim",
                "source_words": current_words,
                "target_max_words": max_words,
                "result_words": sum(_word_count(segment.text) for segment in trimmed_segments),
            },
        },
    )
    return _with_script_quality_metadata(fitted, target_duration_sec=target_duration_sec)


def _trim_text_to_word_budget(text: str, *, max_words: int) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text
    sentences = _sentences(text)
    if len(sentences) <= 1:
        return " ".join(words[:max_words]).rstrip(",;:") + "."
    kept: list[str] = []
    count = 0
    for sentence in sentences:
        sentence_words = sentence.split()
        if kept and count + len(sentence_words) > max_words:
            break
        if not kept or count + len(sentence_words) <= max_words + 8:
            kept.append(sentence)
            count += len(sentence_words)
    if not kept:
        kept.append(" ".join(words[:max_words]).rstrip(",;:") + ".")
    return " ".join(kept).strip()


def _sentences(text: str) -> tuple[str, ...]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return tuple(part.strip() for part in parts if part.strip())


def _word_count(text: str) -> int:
    return len(str(text or "").split())


def _segments_from_editorial_or_text(
    *,
    editorial: EditorialPlan | None,
    text: str,
    target_duration_sec: float | None = None,
    research: ResearchDossier | None = None,
) -> tuple[ScriptSegment, ...]:
    if editorial is not None and editorial.beats:
        return _segments_from_editorial(
            editorial,
            target_duration_sec=target_duration_sec,
            research=research,
        )
    return _segments_from_text(text)


def _segments_from_editorial(
    editorial: EditorialPlan,
    *,
    target_duration_sec: float | None,
    research: ResearchDossier | None,
) -> tuple[ScriptSegment, ...]:
    target = float(target_duration_sec or 0.0)
    beat_count = max(1, len(editorial.beats))
    target_per_beat = target / beat_count if target > 0 else 0.0
    segments: list[ScriptSegment] = []
    for beat in editorial.beats:
        metadata = _production_metadata_for_beat(
            beat,
            research_status=_research_status_from_editorial(editorial),
            research=research,
        )
        beat_texts = _expanded_texts_for_beat(
            beat,
            target_duration_sec=target_per_beat,
            research=research,
        )
        for part_index, segment_text in enumerate(beat_texts, start=1):
            segment_id = f"seg-{len(segments) + 1:03d}"
            segment_metadata = _with_research_fallback_metadata(
                {
                    **metadata,
                    "editorial_beat_part": part_index,
                    "editorial_beat_parts": len(beat_texts),
                },
                focus=" ".join(
                    str(value or "")
                    for value in (
                        segment_text,
                        beat.metadata.get("visual_anchor"),
                        beat.metadata.get("lower_third"),
                        beat.metadata.get("title_card"),
                    )
                ),
                research=research,
            )
            segments.append(
                ScriptSegment(
                    segment_id=segment_id,
                    scene_id=f"scene-{len(segments) + 1:03d}",
                    text=segment_text,
                    estimated_duration_sec=_estimate_spoken_duration(segment_text),
                    metadata=segment_metadata,
                )
            )
    return _fit_segments_to_target(
        tuple(segments), target_duration_sec=target, minimum_segments=beat_count
    )


def _fit_segments_to_target(
    segments: tuple[ScriptSegment, ...],
    *,
    target_duration_sec: float,
    minimum_segments: int,
) -> tuple[ScriptSegment, ...]:
    if target_duration_sec <= 0 or not segments:
        return segments
    fitted = list(segments)
    max_duration = target_duration_sec * 1.05
    while _segments_duration(fitted) > max_duration and len(fitted) > minimum_segments:
        removable = [
            (
                index,
                int(segment.metadata.get("editorial_beat_part") or 1),
                float(segment.estimated_duration_sec or 0.0),
            )
            for index, segment in enumerate(fitted)
            if int(segment.metadata.get("editorial_beat_part") or 1) > 1
        ]
        if not removable:
            break
        remove_index, _part, _duration = max(
            removable, key=lambda item: (item[1], item[2], item[0])
        )
        fitted.pop(remove_index)
    return tuple(
        replace(segment, segment_id=f"seg-{index:03d}", scene_id=f"scene-{index:03d}")
        for index, segment in enumerate(fitted, start=1)
    )


def _segments_duration(segments: list[ScriptSegment] | tuple[ScriptSegment, ...]) -> float:
    return sum(float(segment.estimated_duration_sec or 0.0) for segment in segments)


def _expanded_texts_for_beat(
    beat, *, target_duration_sec: float, research: ResearchDossier | None
) -> tuple[str, ...]:
    summary = _voiceover_sentence(beat.summary)
    if not summary:
        return ()
    desired_parts = _desired_parts_for_beat(summary, target_duration_sec)
    texts = [summary]
    for detail in _beat_detail_sentences(beat, research=research):
        if len(texts) >= desired_parts:
            break
        detail = _expanded_detail_for_beat(beat, detail, part=len(texts) + 1)
        if _normalize_for_compare(detail) not in {_normalize_for_compare(text) for text in texts}:
            texts.append(detail)
    while len(texts) < desired_parts:
        texts.append(_supporting_narration_for_beat(beat, part=len(texts) + 1))
    return tuple(texts)


def _desired_parts_for_beat(summary: str, target_duration_sec: float) -> int:
    if target_duration_sec <= 0:
        return 1
    summary_duration = _estimate_spoken_duration(summary)
    if summary_duration >= target_duration_sec * 0.75:
        return 1
    desired = max(1, min(4, ceil((target_duration_sec * 0.95) / summary_duration)))
    if target_duration_sec >= 45:
        desired = max(3, desired)
    return desired


def _beat_detail_sentences(beat, *, research: ResearchDossier | None) -> tuple[str, ...]:
    metadata = getattr(beat, "metadata", {}) or {}
    details: list[str] = []
    for key in ("tension", "turn", "viewer_question", "transition_hook", "source_notes"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            details.append(value.strip())
        elif isinstance(value, (list, tuple)):
            details.extend(str(item).strip() for item in value if str(item).strip())
    purpose = _clean_text(getattr(beat, "purpose", ""))
    if purpose and purpose.lower() not in {"intro", "body", "outro"}:
        details.append(purpose)
    return tuple(dict.fromkeys(_voiceover_sentence(item) for item in details if item))


def _supporting_narration_for_beat(beat, *, part: int) -> str:
    metadata = getattr(beat, "metadata", {}) or {}
    visual = _clean_text(metadata.get("visual_anchor"))
    copy = _clean_text(metadata.get("lower_third") or metadata.get("title_card"))
    if part == 2 and visual:
        return (
            f"Visually, the scene stays with {visual.rstrip('.')}. The point is to let the audience study the image, "
            "notice what is present, and notice what is missing, before the narration moves to the next piece of evidence."
        )
    if copy:
        return (
            f"The on-screen copy can hold the phrase {copy}, while the voiceover keeps the investigation moving. "
            "That keeps the factual anchor visible without forcing the narrator to repeat labels the viewer can already read."
        )
    return (
        "The scene should not rush this moment. The viewer needs enough time to understand what changed, "
        "what remains uncertain, why the uncertainty matters, and how this beat leads into the next turn of the episode."
    )


def _expanded_detail_for_beat(beat, detail: str, *, part: int) -> str:
    if _estimate_spoken_duration(detail) >= 16:
        return detail
    metadata = getattr(beat, "metadata", {}) or {}
    visual = _clean_text(metadata.get("visual_anchor"))
    if detail.endswith("?"):
        return (
            f"{detail} That question becomes the engine of this section. The answer is not handed to the viewer all at once; "
            "the scene has to test the evidence, show the gap, and make the next discovery feel earned."
        )
    if visual:
        return (
            f"{detail} On screen, the visual anchor is {visual.rstrip('.')}, so the narration and the image are working together "
            "instead of competing for attention."
        )
    return f"{detail} This point should be given enough space to land, because it changes how the viewer understands the mystery."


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
    research_packet: dict[str, Any] | None = None,
    promise_alignment: dict[str, str] | None = None,
) -> ScriptPlan:
    segments = _segments_from_intent(
        intent.get("segments") or intent.get("scenes"), research=state.research
    )
    if not segments:
        editorial = state.editorial
        text = (
            editorial.premise if editorial is not None else episode.source_prompt
        ) or episode.title
        segments = _segments_from_editorial_or_text(
            editorial=editorial,
            text=text,
            target_duration_sec=episode.target_duration_sec,
            research=state.research,
        )
    return ScriptPlan(
        title=_string_or_none(intent.get("title")) or episode.title,
        synopsis=_audience_synopsis(
            intent.get("synopsis"),
            episode=episode,
            segments=segments,
        ),
        segments=segments,
        metadata={
            "source": "scene_writer_agent",
            "agent_used": True,
            **(trace or {}),
            "production_brief_id": state.production_brief.title
            if state.production_brief is not None
            else None,
            "research_status": _research_status(state),
            **(
                {"promise_alignment": promise_alignment}
                if promise_alignment
                else promise_alignment_metadata(state.production_brief)
            ),
            **evidence_packet_handoff_metadata(research_packet),
        },
    )


def _with_script_promise_alignment_metadata(script: ScriptPlan, production_brief) -> ScriptPlan:
    metadata = promise_alignment_metadata(production_brief)
    if not metadata:
        return script
    return ScriptPlan(
        title=script.title,
        synopsis=script.synopsis,
        segments=script.segments,
        metadata={**script.metadata, **metadata},
    )


def _with_script_strategy_metadata(script: ScriptPlan, strategy) -> ScriptPlan:
    metadata = strategy_handoff_metadata(strategy)
    if not metadata:
        return script
    return ScriptPlan(
        title=script.title,
        synopsis=script.synopsis,
        segments=script.segments,
        metadata={**script.metadata, **metadata},
    )


def _with_script_retention_metadata(
    script: ScriptPlan, retention: RetentionPlan | None
) -> ScriptPlan:
    if retention is None:
        return script
    retention_beats = retention.scene_beats
    if not retention_beats:
        return ScriptPlan(
            title=script.title,
            synopsis=script.synopsis,
            segments=script.segments,
            metadata={**script.metadata, "retention": _retention_summary(retention)},
        )
    segments: list[ScriptSegment] = []
    for index, segment in enumerate(script.segments):
        beat_index = min(
            index * len(retention_beats) // len(script.segments),
            len(retention_beats) - 1,
        )
        retention_beat = retention_beats[beat_index]
        metadata = dict(segment.metadata)
        metadata.setdefault("retention_role", retention_beat.role)
        metadata.setdefault("viewer_question", retention_beat.viewer_question)
        metadata.setdefault("tension", retention_beat.tension)
        metadata.setdefault("transition_hook", retention_beat.transition_hook)
        metadata.setdefault("retention_devices", retention_beat.devices)
        segments.append(replace(segment, metadata=metadata))
    return ScriptPlan(
        title=script.title,
        synopsis=script.synopsis,
        segments=tuple(segments),
        metadata={**script.metadata, "retention": _retention_summary(retention)},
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


def _validate_scene_writer_intent(intent: dict[str, Any], *, research_supplied: bool) -> None:
    raw_segments = intent.get("segments") or intent.get("scenes")
    if not isinstance(raw_segments, (list, tuple)) or not raw_segments:
        raise AgentContractError(
            "scene_writer agent intent must include non-empty segments or scenes."
        )
    has_evidence = False
    for index, item in enumerate(raw_segments, start=1):
        if not isinstance(item, dict):
            raise AgentContractError(f"scene_writer segment {index} must be an object.")
        text = _string_or_none(item.get("text") or item.get("narration"))
        if text is None:
            raise AgentContractError(
                f"scene_writer segment {index} must include text or narration."
            )
        if _contains_spoken_evidence_id(text):
            raise AgentContractError(
                f"scene_writer segment {index} must not include claim/source IDs inside spoken text."
            )
        if _string_or_none(item.get("visual_anchor")) is None:
            raise AgentContractError(f"scene_writer segment {index} must include visual_anchor.")
        if item.get("source_notes") or item.get("source_ids") or item.get("claim_ids"):
            has_evidence = True
    if research_supplied and not has_evidence:
        raise AgentContractError(
            "scene_writer output must include source_notes, source_ids, or claim_ids when research is supplied."
        )


def _contains_spoken_evidence_id(text: str) -> bool:
    return bool(
        re.search(
            r"(?:\[|\b)(?:claim|source)[-_][A-Za-z0-9_-]+(?:\]|\b)", text, flags=re.IGNORECASE
        )
    )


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
                    "retention_role",
                    "viewer_question",
                    "tension",
                    "transition_hook",
                    "retention_devices",
                )
                if key in item
            }
            normalized_sources = normalize_source_notes(metadata.get("source_notes"), research)
            metadata["source_notes"] = normalized_sources["source_notes"]
            metadata["source_ids"] = _merge_string_values(
                metadata.get("source_ids"), normalized_sources["source_ids"]
            )
            metadata["claim_ids"] = _merge_string_values(
                metadata.get("claim_ids"), normalized_sources["claim_ids"]
            )
            metadata = _with_research_fallback_metadata(
                metadata,
                focus=" ".join(
                    str(item.get(key) or "")
                    for key in (
                        "text",
                        "narration",
                        "visual_anchor",
                        "lower_third",
                        "title_card",
                    )
                ),
                research=research,
            )
            metadata = {
                key: value for key, value in metadata.items() if value not in (None, (), "")
            }
        else:
            continue
        if not text:
            continue
        segments.append(
            ScriptSegment(
                segment_id=f"seg-{index:03d}",
                scene_id=f"scene-{index:03d}",
                text=text,
                estimated_duration_sec=_normalized_estimated_duration(text, explicit=None),
                speaker=None,
                metadata=metadata,
            )
        )
    return tuple(segments)


def _normalized_estimated_duration(text: str, *, explicit: float | None) -> float:
    estimated = _estimate_spoken_duration(text)
    if explicit is None or explicit <= 0:
        return estimated
    if explicit < estimated * 0.6 or explicit > estimated * 1.4:
        return estimated
    return round(explicit, 2)


def _with_research_fallback_metadata(
    metadata: dict[str, Any], *, focus: str, research
) -> dict[str, Any]:
    if research is None:
        return metadata
    updated = dict(metadata)
    alignment = align_claims_to_focus(
        research,
        focus,
        claim_ids=updated.get("claim_ids"),
        source_ids=updated.get("source_ids"),
    )
    if alignment.status in {"aligned", "partially_aligned", "repaired", "inferred"}:
        updated["claim_ids"] = alignment.claim_ids
        updated["source_ids"] = alignment.source_ids
        if not _string_tuple(updated.get("source_notes")):
            known_claims = _claims_by_id(research)
            updated["source_notes"] = tuple(
                known_claims[claim_id].text
                for claim_id in alignment.claim_ids
                if claim_id in known_claims
            )
    else:
        updated.pop("claim_ids", None)
        updated.pop("source_ids", None)
    updated["source_alignment"] = alignment.metadata
    return {key: value for key, value in updated.items() if value not in (None, (), "")}


def _best_claim_for_focus(focus: str, claims: tuple[ResearchClaim, ...]) -> ResearchClaim | None:
    focus_tokens = _tokens(focus)
    if not focus_tokens:
        return None
    candidates: list[tuple[int, str, ResearchClaim]] = []
    for claim in claims:
        if claim.status == "unsupported" or not claim.source_ids:
            continue
        overlap = len(focus_tokens & _tokens(claim.text))
        if overlap >= 2:
            candidates.append((overlap, claim.claim_id, claim))
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1]))[2]


def _production_metadata_for_beat(
    beat,
    *,
    research_status: str | None,
    research: ResearchDossier | None = None,
) -> dict[str, Any]:
    evidence = _evidence_for_beat(beat, research)
    metadata = {
        "editorial_beat_id": beat.beat_id,
        "editorial_purpose": beat.purpose,
        "visual_anchor": beat.metadata.get("visual_anchor") or beat.summary,
        "source_notes": evidence["source_notes"],
        "source_ids": evidence["source_ids"],
        "claim_ids": evidence["claim_ids"],
        "character_ids": beat.metadata.get("character_ids") or (),
        "lower_third": beat.metadata.get("lower_third"),
        "title_card": beat.metadata.get("title_card") if beat.purpose == "intro" else None,
        "music_note": beat.metadata.get("music_note"),
        "sfx_note": beat.metadata.get("sfx_note"),
        "timing_risk": beat.metadata.get("timing_risk") or _timing_risk(beat.summary),
        "retention_role": beat.metadata.get("retention_role"),
        "viewer_question": beat.metadata.get("viewer_question"),
        "tension": beat.metadata.get("tension"),
        "transition_hook": beat.metadata.get("transition_hook"),
        "retention_devices": beat.metadata.get("retention_devices"),
        "research_status": research_status,
    }
    return {key: value for key, value in metadata.items() if value not in (None, (), "")}


def _evidence_for_beat(beat, research: ResearchDossier | None) -> dict[str, tuple[str, ...]]:
    metadata = getattr(beat, "metadata", {}) or {}
    source_notes = _string_tuple(metadata.get("source_notes"))
    source_ids = _string_tuple(metadata.get("source_ids"))
    claim_ids = _string_tuple(metadata.get("claim_ids"))
    if research is None:
        return {"source_notes": source_notes, "source_ids": source_ids, "claim_ids": claim_ids}

    known_sources = {source.source_id for source in research.sources}
    known_claims = _claims_by_id(research)
    source_ids = tuple(source_id for source_id in source_ids if source_id in known_sources)
    claim_ids = tuple(claim_id for claim_id in claim_ids if claim_id in known_claims)

    normalized = normalize_source_notes(source_notes, research)
    claim_ids = _merge_string_values(claim_ids, normalized["claim_ids"])
    source_ids = _merge_string_values(source_ids, normalized["source_ids"])
    if claim_ids:
        source_ids = _merge_string_values(
            source_ids,
            *(
                known_claims[claim_id].source_ids
                for claim_id in claim_ids
                if claim_id in known_claims
            ),
        )
    if not claim_ids and not source_ids and research.claims:
        fallback_claim = _best_claim_for_beat(beat, research.claims)
        if fallback_claim is not None:
            claim_ids = (fallback_claim.claim_id,)
            source_ids = fallback_claim.source_ids
            source_notes = source_notes or (fallback_claim.text,)

    return {
        "source_notes": source_notes,
        "source_ids": tuple(source_id for source_id in source_ids if source_id in known_sources),
        "claim_ids": tuple(claim_id for claim_id in claim_ids if claim_id in known_claims),
    }


def _best_claim_for_beat(beat, claims: tuple[ResearchClaim, ...]) -> ResearchClaim | None:
    available = tuple(claim for claim in claims if claim.status != "unsupported")
    if not available:
        return None
    metadata = getattr(beat, "metadata", {}) or {}
    focus = " ".join(
        str(value or "")
        for value in (
            getattr(beat, "summary", ""),
            getattr(beat, "purpose", ""),
            metadata.get("visual_anchor"),
            metadata.get("lower_third"),
        )
    )
    focus_tokens = _tokens(focus)
    return max(
        available,
        key=lambda claim: (
            len(focus_tokens & _tokens(claim.text)),
            bool(claim.source_ids),
            claim.claim_id,
        ),
    )


def _claims_by_id(research: ResearchDossier) -> dict[str, ResearchClaim]:
    return {claim.claim_id: claim for claim in research.claims}


def _research_status(state: PipelineState) -> str:
    if state.research is None:
        return "not_required_or_not_supplied"
    return str(
        state.research.metadata.get("status") or state.research.metadata.get("source") or "supplied"
    )


def _research_status_from_editorial(editorial: EditorialPlan | None) -> str | None:
    if editorial is None:
        return None
    return (
        str(editorial.metadata.get("research_status"))
        if editorial.metadata.get("research_status")
        else None
    )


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


def _voiceover_sentence(value: object) -> str:
    text = _clean_text(value)
    if not text:
        return ""
    if text[-1] not in ".?!":
        text += "."
    return text


def _clean_text(value: object) -> str:
    return " ".join(str(value or "").replace("\ufeff", "").split()).strip()


def _normalize_for_compare(value: str) -> str:
    return " ".join(value.lower().split())


def _tokens(value: object) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", str(value or "").lower()) if len(token) > 3}


def _with_script_quality_metadata(
    script: ScriptPlan, *, target_duration_sec: float | None
) -> ScriptPlan:
    duration = round(
        sum(float(segment.estimated_duration_sec or 0.0) for segment in script.segments), 2
    )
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
    return ScriptPlan(
        title=script.title, synopsis=script.synopsis, segments=script.segments, metadata=metadata
    )


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _audience_synopsis(
    value: object,
    *,
    episode: EpisodePlan,
    segments: tuple[ScriptSegment, ...],
) -> str:
    candidate = _string_or_none(value)
    if candidate and not _looks_like_production_prompt(candidate):
        return candidate
    narration = " ".join(segment.text.strip() for segment in segments[:2] if segment.text.strip())
    if len(narration) > 420:
        narration = narration[:420].rsplit(" ", 1)[0].rstrip(" ,;:-") + "."
    return narration or episode.title


def _looks_like_production_prompt(value: str) -> bool:
    normalized = value.lstrip("\ufeff").lower()
    return any(
        marker in normalized
        for marker in (
            "# ",
            "create a ",
            "central question:",
            "cold open:",
            "visual direction:",
        )
    )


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


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _research_has_evidence(state: PipelineState) -> bool:
    return bool(
        state.research
        and (state.research.sources or state.research.claims or state.research.quotes)
    )
