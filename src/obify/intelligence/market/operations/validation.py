from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from statistics import mean
from typing import Any, Iterable

from obify.domain.market_decisions import MarketOpportunityDecisionArtifact
from obify.domain.market_evidence import MarketEvidenceMap
from obify.domain.market_signals import MarketSignalSet
from obify.domain.market_validation import (
    MarketCalibrationBand,
    MarketCalibrationReport,
    MarketCalibrationVersion,
    MarketDecisionReplayFixture,
    MarketPilotOutcome,
    MarketReplayCandidate,
    MarketStabilityReport,
    MarketStabilityScenario,
    MarketValidationReport,
)
from obify.domain.recommendations import NextVideoQueue
from obify.domain.youtube_intelligence import VideoPerformanceSnapshot
from obify.intelligence.channel.performance import build_performance_baseline


MARKET_REPLAY_VERSION = "market-replay-v1"
MARKET_STABILITY_VERSION = "market-stability-v1"
MARKET_CALIBRATION_VERSION = "market-calibration-v1"
SUPPORTED_OUTCOME_METRICS = (
    "impressions_ctr",
    "views",
    "watch_time_hours",
    "average_view_duration_sec",
    "average_percentage_viewed",
    "subscribers_gained",
)


class MarketValidationError(ValueError):
    """Raised when a market decision cannot be replayed or evaluated safely."""


def capture_market_decision_replay(
    artifact: MarketOpportunityDecisionArtifact,
    evidence_map: MarketEvidenceMap,
    signal_set: MarketSignalSet,
    *,
    captured_at: str | None = None,
) -> MarketDecisionReplayFixture:
    """Freeze the inputs and outputs needed to audit a historical decision."""

    _validate_replay_sources(artifact, evidence_map, signal_set)
    captured = _timestamp(captured_at)
    decision_weights = _decision_weights(artifact)
    candidates = tuple(
        MarketReplayCandidate(
            opportunity_id=item.opportunity_id,
            bundle_id=item.bundle_id,
            rank=item.rank,
            eligibility=item.eligibility,
            overall_score=item.overall_score,
            confidence=item.confidence,
            component_scores=dict(sorted(item.component_scores.items())),
            penalties=dict(sorted(item.penalties.items())),
        )
        for item in sorted(artifact.assessments, key=lambda candidate: candidate.rank)
    )
    decision_hash = _digest(artifact)
    evidence_hash = _digest(evidence_map)
    signal_hash = _digest(signal_set)
    weight_profile_id = _weight_profile_id(
        artifact.analysis_version,
        decision_weights,
    )
    replay_id = "market-replay-" + _hash_parts(
        artifact.decision.channel_id,
        artifact.decision.decision_id,
        decision_hash,
        evidence_hash,
        signal_hash,
        weight_profile_id,
    )[:24]
    source_record_ids = tuple(
        sorted({record_id for bundle in artifact.bundles for record_id in bundle.source_record_ids})
    )
    formula_versions = tuple(
        sorted({f"{item.formula_id}:{item.formula_version}" for item in signal_set.signals})
    )
    warnings = ()
    if artifact.decision.status == "insufficient_evidence":
        warnings = ("The captured decision had insufficient evidence and cannot enter production.",)
    return MarketDecisionReplayFixture(
        replay_id=replay_id,
        channel_id=artifact.decision.channel_id,
        decision_id=artifact.decision.decision_id,
        decision_status=artifact.decision.status,
        winner_bundle_id=artifact.decision.winner_bundle_id,
        evidence_map_id=evidence_map.evidence_map_id,
        scan_id=evidence_map.scan_id,
        signal_set_id=signal_set.signal_set_id,
        source_memory_version=artifact.source_memory_version,
        decision_analysis_version=artifact.analysis_version,
        evidence_analysis_version=evidence_map.analysis_version,
        signal_analysis_version=signal_set.analysis_version,
        weight_profile_id=weight_profile_id,
        decision_weights=decision_weights,
        minimum_confidence=_metadata_float(artifact, "minimum_confidence", 0.55),
        minimum_recommendation_margin=_metadata_float(
            artifact, "minimum_recommendation_margin", 0.03
        ),
        candidates=candidates,
        source_record_ids=source_record_ids,
        formula_versions=formula_versions,
        decision_sha256=decision_hash,
        evidence_sha256=evidence_hash,
        signal_sha256=signal_hash,
        captured_at=captured,
        expires_at=artifact.expires_at,
        delete_by=artifact.delete_by,
        warnings=warnings,
    )


def verify_market_decision_replay(
    fixture: MarketDecisionReplayFixture,
    artifact: MarketOpportunityDecisionArtifact,
    evidence_map: MarketEvidenceMap,
    signal_set: MarketSignalSet,
) -> tuple[str, ...]:
    """Return deterministic mismatch reasons without mutating the fixture."""

    failures = []
    expected = (
        ("channel", fixture.channel_id, artifact.decision.channel_id),
        ("decision", fixture.decision_id, artifact.decision.decision_id),
        ("evidence map", fixture.evidence_map_id, evidence_map.evidence_map_id),
        ("signal set", fixture.signal_set_id, signal_set.signal_set_id),
        ("decision hash", fixture.decision_sha256, _digest(artifact)),
        ("evidence hash", fixture.evidence_sha256, _digest(evidence_map)),
        ("signal hash", fixture.signal_sha256, _digest(signal_set)),
    )
    for label, recorded, current in expected:
        if recorded != current:
            failures.append(f"Replay {label} differs from the captured fixture.")
    candidate_order = tuple(
        item.opportunity_id
        for item in sorted(artifact.assessments, key=lambda candidate: candidate.rank)
    )
    if candidate_order != tuple(item.opportunity_id for item in fixture.candidates):
        failures.append("Replay candidate ordering differs from the captured fixture.")
    return tuple(failures)


def build_market_stability_report(
    fixture: MarketDecisionReplayFixture,
    *,
    perturbation_fraction: float = 0.10,
    generated_at: str | None = None,
) -> MarketStabilityReport:
    """Measure ranking sensitivity to small, symmetric weight perturbations."""

    if not 0.01 <= perturbation_fraction <= 0.50:
        raise MarketValidationError("weight perturbation must be between 0.01 and 0.50")
    generated = _timestamp(generated_at)
    baseline = tuple(item for item in fixture.candidates if item.eligibility != "rejected")
    baseline_order = tuple(item.bundle_id for item in baseline)
    baseline_leader = baseline_order[0] if baseline_order else None
    baseline_top_three = baseline_order[:3]
    scenarios = []
    for weight_name in sorted(fixture.decision_weights):
        for multiplier in (1.0 - perturbation_fraction, 1.0 + perturbation_fraction):
            weights = dict(fixture.decision_weights)
            weights[weight_name] *= multiplier
            ranked = _rank_candidates(fixture.candidates, weights)
            order = tuple(item.bundle_id for item, _score in ranked)
            status = _scenario_decision_status(fixture, ranked)
            shifts = _rank_shifts(baseline_order, order)
            scenarios.append(
                MarketStabilityScenario(
                    scenario_id=f"{weight_name}:{multiplier:.4f}",
                    changed_weight=weight_name,
                    weight_multiplier=round(multiplier, 4),
                    leader_bundle_id=order[0] if order else None,
                    decision_status=status,
                    candidate_order=order,
                    top_three_bundle_ids=order[:3],
                    maximum_rank_shift=max(shifts, default=0),
                )
            )
    scenario_count = len(scenarios)
    leader_retention = _rate(
        sum(item.leader_bundle_id == baseline_leader for item in scenarios),
        scenario_count,
    )
    status_retention = _rate(
        sum(item.decision_status == fixture.decision_status for item in scenarios),
        scenario_count,
    )
    overlaps = tuple(
        _overlap(baseline_top_three, item.top_three_bundle_ids) for item in scenarios
    )
    mean_overlap = mean(overlaps) if overlaps else 1.0
    maximum_shift = max((item.maximum_rank_shift for item in scenarios), default=0)
    if leader_retention == 1.0 and status_retention >= 0.9 and maximum_shift <= 1:
        status = "stable"
    elif leader_retention >= 0.8 and mean_overlap >= 2 / 3:
        status = "advisory"
    else:
        status = "unstable"
    warnings = []
    if not baseline:
        warnings.append("No reviewable candidates exist, so ranking stability is not meaningful.")
    if status != "stable":
        warnings.append(
            "Small weight changes affect the leading recommendation or decision status; creator "
            "review is required."
        )
    report_id = "market-stability-" + _hash_parts(
        fixture.replay_id,
        f"{perturbation_fraction:.4f}",
        *(item.scenario_id + ":" + (item.leader_bundle_id or "none") for item in scenarios),
    )[:24]
    return MarketStabilityReport(
        report_id=report_id,
        channel_id=fixture.channel_id,
        decision_id=fixture.decision_id,
        weight_profile_id=fixture.weight_profile_id,
        perturbation_fraction=perturbation_fraction,
        status=status,
        leader_retention_rate=round(leader_retention, 4),
        decision_status_retention_rate=round(status_retention, 4),
        mean_top_three_overlap=round(mean_overlap, 4),
        maximum_rank_shift=maximum_shift,
        scenarios=tuple(scenarios),
        generated_at=generated,
        analysis_version=MARKET_STABILITY_VERSION,
        warnings=tuple(warnings),
    )


def build_market_pilot_outcome(
    artifact: MarketOpportunityDecisionArtifact,
    queue: NextVideoQueue,
    snapshots: tuple[VideoPerformanceSnapshot, ...],
    *,
    opportunity_id: str,
    video_id: str,
    primary_metric: str,
    snapshot_id: str | None = None,
    material_delta: float = 0.10,
    recorded_at: str | None = None,
) -> MarketPilotOutcome:
    """Compare one explicitly selected market episode with a same-window baseline."""

    if primary_metric not in SUPPORTED_OUTCOME_METRICS:
        raise MarketValidationError(f"Unsupported market outcome metric: {primary_metric!r}")
    if not 0.0 < material_delta <= 1.0:
        raise MarketValidationError("material outcome delta must be greater than 0 and at most 1")
    if queue.selected_opportunity_id != opportunity_id:
        raise MarketValidationError("Market pilot outcomes require the explicitly selected opportunity.")
    if queue.metadata.get("market_decision_id") != artifact.decision.decision_id:
        raise MarketValidationError("The selected queue does not belong to the current market decision.")
    assessment = next(
        (item for item in artifact.assessments if item.opportunity_id == opportunity_id),
        None,
    )
    if assessment is None or assessment.eligibility == "rejected":
        raise MarketValidationError("The selected market opportunity is absent or rejected.")
    matching = tuple(
        item
        for item in snapshots
        if item.video_id == video_id and (snapshot_id is None or item.snapshot_id == snapshot_id)
    )
    if not matching:
        raise MarketValidationError("No imported performance snapshot matches the pilot video.")
    target = max(matching, key=lambda item: (item.captured_at, item.snapshot_id))
    if target.channel_id != artifact.decision.channel_id:
        raise MarketValidationError("The pilot snapshot belongs to another channel.")
    baseline = build_performance_baseline(snapshots, target=target)
    if baseline is None:
        raise MarketValidationError(
            "No comparable same-window baseline exists for this pilot snapshot."
        )
    observed = getattr(target, primary_metric)
    baseline_value = baseline.metrics.get(primary_metric)
    if observed is None or baseline_value is None or baseline_value == 0:
        raise MarketValidationError(
            f"Metric {primary_metric!r} is missing from the pilot or its baseline."
        )
    delta = (float(observed) - baseline_value) / baseline_value
    if delta >= material_delta:
        verdict = "above_baseline"
    elif delta <= -material_delta:
        verdict = "below_baseline"
    else:
        verdict = "inconclusive"
    weights = _decision_weights(artifact)
    weight_profile_id = _weight_profile_id(artifact.analysis_version, weights)
    recorded = _timestamp(recorded_at)
    outcome_id = "market-outcome-" + _hash_parts(
        artifact.decision.decision_id,
        opportunity_id,
        target.snapshot_id,
        primary_metric,
        weight_profile_id,
    )[:24]
    return MarketPilotOutcome(
        outcome_id=outcome_id,
        channel_id=artifact.decision.channel_id,
        decision_id=artifact.decision.decision_id,
        opportunity_id=opportunity_id,
        bundle_id=assessment.bundle_id,
        video_id=video_id,
        snapshot_id=target.snapshot_id,
        observation_window=target.observation_window,
        primary_metric=primary_metric,
        observed_value=float(observed),
        baseline_value=baseline_value,
        baseline_sample_size=baseline.sample_size,
        baseline_video_ids=baseline.video_ids,
        relative_delta=round(delta, 6),
        verdict=verdict,
        confidence_at_decision=assessment.confidence,
        rank_at_decision=assessment.rank,
        was_engine_winner=artifact.decision.winner_bundle_id == assessment.bundle_id,
        decision_analysis_version=artifact.analysis_version,
        weight_profile_id=weight_profile_id,
        recorded_at=recorded,
    )


def build_market_calibration_report(
    outcomes: Iterable[MarketPilotOutcome],
    *,
    generated_at: str | None = None,
    minimum_resolved_outcomes: int = 5,
    minimum_channel_count: int = 2,
) -> MarketCalibrationReport:
    """Evaluate confidence accuracy without tuning or promoting any weights."""

    if minimum_resolved_outcomes < 2 or minimum_channel_count < 1:
        raise MarketValidationError("calibration sample gates are invalid")
    generated = _timestamp(generated_at)
    unique = {item.outcome_id: item for item in outcomes}
    ordered = tuple(sorted(unique.values(), key=lambda item: item.outcome_id))
    resolved = tuple(item for item in ordered if item.verdict != "inconclusive")
    channels = {item.channel_id for item in resolved}
    bands = tuple(
        _calibration_band(band_id, lower, upper, resolved)
        for band_id, lower, upper in (
            ("low", 0.0, 0.55),
            ("medium", 0.55, 0.75),
            ("high", 0.75, 1.000001),
        )
    )
    brier = _brier_score(resolved)
    versions = tuple(
        _calibration_version(version, weight_profile, items)
        for (version, weight_profile), items in _group_outcomes(resolved).items()
    )
    warnings = []
    if len(resolved) < minimum_resolved_outcomes:
        warnings.append(
            f"At least {minimum_resolved_outcomes} resolved outcomes are required before "
            "confidence evaluation."
        )
    if len(channels) < minimum_channel_count:
        warnings.append(
            f"At least {minimum_channel_count} channels are required to avoid tuning to one "
            "channel."
        )
    if len(resolved) < minimum_resolved_outcomes or len(channels) < minimum_channel_count:
        status = "insufficient_evidence"
        action = "Collect more comparable controlled pilots; keep the current weights unchanged."
    elif len(resolved) >= 10 and len(channels) >= 3 and brier is not None and brier <= 0.20:
        status = "calibrated"
        action = "Confidence is provisionally calibrated; continue monitoring without auto-tuning."
    else:
        status = "advisory"
        action = (
            "Review version-level errors and collect more cross-channel pilots before proposing "
            "a weight change."
        )
    report_id = "market-calibration-" + _hash_parts(
        generated,
        *(item.outcome_id for item in ordered),
        str(minimum_resolved_outcomes),
        str(minimum_channel_count),
    )[:24]
    return MarketCalibrationReport(
        report_id=report_id,
        status=status,
        generated_at=generated,
        total_outcomes=len(ordered),
        resolved_outcomes=len(resolved),
        channel_count=len(channels),
        minimum_resolved_outcomes=minimum_resolved_outcomes,
        minimum_channel_count=minimum_channel_count,
        bands=bands,
        versions=versions,
        brier_score=round(brier, 6) if brier is not None else None,
        recommended_action=action,
        warnings=tuple(warnings),
        analysis_version=MARKET_CALIBRATION_VERSION,
    )


def build_market_validation_report(
    fixture: MarketDecisionReplayFixture,
    stability: MarketStabilityReport,
    calibration: MarketCalibrationReport,
    *,
    generated_at: str | None = None,
) -> MarketValidationReport:
    if fixture.decision_id != stability.decision_id:
        raise MarketValidationError("Replay and stability reports reference different decisions.")
    generated = _timestamp(generated_at)
    report_id = "market-validation-" + _hash_parts(
        fixture.replay_id,
        stability.report_id,
        calibration.report_id,
    )[:24]
    return MarketValidationReport(
        report_id=report_id,
        channel_id=fixture.channel_id,
        replay=fixture,
        stability=stability,
        calibration=calibration,
        generated_at=generated,
    )


def _validate_replay_sources(
    artifact: MarketOpportunityDecisionArtifact,
    evidence_map: MarketEvidenceMap,
    signal_set: MarketSignalSet,
) -> None:
    channel_id = artifact.decision.channel_id
    if evidence_map.channel_id != channel_id or signal_set.channel_id != channel_id:
        raise MarketValidationError("Replay sources belong to different channels.")
    if artifact.evidence_map_id != evidence_map.evidence_map_id:
        raise MarketValidationError("The decision references another evidence map.")
    if artifact.signal_set_id != signal_set.signal_set_id:
        raise MarketValidationError("The decision references another signal set.")
    if signal_set.evidence_map_id != evidence_map.evidence_map_id:
        raise MarketValidationError("The signal set references another evidence map.")
    if (
        artifact.youtube_derived_metrics_approval_id
        != signal_set.youtube_derived_metrics_approval_id
    ):
        raise MarketValidationError("Replay approval provenance does not match.")


def _decision_weights(artifact: MarketOpportunityDecisionArtifact) -> dict[str, float]:
    raw = artifact.metadata.get("decision_weights")
    if not isinstance(raw, dict) or not raw:
        raise MarketValidationError("The market decision does not record its decision weights.")
    weights = {}
    for key, value in raw.items():
        if (
            not isinstance(key, str)
            or not isinstance(value, (int, float))
            or isinstance(value, bool)
            or value <= 0
        ):
            raise MarketValidationError("Decision weights must be positive numeric values.")
        weights[key] = float(value)
    return dict(sorted(weights.items()))


def _rank_candidates(
    candidates: tuple[MarketReplayCandidate, ...],
    weights: dict[str, float],
) -> tuple[tuple[MarketReplayCandidate, float], ...]:
    scored = []
    for item in candidates:
        known = {key: value for key, value in item.component_scores.items() if key in weights}
        known_weight = sum(weights[key] for key in known)
        base = (
            sum(known[key] * weights[key] for key in known) / known_weight
            if known_weight
            else 0.0
        )
        score = max(0.0, min(1.0, base - sum(item.penalties.values())))
        scored.append((item, round(score, 6)))
    return tuple(
        sorted(
            (item for item in scored if item[0].eligibility != "rejected"),
            key=lambda pair: (-pair[1], pair[0].opportunity_id),
        )
    )


def _scenario_decision_status(
    fixture: MarketDecisionReplayFixture,
    ranked: tuple[tuple[MarketReplayCandidate, float], ...],
) -> str:
    if not ranked:
        return "insufficient_evidence"
    eligible = tuple(item for item in ranked if item[0].eligibility == "eligible")
    top, top_score = ranked[0]
    next_score = ranked[1][1] if len(ranked) > 1 else top_score
    minimum_confidence = fixture.minimum_confidence
    minimum_margin = fixture.minimum_recommendation_margin
    if (
        len(eligible) >= 3
        and top.eligibility == "eligible"
        and top.confidence >= minimum_confidence
        and top_score - next_score >= minimum_margin
    ):
        return "recommended"
    return "manual_review"


def _metadata_float(
    artifact: MarketOpportunityDecisionArtifact,
    field_name: str,
    default: float,
) -> float:
    value = artifact.metadata.get(field_name, default)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise MarketValidationError(f"Decision metadata {field_name!r} must be numeric.")
    return float(value)


def _rank_shifts(baseline: tuple[str, ...], candidate: tuple[str, ...]) -> tuple[int, ...]:
    positions = {bundle_id: index for index, bundle_id in enumerate(candidate)}
    return tuple(
        abs(index - positions[bundle_id])
        for index, bundle_id in enumerate(baseline)
        if bundle_id in positions
    )


def _overlap(left: tuple[str, ...], right: tuple[str, ...]) -> float:
    denominator = max(1, min(3, len(left)))
    return len(set(left) & set(right)) / denominator


def _calibration_band(
    band_id: str,
    lower: float,
    upper: float,
    outcomes: tuple[MarketPilotOutcome, ...],
) -> MarketCalibrationBand:
    matches = tuple(item for item in outcomes if lower <= item.confidence_at_decision < upper)
    successes = sum(item.verdict == "above_baseline" for item in matches)
    return MarketCalibrationBand(
        band_id=band_id,
        lower_bound=lower,
        upper_bound=min(1.0, upper),
        sample_size=len(matches),
        mean_confidence=(round(mean(item.confidence_at_decision for item in matches), 6) if matches else None),
        empirical_success_rate=(round(successes / len(matches), 6) if matches else None),
    )


def _group_outcomes(
    outcomes: tuple[MarketPilotOutcome, ...],
) -> dict[tuple[str, str], tuple[MarketPilotOutcome, ...]]:
    grouped: dict[tuple[str, str], list[MarketPilotOutcome]] = {}
    for item in outcomes:
        grouped.setdefault(
            (item.decision_analysis_version, item.weight_profile_id), []
        ).append(item)
    return {
        key: tuple(sorted(items, key=lambda item: item.outcome_id))
        for key, items in sorted(grouped.items())
    }


def _calibration_version(
    decision_version: str,
    weight_profile_id: str,
    outcomes: tuple[MarketPilotOutcome, ...],
) -> MarketCalibrationVersion:
    successes = sum(item.verdict == "above_baseline" for item in outcomes)
    return MarketCalibrationVersion(
        decision_analysis_version=decision_version,
        weight_profile_id=weight_profile_id,
        sample_size=len(outcomes),
        channel_count=len({item.channel_id for item in outcomes}),
        empirical_success_rate=round(successes / len(outcomes), 6) if outcomes else None,
        brier_score=(round(_brier_score(outcomes), 6) if outcomes else None),
    )


def _brier_score(outcomes: tuple[MarketPilotOutcome, ...]) -> float | None:
    if not outcomes:
        return None
    return mean(
        (item.confidence_at_decision - (1.0 if item.verdict == "above_baseline" else 0.0))
        ** 2
        for item in outcomes
    )


def _weight_profile_id(analysis_version: str, weights: dict[str, float]) -> str:
    return "market-weights-" + _hash_parts(
        analysis_version,
        *(f"{key}:{weights[key]:.8f}" for key in sorted(weights)),
    )[:20]


def _digest(value: Any) -> str:
    payload = json.dumps(
        asdict(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _hash_parts(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _rate(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 1.0


def _timestamp(value: str | None) -> str:
    if value is None:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise MarketValidationError("market validation timestamps must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
