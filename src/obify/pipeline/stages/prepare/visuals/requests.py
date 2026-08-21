"""Build canonical asset requests from timed clips."""

from __future__ import annotations

from typing import Any

from obify.domain import AssetRequest, Clip, ScenePlan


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
    promise_alignment: dict[str, str] | None = None,
    tone: str | None = None,
    language: str | None = None,
    viewer_takeaway: str | None = None,
    visual_purpose: str | None = None,
    visual_moment: str | None = None,
    previous_clip_summary: dict[str, Any] | None = None,
    next_clip_summary: dict[str, Any] | None = None,
) -> AssetRequest:
    """Create exactly one request for one timed clip."""
    action = str((agent_metadata or {}).get("asset_action") or "generate")
    if action not in {"generate", "import", "reuse_existing"}:
        action = "generate"
    resolved_takeaway = viewer_takeaway or clip.viewer_takeaway or clip.metadata.get("viewer_takeaway")
    resolved_purpose = visual_purpose or clip.visual_purpose or clip.metadata.get("visual_purpose") or clip.metadata.get("clip_purpose")
    resolved_moment = visual_moment or clip.metadata.get("visual_moment")
    metadata = {
        **clip.metadata,
        "stage": "visual",
        "visual_source": "clip_plan",
        "clip_id": clip.clip_id,
        "clip_kind": clip.kind,
        "narration": clip.narration,
        "visual_brief": clip.visual_brief,
        "viewer_takeaway": resolved_takeaway,
        "visual_purpose": resolved_purpose,
        "visual_moment": resolved_moment,
        "previous_clip_summary": previous_clip_summary,
        "next_clip_summary": next_clip_summary,
        "start_sec": clip.start_sec,
        "end_sec": clip.end_sec,
        "motion_style": clip.motion_style,
        "planned_asset_request_ids": clip.asset_request_ids,
        "cast": cast,
        "visual_language": visual_language,
        "visual_director_asset_action": action,
        **({"promise_alignment": promise_alignment} if promise_alignment else {}),
    }
    if scene is not None:
        metadata.setdefault("scene_role", scene.role)
    if agent_metadata:
        metadata.update({key: value for key, value in agent_metadata.items() if key != "cast" or value})
    return AssetRequest(
        request_id=f"visual-{index:03d}",
        kind="video" if clip.kind in {"video", "broll"} else "image",
        scene_id=clip.scene_id,
        beat_id=clip.clip_id,
        script_segment_id=clip.metadata.get("script_segment_id"),
        prompt=prompt,
        duration_sec=round(clip.duration_sec, 2),
        style_tags=tuple(dict.fromkeys((*_style_tags(visual_language), *(item for item in (tone, language) if item))),),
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
