from __future__ import annotations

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

        design = load_sound_director_plan(context)
        diagnostic = None
        sound_cache_status = "sound_director_plan_reused" if design is not None else None
        if design is None:
            emit_stage_activity(
                context, stage=self.name, action="asking sound director",
                subject="music and SFX plan", detail=f"duration {timing.duration_sec:.1f}s",
                prefix="Sound Director",
            )
            design, diagnostic = build_sound_design(self.agents, context, state, self.name)
            write_sound_director_plan(
                context, design, stage_name=self.name, diagnostic=diagnostic,
                include_music=self.include_music, include_sfx=self.include_sfx,
                timing_duration_sec=timing.duration_sec,
            )
        else:
            emit_stage_activity(
                context, stage=self.name, action="reusing sound director plan",
                subject=SOUND_DIRECTOR_PLAN_NAME,
                detail=f"duration {timing.duration_sec:.1f}s", prefix="Sound Director",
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
                "sound_design": design,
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
