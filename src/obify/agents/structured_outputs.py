from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from obify.agents.base import AgentInput, AgentRole
from obify.motion.providers.depthflow.presets import (
    DepthFlowDirection,
    DepthFlowIntensity,
    DepthFlowPresetName,
    DepthFlowRiskFlag,
)


class AgentMessageOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["info", "warning", "error"] = "info"
    message: str
    code: str | None = None


class BriefApplicationOutput(BaseModel):
    """Provider trace showing which creative directives affected the result."""

    model_config = ConfigDict(extra="forbid")

    brief_fingerprint: str
    applied_directive_ids: list[str]
    decision_summary: str


class AgentOutputBase(BaseModel):
    """Provider-facing envelope containing business intent and an audit trace."""

    model_config = ConfigDict(extra="forbid")

    brief_application: BriefApplicationOutput | None = None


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
    lower_third: str | None = None
    title_card: str | None = None


class StoryEditorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    premise: str
    beats: list[StoryBeatOutput] = Field(min_length=1)


class RetentionSceneBeatOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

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
    character_ids: list[str] = Field(default_factory=list)
    source_notes: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    lower_third: str | None = None
    title_card: str | None = None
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


class VoiceDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunks: list[VoiceDirectorChunkOutput] = Field(min_length=1)


class VisualDirectorCastMemberOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str
    entity_type: Literal[
        "named_identity", "recurring_role", "anonymous_ensemble", "generic_extra"
    ] = "named_identity"
    prominence: Literal["primary", "secondary", "background"] = "primary"
    face_visibility: Literal["clear", "partial", "hidden", "none", "unknown"] = "unknown"
    continuity_mode: Literal["required", "preferred", "off"] = "preferred"
    look_id: str | None = None
    moment_id: str | None = None
    state_tags: list[str] = Field(default_factory=list)
    held_props: list[str] = Field(default_factory=list)


class VisualDirectorClipDirectionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str
    prompt: str
    visible_character_ids: list[str]
    cast: list[VisualDirectorCastMemberOutput] = Field(default_factory=list)
    asset_action: Literal["reuse_existing", "import", "generate"] = "generate"
    source_path: str | None = None


class VisualDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str | None = None
    visible_character_ids: list[str] = Field(default_factory=list)
    cast: list[VisualDirectorCastMemberOutput] = Field(default_factory=list)
    asset_action: Literal["reuse_existing", "import", "generate"] = "generate"
    source_path: str | None = None
    clip_directions: list[VisualDirectorClipDirectionOutput] = Field(default_factory=list)


class VisualDirectorSceneIntentOutput(BaseModel):
    """Minimal intent envelope used when directing a complete scene batch."""

    model_config = ConfigDict(extra="forbid")

    clip_directions: list[VisualDirectorClipDirectionOutput] = Field(min_length=1)


class MotionDirectorClipDirectionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str
    reason: str
    preset: DepthFlowPresetName | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    prompt: str | None = None
    negative_prompt: str | None = None


class MotionDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_directions: list[MotionDirectorClipDirectionOutput] = Field(min_length=1)


class DepthFlowStillMotionDirectorClipOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str
    treatment: Literal["still"]
    reason: str
    risk_flags: list[DepthFlowRiskFlag] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


class DepthFlowRenderedMotionDirectorClipOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str
    treatment: Literal["depthflow"]
    reason: str
    preset: DepthFlowPresetName
    intensity: DepthFlowIntensity
    direction: DepthFlowDirection
    risk_flags: list[DepthFlowRiskFlag] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


DepthFlowMotionDirectorClipOutput = Annotated[
    DepthFlowStillMotionDirectorClipOutput | DepthFlowRenderedMotionDirectorClipOutput,
    Field(discriminator="treatment"),
]


class DepthFlowMotionDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_directions: list[DepthFlowMotionDirectorClipOutput] = Field(min_length=1)


class FalMotionDirectorClipOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str
    reason: str
    prompt: str
    negative_prompt: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)


class FalMotionDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_directions: list[FalMotionDirectorClipOutput] = Field(min_length=1)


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


class CharacterDirectorIdentityOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    age_band: str | None = None
    presentation: str | None = None
    heritage: str | None = None
    complexion: str | None = None
    face_shape: str | None = None
    eyes: str | None = None
    brows: str | None = None
    nose: str | None = None
    hair: str | None = None
    build: str | None = None
    distinctive_markers: list[str] = Field(default_factory=list)


class CharacterDirectorProfileOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    character_id: str
    entity_type: Literal["named_identity", "recurring_role", "anonymous_ensemble", "generic_extra"]
    description: str
    identity_spec: CharacterDirectorIdentityOutput | None = None
    wardrobe: str | None = None
    setting: str | None = None


class CharacterDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profiles: list[CharacterDirectorProfileOutput]


class PublisherThumbnailArtDirectionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visual_strategy: Literal[
        "reaction_evidence",
        "contradiction",
        "mechanism",
        "object",
        "transformation",
        "unanswered_evidence",
    ]
    primary_subject: str
    emotional_read: str
    supporting_proof: str | None = None
    composition: str = ""
    text_safe_zone: Literal["left", "right", "top", "bottom", "none"] = "left"
    graphic_device: Literal[
        "auto", "none", "arrow", "circle", "underline", "highlight", "divider"
    ] = "auto"
    evidence_anchor: str = ""


class PublisherThumbnailConceptOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overlay_text: str
    visual_direction: str
    source_hint: str | None = None
    rationale: str | None = None
    art_direction: PublisherThumbnailArtDirectionOutput | None = None


class PublisherPackagingCandidateOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    title: str
    overlay_text: str = ""
    visual_direction: str
    source_hint: str | None = None
    title_message: str
    thumbnail_message: str
    click_question: str = ""
    personal_stakes: str = ""
    art_direction: PublisherThumbnailArtDirectionOutput | None = None
    viewer_promise: str
    click_trigger: str
    claim_support: str
    title_thumbnail_relationship: str
    angle: Literal[
        "human_pressure",
        "contradiction",
        "hidden_mechanism",
        "dangerous_object",
        "transformation",
        "unanswered_evidence",
    ]


class PublisherIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    description: str
    thumbnail_concepts: list[PublisherThumbnailConceptOutput] = Field(min_length=1)
    packaging_candidates: list[PublisherPackagingCandidateOutput] = Field(
        default_factory=list, max_length=12
    )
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


class PackagingCandidateScoreOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    eligible: bool
    clarity_curiosity: float = Field(ge=0, le=1)
    title_thumbnail_complement: float = Field(ge=0, le=1)
    specificity_stakes: float = Field(ge=0, le=1)
    novelty: float = Field(ge=0, le=1)
    channel_fit: float = Field(ge=0, le=1)
    visual_strength: float = Field(default=0.5, ge=0, le=1)
    mobile_readability: float = Field(default=0.5, ge=0, le=1)
    findings: list[str] = Field(default_factory=list)


class PackagingReviewerIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rankings: list[PackagingCandidateScoreOutput] = Field(min_length=1)
    finalist_ids: list[str] = Field(min_length=1, max_length=3)
    selected_candidate_id: str | None = None
    selection_reason: str
    overall_risk: Literal["low", "medium", "high"]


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
    confidence: float = Field(
        ge=0,
        le=1,
        description=(
            "Confidence that this specific recommendation fits the channel and is supported "
            "by the supplied evidence; never predicted performance."
        ),
    )
    confidence_basis: str = Field(min_length=1)


class NicheCandidateAngleOutput(BaseModel):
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
    production_fit: str
    risks: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)


class NicheCandidateIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: Literal["candidate_generation"]
    angles: list[NicheCandidateAngleOutput] = Field(min_length=3, max_length=8)


class NicheEvidenceAngleOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    angle_id: str
    evidence_record_ids: list[str] = Field(default_factory=list)
    evidence_summary: str = ""
    risks: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)


class NicheEvidenceReviewIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: Literal["evidence_review"]
    angles: list[NicheEvidenceAngleOutput] = Field(min_length=3, max_length=8)
    recommended_angle_id: str | None = None
    alternative_angle_ids: list[str] = Field(default_factory=list)
    recommendation_rationale: str = ""
    unknowns: list[str] = Field(default_factory=list)


NicheAngleIntentOutput = NicheCandidateAngleOutput
NicheStrategistIntentOutput = NicheCandidateIntentOutput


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


class SoundDirectorMusicBedOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    scene_id: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None
    mood: str | None = None


class SoundDirectorAmbienceBedOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    scene_id: str | None = None
    mood: str | None = None


class SoundDirectorSfxMomentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    scene_id: str | None = None
    time_hint: str | None = None
    anchor_text: str | None = None
    duration_sec: float | None = None
    mood: str | None = None


class SoundDirectorIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    music_beds: list[SoundDirectorMusicBedOutput] = Field(default_factory=list)
    ambience_beds: list[SoundDirectorAmbienceBedOutput] = Field(default_factory=list)
    sfx_moments: list[SoundDirectorSfxMomentOutput] = Field(default_factory=list)


class GenericIntentOutput(BaseModel):
    model_config = ConfigDict(extra="allow")


class ProducerAgentOutput(AgentOutputBase):
    intent: ProducerIntentOutput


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


class VisualDirectorSceneAgentOutput(AgentOutputBase):
    intent: VisualDirectorSceneIntentOutput


class MotionDirectorAgentOutput(AgentOutputBase):
    intent: MotionDirectorIntentOutput


class DepthFlowMotionDirectorAgentOutput(AgentOutputBase):
    intent: DepthFlowMotionDirectorIntentOutput


class FalMotionDirectorAgentOutput(AgentOutputBase):
    intent: FalMotionDirectorIntentOutput


class SoundDirectorAgentOutput(AgentOutputBase):
    intent: SoundDirectorIntentOutput


class QualityReviewerAgentOutput(AgentOutputBase):
    intent: QualityReviewerIntentOutput


class PublisherAgentOutput(AgentOutputBase):
    intent: PublisherIntentOutput


class PackagingReviewerAgentOutput(AgentOutputBase):
    intent: PackagingReviewerIntentOutput


class NicheStrategistAgentOutput(AgentOutputBase):
    intent: NicheCandidateIntentOutput


class NicheEvidenceReviewAgentOutput(AgentOutputBase):
    intent: NicheEvidenceReviewIntentOutput


class MarketResearcherAgentOutput(AgentOutputBase):
    intent: MarketResearcherIntentOutput


class OpportunityStrategistAgentOutput(AgentOutputBase):
    intent: OpportunityStrategistIntentOutput


class GenericAgentOutput(AgentOutputBase):
    intent: dict[str, Any] = Field(default_factory=dict)


class CharacterDirectorAgentOutput(AgentOutputBase):
    intent: CharacterDirectorIntentOutput


def output_model_for_role(role: AgentRole) -> type[BaseModel] | None:
    """Return the native provider structured-output model for an Obify agent role."""

    if role == "niche_strategist":
        return NicheStrategistAgentOutput
    if role == "market_researcher":
        return MarketResearcherAgentOutput
    if role == "opportunity_strategist":
        return OpportunityStrategistAgentOutput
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
    if role == "character_director":
        return CharacterDirectorAgentOutput
    if role == "motion_director":
        return MotionDirectorAgentOutput
    if role == "sound_director":
        return SoundDirectorAgentOutput
    if role == "quality_reviewer":
        return QualityReviewerAgentOutput
    if role == "publisher":
        return PublisherAgentOutput
    if role == "packaging_reviewer":
        return PackagingReviewerAgentOutput
    return None


def output_model_for_input(inputs: AgentInput) -> type[BaseModel] | None:
    """Select the smallest strict schema for a concrete agent task."""

    if inputs.role == "niche_strategist" and inputs.context.get("stage") == "evidence_review":
        return NicheEvidenceReviewAgentOutput
    if inputs.role == "visual_director" and isinstance(inputs.context.get("clips"), tuple):
        return VisualDirectorSceneAgentOutput
    if inputs.role == "motion_director":
        provider = str(inputs.context.get("provider") or "").strip().lower()
        if provider == "depthflow":
            return DepthFlowMotionDirectorAgentOutput
        if provider == "fal":
            return FalMotionDirectorAgentOutput
    return output_model_for_role(inputs.role)


@lru_cache(maxsize=None)
def output_schema_for_role(role: AgentRole) -> dict[str, Any] | None:
    """Return the default JSON Schema for a role."""

    output_model = output_model_for_role(role)
    return output_model.model_json_schema() if output_model is not None else None


def output_schema_for_input(inputs: AgentInput) -> dict[str, Any] | None:
    """Return the task-specific JSON Schema selected for an input packet."""

    output_model = output_model_for_input(inputs)
    return output_model.model_json_schema() if output_model is not None else None
