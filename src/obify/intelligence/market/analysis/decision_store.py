from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from obify.domain.market_decisions import (
    MarketOpportunityDecisionArtifact,
    OpportunityCandidateAssessment,
)
from obify.domain.market_intelligence import (
    OpportunityEvidenceBundle,
    VideoOpportunityDecision,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.intelligence.market.collection.store import MarketStoreError
from obify.storage import ChannelRef


MAX_MARKET_DECISION_BYTES = 20_000_000


def market_decision_store_root(channel: ChannelRef) -> Path:
    return channel.analytics_dir / "market-decisions"


def current_market_decision_path(channel: ChannelRef) -> Path:
    return market_decision_store_root(channel) / "current.json"


def market_decision_path(channel: ChannelRef, decision_id: str) -> Path:
    if not decision_id.startswith("market-decision-") or not decision_id.replace(
        "-", ""
    ).isalnum():
        raise MarketStoreError(f"Unsafe market decision ID: {decision_id!r}")
    return market_decision_store_root(channel) / "runs" / f"{decision_id}.json"


def write_market_opportunity_decision(
    channel: ChannelRef,
    artifact: MarketOpportunityDecisionArtifact,
) -> Path:
    if artifact.decision.channel_id != channel.channel_id:
        raise MarketStoreError("Market decision channel does not match the target channel.")
    path = market_decision_path(channel, artifact.decision.decision_id)
    payload = asdict(artifact)
    _write_json_atomic(path, payload)
    _write_json_atomic(current_market_decision_path(channel), payload)
    return path


def load_market_opportunity_decision(
    channel: ChannelRef,
    decision_id: str | None = None,
) -> MarketOpportunityDecisionArtifact | None:
    path = market_decision_path(channel, decision_id) if decision_id else current_market_decision_path(channel)
    if not path.exists():
        return None
    try:
        payload = json.loads(read_bounded_text(path, max_bytes=MAX_MARKET_DECISION_BYTES))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MarketStoreError(f"Could not read market decision {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise MarketStoreError(f"{path} must contain a JSON object.")
    try:
        artifact = MarketOpportunityDecisionArtifact(
            decision=_decision(payload["decision"]),
            bundles=tuple(_bundle(item) for item in payload.get("bundles", ())),
            assessments=tuple(
                _assessment(item) for item in payload.get("assessments", ())
            ),
            evidence_map_id=str(payload["evidence_map_id"]),
            signal_set_id=str(payload["signal_set_id"]),
            source_memory_version=str(payload["source_memory_version"]),
            generated_at=str(payload["generated_at"]),
            expires_at=str(payload["expires_at"]),
            delete_by=str(payload["delete_by"]),
            analysis_version=str(payload["analysis_version"]),
            youtube_derived_metrics_approval_id=str(
                payload["youtube_derived_metrics_approval_id"]
            ),
            metadata=dict(payload.get("metadata") or {}),
            creator_selection_required=bool(
                payload.get("creator_selection_required", True)
            ),
            schema_version=int(payload.get("schema_version", 1)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketStoreError(f"Malformed market decision {path}: {exc}") from exc
    if artifact.decision.channel_id != channel.channel_id:
        raise MarketStoreError(f"Market decision channel mismatch in {path}.")
    return artifact


def _decision(value: Any) -> VideoOpportunityDecision:
    if not isinstance(value, dict):
        raise MarketStoreError("Market decision must be an object.")
    return VideoOpportunityDecision(
        decision_id=str(value["decision_id"]),
        channel_id=str(value["channel_id"]),
        status=str(value["status"]),
        winner_bundle_id=_optional_string(value.get("winner_bundle_id")),
        alternative_bundle_ids=_strings(value.get("alternative_bundle_ids")),
        rationale=str(value.get("rationale") or ""),
        confidence=(
            float(value["confidence"]) if value.get("confidence") is not None else None
        ),
        unknowns=_strings(value.get("unknowns")),
        generated_at=str(value["generated_at"]),
        expires_at=str(value["expires_at"]),
        analysis_version=str(value["analysis_version"]),
        creator_selection_required=bool(value.get("creator_selection_required", True)),
    )


def _bundle(value: Any) -> OpportunityEvidenceBundle:
    if not isinstance(value, dict):
        raise MarketStoreError("Opportunity evidence bundles must be objects.")
    return OpportunityEvidenceBundle(
        bundle_id=str(value["bundle_id"]),
        opportunity_id=str(value["opportunity_id"]),
        source_record_ids=_strings(value.get("source_record_ids")),
        facts=_strings(value.get("facts")),
        inferences=_strings(value.get("inferences")),
        creative_judgments=_strings(value.get("creative_judgments")),
        counter_evidence=_strings(value.get("counter_evidence")),
        generated_at=str(value["generated_at"]),
        expires_at=str(value["expires_at"]),
        analysis_version=str(value["analysis_version"]),
        youtube_derived_metrics_approval_id=_optional_string(
            value.get("youtube_derived_metrics_approval_id")
        ),
    )


def _assessment(value: Any) -> OpportunityCandidateAssessment:
    if not isinstance(value, dict):
        raise MarketStoreError("Opportunity assessments must be objects.")
    return OpportunityCandidateAssessment(
        opportunity_id=str(value["opportunity_id"]),
        bundle_id=str(value["bundle_id"]),
        rank=int(value["rank"]),
        eligibility=str(value["eligibility"]),
        component_scores=_number_mapping(value.get("component_scores")),
        penalties=_number_mapping(value.get("penalties")),
        overall_score=float(value["overall_score"]),
        confidence=float(value["confidence"]),
        reasons=_strings(value.get("reasons")),
        unknowns=_strings(value.get("unknowns")),
        source_signal_ids=_strings(value.get("source_signal_ids")),
        source_performance_snapshot_ids=_strings(value.get("source_performance_snapshot_ids")),
        duplicate_of=_optional_string(value.get("duplicate_of")),
        closest_episode_similarity=(
            float(value["closest_episode_similarity"])
            if value.get("closest_episode_similarity") is not None
            else None
        ),
    )


def _strings(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item) for item in value if isinstance(item, str))


def _number_mapping(value: Any) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    result = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, (int, float)) or isinstance(item, bool):
            raise MarketStoreError("Decision score mappings must contain numeric values.")
        result[key] = float(item)
    return result


def _optional_string(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
