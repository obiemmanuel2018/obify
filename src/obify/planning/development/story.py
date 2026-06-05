from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml


class StoryParseError(ValueError):
    pass


from obify.editorial.profiles import default_profile_registry
from obify.planning.development.models import StoryDevelopmentRequest


def parse_story_file(path: Path) -> StoryDevelopmentRequest:
    path = Path(path)
    if not path.exists():
        raise StoryParseError(f"story not found: {path}")
    if not path.is_file():
        raise StoryParseError(f"story path is not a file: {path}")
    return parse_story(path.read_text(encoding="utf-8"), path=path)


def parse_story(text: str, *, path: Path) -> StoryDevelopmentRequest:
    frontmatter, body = _split_frontmatter(text, path=path)
    body = body.strip()
    if not body:
        raise StoryParseError("story body is empty")
    title = _story_title(frontmatter, body)
    content_mode = _optional_string(frontmatter, "content_mode") or "documentary"
    format_profile = (
        _optional_string(frontmatter, "format_profile") or "long_form_narrative"
    )
    default_profile_registry().content(content_mode)
    default_profile_registry().format(format_profile)
    return StoryDevelopmentRequest(
        path=path,
        frontmatter=frontmatter,
        title=title,
        body=_strip_document_title(body),
        target_duration=_optional_string(frontmatter, "target_duration")
        or _optional_string(frontmatter, "duration"),
        tone=_optional_string(frontmatter, "tone"),
        visual_style=_optional_string(frontmatter, "visual_style")
        or _optional_string(frontmatter, "style"),
        audience=_optional_string(frontmatter, "audience"),
        constraints=_string_list(frontmatter.get("constraints")),
        content_mode=content_mode,
        format_profile=format_profile,
        character_policy=_optional_string(frontmatter, "character_policy"),
        topic=_optional_string(frontmatter, "topic"),
        source_material=_optional_string(frontmatter, "source_material"),
        reporting_cutoff=_optional_string(frontmatter, "reporting_cutoff"),
        metadata=_mapping(frontmatter.get("metadata")),
        research_dossier=_optional_mapping(frontmatter.get("research_dossier")),
        media_approvals=_optional_mapping(frontmatter.get("media_approvals")),
    )


def _split_frontmatter(text: str, *, path: Path) -> tuple[dict[str, Any], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            raw = "\n".join(lines[1:index])
            try:
                parsed = yaml.safe_load(raw) or {}
            except yaml.YAMLError as exc:
                raise StoryParseError(f"{path}: frontmatter is invalid YAML: {exc}") from exc
            if not isinstance(parsed, dict):
                raise StoryParseError(f"{path}: frontmatter must be a YAML mapping")
            return parsed, "\n".join(lines[index + 1 :])
    raise StoryParseError(f"{path}: frontmatter starts with --- but has no closing ---")


def _story_title(frontmatter: dict[str, Any], body: str) -> str | None:
    raw = frontmatter.get("title")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            return stripped[2:].strip() or None
    return None


def _strip_document_title(body: str) -> str:
    lines = body.splitlines()
    if lines and lines[0].strip().startswith("# ") and not lines[0].strip().startswith("## "):
        return "\n".join(lines[1:]).strip()
    return body


def _optional_string(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return None


def _string_list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(part.strip() for part in value.splitlines() if part.strip())
    if isinstance(value, list):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return (str(value).strip(),) if str(value).strip() else ()


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _optional_mapping(value: Any) -> dict[str, Any] | None:
    return dict(value) if isinstance(value, dict) else None
