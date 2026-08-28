"""Pre-voiceover editorial sound direction."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, AgentResult, agent_failure_diagnostic, validated_intent
from obify.domain import SoundDirectionCue, SoundDirectionPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.shared.creative_brief import creative_brief_for_role


def narration_only_direction(*, diagnostic: dict[str, Any] | None = None) -> SoundDirectionPlan:
    return SoundDirectionPlan(
        source="narration_only_fallback" if diagnostic else "narration_only",
        diagnostics=(diagnostic,) if diagnostic else (),
        metadata={"timeline_contract_version": 1},
    )


def pause_requests(plan: SoundDirectionPlan | None) -> dict[str, float]:
    if plan is None:
        return {}
    return {
        cue.pause_after_segment_id: float(cue.pause_duration_sec or 0.0)
        for cue in plan.cues
        if cue.pause_after_segment_id and cue.pause_duration_sec and cue.pause_duration_sec > 0
    }


@dataclass(frozen=True)
class SoundDirectionStage:
    """Ask for story-led sound intent before narration is generated."""

    agents: AgentRegistry | None = None
    name: str = "sound_direction"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.sound_direction is not None:
            return state
        script = state.require_script()
        if sound_timeline_mode(context.settings) == "legacy":
            return state.with_sound_direction(
                SoundDirectionPlan(source="legacy_sound_design", metadata={"timeline_contract_version": 0})
            )
        available = available_sound_kinds(context.settings)
        if not available:
            return state.with_sound_direction(narration_only_direction())
        if self.agents is None or self.agents.get("sound_director") is None:
            return state.with_sound_direction(narration_only_direction())
        agent_input = AgentInput(
            role="sound_director",
            creative_brief=creative_brief_for_role(context, state, "sound_director"),
            task="Create an editorial sound direction plan before narration synthesis.",
            context={
                "episode_id": context.episode_id,
                "title": script.title,
                "script_segments": tuple(
                    {"segment_id": segment.segment_id, "scene_id": segment.scene_id, "text": segment.text}
                    for segment in script.segments
                ),
                "available_sound_kinds": tuple(sorted(available)),
            },
            constraints=(
                "Use cues as the authoritative response shape.",
                "Every cue needs a specific story_purpose and an appropriate mood.",
                "music_only, sfx_only, and silence require pause_after_segment_id and pause_duration_sec.",
                "Do not schedule music with ambience or SFX.",
                "Only plan sound kinds listed in available_sound_kinds.",
            ),
        )
        try:
            result = self.agents.run(agent_input)
            plan = normalize_sound_direction(validated_intent(result, role="sound_director"), state=state)
            plan = _filter_unavailable_cues(plan, available)
        except Exception as exc:
            result = locals().get("result", AgentResult(confidence=0.0))
            diagnostic = agent_failure_diagnostic(
                result, role="sound_director", source="sound_director_agent", error=exc,
                stage=self.name, fallback="narration-only editorial sound timeline",
            )
            plan = narration_only_direction(diagnostic=diagnostic)
        return state.with_sound_direction(plan)


def normalize_sound_direction(intent: dict[str, Any], *, state: PipelineState) -> SoundDirectionPlan:
    raw_cues = intent.get("cues")
    if isinstance(raw_cues, list) and raw_cues:
        cues = tuple(_cue_from_item(item, index=index, state=state) for index, item in enumerate(raw_cues, 1))
        _validate_direction(cues, state=state)
        return SoundDirectionPlan(
            cues=cues, source="sound_director_agent", metadata={"timeline_contract_version": 1}
        )
    return _legacy_direction(intent, state=state)


def _cue_from_item(item: object, *, index: int, state: PipelineState) -> SoundDirectionCue:
    if not isinstance(item, dict):
        raise AgentContractError(f"sound cue {index} must be an object.")
    kind = str(item.get("kind") or "").strip()
    mode = str(item.get("playback_mode") or "").strip()
    purpose = str(item.get("story_purpose") or "").strip()
    prompt = str(item.get("prompt") or "").strip() or None
    mood = str(item.get("mood") or "").strip() or None
    pause_duration = item.get("pause_duration_sec")
    if pause_duration is not None:
        try:
            pause_duration = float(pause_duration)
        except (TypeError, ValueError) as exc:
            raise AgentContractError(f"sound cue {index} has invalid pause_duration_sec.") from exc
    return SoundDirectionCue(
        cue_id=f"sound-{index:03d}", kind=kind, playback_mode=mode, story_purpose=purpose,
        prompt=prompt, mood=mood,
        start_after_segment_id=_text(item.get("start_after_segment_id")),
        end_after_segment_id=_text(item.get("end_after_segment_id")),
        pause_after_segment_id=_text(item.get("pause_after_segment_id")),
        pause_duration_sec=pause_duration,
    )


def _legacy_direction(intent: dict[str, Any], *, state: PipelineState) -> SoundDirectionPlan:
    segments = state.require_script().segments
    if not segments:
        return narration_only_direction()
    first, last = segments[0].segment_id, segments[-1].segment_id
    cues: list[SoundDirectionCue] = []
    for index, item in enumerate(intent.get("music_beds") or (), 1):
        if isinstance(item, dict):
            cues.append(SoundDirectionCue(
                cue_id=f"legacy-music-{index:03d}", kind="music", playback_mode="under_voiceover",
                story_purpose="Legacy background-score request.", prompt=_text(item.get("prompt")),
                mood=_text(item.get("mood")), start_after_segment_id=first, end_after_segment_id=last,
            ))
    for index, item in enumerate(intent.get("ambience_beds") or (), 1):
        if isinstance(item, dict):
            cues.append(SoundDirectionCue(
                cue_id=f"legacy-ambience-{index:03d}", kind="ambience", playback_mode="under_voiceover",
                story_purpose="Legacy ambience request.", prompt=_text(item.get("prompt")),
                mood=_text(item.get("mood")), start_after_segment_id=first, end_after_segment_id=last,
            ))
    for index, item in enumerate(intent.get("sfx_moments") or (), 1):
        if isinstance(item, dict):
            cues.append(SoundDirectionCue(
                cue_id=f"legacy-sfx-{index:03d}", kind="sfx", playback_mode="under_voiceover",
                story_purpose="Legacy sound-effect request.", prompt=_text(item.get("prompt")),
                mood=_text(item.get("mood")), start_after_segment_id=first, end_after_segment_id=last,
            ))
    _validate_direction(tuple(cues), state=state)
    return SoundDirectionPlan(cues=tuple(cues), source="legacy_sound_director_output", metadata={"timeline_contract_version": 1})


def _validate_direction(cues: tuple[SoundDirectionCue, ...], *, state: PipelineState) -> None:
    segments = state.require_script().segments
    segment_ids = {segment.segment_id for segment in segments}
    final_segment_id = segments[-1].segment_id if segments else None
    pause_anchors: set[str] = set()
    for cue in cues:
        if cue.kind not in {"music", "ambience", "sfx", "silence"}:
            raise AgentContractError(f"{cue.cue_id}: unsupported sound kind {cue.kind!r}.")
        if cue.playback_mode not in {"under_voiceover", "music_only", "sfx_only", "silence"}:
            raise AgentContractError(f"{cue.cue_id}: unsupported playback mode {cue.playback_mode!r}.")
        if not cue.story_purpose:
            raise AgentContractError(f"{cue.cue_id}: story_purpose is required.")
        anchors = (cue.start_after_segment_id, cue.end_after_segment_id, cue.pause_after_segment_id)
        if any(anchor and anchor not in segment_ids for anchor in anchors):
            raise AgentContractError(f"{cue.cue_id}: references an unknown script segment.")
        if cue.kind != "silence" and not cue.prompt:
            raise AgentContractError(f"{cue.cue_id}: generated sound needs a prompt.")
        non_voice = cue.playback_mode in {"music_only", "sfx_only", "silence"}
        expected_kind = {"music_only": "music", "sfx_only": "sfx", "silence": "silence"}
        if cue.playback_mode in expected_kind and cue.kind != expected_kind[cue.playback_mode]:
            raise AgentContractError(f"{cue.cue_id}: playback mode does not match sound kind.")
        if non_voice and (not cue.pause_after_segment_id or not cue.pause_duration_sec or cue.pause_duration_sec <= 0):
            raise AgentContractError(f"{cue.cue_id}: non-voice playback needs a positive reserved pause.")
        if cue.pause_after_segment_id == final_segment_id:
            raise AgentContractError(f"{cue.cue_id}: cannot reserve a pause after the final script segment.")
        if cue.pause_after_segment_id:
            if cue.pause_after_segment_id in pause_anchors:
                raise AgentContractError(f"{cue.cue_id}: only one non-voice cue may reserve a segment boundary.")
            pause_anchors.add(cue.pause_after_segment_id)


def _text(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def sound_timeline_mode(settings: dict[str, Any]) -> str:
    raw = settings.get("sound_timeline")
    config = raw if isinstance(raw, dict) else {}
    return "legacy" if config.get("mode") == "legacy" else "editorial"


def available_sound_kinds(settings: dict[str, Any]) -> set[str]:
    generation = settings.get("generation") if isinstance(settings.get("generation"), dict) else {}
    music = generation.get("music") if isinstance(generation.get("music"), dict) else {}
    sfx = generation.get("sfx") if isinstance(generation.get("sfx"), dict) else {}
    kinds: set[str] = set()
    if music.get("enabled") is True:
        kinds.add("music")
    if sfx.get("enabled") is True:
        kinds.update(("ambience", "sfx"))
    return kinds


def _filter_unavailable_cues(plan: SoundDirectionPlan, available: set[str]) -> SoundDirectionPlan:
    cues = tuple(cue for cue in plan.cues if cue.kind == "silence" or cue.kind in available)
    if cues == plan.cues:
        return plan
    return SoundDirectionPlan(
        cues=cues,
        source=plan.source,
        diagnostics=plan.diagnostics,
        metadata={**plan.metadata, "excluded_unavailable_sound_kinds": True},
    )
