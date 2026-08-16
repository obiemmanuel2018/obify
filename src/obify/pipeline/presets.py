from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from obify.agents import AgentRegistry
from obify.pipeline.context import PipelineContext
from obify.pipeline.orchestrator import PipelineOrchestrator
from obify.pipeline.progress import ProgressReporter
from obify.pipeline.stages import (
    AssemblyStage,
    AudioMixStage,
    AssetDecisionStage,
    AssetProvider,
    AssetStage,
    BriefResearchStage,
    CharacterPlanningStage,
    CharacterReferenceStage,
    CharacterReferenceQualityStage,
    ChannelStrategyStage,
    ClipPlanningStage,
    PlaceholderAssetProvider,
    ContinuityStage,
    ContinuityQualityStage,
    SequencePlanningStage,
    SequenceQualityStage,
    SequenceMotionQualityStage,
    DepthMapStage,
    EditorialStage,
    EvidenceBinderStage,
    MotionProvider,
    MotionQualityStage,
    MotionRenderStage,
    MotionStage,
    PlanQualityStage,
    PreProductionApprovalStage,
    PreProductionCheckpointStage,
    PlanningBundleStage,
    ProductionBriefStage,
    ResearchStage,
    RetentionStage,
    RenderStage,
    ReviewStage,
    SceneStage,
    ScriptStage,
    ScriptQualityStage,
    SourceGroundingRepairStage,
    SoundStage,
    SubtitleStage,
    TimingStage,
    UploadPackageStage,
    VisualStage,
    VisualQualityStage,
    VisualRepairStage,
    VoiceoverProvider,
    VoiceoverDirectionStage,
    VoiceoverStage,
)
from obify.research import ResearchProvider
from obify.quality.visual_review import AgentVisualQualityReviewer, MetadataVisualQualityReviewer, VisualQualityReviewer
from obify.quality.continuity_review import (
    AgentContinuityReviewer,
    ContinuityReviewer,
    UnavailableContinuityReviewer,
)
from obify.quality.sequence_review import (
    AgentSequenceReviewer,
    UnavailableSequenceReviewer,
)
from obify.pipeline.state import PipelineState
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
    require_visual_quality_review: bool = False
    enforce_quality_reviewer: bool = False
    readiness_policy: Any | None = None
    visual_quality_enabled: bool = True
    visual_repair_max_attempts: int = 1
    visual_quality_reviewer: VisualQualityReviewer | None = None
    continuity_reviewer: ContinuityReviewer | None = None
    continuity_quality_enabled: bool = True
    enforce_continuity_quality: bool = True
    character_reference_repair_max_attempts: int = 1
    continuity_repair_max_attempts: int = 1
    progress: ProgressReporter | None = None
    progress_label: str = "run"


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
    visual_quality_reviewer = options.visual_quality_reviewer or (
        AgentVisualQualityReviewer(options.agents)
        if options.agents is not None and options.agents.get("quality_reviewer") is not None
        else MetadataVisualQualityReviewer()
    )
    continuity_reviewer = options.continuity_reviewer or (
        AgentContinuityReviewer(options.agents)
        if options.agents is not None
        and options.agents.get("continuity_reviewer") is not None
        else UnavailableContinuityReviewer()
    )
    sequence_reviewer = (
        AgentSequenceReviewer(options.agents)
        if options.agents is not None
        and options.agents.get("sequence_reviewer") is not None
        else UnavailableSequenceReviewer()
    )
    renderers = _renderers_for_options(options)
    policy = _policy_for_options(options, renderers)
    readiness = options.readiness_policy
    stages = [
        ResearchStage(provider=options.research_provider),
        ChannelStrategyStage(),
        PlanningBundleStage(agents=options.agents),
        ProductionBriefStage(agents=options.agents),
        BriefResearchStage(provider=options.research_provider),
        RetentionStage(agents=options.agents),
        EditorialStage(agents=options.agents),
        ScriptStage(agents=options.agents),
        ScriptQualityStage(agents=options.agents),
        SceneStage(),
        SourceGroundingRepairStage(),
        EvidenceBinderStage(),
        PlanQualityStage(),
        UploadPackageStage(agents=options.agents),
        PreProductionCheckpointStage(),
        PreProductionApprovalStage(),
        VoiceoverDirectionStage(agents=options.agents),
        VoiceoverStage(provider=options.voiceover_provider) if options.voiceover_provider is not None else VoiceoverStage(),
        TimingStage(),
        ClipPlanningStage(agents=options.agents),
        VisualStage(agents=options.agents),
        CharacterPlanningStage(agents=options.agents),
        SequencePlanningStage(agents=options.agents),
        CharacterReferenceStage(provider=asset_provider),
        CharacterReferenceQualityStage(
            provider=asset_provider,
            reviewer=continuity_reviewer,
            enabled=options.continuity_quality_enabled,
            enforce=options.enforce_continuity_quality,
            max_repair_attempts=options.character_reference_repair_max_attempts,
        ),
        ContinuityStage(),
        SoundStage(agents=options.agents),
        AssetDecisionStage(),
        AssetStage(provider=asset_provider, packaging_agents=options.agents),
        ContinuityQualityStage(
            provider=asset_provider,
            reviewer=continuity_reviewer,
            enabled=options.continuity_quality_enabled,
            enforce=options.enforce_continuity_quality,
            max_repair_attempts=options.continuity_repair_max_attempts,
        ),
        SequenceQualityStage(
            provider=asset_provider,
            reviewer=sequence_reviewer,
        ),
        VisualQualityStage(reviewer=visual_quality_reviewer, enabled=options.visual_quality_enabled),
        VisualRepairStage(
            provider=asset_provider,
            reviewer=visual_quality_reviewer,
            enabled=options.visual_quality_enabled,
            max_attempts=options.visual_repair_max_attempts,
            enforce=options.require_visual_quality_review
            or (readiness.require_visual_quality_review if readiness is not None else False),
        ),
        MotionStage(agents=options.agents),
        DepthMapStage(
            execute=options.execute_render,
        ),
        MotionRenderStage(
            providers=options.motion_providers,
            execute=options.execute_render,
        ),
        SequenceMotionQualityStage(reviewer=sequence_reviewer),
        MotionQualityStage(
            enabled=options.execute_render,
            enforce=options.execute_render,
        ),
        RenderStage(
            renderers=renderers,
            available_renderers=policy.available_renderers,
            unavailable_renderer_policy=policy.unavailable_renderer_policy,
            execute=options.execute_render,
        ),
        AssemblyStage(
            require_rendered=options.require_rendered_assembly
            or (readiness.require_rendered_assembly if readiness is not None else False)
        ),
        AudioMixStage(),
        SubtitleStage(),
    ]
    if options.include_review:
        stages.append(
            ReviewStage(
                agents=options.agents,
                enforce_quality_reviewer=options.enforce_quality_reviewer
                or (readiness.enforce_quality_reviewer if readiness is not None else False),
            )
        )
    return tuple(stages)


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
