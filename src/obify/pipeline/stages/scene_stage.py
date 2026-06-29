from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.domain import SceneBeat, ScenePlan, ScriptSegment
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


@dataclass(frozen=True)
class SceneStage:
    """Turn script segments into scene plans and visual beats."""

    name: str = "scene"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.scenes:
            return state

        script = state.require_script()
        scenes = tuple(
            _scene_from_segment(
                segment,
                index,
                len(script.segments),
                visual_source=_visual_source_for_segment(context, segment=segment, index=index),
            )
            for index, segment in enumerate(script.segments)
        )
        return state.with_scenes(scenes)


def _scene_from_segment(
    segment: ScriptSegment,
    index: int,
    total: int,
    *,
    visual_source: dict[str, Any] | None = None,
) -> ScenePlan:
    role = "intro" if index == 0 else "outro" if index == total - 1 and total > 1 else "body"
    beat_metadata = {**_script_direction_metadata(segment), **dict(visual_source or {})}
    title = _title_from_text(segment.text, fallback=f"Scene {index + 1}")
    return ScenePlan(
        scene_id=segment.scene_id,
        title=title,
        narration=segment.text,
        role=role,
        beats=_beats_from_segment(segment, scene_index=index, role=role, metadata=beat_metadata),
        estimated_duration_sec=segment.estimated_duration_sec,
        script_segment_ids=(segment.segment_id,),
        desired_template_tags=_template_tags_for_segment(segment, role=role),
        metadata={
            key: segment.metadata[key]
            for key in (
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
                "retention_role",
                "viewer_question",
                "tension",
                "transition_hook",
                "retention_devices",
            )
            if key in segment.metadata
        },
    )


def _beats_from_segment(
    segment: ScriptSegment,
    *,
    scene_index: int,
    role: str,
    metadata: dict[str, Any],
) -> tuple[SceneBeat, ...]:
    beat_count = _target_scene_beat_count(segment)
    descriptions = _beat_descriptions(segment, beat_count=beat_count)
    return tuple(
        SceneBeat(
            beat_id=f"beat-{scene_index + 1:03d}-{index:03d}",
            purpose=_beat_purpose(index=index, total=beat_count, role=role),
            description=description,
            kind=_beat_kind_from_visual_source(metadata),
            script_segment_id=segment.segment_id,
            metadata={
                **metadata,
                "scene_beat_index": index,
                "scene_beat_count": beat_count,
                "scene_beat_source": "script_sentence_rhythm",
            },
        )
        for index, description in enumerate(descriptions, start=1)
    )


def _target_scene_beat_count(segment: ScriptSegment) -> int:
    duration = float(segment.estimated_duration_sec or 0.0)
    if duration >= 42:
        return 4
    if duration >= 26:
        return 3
    if duration >= 14:
        return 2
    return 1


def _beat_descriptions(segment: ScriptSegment, *, beat_count: int) -> tuple[str, ...]:
    visual_anchor = str(segment.metadata.get("visual_anchor") or "").strip()
    sentences = _sentences(segment.text)
    if beat_count <= 1:
        return (visual_anchor or segment.text,)
    chunks = _sentence_chunks(sentences, count=beat_count)
    descriptions: list[str] = []
    for index, chunk in enumerate(chunks, start=1):
        focus = " ".join(chunk).strip()
        if visual_anchor and index == 1:
            descriptions.append(f"{visual_anchor} Narration focus: {focus}")
        elif focus:
            descriptions.append(focus)
        else:
            descriptions.append(visual_anchor or segment.text)
    while len(descriptions) < beat_count:
        descriptions.append(visual_anchor or segment.text)
    return tuple(descriptions[:beat_count])


def _sentence_chunks(sentences: tuple[str, ...], *, count: int) -> tuple[tuple[str, ...], ...]:
    if not sentences:
        return tuple(((),) for _ in range(count))
    chunks: list[list[str]] = [[] for _ in range(count)]
    for index, sentence in enumerate(sentences):
        bucket = min(count - 1, int(index * count / max(1, len(sentences))))
        chunks[bucket].append(sentence)
    return tuple(tuple(chunk) for chunk in chunks)


def _sentences(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part.strip())


def _beat_purpose(*, index: int, total: int, role: str) -> str:
    if index == 1:
        return "establish" if role == "intro" else "setup"
    if index == total:
        return "payoff" if role == "outro" else "transition"
    return "develop evidence"


def _script_direction_metadata(segment: ScriptSegment) -> dict[str, Any]:
    return {
        key: segment.metadata[key]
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
            "retention_role",
            "viewer_question",
            "tension",
            "transition_hook",
            "retention_devices",
        )
        if key in segment.metadata
    }


def _template_tags_for_segment(segment: ScriptSegment, *, role: str) -> tuple[str, ...]:
    tags = segment.metadata.get("template_tags")
    if isinstance(tags, str) and tags.strip():
        return (tags.strip(),)
    if isinstance(tags, (list, tuple)):
        return tuple(str(tag).strip() for tag in tags if str(tag).strip())
    return ("documentary",) if role == "intro" else ()


def _visual_source_for_segment(
    context: PipelineContext,
    *,
    segment: ScriptSegment,
    index: int,
) -> dict[str, Any] | None:
    settings = context.settings
    visual_sources = settings.get("visual_sources")
    if visual_sources is None:
        visual_sources = settings.get("media_sources")

    source = _lookup_visual_source(visual_sources, segment=segment, index=index)
    if source is None and _inherit_channel_existing_assets(settings):
        source = _select_existing_media(context, segment=segment)
    if source is None:
        return None
    if isinstance(source, str) and source.strip():
        return {"source_path": source.strip(), "source": "settings.visual_sources"}
    if isinstance(source, dict):
        normalized = {
            key: value
            for key, value in source.items()
            if key
            not in {
                "scene_id",
                "segment_id",
                "index",
                "scene_index",
            }
        }
        if any(key in normalized for key in ("source_path", "local_path", "image_path", "video_path")):
            normalized.setdefault("source", "settings.visual_sources")
            return normalized
    return None


def _inherit_channel_existing_assets(settings: dict[str, Any]) -> bool:
    inputs = settings.get("inputs")
    if isinstance(inputs, dict):
        return inputs.get("inherit_channel_existing_assets") is True
    return settings.get("inherit_channel_existing_assets") is True


def _select_existing_media(context: PipelineContext, *, segment: ScriptSegment) -> dict[str, Any] | None:
    candidates = _media_candidates(context.project.root)
    scored = [
        (candidate, _media_match_score(candidate, segment))
        for candidate in candidates
    ]
    positive = [(candidate, score) for candidate, score in scored if score > 0]
    if positive:
        candidate, score = max(positive, key=lambda item: (item[1], -item[0]["priority"], item[0]["path"].name))
        return _media_source_metadata(candidate, score=score, reason="filename_text_overlap")
    return None


def _media_candidates(project_root: Path) -> tuple[dict[str, Any], ...]:
    channel_root = _channel_root_for_project(project_root)
    roots: list[tuple[str, int, Path]] = [
        ("episode", 0, project_root / "assets" / "stills"),
        ("episode", 0, project_root / "assets" / "video"),
    ]
    if channel_root is not None:
        roots.extend(
            (
                ("channel", 1, channel_root / "assets" / "stills"),
                ("channel", 1, channel_root / "assets" / "video"),
            )
        )
    candidates: list[dict[str, Any]] = []
    for scope, priority, root in roots:
        if not root.exists():
            continue
        for path in sorted(item for item in root.rglob("*") if item.is_file()):
            kind = _media_kind_from_path(path)
            if kind is None:
                continue
            candidates.append({"path": path, "kind": kind, "scope": scope, "priority": priority})
    return tuple(candidates)


def _channel_root_for_project(project_root: Path) -> Path | None:
    return project_root.parent.parent if project_root.parent.name == "videos" else None


def _media_kind_from_path(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        return "image"
    if suffix in {".mp4", ".mov", ".mkv", ".webm"}:
        return "video"
    return None


def _media_match_score(candidate: dict[str, Any], segment: ScriptSegment) -> int:
    media_words = _tokens(candidate["path"].stem)
    text_words = _tokens(segment.text)
    return len(media_words & text_words)


def _tokens(value: str) -> set[str]:
    stop_words = {
        "a",
        "an",
        "and",
        "as",
        "by",
        "for",
        "in",
        "of",
        "on",
        "scene",
        "the",
        "to",
        "with",
    }
    return {
        token
        for token in re.findall(r"[a-z0-9]+", value.lower())
        if len(token) > 2 and token not in stop_words
    }


def _media_source_metadata(candidate: dict[str, Any], *, score: int, reason: str) -> dict[str, Any]:
    return {
        "source_path": candidate["path"].as_posix(),
        "kind": candidate["kind"],
        "source": "media_library",
        "selected_existing_media": True,
        "media_library_scope": candidate["scope"],
        "media_library_match_score": score,
        "media_library_match_reason": reason,
    }


def _lookup_visual_source(
    visual_sources: Any,
    *,
    segment: ScriptSegment,
    index: int,
) -> Any:
    if isinstance(visual_sources, (list, tuple)):
        if index < len(visual_sources):
            return visual_sources[index]
        return None
    if not isinstance(visual_sources, dict):
        return None

    for key in (segment.scene_id, segment.segment_id, str(index + 1), index + 1, str(index), index):
        if key in visual_sources:
            return visual_sources[key]
    return None


def _beat_kind_from_visual_source(metadata: dict[str, Any]) -> str:
    explicit = metadata.get("kind") or metadata.get("type") or metadata.get("media_type")
    if isinstance(explicit, str) and explicit.strip().lower() in {"video", "broll"}:
        return "video"
    if isinstance(metadata.get("video_path"), str):
        return "video"
    source_path = metadata.get("source_path") or metadata.get("local_path")
    if isinstance(source_path, str) and source_path.strip().lower().endswith((".mp4", ".mov", ".mkv", ".webm")):
        return "video"
    return "image"


def _title_from_text(text: str, fallback: str) -> str:
    words = text.split()
    if not words:
        return fallback
    return " ".join(words[:6]).rstrip(".,;:")
