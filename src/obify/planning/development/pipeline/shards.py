from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.agents import RoleAgentProvider, RoleSpec, run_role_agent
from obify.planning.development.agents.base import build_role_agent_input
from obify.planning.development.pipeline.artifacts import read_stage_artifact, write_stage_artifact
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


VISUAL_DIRECTOR_SCENE_CACHE_DIR = "visual-director-scenes"


def run_visual_director_scene_shards(
    *,
    context: DevelopmentChainContext,
    settings: PlanningSettings,
    spec: RoleSpec,
    provider: RoleAgentProvider | None,
    fallback,
    cache_dir,
    cache_version: str,
    stream_callback=None,
    allow_fallback: bool = False,
) -> StageResult:
    scenes = _scene_writer_scenes(context)
    if len(scenes) <= 1:
        return run_role_agent(
            spec,
            context,
            settings,
            provider,
            fallback,
            stream_callback=stream_callback,
            allow_fallback=allow_fallback,
        )

    visuals: list[Any] = []
    characters_by_id: dict[str, dict[str, Any]] = {}
    scene_summaries: list[str] = []
    for index, scene in enumerate(scenes, start=1):
        scene_id = _scene_id(scene, index)
        scoped_context = _visual_scene_context(
            context,
            scene,
            scene_id,
            index,
            len(scenes),
            locked_characters=list(characters_by_id.values()),
        )
        fingerprint = _scene_shard_fingerprint(spec, scoped_context, settings, provider=provider)
        cached = _read_visual_scene_shard(
            cache_dir,
            scene_id,
            cache_version=cache_version,
            fingerprint=fingerprint,
        )
        if cached is not None:
            _emit_scene_event(
                stream_callback,
                "development_role_cached",
                scene_id=scene_id,
                scene_index=index,
                scene_count=len(scenes),
            )
            artifact = cached
        else:
            _emit_scene_event(
                stream_callback,
                "development_role_start",
                scene_id=scene_id,
                scene_index=index,
                scene_count=len(scenes),
            )
            artifact = run_role_agent(
                spec,
                scoped_context,
                settings,
                provider,
                fallback,
                stream_callback=stream_callback,
                allow_fallback=allow_fallback,
            )
            write_stage_artifact(
                cache_dir,
                _visual_scene_shard_filename(scene_id),
                _visual_scene_shard_payload(
                    artifact,
                    scene_id=scene_id,
                    scene_index=index,
                    scene_count=len(scenes),
                    cache_version=cache_version,
                    fingerprint=fingerprint,
                ),
            )
        _merge_visual_scene_artifact(
            artifact,
            scene_id=scene_id,
            visuals=visuals,
            characters_by_id=characters_by_id,
        )
        if artifact.summary.strip():
            scene_summaries.append(f"{scene_id}: {artifact.summary.strip()}")
        _emit_scene_event(
            stream_callback,
            "development_role_complete",
            scene_id=scene_id,
            scene_index=index,
            scene_count=len(scenes),
        )

    data: dict[str, Any] = {
        "visuals": visuals,
        "characters": list(characters_by_id.values()),
    }
    if scene_summaries:
        data["scene_summaries"] = scene_summaries
    return StageResult(
        stage="visual_director",
        summary=f"Visual direction completed for {len(scenes)} scene(s) using scene-level shards.",
        data=data,
    )


def _scene_writer_scenes(context: DevelopmentChainContext) -> list[dict[str, Any]]:
    for artifact in reversed(context.artifacts):
        if artifact.stage != "scene_writer":
            continue
        scenes = artifact.data.get("scenes")
        if not isinstance(scenes, list):
            return []
        return [scene for scene in scenes if isinstance(scene, dict)]
    return []


def _visual_scene_context(
    context: DevelopmentChainContext,
    scene: dict[str, Any],
    scene_id: str,
    scene_index: int,
    scene_count: int,
    *,
    locked_characters: list[dict[str, Any]] | None = None,
) -> DevelopmentChainContext:
    locked_characters = locked_characters or []
    scoped_artifacts: list[StageResult] = []
    for artifact in context.artifacts:
        if artifact.stage == "scene_writer":
            scene_scope: dict[str, Any] = {
                "scene_id": scene_id,
                "scene_index": scene_index,
                "scene_count": scene_count,
                "rule": "Return visuals and character references only for this one scene.",
            }
            if locked_characters:
                scene_scope["locked_characters"] = locked_characters
                scene_scope["character_rule"] = (
                    "Reuse these character ids and continuity traits when they appear in this scene. "
                    "Return only new character definitions, or a same-id character only when the locked "
                    "definition is materially incomplete or incorrect."
                )
            data = {
                **artifact.data,
                "scenes": [scene],
                "scene_scope": scene_scope,
            }
            scoped_artifacts.append(
                StageResult(
                    stage=artifact.stage,
                    summary=artifact.summary,
                    data=data,
                )
            )
        else:
            scoped_artifacts.append(artifact)
    return DevelopmentChainContext(
        request=context.request,
        artifacts=tuple(scoped_artifacts),
        developed_script=context.developed_script,
    )


def _scene_shard_fingerprint(
    spec: RoleSpec,
    context: DevelopmentChainContext,
    settings: PlanningSettings,
    *,
    provider: RoleAgentProvider | None,
) -> str:
    agent_input = build_role_agent_input(spec, context, settings)
    payload = {
        "stage": spec.role,
        "system": agent_input.get("system"),
        "input": agent_input.get("input"),
        "provider_adapter": type(provider).__name__ if provider is not None else None,
        "settings": {
            "model": settings.model_ref_for_stage(spec.role),
            "max_tokens": settings.max_tokens,
            "development": asdict(settings.development),
        },
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _read_visual_scene_shard(
    cache_dir,
    scene_id: str,
    *,
    cache_version: str,
    fingerprint: str,
) -> StageResult | None:
    try:
        payload = read_stage_artifact(cache_dir, _visual_scene_shard_filename(scene_id))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("stage") != "visual_director":
        return None
    summary = payload.get("summary")
    data = payload.get("data")
    if not isinstance(summary, str) or not summary.strip() or not isinstance(data, dict):
        return None
    if data.get("cache_version") != cache_version:
        return None
    if data.get("input_fingerprint") != fingerprint:
        return None
    if data.get("scene_id") != scene_id:
        return None
    return StageResult(stage="visual_director", summary=summary, data=data)


def _visual_scene_shard_payload(
    artifact: StageResult,
    *,
    scene_id: str,
    scene_index: int,
    scene_count: int,
    cache_version: str,
    fingerprint: str,
) -> StageResult:
    data = {
        key: value
        for key, value in artifact.data.items()
        if key != "_developed_script"
    }
    data["scene_id"] = scene_id
    data["scene_index"] = scene_index
    data["scene_count"] = scene_count
    data["cache_version"] = cache_version
    data["input_fingerprint"] = fingerprint
    return StageResult(stage="visual_director", summary=artifact.summary, data=data)


def _merge_visual_scene_artifact(
    artifact: StageResult,
    *,
    scene_id: str,
    visuals: list[Any],
    characters_by_id: dict[str, dict[str, Any]],
) -> None:
    for visual in _list(artifact.data.get("visuals")):
        if not isinstance(visual, dict):
            continue
        merged_visual = _public_data(visual)
        if not isinstance(merged_visual.get("scene_id"), str) or not merged_visual["scene_id"].strip():
            merged_visual["scene_id"] = scene_id
        visuals.append(merged_visual)
    for character in _list(artifact.data.get("characters")):
        if not isinstance(character, dict):
            continue
        public_character = _public_data(character)
        character_id = public_character.get("id")
        if not isinstance(character_id, str) or not character_id.strip():
            continue
        existing = characters_by_id.get(character_id)
        if existing is None:
            characters_by_id[character_id] = public_character
        else:
            for key, value in public_character.items():
                if existing.get(key) in (None, "", [], {}):
                    existing[key] = value


def _visual_scene_shard_filename(scene_id: str) -> str:
    return f"{VISUAL_DIRECTOR_SCENE_CACHE_DIR}/{_safe_scene_id(scene_id)}.json"


def _scene_id(scene: dict[str, Any], index: int) -> str:
    value = scene.get("id")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return f"scene-{index:02d}"


def _safe_scene_id(scene_id: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in scene_id.strip())
    return safe or "scene"


def _public_data(value: dict[str, Any]) -> dict[str, Any]:
    return {
        key: item
        for key, item in value.items()
        if key not in {"cache_version", "input_fingerprint"}
    }


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _emit_scene_event(
    stream_callback,
    event: str,
    *,
    scene_id: str,
    scene_index: int,
    scene_count: int,
) -> None:
    if stream_callback is None:
        return
    stream_callback(
        {
            "provider": "development_chain",
            "event": event,
            "artifact": _visual_scene_shard_filename(scene_id),
            "stage": "visual_director",
            "scene_id": scene_id,
            "scene_index": scene_index,
            "scene_count": scene_count,
        }
    )
