from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from obify.core.models import Scene, SceneList
from obify.core.transcription import Transcription
from obify.presentation.models import (
    PresentationError,
    PresentationEventIntent,
    PresentationEventTrigger,
    ResolvedPresentationEvent,
)


DEFAULT_EVENT_DURATION_SEC = 3.0
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)*")
_TERMINATORS = (".", "?", "!")
DEFAULT_DISPLAY_POLICY = {
    "min_sec": 4.0,
    "max_sec": 9.0,
    "base_sec": 2.0,
    "words_per_sec": 3.2,
    "tail_sec": 0.8,
}
COMPONENT_DISPLAY_POLICIES = {
    "source_lower_third": {
        "min_sec": 4.0,
        "max_sec": 7.0,
        "base_sec": 2.0,
        "words_per_sec": 3.6,
        "tail_sec": 0.8,
    },
    "data_moment": {
        "min_sec": 4.0,
        "max_sec": 8.0,
        "base_sec": 2.3,
        "words_per_sec": 3.2,
        "tail_sec": 0.9,
    },
    "headline_card": {
        "min_sec": 4.0,
        "max_sec": 8.0,
        "base_sec": 2.0,
        "words_per_sec": 3.2,
        "tail_sec": 0.9,
    },
    "fact_card": {
        "min_sec": 4.0,
        "max_sec": 8.0,
        "base_sec": 2.3,
        "words_per_sec": 3.2,
        "tail_sec": 0.9,
    },
    "comparison_card": {
        "min_sec": 5.0,
        "max_sec": 10.0,
        "base_sec": 2.6,
        "words_per_sec": 3.0,
        "tail_sec": 1.0,
        "item_sec": 1.0,
    },
    "simple_chart": {
        "min_sec": 5.0,
        "max_sec": 10.0,
        "base_sec": 2.8,
        "words_per_sec": 3.0,
        "tail_sec": 1.0,
        "item_sec": 0.7,
    },
    "kinetic_quote": {
        "min_sec": 4.5,
        "max_sec": 10.0,
        "base_sec": 2.2,
        "words_per_sec": 3.0,
        "tail_sec": 1.0,
    },
    "typewritten_record": {
        "min_sec": 5.0,
        "max_sec": 12.0,
        "base_sec": 2.8,
        "words_per_sec": 2.8,
        "tail_sec": 1.2,
    },
    "evidence_split": {
        "min_sec": 6.0,
        "max_sec": 14.0,
        "base_sec": 3.0,
        "words_per_sec": 3.2,
        "tail_sec": 1.2,
        "item_sec": 1.35,
    },
    "cinematic_3d_board": {
        "min_sec": 6.0,
        "max_sec": 14.0,
        "base_sec": 3.0,
        "words_per_sec": 3.0,
        "tail_sec": 1.2,
        "item_sec": 1.4,
    },
    "transition_bridge": {
        "min_sec": 3.0,
        "max_sec": 6.0,
        "base_sec": 1.8,
        "words_per_sec": 3.6,
        "tail_sec": 0.7,
    },
    "archive_focus": {
        "min_sec": 4.0,
        "max_sec": 10.0,
        "base_sec": 2.4,
        "words_per_sec": 3.2,
        "tail_sec": 1.0,
    },
    "map_focus": {
        "min_sec": 4.0,
        "max_sec": 10.0,
        "base_sec": 2.4,
        "words_per_sec": 3.2,
        "tail_sec": 1.0,
    },
}


@dataclass(frozen=True)
class EventWindow:
    start_sec: float
    end_sec: float | None
    resolution: str


@dataclass(frozen=True)
class DisplayPlan:
    duration_sec: float
    display: dict[str, Any]
    child_timings: tuple[dict[str, Any], ...]


def resolve_presentation_events(
    intents: tuple[PresentationEventIntent, ...],
    scene_list: SceneList,
    alignments: Mapping[str, Transcription],
    *,
    fps: int | None = None,
) -> tuple[ResolvedPresentationEvent, ...]:
    """Resolve semantic presentation events into scene-local frame windows."""

    if not intents:
        return ()
    resolved_fps = _fps(scene_list, fps)
    scenes_by_id = {scene.id: scene for scene in scene_list.scenes}
    events: list[ResolvedPresentationEvent] = []
    for intent in intents:
        scene = scenes_by_id.get(intent.scene_id)
        if scene is None:
            raise PresentationError(
                f"presentation event {intent.id!r} references unknown scene: {intent.scene_id!r}"
            )
        transcription = alignments.get(scene.id)
        window = _resolve_window(intent.trigger, scene, transcription)
        events.append(_resolved_event(intent, scene, window, transcription, resolved_fps))
    return tuple(events)


def _resolved_event(
    intent: PresentationEventIntent,
    scene: Scene,
    window: EventWindow,
    transcription: Transcription | None,
    fps: int,
) -> ResolvedPresentationEvent:
    scene_frames = max(1, int(round(scene.duration_sec * fps)))
    display_plan = _display_plan(intent, window, transcription, scene.duration_sec)
    duration_sec = intent.duration_sec or display_plan.duration_sec
    duration_frames = max(1, int(round(duration_sec * fps)))
    duration_frames = min(duration_frames, scene_frames)
    from_frame = _frame_at(window.start_sec, fps)
    from_frame = max(0, min(from_frame, scene_frames - duration_frames))
    child_timings = _child_timings_in_frames(
        display_plan.child_timings,
        event_start_sec=from_frame / fps,
        event_duration_frames=duration_frames,
        fps=fps,
    )
    metadata = {
        **intent.metadata,
        "trigger": intent.trigger.to_dict(),
        "resolution": window.resolution,
        "start_sec": round(from_frame / fps, 6),
        "duration_sec": round(duration_frames / fps, 6),
    }
    if window.end_sec is not None:
        metadata["trigger_end_sec"] = round(window.end_sec, 6)
    return ResolvedPresentationEvent(
        id=intent.id,
        scene_id=intent.scene_id,
        component=intent.component,
        from_frame=from_frame,
        duration_in_frames=duration_frames,
        variant=intent.variant,
        placement=intent.placement,
        weight=intent.weight,
        props=dict(intent.props),
        display={
            **display_plan.display,
            "start_sec": round(from_frame / fps, 6),
            "duration_sec": round(duration_frames / fps, 6),
        },
        child_timings=child_timings,
        metadata=metadata,
    )


def _resolve_window(
    trigger: PresentationEventTrigger,
    scene: Scene,
    transcription: Transcription | None,
) -> EventWindow:
    if trigger.kind == "scene_start":
        return EventWindow(0.0, None, "scene_start")
    if trigger.kind == "manual":
        return EventWindow(float(trigger.start_sec or 0.0), None, "manual")
    if trigger.kind == "clip_start":
        window = _clip_start_window(trigger, scene)
        return window if window is not None else _fallback_window(scene, "fallback_clip_start")
    if transcription is None or not transcription.words:
        return _fallback_window(scene, "fallback_missing_voiceover_alignment")
    if trigger.kind == "phrase":
        window = _phrase_window(transcription, trigger.phrase or "")
        return window if window is not None else _fallback_window(scene, "fallback_phrase_not_found")
    if trigger.kind == "sentence":
        window = _sentence_window(transcription, int(trigger.sentence_index or 0), scene.duration_sec)
        return window if window is not None else _fallback_window(scene, "fallback_sentence_not_found")
    if trigger.kind == "word_range":
        window = _word_range_window(
            transcription,
            int(trigger.word_start or 0),
            int(trigger.word_end or 0),
        )
        return window if window is not None else _fallback_window(scene, "fallback_word_range_not_found")
    raise PresentationError(f"unsupported presentation event trigger: {trigger.kind!r}")


def _phrase_window(transcription: Transcription, phrase: str) -> EventWindow | None:
    phrase_tokens = _normalized_tokens(phrase)
    if not phrase_tokens:
        return None
    flat_tokens: list[tuple[str, int]] = []
    for word_index, word in enumerate(transcription.words):
        for token in _normalized_tokens(word.text):
            flat_tokens.append((token, word_index))
    if len(phrase_tokens) > len(flat_tokens):
        return None
    for start in range(len(flat_tokens) - len(phrase_tokens) + 1):
        window = [token for token, _ in flat_tokens[start : start + len(phrase_tokens)]]
        if window != phrase_tokens:
            continue
        first_word = transcription.words[flat_tokens[start][1]]
        last_word = transcription.words[flat_tokens[start + len(phrase_tokens) - 1][1]]
        return EventWindow(first_word.start, last_word.end, "voiceover_phrase")
    return None


def _sentence_window(
    transcription: Transcription,
    sentence_index: int,
    scene_duration_sec: float,
) -> EventWindow | None:
    sentences: list[tuple[float, float]] = []
    start = 0.0
    for word in transcription.words:
        if word.text and word.text[-1] in _TERMINATORS:
            sentences.append((start, word.end))
            start = word.end
    if start < scene_duration_sec and transcription.words:
        sentences.append((start, scene_duration_sec))
    if sentence_index >= len(sentences):
        return None
    start_sec, end_sec = sentences[sentence_index]
    return EventWindow(start_sec, end_sec, "voiceover_sentence")


def _word_range_window(
    transcription: Transcription,
    word_start: int,
    word_end: int,
) -> EventWindow | None:
    if word_start < 0 or word_end <= word_start or word_start >= len(transcription.words):
        return None
    end_index = min(word_end, len(transcription.words)) - 1
    return EventWindow(
        transcription.words[word_start].start,
        transcription.words[end_index].end,
        "voiceover_word_range",
    )


def _clip_start_window(trigger: PresentationEventTrigger, scene: Scene) -> EventWindow | None:
    cursor = 0.0
    for index, clip in enumerate(scene.visuals):
        matches_id = trigger.clip_id is not None and clip.id == trigger.clip_id
        matches_index = trigger.clip_id is None and trigger.clip_index == index
        if matches_id or matches_index:
            return EventWindow(cursor, None, "clip_start")
        cursor += float(clip.duration_sec or 0.0)
    return None


def _fallback_window(scene: Scene, resolution: str) -> EventWindow:
    return EventWindow(max(0.0, scene.duration_sec / 2.0), None, resolution)


def _display_plan(
    intent: PresentationEventIntent,
    window: EventWindow,
    transcription: Transcription | None,
    scene_duration_sec: float,
) -> DisplayPlan:
    policy = {**DEFAULT_DISPLAY_POLICY, **COMPONENT_DISPLAY_POLICIES.get(intent.component, {})}
    texts = _event_texts(intent.props)
    word_count = sum(len(_normalized_tokens(text)) for text in texts)
    item_count = len(_event_items(intent.props))
    spoken_sec = max(0.0, (window.end_sec or window.start_sec) - window.start_sec)
    readable_sec = float(policy["base_sec"]) + (word_count / float(policy["words_per_sec"]))
    if item_count:
        readable_sec += item_count * float(policy.get("item_sec", 0.0))
    target_sec = max(
        float(policy["min_sec"]),
        readable_sec,
        spoken_sec + float(policy["tail_sec"]),
    )
    duration_sec = min(float(policy["max_sec"]), target_sec)
    remaining_sec = max(0.001, scene_duration_sec - window.start_sec)
    duration_sec = min(duration_sec, remaining_sec)
    child_timings = _resolve_child_timings(
        intent.props,
        transcription,
        event_start_sec=window.start_sec,
        event_duration_sec=duration_sec,
    )
    return DisplayPlan(
        duration_sec=max(0.001, duration_sec),
        display={
            "policy": "readable-v1",
            "min_sec": float(policy["min_sec"]),
            "max_sec": float(policy["max_sec"]),
            "readable_sec": round(readable_sec, 6),
            "spoken_sec": round(spoken_sec, 6),
            "tail_sec": float(policy["tail_sec"]),
            "word_count": word_count,
            "item_count": item_count,
        },
        child_timings=child_timings,
    )


def _event_texts(props: Mapping[str, Any]) -> list[str]:
    texts: list[str] = []
    for key in ("title", "caption", "quote", "body", "source", "context", "date", "label", "value"):
        value = props.get(key)
        if isinstance(value, str) and value.strip():
            texts.append(value)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            texts.append(str(value))
    for item in _event_items(props):
        texts.append(item["text"])
    return texts


def _event_items(props: Mapping[str, Any]) -> list[dict[str, str]]:
    raw = props.get("items")
    if not isinstance(raw, list):
        return []
    items: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            items.append({"text": item.strip()})
            continue
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        anchor = item.get("anchor")
        entry = {"text": text.strip()}
        if isinstance(anchor, str) and anchor.strip():
            entry["anchor"] = anchor.strip()
        items.append(entry)
    return items


def _resolve_child_timings(
    props: Mapping[str, Any],
    transcription: Transcription | None,
    *,
    event_start_sec: float,
    event_duration_sec: float,
) -> tuple[dict[str, Any], ...]:
    items = _event_items(props)
    if not items:
        return ()
    timings: list[dict[str, Any]] = []
    fallback_step_sec = min(1.25, max(0.55, event_duration_sec / max(len(items) + 1, 1)))
    for index, item in enumerate(items):
        anchor = item.get("anchor")
        child_start_sec: float | None = None
        resolution = "staggered"
        if anchor and transcription is not None:
            child_window = _phrase_window(transcription, anchor)
            if child_window is not None:
                child_start_sec = max(0.0, child_window.start_sec - event_start_sec)
                resolution = "voiceover_phrase"
        if child_start_sec is None:
            child_start_sec = min(event_duration_sec, index * fallback_step_sec)
        child_start_sec = max(0.0, min(child_start_sec, max(0.0, event_duration_sec - 0.4)))
        timings.append(
            {
                "key": f"items.{index}",
                "index": index,
                "text": item["text"],
                "anchor": anchor,
                "start_sec": round(child_start_sec, 6),
                "resolution": resolution,
            }
        )
    return tuple(timings)


def _child_timings_in_frames(
    child_timings: tuple[dict[str, Any], ...],
    *,
    event_start_sec: float,
    event_duration_frames: int,
    fps: int,
) -> tuple[dict[str, Any], ...]:
    resolved: list[dict[str, Any]] = []
    for item in child_timings:
        start_sec = float(item["start_sec"])
        from_frame = max(0, min(int(round(start_sec * fps)), max(0, event_duration_frames - 1)))
        resolved.append(
            {
                **item,
                "from_frame": from_frame,
                "start_sec": round(event_start_sec + (from_frame / fps), 6),
                "local_start_sec": round(from_frame / fps, 6),
            }
        )
    return tuple(resolved)


def _frame_at(seconds: float, fps: int) -> int:
    return int(round(max(0.0, seconds) * fps))


def _fps(scene_list: SceneList, override: int | None) -> int:
    value = override if override is not None else scene_list.output.framerate
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise PresentationError("presentation event fps must be a positive integer")
    return value


def _normalized_tokens(text: str) -> list[str]:
    return [match.group(0).lower() for match in _TOKEN_RE.finditer(text)]
