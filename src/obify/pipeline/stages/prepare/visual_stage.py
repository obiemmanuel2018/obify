from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import asdict, is_dataclass
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    AgentResult,
    agent_failure_diagnostic,
    validated_intent,
)
from obify.agents.runtime import agent_fallback_policy, agent_timeout_sec, run_agent_with_timeout
from obify.domain import AssetPlan, AssetRequest, Clip, SceneBeat, ScenePlan
from obify.pipeline.creative_brief import (
    creative_brief_for_role,
    promise_alignment_metadata,
    promise_alignment_payload,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.strategy_handoff import (
    episode_strategy_from_state,
    episode_strategy_payload,
    strategy_handoff_metadata,
)
from obify.pipeline.stage_cache import (
    asset_request_stage_cache_fingerprint,
    cached_asset_requests_for_stage,
    merge_cached_asset_requests_for_stage,
    stamp_asset_requests_for_stage,
)
from obify.pipeline.stage_activity import emit_stage_activity
from obify.pipeline.state import PipelineState
from obify.research import evidence_packet_for_role


_COMPACT_DOCUMENTARY_ILLUSTRATION_PREFIX = (
    "Mature editorial documentary illustration: crisp ink outlines, muted blue/charcoal/currency-green "
    "palette, soft shadow depth."
)
_VERBOSE_DOCUMENTARY_ILLUSTRATION_PREFIX_RE = re.compile(
    r"^Mature editorial documentary illustration,\s*psychological explainer style:\s*stylized "
    r"semi-realistic recurring viewer avatar,\s*crisp black ink outlines,\s*cinematic contrast,\s*"
    r"soft shadow depth,\s*clean negative space,\s*muted blues,\s*charcoal,\s*warm skin tones,\s*"
    r"restrained currency green and red accents\.\s*",
    re.IGNORECASE,
)
_VERBOSE_AVOID_SENTENCE_RE = re.compile(
    r"\bAvoid\s+photorealism,\s*anime,\s*childish cartoon,\s*fashion model poses,\s*glamour lighting,\s*"
    r"luxury imagery,\s*and\s*cluttered readable text\.\s*",
    re.IGNORECASE,
)
_VISUAL_STYLE_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\brealistic documentary photo\b", re.IGNORECASE),
        "observational documentary-style illustration",
    ),
    (re.compile(r"\bdocumentary photo\b", re.IGNORECASE), "documentary-style illustration"),
    (re.compile(r"\bphotorealistic\b", re.IGNORECASE), "high-detail illustrated"),
    (re.compile(r"\bphotorealism\b", re.IGNORECASE), "live-action realism"),
    (re.compile(r"\bphotographic\b", re.IGNORECASE), "illustrated"),
)
_ANATOMY_RISK_RE = re.compile(
    r"\b("
    r"adult|avatar|boy|character|child|face|father|finger|girl|hand|hands|man|mother|person|people|"
    r"viewer|woman|wrist"
    r")\b",
    re.IGNORECASE,
)
_ANATOMY_GUARD_RE = re.compile(
    r"\b("
    r"anatomy guard|at most two visible hands|no more than two visible hands|no stray hands|"
    r"no duplicate hands|disconnected hands|duplicated limbs|lower-left sleeve|third arm|two left hands|"
    r"mirrored hands|distinct natural poses"
    r")\b",
    re.IGNORECASE,
)
_ANATOMY_GUARD = (
    "Anatomy guard: each visible person has no more than two visible hands; every hand connects to a "
    "believable wrist and arm; left/right handedness must match the attached arm; no mirrored duplicate "
    "hands, two-left-hands errors, stray lower-frame hands, or extra limbs. If both hands are visible, give "
    "them distinct natural poses instead of matching curls or mirrored grips."
)
_NEGATIVE_ANATOMY_GUARDS = (
    "distorted hands",
    "extra hands",
    "extra fingers",
    "duplicated limbs",
    "stray hands",
    "disconnected hands",
    "third arm",
    "lower-left sleeve",
    "lower-left forearm",
    "two left hands",
    "two right hands",
    "mirrored hands",
    "backwards hands",
    "unnatural hand pose",
    "matching hand poses",
    "mirrored grip",
)


class VisualStageError(RuntimeError):
    """Raised when required visual direction cannot be trusted."""


@dataclass(frozen=True)
class VisualStage:
    """Turn timed scenes and beats into image/video asset requests."""

    agents: AgentRegistry | None = None
    name: str = "visual"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        existing = state.assets or AssetPlan()
        input_fingerprint = asset_request_stage_cache_fingerprint(context, state, self.name)
        existing_stage_requests = tuple(
            request for request in existing.requests if request.metadata.get("stage") == self.name
        )
        if existing_stage_requests:
            _raise_if_agent_fallback_blocked(
                context.settings, _diagnostics_from_requests(existing_stage_requests)
            )
            return state
        cached_requests = cached_asset_requests_for_stage(
            context,
            stage_name=self.name,
            input_fingerprint=input_fingerprint,
        )
        if cached_requests:
            _raise_if_agent_fallback_blocked(
                context.settings, _diagnostics_from_requests(cached_requests)
            )
            plan = merge_cached_asset_requests_for_stage(
                existing,
                stage_name=self.name,
                cached_requests=cached_requests,
                metadata={
                    "visual_request_count": len(cached_requests),
                    "visual_cache_status": "reused",
                    **strategy_handoff_metadata(episode_strategy_from_state(state)),
                },
            )
            return state.with_assets(plan).with_artifact(
                "visual_stage_cache",
                {
                    "status": "reused",
                    "stage": self.name,
                    "fingerprint": input_fingerprint,
                    "request_count": len(cached_requests),
                },
            )

        episode = state.require_episode()
        timing = state.require_timing()
        character_catalog = _configured_character_catalog(context.settings)
        visual_language = _compile_visual_language(context.settings)
        promise_alignment = promise_alignment_payload(state.production_brief)
        if state.clips is not None and state.clips.clips:
            scene_clip_intents, diagnostics, agent_call_count = self._agent_intents_for_clip_plan(
                context, state
            )
            built_requests = []
            for index, clip in enumerate(state.clips.clips, start=1):
                scene = _scene_for_clip(state.scenes, clip)
                agent_intent = scene_clip_intents.get(clip.clip_id)
                diagnostic = _diagnostic_for_scene(diagnostics, clip.scene_id)
                built_requests.append(
                    _request_from_clip(
                        clip=clip,
                        index=index,
                        scene=scene,
                        tone=episode.tone,
                        language=episode.language,
                        agent_intent=agent_intent,
                        agent_diagnostic=diagnostic,
                        character_catalog=character_catalog,
                        visual_language=visual_language,
                        promise_alignment=promise_alignment,
                    )
                )
            requests = tuple(built_requests)
            visual_source = "clip_plan"
        else:
            built_requests = []
            diagnostics = []
            agent_call_count = 0
            for index, (scene, beat) in enumerate(_iter_visual_beats(state.scenes), start=1):
                agent_intent, diagnostic = self._agent_intent(context, scene, beat, state=state)
                if self.agents is not None and self.agents.get("visual_director") is not None:
                    agent_call_count += 1
                if diagnostic:
                    diagnostics.append(diagnostic)
                built_requests.append(
                    _request_from_beat(
                        scene=scene,
                        beat=beat,
                        index=index,
                        tone=episode.tone,
                        language=episode.language,
                        agent_intent=agent_intent,
                        agent_diagnostic=diagnostic,
                        character_catalog=character_catalog,
                        visual_language=visual_language,
                        promise_alignment=promise_alignment,
                    )
                )
            requests = tuple(built_requests)
            visual_source = "scene_beats"
        plan = AssetPlan(
            requests=(
                *(
                    request
                    for request in existing.requests
                    if request.metadata.get("stage") != self.name
                ),
                *requests,
            ),
            assets=existing.assets,
            metadata={
                **existing.metadata,
                "stage": self.name,
                "visual_source": visual_source,
                "timing_duration_sec": timing.duration_sec,
                "request_count": len(requests),
                "visual_request_count": len(requests),
                "visual_agent_call_count": agent_call_count,
                **promise_alignment_metadata(state.production_brief),
                **strategy_handoff_metadata(episode_strategy_from_state(state)),
                **({"agent_diagnostics": tuple(diagnostics)} if diagnostics else {}),
            },
        )
        _raise_if_agent_fallback_blocked(context.settings, diagnostics)
        plan = stamp_asset_requests_for_stage(
            plan, stage_name=self.name, input_fingerprint=input_fingerprint
        )
        return state.with_assets(plan)

    def _agent_intent(
        self,
        context: PipelineContext,
        scene: ScenePlan,
        beat: SceneBeat,
        *,
        state: PipelineState,
    ) -> tuple[dict[str, Any] | None, dict | None]:
        agent = self.agents.get("visual_director") if self.agents is not None else None
        if agent is None:
            return None, None
        agent_input = AgentInput(
            role="visual_director",
            creative_brief=creative_brief_for_role(context, state, "visual_director"),
            task="Create visual generation intent for a timed scene beat.",
            context={
                "scene_id": scene.scene_id,
                "scene_title": scene.title,
                "scene_role": scene.role,
                "beat_id": beat.beat_id,
                "beat_description": beat.description,
                "narration": scene.narration,
                "start_sec": beat.start_sec,
                "end_sec": beat.end_sec,
                "candidate_character_ids": beat.metadata.get("candidate_character_ids")
                or beat.metadata.get("character_ids")
                or beat.metadata.get("visible_characters")
                or (),
                "character_catalog": _configured_character_catalog(context.settings),
                "visual_language": _compile_visual_language(context.settings),
                "source_path": beat.metadata.get("source_path"),
                "selected_existing_media": beat.metadata.get("selected_existing_media"),
                "promise_alignment": promise_alignment_payload(state.production_brief),
                "episode_strategy": episode_strategy_payload(episode_strategy_from_state(state)),
                "research_packet": evidence_packet_for_role(
                    state.research,
                    "visual_director",
                    focus_text=_visual_focus_text(scene=scene, beat=beat),
                    source_ids=beat.metadata.get("source_ids") or scene.metadata.get("source_ids"),
                    claim_ids=beat.metadata.get("claim_ids") or scene.metadata.get("claim_ids"),
                ),
            },
            constraints=(
                "match narration",
                "fit scene timing",
                "use promise_alignment when supplied: make the hero subject, visual click object, and payoff visible without misleading the viewer",
                "when episode_strategy is supplied, prioritize its visual proof opportunities and preserve its constraints",
                "use compact style anchors; spend most prompt words on the clip-specific subject, framing, mood, and continuity",
                "for illustrated identities, use documentary-style illustration, not photo/photographic/photorealistic positive style terms",
                "keep one hero subject with two to four supporting props; omit non-executable rationale",
                "treat the character catalog as available cast, not required cast",
                "return visible_character_ids and typed cast; use empty lists when no person or ensemble is visible",
                "choose reuse_existing or import only when source_path is concrete",
            ),
        )
        try:
            result = run_agent_with_timeout(
                agent,
                agent_input,
                timeout_sec=agent_timeout_sec(context.settings),
            )
        except Exception as exc:
            return None, agent_failure_diagnostic(
                AgentResult(),
                role="visual_director",
                source="visual_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic visual prompt",
            )
        try:
            intent = validated_intent(result, role="visual_director", required_keys=("prompt",))
            beat_candidates = _explicit_character_ids(
                beat.metadata.get("candidate_character_ids")
                or beat.metadata.get("character_ids")
                or beat.metadata.get("visible_characters")
                or ()
            )
            _validate_visual_director_intent(
                intent,
                allowed_character_ids=tuple(
                    dict.fromkeys((*_configured_character_ids(context.settings), *beat_candidates))
                ),
            )
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="visual_director",
                source="visual_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic visual prompt",
            )
        return _visual_agent_metadata(intent), None

    def _agent_intents_for_clip_plan(
        self,
        context: PipelineContext,
        state: PipelineState,
    ) -> tuple[dict[str, dict[str, Any]], list[dict], int]:
        agent = self.agents.get("visual_director") if self.agents is not None else None
        if agent is None or state.clips is None:
            return {}, [], 0
        intents: dict[str, dict[str, Any]] = {}
        diagnostics: list[dict] = []
        agent_call_count = 0
        scene_batches = tuple(
            _SceneVisualBatch(scene_id, clips, _scene_by_id(state.scenes, scene_id))
            for scene_id, clips in _clips_by_scene(state.clips.clips).items()
        )
        pending: list[_SceneVisualBatch] = []
        cached_scene_count = 0
        for batch in scene_batches:
            cached = _load_cached_scene_visual_direction(context, state, batch=batch)
            if cached is not None:
                intents.update(cached)
                cached_scene_count += 1
                _visual_subprogress(
                    context,
                    "CACHE",
                    batch.scene_id,
                    detail=f"{len(cached)} clip direction(s)",
                )
                continue
            pending.append(batch)

        uncached_scene_count = len(pending)
        completed_offset = 0
        max_workers = _visual_director_parallelism(context.settings, scene_count=len(pending))
        if scene_batches:
            _visual_subprogress(
                context,
                "BATCH",
                f"{len(scene_batches)} scene(s)",
                detail=f"{cached_scene_count} cached | {len(pending)} to run | parallel {max_workers}",
            )

        # Prove the provider and response contract before launching a parallel wave. Otherwise a
        # systematic failure can spend time and money on every scene before reporting the error.
        if pending and agent_fallback_policy(context.settings) == "block":
            canary = pending.pop(0)
            _visual_subprogress(
                context,
                "RUN",
                canary.scene_id,
                detail=f"first-batch check | {len(canary.clips)} clip(s)",
            )
            result = _run_scene_visual_batch(
                context, state, agent, batch=canary, stage_name=self.name
            )
            agent_call_count += 1
            if result.diagnostic is not None:
                failure_path = _write_scene_visual_failure(
                    context, state, batch=canary, diagnostic=result.diagnostic
                )
                _visual_subprogress(
                    context,
                    "BLOCK",
                    canary.scene_id,
                    progress=f"1/{uncached_scene_count}",
                    detail=f"recorded {failure_path.name}; remaining batches not started",
                )
                _raise_if_agent_fallback_blocked(
                    context.settings,
                    [result.diagnostic],
                    failure_path=failure_path,
                )
            intents.update(result.intents)
            _write_cached_scene_visual_direction(
                context, state, batch=canary, intents=result.intents
            )
            _visual_subprogress(
                context,
                "DONE",
                canary.scene_id,
                progress=f"1/{uncached_scene_count}",
                detail="first-batch check passed",
            )
            completed_offset = 1
        if max_workers <= 1 or len(pending) <= 1:
            for completed, batch in enumerate(pending, start=1):
                _visual_subprogress(
                    context, "RUN", batch.scene_id, detail=f"{len(batch.clips)} clip(s)"
                )
                result = _run_scene_visual_batch(
                    context, state, agent, batch=batch, stage_name=self.name
                )
                agent_call_count += 1
                if result.diagnostic is not None:
                    diagnostics.append(result.diagnostic)
                    _visual_subprogress(
                        context,
                        "FAIL",
                        batch.scene_id,
                        progress=f"{completed + completed_offset}/{uncached_scene_count}",
                    )
                    continue
                intents.update(result.intents)
                _write_cached_scene_visual_direction(
                    context, state, batch=batch, intents=result.intents
                )
                _visual_subprogress(
                    context,
                    "DONE",
                    batch.scene_id,
                    progress=f"{completed + completed_offset}/{uncached_scene_count}",
                )
        else:
            by_index = {batch.scene_id: index for index, batch in enumerate(scene_batches)}
            ordered_results: list[_SceneVisualBatchResult] = []
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {}
                next_batch_index = 0

                def submit_next() -> bool:
                    nonlocal next_batch_index
                    if next_batch_index >= len(pending):
                        return False
                    batch = pending[next_batch_index]
                    future = executor.submit(
                        _run_scene_visual_batch,
                        context,
                        state,
                        agent,
                        batch=batch,
                        stage_name=self.name,
                    )
                    futures[future] = batch
                    next_batch_index += 1
                    return True

                for _ in range(min(max_workers, len(pending))):
                    if submit_next():
                        agent_call_count += 1
                completed = 0
                active_preview = ", ".join(batch.scene_id for batch in pending[:max_workers])
                queued_count = max(0, len(pending) - max_workers)
                _visual_subprogress(
                    context,
                    "RUN",
                    active_preview,
                    detail=f"{queued_count} queued" if queued_count else None,
                )
                while futures:
                    done, _ = wait(tuple(futures), timeout=20.0, return_when=FIRST_COMPLETED)
                    if not done:
                        _visual_subprogress(
                            context,
                            "WAIT",
                            "scene batches",
                            progress=f"{completed + completed_offset}/{uncached_scene_count}",
                        )
                        continue
                    completed_results: list[tuple[Future, _SceneVisualBatchResult]] = []
                    try:
                        for future in sorted(
                            done,
                            key=lambda item: by_index[futures[item].scene_id],
                        ):
                            completed_results.append((future, future.result()))
                    except Exception:
                        for future in futures:
                            future.cancel()
                        raise
                    for future, result in completed_results:
                        batch = futures.pop(future)
                        completed += 1
                        ordered_results.append(result)
                        if result.diagnostic is None:
                            _write_cached_scene_visual_direction(
                                context, state, batch=batch, intents=result.intents
                            )
                            _visual_subprogress(
                                context,
                                "DONE",
                                result.scene_id,
                                progress=f"{completed + completed_offset}/{uncached_scene_count}",
                            )
                        else:
                            _visual_subprogress(
                                context,
                                "FAIL",
                                result.scene_id,
                                progress=f"{completed + completed_offset}/{uncached_scene_count}",
                            )
                    for _ in completed_results:
                        if submit_next():
                            agent_call_count += 1
            for result in sorted(ordered_results, key=lambda item: by_index.get(item.scene_id, 0)):
                if result.diagnostic is not None:
                    diagnostics.append(result.diagnostic)
                    continue
                intents.update(result.intents)
        return intents, diagnostics, agent_call_count

    def _agent_intent_for_clip(
        self,
        context: PipelineContext,
        clip: Clip,
        *,
        scene: ScenePlan | None,
        state: PipelineState,
    ) -> tuple[dict[str, Any] | None, dict | None]:
        if self.agents is None or self.agents.get("visual_director") is None:
            return None, None
        result = self.agents.run(
            AgentInput(
                role="visual_director",
                creative_brief=creative_brief_for_role(context, state, "visual_director"),
                task="Create visual generation prompt for a timed clip.",
                context={
                    "clip_id": clip.clip_id,
                    "scene_id": clip.scene_id,
                    "scene_title": clip.metadata.get("scene_title"),
                    "scene_role": clip.metadata.get("scene_role"),
                    "narration": clip.narration,
                    "visual_brief": clip.visual_brief,
                    "start_sec": clip.start_sec,
                    "end_sec": clip.end_sec,
                    "candidate_character_ids": _candidate_character_ids(clip),
                    "visible_character_ids": clip.character_ids,
                    "motion_style": clip.motion_style,
                    "source_path": clip.metadata.get("source_path"),
                    "selected_existing_media": clip.metadata.get("selected_existing_media"),
                    "promise_alignment": promise_alignment_payload(state.production_brief),
                    "episode_strategy": episode_strategy_payload(
                        episode_strategy_from_state(state)
                    ),
                    "research_packet": evidence_packet_for_role(
                        state.research,
                        "visual_director",
                        focus_text=_clip_focus_text(clip=clip, scene=scene),
                        source_ids=clip.metadata.get("source_ids")
                        or (scene.metadata.get("source_ids") if scene is not None else None),
                        claim_ids=clip.metadata.get("claim_ids")
                        or (scene.metadata.get("claim_ids") if scene is not None else None),
                    ),
                },
                constraints=(
                    "match narration",
                    "use promise_alignment when supplied: make the hero subject, visual click object, and payoff visible without misleading the viewer",
                    "when episode_strategy is supplied, prioritize its visual proof opportunities and preserve its constraints",
                    "use compact style anchors; spend most prompt words on the clip-specific subject, framing, mood, and continuity",
                    "for illustrated identities, use documentary-style illustration, not photo/photographic/photorealistic positive style terms",
                    "keep one hero subject with two to four supporting props; omit non-executable rationale",
                    "treat candidate characters as available cast, not required cast",
                    "return visible_character_ids and typed cast; use empty lists when no person or ensemble is visible",
                    "choose reuse_existing or import only when source_path is concrete",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="visual_director", required_keys=("prompt",))
            _validate_visual_director_intent(
                intent, allowed_character_ids=_candidate_character_ids(clip)
            )
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="visual_director",
                source="visual_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic visual prompt",
            )
        return _visual_agent_metadata(intent), None


@dataclass(frozen=True)
class _SceneVisualBatch:
    scene_id: str
    clips: tuple[Clip, ...]
    scene: ScenePlan | None


@dataclass(frozen=True)
class _SceneVisualBatchResult:
    scene_id: str
    intents: dict[str, dict[str, Any]]
    diagnostic: dict | None = None


def _run_scene_visual_batch(
    context: PipelineContext,
    state: PipelineState,
    agent,
    *,
    batch: _SceneVisualBatch,
    stage_name: str,
) -> _SceneVisualBatchResult:
    agent_input = AgentInput(
        role="visual_director",
        creative_brief=creative_brief_for_role(context, state, "visual_director"),
        task="Create visual generation direction for all timed clips in one scene.",
        context={
            "scene_id": batch.scene_id,
            "scene_title": batch.scene.title if batch.scene is not None else None,
            "scene_role": batch.scene.role if batch.scene is not None else None,
            "scene_narration": batch.scene.narration if batch.scene is not None else None,
            "promise_alignment": promise_alignment_payload(state.production_brief),
            "episode_strategy": episode_strategy_payload(episode_strategy_from_state(state)),
            "character_catalog": _configured_character_catalog(context.settings),
            "visual_language": _compile_visual_language(context.settings),
            "clips": tuple(
                _clip_agent_context(clip, scene=batch.scene, state=state) for clip in batch.clips
            ),
            "research_packet": evidence_packet_for_role(
                state.research,
                "visual_director",
                focus_text=_scene_clip_focus_text(clips=batch.clips, scene=batch.scene),
                source_ids=_scene_clip_metadata_values(
                    batch.clips, scene=batch.scene, key="source_ids"
                ),
                claim_ids=_scene_clip_metadata_values(
                    batch.clips, scene=batch.scene, key="claim_ids"
                ),
            ),
        },
        constraints=(
            "return clip_directions with one item per supplied clip_id",
            "match narration and exact clip timing",
            "use each clip's visual_beat_role and visual_beat_reason to decide what must be visible",
            "preserve semantic progression across the scene: hook, question, evidence, turn, consequence, payoff",
            "use promise_alignment when supplied: keep the visual click object and viewer promise present across the scene progression",
            "when episode_strategy is supplied, place its required visual proof in the strongest relevant hook, evidence, or payoff clip",
            "make all clip prompts feel like one coherent scene",
            "treat the character catalog as available cast, not required cast",
            "return visible_character_ids and typed cast for every clip; use empty lists when no person or ensemble is visible",
            "use compact style anchors; spend most prompt words on the clip-specific subject, framing, mood, and continuity",
            "for illustrated identities, use documentary-style illustration, not photo/photographic/photorealistic positive style terms",
            "keep one hero subject with two to four supporting props; omit non-executable rationale",
            "choose reuse_existing or import only when source_path is concrete",
        ),
    )
    try:
        result = run_agent_with_timeout(
            agent,
            agent_input,
            timeout_sec=agent_timeout_sec(context.settings),
        )
    except Exception as exc:
        return _SceneVisualBatchResult(
            scene_id=batch.scene_id,
            intents={},
            diagnostic={
                **agent_failure_diagnostic(
                    AgentResult(),
                    role="visual_director",
                    source="visual_director_agent",
                    error=exc,
                    stage=stage_name,
                    fallback="deterministic visual prompts for this scene",
                ),
                "scene_id": batch.scene_id,
            },
        )
    try:
        intent = validated_intent(result, role="visual_director")
        _validate_visual_director_scene_intent(
            intent,
            clip_ids=tuple(clip.clip_id for clip in batch.clips),
            allowed_character_ids_by_clip={
                clip.clip_id: _allowed_character_ids(context.settings, clip) for clip in batch.clips
            },
        )
    except AgentContractError as exc:
        return _SceneVisualBatchResult(
            scene_id=batch.scene_id,
            intents={},
            diagnostic={
                **agent_failure_diagnostic(
                    result,
                    role="visual_director",
                    source="visual_director_agent",
                    error=exc,
                    stage=stage_name,
                    fallback="deterministic visual prompts for this scene",
                ),
                "scene_id": batch.scene_id,
            },
        )
    return _SceneVisualBatchResult(
        scene_id=batch.scene_id,
        intents=_clip_intents_from_scene_intent(intent, clips=batch.clips),
    )


def _load_cached_scene_visual_direction(
    context: PipelineContext,
    state: PipelineState,
    *,
    batch: _SceneVisualBatch,
) -> dict[str, dict[str, Any]] | None:
    path = _scene_visual_cache_path(context, batch.scene_id)
    if not path.exists():
        return None
    try:
        data = context.manifests.read_json(path)
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    if data.get("kind") != "obify.v2.visual_director_scene_cache":
        return None
    if data.get("schema") != 2:
        return None
    if data.get("fingerprint") != _scene_visual_cache_fingerprint(context, state, batch=batch):
        return None
    intents = data.get("intents")
    if not isinstance(intents, dict):
        return None
    clip_ids = {clip.clip_id for clip in batch.clips}
    if set(intents) != clip_ids:
        return None
    if any(
        "visible_character_ids" not in intent
        for intent in intents.values()
        if isinstance(intent, dict)
    ):
        return None
    cached_intents = {
        str(clip_id): _visual_agent_metadata(intent)
        for clip_id, intent in intents.items()
        if isinstance(intent, dict)
    }
    if set(cached_intents) != clip_ids:
        return None
    return cached_intents


def _write_cached_scene_visual_direction(
    context: PipelineContext,
    state: PipelineState,
    *,
    batch: _SceneVisualBatch,
    intents: dict[str, dict[str, Any]],
) -> None:
    context.manifests.write_json(
        _scene_visual_cache_path(context, batch.scene_id),
        {
            "kind": "obify.v2.visual_director_scene_cache",
            "schema": 2,
            "scene_id": batch.scene_id,
            "clip_ids": tuple(clip.clip_id for clip in batch.clips),
            "fingerprint": _scene_visual_cache_fingerprint(context, state, batch=batch),
            "intents": intents,
        },
    )


def _write_scene_visual_failure(
    context: PipelineContext,
    state: PipelineState,
    *,
    batch: _SceneVisualBatch,
    diagnostic: dict,
) -> Path:
    fingerprint = _scene_visual_cache_fingerprint(context, state, batch=batch)
    path = (
        context.project.plans_dir
        / "visual-director-failures"
        / f"{_safe_cache_name(batch.scene_id)}-{fingerprint[:12]}.json"
    )
    context.manifests.write_json(
        path,
        {
            "kind": "obify.v2.visual_director_scene_failure",
            "schema": 1,
            "scene_id": batch.scene_id,
            "clip_ids": tuple(clip.clip_id for clip in batch.clips),
            "fingerprint": fingerprint,
            "diagnostic": diagnostic,
        },
    )
    return path


def _scene_visual_cache_path(context: PipelineContext, scene_id: str) -> Path:
    return (
        context.project.plans_dir / "visual-director-scenes" / f"{_safe_cache_name(scene_id)}.json"
    )


def _scene_visual_cache_matches_persisted_requests(
    state: PipelineState,
    *,
    batch: _SceneVisualBatch,
    intents: dict[str, dict[str, Any]],
) -> bool:
    if state.assets is None:
        return False
    visual_requests = {
        str(request.metadata.get("clip_id")): request
        for request in state.assets.requests
        if request.metadata.get("stage") == "visual"
        and request.scene_id == batch.scene_id
        and isinstance(request.metadata.get("clip_id"), str)
    }
    if set(visual_requests) != {clip.clip_id for clip in batch.clips}:
        return False
    for clip_id, intent in intents.items():
        request = visual_requests.get(clip_id)
        if request is None:
            return False
        cached_prompt = _string_or_none(intent.get("prompt"))
        request_prompt = _string_or_none(
            request.metadata.get("visual_director_prompt")
        ) or _string_or_none(request.prompt)
        if cached_prompt is None or request_prompt != cached_prompt:
            return False
    return True


def _scene_visual_cache_fingerprint(
    context: PipelineContext,
    state: PipelineState,
    *,
    batch: _SceneVisualBatch,
) -> str:
    payload = {
        "schema": 2,
        "stage": "visual_director_scene",
        "episode_id": context.episode_id,
        "settings": _visual_direction_cache_settings(context.settings),
        "scene": batch.scene,
        "clips": batch.clips,
        "research": state.research,
    }
    encoded = json.dumps(_jsonable(payload), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _visual_direction_cache_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Return only settings that can change Visual Director output."""

    agents = settings.get("agents") if isinstance(settings.get("agents"), dict) else {}
    roles = agents.get("roles") if isinstance(agents.get("roles"), dict) else {}
    models = settings.get("models") if isinstance(settings.get("models"), dict) else {}
    creative = models.get("creative") if isinstance(models.get("creative"), dict) else {}
    role_models = creative.get("roles") if isinstance(creative.get("roles"), dict) else {}
    generation = settings.get("generation") if isinstance(settings.get("generation"), dict) else {}
    image_generation = generation.get("image") if isinstance(generation.get("image"), dict) else {}
    video_generation = generation.get("video") if isinstance(generation.get("video"), dict) else {}
    return {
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
        "video_model": video_generation.get("model"),
    }


def _visual_director_parallelism(settings: dict[str, Any], *, scene_count: int) -> int:
    if scene_count <= 1:
        return 1
    candidates = (
        _nested_setting(settings, ("agents", "visual_director", "max_parallel_scene_batches")),
        _nested_setting(settings, ("visual_director", "max_parallel_scene_batches")),
        _nested_setting(settings, ("agents", "max_parallel_visual_scene_batches")),
    )
    for value in candidates:
        parsed = _positive_int_or_none(value)
        if parsed is not None:
            return max(1, min(parsed, scene_count))
    return min(4, scene_count)


def _visual_subprogress(
    context: PipelineContext,
    status: str,
    subject: str,
    *,
    progress: str | None = None,
    detail: str | None = None,
) -> None:
    status = status.upper()
    action = _visual_progress_action(status)
    emit_stage_activity(
        context,
        stage="visual",
        action=action,
        subject=subject,
        progress=progress,
        detail=detail,
        status=status.lower(),
        prefix="Visual Director",
    )


def _visual_progress_action(status: str) -> str:
    return {
        "BATCH": "batching scene directions",
        "CACHE": "reusing cached direction",
        "RUN": "asking visual director",
        "WAIT": "waiting for scene batch",
        "DONE": "saved visual direction",
        "FAIL": "using fallback direction",
        "BLOCK": "stopping after failed first batch",
    }.get(status, "working")


def _nested_setting(settings: dict[str, Any], path: tuple[str, ...]) -> Any:
    value: Any = settings
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _positive_int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip():
        try:
            parsed = int(value)
        except ValueError:
            return None
        return parsed if parsed > 0 else None
    return None


def _safe_cache_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip())
    return cleaned.strip("-") or "scene"


def _jsonable(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return _jsonable(asdict(value))
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _iter_visual_beats(scenes: tuple[ScenePlan, ...]) -> tuple[tuple[ScenePlan, SceneBeat], ...]:
    return tuple(
        (scene, beat)
        for scene in scenes
        for beat in scene.beats
        if beat.kind in {"image", "video", "broll", "graphic"}
    )


def _raise_if_agent_fallback_blocked(
    settings: dict[str, Any],
    diagnostics: list[dict],
    *,
    failure_path: Path | None = None,
) -> None:
    if not diagnostics or agent_fallback_policy(settings) != "block":
        return
    reasons = tuple(
        str(item.get("reason") or item.get("message") or "unknown agent failure")
        for item in diagnostics
    )
    scene_ids = tuple(str(item.get("scene_id")) for item in diagnostics if item.get("scene_id"))
    location = f" scene(s): {', '.join(scene_ids)}." if scene_ids else ""
    failure_record = f" Failure record: {failure_path}." if failure_path is not None else ""
    raise VisualStageError(
        "Visual Director failed while agents.fallback_policy is block."
        f"{location} Reason(s): {'; '.join(reasons[:3])}.{failure_record}"
    )


def _diagnostics_from_requests(requests: tuple[AssetRequest, ...]) -> list[dict]:
    diagnostics: list[dict] = []
    for request in requests:
        raw = request.metadata.get("agent_diagnostics")
        if isinstance(raw, dict):
            raw = (raw,)
        if isinstance(raw, (list, tuple)):
            for item in raw:
                if isinstance(item, dict):
                    diagnostics.append(item)
    return diagnostics


def _request_from_beat(
    *,
    scene: ScenePlan,
    beat: SceneBeat,
    index: int,
    tone: str | None,
    language: str,
    agent_intent: dict[str, Any] | None,
    agent_diagnostic: dict | None,
    character_catalog: tuple[dict[str, Any], ...],
    visual_language: dict[str, Any],
    promise_alignment: dict[str, str],
) -> AssetRequest:
    kind = "video" if beat.kind in {"video", "broll"} else "image"
    duration_sec = None
    if beat.start_sec is not None and beat.end_sec is not None:
        duration_sec = max(0.0, round(beat.end_sec - beat.start_sec, 2))
    prompt = _agent_prompt(agent_intent) or _default_prompt(scene=scene, beat=beat, tone=tone)
    candidate_character_ids = _explicit_character_ids(
        beat.metadata.get("candidate_character_ids")
        or beat.metadata.get("character_ids")
        or beat.metadata.get("visible_characters")
        or ()
    )
    character_ids = _resolve_visible_character_ids(
        agent_intent=agent_intent,
        explicit=beat.metadata.get("visible_character_ids"),
        candidates=candidate_character_ids,
        character_catalog=character_catalog,
        texts=(beat.description,),
    )
    cast = _resolve_cast(
        agent_intent=agent_intent,
        explicit=beat.metadata.get("cast"),
        character_ids=character_ids,
    )
    prompt = _prompt_with_characters(prompt, character_ids)
    prompt = _prompt_with_visual_language(
        prompt, visual_language, include_human=bool(character_ids) or _prompt_contains_human(prompt)
    )
    return AssetRequest(
        request_id=f"visual-{index:03d}",
        kind=kind,
        scene_id=scene.scene_id,
        beat_id=beat.beat_id,
        script_segment_id=beat.script_segment_id,
        prompt=prompt,
        duration_sec=duration_sec,
        style_tags=_visual_language_style_tags(visual_language, tone=tone, language=language),
        metadata={
            **beat.metadata,
            "stage": "visual",
            "scene_role": scene.role,
            "start_sec": beat.start_sec,
            "end_sec": beat.end_sec,
            "candidate_character_ids": candidate_character_ids,
            "visible_character_ids": character_ids,
            "character_ids": character_ids,
            "visible_characters": character_ids,
            "cast": cast,
            "visual_language": visual_language,
            **({"promise_alignment": promise_alignment} if promise_alignment else {}),
            **_visual_agent_request_metadata(agent_intent),
            **({"visual_director_prompt": prompt} if agent_intent is not None else {}),
            **({"agent_diagnostics": (agent_diagnostic,)} if agent_diagnostic else {}),
        },
    )


def _request_from_clip(
    *,
    clip: Clip,
    index: int,
    scene: ScenePlan | None,
    tone: str | None,
    language: str,
    agent_intent: dict[str, Any] | None,
    agent_diagnostic: dict | None,
    character_catalog: tuple[dict[str, Any], ...],
    visual_language: dict[str, Any],
    promise_alignment: dict[str, str],
) -> AssetRequest:
    kind = "video" if clip.kind in {"video", "broll"} else "image"
    request_id = f"visual-{index:03d}"
    prompt = _agent_prompt(agent_intent) or _default_clip_prompt(
        clip=clip,
        scene=scene,
        tone=tone,
    )
    candidate_character_ids = _candidate_character_ids(clip)
    character_ids = _resolve_visible_character_ids(
        agent_intent=agent_intent,
        explicit=clip.character_ids or clip.metadata.get("visible_character_ids"),
        candidates=candidate_character_ids,
        character_catalog=character_catalog,
        texts=(clip.narration, clip.visual_brief),
    )
    cast = _resolve_cast(
        agent_intent=agent_intent,
        explicit=clip.metadata.get("cast"),
        character_ids=character_ids,
    )
    prompt = _prompt_with_characters(prompt, character_ids)
    prompt = _prompt_with_visual_language(
        prompt, visual_language, include_human=bool(character_ids) or _prompt_contains_human(prompt)
    )
    return AssetRequest(
        request_id=request_id,
        kind=kind,
        scene_id=clip.scene_id,
        beat_id=clip.clip_id,
        script_segment_id=clip.metadata.get("script_segment_id"),
        prompt=prompt,
        duration_sec=round(clip.duration_sec, 2),
        style_tags=_visual_language_style_tags(visual_language, tone=tone, language=language),
        metadata={
            **clip.metadata,
            "stage": "visual",
            "visual_source": "clip_plan",
            "clip_id": clip.clip_id,
            "planned_asset_request_ids": clip.asset_request_ids,
            "clip_kind": clip.kind,
            "narration": clip.narration,
            "visual_brief": clip.visual_brief,
            "candidate_character_ids": candidate_character_ids,
            "visible_character_ids": character_ids,
            "character_ids": character_ids,
            "visible_characters": character_ids,
            "cast": cast,
            "visual_language": visual_language,
            **({"promise_alignment": promise_alignment} if promise_alignment else {}),
            **_visual_agent_request_metadata(agent_intent),
            **({"visual_director_prompt": prompt} if agent_intent is not None else {}),
            **({"agent_diagnostics": (agent_diagnostic,)} if agent_diagnostic else {}),
            "motion_style": clip.motion_style,
            "start_sec": clip.start_sec,
            "end_sec": clip.end_sec,
        },
    )


def _default_prompt(*, scene: ScenePlan, beat: SceneBeat, tone: str | None) -> str:
    parts = [
        beat.description,
        f"scene: {scene.title}",
        f"narration context: {scene.narration}",
        "no modern objects unless explicitly required",
    ]
    if tone:
        parts.append(tone)
    return ", ".join(part for part in parts if part)


def _default_clip_prompt(
    *,
    clip: Clip,
    scene: ScenePlan | None,
    tone: str | None,
) -> str:
    visual_beat_role = _string_or_none(clip.metadata.get("visual_beat_role"))
    visual_beat_reason = _string_or_none(clip.metadata.get("visual_beat_reason"))
    parts = [
        _visual_beat_prompt_instruction(visual_beat_role),
        clip.visual_brief,
        f"visual beat role: {visual_beat_role}" if visual_beat_role else None,
        f"beat intent: {visual_beat_reason}" if visual_beat_reason else None,
        f"scene: {scene.title}" if scene is not None else None,
        f"narration span: {clip.narration}" if clip.narration else None,
        f"motion style: {clip.motion_style}" if clip.motion_style else None,
        "no modern objects unless explicitly required",
    ]
    if tone:
        parts.append(tone)
    return ", ".join(part for part in parts if part)


def _visual_beat_prompt_instruction(role: str | None) -> str | None:
    if role == "opening_hook":
        return "create an arresting opening image with a clear subject and immediate curiosity"
    if role == "viewer_question":
        return "compose the image around an unresolved question or visible mystery"
    if role == "contrast_turn":
        return "show a visual contrast or reveal that changes the viewer's understanding"
    if role == "evidence":
        return "show concrete evidence such as a document, map, record, object, trace, or observed detail"
    if role == "consequence":
        return "show a clear cause-and-effect relationship or visible consequence"
    if role == "absence":
        return "emphasize what is missing through negative space, emptiness, silence, or absence"
    if role == "payoff_or_bridge":
        return "land the emotional payoff while leaving visual momentum into the next beat"
    return None


def _scene_for_clip(scenes: tuple[ScenePlan, ...], clip: Clip) -> ScenePlan | None:
    return next((scene for scene in scenes if scene.scene_id == clip.scene_id), None)


def _scene_by_id(scenes: tuple[ScenePlan, ...], scene_id: str) -> ScenePlan | None:
    return next((scene for scene in scenes if scene.scene_id == scene_id), None)


def _clips_by_scene(clips: tuple[Clip, ...]) -> dict[str, tuple[Clip, ...]]:
    grouped: dict[str, list[Clip]] = {}
    for clip in clips:
        grouped.setdefault(clip.scene_id, []).append(clip)
    return {scene_id: tuple(items) for scene_id, items in grouped.items()}


def _diagnostic_for_scene(diagnostics: list[dict], scene_id: str) -> dict | None:
    return next((item for item in diagnostics if item.get("scene_id") == scene_id), None)


def _clip_agent_context(
    clip: Clip, *, scene: ScenePlan | None, state: PipelineState
) -> dict[str, Any]:
    return {
        "clip_id": clip.clip_id,
        "scene_id": clip.scene_id,
        "scene_title": clip.metadata.get("scene_title")
        or (scene.title if scene is not None else None),
        "scene_role": clip.metadata.get("scene_role")
        or (scene.role if scene is not None else None),
        "narration": clip.narration,
        "visual_brief": clip.visual_brief,
        "visual_beat_role": clip.metadata.get("visual_beat_role"),
        "visual_beat_reason": clip.metadata.get("visual_beat_reason"),
        "clip_purpose": clip.metadata.get("clip_purpose"),
        "visual_moment": clip.metadata.get("visual_moment"),
        "narration_anchor": clip.metadata.get("narration_anchor"),
        "semantic_split_source": clip.metadata.get("semantic_split_source"),
        "start_sec": clip.start_sec,
        "end_sec": clip.end_sec,
        "duration_sec": clip.duration_sec,
        "candidate_character_ids": _candidate_character_ids(clip),
        "visible_character_ids": clip.character_ids,
        "motion_style": clip.motion_style,
        "source_path": clip.metadata.get("source_path"),
        "selected_existing_media": clip.metadata.get("selected_existing_media"),
        "promise_alignment": promise_alignment_payload(state.production_brief),
        "episode_strategy": episode_strategy_payload(episode_strategy_from_state(state)),
        "source_ids": clip.metadata.get("source_ids")
        or (scene.metadata.get("source_ids") if scene is not None else ()),
        "claim_ids": clip.metadata.get("claim_ids")
        or (scene.metadata.get("claim_ids") if scene is not None else ()),
    }


def _scene_clip_focus_text(*, clips: tuple[Clip, ...], scene: ScenePlan | None) -> str:
    return " ".join(
        str(value or "")
        for value in (
            scene.title if scene is not None else None,
            scene.narration if scene is not None else None,
            *tuple(clip.narration for clip in clips),
            *tuple(clip.visual_brief for clip in clips),
        )
    ).strip()


def _scene_clip_metadata_values(
    clips: tuple[Clip, ...], *, scene: ScenePlan | None, key: str
) -> tuple[str, ...]:
    values: list[str] = []
    if scene is not None:
        values.extend(_string_tuple(scene.metadata.get(key)))
    for clip in clips:
        values.extend(_string_tuple(clip.metadata.get(key)))
    return tuple(dict.fromkeys(values))


def _visual_focus_text(*, scene: ScenePlan, beat: SceneBeat) -> str:
    return " ".join(
        str(value or "")
        for value in (
            scene.title,
            scene.narration,
            beat.description,
            beat.metadata.get("visual_anchor"),
            beat.metadata.get("source_notes"),
        )
    ).strip()


def _clip_focus_text(*, clip: Clip, scene: ScenePlan | None) -> str:
    return " ".join(
        str(value or "")
        for value in (
            scene.title if scene is not None else None,
            scene.narration if scene is not None else None,
            clip.narration,
            clip.visual_brief,
            clip.metadata.get("source_notes"),
        )
    ).strip()


def _validate_visual_director_intent(
    intent: dict[str, Any],
    *,
    require_visible_character_ids: bool = True,
    allowed_character_ids: tuple[str, ...] | None = None,
) -> None:
    action = _string_or_none(intent.get("asset_action")) or "generate"
    if action not in {"reuse_existing", "import", "generate"}:
        raise AgentContractError(
            "visual_director asset_action must be one of: reuse_existing, import, generate."
        )
    if (
        action in {"reuse_existing", "import"}
        and _string_or_none(intent.get("source_path")) is None
    ):
        raise AgentContractError(
            "visual_director asset_action reuse_existing/import requires source_path."
        )
    if require_visible_character_ids and "visible_character_ids" not in intent:
        raise AgentContractError("visual_director visible_character_ids is required.")
    visible_character_ids = intent.get("visible_character_ids")
    if visible_character_ids is not None and not isinstance(visible_character_ids, (list, tuple)):
        raise AgentContractError("visual_director visible_character_ids must be an array.")
    # Visual direction is allowed to introduce descriptive, scene-local entities.
    # CharacterPlanningStage owns the semantic decision about whether an entity is
    # a managed identity, recurring role, anonymous ensemble, or generic extra.


def _validate_visual_director_scene_intent(
    intent: dict[str, Any],
    *,
    clip_ids: tuple[str, ...],
    allowed_character_ids_by_clip: dict[str, tuple[str, ...]],
) -> None:
    directions = intent.get("clip_directions")
    has_prompt = _string_or_none(intent.get("prompt")) is not None
    has_directions = isinstance(directions, (list, tuple)) and len(directions) > 0
    if not has_prompt and not has_directions:
        raise AgentContractError(
            "visual_director scene intent must include prompt or clip_directions."
        )
    _validate_visual_director_intent(intent, require_visible_character_ids=not has_directions)
    if not directions:
        return
    if not isinstance(directions, (list, tuple)):
        raise AgentContractError("visual_director clip_directions must be an array when supplied.")
    expected_ids = set(clip_ids)
    seen_ids: list[str] = []
    for item in directions:
        if not isinstance(item, dict):
            raise AgentContractError("visual_director clip_directions items must be objects.")
        clip_id = _string_or_none(item.get("clip_id"))
        if clip_id is None:
            raise AgentContractError("visual_director clip_directions item missing clip_id.")
        if clip_id not in expected_ids:
            raise AgentContractError(
                f"visual_director clip_directions contains unknown clip_id: {clip_id}."
            )
        if _string_or_none(item.get("prompt")) is None:
            raise AgentContractError(
                f"visual_director clip_directions item missing prompt for {clip_id}."
            )
        _validate_visual_director_intent(
            item,
            allowed_character_ids=allowed_character_ids_by_clip.get(clip_id, ()),
        )
        seen_ids.append(clip_id)
    missing_ids = tuple(clip_id for clip_id in clip_ids if clip_id not in set(seen_ids))
    if missing_ids:
        raise AgentContractError(
            "visual_director clip_directions missing supplied clip_id(s): " + ", ".join(missing_ids)
        )


def _clip_intents_from_scene_intent(
    intent: dict[str, Any], *, clips: tuple[Clip, ...]
) -> dict[str, dict[str, Any]]:
    directions = intent.get("clip_directions")
    scene_metadata = _visual_agent_metadata(intent)
    if not isinstance(directions, (list, tuple)) or not directions:
        if _string_or_none(intent.get("prompt")) is None:
            return {}
        return {clip.clip_id: scene_metadata for clip in clips}
    mapped: dict[str, dict[str, Any]] = {}
    for item in directions:
        if not isinstance(item, dict):
            continue
        clip_id = _string_or_none(item.get("clip_id"))
        if clip_id is None:
            continue
        clip_metadata = _visual_agent_metadata(item)
        mapped[clip_id] = _merge_scene_and_clip_visual_metadata(scene_metadata, clip_metadata)
    return mapped


def _merge_scene_and_clip_visual_metadata(
    scene_metadata: dict[str, Any], clip_metadata: dict[str, Any]
) -> dict[str, Any]:
    merged = {**scene_metadata, **clip_metadata}
    return {
        key: value
        for key, value in merged.items()
        if key == "visible_character_ids" or value not in (None, (), "")
    }


def _visual_agent_metadata(intent: dict[str, Any]) -> dict[str, Any]:
    action = _string_or_none(intent.get("asset_action")) or "generate"
    prompt = _sanitize_visual_prompt(_string_or_none(intent.get("prompt")))
    metadata = {
        "prompt": prompt,
        "asset_action": action,
        "source_path": _string_or_none(intent.get("source_path")),
        "visible_character_ids": _explicit_character_ids(intent.get("visible_character_ids")),
        "cast": _cast_members(intent.get("cast")),
    }
    return {
        key: value
        for key, value in metadata.items()
        if key in {"visible_character_ids", "cast"} or value not in (None, (), "")
    }


def _agent_prompt(intent: dict[str, Any] | None) -> str | None:
    if intent is None:
        return None
    return _sanitize_visual_prompt(_string_or_none(intent.get("prompt")))


def _visual_agent_request_metadata(intent: dict[str, Any] | None) -> dict[str, Any]:
    if intent is None:
        return {}
    action = _string_or_none(intent.get("asset_action")) or "generate"
    prompt = _sanitize_visual_prompt(_string_or_none(intent.get("prompt")))
    metadata: dict[str, Any] = {
        "visual_director_asset_action": action,
        "visual_director_prompt": prompt,
        "visual_director_visible_character_ids": _explicit_character_ids(
            intent.get("visible_character_ids")
        ),
        "visual_director_cast": _cast_members(intent.get("cast")),
    }
    source_path = _string_or_none(intent.get("source_path"))
    if action in {"reuse_existing", "import"} and source_path is not None:
        metadata["source_path"] = source_path
        metadata["source"] = "visual_director"
    return {
        key: value
        for key, value in metadata.items()
        if key in {"visual_director_visible_character_ids", "visual_director_cast"}
        or value not in (None, (), "")
    }


def _sanitize_visual_prompt(prompt: str | None) -> str | None:
    if prompt is None:
        return None
    sanitized = " ".join(prompt.split()).strip()
    if not sanitized:
        return None
    needs_anatomy_guard = _prompt_contains_human(sanitized)
    sanitized = _VERBOSE_DOCUMENTARY_ILLUSTRATION_PREFIX_RE.sub(
        f"{_COMPACT_DOCUMENTARY_ILLUSTRATION_PREFIX} ",
        sanitized,
        count=1,
    )
    sanitized = _VERBOSE_AVOID_SENTENCE_RE.sub(
        "No logos, branded UI, live-action realism, anime, childish cartoon, glamour lighting, or luxury imagery. ",
        sanitized,
        count=1,
    )
    for pattern, replacement in _VISUAL_STYLE_REPLACEMENTS:
        sanitized = pattern.sub(replacement, sanitized)
    sanitized = re.sub(r"\s+([,.;:])", r"\1", sanitized)
    sanitized = re.sub(r"\s{2,}", " ", sanitized).strip()
    if needs_anatomy_guard and not _ANATOMY_GUARD_RE.search(sanitized):
        if sanitized.endswith((".", "!", "?")):
            sanitized = f"{sanitized} {_ANATOMY_GUARD}"
        else:
            sanitized = f"{sanitized}. {_ANATOMY_GUARD}"
    return sanitized


def _sanitize_visual_negative_prompt(prompt: str | None) -> str | None:
    if prompt is None:
        return None
    sanitized = " ".join(prompt.split()).strip()
    if not sanitized:
        return None
    sanitized = re.sub(r"\bphotorealism\b", "live-action realism", sanitized, flags=re.IGNORECASE)
    sanitized = re.sub(
        r"\bphotorealistic\b", "live-action realistic", sanitized, flags=re.IGNORECASE
    )
    parts = [part.strip() for part in sanitized.split(",") if part.strip()]
    normalized = {part.lower() for part in parts}
    for guard in _NEGATIVE_ANATOMY_GUARDS:
        if guard.lower() not in normalized:
            parts.append(guard)
    sanitized = ", ".join(parts)
    return sanitized


def _configured_character_catalog(settings: dict) -> tuple[dict[str, Any], ...]:
    raw = settings.get("characters")
    if not isinstance(raw, dict):
        return ()
    entries = raw.get("characters", raw)
    catalog: list[dict[str, Any]] = []
    scoped_groups = ("channel", "episode", "generated", "generic")
    if isinstance(entries, dict) and any(key in entries for key in scoped_groups):
        for scope in scoped_groups:
            scoped = entries.get(scope)
            if isinstance(scoped, dict):
                for character_id, value in scoped.items():
                    item = value if isinstance(value, dict) else {}
                    normalized = _character_catalog_item(character_id, item, default_scope=scope)
                    if normalized is not None:
                        catalog.append(normalized)
            elif isinstance(scoped, list):
                for item in scoped:
                    if not isinstance(item, dict):
                        continue
                    character_id = item.get("id") or item.get("character_id")
                    normalized = _character_catalog_item(character_id, item, default_scope=scope)
                    if normalized is not None:
                        catalog.append(normalized)
    elif isinstance(entries, dict):
        for character_id, value in entries.items():
            item = value if isinstance(value, dict) else {}
            normalized = _character_catalog_item(character_id, item, default_scope="episode")
            if normalized is not None:
                catalog.append(normalized)
    elif isinstance(entries, list):
        for item in entries:
            if not isinstance(item, dict):
                continue
            character_id = item.get("id") or item.get("character_id")
            normalized = _character_catalog_item(character_id, item, default_scope="episode")
            if normalized is not None:
                catalog.append(normalized)
    return tuple(
        dict(item) for item in {entry["character_id"]: entry for entry in catalog}.values()
    )


def _character_catalog_item(
    character_id: object,
    raw: dict[str, Any],
    *,
    default_scope: str,
) -> dict[str, Any] | None:
    normalized_id = _string_or_none(character_id)
    if normalized_id is None:
        return None
    aliases = _string_tuple(raw.get("aliases") or raw.get("alias"))
    traits = _string_tuple(raw.get("traits"))
    item: dict[str, Any] = {
        "character_id": normalized_id,
        "scope": _string_or_none(raw.get("scope")) or default_scope,
        "description": _string_or_none(raw.get("description")),
        "aliases": aliases,
        "traits": traits,
        "wardrobe": _string_or_none(raw.get("wardrobe")),
        "age": raw.get("age"),
        "setting": _string_or_none(raw.get("setting")),
    }
    return {key: value for key, value in item.items() if value not in (None, (), "")}


def _configured_character_ids(settings: dict) -> tuple[str, ...]:
    return tuple(item["character_id"] for item in _configured_character_catalog(settings))


def _candidate_character_ids(clip: Clip) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            (
                *_explicit_character_ids(clip.metadata.get("candidate_character_ids")),
                *_explicit_character_ids(clip.character_ids),
                *_explicit_character_ids(clip.metadata.get("character_ids")),
            )
        )
    )


def _allowed_character_ids(settings: dict, clip: Clip) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys((*_configured_character_ids(settings), *_candidate_character_ids(clip)))
    )


def _resolve_visible_character_ids(
    *,
    agent_intent: dict[str, Any] | None,
    explicit: object,
    candidates: tuple[str, ...],
    character_catalog: tuple[dict[str, Any], ...],
    texts: tuple[object, ...],
) -> tuple[str, ...]:
    if agent_intent is not None and _cast_members(agent_intent.get("cast")):
        return tuple(item["entity_id"] for item in _cast_members(agent_intent.get("cast")))
    if agent_intent is not None and "visible_character_ids" in agent_intent:
        return _explicit_character_ids(agent_intent.get("visible_character_ids"))
    if explicit is not None:
        return _explicit_character_ids(explicit)

    catalog_by_id = {item["character_id"]: item for item in character_catalog}
    visible: list[str] = []
    fallback_candidates = tuple(
        dict.fromkeys(
            (
                *candidates,
                *(
                    item["character_id"]
                    for item in character_catalog
                    if item.get("scope") != "channel"
                ),
            )
        )
    )
    for character_id in fallback_candidates:
        profile = catalog_by_id.get(character_id)
        if profile is not None and profile.get("scope") == "channel":
            continue
        aliases = _string_tuple(profile.get("aliases")) if profile is not None else ()
        if any(_text_mentions_character(text, character_id, aliases) for text in texts):
            visible.append(character_id)
    return tuple(dict.fromkeys(visible))


def _resolve_cast(
    *,
    agent_intent: dict[str, Any] | None,
    explicit: object,
    character_ids: tuple[str, ...],
) -> tuple[dict[str, Any], ...]:
    if agent_intent is not None:
        cast = _cast_members(agent_intent.get("cast"))
        if cast:
            return cast
    cast = _cast_members(explicit)
    if cast:
        return cast
    return tuple(
        {
            "entity_id": character_id,
            "entity_type": _default_entity_type(character_id),
            "prominence": "primary",
            "face_visibility": "unknown",
            "continuity_mode": (
                "off"
                if _default_entity_type(character_id) in {"anonymous_ensemble", "generic_extra"}
                else "preferred"
            ),
            "look_id": None,
            "moment_id": None,
            "state_tags": (),
            "held_props": (),
        }
        for character_id in character_ids
    )


def _cast_members(raw: object) -> tuple[dict[str, Any], ...]:
    if not isinstance(raw, (list, tuple)):
        return ()
    members: list[dict[str, Any]] = []
    for value in raw:
        if not isinstance(value, dict):
            continue
        entity_id = _string_or_none(value.get("entity_id") or value.get("character_id"))
        if entity_id is None:
            continue
        entity_type = _string_or_none(value.get("entity_type")) or _default_entity_type(entity_id)
        if entity_type not in {
            "named_identity",
            "recurring_role",
            "anonymous_ensemble",
            "generic_extra",
        }:
            entity_type = _default_entity_type(entity_id)
        prominence = _string_or_none(value.get("prominence")) or "primary"
        if prominence not in {"primary", "secondary", "background"}:
            prominence = "primary"
        visibility = _string_or_none(value.get("face_visibility")) or "unknown"
        if visibility not in {"clear", "partial", "hidden", "none", "unknown"}:
            visibility = "unknown"
        mode = _string_or_none(value.get("continuity_mode")) or "preferred"
        if entity_type in {"anonymous_ensemble", "generic_extra"}:
            mode = "off"
        elif mode not in {"required", "preferred", "off"}:
            mode = "preferred"
        members.append(
            {
                "entity_id": entity_id,
                "entity_type": entity_type,
                "prominence": prominence,
                "face_visibility": visibility,
                "continuity_mode": mode,
                "look_id": _string_or_none(value.get("look_id")),
                "moment_id": _string_or_none(value.get("moment_id")),
                "state_tags": _string_tuple(value.get("state_tags")),
                "held_props": _string_tuple(value.get("held_props")),
            }
        )
    return tuple(members)


def _default_entity_type(character_id: str) -> str:
    normalized = re.sub(r"[^a-z]+", " ", character_id.lower()).strip()
    tokens = normalized.split()
    if not tokens:
        return "named_identity"
    if tokens[0] in {"generic", "extra", "background", "unknown", "unnamed"}:
        return "generic_extra"
    collective_tokens = {
        "group",
        "crowd",
        "audience",
        "villagers",
        "workers",
        "soldiers",
        "people",
        "family",
        "tribe",
        "community",
        "communities",
        "observers",
        "watchers",
        "onlookers",
        "bystanders",
        "foragers",
    }
    if any(token in collective_tokens for token in tokens):
        return "anonymous_ensemble"
    if tokens[0] in {"anon", "anonymous"}:
        return "generic_extra"
    if _is_dynamic_visual_entity_id(character_id):
        return "generic_extra"
    return "named_identity"


def _is_dynamic_visual_entity_id(character_id: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", " ", character_id.lower()).strip()
    tokens = normalized.split()
    if not tokens:
        return False
    if tokens[0] in {"anon", "anonymous", "generic", "extra", "background", "unknown", "unnamed"}:
        return True
    dynamic_role_tokens = {
        "watcher",
        "watchers",
        "onlooker",
        "onlookers",
        "bystander",
        "bystanders",
        "forager",
        "foragers",
        "observer",
        "observers",
        "processor",
        "processors",
        "worker",
        "workers",
        "villager",
        "villagers",
        "adult",
        "child",
        "elder",
        "person",
        "individual",
        "crowd",
        "group",
    }
    if (
        any(token in dynamic_role_tokens for token in tokens)
        and re.search(r"(?:^|[_-])\d{2,}$", character_id) is not None
    ):
        return True
    contextual_tokens = {
        "ancient",
        "prehistoric",
        "community",
        "trusted",
        "camp",
        "sick",
        "first",
    }
    return bool(set(tokens) & dynamic_role_tokens) and bool(set(tokens) & contextual_tokens)


def _text_mentions_character(text: object, character_id: str, aliases: tuple[str, ...]) -> bool:
    haystack = re.sub(r"[_-]+", " ", str(text or "").lower())
    for name in (character_id, *aliases):
        token = re.sub(r"[_-]+", " ", name.lower()).strip()
        if token and re.search(rf"(?<!\w){re.escape(token)}(?!\w)", haystack):
            return True
    return False


def _compile_visual_language(settings: dict) -> dict[str, Any]:
    visual_identity = settings.get("visual_identity")
    if not isinstance(visual_identity, dict):
        visual_identity = {}
    art_direction = visual_identity.get("art_direction")
    if not isinstance(art_direction, dict):
        art_direction = {}
    channel_rules = visual_identity.get("channel_rules")
    if not isinstance(channel_rules, dict):
        channel_rules = {}

    def creative_value(key: str) -> object:
        return art_direction.get(key, visual_identity.get(key))

    preset = _string_or_none(visual_identity.get("preset"))
    variant = _string_or_none(visual_identity.get("variant"))
    style_parts = tuple(
        value
        for value in (
            f"preset {preset}" if preset else None,
            f"variant {variant}" if variant else None,
            _string_or_none(creative_value("medium")),
            _string_or_none(creative_value("linework")),
            _string_or_none(creative_value("lighting")),
            _string_or_none(creative_value("palette")),
            _string_or_none(creative_value("composition")),
        )
        if value
    )
    negative_constraints = list(
        dict.fromkeys(
            (*_string_tuple(creative_value("avoid")), *_string_tuple(channel_rules.get("avoid")))
        )
    )
    if channel_rules.get("no_readable_text") is True:
        negative_constraints.append("readable text, labels, captions, logos, and watermarks")
    applicable_rules = {
        key: channel_rules[key]
        for key in ("no_readable_text", "use_split_panels", "use_symbolic_props")
        if key in channel_rules
    }
    return {
        "preset": preset,
        "variant": variant,
        "strength": visual_identity.get("strength"),
        "style_anchor": ", ".join(style_parts),
        "human_style": _string_or_none(creative_value("character_style")) or "",
        "negative_constraints": tuple(dict.fromkeys(negative_constraints)),
        "channel_rules": applicable_rules,
    }


def _prompt_with_visual_language(
    prompt: str,
    visual_language: dict[str, Any],
    *,
    include_human: bool,
) -> str:
    parts = [prompt]
    style_anchor = _string_or_none(visual_language.get("style_anchor"))
    if style_anchor and style_anchor.lower() not in prompt.lower():
        parts.append(f"visual language: {style_anchor}")
    human_style = _string_or_none(visual_language.get("human_style"))
    if include_human and human_style:
        parts.append(f"human rendering: {human_style}")
    negative_constraints = _string_tuple(visual_language.get("negative_constraints"))
    if negative_constraints:
        parts.append(f"avoid: {', '.join(negative_constraints)}")
    return ", ".join(part for part in parts if part)


def _visual_language_style_tags(
    visual_language: dict[str, Any],
    *,
    tone: str | None,
    language: str,
) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            tag
            for tag in (
                _string_or_none(visual_language.get("preset")),
                _string_or_none(visual_language.get("variant")),
                tone,
                language,
            )
            if tag
        )
    )


def _prompt_contains_human(prompt: str) -> bool:
    subject_text = re.sub(r"\bcharacter[- ]free\b", "", prompt, flags=re.IGNORECASE)
    return _ANATOMY_RISK_RE.search(subject_text) is not None


def _explicit_character_ids(raw: object) -> tuple[str, ...]:
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(str(value).strip() for value in raw if str(value).strip())


def _prompt_with_characters(prompt: str, character_ids: tuple[str, ...]) -> str:
    if not character_ids or "characters:" in prompt.lower():
        return prompt
    return f"{prompt}, characters: {', '.join(character_ids)}"


def _string_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _string_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
