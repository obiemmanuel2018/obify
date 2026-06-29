"""Quality checks for visual, audio, approval, and publishability gates."""

from __future__ import annotations

from importlib import import_module
from typing import Any


_EXPORTS = {
    "AgentVisualQualityReviewer": "obify.quality.visual_review",
    "ApprovalDecision": "obify.quality.approval",
    "FinalPublishStatus": "obify.quality.approval",
    "PublishReadinessPolicy": "obify.quality.approval",
    "ReadinessProfileName": "obify.quality.approval",
    "MetadataVisualQualityReviewer": "obify.quality.visual_review",
    "VisualQualityReviewer": "obify.quality.visual_review",
    "build_final_publish_decision": "obify.quality.approval",
    "build_production_acceptance_matrix": "obify.quality.acceptance",
    "build_publish_gate": "obify.quality.approval",
    "build_publish_readiness_report": "obify.quality.approval",
    "evaluate_acceptance_release_bar": "obify.quality.acceptance",
    "readiness_policy_for_profile": "obify.quality.approval",
    "build_publish_package": "obify.quality.publisher",
    "create_publish_profile_fixture": "obify.quality.fixtures",
    "create_publish_profile_fixtures": "obify.quality.fixtures",
    "write_human_approval": "obify.quality.approval",
    "write_publish_package": "obify.quality.publisher",
}

__all__ = tuple(_EXPORTS)


def __getattr__(name: str) -> Any:
    module_name = _EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module 'obify.quality' has no attribute {name!r}")
    value = getattr(import_module(module_name), name)
    globals()[name] = value
    return value
