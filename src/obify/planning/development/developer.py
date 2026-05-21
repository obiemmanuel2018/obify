from __future__ import annotations

import re

from obify.planning.development.models import (
    DevelopedScene,
    DevelopedScript,
    StoryDevelopmentRequest,
)


_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def develop_story(request: StoryDevelopmentRequest) -> DevelopedScript:
    """Create an Obify-ready draft script from a raw story.

    This deterministic developer is intentionally conservative. The agent phase
    can replace this while keeping the same renderer and validation contract.
    """
    chunks = _story_chunks(request.body)
    scenes = tuple(
        DevelopedScene(
            id=f"scene-{index:02d}",
            title=_scene_title(chunk, index),
            voiceover=chunk,
            voiceover_direction=_voiceover_direction(index, len(chunks)),
            visual=_visual_direction(chunk, request),
            motion=_motion_direction(index, len(chunks)),
            music=_music_direction(index),
            sfx=_sfx_direction(chunk),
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
    if scene_count == 1 or index in (1, scene_count) or index % 3 == 0:
        return "Subtle cinematic push-in with restrained environmental movement."
    return None


def _music_direction(index: int) -> str | None:
    if index == 1:
        return "Quiet cinematic bed, restrained and reflective."
    return None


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
