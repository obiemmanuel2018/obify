from __future__ import annotations

from dataclasses import replace
from dataclasses import dataclass
from obify.agents import AgentRegistry
from obify.domain import AssetPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.observability.activity import emit_stage_activity
from obify.pipeline.runtime.cache import (
    asset_request_stage_cache_fingerprint,
    cached_asset_requests_for_stage,
    merge_cached_asset_requests_for_stage,
    stamp_asset_requests_for_stage,
)
from obify.pipeline.stages.prepare.sound.director import (
    SOUND_DIRECTOR_PLAN_NAME,
    build_sound_design,
    load_sound_director_plan,
    write_sound_director_plan,
    write_sound_director_plan_from_asset_metadata,
)
from obify.pipeline.stages.prepare.sound.requests import requests_from_sound_design
from obify.pipeline.stages.prepare.sound.direction_stage import (
    SoundDirectionStage,
    narration_only_direction,
    sound_timeline_mode,
)
from obify.pipeline.stages.prepare.sound.timeline import (
    SoundTimelineError,
    resolve_sound_timeline,
    sound_design_from_timeline,
    write_sound_timeline_markdown,
)


@dataclass(frozen=True)
class SoundStage:
    """Create a timed sound design plan and audio asset requests."""

    agents: AgentRegistry | None = None
    include_music: bool = True
    include_sfx: bool = True
    name: str = "sound"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if sound_timeline_mode(context.settings) == "legacy":
            return self._run_legacy(context, state)
        required_music, required_sfx = _enabled_generated_audio(context.settings)
        timing = state.require_timing()
        direction = state.sound_direction or narration_only_direction()
        if (
            (required_music or required_sfx)
            and state.script is not None
            and direction.source.startswith("narration_only")
        ):
            emit_stage_activity(
                context,
                stage=self.name,
                action="refreshing failed sound direction",
                subject="enabled generated audio",
                detail="a cached narration-only fallback cannot satisfy enabled music or SFX",
                prefix="Sound Director",
            )
            state = SoundDirectionStage(agents=self.agents).run(
                context, replace(state, sound_direction=None, sound_timeline=None)
            )
            direction = state.sound_direction or narration_only_direction()
        try:
            timeline = resolve_sound_timeline(direction, timing)
        except SoundTimelineError as exc:
            if required_music or required_sfx:
                raise SoundTimelineError(
                    "Sound planning failed while generated audio is enabled; "
                    "prepare cannot fall back to narration-only. "
                    f"Fix the sound direction and rerun prepare. Detail: {exc}"
                ) from exc
            fallback = narration_only_direction(
                diagnostic={
                    "stage": self.name,
                    "reason": str(exc),
                    "fallback": "narration-only editorial sound timeline",
                }
            )
            state = state.with_sound_direction(fallback)
            timeline = resolve_sound_timeline(fallback, timing)
        _require_enabled_sound_cues(
            timeline,
            include_music=required_music,
            include_sfx=required_sfx,
        )
        write_sound_timeline_markdown(context, timeline)
        if state.sound_timeline != timeline:
            state = state.with_sound_timeline(timeline)
        existing = state.assets or AssetPlan()
        input_fingerprint = asset_request_stage_cache_fingerprint(context, state, self.name)
        existing_stage_requests = tuple(
            request for request in existing.requests if request.metadata.get("stage") == self.name
        )
        if existing_stage_requests:
            emit_stage_activity(
                context, stage=self.name, action="reusing existing sound requests",
                subject=f"{len(existing_stage_requests)} request(s)",
                detail="sound requests already exist in the asset plan", prefix="Sound Director",
            )
            write_sound_director_plan_from_asset_metadata(context, state, self.name)
            return state

        cached_requests = cached_asset_requests_for_stage(
            context, stage_name=self.name, input_fingerprint=input_fingerprint
        )
        if cached_requests:
            emit_stage_activity(
                context, stage=self.name, action="reusing cached sound requests",
                subject=f"{len(cached_requests)} request(s)",
                detail="cached sound requests exist", prefix="Sound Director",
            )
            plan = merge_cached_asset_requests_for_stage(
                existing,
                stage_name=self.name,
                cached_requests=cached_requests,
                metadata={
                    "sound_request_count": len(cached_requests),
                    "sound_timing_duration_sec": timing.duration_sec,
                    "sound_cache_status": "reused",
                    "sound_generation_required": required_music or required_sfx,
                },
            )
            write_sound_director_plan_from_asset_metadata(context, state, self.name)
            return state.with_assets(plan).with_artifact(
                "sound_stage_cache",
                {
                    "status": "reused", "stage": self.name,
                    "fingerprint": input_fingerprint,
                    "request_count": len(cached_requests),
                },
            )

        design = sound_design_from_timeline(timeline)
        diagnostic = None
        sound_cache_status = "sound_timeline_resolved"
        write_sound_director_plan(
            context, design, stage_name=self.name, diagnostic=diagnostic,
            include_music=self.include_music, include_sfx=self.include_sfx,
            timing_duration_sec=timing.duration_sec,
        )

        diagnostics = [diagnostic] if diagnostic else []
        requests = requests_from_sound_design(
            state=state, design=design,
            include_music=self.include_music, include_sfx=self.include_sfx,
        )
        emit_stage_activity(
            context, stage=self.name, action="planned sound assets",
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
                "sound_generation_required": required_music or required_sfx,
                "sound_design": design,
                "sound_timeline": timeline,
                "sound_design_source": design.get("source"),
                **({"sound_cache_status": sound_cache_status} if sound_cache_status else {}),
                **({"agent_diagnostics": tuple(diagnostics)} if diagnostics else {}),
            },
        )
        plan = stamp_asset_requests_for_stage(
            plan, stage_name=self.name, input_fingerprint=input_fingerprint
        )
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

    def _run_legacy(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        """Preserve the pre-editorial request shape for explicitly opted-out channels."""

        timing = state.require_timing()
        existing = state.assets or AssetPlan()
        existing_requests = tuple(
            request for request in existing.requests if request.metadata.get("stage") == self.name
        )
        if existing_requests:
            return state
        design = load_sound_director_plan(context)
        diagnostic = None
        if design is None:
            design, diagnostic = build_sound_design(self.agents, context, state, self.name)
            write_sound_director_plan(
                context,
                design,
                stage_name=self.name,
                diagnostic=diagnostic,
                include_music=self.include_music,
                include_sfx=self.include_sfx,
                timing_duration_sec=timing.duration_sec,
            )
        requests = requests_from_sound_design(
            state=state,
            design=design,
            include_music=self.include_music,
            include_sfx=self.include_sfx,
        )
        plan = AssetPlan(
            requests=(*existing.requests, *requests),
            assets=existing.assets,
            metadata={
                **existing.metadata,
                "sound_design": design,
                "sound_design_source": design.get("source"),
                "sound_timeline_mode": "legacy",
                **({"agent_diagnostics": (diagnostic,)} if diagnostic else {}),
            },
        )
        return state.with_assets(plan)


def _require_enabled_sound_cues(
    timeline,
    *,
    include_music: bool,
    include_sfx: bool,
) -> None:
    """Prevent enabled sound generation from being reported as narration-only success."""

    kinds = {cue.kind for cue in timeline.cues}
    missing: list[str] = []
    music_present = "music" in kinds
    non_music_present = bool(kinds.intersection({"ambience", "sfx"}))
    if include_music and include_sfx:
        # Enabled providers are available creative tools, not a requirement to layer every
        # sound type into an episode. Require a generated layer, but allow an editorially
        # justified music-only or ambience/SFX-only timeline.
        if not music_present and not non_music_present:
            missing.append("generated sound")
    elif include_music and not music_present:
        missing.append("music")
    elif include_sfx and not non_music_present:
        missing.append("ambience or SFX")
    if missing:
        raise SoundTimelineError(
            "Generated sound is enabled but the sound direction produced no "
            f"{', '.join(missing)} cue(s); prepare cannot fall back to narration-only. "
            "Fix the sound direction and rerun prepare."
        )


def _enabled_generated_audio(settings: dict) -> tuple[bool, bool]:
    generation = settings.get("generation") if isinstance(settings.get("generation"), dict) else {}
    music = generation.get("music") if isinstance(generation.get("music"), dict) else {}
    sfx = generation.get("sfx") if isinstance(generation.get("sfx"), dict) else {}
    return music.get("enabled") is True, sfx.get("enabled") is True
