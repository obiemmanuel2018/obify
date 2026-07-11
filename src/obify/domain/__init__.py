"""Core Obify v2 domain contracts."""

from obify.domain.approval import ApprovalRecord
from obify.domain.assets import AssetPlan, AssetRef, AssetRequest
from obify.domain.clips import Clip, ClipPlan, VoiceoverAlignment, VoiceoverAlignmentSegment
from obify.domain.continuity import (
    CharacterAppearance,
    CharacterProfile,
    CharacterRegistry,
    CharacterReferenceSet,
    ContinuityBinding,
    ContinuityPlan,
)
from obify.domain.decisions import AssetDecision, AssetDecisionPlan
from obify.domain.editorial import EditorialBeat, EditorialPlan
from obify.domain.episode import EpisodePlan
from obify.domain.motion import (
    MotionClip,
    MotionPlan,
    MotionProviderRequest,
    MotionProviderResult,
    MotionQualityReport,
    MotionSegment,
)
from obify.domain.production import ProductionBrief
from obify.domain.publish import (
    PublishChapter,
    PublishPackage,
    ThumbnailCandidate,
    ThumbnailConcept,
    UploadChecklistItem,
)
from obify.domain.research import ResearchClaim, ResearchDossier, ResearchEvidencePacket, ResearchSource
from obify.domain.retention import RetentionPlan, RetentionSceneBeat
from obify.domain.render import AssemblyPlan, RenderJob, RenderPlan
from obify.domain.review import ReviewFinding, ReviewReport
from obify.domain.scene import SceneBeat, ScenePlan
from obify.domain.script import ScriptPlan, ScriptSegment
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
    "CharacterAppearance",
    "Clip",
    "ClipPlan",
    "CharacterRegistry",
    "CharacterReferenceSet",
    "ContinuityBinding",
    "ContinuityPlan",
    "EditorialBeat",
    "EditorialPlan",
    "EpisodePlan",
    "MotionClip",
    "MotionPlan",
    "MotionProviderRequest",
    "MotionProviderResult",
    "MotionQualityReport",
    "MotionSegment",
    "ProductionBrief",
    "PublishChapter",
    "PublishPackage",
    "ThumbnailCandidate",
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
    "TimingCue",
    "TimingPlan",
    "ThumbnailConcept",
    "UploadChecklistItem",
    "VoiceoverAlignment",
    "VoiceoverAlignmentSegment",
    "VoiceoverChunk",
    "VoiceoverChunkPlan",
    "VoiceoverPlan",
    "VisualQualityDecision",
    "VisualQualityPlan",
]
