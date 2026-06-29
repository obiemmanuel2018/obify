from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from obify.domain import (
    ApprovalRecord,
    AssemblyPlan,
    AssetDecisionPlan,
    AssetPlan,
    ClipPlan,
    ContinuityPlan,
    CopyPlan,
    EditorialPlan,
    EpisodePlan,
    ProductionBrief,
    ResearchDossier,
    RetentionPlan,
    RenderPlan,
    ReviewReport,
    ScenePlan,
    ScriptPlan,
    TemplatePlan,
    TemplateDirectionPlan,
    TemplateTimingPlan,
    TemplateUsagePlan,
    TimingPlan,
    VoiceoverAlignment,
    VoiceoverChunkPlan,
    VisualQualityPlan,
)
from obify.storage import ArtifactRef, ArtifactRegistry


@dataclass(frozen=True)
class PipelineState:
    """Immutable handoff object passed from stage to stage."""

    episode: EpisodePlan | None = None
    production_brief: ProductionBrief | None = None
    research: ResearchDossier | None = None
    retention: RetentionPlan | None = None
    editorial: EditorialPlan | None = None
    script: ScriptPlan | None = None
    scenes: tuple[ScenePlan, ...] = ()
    timing: TimingPlan | None = None
    voiceover_chunks: VoiceoverChunkPlan | None = None
    voiceover_alignment: VoiceoverAlignment | None = None
    clips: ClipPlan | None = None
    asset_decisions: AssetDecisionPlan | None = None
    assets: AssetPlan | None = None
    continuity: ContinuityPlan | None = None
    copy: CopyPlan | None = None
    visual_quality: VisualQualityPlan | None = None
    template_direction: TemplateDirectionPlan | None = None
    template_usage: TemplateUsagePlan | None = None
    templates: TemplatePlan | None = None
    template_timing: TemplateTimingPlan | None = None
    render: RenderPlan | None = None
    assembly: AssemblyPlan | None = None
    review: ReviewReport | None = None
    approval: ApprovalRecord | None = None
    artifact_registry: ArtifactRegistry = field(default_factory=ArtifactRegistry)
    artifacts: dict[str, Any] = field(default_factory=dict)

    def with_artifact(self, name: str, value: Any) -> "PipelineState":
        updated = dict(self.artifacts)
        updated[name] = value
        return replace(self, artifacts=updated)

    def with_episode(self, episode: EpisodePlan) -> "PipelineState":
        return replace(self, episode=episode)

    def with_production_brief(self, production_brief: ProductionBrief) -> "PipelineState":
        return replace(self, production_brief=production_brief)

    def with_research(self, research: ResearchDossier) -> "PipelineState":
        return replace(self, research=research)

    def with_retention(self, retention: RetentionPlan) -> "PipelineState":
        return replace(self, retention=retention)

    def with_editorial(self, editorial: EditorialPlan) -> "PipelineState":
        return replace(self, editorial=editorial)

    def with_script(self, script: ScriptPlan) -> "PipelineState":
        return replace(self, script=script)

    def with_scenes(self, scenes: tuple[ScenePlan, ...]) -> "PipelineState":
        return replace(self, scenes=scenes)

    def with_timing(self, timing: TimingPlan) -> "PipelineState":
        return replace(self, timing=timing)

    def with_voiceover_chunks(self, voiceover_chunks: VoiceoverChunkPlan) -> "PipelineState":
        return replace(self, voiceover_chunks=voiceover_chunks)

    def with_voiceover_alignment(self, voiceover_alignment: VoiceoverAlignment) -> "PipelineState":
        return replace(self, voiceover_alignment=voiceover_alignment)

    def with_clips(self, clips: ClipPlan) -> "PipelineState":
        return replace(self, clips=clips)

    def with_asset_decisions(self, asset_decisions: AssetDecisionPlan) -> "PipelineState":
        return replace(self, asset_decisions=asset_decisions)

    def with_assets(self, assets: AssetPlan) -> "PipelineState":
        return replace(self, assets=assets)

    def with_continuity(self, continuity: ContinuityPlan) -> "PipelineState":
        return replace(self, continuity=continuity)

    def with_copy(self, copy: CopyPlan) -> "PipelineState":
        return replace(self, copy=copy)

    def with_visual_quality(self, visual_quality: VisualQualityPlan) -> "PipelineState":
        return replace(self, visual_quality=visual_quality)

    def with_template_direction(self, template_direction: TemplateDirectionPlan) -> "PipelineState":
        return replace(self, template_direction=template_direction)

    def with_template_usage(self, template_usage: TemplateUsagePlan) -> "PipelineState":
        return replace(self, template_usage=template_usage)

    def with_templates(self, templates: TemplatePlan) -> "PipelineState":
        return replace(self, templates=templates)

    def with_template_timing(self, template_timing: TemplateTimingPlan) -> "PipelineState":
        return replace(self, template_timing=template_timing)

    def with_render(self, render: RenderPlan) -> "PipelineState":
        return replace(self, render=render)

    def with_assembly(self, assembly: AssemblyPlan) -> "PipelineState":
        return replace(self, assembly=assembly)

    def with_review(self, review: ReviewReport) -> "PipelineState":
        return replace(self, review=review)

    def with_approval(self, approval: ApprovalRecord) -> "PipelineState":
        return replace(self, approval=approval)

    def with_registered_artifact(self, artifact: ArtifactRef) -> "PipelineState":
        return replace(self, artifact_registry=self.artifact_registry.add(artifact))

    def require_episode(self) -> EpisodePlan:
        if self.episode is None:
            raise ValueError("PipelineState does not contain an EpisodePlan.")
        return self.episode

    def require_script(self) -> ScriptPlan:
        if self.script is None:
            raise ValueError("PipelineState does not contain a ScriptPlan.")
        return self.script

    def require_editorial(self) -> EditorialPlan:
        if self.editorial is None:
            raise ValueError("PipelineState does not contain an EditorialPlan.")
        return self.editorial

    def require_timing(self) -> TimingPlan:
        if self.timing is None:
            raise ValueError("PipelineState does not contain a TimingPlan.")
        return self.timing
