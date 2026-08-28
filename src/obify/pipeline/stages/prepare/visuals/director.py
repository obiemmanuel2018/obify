"""One-clip visual-director integration with deterministic fallback."""

from __future__ import annotations

import re
from typing import Any

from obify.agents import (
    AgentInput,
    AgentRegistry,
    AgentResult,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.agents.runtime import agent_timeout_sec, run_agent_with_timeout
from obify.domain import Clip, ScenePlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.stages.prepare.assets.media_library import is_approved_local_media_source
from obify.pipeline.stages.prepare.visuals.prompts import (
    build_clip_prompt,
    shot_direction_for_clip,
)


def build_visual_direction_context(
    clip: Clip,
    *,
    scene: ScenePlan | None,
    visible_character_ids: tuple[str, ...],
    cast: tuple[dict[str, Any], ...],
    visual_language: dict[str, Any],
    promise_alignment: dict[str, str],
    previous_clip: dict[str, Any] | None = None,
    next_clip: dict[str, Any] | None = None,
    recent_shot_history: tuple[dict[str, Any], ...] = (),
    storyboard_shot: Any | None = None,
) -> dict[str, Any]:
    """Build the compact narration-led context for one director call."""
    return {
        "clip_id": clip.clip_id,
        "scene_id": clip.scene_id,
        "scene_title": scene.title if scene is not None else None,
        "narration": clip.narration,
        "visual_brief": clip.visual_brief,
        "viewer_takeaway": clip.viewer_takeaway or clip.metadata.get("viewer_takeaway"),
        "visual_purpose": clip.visual_purpose or clip.metadata.get("visual_purpose") or clip.metadata.get("clip_purpose"),
        "visual_moment": clip.metadata.get("visual_moment"),
        "shot_direction": shot_direction_for_clip(
            clip.visual_purpose
            or clip.metadata.get("visual_purpose")
            or clip.metadata.get("clip_purpose"),
            previous_clip,
        ),
        "narration_anchor": clip.metadata.get("narration_anchor") or clip.narration,
        "start_sec": clip.start_sec,
        "end_sec": clip.end_sec,
        "duration_sec": clip.duration_sec,
        "source_ids": tuple(clip.metadata.get("source_ids") or ()),
        "claim_ids": tuple(clip.metadata.get("claim_ids") or ()),
        "visible_character_ids": visible_character_ids,
        "cast": cast,
        "visual_language": visual_language,
        "promise_alignment": promise_alignment,
        "previous_clip": previous_clip,
        "next_clip": next_clip,
        "recent_shot_history": recent_shot_history,
        "storyboard_shot": _storyboard_context(storyboard_shot),
    }


def direct_clip_intent(
    context: PipelineContext,
    state: PipelineState,
    clip: Clip,
    *,
    scene: ScenePlan | None,
    agents: AgentRegistry | None,
    visual_language: dict[str, Any],
    visible_character_ids: tuple[str, ...],
    cast: tuple[dict[str, Any], ...] = (),
    promise_alignment: dict[str, str] | None = None,
    previous_clip: dict[str, Any] | None = None,
    next_clip: dict[str, Any] | None = None,
    recent_shot_history: tuple[dict[str, Any], ...] = (),
    storyboard_shot: Any | None = None,
) -> tuple[str | None, dict[str, Any], dict[str, Any] | None]:
    """Return one prompt, request metadata, and an optional diagnostic."""
    alignment = promise_alignment or {}
    fallback = _apply_evidence_composition_guards(
        build_clip_prompt(
            clip,
            scene=scene,
            tone=state.require_episode().tone,
            visual_language=visual_language,
            character_names=visible_character_ids,
            previous_clip=previous_clip,
            next_clip=next_clip,
            recent_shot_history=recent_shot_history,
            storyboard_shot=storyboard_shot,
        ),
    )
    agent = agents.get("visual_director") if agents is not None else None
    if agent is None:
        return (
            fallback,
            {
                "provider_prompt": fallback,
                "shot_summary": _fallback_shot_summary(clip, scene=scene),
            },
            None,
        )
    direction_context = build_visual_direction_context(
        clip,
        scene=scene,
        visible_character_ids=visible_character_ids,
        cast=cast,
        visual_language=visual_language,
        promise_alignment=alignment,
        previous_clip=previous_clip,
        next_clip=next_clip,
        recent_shot_history=recent_shot_history,
        storyboard_shot=storyboard_shot,
    )
    agent_input = AgentInput(
        role="visual_director",
        creative_brief=creative_brief_for_role(context, state, "visual_director"),
        task=(
            "Create one executable visual prompt for this timed clip that supports the "
            "narration, supplied visual intent, and surrounding visual flow. Do not repeat "
            "the visual style contract; the pipeline will enforce it separately."
        ),
        context=direction_context,
    )
    try:
        result = run_agent_with_timeout(
            agent, agent_input, timeout_sec=agent_timeout_sec(context.settings)
        )
        intent = validated_intent(result, role="visual_director", required_keys=("prompt",))
        prompt = intent.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("visual_director prompt must be a non-empty string")
        action = str(intent.get("asset_action") or "generate")
        metadata: dict[str, Any] = {
            "asset_action": action,
            "visible_character_ids": tuple(intent.get("visible_character_ids") or ()),
            "cast": tuple(intent.get("cast") or ()),
            "shot_summary": _shot_summary_from_intent(
                intent.get("shot_summary"), clip=clip, scene=scene
            ),
            "visual_director_trace": agent_trace_metadata(
                result, role="visual_director", source="visual_director_agent"
            ),
        }
        if intent.get("source_path"):
            metadata["source_path"] = intent["source_path"]
        if action in {"import", "reuse_existing"} and not metadata.get("source_path"):
            raise ValueError("visual_director import/reuse_existing requires source_path")
        if (
            storyboard_shot is not None
            and action in {"import", "reuse_existing"}
            and not is_approved_local_media_source(context, str(metadata["source_path"]))
        ):
            raise ValueError(
                "storyboard imports must use approved local episode or channel media"
            )
        clean_prompt = _apply_evidence_composition_guards(prompt)
        metadata["provider_prompt"] = clean_prompt
        return (
            clean_prompt,
            metadata,
            None,
        )
    except Exception as exc:  # provider and contract failures use the deterministic path
        diagnostic = agent_failure_diagnostic(
            AgentResult(),
            role="visual_director",
            source="visual_director_agent",
            error=exc,
            stage="visual",
            fallback="deterministic visual prompt",
        )
        diagnostic["clip_id"] = clip.clip_id
        return (
            fallback,
            {
                "provider_prompt": fallback,
                "agent_diagnostics": (diagnostic,),
                "shot_summary": _fallback_shot_summary(clip, scene=scene),
            },
            diagnostic,
        )


def direct_scene_storyboard(
    context: PipelineContext,
    state: PipelineState,
    *,
    scene: ScenePlan,
    clips: tuple[Clip, ...],
    agents: AgentRegistry | None,
    storyboard: dict[str, Any],
    findings: tuple[dict[str, str], ...] = (),
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Let the visual director create or repair a scene board without changing timing."""
    agent = agents.get("visual_director") if agents is not None else None
    if agent is None:
        return None, None
    agent_input = AgentInput(
        role="visual_director",
        creative_brief=creative_brief_for_role(context, state, "visual_director"),
        task=(
            "Repair this scene storyboard using the listed validation findings. "
            if findings
            else "Create this scene storyboard from the story and evidence. "
        )
        + "Keep exactly the supplied clip IDs and timings. Choose visual roles because they serve "
        "the scene's narrative and evidence, never from a fixed role sequence. Return "
        "scene_storyboard only; do not return a provider prompt.",
        context={
            "storyboard_task": True,
            "story_mode": storyboard.get("story_mode"),
            "episode_bible": storyboard.get("episode_bible"),
            "scene": {
                "scene_id": scene.scene_id,
                "title": scene.title,
                "narration": scene.narration,
            },
            "seed_clips": tuple(
                {
                    "clip_id": clip.clip_id,
                    "start_sec": clip.start_sec,
                    "end_sec": clip.end_sec,
                    "narration": clip.narration,
                    "visual_purpose": clip.visual_purpose,
                }
                for clip in clips
            ),
            "fallback_storyboard": storyboard,
            "storyboard_findings": findings,
        },
    )
    try:
        result = run_agent_with_timeout(agent, agent_input, timeout_sec=agent_timeout_sec(context.settings))
        intent = validated_intent(result, role="visual_director", required_keys=("scene_storyboard",))
        return intent, None
    except Exception as exc:
        diagnostic = agent_failure_diagnostic(
            AgentResult(),
            role="visual_director",
            source="visual_director_agent",
            error=exc,
            stage="visual",
            fallback="deterministic scene storyboard",
        )
        diagnostic["scene_id"] = scene.scene_id
        return None, diagnostic


def _apply_evidence_composition_guards(prompt: str) -> str:
    """Keep evidence macros within the human-detail complexity models can render reliably."""
    result = _limit_visible_hands(prompt)
    isolated_hand = (
        r"\b(?:place|show|include)\s+one\s+open\s+adult\s+hand\s+beside\s+"
        r"(?:it|the napkin)[^.]*?scale reference[^.]*\."
    )
    return re.sub(
        isolated_hand,
        "Use the full period-appropriate pen beside the napkin as the scale reference; "
        "show no hands or limbs.",
        result,
        flags=re.IGNORECASE,
    )


def _limit_visible_hands(prompt: str) -> str:
    """Replace crowds of hands with a readable two-hand evidence composition."""
    replacement = "one writing hand and one observing hand, with other participants implied off-frame"
    patterns = (
        r"\bthree\s+(?:adult\s+)?pairs?\s+of\s+(?:adult\s+)?hands\b",
        r"\b3\s+(?:adult\s+)?pairs?\s+of\s+(?:adult\s+)?hands\b",
        r"\btwo\s+other\s+pairs?\s+of\s+(?:adult\s+)?hands\b",
    )
    result = prompt.strip()
    for pattern in patterns:
        result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)
    return result


def _shot_summary_from_intent(
    value: object, *, clip: Clip, scene: ScenePlan | None
) -> dict[str, str]:
    if isinstance(value, dict):
        fields = ("dominant_subject", "primary_action", "setting", "framing", "visual_strategy")
        summary = {
            field: _compact_text(value[field], 120)
            for field in fields
            if isinstance(value.get(field), str) and str(value[field]).strip()
        }
        if len(summary) == len(fields):
            return summary
    return _fallback_shot_summary(clip, scene=scene)


def _fallback_shot_summary(clip: Clip, *, scene: ScenePlan | None) -> dict[str, str]:
    """Keep anti-repetition history useful even if direction falls back."""
    moment = str(clip.metadata.get("visual_moment") or "").strip()
    purpose = (
        clip.visual_purpose
        or clip.metadata.get("visual_purpose")
        or clip.metadata.get("clip_purpose")
        or "develop"
    )
    return {
        "dominant_subject": _compact_text(clip.visual_brief or moment or clip.narration, 120),
        "primary_action": _compact_text(moment or str(purpose), 100),
        "setting": _compact_text(scene.title if scene is not None else clip.scene_id or "scene", 80),
        "framing": "new narration-led composition",
        "visual_strategy": str(purpose),
    }


def _compact_text(value: object, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit].rstrip() if text else "narration-led visual"


def _storyboard_context(shot: Any | None) -> dict[str, Any] | None:
    """Expose only the binding editorial decisions the clip director must execute."""
    if shot is None:
        return None
    fields = (
        "story_function",
        "subject",
        "action",
        "shot_size",
        "camera_angle",
        "composition",
        "transition_in",
        "motion_treatment",
        "evidence_class",
        "required_change",
        "continuity_anchor_ids",
        "planned_media_kind",
        "source_clip_ids",
    )
    return {field: getattr(shot, field) for field in fields if getattr(shot, field, None) is not None}
