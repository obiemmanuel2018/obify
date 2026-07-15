"""Core Obify v2 domain contracts."""

from obify.domain.approval import ApprovalRecord
from obify.domain.assets import AssetPlan, AssetRef, AssetRequest
from obify.domain.channel_strategy import (
    ChannelStrategy,
    EpisodeStrategyBrief,
    StrategyProvenance,
    TopicOpportunity,
    TopicOpportunityStatus,
)
from obify.domain.channel_memory import (
    AudienceQuestion,
    MemoryItemStatus,
    PackagingPattern,
    RetentionLesson,
    TopicMapEntry,
    TopicMapStatus,
)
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
from obify.domain.experiments import (
    CreativeExperiment,
    CreativeVariant,
    ExperimentCollection,
    ExperimentDirection,
    ExperimentOutcome,
    ExperimentStatus,
    ExperimentVerdict,
    LearningEvent,
    LearningEventType,
    LearningPattern,
    LearningReport,
    VariantKind,
)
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
from obify.domain.recommendations import NextVideoQueue, OpportunityScorecard
from obify.domain.strategy_quality import (
    StrategyEvidenceClass,
    StrategyFreshness,
    StrategyProvenanceEntry,
    StrategyQualityDimension,
    StrategyQualityFinding,
    StrategyQualityReport,
    StrategyQualitySeverity,
)
from obify.domain.research import (
    ResearchClaim,
    ResearchDossier,
    ResearchEvidencePacket,
    ResearchSource,
)
from obify.domain.retention import RetentionPlan, RetentionSceneBeat
from obify.domain.render import AssemblyPlan, RenderJob, RenderPlan
from obify.domain.review import ReviewFinding, ReviewReport
from obify.domain.scene import SceneBeat, ScenePlan
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.domain.timing import TimingCue, TimingPlan, VoiceoverPlan
from obify.domain.voiceover import VoiceoverChunk, VoiceoverChunkPlan
from obify.domain.visual_quality import VisualQualityDecision, VisualQualityPlan
from obify.domain.youtube_intelligence import (
    EpisodePostmortem,
    EvidenceRecord,
    PerformanceBaseline,
    StrategyLesson,
    StrategyLessonCategory,
    VideoPerformanceSnapshot,
)

__all__ = [
    "ApprovalRecord",
    "AudienceQuestion",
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
    "ChannelStrategy",
    "ContinuityBinding",
    "ContinuityPlan",
    "CreativeExperiment",
    "CreativeVariant",
    "ExperimentCollection",
    "ExperimentDirection",
    "ExperimentOutcome",
    "ExperimentStatus",
    "ExperimentVerdict",
    "LearningEvent",
    "LearningEventType",
    "LearningPattern",
    "LearningReport",
    "VariantKind",
    "EditorialBeat",
    "EditorialPlan",
    "EpisodePlan",
    "EpisodePostmortem",
    "EvidenceRecord",
    "EpisodeStrategyBrief",
    "MotionClip",
    "MotionPlan",
    "MotionProviderRequest",
    "MotionProviderResult",
    "MotionQualityReport",
    "MotionSegment",
    "NextVideoQueue",
    "MemoryItemStatus",
    "PackagingPattern",
    "OpportunityScorecard",
    "PerformanceBaseline",
    "ProductionBrief",
    "PublishChapter",
    "PublishPackage",
    "ThumbnailCandidate",
    "ResearchClaim",
    "ResearchDossier",
    "ResearchEvidencePacket",
    "ResearchSource",
    "RetentionPlan",
    "RetentionLesson",
    "RetentionSceneBeat",
    "RenderJob",
    "RenderPlan",
    "ReviewFinding",
    "ReviewReport",
    "SceneBeat",
    "ScenePlan",
    "ScriptPlan",
    "ScriptSegment",
    "StrategyProvenance",
    "StrategyLesson",
    "StrategyLessonCategory",
    "StrategyEvidenceClass",
    "StrategyFreshness",
    "StrategyProvenanceEntry",
    "StrategyQualityDimension",
    "StrategyQualityFinding",
    "StrategyQualityReport",
    "StrategyQualitySeverity",
    "TimingCue",
    "TimingPlan",
    "ThumbnailConcept",
    "TopicOpportunity",
    "TopicOpportunityStatus",
    "TopicMapEntry",
    "TopicMapStatus",
    "UploadChecklistItem",
    "VoiceoverAlignment",
    "VoiceoverAlignmentSegment",
    "VoiceoverChunk",
    "VoiceoverChunkPlan",
    "VoiceoverPlan",
    "VisualQualityDecision",
    "VisualQualityPlan",
    "VideoPerformanceSnapshot",
]
