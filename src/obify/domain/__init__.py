"""Core Obify v2 domain contracts."""

from obify.domain.approval import ApprovalRecord
from obify.domain.assets import AssetPlan, AssetRef, AssetRequest
from obify.domain.clips import Clip, ClipPlan, VoiceoverAlignment, VoiceoverAlignmentSegment
from obify.domain.creative import TemplateRecommendation
from obify.domain.continuity import (
    CharacterProfile,
    CharacterRegistry,
    ContinuityBinding,
    ContinuityPlan,
)
from obify.domain.copy import CopyItem, CopyPlan
from obify.domain.decisions import AssetDecision, AssetDecisionPlan, TemplateUsage, TemplateUsagePlan
from obify.domain.editorial import EditorialBeat, EditorialPlan
from obify.domain.episode import EpisodePlan
from obify.domain.production import ProductionBrief
from obify.domain.research import ResearchClaim, ResearchDossier, ResearchEvidencePacket, ResearchSource
from obify.domain.retention import RetentionPlan, RetentionSceneBeat
from obify.domain.render import AssemblyPlan, RenderJob, RenderPlan
from obify.domain.review import ReviewFinding, ReviewReport
from obify.domain.scene import SceneBeat, ScenePlan
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.domain.templates import (
    TemplateAssignment,
    TemplatePlan,
    TemplateRenderer,
    TemplateSlot,
    TemplateSlotFill,
    TemplateSlotKind,
    TemplateTimingChunk,
    TemplateTimingPlan,
    TemplateTimingSlotFill,
)
from obify.domain.template_direction import TemplateDirection, TemplateDirectionPlan
from obify.domain.timing import TimingCue, TimingPlan, VoiceoverPlan
from obify.domain.voiceover import VoiceoverChunk, VoiceoverChunkPlan
from obify.domain.visual_quality import VisualQualityDecision, VisualQualityPlan

__all__ = [
    "ApprovalRecord",
    "AssemblyPlan",
    "AssetDecision",
    "AssetDecisionPlan",
    "AssetPlan",
    "AssetRef",
    "AssetRequest",
    "CharacterProfile",
    "Clip",
    "ClipPlan",
    "CharacterRegistry",
    "ContinuityBinding",
    "ContinuityPlan",
    "CopyItem",
    "CopyPlan",
    "EditorialBeat",
    "EditorialPlan",
    "EpisodePlan",
    "ProductionBrief",
    "ResearchClaim",
    "ResearchDossier",
    "ResearchEvidencePacket",
    "ResearchSource",
    "RetentionPlan",
    "RetentionSceneBeat",
    "RenderJob",
    "RenderPlan",
    "ReviewFinding",
    "ReviewReport",
    "SceneBeat",
    "ScenePlan",
    "ScriptPlan",
    "ScriptSegment",
    "TemplateAssignment",
    "TemplateDirection",
    "TemplateDirectionPlan",
    "TemplatePlan",
    "TemplateRecommendation",
    "TemplateRenderer",
    "TemplateSlot",
    "TemplateSlotFill",
    "TemplateSlotKind",
    "TemplateTimingChunk",
    "TemplateTimingPlan",
    "TemplateTimingSlotFill",
    "TemplateUsage",
    "TemplateUsagePlan",
    "TimingCue",
    "TimingPlan",
    "VoiceoverAlignment",
    "VoiceoverAlignmentSegment",
    "VoiceoverChunk",
    "VoiceoverChunkPlan",
    "VoiceoverPlan",
    "VisualQualityDecision",
    "VisualQualityPlan",
]
