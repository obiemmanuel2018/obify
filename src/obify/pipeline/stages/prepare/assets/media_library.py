from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from obify.domain import AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from obify.storage import ChannelRef
from .budget import _first_present


def _resolve_project_path(context: PipelineContext, value: str) -> Path:
    candidate = Path(value)
    return candidate if candidate.is_absolute() else context.project.root / candidate

def _approved_media_entries(settings: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    raw = settings.get("approved_media") or settings.get("media_library") or ()
    if isinstance(raw, dict):
        candidates = raw.get("items") or raw.get("assets") or ()
    else:
        candidates = raw
    if not isinstance(candidates, (list, tuple)):
        return ()
    return tuple(item for item in candidates if isinstance(item, dict) and item.get("source_path"))


def is_approved_local_media_source(context: PipelineContext, source_path: str) -> bool:
    """Return whether a storyboard-selected import is already approved and local."""
    candidate = _resolve_project_path(context, source_path)
    if not candidate.exists() or not candidate.is_file():
        return False
    resolved = candidate.resolve()
    for item in _approved_media_entries(context.settings):
        if _resolve_project_path(context, str(item["source_path"])).resolve() == resolved:
            return True
    if _media_library_scan_enabled(context.settings):
        return any(item["path"].resolve() == resolved for item in _media_library_candidates(context.project.root))
    return False

def _matching_approved_media(
    context: PipelineContext,
    request: AssetRequest,
    approved_media: tuple[dict[str, Any], ...],
) -> dict[str, Any] | None:
    scored: list[tuple[dict[str, Any], int]] = []
    for item in approved_media:
        if item.get("kind") not in {None, request.kind}:
            continue
        if not _asset_metadata_compatible(item, request):
            continue
        source = _resolve_project_path(context, str(item["source_path"]))
        if not source.exists():
            continue
        scene_id = item.get("scene_id")
        clip_id = item.get("clip_id")
        request_clip_id = request.metadata.get("clip_id")
        if scene_id is not None and scene_id != request.scene_id:
            continue
        if clip_id is not None and clip_id != request_clip_id:
            continue
        score = _approved_media_match_score(item, source=source, request=request)
        if scene_id == request.scene_id:
            score += 100
        if clip_id is not None and clip_id == request_clip_id:
            score += 100
        if score > 0 or scene_id is not None or clip_id is not None:
            scored.append(({**item, "source_path": source.as_posix()}, score))
    if not scored:
        return None
    return max(scored, key=lambda entry: (entry[1], _approved_media_priority(entry[0]), str(entry[0]["source_path"])))[0]

def _approved_media_match_score(item: dict[str, Any], *, source: Path, request: AssetRequest) -> int:
    media_words = _tokens(
        " ".join(
            str(value)
            for value in (
                source.stem,
                item.get("title"),
                item.get("description"),
                item.get("tags"),
                item.get("character_ids"),
                item.get("visual_beat_role"),
                item.get("clip_purpose"),
            )
            if value
        )
    )
    request_words = _tokens(
        " ".join(
            str(value)
            for value in (
                request.prompt,
                request.scene_id,
                request.metadata.get("clip_id"),
                request.metadata.get("narration"),
                request.metadata.get("visual_brief"),
                request.metadata.get("visual_anchor"),
                request.metadata.get("visual_beat_role"),
                request.metadata.get("clip_purpose"),
                request.metadata.get("character_ids"),
            )
            if value
        )
    )
    score = len(media_words & request_words)
    character_overlap = len(_metadata_character_ids(item) & _request_character_ids(request))
    if character_overlap:
        score += character_overlap * 8
    if _metadata_visual_beat_role(item) and _metadata_visual_beat_role(item) == _request_visual_beat_role(request):
        score += 4
    if _metadata_clip_purpose(item) and _metadata_clip_purpose(item) == _request_clip_purpose(request):
        score += 3
    return score

def _asset_metadata_compatible(item: dict[str, Any], request: AssetRequest) -> bool:
    item_characters = _metadata_character_ids(item)
    request_characters = _request_character_ids(request)
    if item_characters:
        if not request_characters:
            return False
        if not request_characters.issubset(item_characters):
            return False

    item_beat_role = _metadata_visual_beat_role(item)
    request_beat_role = _request_visual_beat_role(request)
    if item_beat_role and request_beat_role and item_beat_role != request_beat_role:
        return False

    return True

def _metadata_character_ids(item: dict[str, Any]) -> set[str]:
    return _string_set(item.get("character_ids"))

def _request_character_ids(request: AssetRequest) -> set[str]:
    return set(request.character_ids)

def _metadata_visual_beat_role(item: dict[str, Any]) -> str | None:
    return _normalized_string(_first_present(item, "visual_beat_role", "beat_role"))

def _request_visual_beat_role(request: AssetRequest) -> str | None:
    return _normalized_string(request.metadata.get("visual_beat_role"))

def _metadata_clip_purpose(item: dict[str, Any]) -> str | None:
    return _normalized_string(_first_present(item, "clip_purpose", "purpose"))

def _request_clip_purpose(request: AssetRequest) -> str | None:
    return _normalized_string(request.metadata.get("clip_purpose"))

def _normalized_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized or None

def _approved_media_priority(item: dict[str, Any]) -> int:
    source = str(item.get("source") or item.get("scope") or "")
    if source == "episode":
        return 2
    if source == "channel":
        return 1
    return 0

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

def _string_set(value: Any) -> set[str]:
    if isinstance(value, str):
        value = (value,)
    if not isinstance(value, (list, tuple, set)):
        return set()
    return {str(item).strip().lower() for item in value if str(item).strip()}

def _matching_media_library_item(context: PipelineContext, request: AssetRequest) -> dict[str, Any] | None:
    if not _media_library_scan_enabled(context.settings):
        return None
    candidates = _media_library_candidates(context.project.root)
    scored: list[tuple[dict[str, Any], int]] = []
    for candidate in candidates:
        if candidate["kind"] != request.kind:
            continue
        item_metadata = candidate.get("metadata") if isinstance(candidate.get("metadata"), dict) else {}
        item = {
            "source_path": candidate["path"].as_posix(),
            "source": candidate["scope"],
            "title": candidate["path"].stem,
            **item_metadata,
        }
        if not _asset_metadata_compatible(item, request):
            continue
        score = _approved_media_match_score(
            item,
            source=candidate["path"],
            request=request,
        )
        if score <= 0:
            continue
        scored.append((candidate, score))
    if not scored:
        return None
    candidate, score = max(scored, key=lambda entry: (entry[1], _media_library_priority(entry[0]), entry[0]["path"].name))
    return {
        "source_path": candidate["path"].as_posix(),
        "scope": candidate["scope"],
        "score": score,
        "reason": "metadata_and_filename_text_overlap" if candidate.get("metadata") else "filename_text_overlap",
        "root": candidate.get("root"),
    }

def _media_library_scan_enabled(settings: dict[str, Any]) -> bool:
    inputs = settings.get("inputs")
    if isinstance(inputs, dict) and inputs.get("inherit_channel_existing_assets") is True:
        return True
    if settings.get("inherit_channel_existing_assets") is True:
        return True
    media_library = settings.get("media_library")
    if isinstance(media_library, dict) and media_library.get("scan") is True:
        return True
    return settings.get("scan_media_library") is True

def _media_library_candidates(project_root: Path) -> tuple[dict[str, Any], ...]:
    channel_root = _channel_root_for_project(project_root)
    roots: list[tuple[str, Path, str | None]] = [
        ("episode", project_root / "assets" / "stills", "image"),
        ("episode", project_root / "assets" / "video", "video"),
        ("episode", project_root / "assets" / "music", "music"),
        ("episode", project_root / "assets" / "sfx", "sfx"),
        ("episode", project_root / "assets" / "sound", None),
        ("episode", project_root / "assets" / "audio", None),
        ("episode", project_root / "media", None),
    ]
    if channel_root is not None:
        roots.extend(
            (
                ("channel", channel_root / "assets" / "stills", "image"),
                ("channel", channel_root / "assets" / "video", "video"),
                ("channel", channel_root / "assets" / "music", "music"),
                ("channel", channel_root / "assets" / "sfx", "sfx"),
                ("channel", channel_root / "assets" / "sound", None),
                ("channel", channel_root / "assets" / "audio", None),
                ("channel", channel_root / "media", None),
            )
        )
    candidates: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for scope, root, kind_hint in roots:
        if not root.exists():
            continue
        for path in sorted(item for item in root.rglob("*") if item.is_file()):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            kind = kind_hint or _media_kind_from_path(path)
            if kind is None:
                continue
            candidates.append(
                {
                    "path": path,
                    "kind": kind,
                    "scope": scope,
                    "root": root.name,
                    "metadata": _media_library_sidecar_metadata(path),
                }
            )
    return tuple(candidates)

def _media_library_sidecar_metadata(path: Path) -> dict[str, Any]:
    candidates = (path.with_suffix(path.suffix + ".json"), path.with_suffix(".json"))
    for sidecar in candidates:
        if not sidecar.exists() or not sidecar.is_file():
            continue
        try:
            raw = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(raw, dict):
            continue
        metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else raw
        return {str(key): value for key, value in metadata.items()}
    return {}

def _channel_root_for_project(project_root: Path) -> Path | None:
    channel = ChannelRef.from_episode_root(project_root)
    return channel.root if channel is not None else None

def _media_kind_from_path(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        return "image"
    if suffix in {".mp4", ".mov", ".mkv", ".webm"}:
        return "video"
    if suffix in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}:
        parts = {part.lower() for part in path.parts}
        if parts.intersection({"sfx", "sound-effects", "sound_effects", "effects"}):
            return "sfx"
        if parts.intersection({"music", "score", "soundtrack"}):
            return "music"
    return None

def _media_library_priority(candidate: dict[str, Any]) -> int:
    if candidate.get("scope") == "episode":
        return 3
    if candidate.get("scope") == "channel":
        return 2
    return 0
