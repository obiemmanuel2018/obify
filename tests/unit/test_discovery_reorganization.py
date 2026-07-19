from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from obify.app.cli.main import cli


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


def test_legacy_tavily_imports_resolve_to_canonical_providers() -> None:
    from obify.discovery.providers.tavily import (
        TavilyResearchProvider as LegacyResearchProvider,
    )
    from obify.discovery.providers.tavily import (
        TavilyTopicDiscoveryProvider as LegacyTopicProvider,
    )
    from obify.discovery.topics.tavily import TavilyTopicDiscoveryProvider
    from obify.research.providers.tavily import TavilyResearchProvider

    assert LegacyTopicProvider is TavilyTopicDiscoveryProvider
    assert LegacyResearchProvider is TavilyResearchProvider
