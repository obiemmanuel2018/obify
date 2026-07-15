from __future__ import annotations

import json
from pathlib import Path

import yaml
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.intelligence import (
    build_channel_memory_projection,
    build_episode_postmortem,
    decide_strategy_lesson,
    import_youtube_studio_csv,
    latest_video_snapshot,
    load_channel_memory,
    load_strategy_lessons,
    write_episode_postmortem,
)
from obify.storage import ChannelRef


def test_csv_import_is_normalized_immutable_and_idempotent(tmp_path: Path) -> None:
    channel, _ = _channel(tmp_path)
    source = _csv(tmp_path)

    first = import_youtube_studio_csv(
        channel,
        source,
        captured_at="2026-07-15T12:00:00Z",
        observation_window="first_7_days",
    )
    second = import_youtube_studio_csv(
        channel,
        source,
        captured_at="2026-07-16T12:00:00Z",
        observation_window="first_7_days",
    )

    assert first.reused is False
    assert second.reused is True
    assert first.raw_import_path.read_bytes() == source.read_bytes()
    assert first.snapshot_paths == second.snapshot_paths
    assert len(first.snapshots) == 2
    target = first.snapshots[0]
    assert target.video_id == "video-a"
    assert target.duration_sec == 360
    assert target.impressions_ctr == 0.06
    assert target.average_view_duration_sec == 150
    assert target.average_percentage_viewed == 0.42
    assert target.completeness == "complete"
    assert json.loads(first.manifest_path.read_text(encoding="utf-8"))["row_count"] == 2


def test_postmortem_creates_candidate_lessons_and_requires_explicit_decision(
    tmp_path: Path,
) -> None:
    channel, episode = _channel(tmp_path)
    result = import_youtube_studio_csv(
        channel,
        _csv(tmp_path),
        captured_at="2026-07-15T12:00:00Z",
        observation_window="first_7_days",
    )
    snapshot = latest_video_snapshot(channel, "video-a")

    postmortem = build_episode_postmortem(
        channel,
        episode,
        snapshot,
        created_at="2026-07-15",
    )
    path, reused = write_episode_postmortem(channel, postmortem)

    assert result.snapshots
    assert reused is False
    assert path.exists()
    assert postmortem.baseline is not None
    assert postmortem.baseline.sample_size == 1
    assert postmortem.comparisons["impressions_ctr"] == 0.5
    assert {item.category for item in postmortem.candidate_lessons} == {
        "packaging",
        "retention",
        "topic",
    }
    assert all(item.status == "candidate" for item in postmortem.candidate_lessons)
    assert all(item.confidence == 0.35 for item in postmortem.candidate_lessons)
    assert all(item.sample_size == 1 for item in postmortem.candidate_lessons)
    collection = load_strategy_lessons(channel)
    assert collection is not None
    assert all(item.status == "candidate" for item in collection.lessons)

    lesson_id = next(item.lesson_id for item in collection.lessons if item.category == "packaging")
    accepted = decide_strategy_lesson(
        channel,
        lesson_id,
        status="accepted",
        reviewed_at="2026-07-16",
    )

    assert (
        next(item for item in accepted.lessons if item.lesson_id == lesson_id).status == "accepted"
    )
    retention_id = next(item.lesson_id for item in accepted.lessons if item.category == "retention")
    rejected = decide_strategy_lesson(
        channel,
        retention_id,
        status="rejected",
        reviewed_at="2026-07-16",
    )
    topic_id = next(item.lesson_id for item in rejected.lessons if item.category == "topic")
    superseded = decide_strategy_lesson(
        channel,
        topic_id,
        status="superseded",
        superseded_by=lesson_id,
        reviewed_at="2026-07-16",
    )
    assert (
        next(item for item in superseded.lessons if item.lesson_id == retention_id).status
        == "rejected"
    )
    topic_lesson = next(item for item in superseded.lessons if item.lesson_id == topic_id)
    assert topic_lesson.status == "superseded"
    assert topic_lesson.superseded_by == lesson_id
    assert len(tuple((channel.analytics_dir / "history").glob("lessons.v*.yaml"))) == 3
    memory = load_channel_memory(channel)
    assert memory is not None
    projection = build_channel_memory_projection(memory)
    assert [item["lesson_id"] for item in projection["learned_lessons"]] == [lesson_id]
    assert all(item["lesson_id"] != lesson_id for item in projection.get("retention_lessons", ()))


def test_postmortem_without_compatible_window_does_not_invent_baseline(
    tmp_path: Path,
) -> None:
    channel, episode = _channel(tmp_path)
    import_youtube_studio_csv(
        channel,
        _csv(tmp_path),
        captured_at="2026-07-15T12:00:00Z",
    )

    postmortem = build_episode_postmortem(
        channel,
        episode,
        latest_video_snapshot(channel, "video-a"),
        created_at="2026-07-15",
    )

    assert postmortem.baseline is None
    assert all(value is None for value in postmortem.comparisons.values())
    assert postmortem.candidate_lessons == ()
    assert "No compatible baseline" in postmortem.cautions[0]


def test_cli_import_postmortem_and_lesson_decision(tmp_path: Path) -> None:
    channel, episode = _channel(tmp_path)
    source = _csv(tmp_path)
    runner = CliRunner()
    root = channel.root.parents[1]

    imported = runner.invoke(
        cli,
        [
            "--content-root",
            str(root),
            "youtube",
            "import-csv",
            "demo",
            str(source),
            "--captured-at",
            "2026-07-15T12:00:00Z",
            "--observation-window",
            "first_7_days",
        ],
    )
    postmortem = runner.invoke(
        cli,
        [
            "strategy",
            "postmortem",
            str(episode),
            "--video-id",
            "video-a",
            "--created-at",
            "2026-07-15",
        ],
    )

    assert imported.exit_code == 0, imported.output
    assert "snapshots: 2" in imported.output
    assert postmortem.exit_code == 0, postmortem.output
    assert "candidate lessons: 3" in postmortem.output
    collection = load_strategy_lessons(channel)
    assert collection is not None
    lesson_id = collection.lessons[0].lesson_id

    decided = runner.invoke(
        cli,
        [
            "--content-root",
            str(root),
            "strategy",
            "lesson",
            "demo",
            lesson_id,
            "--status",
            "accepted",
            "--reviewed-at",
            "2026-07-16",
        ],
    )

    assert decided.exit_code == 0, decided.output
    assert f"lesson accepted: {lesson_id}" in decided.output
    inspected = runner.invoke(
        cli,
        ["--content-root", str(root), "strategy", "inspect", "demo", "--json"],
    )
    assert inspected.exit_code == 0, inspected.output
    assert json.loads(inspected.output)["counts"]["accepted_strategy_lessons"] == 1


def _channel(tmp_path: Path) -> tuple[ChannelRef, Path]:
    channel_root = tmp_path / "content" / "channels" / "demo"
    episode = channel_root / "videos" / "video-a"
    episode.mkdir(parents=True)
    channel = ChannelRef(root=channel_root, channel_id="demo")
    channel.strategy_dir.mkdir(parents=True)
    channel.default_strategy_path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": "demo",
                "channel_promise": "Explain hidden household costs.",
                "target_audience": "Working adults",
                "content_pillars": ["Everyday economic traps"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return channel, episode


def _csv(tmp_path: Path) -> Path:
    path = tmp_path / "youtube.csv"
    path.write_text(
        "Video ID,Video title,Duration,Views,Watch time (hours),Subscribers,Impressions,"
        "Impressions click-through rate (%),Average view duration,Average percentage viewed (%)\n"
        'video-a,"Why One Late Payment Costs More",6:00,1500,62.5,24,12000,6.0,2:30,42\n'
        'video-b,"The Baseline Fee Video",6:00,1000,40,12,10000,4.0,2:00,33\n',
        encoding="utf-8",
    )
    return path
