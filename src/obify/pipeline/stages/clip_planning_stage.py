from __future__ import annotations

import re
from dataclasses import dataclass
from math import ceil, floor
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, validated_intent
from obify.domain import Clip, ClipPlan, ScenePlan, ScriptSegment, TimingCue
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


DEFAULT_MAX_CLIP_DURATION_SEC = 7.0
DEFAULT_MIN_CLIP_DURATION_SEC = 2.0


@dataclass(frozen=True)
class ClipPlanningStage:
    """Split voiceover-timed scenes into production-ready visual clips."""

    agents: AgentRegistry | None = None
    name: str = "clip_planning"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.clips is not None and state.clips.clips:
            return state

        script = state.require_script()
        timing = state.require_timing()
        if not timing.cues:
            raise ValueError("ClipPlanningStage requires voiceover-backed timing cues.")

        density = _clip_density_settings(context.settings)
        scenes_by_id = {scene.scene_id: scene for scene in state.scenes}
        segments_by_id = {segment.segment_id: segment for segment in script.segments}
        clips: list[Clip] = []
        for cue_index, cue in enumerate(timing.cues, start=1):
            scene = scenes_by_id.get(cue.scene_id)
            segment = segments_by_id.get(cue.script_segment_id or "")
            clips.extend(
                _clips_from_cue(
                    cue=cue,
                    cue_index=cue_index,
                    scene=scene,
                    segment=segment,
                    agent_result=_agent_clip_intent(self.agents, cue=cue, scene=scene, segment=segment),
                    max_clip_duration_sec=density["max_clip_duration_sec"],
                    min_clip_duration_sec=density["min_clip_duration_sec"],
                )
            )

        plan = ClipPlan(
            clips=tuple(clips),
            source="voiceover_alignment",
            metadata={
                "stage": self.name,
                "timing_duration_sec": timing.duration_sec,
                "timing_cue_count": len(timing.cues),
                "clip_count": len(clips),
                "max_clip_duration_sec": density["max_clip_duration_sec"],
                "min_clip_duration_sec": density["min_clip_duration_sec"],
                "draft_asset_decision_plan": True,
                "draft_template_usage_plan": True,
            },
        )
        return state.with_clips(plan)


def _clips_from_cue(
    *,
    cue: TimingCue,
    cue_index: int,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    agent_result: dict[str, Any],
    max_clip_duration_sec: float,
    min_clip_duration_sec: float,
) -> tuple[Clip, ...]:
    chunk_plan = _narration_chunk_plan(
        cue.text or (segment.text if segment else "") or (scene.narration if scene else ""),
        duration_sec=cue.duration_sec,
        max_clip_duration_sec=max_clip_duration_sec,
        min_clip_duration_sec=min_clip_duration_sec,
    )
    chunks = tuple(item["text"] for item in chunk_plan)
    word_anchored_spans = _allocate_word_anchored_spans(cue, chunks)
    spans = word_anchored_spans or _allocate_spans(cue.start_sec, cue.end_sec, chunks)
    anchor_source = "elevenlabs_word_alignment" if word_anchored_spans else "proportional_text_allocation"
    scene_id = cue.scene_id
    metadata = _merged_direction_metadata(scene=scene, segment=segment, cue=cue)
    visual_brief_override = _clean_optional(agent_result.get("visual_brief"))
    base_motion_style = _clean_optional(agent_result.get("motion_style")) or metadata.get("motion_style") or "slow_push"
    base_template_role = _clean_optional(agent_result.get("template_role")) or _template_role(metadata, scene=scene)

    clips: list[Clip] = []
    for chunk_index, (chunk, span) in enumerate(zip(chunks, spans, strict=True), start=1):
        chunk_info = chunk_plan[chunk_index - 1]
        clip_id = f"{scene_id}-clip-{cue_index:02d}-{chunk_index:02d}"
        clip_purpose = _clip_purpose(
            chunk_index,
            len(chunks),
            narration=chunk,
            scene=scene,
            semantic_role=_clean_optional(chunk_info.get("semantic_role")),
        )
        visual_moment = _visual_moment(
            scene=scene,
            segment=segment,
            metadata=metadata,
            narration=chunk,
            clip_index=chunk_index,
            clip_count=len(chunks),
            clip_purpose=clip_purpose,
        )
        template_role = _template_role_for_clip(
            base_template_role,
            metadata=metadata,
            scene=scene,
            clip_index=chunk_index,
            clip_count=len(chunks),
            clip_purpose=clip_purpose,
        )
        kind = _clip_kind(template_role=template_role, metadata=metadata)
        motion_style = _motion_style_for_clip(
            str(base_motion_style),
            clip_purpose=clip_purpose,
            clip_index=chunk_index,
            clip_count=len(chunks),
        )
        visual_brief = visual_brief_override or _visual_brief(
            scene=scene,
            segment=segment,
            narration=chunk,
            metadata=metadata,
            visual_moment=visual_moment,
            clip_purpose=clip_purpose,
        )
        clips.append(
            Clip(
                clip_id=clip_id,
                scene_id=scene_id,
                start_sec=span[0],
                end_sec=span[1],
                kind=kind,
                narration=chunk,
                visual_brief=visual_brief,
                character_ids=_character_ids(metadata),
                template_role=template_role,
                motion_style=motion_style,
                asset_request_ids=(f"visual-{clip_id}",),
                metadata={
                    **metadata,
                    "cue_id": cue.cue_id,
                    "cue_index": cue_index,
                    "clip_index": chunk_index,
                    "clip_count_for_cue": len(chunks),
                    "clip_purpose": clip_purpose,
                    "visual_beat_role": chunk_info.get("semantic_role"),
                    "visual_beat_reason": chunk_info.get("reason"),
                    "semantic_split_source": chunk_info.get("split_source"),
                    "narration_anchor": chunk,
                    "visual_moment": visual_moment,
                    "clip_duration_sec": round(span[1] - span[0], 3),
                    "max_clip_duration_sec": max_clip_duration_sec,
                    "min_clip_duration_sec": min_clip_duration_sec,
                    "anchor_source": anchor_source,
                    "script_segment_id": cue.script_segment_id,
                    "asset_decision_requirements": {
                        "prefer_existing_media": True,
                        "prefer_cached_generation": True,
                        "generate_only_if_no_suitable_asset": True,
                    },
                    "template_usage_requirements": {
                        "template_role": template_role,
                        "respect_composition_hints": True,
                    },
                },
            )
        )
    return tuple(clips)


def _agent_clip_intent(
    agents: AgentRegistry | None,
    *,
    cue: TimingCue,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
) -> dict[str, Any]:
    if agents is None or agents.get("visual_director") is None:
        return {}
    result = agents.run(
        AgentInput(
            role="visual_director",
            task="Create timed clip-level visual direction from voiceover timing.",
            context={
                "scene_id": cue.scene_id,
                "scene_title": scene.title if scene else None,
                "scene_role": scene.role if scene else None,
                "script_segment_id": cue.script_segment_id,
                "narration": cue.text,
                "visual_anchor": (segment.metadata.get("visual_anchor") if segment else None),
                "character_ids": (segment.metadata.get("character_ids") if segment else ()),
                "start_sec": cue.start_sec,
                "end_sec": cue.end_sec,
            },
            constraints=(
                "match the spoken narration span",
                "avoid readable text in generated imagery",
                "preserve recurring character continuity",
                "respect future template composition",
            ),
        )
    )
    try:
        return validated_intent(result, role="visual_director", allow_empty=True)
    except AgentContractError:
        return {}


def _narration_chunks(
    text: str,
    *,
    duration_sec: float,
    max_clip_duration_sec: float,
    min_clip_duration_sec: float,
) -> tuple[str, ...]:
    return tuple(
        item["text"]
        for item in _narration_chunk_plan(
            text,
            duration_sec=duration_sec,
            max_clip_duration_sec=max_clip_duration_sec,
            min_clip_duration_sec=min_clip_duration_sec,
        )
    )


def _narration_chunk_plan(
    text: str,
    *,
    duration_sec: float,
    max_clip_duration_sec: float,
    min_clip_duration_sec: float,
) -> tuple[dict[str, Any], ...]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return (_chunk_item("Untitled narration span.", index=1, count=1, split_source="empty"),)
    target_count = _target_clip_count(
        duration_sec,
        max_clip_duration_sec=max_clip_duration_sec,
        min_clip_duration_sec=min_clip_duration_sec,
    )
    semantic = _semantic_chunks(cleaned, target_count=target_count)
    expanded: list[tuple[str, str]] = list(semantic)
    if not expanded:
        sentence_chunks = tuple(chunk.strip() for chunk in re.split(r"(?<=[.!?;])\s+", cleaned) if chunk.strip())
        chunks = sentence_chunks or (cleaned,)
        expanded = []
        for chunk in chunks:
            words = chunk.split()
            if len(words) <= 28:
                expanded.append((chunk, "sentence"))
                continue
            for start in range(0, len(words), 24):
                expanded.append((" ".join(words[start : start + 24]), "long_sentence"))
    if target_count < len(expanded):
        expanded = [(text, "merged_semantic") for text in _merge_evenly(tuple(text for text, _source in expanded), target_count)]
    if target_count > len(expanded):
        split = _split_semantically(cleaned, target_count)
        expanded = [(text, "semantic_even_split") for text in split]
    return tuple(
        _chunk_item(chunk, index=index, count=len(expanded), split_source=source)
        for index, (chunk, source) in enumerate(expanded, start=1)
    )


def _target_clip_count(duration_sec: float, *, max_clip_duration_sec: float, min_clip_duration_sec: float) -> int:
    duration = max(0.0, duration_sec)
    if duration <= 0:
        return 1
    minimum = max(1, ceil(duration / max_clip_duration_sec))
    maximum = max(minimum, floor(duration / min_clip_duration_sec)) if min_clip_duration_sec > 0 else minimum
    return min(maximum, minimum)


def _semantic_chunks(text: str, *, target_count: int) -> tuple[tuple[str, str], ...]:
    if target_count <= 1:
        return ((text, "single_semantic_span"),)
    candidates = _semantic_candidates(text)
    if len(candidates) >= target_count:
        return tuple((item, "semantic_phrase") for item in _merge_evenly(candidates, target_count))
    if len(candidates) > 1:
        return tuple((item, "semantic_phrase") for item in candidates)
    return ()


def _split_semantically(text: str, count: int) -> tuple[str, ...]:
    candidates = _semantic_candidates(text)
    if len(candidates) >= count:
        return _merge_evenly(candidates, count)
    return _split_evenly(text, count)


def _semantic_candidates(text: str) -> tuple[str, ...]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return ()
    pieces = [
        piece.strip(" ,;:")
        for piece in re.split(
            r"(?<=[.!?;:])\s+|\s+(?=(?:but|however|then|instead|because|so|yet|meanwhile|until|while|when|where|what|why)\b)",
            cleaned,
            flags=re.IGNORECASE,
        )
        if piece.strip(" ,;:")
    ]
    refined: list[str] = []
    for piece in pieces:
        words = piece.split()
        if len(words) <= 26:
            refined.append(piece)
            continue
        refined.extend(_split_on_commas_or_evenly(piece))
    return tuple(_merge_tiny_chunks(tuple(refined)))


def _split_on_commas_or_evenly(text: str) -> tuple[str, ...]:
    comma_chunks = tuple(chunk.strip(" ,") for chunk in re.split(r",\s+", text) if chunk.strip(" ,"))
    if len(comma_chunks) > 1 and all(len(chunk.split()) >= 4 for chunk in comma_chunks):
        return comma_chunks
    return _split_evenly(text, max(2, ceil(len(text.split()) / 20)))


def _merge_tiny_chunks(chunks: tuple[str, ...]) -> tuple[str, ...]:
    merged: list[str] = []
    pending = ""
    for chunk in chunks:
        candidate = f"{pending} {chunk}".strip() if pending else chunk
        if len(candidate.split()) < 5:
            pending = candidate
            continue
        merged.append(candidate)
        pending = ""
    if pending:
        if merged:
            merged[-1] = f"{merged[-1]} {pending}".strip()
        else:
            merged.append(pending)
    return tuple(merged)


def _chunk_item(text: str, *, index: int, count: int, split_source: str) -> dict[str, Any]:
    role, reason = _semantic_role(text, index=index, count=count)
    return {
        "text": text,
        "semantic_role": role,
        "reason": reason,
        "split_source": split_source,
    }


def _semantic_role(text: str, *, index: int, count: int) -> tuple[str, str]:
    lowered = text.lower()
    if index == 1:
        return "opening_hook", "first visual beat should earn attention quickly"
    if re.search(r"\b(but|however|yet|instead|until|except)\b", lowered):
        return "contrast_turn", "narration changes direction or reveals contradiction"
    if re.search(r"\b(according|data|study|report|record|document|source|evidence|found|showed|revealed)\b", lowered):
        return "evidence", "narration introduces proof or source material"
    if re.search(r"\b(so|because|therefore|which means|as a result|that is why)\b", lowered):
        return "consequence", "narration explains cause or consequence"
    if "?" in text or re.search(r"^\s*(why|what|how|who|where|when)\b", lowered):
        return "viewer_question", "narration asks or implies a question"
    if re.search(r"\b(no one|nothing|empty|missing|vanished|absent|silence|without)\b", lowered):
        return "absence", "narration emphasizes what is missing"
    if index == count:
        return "payoff_or_bridge", "final visual beat should land the thought or pull forward"
    return "development", "narration develops the current idea"


def _clip_density_settings(settings: dict[str, Any]) -> dict[str, float]:
    raw = settings.get("clip_planning")
    raw_settings = raw if isinstance(raw, dict) else settings
    max_duration = _float_setting(
        raw_settings.get("max_clip_duration_sec"),
        default=DEFAULT_MAX_CLIP_DURATION_SEC,
        minimum=DEFAULT_MIN_CLIP_DURATION_SEC,
        maximum=20.0,
    )
    min_duration = _float_setting(
        raw_settings.get("min_clip_duration_sec"),
        default=DEFAULT_MIN_CLIP_DURATION_SEC,
        minimum=1.0,
        maximum=max_duration,
    )
    return {
        "max_clip_duration_sec": max_duration,
        "min_clip_duration_sec": min_duration,
    }


def _allocate_spans(start_sec: float, end_sec: float, chunks: tuple[str, ...]) -> tuple[tuple[float, float], ...]:
    duration = max(0.0, end_sec - start_sec)
    if not chunks:
        return ((round(start_sec, 3), round(end_sec, 3)),)
    cursor = start_sec
    spans: list[tuple[float, float]] = []
    step = duration / len(chunks)
    for index, _chunk in enumerate(chunks, start=1):
        if index == len(chunks):
            next_cursor = end_sec
        else:
            next_cursor = start_sec + (step * index)
        spans.append((round(cursor, 3), round(next_cursor, 3)))
        cursor = next_cursor
    return tuple(spans)


def _allocate_word_anchored_spans(cue: TimingCue, chunks: tuple[str, ...]) -> tuple[tuple[float, float], ...]:
    """Anchor each visual handoff to the real ElevenLabs word timeline when present."""
    raw_words = cue.metadata.get("word_timings")
    if not isinstance(raw_words, (tuple, list)) or not raw_words:
        return ()
    words: list[tuple[float, float]] = []
    for raw_word in raw_words:
        if not isinstance(raw_word, dict):
            return ()
        try:
            start_sec = float(raw_word["start_sec"])
            end_sec = float(raw_word["end_sec"])
        except (KeyError, TypeError, ValueError):
            return ()
        if end_sec < start_sec:
            return ()
        words.append((start_sec, end_sec))
    if not words:
        return ()

    word_counts = [len(re.findall(r"[A-Za-z0-9']+", chunk)) for chunk in chunks]
    if not word_counts or sum(word_counts) > len(words):
        return ()
    cursor = 0
    spans: list[tuple[float, float]] = []
    for index, word_count in enumerate(word_counts):
        next_cursor = min(len(words), cursor + max(1, word_count))
        if next_cursor <= cursor:
            return ()
        start = cue.start_sec if index == 0 else spans[-1][1]
        end = cue.end_sec if index == len(word_counts) - 1 else words[next_cursor - 1][1]
        if end <= start:
            return ()
        spans.append((round(start, 3), round(end, 3)))
        cursor = next_cursor
    return tuple(spans)


def _split_evenly(text: str, count: int) -> tuple[str, ...]:
    words = text.split()
    if count <= 1 or len(words) <= count:
        return (text,)
    chunks: list[str] = []
    for index in range(count):
        start = round(index * len(words) / count)
        end = round((index + 1) * len(words) / count)
        selected = words[start:end] or words[start : start + 1]
        if selected:
            chunks.append(" ".join(selected))
    return tuple(chunks)


def _merge_evenly(chunks: tuple[str, ...], count: int) -> tuple[str, ...]:
    if count <= 1:
        return (" ".join(chunks),)
    if len(chunks) <= count:
        return chunks
    merged: list[str] = []
    for index in range(count):
        start = round(index * len(chunks) / count)
        end = round((index + 1) * len(chunks) / count)
        selected = chunks[start:end] or chunks[start : start + 1]
        merged.append(" ".join(selected))
    return tuple(item for item in merged if item)


def _float_setting(value: Any, *, default: float, minimum: float, maximum: float) -> float:
    if isinstance(value, (int, float)):
        candidate = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            candidate = float(value)
        except ValueError:
            return default
    else:
        return default
    return max(minimum, min(maximum, candidate))


def _merged_direction_metadata(
    *,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    cue: TimingCue,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    if scene is not None:
        metadata.update(scene.metadata)
        metadata["scene_title"] = scene.title
        metadata["scene_role"] = scene.role
        metadata["desired_template_tags"] = scene.desired_template_tags
    if segment is not None:
        metadata.update(segment.metadata)
        metadata["script_segment_kind"] = segment.kind
    metadata.update(cue.metadata)
    return metadata


def _visual_brief(
    *,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    narration: str,
    metadata: dict[str, Any],
    visual_moment: str | None = None,
    clip_purpose: str | None = None,
) -> str:
    parts = [
        f"{clip_purpose} moment" if clip_purpose else None,
        visual_moment,
        _clean_optional(metadata.get("visual_anchor")),
        _clean_optional(metadata.get("image_prompt")),
        _clean_optional(metadata.get("viewer_question")),
        _clean_optional(metadata.get("tension")),
        scene.title if scene else None,
        narration,
    ]
    if segment is not None and segment.metadata.get("source_notes"):
        parts.append(f"source context: {segment.metadata['source_notes']}")
    return ", ".join(str(part) for part in parts if part)


def _clip_purpose(
    index: int,
    count: int,
    *,
    narration: str,
    scene: ScenePlan | None,
    semantic_role: str | None = None,
) -> str:
    if semantic_role == "opening_hook":
        return "hook"
    if semantic_role == "viewer_question":
        return "question"
    if semantic_role == "contrast_turn":
        return "turn"
    if semantic_role == "evidence":
        return "evidence"
    if semantic_role == "consequence":
        return "consequence"
    if semantic_role == "absence":
        return "absence"
    if semantic_role == "payoff_or_bridge":
        return "hold"
    lowered = narration.lower()
    if index == 1 and scene is not None and scene.role == "intro":
        return "hook"
    if "?" in narration:
        return "question"
    if any(word in lowered for word in ("then", "but", "however", "instead", "suddenly")):
        return "turn"
    if any(word in lowered for word in ("no ", "nothing", "empty", "silence", "absent", "absence")):
        return "absence"
    if any(word in lowered for word in ("map", "record", "letter", "source", "document", "evidence")):
        return "evidence"
    if index == count and count > 1:
        return "hold"
    if index == 1:
        return "establish"
    return "develop"


def _visual_moment(
    *,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    metadata: dict[str, Any],
    narration: str,
    clip_index: int,
    clip_count: int,
    clip_purpose: str,
) -> str:
    candidates = _visual_moment_candidates(scene=scene, segment=segment, metadata=metadata)
    selected = candidates[min(clip_index - 1, len(candidates) - 1)] if candidates else None
    if selected:
        base = selected
    else:
        base = narration
    lower = _clean_optional(metadata.get("lower_third"))
    title = _clean_optional(metadata.get("title_card"))
    if clip_purpose == "hook" and title:
        return f"{base}; introduce the title-card mood without crowding the frame"
    if clip_purpose in {"hold", "absence"} and lower:
        return f"{base}; leave safe lower-third space for {lower}"
    if clip_purpose == "question":
        return f"{base}; frame the visual as an unresolved question"
    if clip_purpose == "turn":
        return f"{base}; make the visual change feel like a story turn"
    if clip_purpose == "evidence":
        return f"{base}; show this as proof, document, map, record, or concrete observed detail"
    if clip_purpose == "consequence":
        return f"{base}; make the cause-and-effect relationship visually clear"
    if clip_count > 1:
        return f"{base}; clip {clip_index} of {clip_count}, focused on the '{clip_purpose}' beat"
    return base


def _visual_moment_candidates(
    *,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    metadata: dict[str, Any],
) -> tuple[str, ...]:
    values: list[str] = []
    if scene is not None and scene.beats:
        values.extend(beat.description for beat in scene.beats if beat.description)
    values.extend(
        str(value)
        for value in (
            metadata.get("visual_anchor"),
            metadata.get("image_prompt"),
            segment.metadata.get("visual_anchor") if segment is not None else None,
            scene.title if scene is not None else None,
        )
        if value
    )
    moments: list[str] = []
    for value in values:
        moments.extend(_split_visual_anchor(value))
    return tuple(dict.fromkeys(item for item in moments if item))


def _split_visual_anchor(value: str) -> tuple[str, ...]:
    cleaned = " ".join(str(value).split())
    if not cleaned:
        return ()
    pieces = [
        piece.strip(" .")
        for piece in re.split(r"\s*;\s*|\s+then\s+|\s+cut to\s+|\s+dissolving into\s+|\s+beside\s+", cleaned, flags=re.IGNORECASE)
        if piece.strip(" .")
    ]
    return tuple(pieces) if len(pieces) > 1 else (cleaned,)


def _character_ids(metadata: dict[str, Any]) -> tuple[str, ...]:
    value = metadata.get("character_ids") or metadata.get("visible_characters") or ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(item) for item in value)


def _template_role(metadata: dict[str, Any], *, scene: ScenePlan | None) -> str:
    tags = tuple(str(tag) for tag in metadata.get("template_tags") or metadata.get("desired_template_tags") or ())
    if metadata.get("title_card") or (scene is not None and scene.role == "intro"):
        return "opener"
    if metadata.get("lower_third") or "lower-third" in tags:
        return "lower-third"
    if "timeline" in tags or (scene is not None and scene.role == "timeline"):
        return "timeline"
    if "quote" in tags:
        return "quote-card"
    return "narration-visual"


def _template_role_for_clip(
    base_role: str,
    *,
    metadata: dict[str, Any],
    scene: ScenePlan | None,
    clip_index: int,
    clip_count: int,
    clip_purpose: str,
) -> str:
    tags = tuple(str(tag) for tag in metadata.get("template_tags") or metadata.get("desired_template_tags") or ())
    if base_role == "opener" and clip_index == 1:
        return "opener"
    if metadata.get("lower_third") and (clip_index == clip_count or clip_purpose in {"hold", "absence"}):
        return "lower-third"
    if "timeline" in tags or (scene is not None and scene.role == "timeline"):
        return "timeline"
    if "quote" in tags:
        return "quote-card"
    return "narration-visual"


def _motion_style_for_clip(base_style: str, *, clip_purpose: str, clip_index: int, clip_count: int) -> str:
    if clip_purpose == "hook":
        return "slow_push"
    if clip_purpose == "turn":
        return "gentle_reveal"
    if clip_purpose == "evidence":
        return "documentary_scan"
    if clip_purpose == "consequence":
        return "connected_reveal"
    if clip_purpose in {"absence", "hold"}:
        return "static_hold"
    if clip_index == clip_count and clip_count > 1:
        return "slow_pull"
    return base_style


def _clip_kind(*, template_role: str | None, metadata: dict[str, Any]) -> str:
    if template_role in {"opener", "lower-third", "timeline", "quote-card"}:
        return "template"
    if metadata.get("preferred_asset_kind") == "video":
        return "video"
    return "image"


def _clean_optional(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
