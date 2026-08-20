from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from obify.agents import AgentRegistry
from obify.pipeline.context import PipelineContext
from obify.pipeline.graph import PRODUCTION_STAGE_SPECS
from obify.pipeline.milestone import MilestoneStage
from obify.pipeline.orchestrator import PipelineOrchestrator
from obify.pipeline.progress import ProgressReporter
from obify.pipeline.stages import (
    AgentCreativeBriefStage,
    AssemblyStage,
    AudioMixStage,
    AssetDecisionStage,
    AssetProvider,
    AssetStage,
    BriefResearchStage,
    CharacterPlanningStage,
    CharacterReferenceStage,
    ChannelStrategyStage,
    ClipPlanningStage,
    PlaceholderAssetProvider,
    ContinuityStage,
    DepthMapStage,
    EditorialStage,
    EvidenceBinderStage,
    MotionProvider,
    MotionQualityStage,
    MotionRenderStage,
    MotionStage,
    PlanQualityStage,
    ProductionGateEnforcementStage,
    ProductionAnchorStage,
    ProductionGateStage,
    ProductionBriefStage,
    RetentionStage,
    RenderStage,
    ReviewStage,
    SceneStage,
    SceneVisualPlanningStage,
    ShotCardPlanningStage,
    ScriptStage,
    ScriptQualityStage,
    SourceGroundingRepairStage,
    SoundStage,
    SubtitleStage,
    TimingStage,
    UploadPackageStage,
    VisualBibleStage,
    VisualRequestStage,
    VoiceoverProvider,
    VoiceoverDirectionStage,
    VoiceoverStage,
)
from obify.research import ResearchProvider
from obify.pipeline.state import PipelineState
from obify.pipeline.stages.support_stage import (
    ContinuityDeliveryProofStage,
    ResearchDispositionStage,
)
from obify.renderers.v2 import V2Renderer
from obify.renderers.ffmpeg import FFmpegV2Renderer


ProductionMode = Literal["ffmpeg"]


@dataclass(frozen=True)
class ProductionModePolicy:
    """Renderer policy for one production mode."""

    mode: ProductionMode
    available_renderers: tuple[str, ...]
    unavailable_renderer_policy: Literal["block", "fallback"]


@dataclass(frozen=True)
class ProductionPipelineOptions:
    """Configuration for the standard v2 production pipeline."""

    production_mode: ProductionMode | None = None
    execute_render: bool = False
    require_rendered_assembly: bool = False
    include_review: bool = True
    renderers: dict[str, V2Renderer] | None = None
    asset_provider: AssetProvider | None = None
    research_provider: ResearchProvider | None = None
    voiceover_provider: VoiceoverProvider | None = None
    motion_providers: dict[str, MotionProvider] | None = None
    agents: AgentRegistry | None = None
    use_default_ffmpeg_renderer: bool = True
    readiness_policy: Any | None = None
    progress: ProgressReporter | None = None
    progress_label: str = "run"


@dataclass(frozen=True)
class _ConditionalSoundStage:
    stage: SoundStage
    name: str = "sound"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        generation = context.settings.get("generation")
        generation = generation if isinstance(generation, dict) else {}
        music = generation.get("music") if isinstance(generation.get("music"), dict) else {}
        sfx = generation.get("sfx") if isinstance(generation.get("sfx"), dict) else {}
        if music.get("enabled") is not True and sfx.get("enabled") is not True:
            return state
        return self.stage.run(context, state)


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
    renderers = _renderers_for_options(options)
    policy = _policy_for_options(options, renderers)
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
        "timing": (TimingStage(), ClipPlanningStage(agents=options.agents)),
        "visual": (
            VisualBibleStage(agents=options.agents),
            SceneVisualPlanningStage(),
            ShotCardPlanningStage(agents=options.agents),
            VisualRequestStage(),
        ),
        "character_continuity": (
            CharacterPlanningStage(agents=options.agents),
            CharacterReferenceStage(provider=asset_provider),
            ProductionAnchorStage(provider=asset_provider),
            ContinuityStage(),
        ),
        "assets": (
            _ConditionalSoundStage(SoundStage(agents=options.agents)),
            AssetDecisionStage(),
            AssetStage(provider=asset_provider, packaging_agents=options.agents),
            ContinuityDeliveryProofStage(),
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


def _renderers_for_options(options: ProductionPipelineOptions) -> dict[str, V2Renderer]:
    renderers = dict(options.renderers or {})
    if options.use_default_ffmpeg_renderer and "ffmpeg" not in renderers:
        renderers["ffmpeg"] = FFmpegV2Renderer()
    return renderers


def production_policy_for_options(
    options: ProductionPipelineOptions,
    renderers: dict[str, V2Renderer],
) -> ProductionModePolicy:
    mode = options.production_mode or "ffmpeg"
    explicit_renderers = tuple(renderers.keys())
    if mode == "ffmpeg":
        return ProductionModePolicy(
            mode=mode,
            available_renderers=_unique(("ffmpeg", *explicit_renderers)),
            unavailable_renderer_policy="fallback",
        )
    return ProductionModePolicy(
        mode="ffmpeg",
        available_renderers=_unique(("ffmpeg", *explicit_renderers)),
        unavailable_renderer_policy="fallback",
    )


def _policy_for_options(
    options: ProductionPipelineOptions,
    renderers: dict[str, V2Renderer],
) -> ProductionModePolicy:
    return production_policy_for_options(options, renderers)


def _unique(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))
