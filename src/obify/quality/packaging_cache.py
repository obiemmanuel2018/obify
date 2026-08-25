"""Cache fingerprints and reuse checks for the upload packaging flow."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from obify.domain import PublishPackage
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState


PACKAGING_CACHE_SCHEMA = 1
THUMBNAIL_RENDER_SCHEMA = 2


def packaging_fingerprint(context: PipelineContext, state: PipelineState) -> str:
    """Fingerprint the inputs that determine copy and candidate packaging."""

    settings = dict(context.settings)
    publish = _mapping(settings.get("publish"))
    thumbnail = _mapping(publish.get("thumbnail"))
    thumbnail.pop("guide", None)
    thumbnail.pop("prompt", None)
    thumbnail.pop("overlay_text", None)
    thumbnail.pop("reference_images", None)
    thumbnail.pop("width", None)
    thumbnail.pop("height", None)
    thumbnail.pop("quality", None)
    thumbnail.pop("max_concurrent_requests", None)
    publish["thumbnail"] = thumbnail
    material = {
        "schema": PACKAGING_CACHE_SCHEMA,
        "episode_id": context.episode_id,
        "settings": {
            key: settings.get(key)
            for key in (
                "title",
                "audience",
                "tone",
                "language",
                "visual_identity",
                "source_constraints",
                "agents",
                "models",
                "ai",
                "intelligence",
            )
            if key in settings
        },
        "publish": publish,
        "episode": _state_value(state.episode),
        "production_brief": _state_value(state.production_brief),
        "retention": _state_value(state.retention),
        "editorial": _state_value(state.editorial),
        "script": _state_value(state.script),
        "scenes": _state_value(state.scenes),
        "research": _state_value(state.research),
        "strategy": _state_value(state.artifacts.get("episode_strategy")),
        "creative_brief": _state_value(state.artifacts.get("agent_creative_brief")),
    }
    return _fingerprint(material)


def thumbnail_fingerprint(
    context: PipelineContext,
    package: PublishPackage,
    *,
    provider_name: str,
) -> str:
    """Fingerprint the inputs that determine generated thumbnail artwork."""

    publish = _mapping(context.settings.get("publish"))
    thumbnail = _mapping(publish.get("thumbnail"))
    material = {
        "schema": THUMBNAIL_RENDER_SCHEMA,
        "episode_id": context.episode_id,
        "provider": provider_name,
        "thumbnail_settings": thumbnail,
        "title": package.title,
        "thumbnail_concepts": _state_value(package.thumbnail_concepts),
        "packaging_candidates": _state_value(package.packaging_candidates),
        "publish_template": _mapping(package.metadata.get("publish_template")),
        "packaging_fingerprint": package.metadata.get("packaging_fingerprint"),
    }
    return _fingerprint(material)


def thumbnail_cache_is_valid(
    context: PipelineContext,
    package: PublishPackage,
    *,
    provider_name: str,
) -> bool:
    """Return whether all persisted thumbnail candidates match current inputs."""

    expected = thumbnail_fingerprint(context, package, provider_name=provider_name)
    if package.metadata.get("thumbnail_fingerprint") != expected:
        return False
    if not package.thumbnail_candidates:
        return False
    thumbnail_settings = _mapping(_mapping(context.settings.get("publish")).get("thumbnail"))
    configured_count = thumbnail_settings.get("candidate_count")
    if isinstance(configured_count, int) and len(package.thumbnail_candidates) != configured_count:
        return False
    return all(context.project.resolve(item.path).is_file() for item in package.thumbnail_candidates)


def _fingerprint(value: Any) -> str:
    payload = json.dumps(_jsonable(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _state_value(value: Any) -> Any:
    return _jsonable(value)


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}
