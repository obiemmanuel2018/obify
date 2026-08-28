from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.production.policies import (
    ProductionPipelineOptions,
    policy_for_options,
    renderers_for_options,
)
from obify.pipeline.contracts.graph import PRODUCTION_STAGE_SPECS
from obify.pipeline.runtime.milestones import MilestoneStage
from obify.pipeline.runtime.orchestrator import PipelineOrchestrator
from obify.pipeline.stages.plan.foundation.creative_brief_stage import AgentCreativeBriefStage
from obify.pipeline.stages.plan.foundation.production_brief_stage import ProductionBriefStage
from obify.pipeline.stages.plan.packaging.upload_package_stage import UploadPackageStage
from obify.pipeline.stages.plan.research.research_stage import BriefResearchStage
from obify.pipeline.stages.plan.research.source_grounding_repair_stage import SourceGroundingRepairStage
from obify.pipeline.stages.plan.story.editorial_stage import EditorialStage
from obify.pipeline.stages.plan.story.retention_stage import RetentionStage
from obify.pipeline.stages.plan.story.scene_stage import SceneStage
from obify.pipeline.stages.plan.story.script_quality_stage import ScriptQualityStage
from obify.pipeline.stages.plan.story.script_stage import ScriptStage
from obify.pipeline.stages.plan.strategy.channel_strategy_stage import ChannelStrategyStage
from obify.pipeline.stages.plan.validation.evidence_binder_stage import EvidenceBinderStage
from obify.pipeline.stages.plan.validation.plan_quality_stage import PlanQualityStage
from obify.pipeline.stages.plan.validation.production_gate_stage import (
    ProductionGateEnforcementStage,
    ProductionGateStage,
)
from obify.pipeline.stages.prepare.assets.decisions import AssetDecisionStage
from obify.pipeline.stages.prepare.assets.providers import PlaceholderAssetProvider
from obify.pipeline.stages.prepare.assets.stage import AssetStage
from obify.pipeline.stages.prepare.characters.discovery import CharacterDiscoveryStage
from obify.pipeline.stages.prepare.characters.stage import CharacterStage
from obify.pipeline.stages.prepare.motion.stage import MotionStage
from obify.pipeline.stages.prepare.sound.stage import SoundStage
from obify.pipeline.stages.prepare.sound.direction_stage import SoundDirectionStage
from obify.pipeline.stages.prepare.sound.readiness import AudioCueReadinessStage
from obify.pipeline.stages.prepare.timing.clip_planning_stage import ClipPlanningStage
from obify.pipeline.stages.prepare.timing.timing_stage import TimingStage
from obify.pipeline.stages.prepare.visuals.stage import VisualStage
from obify.pipeline.stages.prepare.voiceover.direction import VoiceoverDirectionStage
from obify.pipeline.stages.prepare.voiceover.stage import VoiceoverStage
from obify.pipeline.stages.render.finishing.assembly_stage import AssemblyStage
from obify.pipeline.stages.render.finishing.audio_mix_stage import AudioMixStage
from obify.pipeline.stages.render.finishing.sound_quality_stage import SoundQualityStage
from obify.pipeline.stages.render.finishing.render_stage import RenderStage
from obify.pipeline.stages.render.finishing.subtitle_stage import SubtitleStage
from obify.pipeline.stages.render.motion.depth_map_stage import DepthMapStage
from obify.pipeline.stages.render.motion.motion_quality_stage import MotionQualityStage
from obify.pipeline.stages.render.motion.motion_render_stage import MotionRenderStage
from obify.pipeline.stages.review.review_stage import ReviewStage
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.research.disposition_stage import ResearchDispositionStage


@dataclass(frozen=True)
class _ConditionalSoundStage:
    stage: SoundStage
    name: str = "sound"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        generation = context.settings.get("generation")
        generation = generation if isinstance(generation, dict) else {}
        music = generation.get("music") if isinstance(generation.get("music"), dict) else {}
        sfx = generation.get("sfx") if isinstance(generation.get("sfx"), dict) else {}
        return SoundStage(
            agents=self.stage.agents,
            include_music=music.get("enabled") is True,
            include_sfx=sfx.get("enabled") is True,
        ).run(context, state)


@dataclass(frozen=True)
class _ConditionalMotionStage:
    stage: Any

    @property
    def name(self) -> str:
        return self.stage.name

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        motion = context.settings.get("motion")
        motion = motion if isinstance(motion, dict) else {}
        if motion.get("enabled") is not True:
            return state
        return self.stage.run(context, state)


@dataclass(frozen=True)
class _ConfiguredSubtitleStage:
    ffmpeg_exe: str = "ffmpeg"
    name: str = "subtitles"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        captions = context.settings.get("captions")
        captions = captions if isinstance(captions, dict) else {}
        return SubtitleStage(
            ffmpeg_exe=self.ffmpeg_exe,
            burn_in=captions.get("burn_in") is True,
        ).run(context, state)


def build_production_orchestrator(
    options: ProductionPipelineOptions | None = None,
) -> PipelineOrchestrator:
    """Build the standard v2 production orchestrator."""

    options = options or ProductionPipelineOptions()
    return PipelineOrchestrator(
        build_production_stages(options),
        progress=options.progress,
        progress_label=options.progress_label,
    )


def build_production_stages(
    options: ProductionPipelineOptions | None = None,
):
    """Build the standard v2 production stage sequence."""

    options = options or ProductionPipelineOptions()
    asset_provider = options.asset_provider or PlaceholderAssetProvider()
    renderers = renderers_for_options(options)
    policy = policy_for_options(options, renderers)
    readiness = options.readiness_policy
    steps_by_milestone = {
        "plan_foundation": (
            ChannelStrategyStage(),
            AgentCreativeBriefStage(),
            ProductionBriefStage(agents=options.agents),
            BriefResearchStage(provider=options.research_provider),
            ResearchDispositionStage(),
        ),
        "story": (
            RetentionStage(agents=options.agents),
            EditorialStage(agents=options.agents),
            ScriptStage(agents=options.agents),
            ScriptQualityStage(agents=options.agents),
            SceneStage(),
            SoundDirectionStage(agents=options.agents),
            SourceGroundingRepairStage(),
        ),
        "plan_validation": (
            EvidenceBinderStage(),
            PlanQualityStage(),
            UploadPackageStage(agents=options.agents),
            ProductionGateStage(),
            ProductionGateEnforcementStage(),
        ),
        "voiceover": (
            VoiceoverDirectionStage(agents=options.agents),
            VoiceoverStage(provider=options.voiceover_provider)
            if options.voiceover_provider is not None
            else VoiceoverStage(),
        ),
        "timing": (TimingStage(), ClipPlanningStage()),
        "visual": (
            CharacterDiscoveryStage(agents=options.agents),
            VisualStage(agents=options.agents),
        ),
        "characters": (CharacterStage(provider=asset_provider),),
        "assets": (
            _ConditionalSoundStage(SoundStage(agents=options.agents)),
            AssetDecisionStage(),
            AssetStage(
                provider=asset_provider,
                packaging_agents=options.agents,
                quality_agents=options.agents,
            ),
            AudioCueReadinessStage(),
        ),
        "render": (
            _ConditionalMotionStage(MotionStage(agents=options.agents)),
            _ConditionalMotionStage(DepthMapStage(execute=options.execute_render)),
            _ConditionalMotionStage(
                MotionRenderStage(
                    providers=options.motion_providers,
                    execute=options.execute_render,
                )
            ),
            _ConditionalMotionStage(
                MotionQualityStage(
                    enabled=options.execute_render,
                    enforce=options.execute_render,
                )
            ),
            RenderStage(
                renderers=renderers,
                available_renderers=policy.available_renderers,
                unavailable_renderer_policy=policy.unavailable_renderer_policy,
                execute=options.execute_render,
            ),
        ),
        "finalize": (
            AssemblyStage(
                require_rendered=options.require_rendered_assembly
                or (readiness.require_rendered_assembly if readiness is not None else False)
            ),
            AudioMixStage(),
            SoundQualityStage(agents=options.agents),
            _ConfiguredSubtitleStage(),
        ),
        "review": (ReviewStage(agents=options.agents),),
    }
    resumable_substeps = {"voiceover"}
    return tuple(
        MilestoneStage(
            spec.name,
            steps_by_milestone[spec.name],
            reuse_substep_cache=spec.name in resumable_substeps,
        )
        for spec in PRODUCTION_STAGE_SPECS
        if options.include_review or spec.name != "review"
    )


def production_stage_by_name(
    options: ProductionPipelineOptions | None = None,
):
    """Build a name-indexed map of standard v2 production stages."""

    return {stage.name: stage for stage in build_production_stages(options)}


def run_production_pipeline(
    context: PipelineContext,
    *,
    options: ProductionPipelineOptions | None = None,
    state: PipelineState | None = None,
) -> PipelineState:
    """Run the standard v2 production pipeline."""

    if options is None:
        options = ProductionPipelineOptions(production_mode=context.settings.get("production_mode"))
    return build_production_orchestrator(options).run(context, state)

