from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from obify.domain.market_validation import (
    MarketCalibrationReport,
    MarketDecisionReplayFixture,
    MarketPilotOutcome,
    MarketReplayCandidate,
    MarketValidationReport,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.intelligence.market.collection.store import MarketStoreError
from obify.storage import ChannelRef


MAX_MARKET_VALIDATION_BYTES = 20_000_000


def market_validation_root(channel: ChannelRef) -> Path:
    return channel.analytics_dir / "market-validation"


def current_market_replay_path(channel: ChannelRef) -> Path:
    return market_validation_root(channel) / "current-replay.json"


def market_replay_path(channel: ChannelRef, replay_id: str) -> Path:
    _safe_id(replay_id, prefix="market-replay-")
    return market_validation_root(channel) / "replays" / f"{replay_id}.json"


def market_outcome_path(channel: ChannelRef, outcome_id: str) -> Path:
    _safe_id(outcome_id, prefix="market-outcome-")
    return market_validation_root(channel) / "outcomes" / f"{outcome_id}.json"


def current_market_validation_report_path(channel: ChannelRef) -> Path:
    return market_validation_root(channel) / "current-validation.json"


def current_market_calibration_report_path(channel: ChannelRef) -> Path:
    return market_validation_root(channel) / "current-calibration.json"


def write_market_replay_fixture(
    channel: ChannelRef,
    fixture: MarketDecisionReplayFixture,
) -> Path:
    if fixture.channel_id != channel.channel_id:
        raise MarketStoreError("Market replay channel does not match the target channel.")
    path = market_replay_path(channel, fixture.replay_id)
    payload = asdict(fixture)
    _write_json_atomic(path, payload)
    _write_json_atomic(current_market_replay_path(channel), payload)
    return path


def load_market_replay_fixture(
    channel: ChannelRef,
    replay_id: str | None = None,
) -> MarketDecisionReplayFixture | None:
    path = market_replay_path(channel, replay_id) if replay_id else current_market_replay_path(channel)
    if not path.exists():
        return None
    payload = _read_json(path)
    try:
        fixture = MarketDecisionReplayFixture(
            replay_id=str(payload["replay_id"]),
            channel_id=str(payload["channel_id"]),
            decision_id=str(payload["decision_id"]),
            decision_status=str(payload["decision_status"]),
            winner_bundle_id=_optional_text(payload.get("winner_bundle_id")),
            evidence_map_id=str(payload["evidence_map_id"]),
            scan_id=str(payload["scan_id"]),
            signal_set_id=str(payload["signal_set_id"]),
            source_memory_version=str(payload["source_memory_version"]),
            decision_analysis_version=str(payload["decision_analysis_version"]),
            evidence_analysis_version=str(payload["evidence_analysis_version"]),
            signal_analysis_version=str(payload["signal_analysis_version"]),
            weight_profile_id=str(payload["weight_profile_id"]),
            decision_weights=_number_mapping(payload.get("decision_weights")),
            minimum_confidence=float(payload["minimum_confidence"]),
            minimum_recommendation_margin=float(payload["minimum_recommendation_margin"]),
            candidates=tuple(_replay_candidate(item) for item in payload.get("candidates", ())),
            source_record_ids=_strings(payload.get("source_record_ids")),
            formula_versions=_strings(payload.get("formula_versions")),
            decision_sha256=str(payload["decision_sha256"]),
            evidence_sha256=str(payload["evidence_sha256"]),
            signal_sha256=str(payload["signal_sha256"]),
            captured_at=str(payload["captured_at"]),
            expires_at=str(payload["expires_at"]),
            delete_by=str(payload["delete_by"]),
            replay_match_status=str(payload.get("replay_match_status") or "matched"),
            warnings=_strings(payload.get("warnings")),
            schema_version=int(payload.get("schema_version", 1)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketStoreError(f"Malformed market replay fixture {path}: {exc}") from exc
    if fixture.channel_id != channel.channel_id:
        raise MarketStoreError(f"Market replay channel mismatch in {path}.")
    return fixture


def write_market_pilot_outcome(channel: ChannelRef, outcome: MarketPilotOutcome) -> Path:
    if outcome.channel_id != channel.channel_id:
        raise MarketStoreError("Market outcome channel does not match the target channel.")
    path = market_outcome_path(channel, outcome.outcome_id)
    if path.exists():
        existing = _market_outcome_from_mapping(_read_json(path), path=path)
        if existing != outcome:
            raise MarketStoreError("A market outcome is immutable once recorded.")
        return path
    _write_json_atomic(path, asdict(outcome))
    return path


def load_market_pilot_outcomes(channel: ChannelRef) -> tuple[MarketPilotOutcome, ...]:
    root = market_validation_root(channel) / "outcomes"
    if not root.exists():
        return ()
    outcomes = tuple(
        _market_outcome_from_mapping(_read_json(path), path=path)
        for path in sorted(root.glob("market-outcome-*.json"))
    )
    if any(item.channel_id != channel.channel_id for item in outcomes):
        raise MarketStoreError(f"Market outcome channel mismatch under {root}.")
    return outcomes


def write_market_calibration_report(
    channel: ChannelRef,
    report: MarketCalibrationReport,
) -> Path:
    path = current_market_calibration_report_path(channel)
    _write_json_atomic(path, asdict(report))
    return path


def write_market_validation_report(
    channel: ChannelRef,
    report: MarketValidationReport,
) -> Path:
    if report.channel_id != channel.channel_id:
        raise MarketStoreError("Market validation report channel does not match the target channel.")
    path = current_market_validation_report_path(channel)
    _write_json_atomic(path, asdict(report))
    return path


def _replay_candidate(value: Any) -> MarketReplayCandidate:
    if not isinstance(value, dict):
        raise MarketStoreError("Market replay candidates must be objects.")
    return MarketReplayCandidate(
        opportunity_id=str(value["opportunity_id"]),
        bundle_id=str(value["bundle_id"]),
        rank=int(value["rank"]),
        eligibility=str(value["eligibility"]),
        overall_score=float(value["overall_score"]),
        confidence=float(value["confidence"]),
        component_scores=_number_mapping(value.get("component_scores")),
        penalties=_number_mapping(value.get("penalties")),
    )


def _market_outcome_from_mapping(value: Any, *, path: Path) -> MarketPilotOutcome:
    if not isinstance(value, dict):
        raise MarketStoreError(f"{path} must contain a JSON object.")
    try:
        return MarketPilotOutcome(
            outcome_id=str(value["outcome_id"]),
            channel_id=str(value["channel_id"]),
            decision_id=str(value["decision_id"]),
            opportunity_id=str(value["opportunity_id"]),
            bundle_id=str(value["bundle_id"]),
            video_id=str(value["video_id"]),
            snapshot_id=str(value["snapshot_id"]),
            observation_window=str(value["observation_window"]),
            primary_metric=str(value["primary_metric"]),
            observed_value=float(value["observed_value"]),
            baseline_value=float(value["baseline_value"]),
            baseline_sample_size=int(value["baseline_sample_size"]),
            baseline_video_ids=_strings(value.get("baseline_video_ids")),
            relative_delta=float(value["relative_delta"]),
            verdict=str(value["verdict"]),
            confidence_at_decision=float(value["confidence_at_decision"]),
            rank_at_decision=int(value["rank_at_decision"]),
            was_engine_winner=bool(value.get("was_engine_winner", False)),
            decision_analysis_version=str(value["decision_analysis_version"]),
            weight_profile_id=str(value["weight_profile_id"]),
            recorded_at=str(value["recorded_at"]),
            selection_was_explicit=bool(value.get("selection_was_explicit", True)),
            schema_version=int(value.get("schema_version", 1)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketStoreError(f"Malformed market pilot outcome {path}: {exc}") from exc


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(read_bounded_text(path, max_bytes=MAX_MARKET_VALIDATION_BYTES))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MarketStoreError(f"Could not read market validation artifact {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise MarketStoreError(f"{path} must contain a JSON object.")
    return value


def _number_mapping(value: Any) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    result = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, (int, float)) or isinstance(item, bool):
            raise MarketStoreError("Market validation score mappings must be numeric.")
        result[key] = float(item)
    return result


def _strings(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item) for item in value if isinstance(item, str))


def _optional_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _safe_id(value: str, *, prefix: str) -> None:
    if not value.startswith(prefix) or not value.replace("-", "").isalnum():
        raise MarketStoreError(f"Unsafe market validation ID: {value!r}")


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
