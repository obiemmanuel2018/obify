from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, is_dataclass
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, AgentResult, agent_failure_diagnostic, validated_intent
from obify.agents.runtime import agent_fallback_policy, agent_timeout_sec, run_agent_with_timeout
from obify.domain import AssetPlan, AssetRequest, Clip, SceneBeat, ScenePlan
from obify.pipeline.creative_brief import promise_alignment_metadata, promise_alignment_payload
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
    (re.compile(r"\brealistic documentary photo\b", re.IGNORECASE), "observational documentary-style illustration"),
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
            _raise_if_agent_fallback_blocked(context.settings, _diagnostics_from_requests(existing_stage_requests))
            return state
        cached_requests = cached_asset_requests_for_stage(
            context,
            stage_name=self.name,
            input_fingerprint=input_fingerprint,
        )
        if cached_requests:
            _raise_if_agent_fallback_blocked(context.settings, _diagnostics_from_requests(cached_requests))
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
        configured_character_ids = _configured_character_ids(context.settings)
        promise_alignment = promise_alignment_payload(state.production_brief)
        if state.clips is not None and state.clips.clips:
            scene_clip_intents, diagnostics, agent_call_count = self._agent_intents_for_clip_plan(context, state)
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
                        configured_character_ids=configured_character_ids,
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
                        configured_character_ids=configured_character_ids,
                        promise_alignment=promise_alignment,
                    )
                )
            requests = tuple(built_requests)
            visual_source = "scene_beats"
        plan = AssetPlan(
            requests=(
                *(request for request in existing.requests if request.metadata.get("stage") != self.name),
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
        plan = stamp_asset_requests_for_stage(plan, stage_name=self.name, input_fingerprint=input_fingerprint)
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
                "character_ids": beat.metadata.get("character_ids") or beat.metadata.get("visible_characters") or (),
                "source_path": beat.metadata.get("source_path"),
                "selected_existing_media": beat.metadata.get("selected_existing_media"),
                "promise_alignment": promise_alignment_payload(state.production_brief),
                "episode_strategy": episode_strategy_payload(
                    episode_strategy_from_state(state)
                ),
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
                "keep one hero subject with two to four supporting props; move extra context to composition_notes",
                "choose reuse_existing or import only when source_path is concrete",
            ),
        )
        try:
            result = run_agent_with_timeout(
                agent,
                agent_input,
                timeout_sec=agent_timeout_sec(context.settings, "visual_director"),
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
            _validate_visual_director_intent(intent)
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
        scene_batches = tuple(_SceneVisualBatch(scene_id, clips, _scene_by_id(state.scenes, scene_id)) for scene_id, clips in _clips_by_scene(state.clips.clips).items())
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

        max_workers = _visual_director_parallelism(context.settings, scene_count=len(pending))
        if scene_batches:
            _visual_subprogress(
                context,
                "BATCH",
                f"{len(scene_batches)} scene(s)",
                detail=f"{cached_scene_count} cached | {len(pending)} to run | parallel {max_workers}",
            )
        if max_workers <= 1 or len(pending) <= 1:
            for completed, batch in enumerate(pending, start=1):
                _visual_subprogress(context, "RUN", batch.scene_id, detail=f"{len(batch.clips)} clip(s)")
                result = _run_scene_visual_batch(context, state, agent, batch=batch, stage_name=self.name)
                agent_call_count += 1
                if result.diagnostic is not None:
                    diagnostics.append(result.diagnostic)
                    _visual_subprogress(context, "FAIL", batch.scene_id, progress=f"{completed}/{len(pending)}")
                    continue
                intents.update(result.intents)
                _write_cached_scene_visual_direction(context, state, batch=batch, intents=result.intents)
                _visual_subprogress(
                    context,
                    "DONE",
                    batch.scene_id,
                    progress=f"{completed}/{len(pending)}",
                )
        else:
            by_index = {batch.scene_id: index for index, batch in enumerate(scene_batches)}
            ordered_results: list[_SceneVisualBatchResult] = []
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {
                    executor.submit(_run_scene_visual_batch, context, state, agent, batch=batch, stage_name=self.name): batch
                    for batch in pending
                }
                agent_call_count += len(futures)
                completed = 0
                unfinished = set(futures)
                active_preview = ", ".join(batch.scene_id for batch in pending[:max_workers])
                queued_count = max(0, len(pending) - max_workers)
                _visual_subprogress(
                    context,
                    "RUN",
                    active_preview,
                    detail=f"{queued_count} queued" if queued_count else None,
                )
                while unfinished:
                    done, unfinished = wait(unfinished, timeout=20.0, return_when=FIRST_COMPLETED)
                    if not done:
                        _visual_subprogress(
                            context,
                            "WAIT",
                            "scene batches",
                            progress=f"{completed}/{len(pending)}",
                        )
                        continue
                    for future in done:
                        result = future.result()
                        completed += 1
                        ordered_results.append(result)
                        if result.diagnostic is None:
                            _write_cached_scene_visual_direction(context, state, batch=futures[future], intents=result.intents)
                            _visual_subprogress(
                                context,
                                "DONE",
                                result.scene_id,
                                progress=f"{completed}/{len(pending)}",
                            )
                        else:
                            _visual_subprogress(
                                context,
                                "FAIL",
                                result.scene_id,
                                progress=f"{completed}/{len(pending)}",
                            )
            for result in sorted(ordered_results, key=lambda item: by_index.get(item.scene_id, 0)):
                if result.diagnostic is not None:
                    diagnostics.append(result.diagnostic)
                    continue
                intents.update(result.intents)
        return intents, diagnostics, agent_call_count

    def _agent_intent_for_clip(
        self,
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
                    "character_ids": clip.character_ids,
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
                        source_ids=clip.metadata.get("source_ids") or (scene.metadata.get("source_ids") if scene is not None else None),
                        claim_ids=clip.metadata.get("claim_ids") or (scene.metadata.get("claim_ids") if scene is not None else None),
                    ),
                },
                constraints=(
                    "match narration",
                    "use promise_alignment when supplied: make the hero subject, visual click object, and payoff visible without misleading the viewer",
                    "when episode_strategy is supplied, prioritize its visual proof opportunities and preserve its constraints",
                    "use compact style anchors; spend most prompt words on the clip-specific subject, framing, mood, and continuity",
                    "for illustrated identities, use documentary-style illustration, not photo/photographic/photorealistic positive style terms",
                    "keep one hero subject with two to four supporting props; move extra context to composition_notes",
                    "choose reuse_existing or import only when source_path is concrete",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="visual_director", required_keys=("prompt",))
            _validate_visual_director_intent(intent)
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
        task="Create visual generation direction for all timed clips in one scene.",
        context={
            "scene_id": batch.scene_id,
            "scene_title": batch.scene.title if batch.scene is not None else None,
            "scene_role": batch.scene.role if batch.scene is not None else None,
            "scene_narration": batch.scene.narration if batch.scene is not None else None,
            "promise_alignment": promise_alignment_payload(state.production_brief),
            "episode_strategy": episode_strategy_payload(
                episode_strategy_from_state(state)
            ),
            "clips": tuple(_clip_agent_context(clip, scene=batch.scene, state=state) for clip in batch.clips),
            "research_packet": evidence_packet_for_role(
                state.research,
                "visual_director",
                focus_text=_scene_clip_focus_text(clips=batch.clips, scene=batch.scene),
                source_ids=_scene_clip_metadata_values(batch.clips, scene=batch.scene, key="source_ids"),
                claim_ids=_scene_clip_metadata_values(batch.clips, scene=batch.scene, key="claim_ids"),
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
            "use compact style anchors; spend most prompt words on the clip-specific subject, framing, mood, and continuity",
            "for illustrated identities, use documentary-style illustration, not photo/photographic/photorealistic positive style terms",
            "keep one hero subject with two to four supporting props; move extra context to composition_notes",
            "choose reuse_existing or import only when source_path is concrete",
        ),
    )
    try:
        result = run_agent_with_timeout(
            agent,
            agent_input,
            timeout_sec=agent_timeout_sec(context.settings, "visual_director"),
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
        _validate_visual_director_scene_intent(intent, clip_ids=tuple(clip.clip_id for clip in batch.clips))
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
    intents = data.get("intents")
    if not isinstance(intents, dict):
        return None
    clip_ids = {clip.clip_id for clip in batch.clips}
    if set(intents) != clip_ids:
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
            "scene_id": batch.scene_id,
            "clip_ids": tuple(clip.clip_id for clip in batch.clips),
            "fingerprint": _scene_visual_cache_fingerprint(context, state, batch=batch),
            "intents": intents,
        },
    )


def _scene_visual_cache_path(context: PipelineContext, scene_id: str) -> Path:
    return context.project.plans_dir / "visual-director-scenes" / f"{_safe_cache_name(scene_id)}.json"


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
        request_prompt = _string_or_none(request.metadata.get("visual_director_prompt")) or _string_or_none(
            request.prompt
        )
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
        "schema": 1,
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
        "format": settings.get("format"),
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


def _raise_if_agent_fallback_blocked(settings: dict[str, Any], diagnostics: list[dict]) -> None:
    if not diagnostics or agent_fallback_policy(settings) != "block":
        return
    reasons = tuple(str(item.get("reason") or item.get("message") or "unknown agent failure") for item in diagnostics)
    scene_ids = tuple(str(item.get("scene_id")) for item in diagnostics if item.get("scene_id"))
    location = f" scene(s): {', '.join(scene_ids)}." if scene_ids else ""
    raise VisualStageError(
        "Visual Director failed while agents.fallback_policy is block."
        f"{location} Reason(s): {'; '.join(reasons[:3])}"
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
    configured_character_ids: tuple[str, ...],
    promise_alignment: dict[str, str],
) -> AssetRequest:
    kind = "video" if beat.kind in {"video", "broll"} else "image"
    duration_sec = None
    if beat.start_sec is not None and beat.end_sec is not None:
        duration_sec = max(0.0, round(beat.end_sec - beat.start_sec, 2))
    prompt = _agent_prompt(agent_intent) or _default_prompt(scene=scene, beat=beat, tone=tone)
    character_ids = _detected_character_ids(
        configured_character_ids,
        beat.metadata.get("character_ids") or beat.metadata.get("visible_characters") or (),
        prompt,
        scene.narration,
        beat.description,
    )
    prompt = _prompt_with_characters(prompt, character_ids)
    return AssetRequest(
        request_id=f"visual-{index:03d}",
        kind=kind,
        scene_id=scene.scene_id,
        beat_id=beat.beat_id,
        script_segment_id=beat.script_segment_id,
        prompt=prompt,
        duration_sec=duration_sec,
        style_tags=tuple(tag for tag in ("cinematic", "documentary", tone or "", language) if tag),
        metadata={
            **beat.metadata,
            "stage": "visual",
            "scene_role": scene.role,
            "start_sec": beat.start_sec,
            "end_sec": beat.end_sec,
            "character_ids": character_ids,
            "visible_characters": character_ids,
            **({"promise_alignment": promise_alignment} if promise_alignment else {}),
            **_visual_agent_request_metadata(agent_intent),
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
    configured_character_ids: tuple[str, ...],
    promise_alignment: dict[str, str],
) -> AssetRequest:
    kind = "video" if clip.kind in {"video", "broll"} else "image"
    request_id = f"visual-{index:03d}"
    prompt = _agent_prompt(agent_intent) or _default_clip_prompt(
        clip=clip,
        scene=scene,
        tone=tone,
    )
    character_ids = _detected_character_ids(
        configured_character_ids,
        clip.character_ids,
        prompt,
        clip.narration,
        clip.visual_brief,
        scene.narration if scene is not None else None,
    )
    prompt = _prompt_with_characters(prompt, character_ids)
    return AssetRequest(
        request_id=request_id,
        kind=kind,
        scene_id=clip.scene_id,
        beat_id=clip.clip_id,
        script_segment_id=clip.metadata.get("script_segment_id"),
        prompt=prompt,
        duration_sec=round(clip.duration_sec, 2),
        style_tags=tuple(tag for tag in ("cinematic", "documentary", tone or "", language) if tag),
        metadata={
            **clip.metadata,
            "stage": "visual",
            "visual_source": "clip_plan",
            "clip_id": clip.clip_id,
            "planned_asset_request_ids": clip.asset_request_ids,
            "clip_kind": clip.kind,
            "narration": clip.narration,
            "visual_brief": clip.visual_brief,
            "character_ids": character_ids,
            "visible_characters": character_ids,
            **({"promise_alignment": promise_alignment} if promise_alignment else {}),
            **_visual_agent_request_metadata(agent_intent),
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
    parts.append("professional cinematic documentary style")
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
        f"characters: {', '.join(clip.character_ids)}" if clip.character_ids else None,
        f"motion style: {clip.motion_style}" if clip.motion_style else None,
        "no modern objects unless explicitly required",
    ]
    if tone:
        parts.append(tone)
    parts.append("professional cinematic documentary style")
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


def _clip_agent_context(clip: Clip, *, scene: ScenePlan | None, state: PipelineState) -> dict[str, Any]:
    return {
        "clip_id": clip.clip_id,
        "scene_id": clip.scene_id,
        "scene_title": clip.metadata.get("scene_title") or (scene.title if scene is not None else None),
        "scene_role": clip.metadata.get("scene_role") or (scene.role if scene is not None else None),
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
        "character_ids": clip.character_ids,
        "motion_style": clip.motion_style,
        "source_path": clip.metadata.get("source_path"),
        "selected_existing_media": clip.metadata.get("selected_existing_media"),
        "promise_alignment": promise_alignment_payload(state.production_brief),
        "episode_strategy": episode_strategy_payload(
            episode_strategy_from_state(state)
        ),
        "source_ids": clip.metadata.get("source_ids") or (scene.metadata.get("source_ids") if scene is not None else ()),
        "claim_ids": clip.metadata.get("claim_ids") or (scene.metadata.get("claim_ids") if scene is not None else ()),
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


def _scene_clip_metadata_values(clips: tuple[Clip, ...], *, scene: ScenePlan | None, key: str) -> tuple[str, ...]:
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


def _validate_visual_director_intent(intent: dict[str, Any]) -> None:
    action = _string_or_none(intent.get("asset_action")) or "generate"
    if action not in {"reuse_existing", "import", "generate"}:
        raise AgentContractError("visual_director asset_action must be one of: reuse_existing, import, generate.")
    if action in {"reuse_existing", "import"} and _string_or_none(intent.get("source_path")) is None:
        raise AgentContractError("visual_director asset_action reuse_existing/import requires source_path.")
    priority = _string_or_none(intent.get("generation_priority"))
    if priority is not None and priority not in {"low", "normal", "high"}:
        raise AgentContractError("visual_director generation_priority must be one of: low, normal, high.")
    for key in ("composition_notes", "continuity_notes"):
        value = intent.get(key)
        if value is not None and not isinstance(value, (list, tuple)):
            raise AgentContractError(f"visual_director {key} must be an array when supplied.")


def _validate_visual_director_scene_intent(intent: dict[str, Any], *, clip_ids: tuple[str, ...]) -> None:
    directions = intent.get("clip_directions")
    has_prompt = _string_or_none(intent.get("prompt")) is not None
    has_directions = isinstance(directions, (list, tuple)) and len(directions) > 0
    if not has_prompt and not has_directions:
        raise AgentContractError("visual_director scene intent must include prompt or clip_directions.")
    _validate_visual_director_intent(intent)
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
            raise AgentContractError(f"visual_director clip_directions contains unknown clip_id: {clip_id}.")
        if _string_or_none(item.get("prompt")) is None:
            raise AgentContractError(f"visual_director clip_directions item missing prompt for {clip_id}.")
        _validate_visual_director_intent(item)
        seen_ids.append(clip_id)
    missing_ids = tuple(clip_id for clip_id in clip_ids if clip_id not in set(seen_ids))
    if missing_ids:
        raise AgentContractError(
            "visual_director clip_directions missing supplied clip_id(s): " + ", ".join(missing_ids)
        )


def _clip_intents_from_scene_intent(intent: dict[str, Any], *, clips: tuple[Clip, ...]) -> dict[str, dict[str, Any]]:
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


def _merge_scene_and_clip_visual_metadata(scene_metadata: dict[str, Any], clip_metadata: dict[str, Any]) -> dict[str, Any]:
    merged = dict(scene_metadata)
    merged.update(clip_metadata)
    for key in ("composition_notes", "continuity_notes"):
        scene_values = _string_tuple(scene_metadata.get(key))
        clip_values = _string_tuple(clip_metadata.get(key))
        values = tuple(dict.fromkeys((*scene_values, *clip_values)))
        if values:
            merged[key] = values
    return {key: value for key, value in merged.items() if value not in (None, (), "")}


def _visual_agent_metadata(intent: dict[str, Any]) -> dict[str, Any]:
    action = _string_or_none(intent.get("asset_action")) or "generate"
    negative_prompt = _sanitize_visual_negative_prompt(_string_or_none(intent.get("negative_prompt")))
    prompt = _sanitize_visual_prompt(_string_or_none(intent.get("prompt")))
    metadata = {
        "prompt": prompt,
        "asset_action": action,
        "source_path": _string_or_none(intent.get("source_path")),
        "negative_prompt": negative_prompt,
        "composition_notes": _string_tuple(intent.get("composition_notes")),
        "continuity_notes": _string_tuple(intent.get("continuity_notes")),
        "generation_priority": _string_or_none(intent.get("generation_priority")) or "normal",
        "provider_model": _string_or_none(intent.get("provider_model")),
        "scene_visual_identity": intent.get("scene_visual_identity") if isinstance(intent.get("scene_visual_identity"), dict) else {},
        "scene_continuity_notes": _string_tuple(intent.get("scene_continuity_notes")),
    }
    return {key: value for key, value in metadata.items() if value not in (None, (), "")}


def _agent_prompt(intent: dict[str, Any] | None) -> str | None:
    if intent is None:
        return None
    return _sanitize_visual_prompt(_string_or_none(intent.get("prompt")))


def _visual_agent_request_metadata(intent: dict[str, Any] | None) -> dict[str, Any]:
    if intent is None:
        return {}
    action = _string_or_none(intent.get("asset_action")) or "generate"
    prompt = _sanitize_visual_prompt(_string_or_none(intent.get("prompt")))
    negative_prompt = _sanitize_visual_negative_prompt(_string_or_none(intent.get("negative_prompt")))
    metadata: dict[str, Any] = {
        "visual_director_asset_action": action,
        "visual_director_generation_priority": intent.get("generation_priority", "normal"),
        "visual_director_prompt": prompt,
        "visual_director_negative_prompt": negative_prompt,
        "visual_director_composition_notes": intent.get("composition_notes"),
        "visual_director_continuity_notes": intent.get("continuity_notes"),
        "visual_director_provider_model": intent.get("provider_model"),
        "visual_director_scene_visual_identity": intent.get("scene_visual_identity"),
        "visual_director_scene_continuity_notes": intent.get("scene_continuity_notes"),
    }
    source_path = _string_or_none(intent.get("source_path"))
    if action in {"reuse_existing", "import"} and source_path is not None:
        metadata["source_path"] = source_path
        metadata["source"] = "visual_director"
    return {key: value for key, value in metadata.items() if value not in (None, (), "")}


def _sanitize_visual_prompt(prompt: str | None) -> str | None:
    if prompt is None:
        return None
    sanitized = " ".join(prompt.split()).strip()
    if not sanitized:
        return None
    needs_anatomy_guard = _ANATOMY_RISK_RE.search(sanitized) is not None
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
    sanitized = re.sub(r"\bphotorealistic\b", "live-action realistic", sanitized, flags=re.IGNORECASE)
    parts = [part.strip() for part in sanitized.split(",") if part.strip()]
    normalized = {part.lower() for part in parts}
    for guard in _NEGATIVE_ANATOMY_GUARDS:
        if guard.lower() not in normalized:
            parts.append(guard)
    sanitized = ", ".join(parts)
    return sanitized


def _configured_character_ids(settings: dict) -> tuple[str, ...]:
    raw = settings.get("characters")
    if not isinstance(raw, dict):
        return ()
    entries = raw.get("characters", raw)
    if isinstance(entries, list):
        ids = []
        for item in entries:
            if isinstance(item, dict):
                value = item.get("id") or item.get("character_id")
                if isinstance(value, str) and value.strip():
                    ids.append(value.strip())
        return tuple(dict.fromkeys(ids))
    if not isinstance(entries, dict):
        return ()
    scoped_groups = ("channel", "episode", "generated", "generic")
    if any(key in entries for key in scoped_groups):
        ids = []
        for scope in scoped_groups:
            scoped = entries.get(scope)
            if isinstance(scoped, dict):
                ids.extend(str(key).strip() for key in scoped if str(key).strip())
            elif isinstance(scoped, list):
                for item in scoped:
                    if isinstance(item, dict):
                        value = item.get("id") or item.get("character_id")
                        if isinstance(value, str) and value.strip():
                            ids.append(value.strip())
        return tuple(dict.fromkeys(ids))
    return tuple(str(key).strip() for key in entries if str(key).strip())


def _detected_character_ids(
    configured_ids: tuple[str, ...],
    explicit: object,
    *texts: object,
) -> tuple[str, ...]:
    ids = list(_explicit_character_ids(explicit))
    haystack = " ".join(str(text).lower() for text in texts if text)
    for character_id in configured_ids:
        token = character_id.lower().replace("-", " ")
        if token and token in haystack:
            ids.append(character_id)
    return tuple(dict.fromkeys(ids))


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
