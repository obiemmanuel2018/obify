from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, fields, is_dataclass, replace
from typing import Any

from obify.domain import AssetPlan, AssetRequest
from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import PipelineRehydrationError, load_state_from_plans
from obify.pipeline.state import PipelineState


STAGE_CACHE_SCHEMA_VERSION = 1

STAGE_OUTPUT_ATTRS: dict[str, tuple[str, ...]] = {
    "production_brief": ("production_brief", "research"),
    "retention": ("retention",),
    "editorial": ("episode", "editorial"),
    "script": ("episode", "script"),
    "voiceover_direction": ("script", "voiceover_chunks"),
    "template_direction": ("template_direction",),
    "copy": ("copy",),
    "visual_quality": ("visual_quality",),
    "review": ("review",),
}

STAGE_PRIMARY_ATTR: dict[str, str] = {
    "production_brief": "production_brief",
    "retention": "retention",
    "editorial": "editorial",
    "script": "script",
    "voiceover_direction": "voiceover_chunks",
    "template_direction": "template_direction",
    "copy": "copy",
    "visual_quality": "visual_quality",
    "review": "review",
}

STAGE_INPUT_ATTRS: dict[str, tuple[str, ...]] = {
    "production_brief": ("research",),
    "retention": ("episode", "production_brief", "research"),
    "editorial": ("production_brief", "research", "retention"),
    "script": ("episode", "production_brief", "research", "retention", "editorial"),
    "voiceover_direction": ("script",),
    "template_direction": ("scenes",),
    "copy": ("episode", "scenes", "template_direction"),
    "visual_quality": ("assets",),
    "review": (
        "episode",
        "production_brief",
        "research",
        "editorial",
        "script",
        "scenes",
        "timing",
        "voiceover_alignment",
        "clips",
        "asset_decisions",
        "assets",
        "continuity",
        "copy",
        "visual_quality",
        "template_direction",
        "template_usage",
        "templates",
        "render",
        "assembly",
    ),
}

ASSET_REQUEST_STAGE_INPUT_ATTRS: dict[str, tuple[str, ...]] = {
    "visual": ("episode", "scenes", "timing", "clips", "template_direction"),
    "sound": ("episode", "scenes", "timing"),
}


def stage_cache_enabled(settings: dict[str, Any]) -> bool:
    raw = settings.get("stage_cache")
    if isinstance(raw, dict):
        return raw.get("enabled", True) is not False
    return settings.get("disable_stage_cache") is not True


def stage_cache_fingerprint(context: PipelineContext, state: PipelineState, stage_name: str) -> str | None:
    if stage_name not in STAGE_OUTPUT_ATTRS:
        return None
    return state_attrs_stage_cache_fingerprint(
        context,
        state,
        stage_name=stage_name,
        input_attrs=STAGE_INPUT_ATTRS.get(stage_name, ()),
    )


def state_attrs_stage_cache_fingerprint(
    context: PipelineContext,
    state: PipelineState,
    *,
    stage_name: str,
    input_attrs: tuple[str, ...],
    extra: dict[str, Any] | None = None,
) -> str:
    payload = {
        "schema": STAGE_CACHE_SCHEMA_VERSION,
        "stage": stage_name,
        "episode_id": context.episode_id,
        "settings": context.settings,
        "extra": extra or {},
        "inputs": {
            attr: getattr(state, attr) for attr in input_attrs if getattr(state, attr) is not None
        },
    }
    encoded = json.dumps(_jsonable(payload), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def try_reuse_cached_stage(
    context: PipelineContext,
    state: PipelineState,
    *,
    stage_name: str,
    input_fingerprint: str | None,
) -> tuple[PipelineState, bool]:
    if input_fingerprint is None or stage_name not in STAGE_OUTPUT_ATTRS or not stage_cache_enabled(context.settings):
        return state, False
    if _force_rerun_stage(context.settings, stage_name):
        return state, False
    try:
        persisted = load_state_from_plans(context)
    except (PipelineRehydrationError, OSError, ValueError, json.JSONDecodeError):
        return state, False
    primary = getattr(persisted, STAGE_PRIMARY_ATTR[stage_name])
    if primary is None or _cached_fingerprint(primary) != input_fingerprint:
        return state, False
    updated = state
    reused: list[str] = []
    for attr in STAGE_OUTPUT_ATTRS[stage_name]:
        value = getattr(persisted, attr)
        if value is None:
            continue
        updated = _state_with_attr(updated, attr, value)
        reused.append(attr)
    return updated.with_artifact(
        f"{stage_name}_stage_cache",
        {
            "status": "reused",
            "stage": stage_name,
            "fingerprint": input_fingerprint,
            "attrs": tuple(reused),
        },
    ), True


def stamp_stage_cache_metadata(
    state: PipelineState,
    *,
    stage_name: str,
    input_fingerprint: str | None,
) -> PipelineState:
    if input_fingerprint is None or stage_name not in STAGE_OUTPUT_ATTRS:
        return state
    updated = state
    for attr in STAGE_OUTPUT_ATTRS[stage_name]:
        value = getattr(updated, attr)
        stamped = _with_stage_cache_metadata(value, stage_name=stage_name, input_fingerprint=input_fingerprint)
        if stamped is not value:
            updated = _state_with_attr(updated, attr, stamped)
    return updated


def asset_request_stage_cache_fingerprint(
    context: PipelineContext,
    state: PipelineState,
    stage_name: str,
) -> str | None:
    input_attrs = ASSET_REQUEST_STAGE_INPUT_ATTRS.get(stage_name)
    if input_attrs is None:
        return None
    payload = {
        "schema": STAGE_CACHE_SCHEMA_VERSION,
        "stage": stage_name,
        "episode_id": context.episode_id,
        "settings": context.settings,
        "inputs": {
            attr: getattr(state, attr)
            for attr in input_attrs
            if getattr(state, attr) is not None
        },
    }
    encoded = json.dumps(_jsonable(payload), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def cached_asset_requests_for_stage(
    context: PipelineContext,
    *,
    stage_name: str,
    input_fingerprint: str | None,
) -> tuple[AssetRequest, ...]:
    if input_fingerprint is None or not stage_cache_enabled(context.settings):
        return ()
    if _force_rerun_stage(context.settings, stage_name):
        return ()
    try:
        persisted = load_state_from_plans(context)
    except (PipelineRehydrationError, OSError, ValueError, json.JSONDecodeError):
        return ()
    if persisted.assets is None:
        return ()
    return tuple(
        request
        for request in persisted.assets.requests
        if request.metadata.get("stage") == stage_name and _cached_fingerprint(request) == input_fingerprint
    )


def stamp_asset_requests_for_stage(
    plan: AssetPlan,
    *,
    stage_name: str,
    input_fingerprint: str | None,
) -> AssetPlan:
    if input_fingerprint is None:
        return plan
    return replace(
        plan,
        requests=tuple(
            _with_stage_cache_metadata(request, stage_name=stage_name, input_fingerprint=input_fingerprint)
            if request.metadata.get("stage") == stage_name
            else request
            for request in plan.requests
        ),
    )


def asset_requests_match_stage_cache(
    requests: tuple[AssetRequest, ...],
    *,
    input_fingerprint: str | None,
) -> bool:
    if not requests:
        return False
    if input_fingerprint is None:
        return True
    return all(_cached_fingerprint(request) == input_fingerprint for request in requests)


def value_matches_stage_cache(value: Any, *, input_fingerprint: str | None) -> bool:
    if value is None:
        return False
    if input_fingerprint is None:
        return True
    return _cached_fingerprint(value) == input_fingerprint


def merge_cached_asset_requests_for_stage(
    existing: AssetPlan,
    *,
    stage_name: str,
    cached_requests: tuple[AssetRequest, ...],
    metadata: dict[str, Any] | None = None,
) -> AssetPlan:
    return AssetPlan(
        requests=(
            *(request for request in existing.requests if request.metadata.get("stage") != stage_name),
            *cached_requests,
        ),
        assets=existing.assets,
        metadata={**existing.metadata, **(metadata or {})},
    )


def _with_stage_cache_metadata(value: Any, *, stage_name: str, input_fingerprint: str) -> Any:
    if value is None or not is_dataclass(value):
        return value
    field_names = {field.name for field in fields(value)}
    if "metadata" not in field_names:
        return value
    metadata = dict(getattr(value, "metadata") or {})
    metadata["stage_cache"] = {
        "schema": STAGE_CACHE_SCHEMA_VERSION,
        "stage": stage_name,
        "input_fingerprint": input_fingerprint,
    }
    return replace(value, metadata=metadata)


def _cached_fingerprint(value: Any) -> str | None:
    metadata = getattr(value, "metadata", None)
    if not isinstance(metadata, dict):
        return None
    cache = metadata.get("stage_cache")
    if not isinstance(cache, dict):
        return None
    if cache.get("schema") != STAGE_CACHE_SCHEMA_VERSION:
        return None
    fingerprint = cache.get("input_fingerprint")
    return str(fingerprint) if fingerprint else None


def _force_rerun_stage(settings: dict[str, Any], stage_name: str) -> bool:
    raw = settings.get("stage_cache")
    if isinstance(raw, dict):
        rerun = raw.get("force_rerun_stages")
        if isinstance(rerun, (list, tuple, set)) and stage_name in rerun:
            return True
    rerun = settings.get("force_rerun_stages")
    return isinstance(rerun, (list, tuple, set)) and stage_name in rerun


def _state_with_attr(state: PipelineState, attr: str, value: Any) -> PipelineState:
    if attr == "episode":
        return state.with_episode(value)
    if attr == "production_brief":
        return state.with_production_brief(value)
    if attr == "research":
        return state.with_research(value)
    if attr == "retention":
        return state.with_retention(value)
    if attr == "editorial":
        return state.with_editorial(value)
    if attr == "script":
        return state.with_script(value)
    if attr == "voiceover_chunks":
        return state.with_voiceover_chunks(value)
    if attr == "template_direction":
        return state.with_template_direction(value)
    if attr == "copy":
        return state.with_copy(value)
    if attr == "visual_quality":
        return state.with_visual_quality(value)
    if attr == "review":
        return state.with_review(value)
    raise ValueError(f"Unsupported cached stage output attr {attr!r}.")


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, dict):
        return {
            str(key): _jsonable(item)
            for key, item in sorted(value.items(), key=lambda item: str(item[0]))
            if str(key) != "stage_cache"
        }
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    return value
