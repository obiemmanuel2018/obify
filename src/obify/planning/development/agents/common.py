from __future__ import annotations

import re
from typing import Any

from obify.planning.development.pipeline.context import DevelopmentChainContext, artifact_data

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def story_chunks(body: str) -> list[str]:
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


def scene_title(text: str, index: int) -> str:
    words = re.findall(r"[A-Za-z0-9']+", text)
    title_words = words[:6] or [f"Scene {index:02d}"]
    return " ".join(word.capitalize() for word in title_words)


def artifact(context: DevelopmentChainContext, stage: str) -> dict[str, Any]:
    return artifact_data(context, stage)


def scenes(context: DevelopmentChainContext) -> list[dict[str, Any]]:
    data = artifact(context, "scene_writer")
    items = data.get("scenes")
    return items if isinstance(items, list) else []


def optional_string(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None

