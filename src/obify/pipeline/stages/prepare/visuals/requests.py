"""Build canonical asset requests from timed clips."""

from __future__ import annotations

from typing import Any

from obify.domain import AssetRequest, Clip, ScenePlan
from .prompts import build_style_lock


VISUAL_PROVIDER_PROMPT_CONTRACT_VERSION = 7


def request_from_clip(
    clip: Clip,
    *,
    index: int,
    scene: ScenePlan | None,
    prompt: str,
    visual_language: dict[str, Any],
    character_ids: tuple[str, ...] = (),
    cast: tuple[dict[str, Any], ...] = (),
    agent_metadata: dict[str, Any] | None = None,
    tone: str | None = None,
    language: str | None = None,
    viewer_takeaway: str | None = None,
    visual_purpose: str | None = None,
    visual_moment: str | None = None,
    previous_clip_summary: dict[str, Any] | None = None,
    next_clip_summary: dict[str, Any] | None = None,
    recent_shot_history_fingerprint: str | None = None,
    storyboard: dict[str, Any] | None = None,
    scene_storyboard: dict[str, Any] | None = None,
) -> AssetRequest:
    """Create exactly one request for one timed clip."""
    action = str((agent_metadata or {}).get("asset_action") or "generate")
    if action not in {"generate", "import", "reuse_existing"}:
        action = "generate"
    resolved_takeaway = viewer_takeaway or clip.viewer_takeaway or clip.metadata.get("viewer_takeaway")
    resolved_purpose = (
        visual_purpose
        or clip.visual_purpose
        or clip.metadata.get("visual_purpose")
        or clip.metadata.get("clip_purpose")
    )
    resolved_moment = visual_moment or clip.metadata.get("visual_moment")
    metadata = {
        "stage": "visual",
        "clip_id": clip.clip_id,
        "narration": clip.narration,
        "viewer_takeaway": resolved_takeaway,
        "visual_purpose": resolved_purpose,
        "visual_moment": resolved_moment,
        "previous_clip": _neighbor_reference(previous_clip_summary),
        "next_clip": _neighbor_reference(next_clip_summary),
        "source_ids": tuple(str(item) for item in clip.metadata.get("source_ids") or ()),
        "claim_ids": tuple(str(item) for item in clip.metadata.get("claim_ids") or ()),
        "motion_style": clip.motion_style,
        "cast": cast,
        "visual_style_lock": build_style_lock(visual_language),
        "visual_style_lock_version": 5,
        "visual_provider_prompt_contract_version": VISUAL_PROVIDER_PROMPT_CONTRACT_VERSION,
        "recent_shot_history_fingerprint": recent_shot_history_fingerprint,
        "intentional_hold": clip.metadata.get("intentional_hold") is True,
        **({"storyboard": storyboard} if storyboard else {}),
        **({"scene_storyboard": scene_storyboard} if scene_storyboard else {}),
    }
    if action != "generate":
        metadata["asset_action"] = action
    _merge_agent_metadata(metadata, agent_metadata)
    return AssetRequest(
        request_id=f"visual-{index:03d}",
        kind="video" if clip.kind in {"video", "broll"} else "image",
        scene_id=clip.scene_id,
        beat_id=clip.clip_id,
        script_segment_id=clip.metadata.get("script_segment_id"),
        prompt=prompt,
        duration_sec=round(clip.duration_sec, 2),
        style_tags=tuple(
            dict.fromkeys((*_style_tags(visual_language), *(item for item in (tone, language) if item)))
        ),
        character_ids=character_ids,
        metadata=metadata,
    )


def _style_tags(language: dict[str, Any]) -> tuple[str, ...]:
    values: list[str] = []
    for key in ("medium", "palette", "lighting", "composition"):
        value = language.get(key)
        if isinstance(value, str) and value.strip():
            values.append(value.strip())
    return tuple(values)


def _neighbor_reference(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    if not summary:
        return None
    return {
        key: summary.get(key)
        for key in ("clip_id", "scene_id", "scene_changed", "visual_purpose")
        if summary.get(key) is not None
    }


def _merge_agent_metadata(metadata: dict[str, Any], agent_metadata: dict[str, Any] | None) -> None:
    """Persist only the agent output needed to execute or diagnose this visual decision."""
    if not agent_metadata:
        return
    for key in (
        "source_path",
        "provider_prompt",
        "visual_director_trace",
        "agent_diagnostics",
        "shot_summary",
    ):
        value = agent_metadata.get(key)
        if value is not None:
            metadata[key] = value
