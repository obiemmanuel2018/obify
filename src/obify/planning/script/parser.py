from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from obify.planning.script.models import (
    ScriptDocument,
    ScriptAudioMix,
    ScriptAmbienceCue,
    ScriptMusicArc,
    ScriptScene,
    ScriptSfxCue,
    ScriptVisualClip,
)


class ScriptParseError(ValueError):
    pass


_SCENE_HEADING_RE = re.compile(r"^##\s+(?P<heading>.+?)\s*$")
_FIELD_RE = re.compile(
    r"^(?P<label>voiceover direction|voiceover tts|voiceover|visual clips|visual|ken burns|fit|transition in|audio intent|motion|music|sfx start clip(?: id)?|sfx end clip(?: id)?|sfx|sound effects?|characters?|duration)\s*:\s*(?P<value>.*)$",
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
        music_arcs=_parse_music_arcs(frontmatter),
        sfx_cues=_parse_sfx_cues(frontmatter),
        ambience_cues=_parse_ambience_cues(frontmatter),
    )


def _split_frontmatter(text: str, *, path: Path | None) -> tuple[dict[str, Any], str, int]:
    lines = text.splitlines()
    if not lines or lines[0].lstrip("\ufeff").strip() != "---":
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
                voiceover=fields["voiceover"],
                voiceover_tts=fields["voiceover_tts"],
                voiceover_direction=fields["voiceover_direction"],
                visual=fields["visual"],
                visual_clips=_parse_visual_clips(fields["visual_clips"]),
                visual_ken_burns=fields["visual_ken_burns"],
                visual_fit=fields["visual_fit"],
                transition_in=fields["transition_in"],
                audio_intent=fields["audio_intent"],
                motion=fields["motion"],
                music=fields["music"],
                sfx=fields["sfx"],
                sfx_start_clip_id=fields["sfx_start_clip_id"],
                sfx_end_clip_id=fields["sfx_end_clip_id"],
                characters=_parse_character_ids(fields["characters"]),
                duration=fields["duration"],
                metadata=metadata,
                line=line,
            )
        )
    return scenes


def _parse_scene_fields(lines: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "voiceover": None,
        "voiceover_tts": None,
        "voiceover_direction": None,
        "visual": None,
        "visual_clips": None,
        "visual_ken_burns": None,
        "visual_fit": None,
        "transition_in": None,
        "audio_intent": None,
        "motion": None,
        "music": None,
        "sfx": None,
        "sfx_start_clip_id": None,
        "sfx_end_clip_id": None,
        "characters": None,
        "duration": None,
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
        if current == "visual_clips":
            match = _FIELD_RE.match(line.strip()) if line == line.lstrip() else None
            if not match:
                buffer.append(line)
                continue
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
            continue
        buffer.append(line)
    flush()
    return fields


def _canonical_field(label: str) -> str:
    normalized = label.lower().strip()
    if normalized.startswith("sound effect"):
        return "sfx"
    if normalized.startswith("sfx start clip"):
        return "sfx_start_clip_id"
    if normalized.startswith("sfx end clip"):
        return "sfx_end_clip_id"
    if normalized == "voiceover tts":
        return "voiceover_tts"
    if normalized == "voiceover direction":
        return "voiceover_direction"
    if normalized == "visual clips":
        return "visual_clips"
    if normalized == "ken burns":
        return "visual_ken_burns"
    if normalized == "fit":
        return "visual_fit"
    if normalized == "transition in":
        return "transition_in"
    if normalized == "audio intent":
        return "audio_intent"
    if normalized == "character":
        return "characters"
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
        return f"scene_{number:02d}", title
    return f"scene_{index:02d}", heading.strip()


def _parse_music_arcs(frontmatter: dict[str, Any]) -> tuple[ScriptMusicArc, ...]:
    raw = frontmatter.get("music_arcs")
    if not isinstance(raw, list):
        return ()
    arcs: list[ScriptMusicArc] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            continue
        prompt = item.get("prompt")
        start_scene_id = item.get("start_scene_id")
        end_scene_id = item.get("end_scene_id")
        if not all(
            isinstance(value, str) and value.strip()
            for value in (prompt, start_scene_id, end_scene_id)
        ):
            continue
        arc_id = item.get("id")
        purpose = item.get("purpose")
        arcs.append(
            ScriptMusicArc(
                id=arc_id.strip() if isinstance(arc_id, str) and arc_id.strip() else f"music-arc-{index:02d}",
                prompt=prompt.strip(),
                start_scene_id=start_scene_id.strip(),
                end_scene_id=end_scene_id.strip(),
                purpose=purpose.strip() if isinstance(purpose, str) and purpose.strip() else None,
                duck_under_voiceover=bool(item.get("duck_under_voiceover", True)),
                mix=_parse_audio_mix(item.get("mix")),
            )
        )
    return tuple(arcs)


def _parse_sfx_cues(frontmatter: dict[str, Any]) -> tuple[ScriptSfxCue, ...]:
    raw = frontmatter.get("sfx_cues")
    if not isinstance(raw, list):
        return ()
    cues: list[ScriptSfxCue] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            continue
        prompt = item.get("prompt")
        start_clip_id = item.get("start_clip_id") or item.get("start_clip")
        end_clip_id = item.get("end_clip_id") or item.get("end_clip")
        if not (
            isinstance(prompt, str)
            and prompt.strip()
            and isinstance(start_clip_id, str)
            and start_clip_id.strip()
        ):
            continue
        cue_id = item.get("id")
        prompt_influence = _optional_float(item.get("prompt_influence"))
        cues.append(
            ScriptSfxCue(
                id=cue_id.strip() if isinstance(cue_id, str) and cue_id.strip() else f"sfx-{index:02d}",
                prompt=prompt.strip(),
                start_clip_id=start_clip_id.strip(),
                end_clip_id=end_clip_id.strip() if isinstance(end_clip_id, str) and end_clip_id.strip() else None,
                prompt_influence=prompt_influence,
                mix=_parse_audio_mix(item.get("mix")),
            )
        )
    return tuple(cues)


def _parse_ambience_cues(frontmatter: dict[str, Any]) -> tuple[ScriptAmbienceCue, ...]:
    raw = frontmatter.get("ambience_cues") or frontmatter.get("ambience")
    if not isinstance(raw, list):
        return ()
    cues: list[ScriptAmbienceCue] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            continue
        prompt = item.get("prompt")
        start_scene_id = item.get("start_scene_id") or item.get("scene_id")
        if not (
            isinstance(prompt, str)
            and prompt.strip()
            and isinstance(start_scene_id, str)
            and start_scene_id.strip()
        ):
            continue
        cue_id = item.get("id")
        end_scene_id = item.get("end_scene_id")
        cues.append(
            ScriptAmbienceCue(
                id=cue_id.strip() if isinstance(cue_id, str) and cue_id.strip() else f"ambience-{index:02d}",
                prompt=prompt.strip(),
                start_scene_id=start_scene_id.strip(),
                end_scene_id=end_scene_id.strip() if isinstance(end_scene_id, str) and end_scene_id.strip() else None,
                starts_before_scene_sec=max(0.0, _optional_float(item.get("starts_before_scene_sec")) or 0.0),
                ends_after_scene_sec=max(0.0, _optional_float(item.get("ends_after_scene_sec")) or 0.0),
                mix=_parse_audio_mix(item.get("mix")),
            )
        )
    return tuple(cues)


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_audio_mix(value: Any) -> ScriptAudioMix | None:
    if not isinstance(value, dict):
        return None
    role = value.get("role")
    base_gain_db = _optional_float(value.get("base_gain_db"))
    if not isinstance(role, str) or not role.strip() or base_gain_db is None:
        return None
    duck_under_voiceover = value.get("duck_under_voiceover")
    priority = value.get("priority")
    return ScriptAudioMix(
        role=role.strip(),
        base_gain_db=base_gain_db,
        duck_under_voiceover=bool(duck_under_voiceover) if duck_under_voiceover is not None else True,
        ducked_gain_db=_optional_float(value.get("ducked_gain_db")),
        fade_in_sec=max(0.0, _optional_float(value.get("fade_in_sec")) or 0.0),
        fade_out_sec=max(0.0, _optional_float(value.get("fade_out_sec")) or 0.0),
        priority=priority.strip() if isinstance(priority, str) and priority.strip() else "background",
    )


def _parse_visual_clips(
    value: str | None,
) -> tuple[ScriptVisualClip, ...]:
    if value:
        try:
            normalized = "\n".join(
                line[2:] if line.startswith("  ") else line
                for line in value.splitlines()
            )
            loaded = yaml.safe_load(normalized)
        except yaml.YAMLError as exc:
            raise ScriptParseError(f"visual clips block is invalid YAML: {exc}") from exc
        if not isinstance(loaded, list):
            raise ScriptParseError("visual clips block must be a YAML list")
        clips: list[ScriptVisualClip] = []
        for index, item in enumerate(loaded, start=1):
            if not isinstance(item, dict):
                raise ScriptParseError(f"visual clip {index} must be a YAML object")
            prompt = item.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                raise ScriptParseError(f"visual clip {index} is missing prompt")
            clip_type = item.get("type")
            duration = item.get("duration")
            ken_burns = item.get("ken_burns")
            fit = item.get("fit")
            clip_id = item.get("id") or item.get("clip_id")
            clips.append(
                ScriptVisualClip(
                    type=clip_type.strip() if isinstance(clip_type, str) and clip_type.strip() else "still",
                    prompt=prompt.strip(),
                    id=clip_id.strip() if isinstance(clip_id, str) and clip_id.strip() else None,
                    motion=item.get("motion").strip() if isinstance(item.get("motion"), str) and item.get("motion").strip() else None,
                    duration=duration.strip() if isinstance(duration, str) and duration.strip() else None,
                    anchor=item.get("anchor").strip() if isinstance(item.get("anchor"), str) and item.get("anchor").strip() else None,
                    ken_burns=ken_burns.strip() if isinstance(ken_burns, str) and ken_burns.strip() else None,
                    fit=fit.strip() if isinstance(fit, str) and fit.strip() else None,
                    shot_type=item.get("shot_type").strip() if isinstance(item.get("shot_type"), str) and item.get("shot_type").strip() else None,
                    edit=_mapping_or_none(item.get("edit")),
                    camera=_mapping_or_none(item.get("camera")),
                    grade=_mapping_or_none(item.get("grade")),
                    source_path=_optional_text(item.get("source_path")),
                    media_candidate_id=_optional_text(item.get("media_candidate_id")),
                    media_source_id=_optional_text(item.get("media_source_id")),
                    media_usage=_optional_text(item.get("media_usage")),
                    media_attribution=_optional_text(item.get("media_attribution")),
                    ideal_media_type=_optional_text(item.get("ideal_media_type")),
                    selection_reason=_optional_text(item.get("selection_reason")),
                    fallback_media_type=_optional_text(item.get("fallback_media_type")),
                    cost_priority=_optional_text(item.get("cost_priority")),
                )
            )
        return tuple(clips)
    return ()


def _mapping_or_none(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) and value else None


def _optional_text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None
