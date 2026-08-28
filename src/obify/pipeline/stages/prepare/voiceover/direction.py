from __future__ import annotations

import re
import json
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
from obify.agents.runtime import agent_fallback_policy, agent_timeout_sec, run_agent_with_timeout
from obify.domain import ScriptPlan, ScriptSegment, VoiceoverChunk, VoiceoverChunkPlan
from obify.generation.providers.elevenlabs.tags import elevenlabs_v3_tag_guide_for_agent
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.observability.activity import emit_stage_activity
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.sound.direction_stage import pause_requests


_YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2}|21\d{2})\b")
_MONEY_RE = re.compile(r"\$(\d{1,3}(?:,\d{3})*|\d+)(?:\.(\d{1,2}))?")
_PERCENT_RE = re.compile(r"\b(\d+(?:\.\d+)?)%")
_NUMBER_RE = re.compile(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b")
_AUDIO_TAG_RE = re.compile(r"\[[^\[\]\r\n]{1,80}\]")
_ABBREVIATIONS = {
    "Dr.": "Doctor",
    "Mr.": "Mister",
    "Mrs.": "Missus",
    "Prof.": "Professor",
    "vs.": "versus",
    "etc.": "et cetera",
    "U.S.": "United States",
    "U.K.": "United Kingdom",
}
_ONES = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


class VoiceoverDirectionError(RuntimeError):
    """Raised when required voice direction cannot be trusted."""


@dataclass(frozen=True)
class VoiceoverDirectionStage:
    """Prepare script narration for expressive, reliable ElevenLabs generation."""

    agents: AgentRegistry | None = None
    name: str = "voiceover_direction"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.voiceover_chunks is not None:
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing voice direction",
                subject=f"{len(state.voiceover_chunks.chunks)} chunk(s)",
                detail=f"mode={state.voiceover_chunks.mode}",
                prefix="Voice Director",
            )
            return state

        script = state.require_script()
        config = _voiceover_config(context.settings)
        pauses = pause_requests(state.sound_direction)
        cached_plan = None if pauses else _cached_chunk_plan(context, script)
        if cached_plan is not None:
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing cached voice direction",
                subject=f"{len(cached_plan.chunks)} chunk(s)",
                detail="recovered from completed voiceover chunk manifest",
                prefix="Voice Director",
            )
            return state.with_voiceover_chunks(cached_plan)
        emit_stage_activity(
            context,
            stage=self.name,
            action="formatting narration",
            subject=f"{len(script.segments)} segment(s)",
            detail=f"mode={config['mode']}",
            prefix="Voice Director",
        )
        directed_segments = tuple(_direct_segment(segment) for segment in script.segments)
        directed_script = replace(
            script,
            segments=directed_segments,
            metadata={
                **script.metadata,
                "voiceover_direction": {
                    "stage": self.name,
                    "mode": config["mode"],
                    "source": "formatter",
                },
            },
        )
        chunk_plan = _chunk_plan(directed_script, config=config, pauses_after_segment=pauses)
        if self.agents is not None and self.agents.get("voice_director") is not None:
            emit_stage_activity(
                context,
                stage=self.name,
                action="asking voice director",
                subject=f"{len(chunk_plan.chunks)} chunk(s)",
                detail="agent performance pass",
                prefix="Voice Director",
            )
            chunk_plan, directed_script = self._agent_chunk_plan(
                context,
                state,
                directed_script,
                chunk_plan,
            )
        emit_stage_activity(
            context,
            stage=self.name,
            action="prepared voice chunks",
            subject=f"{len(chunk_plan.chunks)} chunk(s)",
            detail=f"mode={chunk_plan.mode}",
            prefix="Voice Director",
        )
        return state.with_script(directed_script).with_voiceover_chunks(chunk_plan)

    def _agent_chunk_plan(
        self,
        context: PipelineContext,
        state: PipelineState,
        script: ScriptPlan,
        chunk_plan: VoiceoverChunkPlan,
    ) -> tuple[VoiceoverChunkPlan, ScriptPlan]:
        assert self.agents is not None
        agent = self.agents.require("voice_director")
        agent_input = AgentInput(
            role="voice_director",
            creative_brief=creative_brief_for_role(context, state, "voice_director"),
            task="Transform clean narration chunks into ElevenLabs-ready performed narration.",
            context=_voice_director_context(context, script, chunk_plan),
            constraints=(
                "Return one chunks[] item for every supplied chunk_id.",
                "Keep script meaning and factual claims intact.",
                "Use valid ElevenLabs audio tags when they improve the performance.",
                "Do not add visual or music instructions inside performed_text.",
                "performed_text must be ready to send to ElevenLabs.",
            ),
        )
        try:
            result = run_agent_with_timeout(
                agent,
                agent_input,
                timeout_sec=agent_timeout_sec(context.settings),
            )
        except Exception as exc:
            diagnostic = agent_failure_diagnostic(
                AgentResult(),
                role="voice_director",
                source="voice_director_agent",
                error=exc,
                stage=self.name,
                fallback="clean chunked narration without agent-applied performance tags",
            )
            _raise_if_voice_fallback_blocked(context.settings, diagnostic)
            return _chunk_plan_with_diagnostic(
                chunk_plan, diagnostic
            ), _script_with_voiceover_diagnostic(script, diagnostic)
        try:
            intent = validated_intent(result, role="voice_director", required_keys=("chunks",))
            directed = _apply_agent_voice_direction(chunk_plan, intent=intent, agent_result=result)
        except (AgentContractError, ValueError) as exc:
            diagnostic = agent_failure_diagnostic(
                result,
                role="voice_director",
                source="voice_director_agent",
                error=exc,
                stage=self.name,
                fallback="clean chunked narration without agent-applied performance tags",
            )
            _raise_if_voice_fallback_blocked(context.settings, diagnostic)
            return _chunk_plan_with_diagnostic(
                chunk_plan, diagnostic
            ), _script_with_voiceover_diagnostic(script, diagnostic)
        return directed, _script_with_voiceover_agent_metadata(script, directed)


def _cached_chunk_plan(
    context: PipelineContext,
    script: ScriptPlan,
) -> VoiceoverChunkPlan | None:
    """Recover a chunk plan when audio completed but its pipeline snapshot was lost."""
    voiceover_dir = context.cache.asset_artifact("voiceover", "voiceover.mp3").parent
    manifests = sorted(voiceover_dir.glob("voiceover.*.chunks.json"))
    if not manifests:
        return None
    try:
        payload = json.loads(manifests[0].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("kind") != "obify.v2.voiceover_master_chunks":
        return None
    segments = {segment.segment_id: segment for segment in script.segments}
    recovered: list[VoiceoverChunk] = []
    for item in payload.get("chunks") or ():
        if not isinstance(item, dict):
            return None
        segment_ids = tuple(str(value) for value in item.get("script_segment_ids") or ())
        scene_ids = tuple(str(value) for value in item.get("scene_ids") or ())
        if not segment_ids or any(segment_id not in segments for segment_id in segment_ids):
            return None
        chunk_path = item.get("path")
        if not isinstance(chunk_path, str) or not context.project.resolve(chunk_path).exists():
            return None
        text = " ".join(segments[segment_id].text for segment_id in segment_ids)
        recovered.append(
            VoiceoverChunk(
                chunk_id=str(item.get("chunk_id") or ""),
                script_segment_ids=segment_ids,
                scene_ids=scene_ids,
                spoken_text=text,
                tts_text=text,
                target_duration_sec=float(item["duration_sec"])
                if item.get("duration_sec") is not None
                else None,
                pause_after_sec=float(item.get("pause_after_sec") or 0.0),
                metadata={"recovered_from_manifest": True},
            )
        )
    if not recovered:
        return None
    return VoiceoverChunkPlan(
        chunks=tuple(recovered),
        mode="chunked",
        performance_style="recovered_cached_audio",
        metadata={
            "source": "voiceover_chunk_manifest_recovery",
            "manifest": context.project.relative_path(manifests[0]),
        },
    )

def _raise_if_voice_fallback_blocked(settings: dict[str, Any], diagnostic: dict[str, Any]) -> None:
    if agent_fallback_policy(settings) != "block":
        return
    raise VoiceoverDirectionError(
        "Voice Director failed while agents.fallback_policy is block. "
        f"Reason: {diagnostic.get('reason') or diagnostic.get('message') or 'unknown agent failure'}"
    )


def _voiceover_config(settings: dict[str, Any]) -> dict[str, Any]:
    voiceover = settings.get("voiceover") if isinstance(settings.get("voiceover"), dict) else {}
    chunking = voiceover.get("chunking") if isinstance(voiceover.get("chunking"), dict) else {}
    assembly = voiceover.get("assembly") if isinstance(voiceover.get("assembly"), dict) else {}
    return {
        "mode": str(voiceover.get("mode") or "chunked"),
        "target_duration_sec": _float_setting(chunking.get("target_duration_sec"), default=60.0),
        "max_duration_sec": _float_setting(chunking.get("max_duration_sec"), default=90.0),
        "pause_between_chunks_sec": _float_setting(
            assembly.get("pause_between_chunks_sec"), default=0.35
        ),
    }


def _direct_segment(segment: ScriptSegment) -> ScriptSegment:
    spoken_text = _normalize_for_speech(segment.text)
    tts_text = _collapse_whitespace(spoken_text)
    return replace(
        segment,
        metadata={
            **segment.metadata,
            "spoken_text": spoken_text,
            "tts_text": tts_text,
        },
    )


def _chunk_plan(
    script: ScriptPlan,
    *,
    config: dict[str, Any],
    pauses_after_segment: dict[str, float] | None = None,
) -> VoiceoverChunkPlan:
    chunks: list[VoiceoverChunk] = []
    pending: list[ScriptSegment] = []
    pending_duration = 0.0
    max_duration = float(config["max_duration_sec"])
    target_duration = float(config["target_duration_sec"])
    pauses_after_segment = pauses_after_segment or {}

    for segment in script.segments:
        duration = _segment_duration(segment)
        if pending and pending_duration + duration > max_duration:
            chunks.append(
                _chunk(len(chunks) + 1, pending, target_duration=target_duration, config=config)
            )
            pending = []
            pending_duration = 0.0
        pending.append(segment)
        pending_duration += duration
        planned_pause = pauses_after_segment.get(segment.segment_id)
        if planned_pause is not None:
            chunks.append(
                _chunk(
                    len(chunks) + 1,
                    pending,
                    target_duration=target_duration,
                    config=config,
                    pause_after_sec=planned_pause,
                )
            )
            pending = []
            pending_duration = 0.0

    if pending:
        chunks.append(
            _chunk(len(chunks) + 1, pending, target_duration=target_duration, config=config)
        )

    return VoiceoverChunkPlan(
        chunks=tuple(chunks),
        mode=str(config["mode"]),
        performance_style="agent_directed",
        metadata={
            "chunk_count": len(chunks),
            "source": "voiceover_direction_stage",
            "target_duration_sec": target_duration,
            "max_duration_sec": max_duration,
            "chunking_policy": {
                "mode": str(config["mode"]),
                "boundary": "script_segment",
                "preserve_scene_boundaries": True,
                "split_when_pending_duration_exceeds_max": True,
                "pause_between_chunks_sec": float(config["pause_between_chunks_sec"]),
                "editorial_pause_segment_ids": tuple(pauses_after_segment),
            },
            "alignment_policy": {
                "provider_hint": "elevenlabs",
                "word_alignment_required_for_real_voiceover": True,
                "timing_uses_provider_alignment": True,
            },
            "elevenlabs_best_practice": {
                "normalize_text_for_speech": True,
                "voice_director_agent_supported": True,
                "audio_tags_are_agent_directed": True,
                "apply_audio_tags_at_chunk_level": True,
                "chunk_long_narration": True,
            },
        },
    )


def _chunk(
    index: int,
    segments: list[ScriptSegment],
    *,
    target_duration: float,
    config: dict[str, Any],
    pause_after_sec: float | None = None,
) -> VoiceoverChunk:
    spoken = "\n\n".join(
        str(segment.metadata.get("spoken_text") or segment.text).strip() for segment in segments
    )
    base_tts = "\n\n".join(
        str(segment.metadata.get("tts_text") or segment.text).strip() for segment in segments
    )
    return VoiceoverChunk(
        chunk_id=f"vo-{index:03d}",
        script_segment_ids=tuple(segment.segment_id for segment in segments),
        scene_ids=tuple(dict.fromkeys(segment.scene_id for segment in segments)),
        spoken_text=spoken,
        tts_text=base_tts,
        target_duration_sec=min(
            target_duration, sum(_segment_duration(segment) for segment in segments)
        ),
        pause_after_sec=(
            float(pause_after_sec)
            if pause_after_sec is not None
            else float(config["pause_between_chunks_sec"])
        ),
        metadata={
            "segment_count": len(segments),
            "editorial_pause": pause_after_sec is not None,
        },
    )


def _voice_director_context(
    context: PipelineContext,
    script: ScriptPlan,
    chunk_plan: VoiceoverChunkPlan,
) -> dict[str, Any]:
    return {
        "episode_id": context.episode_id,
        "title": script.title,
        "channel": {
            "name": context.settings.get("name"),
            "audience": context.settings.get("audience"),
            "tone": context.settings.get("tone"),
            "language": context.settings.get("language", "en"),
        },
        "elevenlabs_v3": elevenlabs_v3_tag_guide_for_agent(),
        "chunks": tuple(
            {
                "chunk_id": chunk.chunk_id,
                "script_segment_ids": chunk.script_segment_ids,
                "scene_ids": chunk.scene_ids,
                "spoken_text": chunk.spoken_text,
                "current_tts_text": chunk.tts_text,
                "target_duration_sec": chunk.target_duration_sec,
            }
            for chunk in chunk_plan.chunks
        ),
    }


def _apply_agent_voice_direction(
    chunk_plan: VoiceoverChunkPlan,
    *,
    intent: dict[str, Any],
    agent_result,
) -> VoiceoverChunkPlan:
    raw_chunks = intent.get("chunks")
    if not isinstance(raw_chunks, list):
        raise AgentContractError("voice_director agent chunks must be a list.")
    by_id = {
        str(item.get("chunk_id")): item
        for item in raw_chunks
        if isinstance(item, dict) and item.get("chunk_id")
    }
    missing = tuple(chunk.chunk_id for chunk in chunk_plan.chunks if chunk.chunk_id not in by_id)
    if missing:
        raise AgentContractError(f"voice_director agent missing chunk_id(s): {', '.join(missing)}.")

    directed_chunks: list[VoiceoverChunk] = []
    for chunk in chunk_plan.chunks:
        item = by_id[chunk.chunk_id]
        performed_text = _clean_performed_text(str(item.get("performed_text") or ""))
        if not _usable_performed_text(performed_text, fallback=chunk.spoken_text):
            raise AgentContractError(
                f"voice_director agent returned unusable performed_text for {chunk.chunk_id}."
            )
        tags = tuple(_extract_audio_tags(performed_text))
        directed_chunks.append(
            replace(
                chunk,
                tts_text=performed_text,
                metadata={
                    **chunk.metadata,
                    "voice_director": {
                        "source": "voice_director_agent",
                        "tags_used": tags,
                    },
                },
            )
        )

    return replace(
        chunk_plan,
        chunks=tuple(directed_chunks),
        metadata={
            **chunk_plan.metadata,
            "voice_director_used": True,
            "voice_director_trace": agent_trace_metadata(
                agent_result,
                role="voice_director",
                source="voice_director_agent",
            ),
        },
    )


def _script_with_voiceover_agent_metadata(
    script: ScriptPlan, chunk_plan: VoiceoverChunkPlan
) -> ScriptPlan:
    return replace(
        script,
        metadata={
            **script.metadata,
            "voiceover_direction": {
                **(
                    script.metadata.get("voiceover_direction")
                    if isinstance(script.metadata.get("voiceover_direction"), dict)
                    else {}
                ),
                "source": "voice_director_agent",
                "chunk_count": len(chunk_plan.chunks),
                "agent_used": True,
            },
        },
    )


def _chunk_plan_with_diagnostic(
    chunk_plan: VoiceoverChunkPlan, diagnostic: dict[str, Any]
) -> VoiceoverChunkPlan:
    return replace(
        chunk_plan,
        metadata={
            **chunk_plan.metadata,
            "voice_director_used": False,
            "agent_diagnostics": (
                *tuple(chunk_plan.metadata.get("agent_diagnostics") or ()),
                diagnostic,
            ),
        },
    )


def _script_with_voiceover_diagnostic(script: ScriptPlan, diagnostic: dict[str, Any]) -> ScriptPlan:
    return replace(
        script,
        metadata={
            **script.metadata,
            "voiceover_direction": {
                **(
                    script.metadata.get("voiceover_direction")
                    if isinstance(script.metadata.get("voiceover_direction"), dict)
                    else {}
                ),
                "source": "formatter",
                "agent_used": False,
            },
            "agent_diagnostics": (
                *tuple(script.metadata.get("agent_diagnostics") or ()),
                diagnostic,
            ),
        },
    )


def _clean_performed_text(value: str) -> str:
    lines = [" ".join(line.replace("\ufeff", "").split()) for line in value.splitlines()]
    cleaned = "\n\n".join(line for line in lines if line)
    return cleaned.strip()


def _usable_performed_text(value: str, *, fallback: str) -> bool:
    if not value.strip():
        return False
    performed_tokens = _speech_tokens(_AUDIO_TAG_RE.sub(" ", value))
    fallback_tokens = _speech_tokens(fallback)
    if not fallback_tokens:
        return bool(performed_tokens)
    return len(performed_tokens) >= max(3, int(len(fallback_tokens) * 0.55))


def _speech_tokens(value: str) -> tuple[str, ...]:
    return tuple(match.group(0).lower() for match in re.finditer(r"[a-zA-Z0-9']+", value))


def _extract_audio_tags(value: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_AUDIO_TAG_RE.findall(value)))


def _normalize_for_speech(text: str) -> str:
    value = text.strip()
    for abbreviation, replacement in _ABBREVIATIONS.items():
        value = value.replace(abbreviation, replacement)
    value = _MONEY_RE.sub(_money_replacement, value)
    value = _PERCENT_RE.sub(lambda match: f"{_number_to_words(match.group(1))} percent", value)
    value = _YEAR_RE.sub(lambda match: _year_to_words(int(match.group(1))), value)
    value = _NUMBER_RE.sub(lambda match: _number_to_words(match.group(0)), value)
    return _collapse_whitespace(value)


def _money_replacement(match: re.Match[str]) -> str:
    dollars = _number_to_words(match.group(1))
    cents = match.group(2)
    if cents:
        return f"{dollars} dollars and {_number_to_words(cents)} cents"
    return f"{dollars} dollars"


def _number_to_words(value: str) -> str:
    cleaned = value.replace(",", "")
    if "." in cleaned:
        left, right = cleaned.split(".", 1)
        return f"{_int_to_words(int(left))} point {' '.join(_ONES[int(digit)] for digit in right if digit.isdigit())}"
    return _int_to_words(int(cleaned))


def _year_to_words(year: int) -> str:
    if 2000 <= year <= 2009:
        return f"two thousand {_ONES[year - 2000]}" if year > 2000 else "two thousand"
    if 2010 <= year <= 2099:
        return f"twenty {_int_to_words(year - 2000)}"
    first = year // 100
    last = year % 100
    return (
        f"{_int_to_words(first)} {_int_to_words(last)}"
        if last
        else f"{_int_to_words(first)} hundred"
    )


def _int_to_words(number: int) -> str:
    if number < 20:
        return _ONES[number]
    if number < 100:
        tens, ones = divmod(number, 10)
        return _TENS[tens] if ones == 0 else f"{_TENS[tens]}-{_ONES[ones]}"
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        return (
            f"{_ONES[hundreds]} hundred"
            if rest == 0
            else f"{_ONES[hundreds]} hundred {_int_to_words(rest)}"
        )
    if number < 1_000_000:
        thousands, rest = divmod(number, 1000)
        return (
            f"{_int_to_words(thousands)} thousand"
            if rest == 0
            else f"{_int_to_words(thousands)} thousand {_int_to_words(rest)}"
        )
    millions, rest = divmod(number, 1_000_000)
    return (
        f"{_int_to_words(millions)} million"
        if rest == 0
        else f"{_int_to_words(millions)} million {_int_to_words(rest)}"
    )


def _segment_duration(segment: ScriptSegment) -> float:
    if segment.estimated_duration_sec is not None:
        return max(1.0, float(segment.estimated_duration_sec))
    text = str(segment.metadata.get("spoken_text") or segment.text)
    return max(3.0, len(text.split()) / 2.6)


def _float_setting(value: object, *, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return default
    return default


def _collapse_whitespace(value: str) -> str:
    return " ".join(value.replace("\ufeff", "").split())
