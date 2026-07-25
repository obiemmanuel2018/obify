from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, replace
from statistics import median
from typing import Any, Iterable

from obify.domain import NextVideoQueue, TopicOpportunity, VideoPerformanceSnapshot
from obify.intelligence.strategy.opportunity_scoring import topic_similarity


OWNER_PERFORMANCE_FORMULA_VERSION = "1.0.0"
OWNER_PERFORMANCE_MAX_WEIGHT = 0.15
OWNER_PERFORMANCE_MIN_VIDEOS = 3
_MAX_SUPPORTING_VIDEOS = 5
_TOPIC_SIMILARITY_THRESHOLD = 0.2


@dataclass(frozen=True)
class OwnerVideoPerformance:
    snapshot_id: str
    video_id: str
    title: str
    performance_index: float
    metric_indices: dict[str, float]
    metric_coverage: float


@dataclass(frozen=True)
class OwnerPerformanceProfile:
    profile_id: str
    status: str
    observation_window: str
    captured_at: str
    videos: tuple[OwnerVideoPerformance, ...]
    baseline_metrics: dict[str, float]
    source_snapshot_ids: tuple[str, ...]
    confidence: float
    geography_snapshot_id: str | None = None
    top_countries: tuple[tuple[str, float], ...] = ()
    unknowns: tuple[str, ...] = ()
    formula_version: str = OWNER_PERFORMANCE_FORMULA_VERSION


@dataclass(frozen=True)
class OwnerOpportunityPerformanceAssessment:
    status: str
    fit_score: float | None
    evidence_confidence: float
    supporting_snapshot_ids: tuple[str, ...]
    supporting_video_titles: tuple[str, ...]
    geography_alignment: float | None
    explanation: str
    unknowns: tuple[str, ...] = ()


def build_owner_performance_profile(
    snapshots: Iterable[VideoPerformanceSnapshot],
    *,
    geography: Any | None = None,
) -> OwnerPerformanceProfile:
    """Build one comparable, latest owner-performance cohort without mixing windows."""

    cohort = _latest_cohort(tuple(snapshots))
    if not cohort:
        return _empty_profile("unavailable", "No synchronized owner video metrics are available.")

    baseline_metrics = _baseline_metrics(cohort)
    videos = tuple(_video_performance(item, baseline_metrics) for item in cohort)
    average_coverage = sum(item.metric_coverage for item in videos) / len(videos)
    source_quality = 1.0 if all(
        item.source_type == "youtube_analytics_api" for item in cohort
    ) else 0.75
    confidence = _unit(
        min(1.0, len(videos) / 8.0) * 0.5
        + average_coverage * 0.3
        + source_quality * 0.2
    )
    status = "ready" if len(videos) >= OWNER_PERFORMANCE_MIN_VIDEOS else "insufficient"
    unknowns = () if status == "ready" else (
        f"At least {OWNER_PERFORMANCE_MIN_VIDEOS} comparable uploads are required; "
        f"{len(videos)} are available.",
    )
    geography_id, top_countries = _geography_summary(
        geography,
        observation_window=cohort[0].observation_window,
    )
    material = {
        "formula_version": OWNER_PERFORMANCE_FORMULA_VERSION,
        "snapshot_ids": sorted(item.snapshot_id for item in cohort),
        "geography_snapshot_id": geography_id,
    }
    profile_id = "owner-profile-" + hashlib.sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:20]
    return OwnerPerformanceProfile(
        profile_id=profile_id,
        status=status,
        observation_window=cohort[0].observation_window,
        captured_at=max(item.captured_at for item in cohort),
        videos=videos,
        baseline_metrics=baseline_metrics,
        source_snapshot_ids=tuple(sorted(item.snapshot_id for item in cohort)),
        confidence=round(confidence, 4),
        geography_snapshot_id=geography_id,
        top_countries=top_countries,
        unknowns=unknowns,
    )


def assess_owner_performance(
    opportunity: TopicOpportunity,
    profile: OwnerPerformanceProfile,
) -> OwnerOpportunityPerformanceAssessment:
    if profile.status != "ready":
        explanation = (
            "Owner analytics are not available yet."
            if profile.status == "unavailable"
            else "Owner analytics need at least three comparable uploads before influencing rank."
        )
        return OwnerOpportunityPerformanceAssessment(
            status=profile.status,
            fit_score=None,
            evidence_confidence=profile.confidence,
            supporting_snapshot_ids=(),
            supporting_video_titles=(),
            geography_alignment=None,
            explanation=explanation,
            unknowns=profile.unknowns,
        )

    text = " ".join(
        (
            opportunity.topic,
            opportunity.angle,
            opportunity.audience_question,
            opportunity.viewer_tension,
            opportunity.viewer_promise,
        )
    )
    related = sorted(
        (
            (video, _topic_relevance(text, video.title))
            for video in profile.videos
            if video.title
        ),
        key=lambda item: (-item[1], item[0].snapshot_id),
    )
    related = tuple(
        item for item in related if item[1] >= _TOPIC_SIMILARITY_THRESHOLD
    )[:_MAX_SUPPORTING_VIDEOS]
    if not related:
        return OwnerOpportunityPerformanceAssessment(
            status="no_match",
            fit_score=None,
            evidence_confidence=round(profile.confidence * 0.35, 4),
            supporting_snapshot_ids=(),
            supporting_video_titles=(),
            geography_alignment=_geography_alignment(text, profile.top_countries),
            explanation="No sufficiently similar past upload exists, so owner analytics do not move this rank.",
            unknowns=("No title-similar owner upload was found.",),
        )

    similarity_total = sum(similarity for _video, similarity in related)
    performance_fit = sum(
        video.performance_index * similarity for video, similarity in related
    ) / similarity_total
    geography_alignment = _geography_alignment(text, profile.top_countries)
    fit_score = performance_fit
    if geography_alignment is not None:
        fit_score = performance_fit * 0.9 + geography_alignment * 0.1
    support_factor = min(1.0, len(related) / 2.0)
    similarity_factor = min(1.0, max(similarity for _video, similarity in related) / 0.45)
    confidence = profile.confidence * support_factor * (0.5 + 0.5 * similarity_factor)
    if len(related) == 1:
        confidence = min(confidence, 0.49)
    titles = tuple(video.title for video, _similarity in related)
    direction = "above" if fit_score >= 0.55 else "below" if fit_score < 0.45 else "near"
    explanation = (
        f"Similar uploads performed {direction} this channel's typical level across "
        f"{len(related)} comparable video{'s' if len(related) != 1 else ''}."
    )
    if geography_alignment is not None:
        explanation += " Audience-country alignment is included as a small supporting signal."
    return OwnerOpportunityPerformanceAssessment(
        status="applied",
        fit_score=round(_unit(fit_score), 4),
        evidence_confidence=round(_unit(confidence), 4),
        supporting_snapshot_ids=tuple(video.snapshot_id for video, _similarity in related),
        supporting_video_titles=titles,
        geography_alignment=(
            round(geography_alignment, 4) if geography_alignment is not None else None
        ),
        explanation=explanation,
    )


def apply_owner_performance_to_queue(
    queue: NextVideoQueue,
    profile: OwnerPerformanceProfile,
    *,
    shortlist_size: int,
) -> NextVideoQueue:
    """Apply a bounded owner-history adjustment and preserve explicit selection."""

    assessed: list[TopicOpportunity] = []
    for opportunity in queue.opportunities:
        assessment = assess_owner_performance(opportunity, profile)
        score = opportunity.overall_score
        adjusted_score = score
        if (
            assessment.status == "applied"
            and assessment.fit_score is not None
            and score is not None
            and opportunity.status != "rejected"
        ):
            effective_weight = OWNER_PERFORMANCE_MAX_WEIGHT * assessment.evidence_confidence
            adjusted_score = _unit(score * (1.0 - effective_weight) + assessment.fit_score * effective_weight)
        metadata = {
            **opportunity.metadata,
            "owner_performance": asdict(assessment),
            "pre_owner_performance_score": score,
        }
        scores = dict(opportunity.scores)
        if assessment.fit_score is not None:
            scores["owner_performance_fit"] = assessment.fit_score
        assessed.append(
            replace(
                opportunity,
                scores=scores,
                overall_score=(round(adjusted_score, 4) if adjusted_score is not None else None),
                metadata=metadata,
            )
        )

    assessed.sort(
        key=lambda item: (
            item.status == "rejected",
            -(item.overall_score or 0.0),
            item.opportunity_id,
        )
    )
    selected_id = queue.selected_opportunity_id
    eligible_ids = [
        item.opportunity_id
        for item in assessed
        if item.status != "rejected"
        and item.opportunity_id != selected_id
        and item.metadata.get("decision_eligibility") != "rejected"
    ][:shortlist_size]
    finalized = tuple(
        replace(
            item,
            status=(
                "selected"
                if item.opportunity_id == selected_id
                else "shortlisted"
                if item.opportunity_id in eligible_ids
                else "rejected"
                if item.status == "rejected"
                else "candidate"
            ),
            metadata={**item.metadata, "rank": index},
        )
        for index, item in enumerate(assessed, start=1)
    )
    applied_count = sum(
        item.metadata.get("owner_performance", {}).get("status") == "applied"
        for item in finalized
    )
    return replace(
        queue,
        opportunities=finalized,
        metadata={
            **queue.metadata,
            "owner_performance_status": (
                "applied" if applied_count else profile.status
            ),
            "owner_performance_profile_id": profile.profile_id,
            "owner_performance_formula_version": profile.formula_version,
            "owner_performance_observation_window": profile.observation_window,
            "owner_performance_video_count": len(profile.videos),
            "owner_performance_confidence": profile.confidence,
            "owner_performance_snapshot_ids": profile.source_snapshot_ids,
            "owner_performance_geography_snapshot_id": profile.geography_snapshot_id,
            "owner_performance_max_weight": OWNER_PERFORMANCE_MAX_WEIGHT,
            "owner_performance_applied_count": applied_count,
        },
    )


def _latest_cohort(
    snapshots: tuple[VideoPerformanceSnapshot, ...],
) -> tuple[VideoPerformanceSnapshot, ...]:
    groups: dict[tuple[str, str], dict[str, VideoPerformanceSnapshot]] = {}
    for snapshot in snapshots:
        if snapshot.observation_window == "unknown" or not snapshot.video_id:
            continue
        if not _has_performance_metric(snapshot):
            continue
        cohort_id = str(snapshot.metadata.get("sync_id") or "").strip()
        if not cohort_id:
            cohort_id = "|".join((snapshot.captured_at, snapshot.source_artifact_path))
        group = groups.setdefault((cohort_id, snapshot.observation_window), {})
        current = group.get(snapshot.video_id)
        if current is None or (snapshot.captured_at, snapshot.snapshot_id) > (
            current.captured_at,
            current.snapshot_id,
        ):
            group[snapshot.video_id] = snapshot
    if not groups:
        return ()
    selected = max(
        groups.values(),
        key=lambda group: (
            max(item.captured_at for item in group.values()),
            len(group),
            min(item.snapshot_id for item in group.values()),
        ),
    )
    return tuple(sorted(selected.values(), key=lambda item: (item.video_id, item.snapshot_id)))


def _baseline_metrics(cohort: tuple[VideoPerformanceSnapshot, ...]) -> dict[str, float]:
    metrics: dict[str, float] = {}
    for name in ("views", "watch_time_hours", "average_percentage_viewed"):
        values = [float(value) for item in cohort if (value := getattr(item, name)) is not None]
        if values:
            metrics[name] = float(median(values))
    for name, getter in (
        ("subscriber_rate", _subscriber_rate),
        ("engagement_rate", _engagement_rate),
    ):
        values = [value for item in cohort if (value := getter(item)) is not None]
        if values:
            metrics[name] = float(median(values))
    return metrics


def _video_performance(
    snapshot: VideoPerformanceSnapshot,
    baselines: dict[str, float],
) -> OwnerVideoPerformance:
    values = {
        "views": float(snapshot.views) if snapshot.views is not None else None,
        "watch_time_hours": (
            float(snapshot.watch_time_hours) if snapshot.watch_time_hours is not None else None
        ),
        "average_percentage_viewed": (
            float(snapshot.average_percentage_viewed)
            if snapshot.average_percentage_viewed is not None
            else None
        ),
        "subscriber_rate": _subscriber_rate(snapshot),
        "engagement_rate": _engagement_rate(snapshot),
    }
    weights = {
        "views": 0.25,
        "watch_time_hours": 0.15,
        "average_percentage_viewed": 0.30,
        "subscriber_rate": 0.15,
        "engagement_rate": 0.15,
    }
    indices = {
        name: _relative_index(value, baselines[name])
        for name, value in values.items()
        if value is not None and name in baselines
    }
    known_weight = sum(weights[name] for name in indices)
    performance_index = (
        sum(indices[name] * weights[name] for name in indices) / known_weight
        if known_weight
        else 0.5
    )
    return OwnerVideoPerformance(
        snapshot_id=snapshot.snapshot_id,
        video_id=snapshot.video_id,
        title=snapshot.title,
        performance_index=round(_unit(performance_index), 4),
        metric_indices={name: round(value, 4) for name, value in indices.items()},
        metric_coverage=round(known_weight, 4),
    )


def _subscriber_rate(snapshot: VideoPerformanceSnapshot) -> float | None:
    if snapshot.subscribers_gained is None or not snapshot.views:
        return None
    lost = snapshot.metadata.get("subscribers_lost")
    net = snapshot.subscribers_gained - (int(lost) if lost is not None else 0)
    return max(0, net) / snapshot.views * 1000.0


def _engagement_rate(snapshot: VideoPerformanceSnapshot) -> float | None:
    if not snapshot.views:
        return None
    values = [snapshot.metadata.get(name) for name in ("likes", "comments", "shares")]
    known = [float(value) for value in values if value is not None]
    return sum(known) / snapshot.views if known else None


def _relative_index(value: float, baseline: float) -> float:
    epsilon = 1e-9 if abs(value) < 1 and abs(baseline) < 1 else 1.0
    ratio = max(0.0, value + epsilon) / max(epsilon, baseline + epsilon)
    return _unit(ratio / (1.0 + ratio))


def _geography_summary(
    geography: Any | None,
    *,
    observation_window: str,
) -> tuple[str | None, tuple[tuple[str, float], ...]]:
    if geography is None or getattr(geography, "observation_window", None) != observation_window:
        return None, ()
    countries = tuple(
        sorted(
            (
                (str(item.country_code).upper(), float(item.view_share))
                for item in getattr(geography, "countries", ())
                if item.view_share is not None
            ),
            key=lambda item: (-item[1], item[0]),
        )[:5]
    )
    return str(getattr(geography, "snapshot_id", "")) or None, countries


_COUNTRY_ALIASES = {
    "US": ("united states", "usa", "us", "u s", "american", "america"),
    "GB": ("united kingdom", "uk", "u k", "britain", "british"),
    "CA": ("canada", "canadian"),
    "AU": ("australia", "australian"),
    "NG": ("nigeria", "nigerian"),
    "DE": ("germany", "german"),
    "FR": ("france", "french"),
}


def _geography_alignment(text: str, countries: tuple[tuple[str, float], ...]) -> float | None:
    if not countries:
        return None
    normalized = " " + " ".join(text.casefold().replace("-", " ").split()) + " "
    mentioned = {
        code
        for code, aliases in _COUNTRY_ALIASES.items()
        if any(f" {alias} " in normalized for alias in aliases)
    }
    if not mentioned:
        return None
    shares = dict(countries)
    matching_share = max((shares.get(code, 0.0) for code in mentioned), default=0.0)
    return _unit(0.3 + min(0.7, matching_share * 2.0)) if matching_share else 0.3


_TOPIC_STOP_WORDS = {
    "about",
    "after",
    "avoid",
    "common",
    "explain",
    "help",
    "know",
    "need",
    "people",
    "show",
    "their",
    "this",
    "viewer",
    "viewers",
    "what",
    "when",
    "with",
}


def _topic_relevance(left: str, right: str) -> float:
    left_tokens = {
        item
        for item in re.findall(r"[a-z0-9]+", left.casefold())
        if len(item) >= 3 and item not in _TOPIC_STOP_WORDS
    }
    right_tokens = {
        item
        for item in re.findall(r"[a-z0-9]+", right.casefold())
        if len(item) >= 3 and item not in _TOPIC_STOP_WORDS
    }
    overlap = left_tokens & right_tokens
    if not overlap:
        return 0.0
    coverage = len(overlap) / min(len(left_tokens), len(right_tokens))
    return _unit(coverage * 0.65 + topic_similarity(left, right) * 0.35)


def _has_performance_metric(snapshot: VideoPerformanceSnapshot) -> bool:
    return any(
        value is not None
        for value in (
            snapshot.views,
            snapshot.watch_time_hours,
            snapshot.average_percentage_viewed,
            snapshot.subscribers_gained,
        )
    )


def _empty_profile(status: str, unknown: str) -> OwnerPerformanceProfile:
    material = f"{OWNER_PERFORMANCE_FORMULA_VERSION}:{status}"
    return OwnerPerformanceProfile(
        profile_id="owner-profile-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:20],
        status=status,
        observation_window="unknown",
        captured_at="",
        videos=(),
        baseline_metrics={},
        source_snapshot_ids=(),
        confidence=0.0,
        unknowns=(unknown,),
    )


def _unit(value: float) -> float:
    return max(0.0, min(1.0, value))
