from __future__ import annotations

from pathlib import Path

import yaml
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.intelligence.channel.channel_memory import load_channel_memory
from obify.intelligence.market.collection.profile import load_market_profile
from obify.storage.channels import ChannelRef


def _channel_root(content_root: Path, channel_id: str) -> Path:
    return content_root / "channels" / channel_id


def test_channel_scaffold_creates_complete_intelligence_configuration(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli,
        ["--content-root", str(tmp_path), "init", "channel", "demo"],
    )

    assert result.exit_code == 0, result.output
    channel_root = _channel_root(tmp_path, "demo")
    strategy_dir = channel_root / "strategy"
    expected_files = {
        "README.md",
        "channel-strategy.yaml",
        "market-profile.yaml",
    }
    assert {path.name for path in strategy_dir.iterdir()} == expected_files

    profile_path = strategy_dir / "market-profile.yaml"
    assert profile_path.exists()
    assert "OBIFY_YOUTUBE_PUBLIC_API_KEY" in profile_path.read_text(encoding="utf-8")
    assert "api_key" not in profile_path.read_text(encoding="utf-8")
    strategy_readme = (strategy_dir / "README.md").read_text(encoding="utf-8")
    assert (
        "Configure -> Scan -> Analyze -> Recommend -> Preview -> Select -> Produce -> Learn"
        in strategy_readme
    )
    assert "obify next-video demo" in strategy_readme
    assert "obify discover market-signals demo" in strategy_readme
    assert "Type `more`" in strategy_readme
    assert "content-backlog.yaml" in strategy_readme
    assert "--json --limit 9" in strategy_readme
    assert "obify strategy recommend demo" in strategy_readme
    assert "obify strategy preview demo" in strategy_readme
    assert "obify strategy select demo <opportunity-id>" in strategy_readme
    assert "obify youtube import-csv demo <youtube-studio.csv>" in strategy_readme
    assert "obify youtube connect demo" in strategy_readme
    assert "obify youtube status demo" in strategy_readme
    assert "obify youtube disconnect demo" in strategy_readme
    assert "obify youtube sync demo" in strategy_readme
    assert "rolling 90-day window" in strategy_readme
    scaffold_profile = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    assert scaffold_profile["channel_id"] == "demo"
    assert scaffold_profile["own_channel_id"] is None

    channel = ChannelRef(root=channel_root, channel_id="demo")
    memory = load_channel_memory(channel)
    assert memory is not None
    assert memory.strategy.channel_id == "demo"


def test_guided_market_profile_init_writes_valid_profile(tmp_path: Path) -> None:
    runner = CliRunner()
    created = runner.invoke(
        cli,
        ["--content-root", str(tmp_path), "init", "channel", "demo"],
    )
    assert created.exit_code == 0, created.output

    result = runner.invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "strategy",
            "market-profile",
            "init",
            "demo",
            "--niche",
            "practical personal finance",
            "--audience",
            "working adults",
            "--topic",
            "hidden fees",
            "--topic",
            "lifestyle inflation",
            "--query",
            "why fees keep people poor",
            "--region",
            "us",
            "--region",
            "GB",
            "--objective",
            "Find evidence-rich opportunities",
            "--own-channel-id",
            "UC1234567890123456789012",
            "--force",
        ],
    )

    assert result.exit_code == 0, result.output
    loaded = load_market_profile(
        ChannelRef(root=_channel_root(tmp_path, "demo"), channel_id="demo")
    )
    assert loaded is not None
    assert loaded.profile.niche == "practical personal finance"
    assert loaded.profile.audience == "working adults"
    assert loaded.profile.seed_topics == ("hidden fees", "lifestyle inflation")
    assert loaded.profile.seed_queries == ("why fees keep people poor",)
    assert loaded.profile.regions == ("US", "GB")
    assert loaded.profile.own_channel_id == "UC1234567890123456789012"
