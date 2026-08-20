from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    AgentResult,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.domain import AssetPlan, AssetRequest, ScenePlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.creative_brief import creative_brief_for_role
from obify.pipeline.stage_cache import (
    asset_request_stage_cache_fingerprint,
    cached_asset_requests_for_stage,
    merge_cached_asset_requests_for_stage,
    stamp_asset_requests_for_stage,
)
from obify.pipeline.stage_activity import emit_stage_activity
from obify.pipeline.state import PipelineState


SFX_PROMPT_MAX_CHARS = 450
SOUND_DIRECTOR_PLAN_NAME = "sound-director-plan"


@dataclass(frozen=True)
class SoundStage:
    """Create a timed sound design plan and audio asset requests."""

    agents: AgentRegistry | None = None
    include_music: bool = True
    include_sfx: bool = True
    name: str = "sound"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        timing = state.require_timing()
        existing = state.assets or AssetPlan()
        input_fingerprint = asset_request_stage_cache_fingerprint(context, state, self.name)
        existing_stage_requests = tuple(
            request for request in existing.requests if request.metadata.get("stage") == self.name
        )
        if existing_stage_requests:
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing existing sound requests",
                subject=f"{len(existing_stage_requests)} request(s)",
                detail="sound requests already exist in the asset plan",
                prefix="Sound Director",
            )
            _write_sound_director_plan_from_asset_metadata(context, state, self.name)
            return state
        cached_requests = cached_asset_requests_for_stage(
            context,
            stage_name=self.name,
            input_fingerprint=input_fingerprint,
        )
        if cached_requests:
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing cached sound requests",
                subject=f"{len(cached_requests)} request(s)",
                detail="cached sound requests exist",
                prefix="Sound Director",
            )
            plan = merge_cached_asset_requests_for_stage(
                existing,
                stage_name=self.name,
                cached_requests=cached_requests,
                metadata={
                    "sound_request_count": len(cached_requests),
                    "sound_timing_duration_sec": timing.duration_sec,
                    "sound_cache_status": "reused",
                },
            )
            _write_sound_director_plan_from_asset_metadata(context, state, self.name)
            return state.with_assets(plan).with_artifact(
                "sound_stage_cache",
                {
                    "status": "reused",
                    "stage": self.name,
                    "fingerprint": input_fingerprint,
                    "request_count": len(cached_requests),
                },
            )

        design = _load_sound_director_plan(context)
        diagnostic = None
        sound_cache_status = "sound_director_plan_reused" if design is not None else None
        if design is None:
            emit_stage_activity(
                context,
                stage=self.name,
                action="asking sound director",
                subject="music and SFX plan",
                detail=f"duration {timing.duration_sec:.1f}s",
                prefix="Sound Director",
            )
            design, diagnostic = self._sound_design(context, state)
            _write_sound_director_plan(
                context,
                design,
                stage_name=self.name,
                diagnostic=diagnostic,
                include_music=self.include_music,
                include_sfx=self.include_sfx,
                timing_duration_sec=timing.duration_sec,
            )
        else:
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing sound director plan",
                subject=SOUND_DIRECTOR_PLAN_NAME,
                detail=f"duration {timing.duration_sec:.1f}s",
                prefix="Sound Director",
            )
        diagnostics = [diagnostic] if diagnostic else []
        requests = _requests_from_sound_design(state=state, design=design, include_music=self.include_music, include_sfx=self.include_sfx)
        emit_stage_activity(
            context,
            stage=self.name,
            action="planned sound assets",
            subject=f"{len(requests)} request(s)",
            detail=f"music={self.include_music} sfx={self.include_sfx}",
            prefix="Sound Director",
        )

        plan = AssetPlan(
            requests=(
                *(request for request in existing.requests if request.metadata.get("stage") != self.name),
                *requests,
            ),
            assets=existing.assets,
            metadata={
                **existing.metadata,
                "sound_request_count": len(requests),
                "sound_timing_duration_sec": timing.duration_sec,
                "sound_design": design,
                "sound_design_source": design.get("source"),
                **({"sound_cache_status": sound_cache_status} if sound_cache_status else {}),
                **({"agent_diagnostics": tuple(diagnostics)} if diagnostics else {}),
            },
        )
        plan = stamp_asset_requests_for_stage(plan, stage_name=self.name, input_fingerprint=input_fingerprint)
        updated = state.with_assets(plan)
        if sound_cache_status:
            updated = updated.with_artifact(
                "sound_director_plan",
                {
                    "status": "reused",
                    "manifest_path": f"cache/plans/{SOUND_DIRECTOR_PLAN_NAME}.json",
                    "source": design.get("source"),
                    "request_count": len(requests),
                },
            )
        return updated

    def _sound_design(self, context: PipelineContext, state: PipelineState) -> tuple[dict[str, Any], dict | None]:
        if self.agents is None or self.agents.get("sound_director") is None:
            return _deterministic_sound_design(state), None
        result, diagnostic = self._agent_sound_design(context, state)
        if diagnostic:
            return _deterministic_sound_design(state, diagnostic=diagnostic), diagnostic
        return result, None

    def _agent_sound_design(self, context: PipelineContext, state: PipelineState) -> tuple[dict[str, Any], dict | None]:
        if self.agents is None or self.agents.get("sound_director") is None:
            return {}, None
        timing = state.require_timing()
        episode = state.require_episode()
        agent_input = AgentInput(
            role="sound_director",
            creative_brief=creative_brief_for_role(context, state, "sound_director"),
            task="Create a complete, voiceover-first sound design plan for the timed episode.",
            context={
                "episode_id": context.episode_id,
                "title": episode.title,
                "tone": episode.tone,
                "duration_sec": timing.duration_sec,
                "voiceover_alignment_available": state.voiceover_alignment is not None,
                "scenes": tuple(_scene_sound_context(scene) for scene in state.scenes),
                "voiceover_chunks": tuple(
                    {
                        "chunk_id": chunk.chunk_id,
                        "scene_ids": chunk.scene_ids,
                        "target_duration_sec": chunk.target_duration_sec,
                        "tone": chunk.tone,
                        "pace": chunk.pace,
                    }
                    for chunk in state.voiceover_chunks.chunks
                )
                if state.voiceover_chunks is not None
                else (),
            },
            constraints=(
                "voiceover clarity is always highest priority",
                "create a music arc, ambience beds, and sparse SFX moments only where they help",
                "music_beds must be instrumental score beds only: no vocals, no singing, no lyrics, no spoken words",
                "all timing must fit the provided scene timeline",
                "prefer silence when sound would distract",
                "use target loudness and ducking metadata for later audio mix",
            )
        )
        try:
            result = self.agents.run(agent_input)
        except Exception as exc:
            result = AgentResult(confidence=0.0)
            return {}, agent_failure_diagnostic(
                result,
                role="sound_director",
                source="sound_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic sound design",
            )
        try:
            intent = validated_intent(result, role="sound_director")
            design = _normalize_agent_sound_design(intent, state=state)
        except AgentContractError as exc:
            return {}, agent_failure_diagnostic(
                result,
                role="sound_director",
                source="sound_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic sound design",
            )
        design["agent_trace"] = agent_trace_metadata(result, role="sound_director", source="sound_director_agent")
        return design, None


def _load_sound_director_plan(context: PipelineContext) -> dict[str, Any] | None:
    path = context.cache.plan_artifact(SOUND_DIRECTOR_PLAN_NAME)
    if not path.exists():
        return None
    try:
        data = context.manifests.read_json(path)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    design = data.get("design")
    if not isinstance(design, dict):
        return None
    return dict(design)


def _write_sound_director_plan(
    context: PipelineContext,
    design: dict[str, Any],
    *,
    stage_name: str,
    diagnostic: dict | None,
    include_music: bool,
    include_sfx: bool,
    timing_duration_sec: float,
) -> None:
    context.ensure_structure()
    context.manifests.write_json(
        context.cache.plan_artifact(SOUND_DIRECTOR_PLAN_NAME),
        {
            "kind": "obify.v2.sound_director_plan",
            "stage": stage_name,
            "source": design.get("source"),
            "design": design,
            "metadata": {
                "include_music": include_music,
                "include_sfx": include_sfx,
                "timing_duration_sec": timing_duration_sec,
                **({"diagnostic": diagnostic} if diagnostic else {}),
            },
        },
    )


def _write_sound_director_plan_from_asset_metadata(
    context: PipelineContext,
    state: PipelineState,
    stage_name: str,
) -> None:
    if state.assets is None:
        return
    design = state.assets.metadata.get("sound_design")
    if not isinstance(design, dict):
        return
    timing = state.timing
    timing_duration_sec = timing.duration_sec if timing is not None else state.assets.metadata.get("sound_timing_duration_sec", 0.0)
    _write_sound_director_plan(
        context,
        design,
        stage_name=stage_name,
        diagnostic=None,
        include_music=any(request.kind == "music" and request.metadata.get("stage") == stage_name for request in state.assets.requests),
        include_sfx=any(request.kind == "sfx" and request.metadata.get("stage") == stage_name for request in state.assets.requests),
        timing_duration_sec=float(timing_duration_sec or 0.0),
    )


def _requests_from_sound_design(
    *,
    state: PipelineState,
    design: dict[str, Any],
    include_music: bool,
    include_sfx: bool,
) -> list[AssetRequest]:
    requests: list[AssetRequest] = []
    if include_music:
        for index, bed in enumerate(_music_beds_for_requests(design, state=state), start=1):
            requests.append(_music_request(state=state, bed=bed, index=index, design=design))
    if include_sfx:
        ambience_index = 1
        for bed in _list_of_dicts(design.get("ambience_beds")):
            requests.append(_ambience_request(bed=bed, index=ambience_index, state=state, design=design))
            ambience_index += 1
        sfx_index = 1
        for moment in _list_of_dicts(design.get("sfx_moments")):
            requests.append(_sfx_request(moment=moment, index=sfx_index, state=state, design=design))
            sfx_index += 1
    return requests


def _music_beds_for_requests(design: dict[str, Any], *, state: PipelineState) -> tuple[dict[str, Any], ...]:
    beds = list(_list_of_dicts(design.get("music_beds")))
    if len(beds) <= 1:
        return tuple(beds)
    timing = state.require_timing()
    filtered: list[dict[str, Any]] = []
    full_timeline_seen = False
    for bed in beds:
        start_sec = _float_or_default(bed.get("start_sec"), default=0.0)
        end_sec = _float_or_default(bed.get("end_sec"), default=timing.duration_sec)
        is_full_timeline = abs(start_sec) <= 0.01 and abs(end_sec - timing.duration_sec) <= 0.01
        if is_full_timeline and full_timeline_seen:
            continue
        if is_full_timeline:
            full_timeline_seen = True
        filtered.append(bed)
    return tuple(filtered)

def _music_request(*, state: PipelineState, bed: dict[str, Any], index: int, design: dict[str, Any]) -> AssetRequest:
    episode = state.require_episode()
    start_sec = _float_or_default(bed.get("start_sec"), default=0.0)
    end_sec = _float_or_default(bed.get("end_sec"), default=state.require_timing().duration_sec)
    duration_sec = max(0.5, end_sec - start_sec)
    raw_prompt = _string_or_default(bed.get("prompt"), _default_music_prompt(title=episode.title, tone=episode.tone))
    prompt = _instrumental_music_prompt(raw_prompt)
    mood = _string_or_none(bed.get("mood"))
    return AssetRequest(
        request_id=f"sound-music-{index:03d}",
        kind="music",
        prompt=prompt,
        duration_sec=duration_sec,
        style_tags=tuple(tag for tag in ("music", "score", mood, episode.tone or "") if tag),
        required=_bool_or_default(bed.get("required"), default=True),
        metadata={
            "stage": "sound",
            "scope": "episode",
            "audio_role": "music_bed",
            "source": design.get("source"),
            "start_sec": start_sec,
            "end_sec": end_sec,
            "duck_under_voiceover": _bool_or_default(bed.get("duck_under_voiceover"), default=True),
            "target_lufs": _float_or_default(bed.get("target_lufs"), default=-24.0),
            "mood": mood,
            "music_policy": "instrumental_only",
            "disallow_vocals": True,
            "mix_notes": dict(design.get("mix_notes") or {}),
            **_agent_metadata(design),
        },
    )


def _ambience_request(*, bed: dict[str, Any], index: int, state: PipelineState, design: dict[str, Any]) -> AssetRequest:
    scene = _scene_by_id(state, _string_or_none(bed.get("scene_id")))
    start_sec, end_sec = _bed_times(bed, scene=scene)
    raw_prompt = _string_or_default(bed.get("prompt"), _default_ambience_prompt(scene))
    prompt = _fit_provider_text(raw_prompt, max_chars=SFX_PROMPT_MAX_CHARS)
    return AssetRequest(
        request_id=f"sound-ambience-{index:03d}",
        kind="sfx",
        scene_id=scene.scene_id if scene else _string_or_none(bed.get("scene_id")),
        prompt=prompt,
        duration_sec=max(0.5, end_sec - start_sec),
        style_tags=tuple(tag for tag in ("sfx", "ambience", scene.role if scene else None, _string_or_none(bed.get("mood"))) if tag),
        required=_bool_or_default(bed.get("required"), default=False),
        metadata={
            "stage": "sound",
            "scope": "scene",
            "audio_role": "ambience_bed",
            "source": design.get("source"),
            "scene_role": scene.role if scene else None,
            "start_sec": start_sec,
            "end_sec": end_sec,
            "duck_under_voiceover": _bool_or_default(bed.get("duck_under_voiceover"), default=True),
            "target_lufs": _float_or_default(bed.get("target_lufs"), default=-30.0),
            "prompt_original_char_count": len(raw_prompt),
            "prompt_max_char_count": SFX_PROMPT_MAX_CHARS,
            "prompt_truncated": len(prompt) < len(raw_prompt),
            "mix_notes": dict(design.get("mix_notes") or {}),
            **_agent_metadata(design),
        },
    )


def _sfx_request(*, moment: dict[str, Any], index: int, state: PipelineState, design: dict[str, Any]) -> AssetRequest:
    scene = _scene_by_id(state, _string_or_none(moment.get("scene_id")))
    duration_sec = _float_or_default(moment.get("duration_sec"), default=1.2)
    start_sec = _moment_start_sec(moment, scene=scene, duration_sec=duration_sec)
    end_sec = start_sec + max(0.2, duration_sec)
    raw_prompt = _string_or_default(moment.get("prompt"), _default_sfx_prompt(scene))
    prompt = _fit_provider_text(raw_prompt, max_chars=SFX_PROMPT_MAX_CHARS)
    return AssetRequest(
        request_id=f"sound-sfx-{index:03d}",
        kind="sfx",
        scene_id=scene.scene_id if scene else _string_or_none(moment.get("scene_id")),
        prompt=prompt,
        duration_sec=max(0.2, duration_sec),
        style_tags=tuple(tag for tag in ("sfx", "moment", _string_or_none(moment.get("mood"))) if tag),
        required=_bool_or_default(moment.get("required"), default=False),
        metadata={
            "stage": "sound",
            "scope": "moment",
            "audio_role": "sfx_moment",
            "mix_priority": _string_or_none(moment.get("mix_priority")) or "accent",
            "moment_intent": _string_or_none(moment.get("intent")) or _string_or_none(moment.get("mood")) or "story_punctuation",
            "source": design.get("source"),
            "scene_role": scene.role if scene else None,
            "start_sec": round(start_sec, 3),
            "end_sec": round(end_sec, 3),
            "time_hint": _string_or_none(moment.get("time_hint")),
            "anchor_text": _string_or_none(moment.get("anchor_text")),
            "placement_source": "derived_time_hint",
            "duck_under_voiceover": _bool_or_default(moment.get("duck_under_voiceover"), default=False),
            "target_lufs": _float_or_default(moment.get("target_lufs"), default=-19.0),
            "standout_policy": "short_editorial_accent_above_music_below_voiceover",
            "prompt_original_char_count": len(raw_prompt),
            "prompt_max_char_count": SFX_PROMPT_MAX_CHARS,
            "prompt_truncated": len(prompt) < len(raw_prompt),
            "mix_notes": dict(design.get("mix_notes") or {}),
            **_agent_metadata(design),
        },
    )


def _default_music_prompt(*, title: str, tone: str | None) -> str:
    parts = [
        f"subtle background score for {title}",
        "cinematic documentary",
        "slow evolving bed",
        "instrumental only",
        "no vocals",
        "no singing",
        "no lyrics",
        "no spoken words",
        "support narration",
        "do not overpower voiceover",
    ]
    if tone:
        parts.append(tone)
    return ", ".join(parts)


def _default_ambience_prompt(scene: ScenePlan | None) -> str:
    if scene is None:
        return "subtle neutral room tone, low-volume texture, support voiceover"
    return ", ".join(
        (
            f"subtle ambience for scene: {scene.title}",
            f"narration context: {scene.narration}",
            "natural low-volume texture",
            "support voiceover",
        )
    )


def _default_sfx_prompt(scene: ScenePlan | None) -> str:
    if scene is None:
        return "subtle soft transition accent, cinematic documentary, do not overpower narration"
    return ", ".join(
        (
            f"subtle sound accent for scene: {scene.title}",
            "short cinematic texture",
            "support voiceover",
        )
    )


def _deterministic_sound_design(state: PipelineState, *, diagnostic: dict | None = None) -> dict[str, Any]:
    episode = state.require_episode()
    timing = state.require_timing()
    scenes = [scene for scene in state.scenes if scene.actual_duration_sec is not None and scene.actual_duration_sec > 0]
    design: dict[str, Any] = {
        "source": "deterministic_sound_design",
        "music_beds": (
            (
                {
                    "id": "music-001",
                    "start_sec": 0.0,
                    "end_sec": timing.duration_sec,
                    "prompt": _default_music_prompt(title=episode.title, tone=episode.tone),
                    "mood": episode.tone or "cinematic documentary",
                    "duck_under_voiceover": True,
                    "target_lufs": -24,
                    "required": True,
                },
            )
            if timing.duration_sec > 0
            else ()
        ),
        "ambience_beds": tuple(
            {
                "scene_id": scene.scene_id,
                "start_sec": _scene_start(scene),
                "end_sec": _scene_end(scene),
                "prompt": _default_ambience_prompt(scene),
                "mood": scene.role,
                "duck_under_voiceover": True,
                "target_lufs": -30,
                "required": False,
            }
            for scene in scenes
        ),
        "sfx_moments": (),
        "mix_notes": {
            "voice_priority": "highest",
            "music_lufs": -24,
            "ambience_lufs": -30,
            "sfx_lufs": -19,
            "avoid": (
                "vocals",
                "singing",
                "lyrics",
                "spoken words",
                "busy percussion",
                "sharp transients under narration",
            ),
        },
    }
    if diagnostic:
        design["diagnostic"] = diagnostic
    return design


def _normalize_agent_sound_design(intent: dict[str, Any], *, state: PipelineState) -> dict[str, Any]:
    if "prompt" in intent and not any(key in intent for key in ("music_beds", "ambience_beds", "sfx_moments")):
        return _legacy_prompt_sound_design(intent, state=state)
    design = {
        "source": "sound_director_agent",
        "music_beds": tuple(_normalize_music_bed(item, index=index, state=state) for index, item in enumerate(_list_of_dicts(intent.get("music_beds")), start=1)),
        "ambience_beds": tuple(_normalize_ambience_bed(item, state=state) for item in _list_of_dicts(intent.get("ambience_beds"))),
        "sfx_moments": tuple(_normalize_sfx_moment(item, state=state) for item in _list_of_dicts(intent.get("sfx_moments"))),
        "mix_notes": _default_mix_notes(),
    }
    if not design["music_beds"] and not design["ambience_beds"] and not design["sfx_moments"]:
        raise AgentContractError("sound_director agent must return music_beds, ambience_beds, or sfx_moments.")
    return design


def _legacy_prompt_sound_design(intent: dict[str, Any], *, state: PipelineState) -> dict[str, Any]:
    design = _deterministic_sound_design(state)
    prompt = _string_or_none(intent.get("prompt"))
    if prompt:
        design["source"] = "sound_director_agent_legacy_prompt"
        music_beds = list(_list_of_dicts(design.get("music_beds")))
        if music_beds:
            music_beds[0] = {**music_beds[0], "prompt": prompt}
            design["music_beds"] = tuple(music_beds)
    return design


def _normalize_music_bed(item: dict[str, Any], *, index: int, state: PipelineState) -> dict[str, Any]:
    timing = state.require_timing()
    scene = _scene_by_id(state, _string_or_none(item.get("scene_id")))
    if scene is not None:
        start_sec, end_sec = _bed_times(item, scene=scene)
    else:
        start_sec = _float_or_default(item.get("start_sec"), default=0.0)
        end_sec = _float_or_default(item.get("end_sec"), default=timing.duration_sec)
    if end_sec <= start_sec:
        end_sec = timing.duration_sec if timing.duration_sec > start_sec else start_sec + 1.0
    prompt = _string_or_none(item.get("prompt"))
    if not prompt:
        raise AgentContractError("music_beds[%s] is missing prompt." % index)
    return {
        "id": f"music-{index:03d}",
        "scene_id": scene.scene_id if scene else _string_or_none(item.get("scene_id")),
        "start_sec": round(max(0.0, start_sec), 3),
        "end_sec": round(min(max(end_sec, start_sec + 0.5), max(timing.duration_sec, start_sec + 0.5)), 3),
        "prompt": _instrumental_music_prompt(prompt),
        "mood": _string_or_none(item.get("mood")),
        "duck_under_voiceover": True,
        "target_lufs": -24.0,
        "required": True,
    }


def _normalize_ambience_bed(item: dict[str, Any], *, state: PipelineState) -> dict[str, Any]:
    scene = _scene_by_id(state, _string_or_none(item.get("scene_id")))
    start_sec, end_sec = _bed_times(item, scene=scene)
    prompt = _string_or_none(item.get("prompt"))
    if not prompt:
        raise AgentContractError("ambience_beds item is missing prompt.")
    return {
        "scene_id": scene.scene_id if scene else _string_or_none(item.get("scene_id")),
        "start_sec": start_sec,
        "end_sec": end_sec,
        "prompt": prompt,
        "mood": _string_or_none(item.get("mood")),
        "duck_under_voiceover": True,
        "target_lufs": -30.0,
        "required": False,
    }


def _normalize_sfx_moment(item: dict[str, Any], *, state: PipelineState) -> dict[str, Any]:
    prompt = _string_or_none(item.get("prompt"))
    if not prompt:
        raise AgentContractError("sfx_moments item is missing prompt.")
    scene = _scene_by_id(state, _string_or_none(item.get("scene_id")))
    duration_sec = _float_or_default(item.get("duration_sec"), default=1.2)
    start_sec = _moment_start_sec(item, scene=scene, duration_sec=duration_sec)
    return {
        "scene_id": scene.scene_id if scene else _string_or_none(item.get("scene_id")),
        "start_sec": start_sec,
        "duration_sec": max(0.2, duration_sec),
        "time_hint": _string_or_none(item.get("time_hint")),
        "anchor_text": _string_or_none(item.get("anchor_text")),
        "prompt": prompt,
        "mood": _string_or_none(item.get("mood")),
        "duck_under_voiceover": False,
        "target_lufs": -19.0,
        "mix_priority": "accent",
        "intent": _string_or_none(item.get("mood")),
        "required": False,
    }


def _default_mix_notes() -> dict[str, Any]:
    return {
        "voice_priority": "highest",
        "music_lufs": -24,
        "ambience_lufs": -30,
        "sfx_lufs": -19,
        "avoid": (
            "vocals",
            "singing",
            "lyrics",
            "spoken words",
            "busy percussion",
            "sharp transients under narration",
        ),
    }


def _scene_sound_context(scene: ScenePlan) -> dict[str, Any]:
    return {
        "scene_id": scene.scene_id,
        "title": scene.title,
        "role": scene.role,
        "narration": scene.narration,
        "start_sec": _scene_start(scene),
        "end_sec": _scene_end(scene),
        "duration_sec": scene.actual_duration_sec,
    }


def _scene_by_id(state: PipelineState, scene_id: str | None) -> ScenePlan | None:
    if scene_id:
        for scene in state.scenes:
            if scene.scene_id == scene_id:
                return scene
    return None


def _scene_start(scene: ScenePlan) -> float:
    value = scene.metadata.get("start_sec")
    return _float_or_default(value, default=0.0)


def _scene_end(scene: ScenePlan) -> float:
    value = scene.metadata.get("end_sec")
    default = _scene_start(scene) + max(0.5, float(scene.actual_duration_sec or 0.5))
    return _float_or_default(value, default=default)


def _bed_times(item: dict[str, Any], *, scene: ScenePlan | None) -> tuple[float, float]:
    start_sec = _scene_start(scene) if scene else 0.0
    end_sec = _scene_end(scene) if scene else start_sec + 5.0
    if end_sec <= start_sec:
        end_sec = start_sec + 0.5
    return round(max(0.0, start_sec), 3), round(end_sec, 3)


def _moment_start_sec(item: dict[str, Any], *, scene: ScenePlan | None, duration_sec: float) -> float:
    if scene is None:
        return 0.0
    scene_start = _scene_start(scene)
    scene_end = _scene_end(scene)
    hint = (_string_or_none(item.get("time_hint")) or "middle").lower()
    if hint in {"opening", "start", "beginning"}:
        return scene_start + 0.5
    if hint in {"ending", "end", "close"}:
        return max(scene_start, scene_end - duration_sec - 0.2)
    return max(scene_start, scene_start + ((scene_end - scene_start) / 2.0) - (duration_sec / 2.0))


def _agent_metadata(design: dict[str, Any]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    trace = design.get("agent_trace")
    if isinstance(trace, dict):
        metadata["agent_trace"] = trace
    diagnostic = design.get("diagnostic")
    if isinstance(diagnostic, dict):
        metadata["agent_diagnostics"] = (diagnostic,)
    return metadata


def _list_of_dicts(value: object) -> tuple[dict[str, Any], ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(dict(item) for item in value if isinstance(item, dict))


def _string_or_none(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _string_or_default(value: object, default: str) -> str:
    return _string_or_none(value) or default


def _instrumental_music_prompt(prompt: str) -> str:
    policy = "Instrumental score only. No vocals, no singing, no lyrics, no spoken words, no choir, no humming."
    lower = prompt.lower()
    if "instrumental score only" in lower and "no vocals" in lower and "no lyrics" in lower:
        return prompt
    return f"{prompt.strip()}. {policy}"


def _bool_or_default(value: object, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    return default


def _float_or_default(value: object, *, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return default
    return default


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fit_provider_text(value: str, *, max_chars: int) -> str:
    text = " ".join(value.split()).strip()
    if len(text) <= max_chars:
        return text
    suffix = "..."
    return text[: max_chars - len(suffix)].rstrip(" ,.;:-") + suffix
