"""Direct timed-clip visual preparation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents import AgentRegistry
from obify.agents.runtime import agent_fallback_policy
from obify.domain import AssetPlan, Clip, ScenePlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.observability.activity import emit_stage_activity
from obify.pipeline.runtime.cache import asset_request_stage_cache_fingerprint
from obify.pipeline.runtime.persistence import PipelineStatePersistence
from obify.pipeline.shared.creative_brief import promise_alignment_metadata, promise_alignment_payload
from obify.pipeline.stages.plan.strategy.handoff import (
    episode_strategy_from_state,
    strategy_handoff_metadata,
)
from obify.pipeline.stages.prepare.visuals.casting import (
    _candidate_character_ids,
    _configured_character_catalog,
    relink_request_characters,
    _resolve_cast,
    _resolve_visible_character_ids,
)
from obify.pipeline.stages.prepare.visuals.director import direct_clip_intent
from obify.pipeline.stages.prepare.visuals.handoff import build_direct_visual_handoff
from obify.pipeline.stages.prepare.visuals.prompts import compile_visual_language
from obify.pipeline.stages.prepare.visuals.requests import request_from_clip
from obify.pipeline.stages.prepare.visuals.prompts import apply_prompt_style
from obify.pipeline.stages.prepare.visuals.store import VisualRequestStore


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

        clips = state.clips.clips
        existing = state.assets or AssetPlan()
        catalog = _configured_character_catalog(context.settings)
        fingerprint = asset_request_stage_cache_fingerprint(context, state, self.name)
        request_store = VisualRequestStore(context)
        completed_by_clip = request_store.load(clips, input_fingerprint=fingerprint)
        for clip_id, request in completed_by_clip.items():
            request_store.save(request, clip_id=clip_id, input_fingerprint=fingerprint)
        relinked = False
        if not completed_by_clip:
            relinked_requests = _relink_existing_visual_requests(existing, clips, catalog)
            if relinked_requests is not None:
                completed_by_clip = relinked_requests
                relinked = True
                for clip_id, request in completed_by_clip.items():
                    request_store.save(request, clip_id=clip_id, input_fingerprint=fingerprint)
        request_store.write_manifest(
            clips,
            completed_by_clip,
            input_fingerprint=fingerprint,
            promise_alignment=promise_alignment_payload(state.production_brief),
        )
        if len(completed_by_clip) == len(clips):
            requests = tuple(completed_by_clip[clip.clip_id] for clip in clips)
            self._raise_if_blocked(context, requests)
            emit_stage_activity(
                context,
                stage=self.name,
                action="relinking saved visual requests" if relinked else "reusing visual requests",
                subject=f"{len(completed_by_clip)} timed clips",
                progress=f"{len(completed_by_clip)}/{len(clips)}",
                detail=(
                    "canonical character aliases applied without calling the visual director"
                    if relinked
                    else "all visual requests already exist"
                ),
                prefix="Visual Direction",
            )
            plan = _visual_asset_plan(
                existing,
                clips=clips,
                requests_by_clip=completed_by_clip,
                metadata={
                    "visual_request_count": len(requests),
                    "visual_cache_status": "relinked" if relinked else "reused",
                },
            )
            return build_direct_visual_handoff(context, state.with_assets(plan))
        if completed_by_clip:
            self._raise_if_blocked(context, tuple(completed_by_clip.values()))
            emit_stage_activity(
                context,
                stage=self.name,
                action="resuming visual requests",
                subject=f"{len(completed_by_clip)} completed timed clips",
                progress=f"{len(completed_by_clip)}/{len(clips)}",
                detail="saved requests will be reused; only missing clips will run",
                prefix="Visual Direction",
            )

        visual_language = compile_visual_language(context.settings)
        diagnostics: list[dict[str, Any]] = []
        persistence = PipelineStatePersistence()
        for index, clip in enumerate(clips, start=1):
            if clip.clip_id in completed_by_clip:
                emit_stage_activity(
                    context,
                    stage=self.name,
                    action="reusing saved visual request",
                    subject=clip.clip_id,
                    progress=f"{index}/{len(clips)}",
                    detail="already completed",
                    prefix="Visual Direction",
                )
                continue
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
            emit_stage_activity(
                context,
                stage=self.name,
                action="directing visual prompt",
                subject=clip.clip_id,
                progress=f"{index}/{len(clips)}",
                detail=clip.visual_purpose or "supporting narration",
                prefix="Visual Direction",
            )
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
            agent_ids = tuple(agent_metadata.get("visible_character_ids") or ())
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
            request = request_from_clip(
                clip,
                index=index,
                scene=scene,
                prompt=prompt or "",
                visual_language=visual_language,
                character_ids=visible_ids,
                cast=cast,
                agent_metadata=agent_metadata,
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
            completed_by_clip[clip.clip_id] = request
            request_store.save(
                request, clip_id=clip.clip_id, input_fingerprint=fingerprint
            )
            request_store.write_manifest(
                clips,
                completed_by_clip,
                input_fingerprint=fingerprint,
                promise_alignment=promise_alignment_payload(state.production_brief),
            )
            partial = _visual_asset_plan(
                existing,
                clips=clips,
                requests_by_clip=completed_by_clip,
                metadata={
                    "visual_request_count": len(completed_by_clip),
                    "visual_cache_status": "partial",
                    **strategy_handoff_metadata(episode_strategy_from_state(state)),
                },
            )
            persistence.persist(
                context,
                state.with_assets(partial),
                stage_name=self.name,
                prune_missing_plans=False,
            )
            emit_stage_activity(
                context,
                stage=self.name,
                action="saved visual request",
                subject=clip.clip_id,
                progress=f"{index}/{len(clips)}",
                detail="safe to resume from this clip if interrupted",
                prefix="Visual Direction",
            )

        requests = tuple(completed_by_clip[clip.clip_id] for clip in clips)
        self._raise_if_blocked(context, requests, diagnostics)
        plan = _visual_asset_plan(
            existing,
            clips=clips,
            requests_by_clip=completed_by_clip,
            metadata={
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
        request_store.write_manifest(
            clips,
            completed_by_clip,
            input_fingerprint=fingerprint,
            promise_alignment=promise_alignment_payload(state.production_brief),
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


def _relink_existing_visual_requests(
    existing: AssetPlan,
    clips: tuple[Clip, ...],
    catalog: tuple[dict[str, Any], ...],
) -> dict[str, Any] | None:
    """Reuse a complete persisted plan when canonical character aliases are the only change."""
    by_clip = {
        request.beat_id: request
        for request in existing.requests
        if request.metadata.get("stage") == "visual" and request.beat_id
    }
    if set(by_clip) != {clip.clip_id for clip in clips}:
        return None
    relinked = {
        clip_id: relink_request_characters(request, catalog) for clip_id, request in by_clip.items()
    }
    if not any(
        relinked[clip_id].character_ids != by_clip[clip_id].character_ids
        for clip_id in by_clip
    ):
        return None
    return relinked


def _visual_asset_plan(
    existing: AssetPlan,
    *,
    clips: tuple[Clip, ...],
    requests_by_clip: dict[str, Any],
    metadata: dict[str, Any],
) -> AssetPlan:
    """Build an ordered, resumable visual request plan without touching other stages."""
    return AssetPlan(
        requests=(
            *(
                request
                for request in existing.requests
                if request.metadata.get("stage") not in {"visual", "characters"}
            ),
            *(requests_by_clip[clip.clip_id] for clip in clips if clip.clip_id in requests_by_clip),
        ),
        assets=existing.assets,
        metadata={**existing.metadata, **metadata},
    )


class VisualStageError(RuntimeError):
    """Raised when timed visual preparation cannot produce valid requests."""



