from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from obify.planning.script.models import ScriptDocument, ScriptScene


class ScriptParseError(ValueError):
    pass


_SCENE_HEADING_RE = re.compile(r"^##\s+(?P<heading>.+?)\s*$")
_FIELD_RE = re.compile(
    r"^(?P<label>voiceover direction|voiceover|visual|motion|music|sfx|sound effects?|characters?|duration|notes?)\s*:\s*(?P<value>.*)$",
    re.IGNORECASE,
)
_SCENE_NUMBER_RE = re.compile(
    r"^(?:scene\s*)?(?P<num>\d+)(?:\s*[:.-]\s*|\s+[-–—]\s+)?(?P<title>.*)$",
    re.IGNORECASE,
)


def parse_script_file(path: Path) -> ScriptDocument:
    path = Path(path)
    if not path.exists():
        raise ScriptParseError(f"script not found: {path}")
    return parse_script(path.read_text(encoding="utf-8"), path=path)


def parse_script(text: str, *, path: Path | None = None) -> ScriptDocument:
    frontmatter, body, body_start_line = _split_frontmatter(text, path=path)
    title = _document_title(frontmatter, body)
    scenes = _parse_scenes(body, body_start_line=body_start_line)
    return ScriptDocument(
        path=path,
        frontmatter=frontmatter,
        title=title,
        scenes=tuple(scenes),
    )


def _split_frontmatter(text: str, *, path: Path | None) -> tuple[dict[str, Any], str, int]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text, 1
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            raw = "\n".join(lines[1:index])
            try:
                parsed = yaml.safe_load(raw) or {}
            except yaml.YAMLError as exc:
                prefix = f"{path}: " if path else ""
                raise ScriptParseError(f"{prefix}frontmatter is invalid YAML: {exc}") from exc
            if not isinstance(parsed, dict):
                prefix = f"{path}: " if path else ""
                raise ScriptParseError(f"{prefix}frontmatter must be a YAML mapping")
            return parsed, "\n".join(lines[index + 1 :]), index + 2
    prefix = f"{path}: " if path else ""
    raise ScriptParseError(f"{prefix}frontmatter starts with --- but has no closing ---")


def _document_title(frontmatter: dict[str, Any], body: str) -> str | None:
    raw_title = frontmatter.get("title")
    if isinstance(raw_title, str) and raw_title.strip():
        return raw_title.strip()
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            return stripped[2:].strip() or None
    return None


def _parse_scenes(body: str, *, body_start_line: int) -> list[ScriptScene]:
    body_lines = body.splitlines()
    headings: list[tuple[int, str]] = []
    for offset, line in enumerate(body_lines):
        match = _SCENE_HEADING_RE.match(line)
        if match:
            headings.append((offset, match.group("heading").strip()))

    scenes: list[ScriptScene] = []
    for scene_index, (start, heading) in enumerate(headings, start=1):
        end = headings[scene_index][0] if scene_index < len(headings) else len(body_lines)
        section_lines = body_lines[start + 1 : end]
        fields = _parse_scene_fields(section_lines)
        scene_id, title = _scene_identity(heading, scene_index)
        line = body_start_line + start
        metadata = dict(fields["metadata"])
        if fields["duration"] and "duration" not in metadata:
            metadata["duration"] = fields["duration"]
        scenes.append(
            ScriptScene(
                id=scene_id,
                title=title,
                heading=heading,
                voiceover=fields["voiceover"] or "",
                voiceover_direction=fields["voiceover_direction"],
                visual=fields["visual"],
                motion=fields["motion"],
                music=fields["music"],
                sfx=fields["sfx"],
                characters=_parse_character_ids(fields["characters"]),
                duration=fields["duration"],
                notes=fields["notes"],
                metadata=metadata,
                line=line,
            )
        )
    return scenes


def _parse_scene_fields(lines: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "voiceover": None,
        "voiceover_direction": None,
        "visual": None,
        "motion": None,
        "music": None,
        "sfx": None,
        "characters": None,
        "duration": None,
        "notes": None,
        "metadata": {},
    }
    current: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer, current
        if current is None:
            buffer = []
            return
        value = _clean_block(buffer)
        if current == "duration":
            if value:
                fields["duration"] = value
        elif current in fields and value:
            fields[current] = value
        current = None
        buffer = []

    for line in lines:
        match = _FIELD_RE.match(line.strip())
        if match:
            flush()
            label = _canonical_field(match.group("label"))
            value = match.group("value").strip()
            if label == "duration" and value:
                fields["duration"] = value
                current = None
                buffer = []
            else:
                current = label
                buffer = [value] if value else []
            continue
        if current is None:
            key_value = _inline_metadata(line)
            if key_value is not None:
                key, value = key_value
                fields["metadata"][key] = value
            elif line.strip():
                current = "notes"
                buffer = [line]
            continue
        buffer.append(line)
    flush()
    return fields


def _canonical_field(label: str) -> str:
    normalized = label.lower().strip()
    if normalized.startswith("sound effect"):
        return "sfx"
    if normalized == "voiceover direction":
        return "voiceover_direction"
    if normalized == "character":
        return "characters"
    if normalized == "note":
        return "notes"
    return normalized


def _inline_metadata(line: str) -> tuple[str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    match = _FIELD_RE.match(stripped)
    if match:
        return None
    if ":" not in stripped:
        return None
    key, value = stripped.split(":", 1)
    key = key.strip().lower().replace(" ", "_")
    value = value.strip()
    if not key or not value:
        return None
    return key, value


def _clean_block(lines: list[str]) -> str:
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(line.rstrip() for line in lines).strip()


def _parse_character_ids(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(part.strip() for part in value.split(",") if part.strip())


def _scene_identity(heading: str, index: int) -> tuple[str, str]:
    normalized = heading.strip()
    if normalized.lower().startswith("scene "):
        normalized = normalized[6:].strip()
    match = _SCENE_NUMBER_RE.match(normalized)
    if match:
        number = int(match.group("num"))
        title = match.group("title").strip(" :-–—") or f"Scene {number:02d}"
        return f"scene-{number:02d}", title
    return f"scene-{index:02d}", heading.strip()
