from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
from typing import Any, cast

import yaml

from obify.domain import (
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
    StrategyLesson,
    StrategyLessonCategory,
    VariantKind,
)
from obify.intelligence.shared.io_safety import (
    MAX_EXPERIMENTS,
    IntelligenceResourceLimitError,
    enforce_count_limit,
    read_bounded_text,
)
from obify.intelligence.channel.learning_store import (
    StrategyLessonCollection,
    load_strategy_lessons,
    write_strategy_lessons,
)
from obify.intelligence.channel.performance import (
    build_performance_baseline,
    load_performance_snapshots,
)
from obify.storage import ChannelRef


EXPERIMENT_CATEGORIES = {"topic", "packaging", "retention", "audience", "format", "cadence"}
EXPERIMENT_METRICS = {
    "impressions_ctr",
    "views",
    "watch_time_hours",
    "average_view_duration_sec",
    "average_percentage_viewed",
    "subscribers_gained",
}
VARIANT_KINDS = {"title", "thumbnail", "hook", "format"}
EXPERIMENT_STATUSES = {"planned", "running", "concluded", "cancelled"}
VERDICTS = {"supported", "contradicted", "inconclusive"}


class ExperimentError(ValueError):
    """Raised when an experiment or learning lifecycle operation is invalid."""


def create_experiment(
    channel: ChannelRef,
    *,
    hypothesis: str,
    category: StrategyLessonCategory,
    primary_metric: str,
    video_id: str,
    variants: tuple[CreativeVariant, ...],
    pattern_key: str | None = None,
    expected_direction: ExperimentDirection = "increase",
    linked_lesson_id: str | None = None,
    created_at: str | None = None,
    baseline_video_ids: tuple[str, ...] = (),
    metadata: dict[str, Any] | None = None,
) -> CreativeExperiment:
    statement = _required_text(hypothesis, "hypothesis")
    video = _required_text(video_id, "video_id")
    if category not in EXPERIMENT_CATEGORIES:
        raise ExperimentError(f"Unsupported experiment category: {category!r}.")
    if primary_metric not in EXPERIMENT_METRICS:
        raise ExperimentError(f"Unsupported experiment metric: {primary_metric!r}.")
    if expected_direction not in {"increase", "decrease"}:
        raise ExperimentError("expected_direction must be increase or decrease.")
    _validate_variants(variants)
    linked = (linked_lesson_id or "").strip()
    if linked:
        lessons = load_strategy_lessons(channel)
        if lessons is None or linked not in {item.lesson_id for item in lessons.lessons}:
            raise ExperimentError(f"Unknown linked lesson {linked!r}.")
    created = _iso_date(created_at)
    key = _slug(pattern_key or statement)
    identity = {
        "channel_id": channel.channel_id,
        "hypothesis": statement,
        "category": category,
        "primary_metric": primary_metric,
        "video_id": video,
        "pattern_key": key,
        "expected_direction": expected_direction,
        "variants": [asdict(item) for item in variants],
        "linked_lesson_id": linked,
        "baseline_video_ids": tuple(sorted(set(baseline_video_ids))),
    }
    digest = _digest(identity)[:14]
    experiment = CreativeExperiment(
        experiment_id=f"experiment-{_slug(video)[:40]}-{digest}",
        channel_id=channel.channel_id,
        hypothesis=statement,
        category=category,
        primary_metric=primary_metric,
        video_id=video,
        pattern_key=key,
        expected_direction=expected_direction,
        variants=variants,
        linked_lesson_id=linked,
        created_at=created,
        status="running",
        metadata={
            **dict(metadata or {}),
            "baseline_video_ids": sorted(set(baseline_video_ids)),
        },
    )
    current = load_experiments(channel)
    existing = {item.experiment_id: item for item in current.experiments} if current else {}
    comparable_patterns = tuple(
        item for item in existing.values() if item.pattern_key == experiment.pattern_key
    )
    for comparable in comparable_patterns:
        if (
            comparable.category != experiment.category
            or comparable.primary_metric != experiment.primary_metric
            or comparable.expected_direction != experiment.expected_direction
            or comparable.hypothesis.casefold() != experiment.hypothesis.casefold()
        ):
            raise ExperimentError(
                f"Pattern {experiment.pattern_key!r} must keep one hypothesis, category, metric, and direction."
            )
    prior = existing.get(experiment.experiment_id)
    if prior is not None:
        comparable_prior = replace(prior, status="running", concluded_at="", outcome=None)
        if comparable_prior != experiment:
            raise ExperimentError(f"Experiment ID collision: {experiment.experiment_id}.")
        return prior
    existing[experiment.experiment_id] = experiment
    write_experiments(
        channel,
        ExperimentCollection(
            channel_id=channel.channel_id,
            experiments=tuple(sorted(existing.values(), key=lambda item: item.experiment_id)),
        ),
        expected_version=current.document_version if current else 0,
    )
    return experiment


def conclude_experiment(
    channel: ChannelRef,
    experiment_id: str,
    *,
    snapshot_id: str | None = None,
    concluded_at: str | None = None,
) -> tuple[CreativeExperiment, LearningReport]:
    current = load_experiments(channel)
    if current is None:
        raise ExperimentError(f"No experiment registry exists at {channel.experiments_path}.")
    experiment = next(
        (item for item in current.experiments if item.experiment_id == experiment_id), None
    )
    if experiment is None:
        raise ExperimentError(f"Unknown experiment {experiment_id!r}.")
    if experiment.status == "cancelled":
        raise ExperimentError("A cancelled experiment cannot be concluded.")
    snapshots = load_performance_snapshots(channel)
    matching = tuple(item for item in snapshots if item.video_id == experiment.video_id)
    if snapshot_id:
        snapshot = next((item for item in matching if item.snapshot_id == snapshot_id), None)
    else:
        snapshot = max(matching, key=lambda item: item.captured_at, default=None)
    if snapshot is None:
        raise ExperimentError(
            f"No performance snapshot found for experiment video {experiment.video_id!r}."
        )
    configured_baselines = tuple(experiment.metadata.get("baseline_video_ids") or ())
    baseline_snapshots = (
        tuple(item for item in snapshots if item.video_id in set(configured_baselines))
        if configured_baselines
        else snapshots
    )
    baseline = build_performance_baseline(baseline_snapshots, target=snapshot)
    if baseline is None:
        raise ExperimentError(
            "No relevant baseline exists; import another video with the same observation window."
        )
    observed = getattr(snapshot, experiment.primary_metric)
    baseline_value = baseline.metrics.get(experiment.primary_metric)
    if observed is None or baseline_value is None or baseline_value == 0:
        raise ExperimentError(
            f"Metric {experiment.primary_metric!r} is unavailable in the target or baseline."
        )
    relative_delta = (float(observed) - baseline_value) / baseline_value
    expected_effect = (
        relative_delta if experiment.expected_direction == "increase" else -relative_delta
    )
    verdict: ExperimentVerdict = (
        "supported"
        if expected_effect >= 0.1
        else "contradicted"
        if expected_effect <= -0.1
        else "inconclusive"
    )
    evidence_confidence = min(
        0.85,
        0.3 + min(baseline.sample_size, 5) * 0.06 + min(abs(expected_effect), 0.5) * 0.4,
    )
    evaluated = _iso_date(concluded_at)
    outcome = ExperimentOutcome(
        snapshot_id=snapshot.snapshot_id,
        observation_window=snapshot.observation_window,
        primary_metric=experiment.primary_metric,
        observed_value=float(observed),
        baseline_value=baseline_value,
        baseline_sample_size=baseline.sample_size,
        baseline_video_ids=baseline.video_ids,
        relative_delta=round(relative_delta, 6),
        expected_effect=round(expected_effect, 6),
        verdict=verdict,
        evidence_confidence=round(evidence_confidence, 4),
        evaluated_at=evaluated,
    )
    concluded = replace(
        experiment,
        outcome=outcome,
        status="concluded",
        concluded_at=evaluated,
    )
    if experiment.status == "concluded":
        if experiment == concluded:
            return experiment, refresh_learning_lifecycle(channel, as_of=evaluated)
        raise ExperimentError("A concluded experiment is immutable.")
    updated = replace(
        current,
        experiments=tuple(
            concluded if item.experiment_id == experiment_id else item
            for item in current.experiments
        ),
    )
    write_experiments(channel, updated, expected_version=current.document_version)
    return concluded, refresh_learning_lifecycle(channel, as_of=evaluated)


def refresh_learning_lifecycle(
    channel: ChannelRef,
    *,
    as_of: str | None = None,
    stale_after_days: int = 180,
) -> LearningReport:
    if stale_after_days < 1:
        raise ExperimentError("stale_after_days must be positive.")
    evaluated = _iso_date(as_of)
    collection = load_experiments(channel)
    experiments = collection.experiments if collection else ()
    patterns = _learning_patterns(experiments)
    current = load_strategy_lessons(channel)
    lessons = {item.lesson_id: item for item in current.lessons} if current else {}
    events: list[LearningEvent] = []
    updated_ids: set[str] = set()

    for pattern in patterns:
        relevant = tuple(
            item
            for item in experiments
            if item.status == "concluded" and item.pattern_key == pattern.pattern_key
        )
        linked_ids = tuple(
            dict.fromkeys(item.linked_lesson_id for item in relevant if item.linked_lesson_id)
        )
        lesson_id = (
            linked_ids[0]
            if len(linked_ids) == 1
            else f"experiment-pattern-{_slug(pattern.pattern_key)[:64]}"
        )
        prior = lessons.get(lesson_id)
        evidence_ids = tuple(
            f"snapshot:{item.outcome.snapshot_id}" for item in relevant if item.outcome is not None
        )
        if prior is None:
            lifecycle_reason = _pattern_lifecycle_reason(pattern)
            prior = StrategyLesson(
                lesson_id=lesson_id,
                category=pattern.category,
                statement=pattern.hypothesis,
                recommended_action=pattern.recommended_next_action,
                evidence_ids=evidence_ids,
                confidence=pattern.confidence,
                sample_size=max(1, len(pattern.video_ids)),
                applies_to=pattern.video_ids,
                created_at=evaluated,
                status="candidate",
                metadata={
                    "learning_state": pattern.state,
                    "lifecycle_reason": lifecycle_reason,
                    "pattern_key": pattern.pattern_key,
                    "experiment_ids": list(pattern.experiment_ids),
                    "promotion_policy": "human_only",
                },
            )
            lessons[lesson_id] = prior
            event = _event(None, prior, "created", pattern, evidence_ids, evaluated)
            events.append(event)
            updated_ids.add(lesson_id)
            continue
        revised, event_type, reason = _revise_lesson(prior, pattern, evidence_ids)
        if revised != prior:
            lessons[lesson_id] = revised
            events.append(
                _event(prior, revised, event_type, pattern, evidence_ids, evaluated, reason)
            )
            updated_ids.add(lesson_id)

    cutoff = date.fromisoformat(evaluated) - timedelta(days=stale_after_days)
    for lesson_id, prior in tuple(lessons.items()):
        if prior.status not in {"accepted", "candidate"}:
            continue
        explicit_expiry = _optional_date(prior.expires_at)
        reference = _optional_date(prior.reviewed_at or prior.created_at)
        stale = (
            explicit_expiry is not None and explicit_expiry <= date.fromisoformat(evaluated)
        ) or (reference is not None and reference <= cutoff)
        if not stale or prior.metadata.get("learning_state") == "expired":
            continue
        revised = replace(
            prior,
            status="candidate" if prior.status == "accepted" else prior.status,
            confidence=round(max(0.05, prior.confidence * 0.75), 4),
            metadata={
                **prior.metadata,
                "learning_state": "expired",
                "lifecycle_reason": "Evidence is stale and must be revalidated.",
                "expired_at": evaluated,
            },
        )
        lessons[lesson_id] = revised
        events.append(
            _standalone_event(
                prior,
                revised,
                "expired",
                "Evidence exceeded its freshness window; accepted influence was removed.",
                evaluated,
            )
        )
        updated_ids.add(lesson_id)

    finalized = tuple(sorted(lessons.values(), key=lambda item: item.lesson_id))
    if current is None and finalized:
        write_strategy_lessons(
            channel,
            StrategyLessonCollection(channel_id=channel.channel_id, lessons=finalized),
            expected_version=0,
        )
    elif current is not None and finalized != current.lessons:
        write_strategy_lessons(
            channel,
            replace(current, lessons=finalized),
            expected_version=current.document_version,
        )
    for event in events:
        _write_learning_event(channel, event)
    report = LearningReport(
        channel_id=channel.channel_id,
        generated_at=evaluated,
        patterns=patterns,
        events=tuple(events),
        updated_lesson_ids=tuple(sorted(updated_ids)),
    )
    _write_json_atomic(channel.learning_report_path, asdict(report))
    return report


def load_experiments(channel: ChannelRef) -> ExperimentCollection | None:
    path = channel.experiments_path
    if not path.exists():
        return None
    try:
        raw = yaml.safe_load(read_bounded_text(path))
    except (IntelligenceResourceLimitError, yaml.YAMLError) as exc:
        raise ExperimentError(f"Could not read {path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("experiments"), list):
        raise ExperimentError(f"{path} must contain an experiments list.")
    schema = _positive_int(raw.get("schema_version", 1), "schema_version", path)
    if schema != 1:
        raise ExperimentError(f"{path}: unsupported schema_version {schema}.")
    enforce_count_limit(
        len(raw["experiments"]),
        limit=MAX_EXPERIMENTS,
        label="Experiment registry",
    )
    return ExperimentCollection(
        channel_id=_text(raw.get("channel_id")) or channel.channel_id,
        experiments=tuple(
            _experiment_from_mapping(item, index, path)
            for index, item in enumerate(raw["experiments"])
        ),
        schema_version=schema,
        document_version=_positive_int(raw.get("document_version", 1), "document_version", path),
    )


def write_experiments(
    channel: ChannelRef,
    collection: ExperimentCollection,
    *,
    expected_version: int | None = None,
) -> ExperimentCollection:
    path = channel.experiments_path
    current_source = path.read_bytes() if path.exists() else None
    current = load_experiments(channel) if current_source is not None else None
    current_version = current.document_version if current else 0
    if expected_version is not None and current_version != expected_version:
        raise ExperimentError(
            f"{path} is version {current_version}, not expected version {expected_version}."
        )
    updated = replace(collection, schema_version=1, document_version=current_version + 1)
    payload = json.loads(json.dumps(asdict(updated), ensure_ascii=False))
    encoded = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    if current_source is not None:
        history = channel.analytics_dir / "history"
        history.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(current_source).hexdigest()[:12]
        history_path = history / f"experiments.v{current_version}.{digest}.yaml"
        if not history_path.exists():
            history_path.write_bytes(current_source)
    temporary = path.with_suffix(".yaml.tmp")
    temporary.write_text(encoded, encoding="utf-8")
    temporary.replace(path)
    return updated


def parse_variant(value: str, *, deployed_variant_id: str = "") -> CreativeVariant:
    match = re.fullmatch(r"(title|thumbnail|hook|format):([A-Za-z0-9._-]+)=(.+)", value.strip())
    if not match:
        raise ExperimentError("Variant must use KIND:ID=VALUE, for example title:a=Your title.")
    kind, variant_id, content = match.groups()
    return CreativeVariant(
        variant_id=variant_id,
        kind=cast(VariantKind, kind),
        value=_required_text(content, "variant value"),
        deployed=variant_id == deployed_variant_id,
    )


def _learning_patterns(experiments: tuple[CreativeExperiment, ...]) -> tuple[LearningPattern, ...]:
    grouped: dict[str, list[CreativeExperiment]] = {}
    for item in experiments:
        if item.status == "concluded" and item.outcome is not None:
            grouped.setdefault(item.pattern_key, []).append(item)
    patterns = []
    for key, items in sorted(grouped.items()):
        supported = sum(item.outcome.verdict == "supported" for item in items if item.outcome)
        contradicted = sum(item.outcome.verdict == "contradicted" for item in items if item.outcome)
        inconclusive = len(items) - supported - contradicted
        decisive = supported + contradicted
        consistency = max(supported, contradicted) / decisive if decisive else 0.0
        evidence = mean(item.outcome.evidence_confidence for item in items if item.outcome)
        confidence = min(0.9, 0.25 + decisive * 0.1 + consistency * 0.2 + evidence * 0.2)
        if supported and contradicted:
            state = "contradicted"
            action = "Run a controlled follow-up in the same content cluster before applying this pattern."
        elif contradicted:
            state = "weakened"
            action = "Revise or retire this hypothesis, then test the opposite creative choice."
        elif supported >= 2:
            state = "strengthened"
            action = "Reuse the pattern in one adjacent topic while preserving a comparable measurement window."
        else:
            state = "emerging" if supported else "inconclusive"
            action = "Run another comparable video before generalizing this hypothesis."
        patterns.append(
            LearningPattern(
                pattern_key=key,
                category=items[0].category,
                hypothesis=items[0].hypothesis,
                experiment_ids=tuple(sorted(item.experiment_id for item in items)),
                video_ids=tuple(sorted({item.video_id for item in items})),
                supported_count=supported,
                contradicted_count=contradicted,
                inconclusive_count=inconclusive,
                confidence=round(confidence, 4),
                state=state,
                recommended_next_action=action,
            )
        )
    return tuple(patterns)


def _revise_lesson(
    prior: StrategyLesson,
    pattern: LearningPattern,
    evidence_ids: tuple[str, ...],
) -> tuple[StrategyLesson, LearningEventType, str]:
    if pattern.state == "strengthened":
        confidence = max(prior.confidence, pattern.confidence)
        event_type: LearningEventType = "strengthened"
        reason = f"{pattern.supported_count} comparable experiments supported the pattern."
    elif pattern.state in {"weakened", "contradicted"}:
        penalty = min(0.7, 0.2 * max(1, pattern.contradicted_count))
        confidence = max(0.05, prior.confidence * (1 - penalty))
        event_type = "contradicted" if pattern.state == "contradicted" else "weakened"
        reason = (
            f"Experiment evidence included {pattern.contradicted_count} contradiction(s) "
            f"and {pattern.supported_count} support(s)."
        )
    else:
        confidence = max(prior.confidence, min(pattern.confidence, 0.55))
        event_type = "strengthened" if confidence > prior.confidence else "weakened"
        reason = _pattern_lifecycle_reason(pattern)
    status = prior.status
    if (
        status == "accepted"
        and pattern.contradicted_count >= 2
        and pattern.contradicted_count >= pattern.supported_count
    ):
        status = "candidate"
        reason += " Accepted influence was removed pending human re-review."
    revised = replace(
        prior,
        evidence_ids=tuple(dict.fromkeys((*prior.evidence_ids, *evidence_ids))),
        confidence=round(confidence, 4),
        sample_size=max(prior.sample_size, len(pattern.video_ids)),
        applies_to=tuple(dict.fromkeys((*prior.applies_to, *pattern.video_ids))),
        status=status,
        metadata={
            **prior.metadata,
            "learning_state": pattern.state,
            "lifecycle_reason": reason,
            "pattern_key": pattern.pattern_key,
            "experiment_ids": list(pattern.experiment_ids),
            "promotion_policy": "human_only",
        },
    )
    return revised, event_type, reason


def _pattern_lifecycle_reason(pattern: LearningPattern) -> str:
    if pattern.state == "strengthened":
        return f"{pattern.supported_count} comparable experiments supported the pattern."
    if pattern.state in {"weakened", "contradicted"}:
        return (
            f"Experiment evidence included {pattern.contradicted_count} contradiction(s) "
            f"and {pattern.supported_count} support(s)."
        )
    return "Evidence remains provisional; another comparable experiment is required."


def _event(
    prior: StrategyLesson | None,
    revised: StrategyLesson,
    event_type: LearningEventType,
    pattern: LearningPattern,
    evidence_ids: tuple[str, ...],
    evaluated_at: str,
    reason: str | None = None,
) -> LearningEvent:
    return _new_event(
        lesson_id=revised.lesson_id,
        event_type=event_type,
        previous_confidence=prior.confidence if prior else 0.0,
        new_confidence=revised.confidence,
        previous_sample_size=prior.sample_size if prior else 0,
        new_sample_size=revised.sample_size,
        evidence_ids=evidence_ids,
        reason=reason or pattern.recommended_next_action,
        evaluated_at=evaluated_at,
        experiment_ids=pattern.experiment_ids,
    )


def _standalone_event(
    prior: StrategyLesson,
    revised: StrategyLesson,
    event_type: LearningEventType,
    reason: str,
    evaluated_at: str,
) -> LearningEvent:
    return _new_event(
        lesson_id=revised.lesson_id,
        event_type=event_type,
        previous_confidence=prior.confidence,
        new_confidence=revised.confidence,
        previous_sample_size=prior.sample_size,
        new_sample_size=revised.sample_size,
        evidence_ids=revised.evidence_ids,
        reason=reason,
        evaluated_at=evaluated_at,
        experiment_ids=tuple(revised.metadata.get("experiment_ids") or ()),
    )


def _new_event(**values: Any) -> LearningEvent:
    identity = {key: value for key, value in values.items() if key != "event_id"}
    return LearningEvent(event_id=f"learning-{_digest(identity)[:16]}", **values)


def _write_learning_event(channel: ChannelRef, event: LearningEvent) -> None:
    path = channel.learning_events_dir / f"{event.event_id}.json"
    payload = asdict(event)
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8-sig"))
        if existing != payload:
            raise ExperimentError(f"Immutable learning-event collision at {path}.")
        return
    _write_json_atomic(path, payload)


def _experiment_from_mapping(value: Any, index: int, path: Path) -> CreativeExperiment:
    if not isinstance(value, dict):
        raise ExperimentError(f"{path}: experiments[{index}] must be a mapping.")
    category = _text(value.get("category"))
    status = _text(value.get("status")) or "planned"
    direction = _text(value.get("expected_direction")) or "increase"
    if category not in EXPERIMENT_CATEGORIES or status not in EXPERIMENT_STATUSES:
        raise ExperimentError(f"{path}: experiments[{index}] has an invalid category or status.")
    if direction not in {"increase", "decrease"}:
        raise ExperimentError(f"{path}: experiments[{index}].expected_direction is invalid.")
    variants_raw = value.get("variants") or []
    if not isinstance(variants_raw, list):
        raise ExperimentError(f"{path}: experiments[{index}].variants must be a list.")
    variants = tuple(_variant_from_mapping(item, index, path) for item in variants_raw)
    outcome_raw = value.get("outcome")
    outcome = _outcome_from_mapping(outcome_raw, index, path) if outcome_raw is not None else None
    return CreativeExperiment(
        experiment_id=_required_text(value.get("experiment_id"), "experiment_id"),
        channel_id=_text(value.get("channel_id")),
        hypothesis=_required_text(value.get("hypothesis"), "hypothesis"),
        category=cast(StrategyLessonCategory, category),
        primary_metric=_required_text(value.get("primary_metric"), "primary_metric"),
        video_id=_required_text(value.get("video_id"), "video_id"),
        pattern_key=_required_text(value.get("pattern_key"), "pattern_key"),
        expected_direction=cast(ExperimentDirection, direction),
        variants=variants,
        linked_lesson_id=_text(value.get("linked_lesson_id")),
        created_at=_text(value.get("created_at")),
        concluded_at=_text(value.get("concluded_at")),
        status=cast(ExperimentStatus, status),
        outcome=outcome,
        metadata=_mapping(value.get("metadata")),
    )


def _variant_from_mapping(value: Any, index: int, path: Path) -> CreativeVariant:
    if not isinstance(value, dict) or _text(value.get("kind")) not in VARIANT_KINDS:
        raise ExperimentError(f"{path}: experiments[{index}] contains an invalid variant.")
    return CreativeVariant(
        variant_id=_required_text(value.get("variant_id"), "variant_id"),
        kind=cast(VariantKind, _text(value.get("kind"))),
        value=_required_text(value.get("value"), "variant value"),
        deployed=bool(value.get("deployed")),
        metadata=_mapping(value.get("metadata")),
    )


def _outcome_from_mapping(value: Any, index: int, path: Path) -> ExperimentOutcome:
    if not isinstance(value, dict) or _text(value.get("verdict")) not in VERDICTS:
        raise ExperimentError(f"{path}: experiments[{index}].outcome is invalid.")
    return ExperimentOutcome(
        snapshot_id=_required_text(value.get("snapshot_id"), "snapshot_id"),
        observation_window=_required_text(value.get("observation_window"), "observation_window"),
        primary_metric=_required_text(value.get("primary_metric"), "primary_metric"),
        observed_value=_number(value.get("observed_value"), "observed_value"),
        baseline_value=_number(value.get("baseline_value"), "baseline_value"),
        baseline_sample_size=_positive_int(
            value.get("baseline_sample_size"), "baseline_sample_size", path
        ),
        baseline_video_ids=_text_tuple(value.get("baseline_video_ids")),
        relative_delta=_number(value.get("relative_delta"), "relative_delta"),
        expected_effect=_number(value.get("expected_effect"), "expected_effect"),
        verdict=cast(ExperimentVerdict, _text(value.get("verdict"))),
        evidence_confidence=_number(value.get("evidence_confidence"), "evidence_confidence"),
        evaluated_at=_text(value.get("evaluated_at")),
    )


def _validate_variants(variants: tuple[CreativeVariant, ...]) -> None:
    if len(variants) < 2:
        raise ExperimentError("An experiment requires at least two creative variants.")
    ids = [item.variant_id for item in variants]
    if len(ids) != len(set(ids)):
        raise ExperimentError("Experiment variant IDs must be unique.")
    if sum(item.deployed for item in variants) != 1:
        raise ExperimentError("Exactly one experiment variant must be marked deployed.")
    if any(item.kind not in VARIANT_KINDS or not item.value.strip() for item in variants):
        raise ExperimentError("Each experiment variant requires a supported kind and value.")


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _iso_date(value: str | None) -> str:
    if not value:
        return datetime.now(timezone.utc).date().isoformat()
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ExperimentError("Dates must use YYYY-MM-DD.") from exc


def _optional_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _positive_int(value: Any, field: str, path: Path) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ExperimentError(f"{path}: {field} must be a positive integer.")
    return value


def _number(value: Any, field: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ExperimentError(f"{field} must be numeric.")
    return float(value)


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _text_tuple(value: Any) -> tuple[str, ...]:
    return tuple(_text(item) for item in value if _text(item)) if isinstance(value, list) else ()


def _required_text(value: Any, field: str) -> str:
    text = _text(value)
    if not text:
        raise ExperimentError(f"{field} is required.")
    return text


def _text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-._").lower()


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
