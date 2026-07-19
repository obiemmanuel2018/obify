from __future__ import annotations

import json
from pathlib import Path

import yaml

from obify.domain import StrategyLesson, VideoPerformanceSnapshot
from obify.intelligence.shared.hardening import (
    IntelligenceLimits,
    audit_intelligence_channel,
    build_pilot_readiness_report,
    migrate_intelligence_documents,
    recover_intelligence_store,
)
from obify.intelligence.channel.learning_store import (
    append_candidate_lessons,
    decide_strategy_lesson,
    load_strategy_lessons,
)
from obify.intelligence.channel.performance import write_performance_snapshot
from obify.storage import ChannelRef


def test_hardening_audit_enforces_limits_and_detects_project_credentials(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    _snapshot(channel, "video-a", "snapshot-a")
    _snapshot(channel, "video-b", "snapshot-b")
    leak = channel.analytics_dir / "accidental-credentials.json"
    leak.parent.mkdir(parents=True, exist_ok=True)
    leak.write_text(json.dumps({"refresh_token": "must-not-live-here"}), encoding="utf-8")

    audit = audit_intelligence_channel(
        channel,
        limits=IntelligenceLimits(max_snapshots=1),
        audited_at="2026-07-15T12:00:00Z",
    )

    assert audit.ready is False
    assert audit.counts["snapshots"] == 2
    assert {item.code for item in audit.findings} >= {
        "credential_material_in_project",
        "resource_limit_exceeded",
    }
    assert all("must-not-live-here" not in item.message for item in audit.findings)


def test_legacy_schema_migration_is_dry_run_first_and_backed_up(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    channel.strategy_lessons_path.parent.mkdir(parents=True, exist_ok=True)
    channel.strategy_lessons_path.write_text(
        yaml.safe_dump(
            {
                "channel_id": "demo",
                "lessons": [
                    {
                        "lesson_id": "legacy-rule",
                        "category": "retention",
                        "statement": "Reveal the practical consequence early.",
                        "confidence": 0.5,
                        "sample_size": 1,
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    original = channel.strategy_lessons_path.read_bytes()

    planned = migrate_intelligence_documents(channel)
    applied = migrate_intelligence_documents(channel, apply=True)
    migrated = yaml.safe_load(channel.strategy_lessons_path.read_text(encoding="utf-8"))

    assert planned.dry_run is True
    assert planned.actions[0].applied is False
    assert channel.strategy_lessons_path.read_bytes() != original
    assert applied.actions[0].applied is True
    assert migrated["schema_version"] == 1
    assert migrated["document_version"] == 1
    backup = channel.root / applied.actions[0].target_path
    assert backup.read_bytes() == original
    assert load_strategy_lessons(channel) is not None


def test_recovery_quarantines_corruption_and_restores_validated_history(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    append_candidate_lessons(channel, (_lesson(),))
    decide_strategy_lesson(
        channel,
        "retention-rule",
        status="accepted",
        reviewed_at="2026-07-01",
    )
    assert tuple((channel.analytics_dir / "history").glob("lessons.v*.yaml"))
    channel.strategy_lessons_path.write_text("lessons: [broken", encoding="utf-8")

    planned = recover_intelligence_store(channel)
    assert planned.dry_run is True
    assert planned.actions[0].action == "restore_validated_backup"
    assert channel.strategy_lessons_path.read_text(encoding="utf-8") == "lessons: [broken"

    applied = recover_intelligence_store(channel, apply=True)
    restored = load_strategy_lessons(channel)

    assert applied.actions[0].applied is True
    assert restored is not None
    assert restored.lessons[0].lesson_id == "retention-rule"
    quarantined = tuple((channel.analytics_dir / "recovery").rglob("lessons.yaml"))
    assert quarantined
    assert quarantined[0].read_text(encoding="utf-8") == "lessons: [broken"


def test_recovery_completes_valid_interrupted_write_without_deleting_evidence(
    tmp_path: Path,
) -> None:
    channel = _channel(tmp_path)
    temporary = channel.experiments_path.with_suffix(".yaml.tmp")
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": "demo",
                "experiments": [],
            }
        ),
        encoding="utf-8",
    )

    result = recover_intelligence_store(channel, apply=True)

    assert result.actions[0].action == "complete_interrupted_write"
    assert channel.experiments_path.exists()
    assert not temporary.exists()


def test_pilot_readiness_is_measured_persisted_and_non_publishing(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    channel.strategy_dir.mkdir(parents=True, exist_ok=True)
    channel.default_strategy_path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": "demo",
                "channel_promise": "Explain hidden household costs.",
                "target_audience": "Working adults",
                "content_pillars": ["Everyday economic traps"],
            }
        ),
        encoding="utf-8",
    )
    _snapshot(channel, "video-a", "snapshot-a")
    _snapshot(channel, "video-b", "snapshot-b")

    report = build_pilot_readiness_report(
        channel,
        generated_at="2026-07-15T12:00:00Z",
    )

    assert report.ready is True
    assert report.mode == "dry_run"
    assert report.gates["production_remains_independent"] is True
    assert report.measurements["snapshots"] == 2
    path = channel.root / report.report_path
    assert path.exists()
    assert not tuple(channel.root.rglob("*upload*receipt*"))


def _lesson() -> StrategyLesson:
    return StrategyLesson(
        lesson_id="retention-rule",
        category="retention",
        statement="Reveal the practical consequence early.",
        confidence=0.6,
        sample_size=2,
        created_at="2026-06-01",
    )


def _snapshot(channel: ChannelRef, video_id: str, snapshot_id: str) -> None:
    write_performance_snapshot(
        channel,
        VideoPerformanceSnapshot(
            snapshot_id=snapshot_id,
            channel_id=channel.channel_id,
            video_id=video_id,
            captured_at="2026-07-15T10:00:00Z",
            observation_window="first_7_days",
            impressions_ctr=0.05,
            views=1_000,
        ),
    )


def _channel(tmp_path: Path) -> ChannelRef:
    root = tmp_path / "content" / "channels" / "demo"
    root.mkdir(parents=True)
    return ChannelRef(root=root, channel_id="demo")
