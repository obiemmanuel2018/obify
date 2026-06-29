from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from obify.agents import AgentRegistry
from obify.pipeline.context import PipelineContext
from obify.pipeline.orchestrator import PipelineOrchestrator
from obify.pipeline.stages import (
    AssemblyStage,
    AudioMixStage,
    AssetDecisionStage,
    AssetProvider,
    AssetStage,
    BriefResearchStage,
    CharacterReferenceStage,
    ClipPlanningStage,
    PlaceholderAssetProvider,
    ContinuityStage,
    CopyStage,
    EditorialStage,
    EvidenceBinderStage,
    PlanQualityStage,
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
    TemplateStage,
    TemplateDirectionStage,
    TemplateReadinessStage,
    TemplateTimingStage,
    TimingStage,
    VisualStage,
    VisualQualityStage,
    VisualRepairStage,
    VoiceoverProvider,
    VoiceoverDirectionStage,
    VoiceoverStage,
)
from obify.research import ResearchProvider
from obify.quality.visual_review import AgentVisualQualityReviewer, MetadataVisualQualityReviewer, VisualQualityReviewer
from obify.pipeline.state import PipelineState
from obify.renderers.v2 import V2Renderer
from obify.renderers.after_effects import AfterEffectsV2Renderer
from obify.renderers.ffmpeg import FFmpegV2Renderer


ProductionMode = Literal["ffmpeg", "after_effects", "hybrid"]


@dataclass(frozen=True)
class ProductionModePolicy:
    """Renderer and template-routing policy for one production mode."""

    mode: ProductionMode
    renderer_preference: tuple[str, ...]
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
    agents: AgentRegistry | None = None
    use_default_ffmpeg_renderer: bool = True
    use_after_effects_renderer_shell: bool = False
    execute_after_effects_renderer: bool = False
    require_template_ready: bool = False
    require_visual_quality_review: bool = False
    enforce_quality_reviewer: bool = False
    readiness_policy: Any | None = None
    visual_quality_enabled: bool = True
    visual_repair_max_attempts: int = 1
    visual_quality_reviewer: VisualQualityReviewer | None = None


def build_production_orchestrator(
    options: ProductionPipelineOptions | None = None,
) -> PipelineOrchestrator:
    """Build the standard v2 production orchestrator."""

    return PipelineOrchestrator(build_production_stages(options))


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
    renderers = _renderers_for_options(options)
    policy = _policy_for_options(options, renderers)
    readiness = options.readiness_policy
    stages = [
        ResearchStage(provider=options.research_provider),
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
        VoiceoverDirectionStage(agents=options.agents),
        VoiceoverStage(provider=options.voiceover_provider) if options.voiceover_provider is not None else VoiceoverStage(),
        TimingStage(),
        ClipPlanningStage(agents=options.agents),
        TemplateDirectionStage(renderer_preference=policy.renderer_preference),
        CopyStage(agents=options.agents),
        VisualStage(agents=options.agents),
        CharacterReferenceStage(provider=asset_provider),
        ContinuityStage(),
        SoundStage(agents=options.agents),
        AssetDecisionStage(),
        AssetStage(provider=asset_provider),
        VisualQualityStage(reviewer=visual_quality_reviewer, enabled=options.visual_quality_enabled),
        VisualRepairStage(
            provider=asset_provider,
            reviewer=visual_quality_reviewer,
            enabled=options.visual_quality_enabled,
            max_attempts=options.visual_repair_max_attempts,
            enforce=options.require_visual_quality_review
            or (readiness.require_visual_quality_review if readiness is not None else False),
        ),
        TemplateStage(renderer_preference=policy.renderer_preference, agents=options.agents),
        TemplateReadinessStage(
            enforce=options.require_template_ready or (readiness.require_template_ready if readiness is not None else False)
        ),
        TemplateTimingStage(),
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
    if options.use_after_effects_renderer_shell and "after_effects" not in renderers:
        renderers["after_effects"] = AfterEffectsV2Renderer(
            executable=options.execute_after_effects_renderer,
            require_template_trust=options.execute_after_effects_renderer,
        )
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
            renderer_preference=("static", "ffmpeg", "after_effects", "remotion"),
            available_renderers=_unique(("ffmpeg", *explicit_renderers)),
            unavailable_renderer_policy="fallback",
        )
    if mode == "after_effects":
        return ProductionModePolicy(
            mode=mode,
            renderer_preference=("after_effects", "static", "ffmpeg", "remotion"),
            available_renderers=_unique(explicit_renderers),
            unavailable_renderer_policy="block",
        )
    return ProductionModePolicy(
        mode="hybrid",
        renderer_preference=("after_effects", "static", "ffmpeg", "remotion"),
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
