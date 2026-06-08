from __future__ import annotations

from pathlib import Path

from obify.core.story_sections import research_story_context
from obify.research.models import ResearchRequest
from obify.research.modes import discovery_enabled


_MAX_STORY_CONTEXT_CHARS = 12000


def story_context(request: ResearchRequest) -> str | None:
    if discovery_enabled(request):
        return None
    metadata_context = _metadata_story_context(request)
    if metadata_context:
        return metadata_context
    try:
        text = Path(request.content_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    text = _strip_frontmatter(text).strip()
    if not text:
        return None
    sectioned = research_story_context(text)
    if sectioned:
        text = sectioned
    if len(text) <= _MAX_STORY_CONTEXT_CHARS:
        return text
    return f"{text[:_MAX_STORY_CONTEXT_CHARS].rstrip()}\n\n[Story brief truncated.]"


def _metadata_story_context(request: ResearchRequest) -> str | None:
    parts = []
    for key, label in (
        ("research_brief", "Research brief"),
        ("source_material", "Source material"),
    ):
        value = request.metadata.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(f"{label}:\n{value.strip()}")
    text = "\n\n".join(parts).strip()
    if not text:
        return None
    if len(text) <= _MAX_STORY_CONTEXT_CHARS:
        return text
    return f"{text[:_MAX_STORY_CONTEXT_CHARS].rstrip()}\n\n[Research context truncated.]"


def _strip_frontmatter(text: str) -> str:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return text
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return "\n".join(lines[index + 1 :])
    return text
