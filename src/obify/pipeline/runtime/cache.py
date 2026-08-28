from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, fields, is_dataclass, replace
from typing import Any

from obify.agents.compliance import compliance_runtime_fingerprint
from obify.domain import AssetPlan, AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.runtime.persistence import PipelineRehydrationError, load_state_from_plans
from obify.pipeline.contracts.state import PipelineState


STAGE_CACHE_SCHEMA_VERSION = 2

STAGE_OUTPUT_ATTRS: dict[str, tuple[str, ...]] = {
    "production_brief": ("production_brief",),
    "retention": ("retention",),
    "editorial": ("episode", "editorial"),
    "script": ("episode", "script"),
    "script_quality": ("script",),
    "sound_direction": ("sound_direction",),
    "voiceover_direction": ("script", "voiceover_chunks"),
    "review": ("review",),
}

STAGE_PRIMARY_ATTR: dict[str, str] = {
    "production_brief": "production_brief",
    "retention": "retention",
    "editorial": "editorial",
    "script": "script",
    "script_quality": "script",
    "sound_direction": "sound_direction",
    "voiceover_direction": "voiceover_chunks",
    "review": "review",
}

STAGE_INPUT_ATTRS: dict[str, tuple[str, ...]] = {
    "production_brief": ("research",),
    "retention": ("episode", "production_brief", "research"),
    "editorial": ("production_brief", "research", "retention"),
    "script": ("episode", "production_brief", "research", "retention", "editorial"),
    "script_quality": ("script",),
    "sound_direction": ("script",),
    "voiceover_direction": ("script",),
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
        "visual_plan",
        "asset_decisions",
        "assets",
        "render",
        "assembly",
        "publish_package",
    ),
}

STAGE_OUTPUT_ARTIFACTS: dict[str, tuple[str, ...]] = {
    "script_quality": ("script_quality",),
}


ASSET_REQUEST_STAGE_INPUT_ATTRS: dict[str, tuple[str, ...]] = {
    "visual": ("episode", "production_brief", "scenes", "timing", "clips", "characters"),
    "sound": ("episode", "scenes", "timing", "sound_direction", "sound_timeline"),
}


def stage_cache_enabled(settings: dict[str, Any]) -> bool:
    raw = settings.get("stage_cache")
    if isinstance(raw, dict):
        return raw.get("enabled", True) is not False
    return settings.get("disable_stage_cache") is not True


def stage_cache_fingerprint(
    context: PipelineContext, state: PipelineState, stage_name: str
) -> str | None:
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
        "agent_runtime": compliance_runtime_fingerprint(stage_name),
        "episode_id": context.episode_id,
        "settings": context.settings,
        "extra": extra or {},
        "agent_creative_brief": _creative_brief_fingerprints(state),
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
    if stage_name not in STAGE_OUTPUT_ATTRS or not stage_cache_enabled(context.settings):
        return state, False
    if _force_rerun_stage(context.settings, stage_name):
        return state, False
    try:
        persisted = load_state_from_plans(context)
    except (PipelineRehydrationError, OSError, ValueError, json.JSONDecodeError):
        return state, False
    expected_outputs = {
        attr: getattr(persisted, attr)
        for attr in STAGE_OUTPUT_ATTRS[stage_name]
    }
    expected_artifacts = {
        name: persisted.artifacts.get(name)
        for name in STAGE_OUTPUT_ARTIFACTS.get(stage_name, ())
    }
    if any(value is None for value in expected_outputs.values()) or any(
        value is None for value in expected_artifacts.values()
    ):
        return state, False
    primary = expected_outputs[STAGE_PRIMARY_ATTR[stage_name]]
    cached_fingerprint = _cached_fingerprint(primary)
    updated = state
    reused: list[str] = []
    for attr, value in expected_outputs.items():
        updated = _state_with_attr(updated, attr, value)
        reused.append(attr)
    reused_artifacts: list[str] = []
    for name, value in expected_artifacts.items():
        updated = updated.with_artifact(name, value)
        reused_artifacts.append(name)
    return updated.with_artifact(
        f"{stage_name}_stage_cache",
        {
            "status": "reused",
            "stage": stage_name,
            "fingerprint": input_fingerprint,
            "cached_fingerprint": cached_fingerprint,
            "fingerprint_match": cached_fingerprint == input_fingerprint,
            "cache_policy": "reuse_existing_output",
            "attrs": tuple(reused),
            "artifacts": tuple(reused_artifacts),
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
        stamped = _with_stage_cache_metadata(
            value, stage_name=stage_name, input_fingerprint=input_fingerprint
        )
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
        "agent_runtime": compliance_runtime_fingerprint(stage_name),
        "episode_id": context.episode_id,
        "settings": _asset_request_cache_settings(context.settings, stage_name),
        "agent_creative_brief": _creative_brief_fingerprints(state),
        "inputs": {
            attr: getattr(state, attr) for attr in input_attrs if getattr(state, attr) is not None
        },
    }
    encoded = json.dumps(_jsonable(payload), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _asset_request_cache_settings(settings: dict[str, Any], stage_name: str) -> dict[str, Any]:
    if stage_name == "visual":
        return _visual_asset_request_settings(settings)
    if stage_name == "sound":
        return _sound_asset_request_settings(settings)
    return settings


def _visual_asset_request_settings(settings: dict[str, Any]) -> dict[str, Any]:
    agents = settings.get("agents") if isinstance(settings.get("agents"), dict) else {}
    roles = agents.get("roles") if isinstance(agents.get("roles"), dict) else {}
    models = settings.get("models") if isinstance(settings.get("models"), dict) else {}
    creative = models.get("creative") if isinstance(models.get("creative"), dict) else {}
    role_models = creative.get("roles") if isinstance(creative.get("roles"), dict) else {}
    generation = settings.get("generation") if isinstance(settings.get("generation"), dict) else {}
    image_generation = generation.get("image") if isinstance(generation.get("image"), dict) else {}
    video_generation = generation.get("video") if isinstance(generation.get("video"), dict) else {}
    return {
        "visual_prompt_contract": "storyboard_flow_v3_enforced_scene_turns",
        "visual_flow": settings.get("visual_flow"),
        "visual_storyboard_policy": (
            settings.get("quality", {}).get("visual_storyboard")
            if isinstance(settings.get("quality"), dict)
            else None
        ),
        "visual_story_mode": settings.get("visual_story_mode"),
        "approved_media": settings.get("approved_media"),
        "tone": settings.get("tone"),
        "language": settings.get("language"),
        "visual_identity": settings.get("visual_identity"),
        "characters": settings.get("characters"),
        "agent_enabled": agents.get("enabled"),
        "visual_director_role": roles.get("visual_director"),
        "model_provider": models.get("default_provider") or creative.get("provider"),
        "planning_model": _nested_setting(settings, ("models", "creative", "planning", "model")),
        "visual_director_model": role_models.get("visual_director"),
        "image_model": image_generation.get("model"),
        "image_reference_model": image_generation.get("reference_model"),
        "image_model_profile": image_generation.get("model_profile", "auto"),
        "video_model": video_generation.get("model"),
    }


def _sound_asset_request_settings(settings: dict[str, Any]) -> dict[str, Any]:
    agents = settings.get("agents") if isinstance(settings.get("agents"), dict) else {}
    roles = agents.get("roles") if isinstance(agents.get("roles"), dict) else {}
    models = settings.get("models") if isinstance(settings.get("models"), dict) else {}
    creative = models.get("creative") if isinstance(models.get("creative"), dict) else {}
    role_models = creative.get("roles") if isinstance(creative.get("roles"), dict) else {}
    generation = settings.get("generation") if isinstance(settings.get("generation"), dict) else {}
    music_generation = generation.get("music") if isinstance(generation.get("music"), dict) else {}
    sfx_generation = generation.get("sfx") if isinstance(generation.get("sfx"), dict) else {}
    return {
        "tone": settings.get("tone"),
        "language": settings.get("language"),
        "sound_style": settings.get("sound_style"),
        "music_style": settings.get("music_style"),
        "agent_enabled": agents.get("enabled"),
        "sound_director_role": roles.get("sound_director"),
        "model_provider": models.get("default_provider") or creative.get("provider"),
        "planning_model": _nested_setting(settings, ("models", "creative", "planning", "model")),
        "sound_director_model": role_models.get("sound_director"),
        "music_model": music_generation.get("model"),
        "sfx_model": sfx_generation.get("model"),
        "music_policy": "editorial_sound_timeline_v1",
    }


def _nested_setting(settings: dict[str, Any], path: tuple[str, ...]) -> Any:
    value: Any = settings
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _creative_brief_fingerprints(state: PipelineState) -> dict[str, str]:
    artifact = state.artifacts.get("agent_creative_brief")
    roles = artifact.get("roles") if isinstance(artifact, dict) else None
    if not isinstance(roles, dict):
        return {}
    return {
        str(role): str(value.get("fingerprint"))
        for role, value in roles.items()
        if isinstance(value, dict) and value.get("fingerprint")
    }


def cached_asset_requests_for_stage(
    context: PipelineContext,
    *,
    stage_name: str,
    input_fingerprint: str | None,
) -> tuple[AssetRequest, ...]:
    if not stage_cache_enabled(context.settings):
        return ()
    if _force_rerun_stage(context.settings, stage_name):
        return ()
    try:
        persisted = load_state_from_plans(context)
    except (PipelineRehydrationError, OSError, ValueError, json.JSONDecodeError):
        return ()
    if persisted.assets is None:
        return ()
    requests = tuple(
        request
        for request in persisted.assets.requests
        if request.metadata.get("stage") == stage_name
    )
    return requests if asset_requests_match_stage_cache(requests, input_fingerprint=input_fingerprint) else ()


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
            _with_stage_cache_metadata(
                request, stage_name=stage_name, input_fingerprint=input_fingerprint
            )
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
    return bool(requests) and input_fingerprint is not None and all(
        _cached_fingerprint(request) == input_fingerprint for request in requests
    )


def value_matches_stage_cache(value: Any, *, input_fingerprint: str | None) -> bool:
    return value is not None


def merge_cached_asset_requests_for_stage(
    existing: AssetPlan,
    *,
    stage_name: str,
    cached_requests: tuple[AssetRequest, ...],
    metadata: dict[str, Any] | None = None,
) -> AssetPlan:
    return AssetPlan(
        requests=(
            *(
                request
                for request in existing.requests
                if request.metadata.get("stage") != stage_name
            ),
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
    if attr == "sound_direction":
        return state.with_sound_direction(value)
    if attr == "voiceover_chunks":
        return state.with_voiceover_chunks(value)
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
