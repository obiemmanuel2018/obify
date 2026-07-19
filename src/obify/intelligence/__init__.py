"""Persistent channel strategy and evidence services."""

from obify.intelligence.channel.channel_memory import (
    ChannelMemory,
    ChannelStrategyValidationError,
    load_channel_memory,
)
from obify.intelligence.strategy.discovery_inputs import (
    DiscoveryInputError,
    discovery_ideas_path,
    load_discovery_result,
)
from obify.intelligence.channel.experiments import (
    EXPERIMENT_CATEGORIES,
    EXPERIMENT_METRICS,
    ExperimentError,
    conclude_experiment,
    create_experiment,
    load_experiments,
    parse_variant,
    refresh_learning_lifecycle,
    write_experiments,
)
from obify.intelligence.shared.hardening import (
    FileAction,
    HardeningAudit,
    HardeningFinding,
    IntelligenceHardeningError,
    IntelligenceLimits,
    MaintenanceResult,
    PilotReadinessReport,
    audit_intelligence_channel,
    build_pilot_readiness_report,
    migrate_intelligence_documents,
    recover_intelligence_store,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError
from obify.intelligence.strategy.inspection import channel_memory_summary
from obify.intelligence.channel.memory_documents import (
    MemoryDocumentName,
    MemoryDocumentValidationError,
    MemoryVersionConflictError,
    load_memory_documents,
    write_channel_memory_document,
)
from obify.intelligence.channel.learning_store import (
    StrategyLessonCollection,
    StrategyLessonStoreError,
    StrategyLessonVersionConflict,
    append_candidate_lessons,
    decide_strategy_lesson,
    lesson_store_sha256,
    load_strategy_lessons,
)
from obify.intelligence.channel.performance import (
    YouTubeCsvImportError,
    YouTubeCsvImportResult,
    build_performance_baseline,
    import_youtube_studio_csv,
    latest_video_snapshot,
    load_performance_snapshots,
    write_performance_snapshot,
)
from obify.intelligence.channel.postmortems import (
    PostmortemError,
    build_episode_postmortem,
    load_episode_intent,
    write_episode_postmortem,
)
from obify.intelligence.strategy.opportunity_scoring import (
    DEFAULT_OPPORTUNITY_WEIGHTS,
    OpportunityScoringError,
    TopicReference,
    configured_opportunity_weights,
    score_topic_opportunity,
    topic_similarity,
)
from obify.intelligence.strategy.projection import (
    DEFAULT_PROJECTION_MAX_CHARS,
    DEFAULT_PROJECTION_MAX_ITEMS,
    build_channel_memory_projection,
    projection_char_count,
)
from obify.intelligence.strategy.opportunity_preview_store import (
    OpportunityPreviewStoreError,
    load_opportunity_previews,
    opportunity_preview_path,
    write_opportunity_previews,
)
from obify.intelligence.strategy.preview_selection import (
    PreviewSelectionError,
    is_market_preview_candidate,
    select_previewed_opportunity,
)
from obify.intelligence.strategy.recommendation_queue import (
    RecommendationQueueError,
    RecommendationQueueVersionConflict,
    load_next_video_queue,
    next_video_queue_path,
    select_next_video_opportunity,
    write_next_video_queue,
)
from obify.intelligence.strategy.recommendations import (
    RecommendationError,
    RecommendationOptions,
    build_next_video_recommendations,
    load_episode_topic_references,
)
from obify.intelligence.strategy.strategy_builder import (
    build_episode_strategy_brief,
    select_topic_opportunity,
)
from obify.intelligence.strategy.strategy_quality import (
    QUALITY_DIMENSIONS,
    build_strategy_quality_report,
    strategy_quality_payload,
)

__all__ = [
    "ChannelMemory",
    "FileAction",
    "HardeningAudit",
    "HardeningFinding",
    "IntelligenceHardeningError",
    "IntelligenceLimits",
    "IntelligenceResourceLimitError",
    "MaintenanceResult",
    "PilotReadinessReport",
    "audit_intelligence_channel",
    "build_pilot_readiness_report",
    "migrate_intelligence_documents",
    "recover_intelligence_store",
    "EXPERIMENT_CATEGORIES",
    "EXPERIMENT_METRICS",
    "ExperimentError",
    "conclude_experiment",
    "create_experiment",
    "load_experiments",
    "parse_variant",
    "refresh_learning_lifecycle",
    "write_experiments",
    "write_performance_snapshot",
    "StrategyLessonCollection",
    "StrategyLessonStoreError",
    "StrategyLessonVersionConflict",
    "YouTubeCsvImportError",
    "YouTubeCsvImportResult",
    "PostmortemError",
    "append_candidate_lessons",
    "build_episode_postmortem",
    "build_performance_baseline",
    "decide_strategy_lesson",
    "import_youtube_studio_csv",
    "latest_video_snapshot",
    "lesson_store_sha256",
    "load_episode_intent",
    "load_performance_snapshots",
    "load_strategy_lessons",
    "write_episode_postmortem",
    "ChannelStrategyValidationError",
    "QUALITY_DIMENSIONS",
    "DEFAULT_OPPORTUNITY_WEIGHTS",
    "DEFAULT_PROJECTION_MAX_CHARS",
    "DEFAULT_PROJECTION_MAX_ITEMS",
    "DiscoveryInputError",
    "MemoryDocumentName",
    "MemoryDocumentValidationError",
    "MemoryVersionConflictError",
    "OpportunityPreviewStoreError",
    "PreviewSelectionError",
    "OpportunityScoringError",
    "RecommendationError",
    "RecommendationOptions",
    "RecommendationQueueError",
    "RecommendationQueueVersionConflict",
    "TopicReference",
    "build_channel_memory_projection",
    "build_episode_strategy_brief",
    "build_next_video_recommendations",
    "build_strategy_quality_report",
    "channel_memory_summary",
    "configured_opportunity_weights",
    "discovery_ideas_path",
    "load_channel_memory",
    "load_discovery_result",
    "load_episode_topic_references",
    "load_memory_documents",
    "load_next_video_queue",
    "load_opportunity_previews",
    "is_market_preview_candidate",
    "next_video_queue_path",
    "opportunity_preview_path",
    "projection_char_count",
    "score_topic_opportunity",
    "select_next_video_opportunity",
    "select_previewed_opportunity",
    "select_topic_opportunity",
    "strategy_quality_payload",
    "topic_similarity",
    "write_channel_memory_document",
    "write_next_video_queue",
    "write_opportunity_previews",
]

# Preserve the pre-reorganization module paths for integrations outside Obify.
from importlib import import_module as _import_module
import sys as _sys

_LEGACY_MODULES = {
    "channel_memory": "obify.intelligence.channel.channel_memory",
    "discovery_inputs": "obify.intelligence.strategy.discovery_inputs",
    "experiments": "obify.intelligence.channel.experiments",
    "hardening": "obify.intelligence.shared.hardening",
    "inspection": "obify.intelligence.strategy.inspection",
    "io_safety": "obify.intelligence.shared.io_safety",
    "learning_store": "obify.intelligence.channel.learning_store",
    "memory_documents": "obify.intelligence.channel.memory_documents",
    "opportunity_scoring": "obify.intelligence.strategy.opportunity_scoring",
    "performance": "obify.intelligence.channel.performance",
    "postmortems": "obify.intelligence.channel.postmortems",
    "projection": "obify.intelligence.strategy.projection",
    "recommendation_queue": "obify.intelligence.strategy.recommendation_queue",
    "recommendations": "obify.intelligence.strategy.recommendations",
    "strategy_builder": "obify.intelligence.strategy.strategy_builder",
    "strategy_quality": "obify.intelligence.strategy.strategy_quality",
}
for _legacy_name, _target_name in _LEGACY_MODULES.items():
    _sys.modules.setdefault(f"{__name__}.{_legacy_name}", _import_module(_target_name))
del _legacy_name, _target_name
