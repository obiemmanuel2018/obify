from __future__ import annotations

import re

from obify.core.settings import PlanningSettings
from obify.planning.development.models import (
    AudioMix,
    DevelopedScene,
    DevelopedScript,
    MusicArc,
    StoryDevelopmentRequest,
)


_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def develop_story(
    request: StoryDevelopmentRequest,
    settings: PlanningSettings | None = None,
) -> DevelopedScript:
    """Create an Obify-ready draft script from a raw story.

    This deterministic developer is intentionally conservative. The agent phase
    can replace this while keeping the same renderer and validation contract.
    """
    chunks = _story_chunks(request.body)
    budgets = (settings or PlanningSettings()).development.budgets
    motion_indexes = _selected_indexes(
        len(chunks),
        budgets.motion_scenes.count,
        budgets.motion_scenes.strategy,
    )
    music_indexes = _selected_indexes(
        len(chunks),
        budgets.music_tracks.count,
        budgets.music_tracks.strategy,
    )
    sfx_indexes = _selected_indexes(
        len(chunks),
        budgets.sfx_cues.count,
        budgets.sfx_cues.strategy,
    )
    music_arcs = _music_arcs(chunks, music_indexes)
    scenes = tuple(
        DevelopedScene(
            id=f"scene_{index:02d}",
            title=_scene_title(chunk, index),
            voiceover=chunk,
            audio_intent="voiceover_led",
            voiceover_direction=_voiceover_direction(index, len(chunks)),
            visual=_visual_direction(chunk, request),
            motion=_motion_direction(index, len(chunks)) if index in motion_indexes else None,
            sfx=_sfx_direction(chunk) if index in sfx_indexes else None,
            duration=_duration_hint(chunk),
        )
        for index, chunk in enumerate(chunks, start=1)
    )
    title = request.title or request.path.stem.replace("-", " ").replace("_", " ").title()
    frontmatter = {
        "title": title,
        "source": request.path.name,
        "development_stage": "draft",
        "development_method": "deterministic",
    }
    for key, value in (
        ("target_duration", request.target_duration),
        ("tone", request.tone),
        ("visual_style", request.visual_style),
        ("audience", request.audience),
    ):
        if value:
            frontmatter[key] = value
    if request.constraints:
        frontmatter["constraints"] = list(request.constraints)
    return DevelopedScript(
        title=title,
        scenes=scenes,
        frontmatter=frontmatter,
        notes=("Review scene pacing, character locks, music, and SFX before generation.",),
        music_arcs=music_arcs,
    )


def _story_chunks(body: str) -> list[str]:
    paragraphs = [paragraph.strip() for paragraph in re.split(r"\n\s*\n", body) if paragraph.strip()]
    chunks: list[str] = []
    for paragraph in paragraphs:
        sentences = [sentence.strip() for sentence in _SENTENCE_RE.split(paragraph) if sentence.strip()]
        buffer: list[str] = []
        words = 0
        for sentence in sentences:
            sentence_words = len(sentence.split())
            if buffer and words + sentence_words > 38:
                chunks.append(" ".join(buffer))
                buffer = []
                words = 0
            buffer.append(sentence)
            words += sentence_words
        if buffer:
            chunks.append(" ".join(buffer))
    return chunks or [body.strip()]


def _scene_title(text: str, index: int) -> str:
    words = re.findall(r"[A-Za-z0-9']+", text)
    title_words = words[:6] or [f"Scene {index:02d}"]
    return " ".join(word.capitalize() for word in title_words)


def _visual_direction(text: str, request: StoryDevelopmentRequest) -> str:
    style = request.visual_style or "cinematic documentary realism"
    subject = text.replace("\n", " ").strip()
    if len(subject) > 180:
        subject = subject[:177].rstrip() + "..."
    return f"{style}. Visualize this story beat with strong character continuity and clear historical atmosphere: {subject}"


def _voiceover_direction(index: int, scene_count: int) -> str:
    if scene_count == 1:
        return "tone: intimate, reflective"
    if index == 1:
        return "tone: serious, intimate\npause after first sentence: 0.6s"
    if index == scene_count:
        return "tone: reflective, resolved\npause after first sentence: 0.8s"
    return "tone: thoughtful, restrained"


def _motion_direction(index: int, scene_count: int) -> str | None:
    return "Subtle cinematic push-in with restrained environmental movement."


def _music_direction() -> str:
    return "Quiet cinematic bed, restrained and reflective."


def _sfx_direction(text: str) -> str | None:
    lowered = text.lower()
    cues = {
        "door": "Soft door movement and room tone.",
        "water": "Subtle water ambience.",
        "fire": "Low fire crackle.",
        "crowd": "Distant crowd murmur.",
        "wind": "Soft wind ambience.",
        "night": "Sparse night ambience.",
    }
    for key, value in cues.items():
        if key in lowered:
            return value
    return None


def _duration_hint(text: str) -> str:
    words = len(text.split())
    seconds = max(6, min(15, round(words / 2.4)))
    return f"{seconds}s"


def _music_arcs(chunks: list[str], indexes: set[int]) -> tuple[MusicArc, ...]:
    if not chunks or not indexes:
        return ()
    ordered = sorted(indexes)
    groups: list[list[int]] = [[ordered[0]]]
    for index in ordered[1:]:
        if index == groups[-1][-1] + 1:
            groups[-1].append(index)
        else:
            groups.append([index])
    arcs: list[MusicArc] = []
    for arc_index, group in enumerate(groups, start=1):
        arcs.append(
            MusicArc(
                id=f"music-arc-{arc_index:02d}",
                prompt=_music_direction(),
                start_scene_id=f"scene_{group[0]:02d}",
                end_scene_id=f"scene_{group[-1]:02d}",
                purpose="Carry the emotional bed across adjacent story beats.",
                duck_under_voiceover=True,
                mix=AudioMix(
                    role="score",
                    base_gain_db=-8.0,
                    duck_under_voiceover=True,
                    ducked_gain_db=-22.0,
                    fade_in_sec=1.5,
                    fade_out_sec=2.0,
                    priority="background",
                ),
            )
        )
    return tuple(arcs)


def _selected_indexes(scene_count: int, count: int, strategy: str) -> set[int]:
    if count < 0 and strategy != "none":
        return set(range(1, scene_count + 1))
    count = min(max(count, 0), scene_count)
    if count == 0 or strategy == "none":
        return set()
    if strategy in {"motion_first", "scene_specific"}:
        return set(range(1, count + 1))
    if strategy == "motion_last":
        return set(range(scene_count - count + 1, scene_count + 1))
    if strategy == "evenly_spaced":
        if count == 1:
            return {1}
        return {
            round(1 + step * (scene_count - 1) / (count - 1))
            for step in range(count)
        }
    if strategy in {"hook_and_turning_points", "highest_impact", "reusable_beds", "story_beats_only"}:
        preferred = [1, scene_count, max(1, round(scene_count * 0.35)), max(1, round(scene_count * 0.7))]
        selected: list[int] = []
        for index in preferred + list(range(1, scene_count + 1)):
            if index not in selected:
                selected.append(index)
            if len(selected) == count:
                break
        return set(selected)
    return set(range(1, count + 1))
