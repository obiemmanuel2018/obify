"""Public YouTube market intelligence services.

Collection stays explicit; interpretation and approved diagnostics are separate layers.
"""

from obify.intelligence.market.operations.compliance import (
    MarketComplianceError,
    load_derived_metrics_approval,
    require_approved_market_analysis,
    resolve_market_analysis_access,
)
from obify.intelligence.market.analysis.creative_strategy import (
    MarketCreativeStrategyError,
    apply_market_creative_strategy,
    build_market_creative_strategy,
    is_market_opportunity,
    market_creative_strategy_payload,
    normalized_title_fingerprint,
)
from obify.intelligence.market.analysis.decision_store import (
    load_market_opportunity_decision,
    write_market_opportunity_decision,
)
from obify.intelligence.market.analysis.evidence_store import (
    MarketEvidenceBatchCache,
    load_market_evidence_map,
    write_market_evidence_map,
)
from obify.intelligence.market.operations.service import (
    MARKET_OPERATIONS_VERSION,
    MarketOperationsError,
    apply_market_watchlist,
    build_market_operations_event,
    build_market_operations_status,
    cleanup_expired_market_data,
    configure_market_operations_policy,
    default_market_operations_policy,
    set_market_watch_entry,
)
from obify.intelligence.market.operations.store import (
    load_market_operations_policy,
    market_operations_policy_path,
    write_market_operations_event,
    write_market_operations_export,
    write_market_operations_policy,
    write_market_operations_status,
)
from obify.intelligence.market.analysis.opportunity_preview import (
    OPPORTUNITY_PREVIEW_VERSION,
    OpportunityPreviewError,
    OpportunityPreviewOptions,
    build_opportunity_previews,
    eligible_opportunity_preview_candidates,
)
from obify.intelligence.market.analysis.opportunity_decision import (
    MarketOpportunityDecisionError,
    MarketOpportunityDecisionOptions,
    MarketOpportunityDecisionResult,
    build_market_opportunity_decision,
)
from obify.intelligence.market.analysis.opportunity_synthesis import (
    MarketOpportunitySynthesisError,
    SynthesizedMarketOpportunity,
    synthesize_market_opportunities,
)
from obify.intelligence.market.collection.profile import (
    LoadedMarketProfile,
    MarketProfileError,
    load_market_profile,
)
from obify.intelligence.market.collection.query_plan import (
    MarketResearchPlan,
    QueryQuotaPlan,
    build_market_research_plan,
)
from obify.intelligence.market.analysis.signal_store import (
    load_market_signal_set,
    write_market_signal_set,
)
from obify.intelligence.market.collection.store import load_market_catalog
from obify.intelligence.market.analysis.signals import (
    SUPPORTED_MARKET_METRIC_FAMILIES,
    MarketSignalError,
    build_market_signal_set,
)
from obify.intelligence.market.analysis.topic_clustering import (
    TopicClusteringError,
    TopicClusteringOptions,
    build_market_evidence_map,
)
from obify.intelligence.market.operations.validation import (
    MARKET_CALIBRATION_VERSION,
    MARKET_REPLAY_VERSION,
    MARKET_STABILITY_VERSION,
    SUPPORTED_OUTCOME_METRICS,
    MarketValidationError,
    build_market_calibration_report,
    build_market_pilot_outcome,
    build_market_stability_report,
    build_market_validation_report,
    capture_market_decision_replay,
    verify_market_decision_replay,
)
from obify.intelligence.market.operations.validation_store import (
    load_market_pilot_outcomes,
    load_market_replay_fixture,
    write_market_calibration_report,
    write_market_pilot_outcome,
    write_market_replay_fixture,
    write_market_validation_report,
)

__all__ = [
    "LoadedMarketProfile",
    "MARKET_CALIBRATION_VERSION",
    "MARKET_OPERATIONS_VERSION",
    "MARKET_REPLAY_VERSION",
    "MARKET_STABILITY_VERSION",
    "MarketComplianceError",
    "MarketCreativeStrategyError",
    "MarketOpportunityDecisionError",
    "MarketEvidenceBatchCache",
    "MarketOpportunityDecisionOptions",
    "MarketOpportunityDecisionResult",
    "MarketOpportunitySynthesisError",
    "OPPORTUNITY_PREVIEW_VERSION",
    "OpportunityPreviewError",
    "OpportunityPreviewOptions",
    "MarketProfileError",
    "MarketResearchPlan",
    "MarketSignalError",
    "MarketOperationsError",
    "MarketValidationError",
    "QueryQuotaPlan",
    "SUPPORTED_OUTCOME_METRICS",
    "SUPPORTED_MARKET_METRIC_FAMILIES",
    "SynthesizedMarketOpportunity",
    "TopicClusteringError",
    "TopicClusteringOptions",
    "apply_market_creative_strategy",
    "build_market_creative_strategy",
    "apply_market_watchlist",
    "build_market_operations_event",
    "build_market_operations_status",
    "cleanup_expired_market_data",
    "build_market_evidence_map",
    "build_market_opportunity_decision",
    "build_opportunity_previews",
    "eligible_opportunity_preview_candidates",
    "build_market_calibration_report",
    "build_market_pilot_outcome",
    "build_market_stability_report",
    "build_market_validation_report",
    "capture_market_decision_replay",
    "build_market_research_plan",
    "build_market_signal_set",
    "load_derived_metrics_approval",
    "load_market_evidence_map",
    "load_market_opportunity_decision",
    "configure_market_operations_policy",
    "default_market_operations_policy",
    "load_market_pilot_outcomes",
    "load_market_profile",
    "load_market_replay_fixture",
    "load_market_signal_set",
    "is_market_opportunity",
    "load_market_catalog",
    "load_market_operations_policy",
    "market_creative_strategy_payload",
    "normalized_title_fingerprint",
    "require_approved_market_analysis",
    "resolve_market_analysis_access",
    "synthesize_market_opportunities",
    "verify_market_decision_replay",
    "write_market_calibration_report",
    "market_operations_policy_path",
    "set_market_watch_entry",
    "write_market_evidence_map",
    "write_market_opportunity_decision",
    "write_market_pilot_outcome",
    "write_market_replay_fixture",
    "write_market_signal_set",
    "write_market_validation_report",
    "write_market_operations_event",
    "write_market_operations_export",
    "write_market_operations_policy",
    "write_market_operations_status",
]

# Preserve the flat Phase 21-28 module paths for external integrations.
from importlib import import_module as _import_module
import sys as _sys

_LEGACY_MODULES = {
    "compliance": "obify.intelligence.market.operations.compliance",
    "creative_strategy": "obify.intelligence.market.analysis.creative_strategy",
    "decision_store": "obify.intelligence.market.analysis.decision_store",
    "discovery_adapter": "obify.intelligence.market.analysis.discovery_adapter",
    "evidence_store": "obify.intelligence.market.analysis.evidence_store",
    "normalization": "obify.intelligence.market.collection.normalization",
    "operations": "obify.intelligence.market.operations.service",
    "operations_store": "obify.intelligence.market.operations.store",
    "opportunity_decision": "obify.intelligence.market.analysis.opportunity_decision",
    "opportunity_synthesis": "obify.intelligence.market.analysis.opportunity_synthesis",
    "profile": "obify.intelligence.market.collection.profile",
    "query_plan": "obify.intelligence.market.collection.query_plan",
    "scan": "obify.intelligence.market.collection.scan",
    "signal_store": "obify.intelligence.market.analysis.signal_store",
    "signals": "obify.intelligence.market.analysis.signals",
    "store": "obify.intelligence.market.collection.store",
    "topic_clustering": "obify.intelligence.market.analysis.topic_clustering",
    "validation": "obify.intelligence.market.operations.validation",
    "validation_store": "obify.intelligence.market.operations.validation_store",
}
for _legacy_name, _target_name in _LEGACY_MODULES.items():
    _sys.modules.setdefault(f"{__name__}.{_legacy_name}", _import_module(_target_name))
del _legacy_name, _target_name
