"""Direct timed-clip visual preparation."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any

from obify.agents import AgentRegistry
from obify.agents.runtime import agent_fallback_policy
from obify.domain import AssetPlan, Clip, ClipPlan, ScenePlan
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
from obify.pipeline.stages.prepare.characters.discovery import catalog_entries
from obify.pipeline.stages.prepare.visuals.casting import (
    _candidate_character_ids,
    _configured_character_catalog,
    relink_request_characters,
    _resolve_cast,
    _resolve_visible_character_ids,
)
from obify.pipeline.stages.prepare.visuals.boards import (
    load_storyboard_scene_checkpoint,
    write_storyboard_boards,
    write_storyboard_scene,
)
from obify.pipeline.stages.prepare.visuals.director import direct_clip_intent, direct_scene_storyboard
from obify.pipeline.stages.prepare.visuals.handoff import build_direct_visual_handoff
from obify.pipeline.stages.prepare.visuals.prompts import compile_visual_language
from obify.pipeline.stages.prepare.visuals.requests import (
    VISUAL_PROVIDER_PROMPT_CONTRACT_VERSION,
    request_from_clip,
)
from obify.pipeline.stages.prepare.visuals.store import VisualRequestStore
from obify.pipeline.stages.prepare.visuals.storyboard import (
    StoryboardBundle,
    apply_storyboard_to_clip,
    apply_scene_storyboard_intent,
    build_storyboard,
    repair_storyboard,
    retime_clips_for_storyboard,
    storyboard_metadata,
    validate_storyboard,
    visual_flow_enabled,
)
from obify.quality.visual_storyboard import scene_storyboard_findings, visual_storyboard_policy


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

        storyboard: StoryboardBundle | None = None
        storyboard_reviews: dict[str, dict[str, Any]] = {}
        if visual_flow_enabled(context.settings):
            retimed_clips = retime_clips_for_storyboard(context, state.clips.clips)
            if retimed_clips != state.clips.clips:
                state = state.with_clips(
                    ClipPlan(
                        clips=retimed_clips,
                        source="visual_storyboard_retimed",
                        metadata={
                            **state.clips.metadata,
                            "visual_flow_schema_version": 3,
                            "visual_retimed": True,
                            "seed_clip_count": len(state.clips.clips),
                        },
                    )
                )
            storyboard = build_storyboard(context, state)
            policy = visual_storyboard_policy(context.settings)
            storyboard_fingerprint = asset_request_stage_cache_fingerprint(
                context, state, self.name
            )
            if storyboard_fingerprint is None:
                raise VisualStageError("Visual storyboard planning requires a cache fingerprint.")
            director_required = _agent_storyboard_enabled(context.settings) or (
                storyboard.mode == "documentary" and policy.enabled
            )
            for scene in state.scenes:
                scene_clips = tuple(
                    clip for clip in state.clips.clips if clip.scene_id == scene.scene_id
                )
                if not scene_clips:
                    continue
                checkpoint = load_storyboard_scene_checkpoint(
                    context,
                    storyboard,
                    scene_id=scene.scene_id,
                    input_fingerprint=storyboard_fingerprint,
                )
                if checkpoint is not None:
                    storyboard = apply_scene_storyboard_intent(storyboard, checkpoint.intent)
                    storyboard_reviews[scene.scene_id] = checkpoint.review
                    emit_stage_activity(
                        context,
                        stage=self.name,
                        action="reusing accepted scene storyboard",
                        subject=scene.scene_id,
                        detail="checkpoint timing and fingerprint match",
                        prefix="Visual Direction",
                    )
                    continue
                if director_required:
                    intent, diagnostic = direct_scene_storyboard(
                        context,
                        state,
                        scene=scene,
                        clips=scene_clips,
                        agents=self.agents,
                        storyboard=_storyboard_agent_context(storyboard, scene.scene_id),
                    )
                    if diagnostic:
                        raise VisualStageError(
                            f"{scene.scene_id}: visual-director storyboard planning failed: {diagnostic!r}"
                        )
                    if intent is None:
                        raise VisualStageError(
                            f"{scene.scene_id}: visual-director storyboard planning is required."
                        )
                    storyboard = apply_scene_storyboard_intent(storyboard, intent)
                findings = ()
                repairs = 0
                if policy.enabled:
                    findings = scene_storyboard_findings(
                        next(item for item in storyboard.scenes if item.scene_id == scene.scene_id),
                        tuple(
                            card
                            for card in storyboard.shots_by_clip.values()
                            if card.scene_id == scene.scene_id
                        ),
                        policy,
                    )
                while findings and repairs < policy.repair_attempts:
                    intent, diagnostic = direct_scene_storyboard(
                        context,
                        state,
                        scene=scene,
                        clips=scene_clips,
                        agents=self.agents,
                        storyboard=_storyboard_agent_context(storyboard, scene.scene_id),
                        findings=findings,
                    )
                    if diagnostic or intent is None:
                        break
                    storyboard = apply_scene_storyboard_intent(storyboard, intent)
                    repairs += 1
                    findings = scene_storyboard_findings(
                        next(item for item in storyboard.scenes if item.scene_id == scene.scene_id),
                        tuple(
                            card
                            for card in storyboard.shots_by_clip.values()
                            if card.scene_id == scene.scene_id
                        ),
                        policy,
                    )
                storyboard_reviews[scene.scene_id] = {
                    "status": "approved" if not findings else "accepted_with_visual_flow_advisory",
                    "repair_attempts": repairs,
                    "findings": findings,
                }
                if findings and policy.block_on_unresolved:
                    raise VisualStageError(
                        f"{scene.scene_id}: storyboard remained weak after {repairs} repair attempt(s)"
                    )
                scene_errors = tuple(
                    error
                    for error in validate_storyboard(storyboard, state.clips.clips)
                    if error.startswith(f"{scene.scene_id}:")
                )
                if scene_errors:
                    raise VisualStageError(
                        "Storyboard flow is not safe for asset production: "
                        + "; ".join(scene_errors)
                    )
                write_storyboard_scene(
                    context,
                    storyboard,
                    scene_id=scene.scene_id,
                    review=storyboard_reviews[scene.scene_id],
                    input_fingerprint=storyboard_fingerprint,
                )
                emit_stage_activity(
                    context,
                    stage=self.name,
                    action="saved scene storyboard checkpoint",
                    subject=scene.scene_id,
                    detail="safe to resume at the next unfinished scene",
                    prefix="Visual Direction",
                )
            storyboard_errors = validate_storyboard(storyboard, state.clips.clips)
            if storyboard_errors:
                storyboard = repair_storyboard(storyboard, state.clips.clips)
                storyboard_errors = validate_storyboard(storyboard, state.clips.clips)
            if storyboard_errors:
                raise VisualStageError(
                    "Storyboard flow is not safe for asset production: " + "; ".join(storyboard_errors)
                )
            clips = tuple(
                apply_storyboard_to_clip(clip, storyboard.shots_by_clip[clip.clip_id])
                for clip in state.clips.clips
            )
            state = state.with_clips(
                ClipPlan(
                    clips=clips,
                    source="visual_storyboard",
                    metadata={
                        **state.clips.metadata,
                        "visual_flow_schema_version": 3,
                        "visual_story_mode": storyboard.mode,
                    },
                )
            )
            board_paths = write_storyboard_boards(
                context,
                storyboard,
                reviews=storyboard_reviews,
                input_fingerprint=storyboard_fingerprint,
            )
            state = state.with_artifact(
                "visual_storyboards",
                {"paths": board_paths, "scenes": storyboard_reviews},
            )
        else:
            clips = state.clips.clips
        existing = state.assets or AssetPlan()
        catalog = catalog_entries(state.characters) or _configured_character_catalog(context.settings)
        fingerprint = asset_request_stage_cache_fingerprint(context, state, self.name)
        request_store = VisualRequestStore(context)
        cached_by_clip = request_store.load(clips, input_fingerprint=fingerprint)
        completed_by_clip: dict[str, Any] = {}
        relinked = False
        if not cached_by_clip:
            relinked_requests = _relink_existing_visual_requests(existing, clips, catalog)
            if (
                relinked_requests is not None
                and _requests_have_shot_summaries(relinked_requests.values())
                and _requests_have_current_provider_prompt_contract(relinked_requests.values())
            ):
                cached_by_clip = relinked_requests
                relinked = True
        request_store.write_manifest(
            clips,
            completed_by_clip,
            input_fingerprint=fingerprint,
            promise_alignment=promise_alignment_payload(state.production_brief),
        )
        visual_language = compile_visual_language(context.settings)
        diagnostics: list[dict[str, Any]] = []
        directed_count = 0
        persistence = PipelineStatePersistence()
        recent_shot_history: list[dict[str, str]] = []
        for index, clip in enumerate(clips, start=1):
            if recent_shot_history and recent_shot_history[-1]["scene_id"] != clip.scene_id:
                recent_shot_history.clear()
            history = _recent_history_for_scene(recent_shot_history, clip.scene_id)
            history_fingerprint = _shot_history_fingerprint(history)
            cached = cached_by_clip.get(clip.clip_id)
            if cached is not None and _request_history_matches(cached, history_fingerprint):
                completed_by_clip[clip.clip_id] = cached
                _append_shot_history(recent_shot_history, cached)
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
                recent_shot_history=history,
                storyboard_shot=(storyboard.shots_by_clip.get(clip.clip_id) if storyboard else None),
            )
            directed_count += 1
            if diagnostic:
                diagnostics.append({**diagnostic, "clip_id": clip.clip_id})
                if (
                    agent_fallback_policy(context.settings) == "block"
                    and not visual_flow_enabled(context.settings)
                ):
                    # A strict run must stop at the clip that failed.  Earlier requests
                    # have already been persisted, while this fallback is deliberately
                    # not cached so a later resume can ask the provider again.
                    raise VisualStageError(
                        "Visual director fallback is blocked by policy for "
                        f"clip {clip.clip_id}. Failure diagnostic: {diagnostic!r}"
                    )
            agent_ids = tuple(agent_metadata.get("visible_character_ids") or ())
            if agent_ids:
                visible_ids = _resolve_visible_character_ids(
                    agent_intent={"visible_character_ids": agent_ids},
                    explicit=visible_ids,
                    candidates=candidates,
                    character_catalog=catalog,
                    texts=(clip.narration, clip.visual_brief),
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
                recent_shot_history_fingerprint=history_fingerprint,
                storyboard=(storyboard_metadata(storyboard.shots_by_clip[clip.clip_id]) if storyboard else None),
                scene_storyboard=(
                    _scene_storyboard_metadata(storyboard, clip.scene_id) if storyboard else None
                ),
            )
            _reject_repeated_shot_signature(request, history)
            completed_by_clip[clip.clip_id] = request
            _append_shot_history(recent_shot_history, request)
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
                    "visual_direction_status": "in_progress",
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
                "visual_direction_status": "completed",
                "visual_storyboard_status": (
                    "accepted_with_visual_flow_advisory"
                    if any(item["status"] != "approved" for item in storyboard_reviews.values())
                    else "approved"
                ) if storyboard_reviews else "not_applicable",
                **({"visual_storyboards": state.artifacts.get("visual_storyboards")} if "visual_storyboards" in state.artifacts else {}),
                "visual_cache_status": (
                    "relinked" if relinked else "reused" if directed_count == 0 else "directed"
                ),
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
        return build_direct_visual_handoff(
            context,
            state.with_assets(plan),
            storyboard=storyboard,
        )

    def _raise_if_blocked(
        self,
        context: PipelineContext,
        requests: tuple[Any, ...],
        diagnostics: list[dict[str, Any]] | None = None,
    ) -> None:
        found = list(diagnostics or [])
        for request in requests:
            found.extend(request.metadata.get("agent_diagnostics") or ())
        if (
            found
            and agent_fallback_policy(context.settings) == "block"
            and not visual_flow_enabled(context.settings)
        ):
            raise VisualStageError(
                "Visual director fallback is blocked by policy. "
                f"Failure diagnostics: {found!r}"
            )


def _scene_storyboard_metadata(storyboard: StoryboardBundle, scene_id: str) -> dict[str, Any]:
    scene = next(item for item in storyboard.scenes if item.scene_id == scene_id)
    cards = sorted(
        (card for card in storyboard.shots_by_clip.values() if card.scene_id == scene_id),
        key=lambda card: card.start_sec,
    )
    return {
        "scene_id": scene_id,
        "objective": scene.objective,
        "visual_arc": (scene.opening_state, scene.evidence_turn, scene.ending_state),
        "roles": tuple(card.visual_role for card in cards),
        "cards": tuple({"clip_id": card.clip_id, **storyboard_metadata(card)} for card in cards),
    }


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


def _requests_have_shot_summaries(requests: Any) -> bool:
    return all(_shot_summary_for_request(request) is not None for request in requests)


def _requests_have_current_provider_prompt_contract(requests: Any) -> bool:
    return all(
        isinstance(getattr(request, "metadata", None), dict)
        and request.metadata.get("visual_provider_prompt_contract_version")
        == VISUAL_PROVIDER_PROMPT_CONTRACT_VERSION
        for request in requests
    )


def _recent_history_for_scene(
    history: list[dict[str, str]], scene_id: str | None
) -> tuple[dict[str, str], ...]:
    return tuple(item for item in history if item["scene_id"] == (scene_id or ""))[-3:]


def _append_shot_history(history: list[dict[str, str]], request: Any) -> None:
    summary = _shot_summary_for_request(request)
    if summary is None:
        return
    history.append(
        {
            "clip_id": str(request.metadata.get("clip_id") or request.beat_id or request.request_id),
            "scene_id": str(request.scene_id or ""),
            **summary,
        }
    )


def _shot_summary_for_request(request: Any) -> dict[str, str] | None:
    metadata = getattr(request, "metadata", {})
    raw = metadata.get("shot_summary") if isinstance(metadata, dict) else None
    fields = ("dominant_subject", "primary_action", "setting", "framing", "visual_strategy")
    if not isinstance(raw, dict):
        return None
    summary = {
        field: str(raw[field]).strip()
        for field in fields
        if isinstance(raw.get(field), str) and str(raw[field]).strip()
    }
    return summary if len(summary) == len(fields) else None


def _shot_history_fingerprint(history: tuple[dict[str, str], ...]) -> str:
    encoded = json.dumps(history, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _request_history_matches(request: Any, expected_fingerprint: str) -> bool:
    metadata = getattr(request, "metadata", {})
    return (
        _shot_summary_for_request(request) is not None
        and isinstance(metadata, dict)
        and metadata.get("recent_shot_history_fingerprint") == expected_fingerprint
    )


def _reject_repeated_shot_signature(request: Any, history: tuple[dict[str, str], ...]) -> None:
    """Hard-stop three identical visual strategies before an image generation is paid for."""
    if request.metadata.get("intentional_hold") is True:
        return
    summary = _shot_summary_for_request(request)
    if summary is None or len(history) < 3:
        return
    signature = tuple(summary[key].casefold() for key in ("dominant_subject", "framing", "visual_strategy"))
    prior = tuple(
        tuple(item.get(key, "").casefold() for key in ("dominant_subject", "framing", "visual_strategy"))
        for item in history[-3:]
    )
    if all(item == signature for item in prior):
        raise VisualStageError(
            f"{request.request_id}: repeated dominant subject, framing, and visual strategy across "
            "the preceding three shots. Change the shot plan or mark intentional_hold."
        )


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


def _agent_storyboard_enabled(settings: dict[str, Any]) -> bool:
    flow = settings.get("visual_flow")
    return isinstance(flow, dict) and flow.get("agent_storyboard") is True


def _storyboard_agent_context(storyboard: StoryboardBundle, scene_id: str) -> dict[str, Any]:
    return {
        "story_mode": storyboard.mode,
        "episode_bible": {
            "camera_language": storyboard.bible.camera_language,
            "edit_rhythm": storyboard.bible.edit_rhythm,
            "recurring_motifs": storyboard.bible.recurring_prop_ids,
            "continuity_rules": storyboard.bible.composition_rules,
        },
        "scene_storyboard": {
            "scene_id": scene_id,
            "shots": [
                {"clip_id": card.clip_id, **storyboard_metadata(card)}
                for card in storyboard.shots_by_clip.values()
                if card.scene_id == scene_id
            ],
        },
    }



