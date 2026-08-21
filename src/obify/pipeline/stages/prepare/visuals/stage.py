"""Direct timed-clip visual preparation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents import AgentRegistry
from obify.agents.runtime import agent_fallback_policy
from obify.domain import AssetPlan, Clip, ScenePlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.runtime.cache import (
    asset_request_stage_cache_fingerprint,
    cached_asset_requests_for_stage,
    merge_cached_asset_requests_for_stage,
    stamp_asset_requests_for_stage,
)
from obify.pipeline.shared.creative_brief import promise_alignment_metadata, promise_alignment_payload
from obify.pipeline.stages.plan.strategy.handoff import (
    episode_strategy_from_state,
    strategy_handoff_metadata,
)
from obify.pipeline.stages.prepare.visuals.casting import (
    _candidate_character_ids,
    _configured_character_catalog,
    _resolve_cast,
    _resolve_visible_character_ids,
)
from obify.pipeline.stages.prepare.visuals.director import direct_clip_intent
from obify.pipeline.stages.prepare.visuals.handoff import build_direct_visual_handoff
from obify.pipeline.stages.prepare.visuals.prompts import compile_visual_language
from obify.pipeline.stages.prepare.visuals.requests import request_from_clip
from obify.pipeline.stages.prepare.visuals.prompts import apply_prompt_style


@dataclass(frozen=True)
class VisualStage:
    """Turn timed clips into one visual asset request per clip."""

    agents: AgentRegistry | None = None
    name: str = "visual"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.timing is None:
            raise VisualStageError("Visual preparation requires timing before it can run.")
        if state.clips is None or not state.clips.clips:
            raise VisualStageError(
                "Visual preparation requires timed clips. Run timing preparation first."
            )

        existing = state.assets or AssetPlan()
        fingerprint = asset_request_stage_cache_fingerprint(context, state, self.name)
        existing_requests = tuple(
            request for request in existing.requests if request.metadata.get("stage") == self.name
        )
        if existing_requests:
            self._raise_if_blocked(context, existing_requests)
            return build_direct_visual_handoff(context, state)

        cached = cached_asset_requests_for_stage(
            context, stage_name=self.name, input_fingerprint=fingerprint
        )
        if cached:
            self._raise_if_blocked(context, cached)
            plan = merge_cached_asset_requests_for_stage(
                existing,
                stage_name=self.name,
                cached_requests=cached,
                metadata={
                    "visual_request_count": len(cached),
                    "visual_cache_status": "reused",
                    **strategy_handoff_metadata(episode_strategy_from_state(state)),
                },
            )
            return build_direct_visual_handoff(
                context,
                state.with_assets(plan).with_artifact(
                    "visual_stage_cache",
                    {
                        "status": "reused",
                        "stage": self.name,
                        "fingerprint": fingerprint,
                        "request_count": len(cached),
                    },
                ),
            )

        clips = state.clips.clips
        visual_language = compile_visual_language(context.settings)
        catalog = _configured_character_catalog(context.settings)
        requests = []
        diagnostics: list[dict[str, Any]] = []
        for index, clip in enumerate(clips, start=1):
            scene = _scene_for_clip(state.scenes, clip)
            candidates = _candidate_character_ids(clip)
            visible_ids = _resolve_visible_character_ids(
                agent_intent=None,
                explicit=clip.character_ids,
                candidates=candidates,
                character_catalog=catalog,
                texts=(clip.narration, clip.visual_brief),
            )
            cast = _resolve_cast(
                agent_intent=None,
                explicit=clip.metadata.get("cast"),
                character_ids=visible_ids,
                character_catalog=catalog,
            )
            previous_clip = _clip_summary(clips[index - 2]) if index > 1 else None
            next_clip = _clip_summary(clips[index]) if index < len(clips) else None
            if previous_clip is not None:
                previous_clip["scene_changed"] = previous_clip["scene_id"] != clip.scene_id
            if next_clip is not None:
                next_clip["scene_changed"] = next_clip["scene_id"] != clip.scene_id
            prompt, agent_metadata, diagnostic = direct_clip_intent(
                context,
                state,
                clip,
                scene=scene,
                agents=self.agents,
                visual_language=visual_language,
                visible_character_ids=visible_ids,
                cast=cast,
                promise_alignment=promise_alignment_payload(state.production_brief),
                previous_clip=previous_clip,
                next_clip=next_clip,
            )
            if diagnostic:
                diagnostics.append({**diagnostic, "clip_id": clip.clip_id})
            agent_ids = tuple(agent_metadata.get("visual_director_visible_character_ids") or ())
            if agent_ids:
                visible_ids = _resolve_visible_character_ids(
                    agent_intent={"visible_character_ids": agent_ids},
                    explicit=visible_ids,
                    candidates=candidates,
                    character_catalog=catalog,
                    texts=(clip.narration, clip.visual_brief),
                )
            prompt = apply_prompt_style(
                prompt or "",
                visual_language,
                include_human=bool(visible_ids),
            )
            cast = _resolve_cast(
                agent_intent=agent_metadata,
                explicit=clip.metadata.get("cast"),
                character_ids=visible_ids,
                character_catalog=catalog,
            )
            requests.append(
                request_from_clip(
                    clip,
                    index=index,
                    scene=scene,
                    prompt=prompt or "",
                    visual_language=visual_language,
                    character_ids=visible_ids,
                    cast=cast,
                    agent_metadata=agent_metadata,
                    promise_alignment=promise_alignment_payload(state.production_brief),
                    tone=state.require_episode().tone,
                    language=state.require_episode().language,
                    viewer_takeaway=clip.viewer_takeaway or clip.metadata.get("viewer_takeaway"),
                    visual_purpose=clip.visual_purpose
                    or clip.metadata.get("visual_purpose")
                    or clip.metadata.get("clip_purpose"),
                    visual_moment=clip.metadata.get("visual_moment"),
                    previous_clip_summary=previous_clip,
                    next_clip_summary=next_clip,
                )
            )

        self._raise_if_blocked(context, tuple(requests), diagnostics)
        plan = AssetPlan(
            requests=tuple(
                request
                for request in existing.requests
                if request.metadata.get("stage") != self.name
            ) + tuple(requests),
            assets=existing.assets,
            metadata={
                **existing.metadata,
                "stage": self.name,
                "visual_source": "clip_plan",
                "timing_duration_sec": state.timing.duration_sec,
                "request_count": len(requests),
                "visual_request_count": len(requests),
                **promise_alignment_metadata(state.production_brief),
                **strategy_handoff_metadata(episode_strategy_from_state(state)),
                **({"agent_diagnostics": tuple(diagnostics)} if diagnostics else {}),
            },
        )
        plan = stamp_asset_requests_for_stage(
            plan, stage_name=self.name, input_fingerprint=fingerprint
        )
        return build_direct_visual_handoff(context, state.with_assets(plan))

    def _raise_if_blocked(
        self,
        context: PipelineContext,
        requests: tuple[Any, ...],
        diagnostics: list[dict[str, Any]] | None = None,
    ) -> None:
        found = list(diagnostics or [])
        for request in requests:
            found.extend(request.metadata.get("agent_diagnostics") or ())
        if found and agent_fallback_policy(context.settings) == "block":
            raise VisualStageError(
                "Visual director fallback is blocked by policy. "
                f"Failure diagnostics: {found!r}"
            )


def _clip_summary(clip: Clip) -> dict[str, Any]:
    return {
        "clip_id": clip.clip_id,
        "scene_id": clip.scene_id,
        "scene_changed": False,
        "narration": clip.narration,
        "viewer_takeaway": clip.viewer_takeaway or clip.metadata.get("viewer_takeaway"),
        "visual_purpose": clip.visual_purpose
        or clip.metadata.get("visual_purpose")
        or clip.metadata.get("clip_purpose"),
        "visual_moment": clip.metadata.get("visual_moment"),
        "character_ids": clip.character_ids,
    }


def _scene_for_clip(scenes: tuple[ScenePlan, ...], clip: Clip) -> ScenePlan | None:
    return next((scene for scene in scenes if scene.scene_id == clip.scene_id), None)


class VisualStageError(RuntimeError):
    """Raised when timed visual preparation cannot produce valid requests."""



