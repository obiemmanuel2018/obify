from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    metadata: dict[str, Any] = Field(default_factory=dict)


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
    visual_identity: dict[str, Any] = Field(default_factory=dict)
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


class RetentionSceneBeatOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    beat_id: str
    role: str
    viewer_question: str
    tension: str
    transition_hook: str
    devices: list[str] = Field(default_factory=list)


class RetentionDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    core_question: str
    opening_hook: str
    viewer_implication: str
    reveal_ladder: list[str] = Field(min_length=1)
    scene_beats: list[RetentionSceneBeatOutput] = Field(min_length=1)
    closing_payoff: str
    direct_address_guidance: str | None = None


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
    retention_role: str | None = None
    viewer_question: str | None = None
    tension: str | None = None
    transition_hook: str | None = None
    retention_devices: list[str] = Field(default_factory=list)


class SceneWriterIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    synopsis: str | None = None
    segments: list[SceneWriterSegmentOutput] = Field(min_length=1)


class VoiceDirectorChunkOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    performed_text: str
    delivery_intent: str
    tags_used: list[str] = Field(default_factory=list)
    pacing_note: str | None = None
    pronunciation_notes: list[str] = Field(default_factory=list)


class VoiceDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunks: list[VoiceDirectorChunkOutput] = Field(min_length=1)
    overall_direction: str | None = None


class VisualDirectorClipDirectionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str
    prompt: str
    asset_action: Literal["reuse_existing", "import", "generate"] = "generate"
    source_path: str | None = None
    negative_prompt: str | None = None
    composition_notes: list[str] = Field(default_factory=list)
    continuity_notes: list[str] = Field(default_factory=list)
    generation_priority: Literal["low", "normal", "high"] = "normal"
    provider_model: str | None = None


class VisualDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str | None = None
    asset_action: Literal["reuse_existing", "import", "generate"] = "generate"
    source_path: str | None = None
    negative_prompt: str | None = None
    composition_notes: list[str] = Field(default_factory=list)
    continuity_notes: list[str] = Field(default_factory=list)
    generation_priority: Literal["low", "normal", "high"] = "normal"
    provider_model: str | None = None
    scene_visual_identity: dict[str, Any] = Field(default_factory=dict)
    scene_continuity_notes: list[str] = Field(default_factory=list)
    clip_directions: list[VisualDirectorClipDirectionOutput] = Field(default_factory=list)


class MotionDirectorClipDirectionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str
    provider: Literal["depthflow", "fal"]
    motion_intent: str
    prompt: str | None = None
    negative_prompt: str | None = None
    camera_behavior: str | None = None
    action_constraints: list[str] = Field(default_factory=list)
    continuity_notes: list[str] = Field(default_factory=list)
    provider_params: dict[str, Any] = Field(default_factory=dict)


class MotionDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["depthflow", "fal"]
    clip_directions: list[MotionDirectorClipDirectionOutput] = Field(min_length=1)
    overall_direction: str | None = None


class QualityReviewerFindingOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: Literal["info", "warning", "error"]
    category: Literal["editorial", "timing", "visual", "audio", "render", "publishability"]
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
    publishability_score: float | None = Field(default=None, ge=0, le=1)
    strengths: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    findings: list[QualityReviewerFindingOutput] = Field(default_factory=list)


class GenericIntentOutput(BaseModel):
    model_config = ConfigDict(extra="allow")


class ProducerAgentOutput(AgentOutputBase):
    intent: ProducerIntentOutput


class PlanDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    production_brief: ProducerIntentOutput
    retention: RetentionDirectorIntentOutput
    editorial: StoryEditorIntentOutput


class PlanDirectorAgentOutput(AgentOutputBase):
    intent: PlanDirectorIntentOutput

    @model_validator(mode="before")
    @classmethod
    def _wrap_top_level_bundle(cls, value: Any) -> Any:
        if not isinstance(value, dict) or "intent" in value:
            return value
        bundle_keys = ("production_brief", "retention", "editorial")
        if not all(key in value for key in bundle_keys):
            return value
        return {
            "intent": {key: value[key] for key in bundle_keys},
            "notes": value.get("notes", []),
            "messages": value.get("messages", []),
            "confidence": value.get("confidence"),
            "metadata": value.get("metadata", {}),
        }


class StoryEditorAgentOutput(AgentOutputBase):
    intent: StoryEditorIntentOutput


class RetentionDirectorAgentOutput(AgentOutputBase):
    intent: RetentionDirectorIntentOutput


class SceneWriterAgentOutput(AgentOutputBase):
    intent: SceneWriterIntentOutput


class VoiceDirectorAgentOutput(AgentOutputBase):
    intent: VoiceDirectorIntentOutput


class VisualDirectorAgentOutput(AgentOutputBase):
    intent: VisualDirectorIntentOutput


class MotionDirectorAgentOutput(AgentOutputBase):
    intent: MotionDirectorIntentOutput


class QualityReviewerAgentOutput(AgentOutputBase):
    intent: QualityReviewerIntentOutput


class GenericAgentOutput(AgentOutputBase):
    intent: dict[str, Any] = Field(default_factory=dict)


def output_model_for_role(role: AgentRole) -> type[BaseModel] | None:
    """Return the native provider structured-output model for an Obify agent role."""

    if role == "plan_director":
        return PlanDirectorAgentOutput
    if role == "producer":
        return ProducerAgentOutput
    if role == "story_editor":
        return StoryEditorAgentOutput
    if role == "retention_director":
        return RetentionDirectorAgentOutput
    if role == "scene_writer":
        return SceneWriterAgentOutput
    if role == "voice_director":
        return VoiceDirectorAgentOutput
    if role == "visual_director":
        return VisualDirectorAgentOutput
    if role == "motion_director":
        return MotionDirectorAgentOutput
    if role == "quality_reviewer":
        return QualityReviewerAgentOutput
    return None


def output_schema_for_role(role: AgentRole) -> dict[str, Any] | None:
    """Return JSON Schema for SDKs that accept schemas instead of Python models."""

    output_model = output_model_for_role(role)
    return output_model.model_json_schema() if output_model is not None else None
