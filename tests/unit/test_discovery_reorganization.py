from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.intelligence.strategy.discovery import (
    DiscoveryIdea,
    DiscoveryResult,
    TavilyTopicDiscoveryProvider,
)


def test_discover_help_exposes_web_ideas_and_hides_legacy_alias() -> None:
    result = CliRunner().invoke(cli, ["discover", "--help"])

    assert result.exit_code == 0, result.output
    assert "  web-ideas " in result.output
    assert "  ideas " not in result.output


def test_legacy_discover_ideas_alias_warns(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "discover",
            "ideas",
            "missing-channel",
            "--prompt",
            "test topic",
        ],
    )

    assert result.exit_code != 0
    assert "discover ideas is deprecated; use discover web-ideas" in result.output


def test_tavily_discovery_provider_builds_strategy_ideas() -> None:
    provider = TavilyTopicDiscoveryProvider(
        api_key="test-key",
        search_client=lambda _payload, _key: {
            "results": [
                {
                    "title": "  The story behind the moon landing  ",
                    "content": "A source-backed angle for a historical documentary episode.",
                    "url": "https://example.com/moon-landing",
                    "score": 0.9,
                }
            ]
        },
    )

    result = provider.discover(
        channel_id="history-channel",
        prompt="Moon landing story",
        max_results=3,
    )

    assert isinstance(result, DiscoveryResult)
    assert result.channel_id == "history-channel"
    assert result.metadata["provider"] == "tavily"
    assert result.ideas == (
        DiscoveryIdea(
            idea_id="idea-001",
            title="The story behind the moon landing",
            summary="A source-backed angle for a historical documentary episode.",
            angle="A source-backed angle for a historical documentary episode.",
            source_urls=("https://example.com/moon-landing",),
            metadata={"provider_rank": 1, "score": 0.9, "publisher": "example.com"},
        ),
    )