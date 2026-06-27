from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from obify.agents.base import AgentRole


class AgentMessageOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["info", "warning", "error"] = "info"
    message: str
    code: str | None = None


class AgentOutputBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notes: list[str] = Field(default_factory=list)
    messages: list[AgentMessageOutput] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0, le=1)


class ProducerIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    premise: str
    hook: str
    research_need: Literal["none", "quick", "standard", "deep"]
    story_arc: list[str] = Field(min_length=2)
    source_constraints: list[str] = Field(min_length=1)
    audience: str | None = None
    format: str | None = None
    tone: str | None = None
    target_duration_sec: float | None = None
    visual_style: str | None = None
    template_strategy: str | None = None
    risks: list[str] = Field(default_factory=list)


class StoryBeatOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str
    purpose: str
    visual_anchor: str
    character_ids: list[str] = Field(default_factory=list)
    source_notes: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    viewer_question: str | None = None
    tension: str | None = None
    turn: str | None = None
    lower_third: str | None = None
    title_card: str | None = None
    music_note: str | None = None
    sfx_note: str | None = None
    timing_risk: str | None = None


class StoryEditorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    premise: str
    beats: list[StoryBeatOutput] = Field(min_length=1)


class SceneWriterSegmentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    visual_anchor: str
    segment_id: str | None = None
    scene_id: str | None = None
    estimated_duration_sec: float | None = None
    speaker: str | None = None
    character_ids: list[str] = Field(default_factory=list)
    source_notes: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    lower_third: str | None = None
    title_card: str | None = None
    music_note: str | None = None
    sfx_note: str | None = None
    timing_risk: str | None = None
    template_tags: list[str] = Field(default_factory=list)


class SceneWriterIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    synopsis: str | None = None
    segments: list[SceneWriterSegmentOutput] = Field(min_length=1)


class VisualDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    asset_action: Literal["reuse_existing", "import", "generate"] = "generate"
    source_path: str | None = None
    negative_prompt: str | None = None
    composition_notes: list[str] = Field(default_factory=list)
    continuity_notes: list[str] = Field(default_factory=list)
    template_fit_notes: list[str] = Field(default_factory=list)
    generation_priority: Literal["low", "normal", "high"] = "normal"
    provider_model: str | None = None


class CopyDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    role: Literal["title", "lower_third", "caption", "quote", "chapter", "timeline", "date", "cta", "generic"] = "generic"
    rationale: str | None = None


class QualityReviewerFindingOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: Literal["info", "warning", "error"]
    category: Literal["editorial", "timing", "visual", "audio", "template", "render", "publishability"]
    message: str
    fix_hint: str | None = None
    scene_id: str | None = None
    artifact_id: str | None = None


class QualityReviewerIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["approved", "revise", "blocked"]
    reason: str
    story_score: float | None = Field(default=None, ge=0, le=1)
    visual_score: float | None = Field(default=None, ge=0, le=1)
    audio_score: float | None = Field(default=None, ge=0, le=1)
    template_score: float | None = Field(default=None, ge=0, le=1)
    publishability_score: float | None = Field(default=None, ge=0, le=1)
    strengths: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    findings: list[QualityReviewerFindingOutput] = Field(default_factory=list)


class GenericIntentOutput(BaseModel):
    model_config = ConfigDict(extra="allow")


class ProducerAgentOutput(AgentOutputBase):
    intent: ProducerIntentOutput


class StoryEditorAgentOutput(AgentOutputBase):
    intent: StoryEditorIntentOutput


class SceneWriterAgentOutput(AgentOutputBase):
    intent: SceneWriterIntentOutput


class VisualDirectorAgentOutput(AgentOutputBase):
    intent: VisualDirectorIntentOutput


class CopyDirectorAgentOutput(AgentOutputBase):
    intent: CopyDirectorIntentOutput


class QualityReviewerAgentOutput(AgentOutputBase):
    intent: QualityReviewerIntentOutput


class GenericAgentOutput(AgentOutputBase):
    intent: dict[str, Any] = Field(default_factory=dict)


def output_model_for_role(role: AgentRole) -> type[BaseModel] | None:
    """Return the native provider structured-output model for an Obify agent role."""

    if role == "producer":
        return ProducerAgentOutput
    if role == "story_editor":
        return StoryEditorAgentOutput
    if role == "scene_writer":
        return SceneWriterAgentOutput
    if role == "visual_director":
        return VisualDirectorAgentOutput
    if role == "copy_director":
        return CopyDirectorAgentOutput
    if role == "quality_reviewer":
        return QualityReviewerAgentOutput
    return None


def output_schema_for_role(role: AgentRole) -> dict[str, Any] | None:
    """Return JSON Schema for SDKs that accept schemas instead of Python models."""

    output_model = output_model_for_role(role)
    return output_model.model_json_schema() if output_model is not None else None
