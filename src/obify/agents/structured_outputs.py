from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from obify.agents.base import AgentRole
from obify.motion.providers.depthflow.presets import DepthFlowPresetName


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
    viewer_promise: str | None = None
    click_trigger: str | None = None
    title_angle: str | None = None
    thumbnail_angle: str | None = None
    visual_click_object: str | None = None
    retention_promise: str | None = None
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


class CreativeDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visual_strategy: str
    reason: str
    preferred_tags: list[str] = Field(default_factory=list)
    renderer_preference: str | None = None
    pacing_style: str | None = None
    motion_language: str | None = None
    image_direction: str | None = None
    production_language: str | None = None
    warnings: list[str] = Field(default_factory=list)


class MotionDirectorClipDirectionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str
    provider: Literal["depthflow", "fal"]
    reason: str
    preset: DepthFlowPresetName | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    prompt: str | None = None
    negative_prompt: str | None = None

    @model_validator(mode="after")
    def _validate_provider_shape(self) -> "MotionDirectorClipDirectionOutput":
        if self.provider == "depthflow":
            if not self.preset:
                raise ValueError("DepthFlow motion direction must include preset")
            from obify.motion.providers.depthflow.presets import resolve_depthflow_preset

            self.preset = resolve_depthflow_preset(self.preset).name
        return self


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


class PublisherThumbnailConceptOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    concept_id: str | None = None
    overlay_text: str
    visual_direction: str
    source_hint: str | None = None
    rationale: str | None = None


class PublisherIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    description: str
    thumbnail_concepts: list[PublisherThumbnailConceptOutput] = Field(min_length=1)
    alternate_titles: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    pinned_comment: str | None = None
    viewer_promise: str | None = None
    psychology_angle: (
        Literal[
            "identity_tension",
            "contradiction",
            "hidden_mechanism",
            "relief_promise",
            "mistake_correction",
            "unfinished_question",
        ]
        | None
    ) = None
    click_trigger: str | None = None
    title_thumbnail_pairing: str | None = None
    ctr_risk: Literal["low", "medium", "high"] | None = None
    ctr_risk_reason: str | None = None
    packaging_rationale: str | None = None
    warnings: list[str] = Field(default_factory=list)


class OpportunityThumbnailPreviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overlay_text: str
    visual_direction: str
    title_pairing: str


class OpportunityPreviewIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    opportunity_id: str
    channel_fit: str
    target_viewer: str
    viewer_tension: str
    viewer_promise: str
    click_trigger: str
    title_directions: list[str] = Field(min_length=3, max_length=3)
    thumbnail_concepts: list[OpportunityThumbnailPreviewOutput] = Field(min_length=2, max_length=2)
    opening_hook: str
    retention_path: list[str] = Field(min_length=3, max_length=5)
    differentiation: str
    evidence_requirements: list[str] = Field(min_length=2)
    creative_risks: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    selection_case: str
    selection_risk: str


class NicheAngleIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    angle_id: str
    name: str
    niche: str
    target_audience: str
    channel_promise: str
    differentiation: str
    seed_queries: list[str] = Field(min_length=1, max_length=3)
    content_pillars: list[str] = Field(min_length=3, max_length=6)
    first_video_ideas: list[str] = Field(min_length=5, max_length=12)
    suggested_channel_names: list[str] = Field(min_length=1, max_length=5)
    production_format: str
    production_fit: str
    risks: list[str] = Field(default_factory=list)
    evidence_record_ids: list[str] = Field(default_factory=list)
    evidence_summary: str = ""
    unknowns: list[str] = Field(default_factory=list)


class NicheStrategistIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: Literal["candidate_generation", "evidence_review"]
    angles: list[NicheAngleIntentOutput] = Field(min_length=3, max_length=8)
    recommended_angle_id: str | None = None
    alternative_angle_ids: list[str] = Field(default_factory=list)
    recommendation_rationale: str = ""
    unknowns: list[str] = Field(default_factory=list)

class OpportunityStrategistIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    previews: list[OpportunityPreviewIntentOutput] = Field(min_length=1, max_length=5)


class MarketTopicClusterOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    summary: str
    source_record_ids: list[str] = Field(min_length=1)
    counter_evidence_record_ids: list[str] = Field(default_factory=list)
    audience_phrases: list[str] = Field(default_factory=list)


class MarketResearcherIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clusters: list[MarketTopicClusterOutput] = Field(min_length=1)
    unclustered_record_ids: list[str] = Field(default_factory=list)


class SoundDirectorMusicBedOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    id: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None
    mood: str | None = None
    duck_under_voiceover: bool = True
    target_lufs: float = -24.0
    required: bool = True


class SoundDirectorAmbienceBedOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    scene_id: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None
    mood: str | None = None
    duck_under_voiceover: bool = True
    target_lufs: float = -30.0
    required: bool = False


class SoundDirectorSfxMomentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    scene_id: str | None = None
    time_hint: str | None = None
    anchor_text: str | None = None
    start_sec: float | None = None
    duration_sec: float | None = None
    mood: str | None = None
    intent: str | None = None
    mix_priority: str | None = "accent"
    duck_under_voiceover: bool = False
    target_lufs: float = -19.0
    required: bool = False


class SoundDirectorMixNotesOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice_priority: str | None = None
    music_lufs: float | None = None
    ambience_lufs: float | None = None
    sfx_lufs: float | None = None
    avoid: list[str] = Field(default_factory=list)


class SoundDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    music_beds: list[SoundDirectorMusicBedOutput] = Field(default_factory=list)
    ambience_beds: list[SoundDirectorAmbienceBedOutput] = Field(default_factory=list)
    sfx_moments: list[SoundDirectorSfxMomentOutput] = Field(default_factory=list)
    mix_notes: SoundDirectorMixNotesOutput = Field(default_factory=SoundDirectorMixNotesOutput)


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


class CreativeDirectorAgentOutput(AgentOutputBase):
    intent: CreativeDirectorIntentOutput


class VisualDirectorAgentOutput(AgentOutputBase):
    intent: VisualDirectorIntentOutput


class MotionDirectorAgentOutput(AgentOutputBase):
    intent: MotionDirectorIntentOutput

    @model_validator(mode="before")
    @classmethod
    def _wrap_unscoped_intent(cls, value: Any) -> Any:
        if not isinstance(value, dict) or "intent" in value:
            return value
        if "provider" not in value or "clip_directions" not in value:
            return value
        return {
            "intent": {
                "provider": value["provider"],
                "clip_directions": value["clip_directions"],
                **(
                    {"overall_direction": value["overall_direction"]}
                    if "overall_direction" in value
                    else {}
                ),
            },
            "notes": value.get("notes", []),
            "messages": value.get("messages", []),
            "confidence": value.get("confidence"),
            "metadata": value.get("metadata", {}),
        }


class SoundDirectorAgentOutput(AgentOutputBase):
    intent: SoundDirectorIntentOutput


class QualityReviewerAgentOutput(AgentOutputBase):
    intent: QualityReviewerIntentOutput


class PublisherAgentOutput(AgentOutputBase):
    intent: PublisherIntentOutput


class NicheStrategistAgentOutput(AgentOutputBase):
    intent: NicheStrategistIntentOutput

class MarketResearcherAgentOutput(AgentOutputBase):
    intent: MarketResearcherIntentOutput


class OpportunityStrategistAgentOutput(AgentOutputBase):
    intent: OpportunityStrategistIntentOutput


class GenericAgentOutput(AgentOutputBase):
    intent: dict[str, Any] = Field(default_factory=dict)


def output_model_for_role(role: AgentRole) -> type[BaseModel] | None:
    """Return the native provider structured-output model for an Obify agent role."""

    if role == "niche_strategist":
        return NicheStrategistAgentOutput
    if role == "market_researcher":
        return MarketResearcherAgentOutput
    if role == "opportunity_strategist":
        return OpportunityStrategistAgentOutput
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
    if role == "creative_director":
        return CreativeDirectorAgentOutput
    if role == "visual_director":
        return VisualDirectorAgentOutput
    if role == "motion_director":
        return MotionDirectorAgentOutput
    if role == "sound_director":
        return SoundDirectorAgentOutput
    if role == "quality_reviewer":
        return QualityReviewerAgentOutput
    if role == "publisher":
        return PublisherAgentOutput
    return None


def output_schema_for_role(role: AgentRole) -> dict[str, Any] | None:
    """Return JSON Schema for SDKs that accept schemas instead of Python models."""

    output_model = output_model_for_role(role)
    return output_model.model_json_schema() if output_model is not None else None
