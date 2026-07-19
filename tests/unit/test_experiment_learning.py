from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.domain import CreativeVariant, StrategyLesson, VideoPerformanceSnapshot
from obify.intelligence.channel.experiments import (
    conclude_experiment,
    create_experiment,
    load_experiments,
    refresh_learning_lifecycle,
)
from obify.intelligence.channel.learning_store import (
    append_candidate_lessons,
    decide_strategy_lesson,
    load_strategy_lessons,
)
from obify.intelligence.channel.performance import write_performance_snapshot
from obify.storage import ChannelRef


def test_repeated_experiments_strengthen_candidate_without_auto_acceptance(
    tmp_path: Path,
) -> None:
    channel = _channel(tmp_path)
    _snapshot(channel, "baseline", "snapshot-baseline", ctr=0.04)
    _snapshot(channel, "video-a", "snapshot-a", ctr=0.06)

    first = create_experiment(
        channel,
        hypothesis="A concrete loss in the title improves qualified clicks.",
        category="packaging",
        primary_metric="impressions_ctr",
        video_id="video-a",
        pattern_key="concrete-loss-title",
        variants=_variants("a"),
        created_at="2026-07-01",
    )
    concluded, first_report = conclude_experiment(
        channel,
        first.experiment_id,
        snapshot_id="snapshot-a",
        concluded_at="2026-07-08",
    )

    assert concluded.outcome is not None
    assert concluded.outcome.verdict == "supported"
    assert concluded.outcome.baseline_sample_size == 1
    assert first_report.patterns[0].state == "emerging"
    lesson_id = "experiment-pattern-concrete-loss-title"
    lesson = _lesson(channel, lesson_id)
    assert lesson.status == "candidate"
    first_confidence = lesson.confidence

    _snapshot(channel, "video-b", "snapshot-b", ctr=0.07)

    second = create_experiment(
        channel,
        hypothesis="A concrete loss in the title improves qualified clicks.",
        category="packaging",
        primary_metric="impressions_ctr",
        video_id="video-b",
        pattern_key="concrete-loss-title",
        variants=_variants("b"),
        created_at="2026-07-09",
    )
    _, second_report = conclude_experiment(
        channel,
        second.experiment_id,
        snapshot_id="snapshot-b",
        concluded_at="2026-07-15",
    )

    strengthened = _lesson(channel, lesson_id)
    assert second_report.patterns[0].state == "strengthened"
    assert strengthened.confidence > first_confidence
    assert strengthened.sample_size == 2
    assert strengthened.status == "candidate"
    assert strengthened.metadata["promotion_policy"] == "human_only"
    assert len(strengthened.evidence_ids) == 2
    assert len(tuple(channel.learning_events_dir.glob("*.json"))) == 2

    repeated = refresh_learning_lifecycle(channel, as_of="2026-07-15")
    assert repeated.events == ()
    assert len(tuple(channel.learning_events_dir.glob("*.json"))) == 2


def test_two_contradictions_remove_accepted_lesson_from_active_influence(
    tmp_path: Path,
) -> None:
    channel = _channel(tmp_path)
    append_candidate_lessons(
        channel,
        (
            StrategyLesson(
                lesson_id="loss-title-rule",
                category="packaging",
                statement="Concrete-loss titles improve qualified clicks.",
                confidence=0.8,
                sample_size=3,
                created_at="2026-06-01",
            ),
        ),
    )
    decide_strategy_lesson(
        channel,
        "loss-title-rule",
        status="accepted",
        reviewed_at="2026-06-02",
    )
    _snapshot(channel, "baseline-a", "snapshot-base-a", ctr=0.08)
    _snapshot(channel, "baseline-b", "snapshot-base-b", ctr=0.07)
    _snapshot(channel, "video-low-a", "snapshot-low-a", ctr=0.03)
    _snapshot(channel, "video-low-b", "snapshot-low-b", ctr=0.025)

    for index, video_id in enumerate(("video-low-a", "video-low-b"), start=1):
        experiment = create_experiment(
            channel,
            hypothesis="Concrete-loss titles improve qualified clicks.",
            category="packaging",
            primary_metric="impressions_ctr",
            video_id=video_id,
            pattern_key="loss-title-rule",
            linked_lesson_id="loss-title-rule",
            variants=_variants(f"low-{index}"),
            created_at=f"2026-07-0{index}",
        )
        conclude_experiment(
            channel,
            experiment.experiment_id,
            snapshot_id=f"snapshot-low-{'a' if index == 1 else 'b'}",
            concluded_at=f"2026-07-1{index}",
        )

    revised = _lesson(channel, "loss-title-rule")
    assert revised.status == "candidate"
    assert revised.confidence < 0.8
    assert revised.metadata["learning_state"] == "weakened"
    assert "Accepted influence was removed" in revised.metadata["lifecycle_reason"]
    events = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in channel.learning_events_dir.glob("*.json")
    ]
    assert any(item["event_type"] in {"weakened", "contradicted"} for item in events)


def test_stale_accepted_lesson_decays_once_and_requires_revalidation(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    append_candidate_lessons(
        channel,
        (
            StrategyLesson(
                lesson_id="old-retention-rule",
                category="retention",
                statement="Open with a rapid numerical reveal.",
                confidence=0.8,
                sample_size=4,
                created_at="2025-01-01",
            ),
        ),
    )
    decide_strategy_lesson(
        channel,
        "old-retention-rule",
        status="accepted",
        reviewed_at="2025-01-02",
    )

    first = refresh_learning_lifecycle(
        channel,
        as_of="2026-07-15",
        stale_after_days=180,
    )
    second = refresh_learning_lifecycle(
        channel,
        as_of="2026-07-15",
        stale_after_days=180,
    )

    expired = _lesson(channel, "old-retention-rule")
    assert expired.status == "candidate"
    assert expired.confidence == 0.6
    assert expired.metadata["learning_state"] == "expired"
    assert [item.event_type for item in first.events] == ["expired"]
    assert second.events == ()


def test_experiment_registry_tracks_variants_and_outcomes(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    _snapshot(channel, "baseline", "snapshot-baseline", ctr=0.04)
    _snapshot(channel, "video-a", "snapshot-a", ctr=0.06)
    experiment = create_experiment(
        channel,
        hypothesis="A specific title promise improves clicks.",
        category="packaging",
        primary_metric="impressions_ctr",
        video_id="video-a",
        variants=_variants("registry"),
        created_at="2026-07-01",
        baseline_video_ids=("baseline",),
    )
    conclude_experiment(channel, experiment.experiment_id, snapshot_id="snapshot-a")

    registry = load_experiments(channel)
    assert registry is not None
    stored = registry.experiments[0]
    assert stored.status == "concluded"
    assert sum(item.deployed for item in stored.variants) == 1
    assert {item.kind for item in stored.variants} == {"title"}
    assert stored.outcome is not None
    assert stored.outcome.snapshot_id == "snapshot-a"
    assert stored.outcome.baseline_video_ids == ("baseline",)

    repeated = create_experiment(
        channel,
        hypothesis="A specific title promise improves clicks.",
        category="packaging",
        primary_metric="impressions_ctr",
        video_id="video-a",
        variants=_variants("registry"),
        created_at="2026-07-01",
        baseline_video_ids=("baseline",),
    )
    assert repeated.status == "concluded"


def test_experiment_cli_create_conclude_and_learn(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    _snapshot(channel, "baseline", "snapshot-baseline", ctr=0.04)
    _snapshot(channel, "video-a", "snapshot-a", ctr=0.06)
    runner = CliRunner()
    content_root = channel.root.parents[1]

    created = runner.invoke(
        cli,
        [
            "--content-root",
            str(content_root),
            "strategy",
            "experiment",
            "create",
            "demo",
            "--hypothesis",
            "Specific title promises improve clicks.",
            "--category",
            "packaging",
            "--metric",
            "impressions_ctr",
            "--video-id",
            "video-a",
            "--pattern-key",
            "specific-title",
            "--variant",
            "title:control=The Hidden Cost",
            "--variant",
            "title:challenger=This Fee Cost You $200",
            "--deployed-variant",
            "challenger",
            "--created-at",
            "2026-07-01",
        ],
    )
    registry = load_experiments(channel)
    assert registry is not None
    experiment_id = registry.experiments[0].experiment_id
    concluded = runner.invoke(
        cli,
        [
            "--content-root",
            str(content_root),
            "strategy",
            "experiment",
            "conclude",
            "demo",
            experiment_id,
            "--snapshot-id",
            "snapshot-a",
            "--concluded-at",
            "2026-07-08",
        ],
    )
    learned = runner.invoke(
        cli,
        [
            "--content-root",
            str(content_root),
            "strategy",
            "learn",
            "demo",
            "--as-of",
            "2026-07-08",
            "--json",
        ],
    )

    assert created.exit_code == 0, created.output
    assert concluded.exit_code == 0, concluded.output
    assert "verdict: supported" in concluded.output
    assert "promotion: human review required" in concluded.output
    assert learned.exit_code == 0, learned.output
    assert json.loads(learned.output)["patterns"][0]["pattern_key"] == "specific-title"


def _variants(suffix: str) -> tuple[CreativeVariant, ...]:
    return (
        CreativeVariant(
            variant_id=f"control-{suffix}",
            kind="title",
            value="The Hidden Cost",
            deployed=False,
        ),
        CreativeVariant(
            variant_id=f"challenger-{suffix}",
            kind="title",
            value="This Fee Cost You $200",
            deployed=True,
        ),
    )


def _snapshot(
    channel: ChannelRef,
    video_id: str,
    snapshot_id: str,
    *,
    ctr: float,
) -> None:
    write_performance_snapshot(
        channel,
        VideoPerformanceSnapshot(
            snapshot_id=snapshot_id,
            channel_id=channel.channel_id,
            video_id=video_id,
            title=video_id,
            captured_at="2026-07-15T10:00:00Z",
            observation_window="first_7_days",
            impressions=10_000,
            impressions_ctr=ctr,
            views=1_000,
            completeness="complete",
        ),
    )


def _lesson(channel: ChannelRef, lesson_id: str) -> StrategyLesson:
    collection = load_strategy_lessons(channel)
    assert collection is not None
    return next(item for item in collection.lessons if item.lesson_id == lesson_id)


def _channel(tmp_path: Path) -> ChannelRef:
    root = tmp_path / "content" / "channels" / "demo"
    root.mkdir(parents=True)
    return ChannelRef(root=root, channel_id="demo")
