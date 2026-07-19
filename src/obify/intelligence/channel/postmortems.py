from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from obify.domain import (
    EpisodePostmortem,
    PerformanceBaseline,
    StrategyLesson,
    VideoPerformanceSnapshot,
)
from obify.intelligence.channel.learning_store import append_candidate_lessons
from obify.intelligence.channel.performance import build_performance_baseline, load_performance_snapshots
from obify.storage import ChannelRef


class PostmortemError(ValueError):
    """Raised when an episode postmortem cannot be built or persisted."""


def build_episode_postmortem(
    channel: ChannelRef,
    episode_root: Path,
    snapshot: VideoPerformanceSnapshot,
    *,
    created_at: str | None = None,
    intent: dict[str, Any] | None = None,
) -> EpisodePostmortem:
    intent = dict(intent or load_episode_intent(episode_root))
    baseline = build_performance_baseline(load_performance_snapshots(channel), target=snapshot)
    comparisons = _comparisons(snapshot, baseline)
    strengths, cautions = _interpret(comparisons, baseline)
    created = created_at or datetime.now(timezone.utc).date().isoformat()
    lessons = _candidate_lessons(snapshot, comparisons, created_at=created)
    digest = hashlib.sha256(
        f"{channel.channel_id}|{Path(episode_root).name}|{snapshot.snapshot_id}".encode("utf-8")
    ).hexdigest()[:12]
    return EpisodePostmortem(
        postmortem_id=f"postmortem-{_slug(snapshot.video_id)[:48]}-{digest}",
        channel_id=channel.channel_id,
        episode_id=Path(episode_root).name,
        video_id=snapshot.video_id,
        snapshot_id=snapshot.snapshot_id,
        created_at=created,
        observation_window=snapshot.observation_window,
        baseline=baseline,
        comparisons=comparisons,
        strengths=strengths,
        cautions=cautions,
        candidate_lessons=lessons,
        strategy_opportunity_id=_text(intent.get("strategy_opportunity_id")),
        viewer_promise=_text(intent.get("viewer_promise")),
        metadata={
            "snapshot_completeness": snapshot.completeness,
            "missing_metrics": snapshot.missing_metrics,
            "baseline_policy": "same_observation_window_median",
            "lesson_policy": "candidate_only_single_video",
        },
    )


def write_episode_postmortem(
    channel: ChannelRef,
    postmortem: EpisodePostmortem,
) -> tuple[Path, bool]:
    directory = channel.analytics_postmortems_dir / _slug(postmortem.video_id)
    path = directory / f"{postmortem.postmortem_id}.json"
    payload = json.loads(json.dumps(asdict(postmortem), ensure_ascii=False))
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8-sig"))
        if existing != payload:
            raise PostmortemError(f"Immutable postmortem collision at {path}.")
        append_candidate_lessons(channel, postmortem.candidate_lessons)
        return path, True
    directory.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)
    append_candidate_lessons(channel, postmortem.candidate_lessons)
    return path, False


def load_episode_intent(episode_root: Path) -> dict[str, Any]:
    root = Path(episode_root)
    production = _read_optional_json(root / "cache" / "plans" / "production-brief.json")
    package = _read_optional_json(root / "cache" / "plans" / "publish-package.json")
    production_metadata = (
        production.get("metadata") if isinstance(production.get("metadata"), dict) else {}
    )
    creative = (
        production_metadata.get("creative_brief")
        if isinstance(production_metadata.get("creative_brief"), dict)
        else {}
    )
    package_metadata = package.get("metadata") if isinstance(package.get("metadata"), dict) else {}
    return {
        "strategy_opportunity_id": production_metadata.get("strategy_opportunity_id")
        or package_metadata.get("strategy_opportunity_id"),
        "viewer_promise": creative.get("viewer_promise"),
        "click_trigger": creative.get("click_trigger"),
        "payoff": creative.get("payoff"),
        "published_title": package.get("title"),
    }


def _comparisons(
    snapshot: VideoPerformanceSnapshot,
    baseline: PerformanceBaseline | None,
) -> dict[str, float | None]:
    names = (
        "impressions_ctr",
        "views",
        "watch_time_hours",
        "average_view_duration_sec",
        "average_percentage_viewed",
        "subscribers_gained",
    )
    if baseline is None:
        return {name: None for name in names}
    comparisons: dict[str, float | None] = {}
    for name in names:
        delta = _relative_delta(getattr(snapshot, name), baseline.metrics.get(name))
        comparisons[name] = round(delta, 6) if delta is not None else None
    return comparisons


def _interpret(
    comparisons: dict[str, float | None],
    baseline: PerformanceBaseline | None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if baseline is None:
        return (), (
            "No compatible baseline exists yet; comparisons require another snapshot with the same observation window.",
        )
    labels = {
        "impressions_ctr": "click-through rate",
        "views": "views",
        "watch_time_hours": "watch time",
        "average_view_duration_sec": "average view duration",
        "average_percentage_viewed": "average percentage viewed",
        "subscribers_gained": "subscribers gained",
    }
    strengths = tuple(
        f"{labels[name].capitalize()} was {delta:.0%} above the compatible baseline."
        for name, delta in comparisons.items()
        if delta is not None and delta >= 0.1
    )
    cautions = tuple(
        f"{labels[name].capitalize()} was {abs(delta):.0%} below the compatible baseline."
        for name, delta in comparisons.items()
        if delta is not None and delta <= -0.1
    )
    return strengths, cautions


def _candidate_lessons(
    snapshot: VideoPerformanceSnapshot,
    comparisons: dict[str, float | None],
    *,
    created_at: str,
) -> tuple[StrategyLesson, ...]:
    definitions = {
        "impressions_ctr": (
            "packaging",
            "this video's title/thumbnail promise",
            "Retest the packaging principle on another comparable video before generalizing it.",
        ),
        "average_percentage_viewed": (
            "retention",
            "this video's opening and payoff structure",
            "Inspect the retention curve and test the same structural choice on another comparable video.",
        ),
        "views": (
            "topic",
            "this topic and angle",
            "Compare another video in the same topic cluster before changing channel priorities.",
        ),
    }
    lessons = []
    for metric, (category, subject, action) in definitions.items():
        delta = comparisons.get(metric)
        if delta is None or abs(delta) < 0.1:
            continue
        direction = "outperformed" if delta > 0 else "underperformed"
        lesson_id = f"{_slug(snapshot.video_id)}-{metric.replace('_', '-')}-{direction}"
        lessons.append(
            StrategyLesson(
                lesson_id=lesson_id,
                category=category,  # type: ignore[arg-type]
                statement=(
                    f"Investigate whether {subject} contributed to {metric.replace('_', ' ')} "
                    f"being {abs(delta):.0%} {'above' if delta > 0 else 'below'} baseline."
                ),
                recommended_action=action,
                evidence_ids=(f"snapshot:{snapshot.snapshot_id}",),
                confidence=0.35,
                sample_size=1,
                applies_to=(snapshot.title or snapshot.video_id,),
                created_at=created_at,
                status="candidate",
                metadata={
                    "video_id": snapshot.video_id,
                    "metric": metric,
                    "relative_delta": round(delta, 6),
                    "single_video_evidence": True,
                },
            )
        )
    return tuple(lessons)


def _relative_delta(value: float | int | None, baseline: float | None) -> float | None:
    if value is None or baseline is None or baseline == 0:
        return None
    return (float(value) - baseline) / baseline


def _read_optional_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PostmortemError(f"Could not read episode intent from {path}: {exc}") from exc
    return value if isinstance(value, dict) else {}


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-._").lower()


def _text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()
