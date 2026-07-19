from __future__ import annotations

import json
from pathlib import Path

import yaml
from click.testing import CliRunner

from obify.app.cli.main import cli


def test_strategy_audit_and_pilot_commands_emit_structured_reports(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    channel_strategy = channel / "strategy" / "channel-strategy.yaml"
    channel_strategy.parent.mkdir(parents=True)
    channel_strategy.write_text(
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
    runner = CliRunner()
    prefix = ["--content-root", str(tmp_path), "strategy"]

    audited = runner.invoke(cli, [*prefix, "audit", "demo", "--json"])
    pilot = runner.invoke(
        cli,
        [
            *prefix,
            "pilot",
            "demo",
            "--generated-at",
            "2026-07-15T12:00:00Z",
            "--json",
        ],
    )

    assert audited.exit_code == 0, audited.output
    assert json.loads(audited.output)["channel_id"] == "demo"
    assert pilot.exit_code == 0, pilot.output
    payload = json.loads(pilot.output)
    assert payload["mode"] == "dry_run"
    assert payload["gates"]["production_remains_independent"] is True
    assert (channel / payload["report_path"]).exists()


def test_strategy_migrate_is_dry_run_until_apply_is_explicit(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    lessons = channel / "analytics" / "lessons.yaml"
    lessons.parent.mkdir(parents=True)
    lessons.write_text(
        yaml.safe_dump({"channel_id": "demo", "lessons": []}, sort_keys=False),
        encoding="utf-8",
    )
    original = lessons.read_bytes()
    runner = CliRunner()
    prefix = ["--content-root", str(tmp_path), "strategy", "migrate", "demo"]

    planned = runner.invoke(cli, prefix)
    assert planned.exit_code == 0, planned.output
    assert "(dry-run)" in planned.output
    assert lessons.read_bytes() == original

    applied = runner.invoke(cli, [*prefix, "--apply"])
    assert applied.exit_code == 0, applied.output
    assert "(applied)" in applied.output
    migrated = yaml.safe_load(lessons.read_text(encoding="utf-8"))
    assert migrated["schema_version"] == 1
    assert migrated["document_version"] == 1


def test_strategy_recover_is_dry_run_until_apply_is_explicit(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    temporary = channel / "analytics" / "experiments.yaml.tmp"
    temporary.parent.mkdir(parents=True)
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
    runner = CliRunner()
    prefix = ["--content-root", str(tmp_path), "strategy", "recover", "demo"]

    planned = runner.invoke(cli, prefix)
    assert planned.exit_code == 0, planned.output
    assert temporary.exists()
    assert "complete_interrupted_write" in planned.output

    applied = runner.invoke(cli, [*prefix, "--apply"])
    assert applied.exit_code == 0, applied.output
    assert not temporary.exists()
    assert (channel / "analytics" / "experiments.yaml").exists()


def _channel(content_root: Path) -> Path:
    channel = content_root / "channels" / "demo"
    channel.mkdir(parents=True)
    return channel

