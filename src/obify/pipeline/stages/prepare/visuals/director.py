"""One-clip visual-director integration with deterministic fallback."""

from __future__ import annotations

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
) -> tuple[str | None, dict[str, Any], dict[str, Any] | None]:
    """Return one prompt, request metadata, and an optional diagnostic."""
    alignment = promise_alignment or {}
    fallback = build_clip_prompt(
        clip,
        scene=scene,
        tone=state.require_episode().tone,
        visual_language=visual_language,
        character_names=visible_character_ids,
        previous_clip=previous_clip,
        next_clip=next_clip,
    )
    agent = agents.get("visual_director") if agents is not None else None
    if agent is None:
        return fallback, {}, None
    direction_context = build_visual_direction_context(
        clip,
        scene=scene,
        visible_character_ids=visible_character_ids,
        cast=cast,
        visual_language=visual_language,
        promise_alignment=alignment,
        previous_clip=previous_clip,
        next_clip=next_clip,
    )
    agent_input = AgentInput(
        role="visual_director",
        creative_brief=creative_brief_for_role(context, state, "visual_director"),
        task=(
            "Create one executable visual prompt for this timed clip that supports the "
            "narration, supplied visual intent, and surrounding visual flow."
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
            "visual_director_trace": agent_trace_metadata(
                result, role="visual_director", source="visual_director_agent"
            ),
        }
        if intent.get("source_path"):
            metadata["source_path"] = intent["source_path"]
        if action in {"import", "reuse_existing"} and not metadata.get("source_path"):
            raise ValueError("visual_director import/reuse_existing requires source_path")
        return prompt.strip(), metadata, None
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
        return fallback, {"agent_diagnostics": (diagnostic,)}, diagnostic
