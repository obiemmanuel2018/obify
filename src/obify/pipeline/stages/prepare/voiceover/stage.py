from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from obify.domain import VoiceoverPlan
from obify.domain.timing import TimingPlan
from obify.generation.voiceover_alignment import alignment_from_provider_metadata
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.observability.activity import emit_stage_activity
from obify.storage import ArtifactRef

from .cache import (
    cached_voiceover,
    migrate_legacy_raw_source,
    raw_output_path,
)
from .chunks import (
    chunked_voiceover,
    should_execute_chunks,
    voiceover_with_required_alignment,
)
from .policy import voiceover_processing_policy
from .processing import processed_voiceover
from .providers import FakeVoiceoverProvider, VoiceoverProvider, output_suffix, requires_alignment


@dataclass(frozen=True)
class VoiceoverStage:
    """Generate or register narration voiceover for the episode."""

    provider: VoiceoverProvider = FakeVoiceoverProvider()
    name: str = "voiceover"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        policy = voiceover_processing_policy(context.settings)
        if (
            state.timing is not None
            and state.timing.voiceover is not None
            and voiceover_media_exists(context, state.timing.voiceover)
            and voiceover_speed_matches(state.timing.voiceover, policy)
        ):
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing existing voiceover",
                subject=state.timing.voiceover.asset_id,
                detail=f"duration {state.timing.voiceover.duration_sec:.1f}s",
                prefix="Voiceover",
            )
            return state

        context.ensure_structure()
        script = state.require_script()
        suffix = output_suffix(self.provider)
        output_path = context.cache.asset_artifact("voiceover", f"voiceover{suffix}")
        if should_execute_chunks(state):
            chunk_count = (
                len(state.voiceover_chunks.chunks) if state.voiceover_chunks is not None else 0
            )
            emit_stage_activity(
                context,
                stage=self.name,
                action="preparing chunked narration",
                subject=f"{chunk_count} chunk(s)",
                detail=f"provider={getattr(self.provider, 'name', 'unknown')}",
                prefix="Voiceover",
            )
            voiceover, alignment = chunked_voiceover(
                context=context,
                state=state,
                script=script,
                output_path=output_path,
                provider=self.provider,
                suffix=suffix,
                policy=policy,
            )
        else:
            raw_output = raw_output_path(output_path)
            migrate_legacy_raw_source(output_path, raw_output)
            cached = cached_voiceover(script, raw_output, provider=self.provider)
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing cached narration" if cached is not None else "generating narration",
                subject=context.project.relative_path(raw_output),
                detail=f"provider={getattr(self.provider, 'name', 'unknown')}",
                prefix="Voiceover",
            )
            raw_voiceover = voiceover_with_required_alignment(
                script=script,
                output_path=raw_output,
                provider=self.provider,
                cached_voiceover=cached,
            )
            raw_alignment = alignment_from_provider_metadata(script, raw_voiceover)
            voiceover, alignment = processed_voiceover(
                context=context,
                raw_voiceover=raw_voiceover,
                raw_alignment=raw_alignment,
                output_path=output_path,
                policy=policy,
                ffmpeg_exe=str(getattr(self.provider, "ffmpeg_exe", "ffmpeg")),
                ffprobe_exe=str(getattr(self.provider, "ffprobe_exe", "ffprobe")),
            )
        relative_voiceover = relative_voiceover_plan(context, voiceover)
        if alignment is None:
            alignment = alignment_from_provider_metadata(script, relative_voiceover)
        if requires_alignment(self.provider) and alignment is None:
            raise ValueError(
                "Voiceover alignment is required for this provider, but no usable ElevenLabs word timing was available."
            )
        emit_stage_activity(
            context,
            stage=self.name,
            action="prepared narration timing",
            subject=context.project.relative_path(Path(relative_voiceover.path)),
            detail=(
                f"duration {relative_voiceover.duration_sec:.1f}s "
                f"alignment={alignment.source if alignment is not None else 'none'}"
            ),
            prefix="Voiceover",
        )
        timing = TimingPlan(
            duration_sec=relative_voiceover.duration_sec,
            source="voiceover",
            voiceover=relative_voiceover,
            metadata={
                "stage": self.name,
                "provider": relative_voiceover.provider or "unknown",
                "speed_multiplier": policy.speed_multiplier,
                "alignment_source": alignment.source if alignment is not None else None,
                "alignment_required": requires_alignment(self.provider),
                "voiceover_mode": "chunked"
                if relative_voiceover.metadata.get("chunked")
                else "single",
            },
        )
        artifact = ArtifactRef(
            artifact_id=relative_voiceover.asset_id,
            path=output_path,
            kind="voiceover",
            stage=self.name,
            metadata={
                "duration_sec": relative_voiceover.duration_sec,
                "provider": relative_voiceover.provider,
                "speed_multiplier": policy.speed_multiplier,
                "placeholder": relative_voiceover.metadata.get("placeholder", False),
                "alignment_source": alignment.source if alignment is not None else None,
            },
        )
        invalidated = replace(
            state,
            clips=None,
            asset_decisions=None,
            assets=None,
            characters=None,
            motion=None,
            render=None,
            assembly=None,
            review=None,
            approval=None,
        )
        updated = invalidated.with_timing(timing).with_registered_artifact(artifact)
        if alignment is not None:
            updated = updated.with_voiceover_alignment(alignment)
        return updated


def voiceover_media_exists(context: PipelineContext, voiceover: VoiceoverPlan) -> bool:
    if not context.project.resolve(voiceover.path).exists():
        return False
    chunks = voiceover.metadata.get("chunks") if isinstance(voiceover.metadata, dict) else None
    if isinstance(chunks, (list, tuple)):
        for chunk in chunks:
            path = chunk.get("path") if isinstance(chunk, dict) else None
            if (
                isinstance(path, str)
                and path.strip()
                and not context.project.resolve(path).exists()
            ):
                return False
    return True


def voiceover_speed_matches(voiceover: VoiceoverPlan, policy) -> bool:
    try:
        recorded = float(voiceover.metadata["speed_multiplier"])
    except (KeyError, TypeError, ValueError):
        return False
    return abs(recorded - policy.speed_multiplier) < 0.000001


def relative_voiceover_plan(context: PipelineContext, voiceover: VoiceoverPlan) -> VoiceoverPlan:
    return VoiceoverPlan(
        asset_id=voiceover.asset_id,
        path=context.project.relative_path(Path(voiceover.path)),
        duration_sec=voiceover.duration_sec,
        provider=voiceover.provider,
        voice_id=voiceover.voice_id,
        metadata=voiceover.metadata,
    )
