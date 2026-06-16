from pathlib import Path
import json
import shutil
from types import SimpleNamespace
import yaml
import pytest
from click.testing import CliRunner
from unittest.mock import patch

import click
from obify.cli.main import cli
from obify.cli.research_commands import _research_settings_for_story
from obify.core.settings import ResearchSettings, Settings
from obify.cli.script_commands import _ScriptDevelopmentLoader
from obify.core.transcription import Word
from obify.generation.timing import (
    VoiceoverAlignmentEntry,
    write_voiceover_alignment_cache,
)
from obify.renderers.base import FakeRenderer


def _make_video(base: Path, slug: str = "v") -> Path:
    d = base / slug
    (d / "assets" / "voiceover").mkdir(parents=True)
    (d / "assets" / "stills").mkdir(parents=True)
    (d / "assets" / "voiceover" / "vo.mp3").write_bytes(b"x")
    (d / "assets" / "stills" / "img.png").write_bytes(b"x")
    (d / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": slug,
                "slug": slug,
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": "assets/voiceover/vo.mp3",
                        "visual": {"type": "still", "path": "assets/stills/img.png"},
                    },
                ],
            }
        )
    )
    return d


def _make_unapproved_generation_video(base: Path, slug: str = "v") -> Path:
    d = base / slug
    for subdir in (
        "assets/voiceover",
        "assets/stills",
        "assets/motion",
        "assets/music",
        "assets/sfx",
    ):
        (d / subdir).mkdir(parents=True)
    (d / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": slug,
                "slug": slug,
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/s1.png",
                            "generation": {"provider": "fake", "prompt": "Product"},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/s1.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {
                                "provider": "fake",
                                "preset": "slow_product_push",
                            },
                        },
                    },
                ],
                "audio": {
                    "music": [
                        {
                            "path": "assets/music/s1.mp3",
                            "generation": {"provider": "fake", "prompt": "Ambient bed"},
                        }
                    ],
                    "sound_effects": [
                        {
                            "path": "assets/sfx/s1.mp3",
                            "generation": {"provider": "fake", "prompt": "Impact"},
                        }
                    ],
                },
            }
        )
    )
    return d


@pytest.fixture
def stub_duration(monkeypatch):
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 2.0)


def test_validate_command_succeeds(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    result = runner.invoke(cli, ["validate", str(v)])
    assert result.exit_code == 0, result.output
    assert "OK" in result.output or "valid" in result.output.lower()
    assert "Anchor validation" in result.output


def test_validate_command_reports_strict_anchor_timing(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    manifest = yaml.safe_load((v / "manifest.yaml").read_text(encoding="utf-8"))
    manifest["scenes"][0].pop("visual")
    manifest["scenes"][0]["visuals"] = [
        {
            "id": "s1_clip_01",
            "type": "generated_still",
            "output": "assets/stills/img.png",
            "generation": {"prompt": "first"},
            "anchor": "He waited",
        },
        {
            "id": "s1_clip_02",
            "type": "generated_still",
            "output": "assets/stills/img.png",
            "generation": {"prompt": "second"},
            "anchor": "everything changed",
        },
    ]
    (v / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    write_voiceover_alignment_cache(
        v,
        [
            VoiceoverAlignmentEntry(
                scene_id="s1",
                voiceover="assets/voiceover/vo.mp3",
                duration_sec=5.0,
                words=(
                    Word(start=0.0, end=0.5, text="He"),
                    Word(start=0.5, end=1.0, text="waited."),
                    Word(start=2.0, end=2.5, text="everything"),
                    Word(start=2.5, end=5.0, text="changed."),
                ),
            )
        ],
    )
    monkeypatch.setattr(
        "obify.core.anchor_validation.probe_duration_sec", lambda path: 5.0
    )
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 5.0)

    runner = CliRunner()
    result = runner.invoke(cli, ["validate", str(v)])

    assert result.exit_code == 0, result.output
    assert "Anchor validation: 2 anchors across 1 scenes" in result.output
    assert "s1_clip_01: start=0.00s, duration=2.00s" in result.output
    assert "s1_clip_02: start=2.00s, duration=3.00s" in result.output


def test_validate_command_fails_when_anchor_would_fall_back(
    tmp_path: Path, monkeypatch
):
    v = _make_video(tmp_path)
    manifest = yaml.safe_load((v / "manifest.yaml").read_text(encoding="utf-8"))
    manifest["scenes"][0].pop("visual")
    manifest["scenes"][0]["visuals"] = [
        {
            "id": "s1_clip_01",
            "type": "generated_still",
            "output": "assets/stills/img.png",
            "generation": {"prompt": "first"},
            "anchor": "missing phrase",
        },
        {
            "id": "s1_clip_02",
            "type": "generated_still",
            "output": "assets/stills/img.png",
            "generation": {"prompt": "second"},
            "anchor": "everything changed",
        },
    ]
    (v / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    write_voiceover_alignment_cache(
        v,
        [
            VoiceoverAlignmentEntry(
                scene_id="s1",
                voiceover="assets/voiceover/vo.mp3",
                duration_sec=5.0,
                words=(
                    Word(start=0.0, end=0.5, text="first."),
                    Word(start=2.0, end=2.5, text="everything"),
                    Word(start=2.5, end=5.0, text="changed."),
                ),
            )
        ],
    )
    monkeypatch.setattr(
        "obify.core.anchor_validation.probe_duration_sec", lambda path: 5.0
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["validate", str(v)])

    assert result.exit_code == 1
    assert "anchor phrase was not found" in result.output
    assert "visual anchors failed strict timing validation" in result.output


def test_validate_command_fails_on_missing_asset(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    (v / "assets" / "voiceover" / "vo.mp3").unlink()
    runner = CliRunner()
    result = runner.invoke(cli, ["validate", str(v)])
    assert result.exit_code != 0
    assert "not found" in result.output.lower() or "error" in result.output.lower()


def test_render_readiness_command_reports_ready(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    runner = CliRunner()
    result = runner.invoke(cli, ["render", "readiness", str(v)])

    assert result.exit_code == 0, result.output
    assert "Render readiness" in result.output
    assert "OK: render is ready" in result.output
    assert "Scenes: 1" in result.output


def test_research_readiness_command_reports_manual_ready(tmp_path: Path):
    settings = tmp_path / "settings.yaml"
    settings.write_text("research:\n  provider: manual\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli, ["--settings", str(settings), "research", "readiness"]
    )

    assert result.exit_code == 0, result.output
    assert "Research readiness: ready" in result.output
    assert "provider: manual" in result.output


def test_research_readiness_command_reports_gpt_researcher_blocked(
    tmp_path: Path, monkeypatch
):
    import importlib.metadata

    def missing_package(name):
        del name
        raise importlib.metadata.PackageNotFoundError

    monkeypatch.setattr("importlib.metadata.version", missing_package)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    settings = tmp_path / "settings.yaml"
    settings.write_text("research:\n  provider: gpt_researcher\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli, ["--settings", str(settings), "research", "readiness"]
    )

    assert result.exit_code == 1
    assert "Research readiness: blocked" in result.output
    assert "gpt-researcher package is required" in result.output
    assert "OPENAI_API_KEY is required" in result.output
    assert "TAVILY_API_KEY is required" in result.output


def test_research_run_stamps_cutoff_for_news_channel_default(
    tmp_path: Path, monkeypatch
):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: News Desk\n"
        "content:\n"
        "  mode: news\n"
        "  default_format: reported_update\n",
        encoding="utf-8",
    )
    (video / "story.md").write_text(
        "# Story\n\nA developing headline.", encoding="utf-8"
    )
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        f"content_root: {content.as_posix()}\n"
        "research:\n"
        "  provider: gpt_researcher\n",
        encoding="utf-8",
    )
    captured = {}

    class FakeResearchService:
        def __init__(self, provider):
            del provider

        async def research(self, request):
            captured["request"] = request
            return SimpleNamespace(sources=(), claims=(), media_candidates=())

    monkeypatch.setattr(
        "obify.cli.research_commands._research_readiness", lambda settings: ()
    )
    monkeypatch.setattr(
        "obify.cli.research_commands.GPTResearcherProvider", lambda settings: object()
    )
    monkeypatch.setattr(
        "obify.cli.research_commands.ResearchService", FakeResearchService
    )

    result = CliRunner().invoke(
        cli,
        ["--settings", str(settings), "research", "run", "episode-01"],
    )

    story_text = (video / "story.md").read_text(encoding="utf-8")
    assert result.exit_code == 0, result.output
    assert "reporting_cutoff:" in result.output
    assert captured["request"].content_mode == "news"
    assert captured["request"].format_profile == "reported_update"
    assert captured["request"].reporting_cutoff
    assert captured["request"].reporting_cutoff.endswith("Z")
    assert "reporting_cutoff:" in story_text
    assert captured["request"].reporting_cutoff in story_text
    assert "A developing headline." in story_text


def test_discover_episode_command_is_removed(tmp_path: Path):
    settings = tmp_path / "settings.yaml"
    settings.write_text(f"content_root: {tmp_path.as_posix()}\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        ["--settings", str(settings), "discover", "episode", "episode-01"],
    )

    assert result.exit_code == 2
    assert "No such command 'episode'" in result.output


def test_discover_topics_help_uses_limit_option(tmp_path: Path):
    settings = tmp_path / "settings.yaml"
    settings.write_text(f"content_root: {tmp_path.as_posix()}\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        ["--settings", str(settings), "discover", "topics", "--help"],
    )

    assert result.exit_code == 0
    assert "--limit" in result.output
    assert "--max-topics" not in result.output


def test_discover_topics_writes_ranked_shortlist(tmp_path: Path, monkeypatch):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: News Desk\n"
        "channel:\n"
        "  mode: discovery_led\n"
        "  beat: global economy\n"
        "content:\n"
        "  mode: news\n"
        "  default_format: reported_update\n",
        encoding="utf-8",
    )
    (video / "story.md").write_text("# Episode Brief\n\nPlaceholder.", encoding="utf-8")
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        f"content_root: {content.as_posix()}\n"
        "research:\n"
        "  provider: gpt_researcher\n",
        encoding="utf-8",
    )
    captured = {}

    class FakeResearchService:
        def __init__(self, provider):
            del provider

        async def research(self, request):
            captured["request"] = request
            return SimpleNamespace(
                request=request,
                report=(
                    "## Topic 1: Tariff uncertainty returns\n\n"
                    "Why it matters: Importers face planning risk.\n\n"
                    "## Topic 2: Rare earth controls tighten\n\n"
                    "Why it matters: Supply chains feel pressure."
                ),
                sources=(),
            )

    monkeypatch.setattr(
        "obify.cli.discover_commands._topic_discovery_readiness", lambda settings: ()
    )

    def fake_tavily_provider(settings, **kwargs):
        del settings
        progress = kwargs.get("progress_callback")
        if progress:
            progress("planning", {"query_count": 2, "max_topics": 2})
            progress(
                "search_start",
                {"index": 1, "total": 2, "query": "rare earths latest news"},
            )
            progress(
                "search_done",
                {
                    "index": 1,
                    "total": 2,
                    "query": "rare earths latest news",
                    "result_count": 4,
                },
            )
            progress("ranking", {"response_count": 2})
            progress("complete", {"topic_count": 2, "candidate_count": 8})
        return object()

    monkeypatch.setattr(
        "obify.cli.discover_commands.TavilyTopicDiscoveryProvider", fake_tavily_provider
    )
    monkeypatch.setattr(
        "obify.cli.discover_commands.ResearchService", FakeResearchService
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings),
            "discover",
            "topics",
            "episode-01",
            "--query",
            "rare earths",
            "--limit",
            "2",
        ],
    )

    topics_text = (video / "cache" / "research" / "topics.md").read_text(
        encoding="utf-8"
    )
    topics_json = json.loads(
        (video / "cache" / "research" / "topics.json").read_text(encoding="utf-8")
    )
    assert result.exit_code == 0, result.output
    assert "Topic discovery complete" in result.output
    assert "provider: tavily" in result.output
    assert "Tavily: running 2 news search queries" in result.output
    assert "Tavily: searching 1/2 - rare earths latest news" in result.output
    assert "Tavily: query 1/2 returned 4 results" in result.output
    assert "Tavily: built 2 topics from 8 candidates" in result.output
    assert "1. Tariff uncertainty returns" in result.output
    assert captured["request"].metadata["discovery_stage"] == "topics"
    assert captured["request"].metadata["max_topics"] == 2
    assert captured["request"].metadata["query_focus"] == "rare earths"
    assert captured["request"].metadata.get("query_override") is None
    assert "# Discovery Topics" in topics_text
    assert topics_json[1]["title"] == "Rare earth controls tighten"


def test_discover_topics_uses_research_discovery_config(tmp_path: Path, monkeypatch):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: News Desk\n"
        "channel:\n"
        "  mode: discovery_led\n"
        "  beat: global economy\n"
        "content:\n"
        "  mode: news\n"
        "  default_format: reported_update\n"
        "research:\n"
        "  discovery:\n"
        "    depth: quick\n"
        "    max_topics: 3\n",
        encoding="utf-8",
    )
    (video / "story.md").write_text("# Episode Brief\n\nPlaceholder.", encoding="utf-8")
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        f"content_root: {content.as_posix()}\n"
        "research:\n"
        "  provider: gpt_researcher\n"
        "  depth: deep\n",
        encoding="utf-8",
    )
    captured = {}

    class FakeResearchService:
        def __init__(self, provider):
            captured["provider"] = provider

        async def research(self, request):
            captured["request"] = request
            return SimpleNamespace(
                request=request,
                report=(
                    "## Topic 1: One\n\nEvidence.\n\n"
                    "## Topic 2: Two\n\nEvidence.\n\n"
                    "## Topic 3: Three\n\nEvidence."
                ),
                sources=(),
            )

    def fake_provider(research_settings, **kwargs):
        del kwargs
        captured["settings"] = research_settings
        return object()

    monkeypatch.setattr(
        "obify.cli.discover_commands._topic_discovery_readiness", lambda settings: ()
    )
    monkeypatch.setattr(
        "obify.cli.discover_commands.TavilyTopicDiscoveryProvider", fake_provider
    )
    monkeypatch.setattr(
        "obify.cli.discover_commands.ResearchService", FakeResearchService
    )

    result = CliRunner().invoke(
        cli,
        ["--settings", str(settings), "discover", "topics", "episode-01"],
    )

    assert result.exit_code == 0, result.output
    assert captured["request"].metadata["max_topics"] == 3
    assert captured["settings"].depth == "quick"
    assert "topics: 3" in result.output


def test_discover_topics_extracts_topics_from_wrapped_gpt_researcher_report(
    tmp_path: Path,
    monkeypatch,
):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: News Desk\n"
        "channel:\n"
        "  mode: discovery_led\n"
        "  beat: global economy\n"
        "research:\n"
        "  discovery: {}\n",
        encoding="utf-8",
    )
    (video / "story.md").write_text("# Episode Brief\n\nPlaceholder.", encoding="utf-8")
    settings = tmp_path / "settings.yaml"
    settings.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    class FakeResearchService:
        def __init__(self, provider):
            del provider

        async def research(self, request):
            return SimpleNamespace(
                request=request,
                report=(
                    "### Topic 1: Research shortlist\n\n"
                    "This synthetic wrapper should be ignored.\n\n"
                    "# Comprehensive Research Report\n\n"
                    "## Topic Shortlist\n\n"
                    "### ## Topic 1: Tariff talks stall\n\n"
                    "Why it matters: Importers face planning risk.\n\n"
                    "### ## Topic 2: Chip controls tighten\n\n"
                    "Why it matters: AI supply chains feel pressure.\n\n"
                    "### ## Topic 3: Deflation risk rises\n\n"
                    "Why it matters: Global markets may feel drag.\n\n"
                    "## Conclusion\n\n"
                    "This should not become topic body."
                ),
                sources=(),
            )

    monkeypatch.setattr(
        "obify.cli.discover_commands._topic_discovery_readiness", lambda settings: ()
    )
    monkeypatch.setattr(
        "obify.cli.discover_commands.TavilyTopicDiscoveryProvider",
        lambda settings, **kwargs: object(),
    )
    monkeypatch.setattr(
        "obify.cli.discover_commands.ResearchService", FakeResearchService
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings),
            "discover",
            "topics",
            "episode-01",
            "--limit",
            "3",
        ],
    )

    topics_json = json.loads(
        (video / "cache" / "research" / "topics.json").read_text(encoding="utf-8")
    )
    assert result.exit_code == 0, result.output
    assert "topics: 3" in result.output
    assert [topic["title"] for topic in topics_json] == [
        "Tariff talks stall",
        "Chip controls tighten",
        "Deflation risk rises",
    ]
    assert "Conclusion" not in topics_json[-1]["body"]


def test_discover_select_writes_selected_topic_to_story(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    cache = video / "cache" / "research"
    cache.mkdir(parents=True)
    (channel / "channel.yaml").write_text("name: News Desk\n", encoding="utf-8")
    (video / "story.md").write_text("# Episode Brief\n\nPlaceholder.", encoding="utf-8")
    (cache / "topics.json").write_text(
        json.dumps(
            [
                {
                    "index": 1,
                    "title": "Tariff uncertainty returns",
                    "body": "Importers face risk.",
                },
                {
                    "index": 2,
                    "title": "Rare earth controls tighten",
                    "body": "Supply chains feel pressure.",
                },
            ],
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    settings = tmp_path / "settings.yaml"
    settings.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings),
            "discover",
            "select",
            "episode-01",
            "--topic",
            "2",
        ],
    )

    story_text = (video / "story.md").read_text(encoding="utf-8")
    research_text = (video / "research.md").read_text(encoding="utf-8")
    assert result.exit_code == 0, result.output
    assert "Topic selected" in result.output
    assert "topic: 2. Rare earth controls tighten" in result.output
    assert "research updated:" in result.output
    assert "## Selected Topic 2: Rare earth controls tighten" not in story_text
    assert "## Selected Topic 2: Rare earth controls tighten" in research_text
    assert "### Topic Notes" in research_text
    assert "Supply chains feel pressure." in research_text


def test_discover_select_writes_clean_structured_topic_seed(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    cache = video / "cache" / "research"
    cache.mkdir(parents=True)
    (channel / "channel.yaml").write_text("name: News Desk\n", encoding="utf-8")
    (video / "story.md").write_text("# Episode Brief\n\nPlaceholder.", encoding="utf-8")
    noisy_body = (
        "Why it matters: NewsPoliticsTechFact CheckSports Global Iran WarRussia-UkraineMiddle East"
        " FacebookInstagramThreadsYouTubeRedditTikTokTwitter/X Extra Newsletters "
        + ("navigation " * 140)
        + "\n\nFreshness: Thu, 04 Jun 2026 11:55:00 GMT\n\n"
        "Evidence: Source [source_05] reports this development: https://www.newsweek.com/full-list-countries-hit-new-us-tariffs-money-12030908\n\n"
        "Visual potential: Use source imagery or maps after editorial review.\n\n"
        "Uncertainty: Verify details with primary or additional reporting before scripting.\n\n"
        "Sources: [source_05] https://www.newsweek.com/full-list-countries-hit-new-us-tariffs-money-12030908"
    )
    mojibake_dash = "—".encode("utf-8").decode("latin1")
    (cache / "topics.json").write_text(
        json.dumps(
            [
                {
                    "index": 5,
                    "title": f"List of nations hit by new U.S. tariffs{mojibake_dash}what it means - Newsweek",
                    "body": noisy_body,
                },
            ],
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    settings = tmp_path / "settings.yaml"
    settings.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings),
            "discover",
            "select",
            "episode-01",
            "--topic",
            "5",
        ],
    )

    story_text = (video / "story.md").read_text(encoding="utf-8")
    research_text = (video / "research.md").read_text(encoding="utf-8")
    assert result.exit_code == 0, result.output
    assert (
        "## Selected Topic 5: List of nations hit by new U.S. tariffs—what it means - Newsweek"
        not in story_text
    )
    assert (
        "## Selected Topic 5: List of nations hit by new U.S. tariffs—what it means - Newsweek"
        in research_text
    )
    assert f"tariffs{mojibake_dash}what" not in research_text
    assert "### Freshness" in research_text
    assert "Thu, 04 Jun 2026 11:55:00 GMT" in research_text
    assert "### Evidence Seed" in research_text
    assert "### Source URLs" in research_text
    assert (
        "https://www.newsweek.com/full-list-countries-hit-new-us-tariffs-money-12030908"
        in research_text
    )
    assert "NewsPoliticsTechFact" not in research_text
    assert "navigation navigation navigation" not in research_text


def test_research_settings_for_story_uses_channel_time_window(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: News Desk\n" "research:\n" "  time_window: weekly\n",
        encoding="utf-8",
    )
    story = video / "story.md"
    story.write_text("# Story\n\nA developing headline.", encoding="utf-8")

    research = _research_settings_for_story(
        Settings(research=ResearchSettings(time_window="daily")),
        story,
    )

    assert research.time_window == "weekly"


def test_research_settings_for_story_uses_channel_depth_overrides(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: News Desk\n"
        "research:\n"
        "  depth: quick\n"
        "  discovery:\n"
        "    depth: standard\n"
        "    max_topics: 4\n"
        "  selected_topic:\n"
        "    depth: deep\n",
        encoding="utf-8",
    )
    story = video / "story.md"
    story.write_text(
        "# Story\n\n# Discovery Result\n\n## Selected Topic 2: Tariffs\n\nEvidence.",
        encoding="utf-8",
    )

    base = Settings(research=ResearchSettings(depth="standard"))

    assert _research_settings_for_story(base, story).depth == "quick"
    assert (
        _research_settings_for_story(base, story, stage="discovery").depth == "standard"
    )
    assert (
        _research_settings_for_story(base, story, stage="selected_topic").depth
        == "deep"
    )


def test_research_run_passes_selected_topic_urls_to_provider(
    tmp_path: Path, monkeypatch
):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text("name: News Desk\n", encoding="utf-8")
    story = video / "story.md"
    story.write_text("# Story\n\nProducer should make this clear.", encoding="utf-8")
    (video / "research.md").write_text(
        "# Discovery Result\n\n"
        "## Selected Topic 1: Rare earth talks\n\n"
        "Sources: https://www.reuters.com/world/china/rare-earth-talks\n",
        encoding="utf-8",
    )
    (video / "source-material.md").write_text(
        "# Source Material\n\nhttps://www.ustr.gov/official-brief\n",
        encoding="utf-8",
    )
    settings = tmp_path / "settings.yaml"
    settings.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")
    captured = {}

    class FakeResearchService:
        def __init__(self, provider):
            del provider

        async def research(self, request):
            captured["request"] = request
            return SimpleNamespace(
                sources=(),
                claims=(),
                media_candidates=(),
            )

    monkeypatch.setattr(
        "obify.cli.research_commands._research_readiness", lambda settings: ()
    )
    monkeypatch.setattr(
        "obify.cli.research_commands.GPTResearcherProvider", lambda settings: object()
    )
    monkeypatch.setattr(
        "obify.cli.research_commands.ResearchService", FakeResearchService
    )

    result = CliRunner().invoke(
        cli,
        ["--settings", str(settings), "research", "run", "episode-01"],
    )

    assert result.exit_code == 0, result.output
    assert captured["request"].query == "Rare earth talks"
    assert captured["request"].metadata["discovery_stage"] == "selected_topic"
    assert captured["request"].metadata["research"]["source_urls"] == [
        "https://www.reuters.com/world/china/rare-earth-talks",
        "https://www.ustr.gov/official-brief",
    ]


def test_research_settings_for_story_rejects_invalid_channel_time_window(
    tmp_path: Path,
):
    content = tmp_path / "content"
    channel = content / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: News Desk\n" "research:\n" "  time_window: rolling_week\n",
        encoding="utf-8",
    )
    story = video / "story.md"
    story.write_text("# Story\n\nA developing headline.", encoding="utf-8")

    with pytest.raises(click.ClickException, match="research.time_window"):
        _research_settings_for_story(Settings(), story)


def test_generate_plan_command_prints_generated_assets(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "generation": {
                    "defaults": {
                        "motion": {
                            "provider": "fal",
                            "model": "wan-2.7-i2v",
                            "duration": 5,
                        },
                    },
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/img.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {"prompt": "slow push-in"},
                        },
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "plan", str(v)])

    assert result.exit_code == 0, result.output
    assert "Generation plan" in result.output
    assert "motion" in result.output
    assert "assets/motion/s1.mp4" in result.output
    assert "fal/wan-2.7-i2v" in result.output
    assert "using script/manifest duration hints" in result.output


def test_generate_cost_command_reports_measured_voiceover_timing(tmp_path: Path):
    from obify.generation.timing import (
        VoiceoverTimingEntry,
        write_voiceover_timing_cache,
    )

    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "assets" / "voiceover" / "s1.mp3").write_bytes(b"voice")
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/img.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {"provider": "fal", "model": "wan-2.7-i2v"},
                        },
                    },
                ],
            }
        )
    )
    write_voiceover_timing_cache(
        v,
        [
            VoiceoverTimingEntry(
                scene_id="s1", voiceover="assets/voiceover/s1.mp3", duration_sec=10.2
            )
        ],
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "cost", str(v)])

    assert result.exit_code == 0, result.output
    assert "Generation cost estimate" in result.output
    assert "Timing: locked to measured voiceover" in result.output


def test_characters_sync_status_and_generate(tmp_path: Path):
    v = tmp_path / "v"
    v.mkdir()
    (v / "script.md").write_text(
        """## Scene 01

Characters:
shiphrah

Voiceover:
Story.

Visual:
Ancient courtyard.
""",
        encoding="utf-8",
    )

    runner = CliRunner()
    synced = runner.invoke(cli, ["characters", "sync", str(v)])
    assert synced.exit_code == 0, synced.output
    assert "shiphrah" in synced.output
    assert (v / "inputs" / "references" / "characters.yaml").exists()

    status = runner.invoke(cli, ["characters", "status", str(v)])
    assert status.exit_code == 1
    assert "blocked" in status.output
    assert "characters generate" in status.output

    generated = runner.invoke(
        cli, ["characters", "generate", str(v), "--provider", "fake"]
    )
    assert generated.exit_code == 0, generated.output
    approved = v / "assets" / "references" / "characters" / "shiphrah" / "approved.png"
    assert approved.exists()

    ready = runner.invoke(cli, ["characters", "status", str(v)])
    assert ready.exit_code == 0, ready.output
    assert "ready" in ready.output


def test_generate_all_dry_run_prints_jobs_without_cache(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/img.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {"provider": "fal", "model": "wan-2.7-i2v"},
                        },
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "all", str(v), "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "Generation dry run" in result.output
    assert "pending" in result.output
    assert not (v / "cache" / "generation").exists()


def test_generate_readiness_command_reports_ready_with_fake_provider(tmp_path: Path):
    v = tmp_path / "v"
    v.mkdir()
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/s1.png",
                            "generation": {
                                "provider": "fake",
                                "prompt": "Premium sneaker",
                            },
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/s1.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {"provider": "fake", "prompt": "slow push"},
                        },
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "readiness", str(v), "--provider", "fake"])

    assert result.exit_code == 0, result.output
    assert "Generation readiness" in result.output
    assert "OK: generation is ready" in result.output
    assert "still=1" in result.output


def test_generate_all_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "assets" / "stills" / "img.png").write_bytes(b"source")
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/img.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {"provider": "fal", "model": "wan-2.7-i2v"},
                        },
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["generate", "all", str(v), "--provider", "fake", "--allow-unapproved-plan"],
    )

    assert result.exit_code == 0, result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "motion" / "s1.mp4").exists()


def test_generate_all_scene_only_writes_selected_assets_and_scoped_summary(
    tmp_path: Path,
):
    v = tmp_path / "v"
    v.mkdir()
    scenes = []
    for scene_id in ("scene_01", "scene_02"):
        scenes.append(
            {
                "id": scene_id,
                "duration_sec": 2,
                "voiceover": {
                    "type": "generated",
                    "output": f"assets/voiceover/{scene_id}.mp3",
                    "generation": {
                        "provider": "fake",
                        "text": f"Voiceover for {scene_id}.",
                    },
                },
                "visual": {
                    "type": "generated_still",
                    "output": f"assets/stills/{scene_id}.png",
                    "generation": {
                        "provider": "fake",
                        "prompt": f"Still for {scene_id}.",
                    },
                },
            }
        )
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": scenes,
            }
        ),
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "generate",
            "all",
            str(v),
            "--scene",
            "scene_01",
            "--provider",
            "fake",
            "--allow-unapproved-plan",
        ],
    )

    assert result.exit_code == 0, result.output
    assert (v / "assets" / "voiceover" / "scene_01.mp3").exists()
    assert (v / "assets" / "stills" / "scene_01.png").exists()
    assert not (v / "assets" / "voiceover" / "scene_02.mp3").exists()
    assert not (v / "assets" / "stills" / "scene_02.png").exists()
    assert (
        v / "cache" / "generation" / "scenes" / "scene_01" / "summary.json"
    ).exists()
    assert not (v / "cache" / "generation" / "summary.json").exists()


def test_generate_all_uses_configured_provider_routing_without_override(
    tmp_path: Path,
    monkeypatch,
):
    from obify.generation.providers import fake_provider_registry

    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "generation": {
                    "defaults": {
                        "voiceover": {"provider": "fake"},
                        "stills": {"provider": "fake"},
                        "motion": {"provider": "fake"},
                    },
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"text": "Hello."},
                        },
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/s1.png",
                            "generation": {"prompt": "Premium sneaker"},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/s1.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {"preset": "slow_product_push"},
                        },
                    },
                ],
            }
        )
    )
    monkeypatch.setattr(
        "obify.cli.generation_commands._generation_provider_registry",
        lambda settings, provider_override=None: fake_provider_registry(),
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "all", str(v), "--allow-unapproved-plan"])

    assert result.exit_code == 0, result.output
    assert "Generation run" in result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "voiceover" / "s1.mp3").exists()
    assert (v / "assets" / "stills" / "s1.png").exists()
    assert (v / "assets" / "motion" / "s1.mp4").exists()


@pytest.mark.parametrize(
    "asset_command,label",
    [
        ("voiceover", "Voiceover generation"),
        ("stills", "Still generation"),
        ("motion", "Motion generation"),
        ("music", "Music generation"),
        ("sfx", "Sound effect generation"),
    ],
)
def test_individual_generation_commands_block_unapproved_manifests_by_default(
    tmp_path: Path,
    asset_command: str,
    label: str,
):
    v = _make_unapproved_generation_video(tmp_path)
    runner = CliRunner()
    result = runner.invoke(
        cli, ["generate", asset_command, str(v), "--provider", "fake"]
    )

    assert result.exit_code == 1, result.output
    assert "manifest is not ready for generation" in result.output
    assert label not in result.output
    assert not (v / "cache" / "generation" / "summary.json").exists()


def test_generate_voiceover_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "visual": {"type": "still", "path": "assets/stills/img.png"},
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "generate",
            "voiceover",
            str(v),
            "--provider",
            "fake",
            "--allow-unapproved-plan",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Voiceover generation" in result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "voiceover" / "s1.mp3").exists()


def test_generate_stills_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/s1.png",
                            "generation": {
                                "provider": "fake",
                                "prompt": "Premium sneaker",
                            },
                        },
                        "voiceover": "assets/voiceover/vo.mp3",
                        "visual": {"type": "still", "path": "assets/stills/s1.png"},
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["generate", "stills", str(v), "--provider", "fake", "--allow-unapproved-plan"],
    )

    assert result.exit_code == 0, result.output
    assert "Still generation" in result.output
    assert "preparing still for s1" in result.output
    assert "s1 / still / fake: writing fixture" in result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "stills" / "s1.png").exists()


def test_script_development_loader_prints_agent_progress(capsys):
    with _ScriptDevelopmentLoader("anthropic") as loader:
        loader.update({"event": "content_block_start", "block_type": "thinking"})
        loader.update(
            {
                "event": "content_block_start",
                "block_type": "tool_use",
                "tool": "Read",
            }
        )
        loader.update({"event": "structured_output"})

    output = capsys.readouterr().out

    assert "developing script with Claude" in output
    assert "analyzing story" in output
    assert "checking context with Read" in output
    assert "building final script structure" in output


def test_script_development_loader_prints_role_agent_context(capsys):
    with _ScriptDevelopmentLoader("openai", "gpt-5.5") as loader:
        loader.update({"event": "development_role_start", "stage": "story_editor"})
        loader.update(
            {
                "event": "stage_start",
                "provider": "openai",
                "model": "gpt-5.5",
                "stage": "story_editor",
            }
        )
        loader.update({"event": "content_block_start", "block_type": "thinking"})
        loader.update(
            {"event": "stage_result", "provider": "openai", "stage": "story_editor"}
        )
        loader.update({"event": "development_role_complete", "stage": "story_editor"})

    output = capsys.readouterr().out

    assert "running story editor agent" in output
    assert "calling story editor agent with openai gpt-5.5" in output
    assert "story editor agent: analyzing story" in output
    assert "story editor agent returned output" in output
    assert "completed story editor agent" in output


def test_generation_stage_formats_provider_context():
    from obify.cli.script_commands import _generation_stage_from_event

    assert (
        _generation_stage_from_event(
            {
                "event": "provider_upload",
                "provider": "fal",
                "asset_type": "still",
                "scene_id": "scene-01",
                "stage": "uploading character references",
            }
        )
        == "scene-01 / still / fal: uploading character references"
    )


def test_generate_motion_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover" / "vo.mp3").write_bytes(
        b'obify fake generation\n{"asset_type": "voiceover", "prompt": "A calm voiceover."}'
    )
    (v / "assets" / "stills" / "img.png").write_bytes(b"source")
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": "assets/voiceover/vo.mp3",
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/img.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {
                                "provider": "fake",
                                "preset": "slow_product_push",
                            },
                        },
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["generate", "motion", str(v), "--provider", "fake", "--allow-unapproved-plan"],
    )

    assert result.exit_code == 0, result.output
    assert "Motion generation" in result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "motion" / "s1.mp4").exists()


def test_generate_music_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "assets" / "music").mkdir(parents=True)
    (v / "assets" / "voiceover" / "vo.mp3").write_bytes(
        b'obify fake generation\n{"asset_type": "voiceover", "prompt": "A calm voiceover."}'
    )
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": "assets/voiceover/vo.mp3",
                        "visual": {"type": "still", "path": "assets/stills/img.png"},
                    },
                ],
                "audio": {
                    "music": [
                        {
                            "path": "assets/music/main.mp3",
                            "generation": {
                                "provider": "fake",
                                "prompt": "cinematic bed",
                            },
                        },
                    ],
                },
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["generate", "music", str(v), "--provider", "fake", "--allow-unapproved-plan"],
    )

    assert result.exit_code == 0, result.output
    assert "Music generation" in result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "music" / "main.mp3").exists()


def test_generate_sfx_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "assets" / "sfx").mkdir(parents=True)
    (v / "assets" / "voiceover" / "vo.mp3").write_bytes(
        b'obify fake generation\n{"asset_type": "voiceover", "prompt": "A calm voiceover."}'
    )
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": "assets/voiceover/vo.mp3",
                        "visual": {"type": "still", "path": "assets/stills/img.png"},
                    },
                ],
                "audio": {
                    "sound_effects": [
                        {
                            "path": "assets/sfx/impact.mp3",
                            "duration_sec": 2,
                            "generation": {
                                "provider": "fake",
                                "prompt": "cinematic impact",
                            },
                        },
                    ],
                },
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["generate", "sfx", str(v), "--provider", "fake", "--allow-unapproved-plan"],
    )

    assert result.exit_code == 0, result.output
    assert "Sound effect generation" in result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "sfx" / "impact.mp3").exists()


def test_generate_all_max_cost_blocks_generation(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/s1.png",
                            "generation": {
                                "provider": "fake",
                                "prompt": "Premium sneaker",
                            },
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/s1.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {
                                "provider": "fake",
                                "preset": "slow_product_push",
                            },
                        },
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "generate",
            "all",
            str(v),
            "--provider",
            "fake",
            "--max-cost",
            "0.01",
            "--allow-unapproved-plan",
        ],
    )

    assert result.exit_code != 0
    assert "exceeds limit" in result.output
    assert not (v / "assets" / "motion" / "s1.mp4").exists()


def test_batch_generate_with_fake_provider_writes_outputs(tmp_path: Path):
    channel = tmp_path / "channel"
    video = channel / "videos" / "v1"
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "motion").mkdir(parents=True)
    (video / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v1",
                "slug": "v1",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/s1.png",
                            "generation": {"provider": "fake", "prompt": "Product"},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/s1.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {
                                "provider": "fake",
                                "preset": "slow_product_push",
                            },
                        },
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "batch-generate",
            str(channel),
            "--provider",
            "fake",
            "--allow-unapproved-plan",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Batch generation" in result.output
    assert "v1" in result.output
    assert (video / "assets" / "motion" / "s1.mp4").exists()


def test_build_command_with_fake_renderer(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["build", str(v), "--renderer", "fake"],
    )
    assert result.exit_code == 0, result.output
    assert (v / "output" / "v.mp4").exists()
    assert "rendered" in result.output.lower()
    summary = yaml.safe_load((v / "cache" / "render" / "summary.json").read_text())
    assert summary["run_id"].startswith("render-")
    assert summary["manifest_hash"].startswith("sha256:")
    assert summary["output_path"] == "output/v.mp4"


def test_timeline_inspect_and_export_commands(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()

    inspect_result = runner.invoke(cli, ["timeline", "inspect", str(v)])
    assert inspect_result.exit_code == 0, inspect_result.output
    assert "Timeline: v" in inspect_result.output
    assert "duration: 2s" in inspect_result.output
    assert "audio_voiceover" in inspect_result.output

    export_result = runner.invoke(cli, ["timeline", "export", str(v)])
    assert export_result.exit_code == 0, export_result.output
    timeline_json = v / "cache" / "timeline" / "timeline.json"
    timeline_md = v / "cache" / "timeline" / "timeline.md"
    assert timeline_json.exists()
    assert timeline_md.exists()
    data = json.loads(timeline_json.read_text(encoding="utf-8"))
    assert data["slug"] == "v"
    assert data["duration_sec"] == 2.0
    assert "# v" in timeline_md.read_text(encoding="utf-8")


def test_timeline_qa_command_writes_report(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()

    result = runner.invoke(cli, ["timeline", "qa", str(v)])

    assert result.exit_code == 0, result.output
    assert "Timeline QA: v" in result.output
    assert "OK: timeline is ready" in result.output
    qa_json = v / "cache" / "timeline" / "qa.json"
    qa_md = v / "cache" / "timeline" / "qa.md"
    assert qa_json.exists()
    assert qa_md.exists()
    data = json.loads(qa_json.read_text(encoding="utf-8"))
    assert data["ok"] is True
    assert "# Timeline QA: v" in qa_md.read_text(encoding="utf-8")


def test_timeline_qa_command_fails_for_empty_timeline_source(
    tmp_path: Path, stub_duration
):
    v = _make_video(tmp_path)
    (v / "assets" / "stills" / "img.png").write_bytes(b"")
    runner = CliRunner()

    result = runner.invoke(cli, ["timeline", "qa", str(v), "--format", "json"])

    assert result.exit_code == 1
    assert "source file is empty" in result.output
    data = json.loads(
        (v / "cache" / "timeline" / "qa.json").read_text(encoding="utf-8")
    )
    assert data["ok"] is False


def test_build_scene_command_renders_single_production_scene(
    tmp_path: Path,
    stub_duration,
):
    v = _make_video(tmp_path)
    runner = CliRunner()
    result = runner.invoke(
        cli, ["build", str(v), "--scene", "s1", "--renderer", "fake"]
    )

    assert result.exit_code == 0, result.output
    output = v / "cache" / "build" / "scenes" / "s1.mp4"
    assert output.exists()
    assert "scenes=1" in output.read_text(encoding="utf-8")
    assert "duration_sec=2.0" in output.read_text(encoding="utf-8")
    assert f"rendered scene: {output}" in result.output


def test_preview_scene_command_is_removed(tmp_path: Path):
    v = _make_video(tmp_path)
    runner = CliRunner()

    result = runner.invoke(cli, ["preview", "scene", str(v), "s1"])

    assert result.exit_code == 2
    assert "No such command 'scene'" in result.output


def test_build_scene_does_not_require_unrelated_scene_assets(
    tmp_path: Path, stub_duration
):
    v = tmp_path / "v"
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "voiceover" / "s2.mp3").write_bytes(b"voice")
    (v / "assets" / "stills" / "s2.png").write_bytes(b"still")
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "duration_sec": 3,
                        "voiceover": "assets/voiceover/missing.mp3",
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/missing.png",
                        },
                    },
                    {
                        "id": "s2",
                        "voiceover": "assets/voiceover/s2.mp3",
                        "visual": {"type": "still", "path": "assets/stills/s2.png"},
                    },
                ],
                "audio": {
                    "sound_effects": [
                        {
                            "path": "assets/sfx/missing-scene-01.mp3",
                            "start_sec": 0,
                            "duration_sec": 1,
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    runner = CliRunner()

    result = runner.invoke(
        cli, ["build", str(v), "--scene", "s2", "--renderer", "fake"]
    )

    assert result.exit_code == 0, result.output
    assert (v / "cache" / "build" / "scenes" / "s2.mp4").exists()


def test_preview_range_command_trims_rendered_master(
    tmp_path: Path,
    stub_duration,
    monkeypatch,
):
    v = _make_video(tmp_path)
    master = v / "output" / "v.mp4"
    master.parent.mkdir(parents=True)
    master.write_bytes(b"master")
    calls = []

    def fake_run(cmd, capture_output, text):
        calls.append(cmd)
        Path(cmd[-1]).write_bytes(b"range")

        class Result:
            returncode = 0
            stderr = ""

        return Result()

    monkeypatch.setattr("obify.cli.timeline_commands.subprocess.run", fake_run)

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["preview", "range", str(v), "--start", "1.5", "--duration", "3"],
    )

    assert result.exit_code == 0, result.output
    assert calls[0][0] == "ffmpeg"
    assert calls[0][calls[0].index("-ss") + 1] == "1.5"
    assert calls[0][calls[0].index("-t") + 1] == "3"
    assert Path(calls[0][-1]).exists()


def test_build_renders_manifest_without_plan_provenance(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()

    result = runner.invoke(cli, ["build", str(v), "--renderer", "fake"])

    assert result.exit_code == 0, result.output
    assert (v / "output" / "v.mp4").exists()


def test_build_allows_manifest_with_current_plan(tmp_path: Path, stub_duration):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    assert runner.invoke(cli, ["plan", str(video)]).exit_code == 0
    assert (
        runner.invoke(cli, ["manifest", "compile", str(video), "--force"]).exit_code
        == 0
    )
    (video / "assets" / "voiceover").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "stills").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "sfx").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "voiceover" / "scene_01.mp3").write_bytes(b"x")
    (video / "assets" / "stills" / "scene_01.png").write_bytes(b"x")
    (video / "assets" / "sfx" / "scene_01_ambience.mp3").write_bytes(b"x")

    result = runner.invoke(cli, ["build", str(video), "--renderer", "fake"])

    assert result.exit_code == 0, result.output
    summary = yaml.safe_load((video / "cache" / "render" / "summary.json").read_text())
    manifest = yaml.safe_load((video / "manifest.yaml").read_text(encoding="utf-8"))
    assert summary["plan_hash"] == manifest["provenance"]["plan_hash"]
    assert summary["source_plan"] == "cache/planning/plan.json"


def test_qa_blocks_missing_render_summary(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()

    result = runner.invoke(cli, ["qa", str(v)])

    assert result.exit_code == 1
    assert "render summary is missing" in result.output


def test_qa_writes_production_metadata_from_render_summary(
    tmp_path: Path,
    stub_duration,
    monkeypatch,
):
    from obify.core.quality import QualityCheck, QualityReport

    v = _make_video(tmp_path)
    runner = CliRunner()
    build_result = runner.invoke(
        cli,
        ["build", str(v), "--renderer", "fake"],
    )
    assert build_result.exit_code == 0, build_result.output

    def fake_inspect_output(output_path, scene_list):
        return QualityReport(
            output_path=output_path,
            checks=[QualityCheck("output_exists", True, "ok")],
            expected_duration_sec=scene_list.total_duration_sec,
            actual_duration_sec=scene_list.total_duration_sec,
        )

    monkeypatch.setattr("obify.core.quality.inspect_output", fake_inspect_output)
    monkeypatch.setattr(
        "obify.core.quality.create_quality_preview_artifacts",
        lambda output_path, scene_list, preview_dir: {
            "directory": str(preview_dir),
            "frames": [],
            "contact_sheet": None,
            "errors": [],
        },
    )

    result = runner.invoke(cli, ["qa", str(v)])

    assert result.exit_code == 0, result.output
    report = yaml.safe_load((v / "cache" / "qa" / "report.json").read_text())
    summary = yaml.safe_load((v / "cache" / "render" / "summary.json").read_text())
    assert report["production"]["render_run_id"] == summary["run_id"]
    assert report["production"]["manifest_hash"] == summary["manifest_hash"]
    assert report["production"]["rendered_output_path"] == "output/v.mp4"
    assert Path(report["preview"]["artifacts"]["directory"]).name == "previews"
    assert report["creative"]["review_level"] == "publish_ready"
    assert "Creative QA score" in result.output


def test_qa_blocks_stale_render_summary(tmp_path: Path, stub_duration, monkeypatch):
    from obify.core.quality import QualityCheck, QualityReport

    v = _make_video(tmp_path)
    runner = CliRunner()
    assert (
        runner.invoke(
            cli,
            ["build", str(v), "--renderer", "fake"],
        ).exit_code
        == 0
    )
    data = yaml.safe_load((v / "manifest.yaml").read_text(encoding="utf-8"))
    data["title"] = "Changed"
    (v / "manifest.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")

    def fake_inspect_output(output_path, scene_list):
        return QualityReport(
            output_path=output_path,
            checks=[QualityCheck("output_exists", True, "ok")],
        )

    monkeypatch.setattr("obify.core.quality.inspect_output", fake_inspect_output)
    monkeypatch.setattr(
        "obify.core.quality.create_quality_preview_artifacts",
        lambda output_path, scene_list, preview_dir: {
            "directory": str(preview_dir),
            "frames": [],
            "contact_sheet": None,
            "errors": [],
        },
    )

    result = runner.invoke(cli, ["qa", str(v)])
    allowed = runner.invoke(cli, ["qa", str(v), "--allow-stale-render"])

    assert result.exit_code == 1
    assert "render summary is stale" in result.output
    assert allowed.exit_code == 0, allowed.output


def test_build_command_skips_on_repeat(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    result = runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    assert "skipped" in result.output.lower()


def test_build_command_force_rerenders(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    result = runner.invoke(
        cli,
        ["build", str(v), "--renderer", "fake", "--force"],
    )
    assert "rendered" in result.output.lower()


def _make_channel(base: Path, slugs: list[str]) -> Path:
    channel = base / "horror-stories"
    (channel / "videos").mkdir(parents=True)
    for slug in slugs:
        _make_video(channel / "videos", slug)
    return channel


def test_batch_command_renders_all_videos(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["batch", str(channel), "--renderer", "fake", "--allow-unapproved-plan"],
    )
    assert result.exit_code == 0, result.output
    assert (channel / "videos" / "video-a" / "output" / "video-a.mp4").exists()
    assert (channel / "videos" / "video-b" / "output" / "video-b.mp4").exists()


def test_batch_continues_on_error(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    (channel / "videos" / "video-a" / "manifest.yaml").write_text("garbage")
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["batch", str(channel), "--renderer", "fake", "--allow-unapproved-plan"],
    )
    assert "failed" in result.output.lower()
    assert (channel / "videos" / "video-b" / "output" / "video-b.mp4").exists()


def test_batch_blocks_unapproved_manifests_by_default(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    runner = CliRunner()

    result = runner.invoke(cli, ["batch", str(channel), "--renderer", "fake"])

    assert result.exit_code == 1
    assert "FAILED video-a" in result.output
    assert "manifest is not ready for generation/rendering" in result.output
    assert not (channel / "videos" / "video-a" / "output" / "video-a.mp4").exists()
    assert not (channel / "videos" / "video-b" / "output" / "video-b.mp4").exists()


def test_list_shows_status(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    runner = CliRunner()
    runner.invoke(
        cli,
        [
            "build",
            str(channel / "videos" / "video-a"),
            "--renderer",
            "fake",
        ],
    )
    result = runner.invoke(cli, ["list", str(channel)])
    assert result.exit_code == 0
    assert "video-a" in result.output
    assert "video-b" in result.output
    assert "done" in result.output.lower()
    assert "never_run" in result.output.lower()


def test_doctor_reports_ffprobe(monkeypatch):
    monkeypatch.setattr(
        "shutil.which", lambda name: "/usr/bin/ffprobe" if name == "ffprobe" else None
    )
    runner = CliRunner()
    result = runner.invoke(cli, ["doctor"])
    assert "ffprobe" in result.output.lower()


def test_doctor_fails_when_ffprobe_missing(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    runner = CliRunner()
    result = runner.invoke(cli, ["doctor"])
    assert result.exit_code != 0
    assert "ffprobe" in result.output.lower()


def test_build_default_renderer_is_ffmpeg(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("", encoding="utf-8")
    with patch("obify.cli.render_commands._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner = CliRunner()
        runner.invoke(cli, ["--settings", str(settings_path), "build", str(v)])
        sel.assert_called_once_with(
            "ffmpeg",
            ffmpeg_exe=None,
            ffmpeg_temp_dir=None,
        )


def test_doctor_checks_ffmpeg_on_path():
    runner = CliRunner()
    with patch("obify.cli.render_commands.shutil.which") as which:
        which.side_effect = lambda name: {
            "ffprobe": "/usr/bin/ffprobe",
            "ffmpeg": None,
        }.get(name)
        result = runner.invoke(cli, ["doctor"])
    assert result.exit_code == 1
    assert "ffmpeg" in result.output.lower()


def test_renderer_default_from_settings(tmp_path: Path, stub_duration):
    s = tmp_path / "obify.yaml"
    s.write_text("renderer:\n  default: fake\n", encoding="utf-8")
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.render_commands._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner.invoke(cli, ["--settings", str(s), "build", str(video_dir)])
    sel.assert_called_once()
    assert sel.call_args.args[0] == "fake"


def test_ffmpeg_exe_from_settings_passed_to_renderer(tmp_path: Path, stub_duration):
    s = tmp_path / "obify.yaml"
    s.write_text("ffmpeg:\n  exe: C:/custom/ffmpeg.exe\n", encoding="utf-8")
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.render_commands._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner.invoke(cli, ["--settings", str(s), "build", str(video_dir)])
    sel.assert_called_once()
    assert sel.call_args.kwargs.get("ffmpeg_exe") == "C:/custom/ffmpeg.exe"


def test_ffmpeg_temp_dir_from_settings_passed_to_renderer(
    tmp_path: Path, stub_duration
):
    render_tmp = tmp_path / "render-tmp"
    s = tmp_path / "obify.yaml"
    s.write_text(f"ffmpeg:\n  temp_dir: {render_tmp.as_posix()}\n", encoding="utf-8")
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.render_commands._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner.invoke(cli, ["--settings", str(s), "build", str(video_dir)])

    assert sel.call_args.kwargs.get("ffmpeg_temp_dir") == render_tmp


def test_cli_loads_settings_from_flag(tmp_path: Path):
    s = tmp_path / "obify.yaml"
    s.write_text("renderer:\n  default: fake\n", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "doctor"])
    assert result.exit_code == 0


def test_cli_rejects_malformed_settings(tmp_path: Path):
    s = tmp_path / "obify.yaml"
    s.write_text("- not a mapping\n", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "doctor"])
    assert result.exit_code != 0
    assert "mapping" in result.output.lower()


def _write_minimal_manifest(video_dir: Path) -> None:
    """Write a 1-scene manifest with stub assets."""
    assets = video_dir / "assets"
    (assets / "voiceover").mkdir(parents=True)
    (assets / "stills").mkdir(parents=True)
    (assets / "voiceover" / "scene-01.mp3").write_bytes(b"\x00" * 32)
    (assets / "stills" / "scene-01.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (video_dir / "manifest.yaml").write_text(
        "version: 1\n"
        "title: Test\n"
        "slug: test\n"
        "output:\n"
        "  resolution: 1920x1080\n"
        "  framerate: 30\n"
        "  format: mp4\n"
        "  codec: h264\n"
        "scenes:\n"
        "  - id: scene-01\n"
        "    voiceover: assets/voiceover/scene-01.mp3\n"
        "    visual:\n"
        "      type: still\n"
        "      path: assets/stills/scene-01.png\n",
        encoding="utf-8",
    )


def test_content_root_resolves_video_by_bare_name(tmp_path: Path):
    """obify validate <video-folder-name> finds the video via content_root glob."""
    content = tmp_path / "content"
    video_dir = content / "channels" / "horror" / "videos" / "2026-05-08-test"
    video_dir.mkdir(parents=True)
    _write_minimal_manifest(video_dir)

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    with patch("obify.core.assembler.probe_duration_sec", return_value=2.0):
        result = runner.invoke(
            cli, ["--settings", str(s), "validate", "2026-05-08-test"]
        )
    assert result.exit_code == 0, result.output


def test_content_root_glob_errors_on_ambiguous_video(tmp_path: Path):
    """A video name that exists in two channels yields a clear UsageError."""
    content = tmp_path / "content"
    for ch in ("horror", "comedy"):
        d = content / "channels" / ch / "videos" / "2026-05-08-test"
        d.mkdir(parents=True)
        _write_minimal_manifest(d)

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "validate", "2026-05-08-test"])
    assert result.exit_code != 0
    # UsageError exit code from Click is 2; output mentions the channels
    assert "ambiguous" in result.output.lower()
    assert "horror" in result.output and "comedy" in result.output


def test_content_root_glob_falls_through_when_zero_matches(tmp_path: Path):
    """A name that doesn't match anything resolves to the bare path so the
    existence check below produces the standard 'no manifest' error path."""
    content = tmp_path / "content"
    (content / "channels").mkdir(parents=True)

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "validate", "nonexistent"])
    assert result.exit_code != 0
    # NOT an "ambiguous" error — should be the normal "no manifest.yaml" failure
    assert "ambiguous" not in result.output.lower()


def test_resolve_channel_path_finds_channel_under_content_root(tmp_path: Path):
    """obify batch <channel-name> finds the channel via content_root."""
    content = tmp_path / "content"
    channel_dir = content / "channels" / "horror"
    channel_dir.mkdir(parents=True)
    (
        channel_dir / "videos"
    ).mkdir()  # empty videos dir is fine; batch handles "no videos found"

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "batch", "horror"])
    assert result.exit_code == 0  # "no videos found" is a clean exit
    assert (
        "no videos found" in result.output.lower()
        or "0 rendered" in result.output.lower()
    )


# ---------------------------------------------------------------------------
# Progress wiring tests
# ---------------------------------------------------------------------------


class _RP_stub:
    def update(self, f: float) -> None:
        pass


def _make_channel_with_videos(base: Path, count: int) -> Path:
    channel = base / "test-channel"
    (channel / "videos").mkdir(parents=True)
    for i in range(count):
        _make_video(channel / "videos", slug=f"video-{i:02d}")
    return channel


def test_build_uses_build_progress(tmp_path: Path, stub_duration):
    """build should construct a BuildProgress around the render."""
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.render_commands.BuildProgress") as bp:
        bp.return_value.__enter__ = lambda self: _RP_stub()
        bp.return_value.__exit__ = lambda self, *a: None
        result = runner.invoke(
            cli,
            ["build", "--renderer", "fake", str(video_dir)],
        )
    assert bp.called
    assert result.exit_code == 0, result.output


def test_batch_uses_batch_progress(tmp_path: Path, stub_duration):
    """batch should construct a BatchProgress around the loop."""
    from contextlib import contextmanager

    channel = _make_channel_with_videos(tmp_path, count=2)
    runner = CliRunner()
    with patch("obify.cli.render_commands.BatchProgress") as bp:
        # bp instance returned by BatchProgress(...)
        bp_instance = bp.return_value
        bp_instance.__enter__ = lambda self: self
        bp_instance.__exit__ = lambda self, *a: None
        bp_instance.video_done = lambda status: None

        @contextmanager
        def _stub_start_video(name):
            yield _RP_stub()

        bp_instance.start_video = _stub_start_video

        result = runner.invoke(
            cli,
            ["batch", "--renderer", "fake", "--allow-unapproved-plan", str(channel)],
        )
    assert bp.called
    bp.assert_called_once()
    assert bp.call_args.kwargs.get("total_videos") == 2
    assert result.exit_code == 0, result.output


def test_transcribe_command_runs_on_voiceover_files(tmp_path):
    # Set up a video dir with assets/voiceover/ containing two fake MP3s
    video_dir = tmp_path / "ep01"
    vo_dir = video_dir / "assets" / "voiceover"
    vo_dir.mkdir(parents=True)
    (vo_dir / "01.mp3").write_bytes(b"fake1")
    (vo_dir / "02.mp3").write_bytes(b"fake2")

    # Mock transcribe_audio to return a fake Transcription
    from obify.core.transcription import Transcription, Word

    fake = Transcription(words=[Word(start=0.0, end=0.5, text="hi")])
    with patch("obify.core.transcription.transcribe", return_value=fake) as mock_t:
        runner = CliRunner()
        result = runner.invoke(cli, ["transcribe", str(video_dir)])
        assert result.exit_code == 0, result.output
        # Both MP3s should have been processed
        assert mock_t.call_count == 2
        assert "01.mp3" in result.output and "02.mp3" in result.output


def test_transcribe_command_errors_when_no_voiceover_dir(tmp_path):
    video_dir = tmp_path / "ep01"
    video_dir.mkdir()
    runner = CliRunner()
    result = runner.invoke(cli, ["transcribe", str(video_dir)])
    assert result.exit_code != 0
    assert "no assets/voiceover" in result.output


def test_transcribe_command_warns_on_empty_voiceover_dir(tmp_path):
    video_dir = tmp_path / "ep01"
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    runner = CliRunner()
    result = runner.invoke(cli, ["transcribe", str(video_dir)])
    assert result.exit_code == 0
    assert "no voiceover" in result.output.lower()


def test_init_creates_workspace_skeleton(tmp_path: Path):
    workspace = tmp_path / "workspace"
    runner = CliRunner()
    result = runner.invoke(cli, ["init", str(workspace)])

    assert result.exit_code == 0, result.output
    assert (workspace / "obify.settings.yaml").exists()
    assert (workspace / ".env").exists()
    assert (workspace / "content" / "channels").is_dir()
    data = yaml.safe_load(
        (workspace / "obify.settings.yaml").read_text(encoding="utf-8")
    )
    assert data["content_root"] == "./content"
    assert data["renderer"]["default"] == "ffmpeg"
    env = (workspace / ".env").read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY=" in env
    assert "ELEVENLABS_API_KEY=" in env
    assert "FAL_KEY=" in env


def test_init_does_not_overwrite_settings(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "obify.settings.yaml").write_text(
        "content_root: old\n", encoding="utf-8"
    )
    runner = CliRunner()
    result = runner.invoke(cli, ["init", str(workspace)])

    assert result.exit_code != 0
    assert "already exists" in result.output.lower()
    assert (workspace / "obify.settings.yaml").read_text(
        encoding="utf-8"
    ) == "content_root: old\n"


def test_init_config_creates_user_settings_and_env_template(tmp_path: Path):
    config_dir = tmp_path / "config"
    content_root = tmp_path / "content"
    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "init-config",
            "--config-dir",
            str(config_dir),
            "--content-root",
            str(content_root),
        ],
    )

    assert result.exit_code == 0, result.output
    settings_path = config_dir / "settings.yaml"
    env_path = config_dir / ".env"
    assert settings_path.exists()
    assert env_path.exists()
    assert (content_root / "channels").is_dir()
    data = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
    assert data["content_root"] == content_root.as_posix()
    assert data["planning"]["model"] == "anthropic:sonnet"
    assert data["generation"]["providers"]["fal"]["api_key_env"] == "FAL_KEY"
    assert "Fill in provider keys" in result.output


def test_init_config_does_not_overwrite_existing_files(tmp_path: Path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    settings_path = config_dir / "settings.yaml"
    env_path = config_dir / ".env"
    settings_path.write_text("content_root: old\n", encoding="utf-8")
    env_path.write_text("FAL_KEY=old\n", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli, ["init-config", "--config-dir", str(config_dir)])

    assert result.exit_code == 0, result.output
    assert "skipped existing files" in result.output
    assert settings_path.read_text(encoding="utf-8") == "content_root: old\n"
    assert env_path.read_text(encoding="utf-8") == "FAL_KEY=old\n"


def test_create_channel_uses_content_root(tmp_path: Path):
    content = tmp_path / "content"
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "channel",
            "--name",
            "The Footnoted",
            "--ken-burns-quality",
            "premium",
        ],
    )

    channel = content / "channels" / "the-footnoted"
    assert result.exit_code == 0, result.output
    assert (channel / "inputs" / "brand").is_dir()
    assert (channel / "inputs" / "references").is_dir()
    assert (channel / "inputs" / "existing-assets").is_dir()
    assert (channel / "assets" / "brand").is_dir()
    assert (channel / "assets" / "stills").is_dir()
    assert (channel / "assets" / "motion").is_dir()
    assert (channel / "assets" / "video").is_dir()
    assert (channel / "assets" / "music").is_dir()
    assert (channel / "assets" / "sfx").is_dir()
    assert (channel / "videos").is_dir()
    data = yaml.safe_load((channel / "channel.yaml").read_text(encoding="utf-8"))
    assert data["name"] == "The Footnoted"
    assert data["content"] == {
        "mode": "documentary",
        "default_format": "long_form_narrative",
    }
    assert data["defaults"]["output"]["ken_burns_quality"] == "premium"
    generation_defaults = data["defaults"]["generation"]["defaults"]
    assert generation_defaults["stills"] == {
        "provider": "fal",
        "model": "openai/gpt-image-2",
        "reference_model": "openai/gpt-image-2/edit",
        "size": "landscape_16_9",
    }
    assert generation_defaults["motion"] == {
        "provider": "depthflow",
        "model": "cinematic-parallax",
        "duration": 5,
    }
    assert generation_defaults["video"] == {
        "provider": "fal",
        "model": "bytedance/seedance-2.0/text-to-video",
        "duration": 8,
        "resolution": "720p",
    }
    assert data["publishing"]["youtube"]["thumbnail"]["default_count"] == 2
    assert "cinematic" in data["publishing"]["youtube"]["thumbnail"]["default_brief"]
    assert (
        data["publishing"]["youtube"]["thumbnail"]["public_figures"]["enabled"] is True
    )
    assert (
        data["publishing"]["youtube"]["thumbnail"]["public_figures"][
            "require_episode_relevance"
        ]
        is True
    )
    assert data["publishing"]["youtube"]["description"]["include_sources"] is True
    assert not (channel / "inputs" / "references" / "story-template.md").exists()
    command_guide = channel / "command.md"
    assert command_guide.exists()
    command_text = command_guide.read_text(encoding="utf-8")
    assert "commands:" in result.output
    assert "next commands:" not in result.output
    assert 'obify create video the-footnoted --title "Episode 01"' in command_text
    assert "## 3. Run Research" in command_text
    assert "obify research run episode-01" in command_text
    assert "obify script develop episode-01" in command_text
    assert command_text.index("obify script develop episode-01") > command_text.index(
        "obify research run episode-01"
    )
    assert "obify presentation" not in command_text
    assert "obify build episode-01 --force" in command_text
    assert "Optional After Effects Templates" in command_text
    assert "templates/vendor/" in command_text
    assert "templates/adapters/" in command_text
    assert "obify ae template validate cinematic-doc" in command_text
    assert "obify ae template security cinematic-doc --strict" in command_text
    assert "obify ae template smoke cinematic-doc --execute" in command_text
    assert "obify produce episode-01 --template cinematic-doc --renderer after_effects --approve-template-risk" in command_text
    assert "obify produce episode-01 --template cinematic-doc --skip-generation --skip-render" in command_text
    assert "obify timeline export episode-01" in command_text
    assert "cache/timeline/timeline.json" in command_text
    assert "accurate YouTube chapters" in command_text
    assert "obify publish plan episode-01" in command_text
    assert '--brief "..."' in command_text
    assert "source links when available" in command_text
    assert "`channel.yaml` under `publishing.youtube`" in command_text
    assert "Create YouTube Shorts" in command_text
    assert "obify shorts create episode-01 --strategy ai --count 3 --max-duration 58 --force" in command_text
    assert "obify shorts plan episode-01 --strategy ai --count 5 --max-duration 58 --force" in command_text
    assert "obify shorts compile episode-01 --selected short-01 --force" in command_text
    assert "obify shorts build episode-01 --selected short-01 --force" in command_text
    assert "obify shorts qa episode-01 --selected short-01" in command_text
    assert "obify shorts package episode-01 --selected short-01 --force" in command_text
    assert "obify publish thumbnail episode-01" in command_text
    assert "By default this generates one thumbnail image" in command_text
    assert "obify publish review episode-01" in command_text
    assert "obify publish package episode-01" in command_text
    assert "obify generate all episode-01" not in command_text
    character_commands = [
        "obify characters sync episode-01",
        "obify characters status episode-01",
        "obify characters generate episode-01",
    ]
    assert all(command in command_text for command in character_commands)
    assert "For profiles that support recurring characters" in command_text
    generation_commands = [
        "obify generate stills episode-01",
        "obify generate voiceover episode-01",
        "obify generate sfx episode-01",
        "obify generate music episode-01",
        "obify generate motion episode-01",
    ]
    assert command_text.index("obify characters generate episode-01") < command_text.index(
        "obify generate stills episode-01"
    )
    assert all(command in command_text for command in generation_commands)
    assert [command_text.index(command) for command in generation_commands] == sorted(
        command_text.index(command) for command in generation_commands
    )
    assert command_text.index("obify build episode-01 --force") > command_text.index(
        "obify generate motion episode-01"
    )
    assert command_text.index("obify timeline export episode-01") > command_text.index(
        "obify build episode-01 --force"
    )
    assert command_text.index("obify publish plan episode-01") > command_text.index(
        "obify timeline export episode-01"
    )
    assert "obify research run" not in result.output


def test_create_channel_requires_name_when_slug_is_omitted(tmp_path: Path):
    content = tmp_path / "content"
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    result = CliRunner().invoke(cli, ["--settings", str(s), "create", "channel"])

    assert result.exit_code != 0
    assert "--name is required when CHANNEL_SLUG is omitted" in result.output


def test_create_channel_rejects_existing_channel(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "the-footnoted"
    channel.mkdir(parents=True)
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["--settings", str(s), "create", "channel", "the-footnoted"],
    )

    assert result.exit_code != 0
    assert "already exists" in result.output.lower()


def test_create_channel_accepts_content_defaults(tmp_path: Path):
    content = tmp_path / "content"
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "channel",
            "news-desk",
            "--name",
            "News Desk",
            "--content-mode",
            "news",
            "--format-profile",
            "reported_update",
        ],
    )

    channel = content / "channels" / "news-desk"
    assert result.exit_code == 0, result.output
    data = yaml.safe_load((channel / "channel.yaml").read_text(encoding="utf-8"))
    assert data["content"] == {
        "mode": "news",
        "default_format": "reported_update",
    }
    assert data["channel"]["mode"] == "discovery_led"
    assert "discovery" not in data
    assert data["research"]["discovery"]["depth"] == "standard"
    assert data["research"]["discovery"]["max_topics"] == 5
    assert data["research"]["selected_topic"]["depth"] == "deep"
    assert data["presentation"]["profile"] == "news"
    assert data["publishing"]["youtube"]["thumbnail"]["default_count"] == 1
    assert (
        data["publishing"]["youtube"]["thumbnail"]["public_figures"]["enabled"] is True
    )
    command_text = (channel / "command.md").read_text(encoding="utf-8")
    assert "next commands:" not in result.output
    assert "research run stamps reporting_cutoff into story.md" not in result.output
    assert "obify discover topics episode-01" in command_text
    assert 'obify discover topics episode-01 --query "..." --limit 5' in command_text
    assert "obify discover select episode-01 --topic 1" in command_text
    assert "obify research run episode-01" in command_text
    assert "obify discover episode" not in command_text
    assert "--write-story" not in command_text
    assert "obify script develop episode-01" in command_text
    assert command_text.index("obify research run episode-01") > command_text.index(
        "obify discover select episode-01 --topic 1"
    )
    assert command_text.index("obify script develop episode-01") > command_text.index(
        "obify research run episode-01"
    )
    assert "obify presentation" not in command_text
    assert "obify build episode-01 --force" in command_text
    assert "obify timeline export episode-01" in command_text
    assert "cache/timeline/timeline.json" in command_text
    assert "accurate YouTube chapters" in command_text
    assert "obify shorts create episode-01 --strategy ai --count 3 --max-duration 58 --force" in command_text
    assert "obify publish plan episode-01" in command_text
    assert '--brief "..."' in command_text
    assert "source links when available" in command_text
    assert "`channel.yaml` under `publishing.youtube`" in command_text
    assert "obify publish thumbnail episode-01" in command_text
    assert "By default this generates one thumbnail image" in command_text
    assert "obify publish review episode-01" in command_text
    assert "obify publish package episode-01" in command_text
    assert "obify generate all episode-01" not in command_text
    generation_commands = [
        "obify generate stills episode-01",
        "obify generate voiceover episode-01",
        "obify generate sfx episode-01",
        "obify generate music episode-01",
        "obify generate motion episode-01",
    ]
    assert all(command in command_text for command in generation_commands)
    assert [command_text.index(command) for command in generation_commands] == sorted(
        command_text.index(command) for command in generation_commands
    )
    assert command_text.index("obify build episode-01 --force") > command_text.index(
        "obify generate motion episode-01"
    )
    assert command_text.index("obify timeline export episode-01") > command_text.index(
        "obify build episode-01 --force"
    )
    assert command_text.index("obify publish plan episode-01") > command_text.index(
        "obify timeline export episode-01"
    )


def test_create_channel_uses_storytelling_defaults(tmp_path: Path):
    content = tmp_path / "content"
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "channel",
            "the-footnoted",
            "--name",
            "The Footnoted",
            "--content-mode",
            "storytelling",
            "--format-profile",
            "long_form_narrative",
        ],
    )

    channel = content / "channels" / "the-footnoted"
    assert result.exit_code == 0, result.output
    data = yaml.safe_load((channel / "channel.yaml").read_text(encoding="utf-8"))
    assert data["content"] == {
        "mode": "storytelling",
        "default_format": "long_form_narrative",
    }
    assert data["presentation"]["profile"] == "storytelling"
    assert data["channel"]["mode"] == "source_led"
    selection_rules = data["research"]["discovery"]["selection_rules"]
    assert "narrative clarity" in selection_rules
    assert "freshness" not in selection_rules
    assert data["research"]["discovery"]["coverage_lanes"] == [
        "supplied stories, source passages, transcripts, or documents",
    ]
    thumbnail = data["publishing"]["youtube"]["thumbnail"]
    assert "story-led" in thumbnail["default_brief"]
    assert "news-broadcast" in thumbnail["default_brief"]
    assert thumbnail["public_figures"]["enabled"] is False
    assert "Do not use public figures by default" in thumbnail["public_figures"]["policy"]
    assert "source characters" in thumbnail["public_figures"]["policy"]
    command_text = (channel / "command.md").read_text(encoding="utf-8")
    assert "obify discover topics episode-01" not in command_text
    assert "## 3. Run Research" in command_text
    assert "obify research run episode-01" in command_text
    assert "obify script develop episode-01" in command_text
    assert command_text.index("obify script develop episode-01") > command_text.index(
        "obify research run episode-01"
    )
    assert "obify characters sync episode-01" in command_text
    assert "obify characters generate episode-01" in command_text
    assert command_text.index("obify characters generate episode-01") < command_text.index(
        "obify generate stills episode-01"
    )


def test_publish_plan_writes_youtube_package(tmp_path: Path):
    video = tmp_path / "episode-01"
    video.mkdir()
    (video / "story.md").write_text(
        "---\n"
        "title: Widow of Zarephath\n"
        "---\n"
        "\n"
        "A widow faces a impossible choice during famine.",
        encoding="utf-8",
    )

    with patch(
        "obify.planning.development.providers.factory.build_story_development_provider",
        return_value=_FakePublisherProvider(),
    ):
        result = CliRunner().invoke(cli, ["publish", "plan", str(video)])

    assert result.exit_code == 0, result.output
    package_path = video / "publish" / "youtube-package.json"
    prompt_path = video / "publish" / "thumbnail-prompt.md"
    assert package_path.exists()
    assert prompt_path.exists()
    package = json.loads(package_path.read_text(encoding="utf-8"))
    assert package["selected_title"] == "Widow of Zarephath"
    assert "thumbnail" in package
    assert "prompt" in package["thumbnail"]


class _FakePublisherProvider:
    def invoke_stage(self, agent_input, context):
        metadata = context.request.metadata
        title = context.request.title or "Episode"
        brief = metadata.get("publish_brief") or ""
        settings = metadata.get("publishing_settings") or {}
        public_figures = metadata.get("public_figures") or {}
        chapters = metadata.get("chapter_candidates") or [
            {"time": "0:00", "title": "Opening"}
        ]
        sources = metadata.get("source_candidates") or []
        return {
            "structured_response": {
                "stage": "publisher",
                "summary": "Prepared YouTube package.",
                "data": {
                    "selected_title": title,
                    "title_options": [
                        title,
                        f"Why {title} Matters",
                        f"{title} Explained",
                    ],
                    "description": f"{title}\n\nChapters:\n0:00 Opening",
                    "thumbnail": {
                        "concept": "Cinematic episode tension.",
                        "brief": brief,
                        "prompt": (
                            f"Create a cinematic YouTube thumbnail for {title}. "
                            f"{brief} {public_figures.get('policy', '')}"
                        ).strip(),
                        "negative_prompt": "misleading evidence, fake documents, clutter",
                        "text_overlay": title.upper(),
                        "composition_notes": "One clear subject and strong contrast.",
                        "public_figures": public_figures,
                    },
                    "tags": ["story", "documentary"],
                    "hashtags": ["#Story", "#Documentary"],
                    "chapters": chapters,
                    "sources": sources,
                    "pinned_comment": "What stood out to you?",
                    "seo_notes": ["Clear title and honest thumbnail."],
                    "upload_checklist": [
                        "Watch the MP4.",
                        "Check thumbnail readability.",
                    ],
                },
            }
        }


def test_publish_plan_uses_channel_thumbnail_defaults(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "ledger"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: Ledger\n"
        "publishing:\n"
        "  youtube:\n"
        "    thumbnail:\n"
        "      default_brief: cinematic geopolitical cover with public figures only if central\n"
        "      default_count: 2\n"
        "      public_figures:\n"
        "        enabled: true\n"
        "        require_episode_relevance: true\n"
        "        policy: Use presidents only when the episode is directly about them.\n",
        encoding="utf-8",
    )
    (video / "story.md").write_text(
        "---\ntitle: Trade War\n---\n\nStory.", encoding="utf-8"
    )

    with patch(
        "obify.planning.development.providers.factory.build_story_development_provider",
        return_value=_FakePublisherProvider(),
    ):
        result = CliRunner().invoke(cli, ["publish", "plan", str(video)])

    assert result.exit_code == 0, result.output
    package = json.loads(
        (video / "publish" / "youtube-package.json").read_text(encoding="utf-8")
    )
    assert package["thumbnail"]["brief"] == (
        "cinematic geopolitical cover with public figures only if central"
    )
    assert package["thumbnail"]["public_figures"]["enabled"] is True
    assert "Use presidents only" in package["thumbnail"]["prompt"]
    assert package["publishing_settings"]["thumbnail"]["default_count"] == 2


def test_publish_plan_cli_brief_overrides_channel_default(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "ledger"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: Ledger\n"
        "publishing:\n"
        "  youtube:\n"
        "    thumbnail:\n"
        "      default_brief: channel default brief\n",
        encoding="utf-8",
    )
    (video / "story.md").write_text(
        "---\ntitle: Trade War\n---\n\nStory.", encoding="utf-8"
    )

    with patch(
        "obify.planning.development.providers.factory.build_story_development_provider",
        return_value=_FakePublisherProvider(),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "publish",
                "plan",
                str(video),
                "--brief",
                "Focus on betrayal and make it cinematic",
            ],
        )

    assert result.exit_code == 0, result.output
    package = json.loads(
        (video / "publish" / "youtube-package.json").read_text(encoding="utf-8")
    )
    assert package["thumbnail"]["brief"] == "Focus on betrayal and make it cinematic"
    assert "channel default brief" not in package["thumbnail"]["prompt"]


def test_publish_thumbnail_defaults_to_one_image_with_fake_provider(tmp_path: Path):
    video = tmp_path / "episode-01"
    video.mkdir()
    (video / "story.md").write_text(
        "---\ntitle: Episode One\n---\n\nStory.", encoding="utf-8"
    )

    with patch(
        "obify.planning.development.providers.factory.build_story_development_provider",
        return_value=_FakePublisherProvider(),
    ):
        planned = CliRunner().invoke(cli, ["publish", "plan", str(video)])
    assert planned.exit_code == 0, planned.output

    result = CliRunner().invoke(
        cli, ["publish", "thumbnail", str(video), "--provider", "fake"]
    )

    assert result.exit_code == 0, result.output
    assert "Thumbnail jobs complete: 1" in result.output
    assert (video / "assets" / "thumbnails" / "thumbnail-01.png").exists()
    assert not (video / "assets" / "thumbnails" / "thumbnail-02.png").exists()
    payload = (video / "assets" / "thumbnails" / "thumbnail-01.png").read_bytes()
    data = json.loads(payload.split(b"\n", 1)[1].decode("utf-8"))
    assert "YouTube thumbnail production rules" in data["prompt"]
    assert "Do not render any text inside the generated image" in data["prompt"]
    assert data["params"]["recommended_size"] == "1280x720"
    assert data["params"]["negative_prompt"] == "misleading evidence, fake documents, clutter"
    assert data["params"]["text_overlay"] == "EPISODE ONE"
    assert data["params"]["deterministic_text_overlay"] is True
    package = json.loads(
        (video / "publish" / "youtube-package.json").read_text(encoding="utf-8")
    )
    assert package["thumbnail"]["generated_paths"] == [
        "assets/thumbnails/thumbnail-01.png"
    ]


def test_publish_thumbnail_uses_channel_default_count_when_count_is_omitted(
    tmp_path: Path,
):
    content = tmp_path / "content"
    channel = content / "channels" / "ledger"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: Ledger\n"
        "publishing:\n"
        "  youtube:\n"
        "    thumbnail:\n"
        "      default_count: 2\n",
        encoding="utf-8",
    )
    (video / "story.md").write_text(
        "---\ntitle: Episode One\n---\n\nStory.", encoding="utf-8"
    )

    with patch(
        "obify.planning.development.providers.factory.build_story_development_provider",
        return_value=_FakePublisherProvider(),
    ):
        planned = CliRunner().invoke(cli, ["publish", "plan", str(video)])
    assert planned.exit_code == 0, planned.output

    result = CliRunner().invoke(
        cli, ["publish", "thumbnail", str(video), "--provider", "fake"]
    )

    assert result.exit_code == 0, result.output
    assert "Thumbnail jobs complete: 2" in result.output
    assert (video / "assets" / "thumbnails" / "thumbnail-01.png").exists()
    assert (video / "assets" / "thumbnails" / "thumbnail-02.png").exists()
    payload_1 = (video / "assets" / "thumbnails" / "thumbnail-01.png").read_bytes()
    payload_2 = (video / "assets" / "thumbnails" / "thumbnail-02.png").read_bytes()
    data_1 = json.loads(payload_1.split(b"\n", 1)[1].decode("utf-8"))
    data_2 = json.loads(payload_2.split(b"\n", 1)[1].decode("utf-8"))
    assert "face-left/text-right composition" in data_1["prompt"]
    assert "object or evidence close-up" in data_2["prompt"]


def test_publish_thumbnail_count_generates_multiple_images_with_fake_provider(
    tmp_path: Path,
):
    video = tmp_path / "episode-01"
    video.mkdir()
    (video / "story.md").write_text(
        "---\ntitle: Episode One\n---\n\nStory.", encoding="utf-8"
    )

    with patch(
        "obify.planning.development.providers.factory.build_story_development_provider",
        return_value=_FakePublisherProvider(),
    ):
        planned = CliRunner().invoke(cli, ["publish", "plan", str(video)])
    assert planned.exit_code == 0, planned.output

    result = CliRunner().invoke(
        cli,
        ["publish", "thumbnail", str(video), "--provider", "fake", "--count", "3"],
    )

    assert result.exit_code == 0, result.output
    assert "Thumbnail jobs complete: 3" in result.output
    assert (video / "assets" / "thumbnails" / "thumbnail-01.png").exists()
    assert (video / "assets" / "thumbnails" / "thumbnail-02.png").exists()
    assert (video / "assets" / "thumbnails" / "thumbnail-03.png").exists()
    payload = (video / "assets" / "thumbnails" / "thumbnail-03.png").read_bytes()
    data = json.loads(payload.split(b"\n", 1)[1].decode("utf-8"))
    assert "before/after or consequence contrast" in data["prompt"]


def test_publish_thumbnail_sends_named_character_references_to_provider(tmp_path: Path):
    video = tmp_path / "episode-01"
    video.mkdir()
    reference = video / "assets" / "references" / "characters" / "peggy-smith" / "approved.png"
    reference.parent.mkdir(parents=True)
    reference.write_bytes(b"reference")
    registry = video / "inputs" / "references" / "characters.yaml"
    registry.parent.mkdir(parents=True)
    registry.write_text(
        "version: 1\n"
        "characters:\n"
        "- id: peggy-smith\n"
        "  name: Peggy Smith\n"
        "  prompt: Elderly blind Scottish woman.\n"
        "  reference_images:\n"
        "  - assets/references/characters/peggy-smith/approved.png\n"
        "  lock_strength: high\n"
        "  approved: true\n",
        encoding="utf-8",
    )
    (video / "publish").mkdir()
    (video / "publish" / "youtube-package.json").write_text(
        json.dumps(
            {
                "platform": "youtube",
                "episode_slug": "episode-01",
                "channel": "Test",
                "publishing_settings": {"thumbnail": {"default_count": 1}},
                "selected_title": "Peggy Smith prayed in secret",
                "title_options": ["Peggy Smith prayed in secret"],
                "description": "Description",
                "thumbnail": {
                    "concept": "Peggy Smith in a cottage.",
                    "brief": "Use the named character.",
                    "prompt": "Peggy Smith sits beside an oil lamp.",
                    "negative_prompt": "bad",
                    "text_overlay": "",
                    "composition_notes": "Readable.",
                    "public_figures": {},
                },
                "tags": ["story"],
                "hashtags": ["#Story"],
                "chapters": [],
                "sources": [],
                "pinned_comment": "Comment",
                "seo_notes": [],
                "upload_checklist": ["Check thumbnail."],
            }
        ),
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli, ["publish", "thumbnail", str(video), "--provider", "fake", "--force"]
    )

    assert result.exit_code == 0, result.output
    payload = (video / "assets" / "thumbnails" / "thumbnail-01.png").read_bytes()
    data = json.loads(payload.split(b"\n", 1)[1].decode("utf-8"))
    assert data["params"]["characters"] == ["peggy-smith"]
    assert data["params"]["character_references_approved"] is True
    assert data["params"]["character_reference_images"] == [reference.as_posix()]


def test_publish_review_flags_overlong_thumbnail_text(tmp_path: Path):
    video = tmp_path / "episode-01"
    video.mkdir()
    (video / "publish").mkdir()
    (video / "publish" / "youtube-package.json").write_text(
        json.dumps(
            {
                "platform": "youtube",
                "episode_slug": "episode-01",
                "channel": "Test",
                "publishing_settings": {"thumbnail": {"default_count": 1}},
                "selected_title": "Episode One",
                "title_options": ["Episode One"],
                "description": "Description",
                "thumbnail": {
                    "concept": "Clear hook.",
                    "brief": "",
                    "prompt": "Make a thumbnail.",
                    "negative_prompt": "bad",
                    "text_overlay": "THIS IS WAY TOO MANY WORDS",
                    "composition_notes": "Readable.",
                    "public_figures": {},
                    "generated_paths": [],
                },
                "tags": ["story"],
                "hashtags": ["#Story"],
                "chapters": [],
                "sources": [],
                "pinned_comment": "Comment",
                "seo_notes": [],
                "upload_checklist": ["Check thumbnail."],
            }
        ),
        encoding="utf-8",
    )

    reviewed = CliRunner().invoke(cli, ["publish", "review", str(video), "--force"])

    assert reviewed.exit_code == 0, reviewed.output
    assert "thumbnail text_overlay should be 1-4 words" in reviewed.output


def test_publish_review_and_package_write_upload_files(tmp_path: Path):
    video = tmp_path / "episode-01"
    video.mkdir()
    (video / "story.md").write_text(
        "---\ntitle: Episode One\n---\n\nStory.", encoding="utf-8"
    )

    with patch(
        "obify.planning.development.providers.factory.build_story_development_provider",
        return_value=_FakePublisherProvider(),
    ):
        planned = CliRunner().invoke(cli, ["publish", "plan", str(video)])
    assert planned.exit_code == 0, planned.output

    reviewed = CliRunner().invoke(cli, ["publish", "review", str(video)])
    packaged = CliRunner().invoke(cli, ["publish", "package", str(video)])

    assert reviewed.exit_code == 0, reviewed.output
    assert packaged.exit_code == 0, packaged.output
    assert (video / "publish" / "youtube-review.md").exists()
    assert (video / "publish" / "youtube-final.json").exists()
    assert (video / "publish" / "youtube-final.md").exists()


def test_create_video_creates_expected_episode_skeleton(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "the-footnoted"
    (channel / "videos").mkdir(parents=True)
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "video",
            "the-footnoted",
            "episode-03-hidden-footnote",
            "--title",
            "The Hidden Footnote",
        ],
    )

    video = channel / "videos" / "episode-03-hidden-footnote"
    assert result.exit_code == 0, result.output
    for subdir in (
        "assets/voiceover",
        "assets/stills",
        "assets/motion",
        "assets/video",
        "assets/music",
        "assets/sfx",
        "assets/captions",
        "assets/thumbnails",
        "inputs/references",
        "inputs/brand",
        "inputs/existing-assets",
        "cache/planning",
        "cache/generation",
        "cache/render",
        "cache/qa",
        "output",
        "cache",
    ):
        assert (video / subdir).is_dir()
    assert not (video / "script.md").exists()
    video_config = yaml.safe_load((video / "obify.yaml").read_text(encoding="utf-8"))
    assert video_config["title"] == "The Hidden Footnote"
    assert video_config["slug"] == "episode-03-hidden-footnote"
    assert (video / "story.md").exists()
    assert (video / "research.md").exists()
    assert (video / "production.md").exists()
    assert (video / "source-material.md").exists()
    assert "Short name: episode seed" in (video / "story.md").read_text(
        encoding="utf-8"
    )
    assert "Short name: research assignment" in (video / "research.md").read_text(
        encoding="utf-8"
    )
    assert "Short name: how to make it" in (video / "production.md").read_text(
        encoding="utf-8"
    )
    assert "Short name: supplied raw material" in (
        video / "source-material.md"
    ).read_text(encoding="utf-8")
    assert not (video / "manifest.yaml").exists()


def test_create_video_derives_episode_slug_from_title(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "the-footnoted"
    (channel / "videos").mkdir(parents=True)
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "video",
            "the-footnoted",
            "--title",
            "Episode 01",
        ],
    )

    video = channel / "videos" / "episode-01"
    assert result.exit_code == 0, result.output
    assert video.is_dir()
    video_config = yaml.safe_load((video / "obify.yaml").read_text(encoding="utf-8"))
    assert video_config["title"] == "Episode 01"
    assert video_config["slug"] == "episode-01"


def test_create_video_ignores_legacy_channel_story_template(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "the-friday-ledger"
    template = channel / "inputs" / "references" / "story-template.md"
    template.parent.mkdir(parents=True)
    (channel / "videos").mkdir(parents=True)
    template.write_text(
        "# Friday Ledger Story\n\nUse this channel-specific brief.",
        encoding="utf-8",
    )
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "video",
            "the-friday-ledger",
            "--title",
            "Episode 01",
        ],
    )

    story = channel / "videos" / "episode-01" / "story.md"
    assert result.exit_code == 0, result.output
    story_text = story.read_text(encoding="utf-8")
    assert story_text != template.read_text(encoding="utf-8")
    assert "title: Episode 01" in story_text
    assert "# Episode Brief" in story_text
    video = channel / "videos" / "episode-01"
    assert (video / "research.md").exists()
    assert (video / "production.md").exists()
    assert (video / "source-material.md").exists()
    assert "# Research Brief" in (video / "research.md").read_text(encoding="utf-8")
    assert "Friday Ledger Story" not in story_text


def test_create_video_rejects_missing_channel(tmp_path: Path):
    content = tmp_path / "content"
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "video",
            "missing",
            "--title",
            "Episode 01",
        ],
    )

    assert result.exit_code != 0
    assert "channel not found" in result.output.lower()


def test_script_validate_succeeds_for_created_video(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "the-footnoted"
    (channel / "videos").mkdir(parents=True)
    s = tmp_path / "obify.settings.yaml"
    s.write_text(
        f"content_root: {content.as_posix()}\n"
        "planning:\n"
        "  planner: deterministic\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    create_result = runner.invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "video",
            "the-footnoted",
            "episode-03-hidden-footnote",
            "--title",
            "The Hidden Footnote",
        ],
    )
    assert create_result.exit_code == 0, create_result.output

    result = runner.invoke(
        cli,
        ["--settings", str(s), "script", "validate", "episode-03-hidden-footnote"],
    )

    assert result.exit_code == 0, result.output
    assert "Script: The Hidden Footnote - 1 scenes" in result.output
    assert "OK: script is ready for planning" in result.output


def test_script_validate_allows_silent_visual_scene(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "---\ntitle: Broken\n---\n\n## Scene 01\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["script", "validate", str(video)])

    assert result.exit_code == 0
    assert "OK: script is ready for planning" in result.output


def test_plan_command_writes_planning_cache(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "the-footnoted"
    (channel / "videos").mkdir(parents=True)
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    create_result = runner.invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "video",
            "the-footnoted",
            "episode-03-hidden-footnote",
            "--title",
            "The Hidden Footnote",
        ],
    )
    assert create_result.exit_code == 0, create_result.output

    result = runner.invoke(
        cli,
        ["--settings", str(s), "plan", "episode-03-hidden-footnote"],
    )

    video = channel / "videos" / "episode-03-hidden-footnote"
    plan_path = video / "cache" / "planning" / "plan.json"
    assert result.exit_code == 0, result.output
    assert "Production plan: The Hidden Footnote - 1 scenes" in result.output
    assert plan_path.exists()
    data = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
    assert data["title"] == "The Hidden Footnote"
    assert data["scenes"][0]["voiceover"]["output"] == "assets/voiceover/scene_01.mp3"


def test_plan_command_dry_run_does_not_write(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["plan", str(video), "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "no file written" in result.output
    assert not (video / "cache" / "planning" / "plan.json").exists()


def test_plan_command_uses_script_planner(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["plan", str(video)])

    assert result.exit_code == 0, result.output
    assert "Production plan: video - 1 scenes" in result.output


def test_plan_command_ignores_legacy_planning_settings(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        "planning:\n"
        "  planner: deterministic\n"
        "  fallback: deterministic\n"
        "  api_key_env: MISSING_OBIFY_TEST_KEY\n",
        encoding="utf-8",
    )
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["--settings", str(settings), "plan", str(video)],
    )

    assert result.exit_code == 0, result.output
    assert "Production plan: video - 1 scenes" in result.output
    assert "planner fallback:" not in result.output


def test_plan_readiness_command_reports_deterministic_ready(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["plan", "readiness", str(video)])

    assert result.exit_code == 0, result.output
    assert "Planning readiness: video" in result.output
    assert "OK: script is ready" in result.output
    assert "OK: project config loaded" in result.output
    assert "script planner is local and requires no agent" in result.output


def test_plan_readiness_command_does_not_require_llm_settings(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        "planning:\n"
        "  planner: intelligent\n"
        "  api_key_env: MISSING_OBIFY_TEST_KEY\n",
        encoding="utf-8",
    )
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(
        cli, ["--settings", str(settings), "plan", "readiness", str(video)]
    )

    assert result.exit_code == 0, result.output
    assert "Planning readiness: video" in result.output
    assert "OK: script is ready" in result.output
    assert "ERROR:" not in result.output
    assert "MISSING_OBIFY_TEST_KEY" not in result.output


def test_manifest_compile_command_writes_manifest_from_plan(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "the-footnoted"
    (channel / "videos").mkdir(parents=True)
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    create_result = runner.invoke(
        cli,
        [
            "--settings",
            str(s),
            "create",
            "video",
            "the-footnoted",
            "episode-03-hidden-footnote",
            "--title",
            "The Hidden Footnote",
        ],
    )
    assert create_result.exit_code == 0, create_result.output
    plan_result = runner.invoke(
        cli,
        ["--settings", str(s), "plan", "episode-03-hidden-footnote"],
    )
    assert plan_result.exit_code == 0, plan_result.output

    result = runner.invoke(
        cli,
        [
            "--settings",
            str(s),
            "manifest",
            "compile",
            "episode-03-hidden-footnote",
            "--force",
        ],
    )

    video = channel / "videos" / "episode-03-hidden-footnote"
    data = yaml.safe_load((video / "manifest.yaml").read_text(encoding="utf-8"))
    assert result.exit_code == 0, result.output
    assert "Manifest: The Hidden Footnote - 1 scenes" in result.output
    assert data["provenance"]["source_plan"] == "cache/planning/plan.json"
    assert data["provenance"]["plan_hash"].startswith("sha256:")
    assert data["provenance"]["compiled_at"]
    assert data["scenes"][0]["voiceover"]["type"] == "generated"
    assert data["scenes"][0]["still"]["type"] == "generated"
    assert data["scenes"][0]["visuals"][0]["type"] == "still"


def test_manifest_compile_requires_force_when_manifest_exists(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    plan_result = runner.invoke(cli, ["plan", str(video)])
    assert plan_result.exit_code == 0, plan_result.output
    (video / "manifest.yaml").write_text("existing", encoding="utf-8")

    result = runner.invoke(cli, ["manifest", "compile", str(video)])

    assert result.exit_code == 2
    assert "pass --force" in result.output


def test_plan_inspect_command(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    plan_result = runner.invoke(cli, ["plan", str(video)])
    assert plan_result.exit_code == 0, plan_result.output

    inspect_result = runner.invoke(cli, ["plan", "inspect", str(video)])
    assert inspect_result.exit_code == 0, inspect_result.output
    assert "Plan inspect: video - 1 scenes" in inspect_result.output
    assert "OK: plan is ready for manifest compile" in inspect_result.output
    assert "approved:" not in inspect_result.output


def test_plan_status_reports_manifest_ready_after_compile(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    assert runner.invoke(cli, ["plan", str(video)]).exit_code == 0
    assert (
        runner.invoke(cli, ["manifest", "compile", str(video), "--force"]).exit_code
        == 0
    )

    result = runner.invoke(cli, ["plan", "status", str(video)])

    assert result.exit_code == 0, result.output
    assert "Plan status: video" in result.output
    assert "manifest provenance: yes" in result.output
    assert "OK: manifest is ready for generation" in result.output


def test_generate_all_blocks_manifest_without_plan_provenance(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "v",
                "slug": "v",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "visual": {"type": "still", "path": "assets/stills/img.png"},
                    },
                ],
            }
        )
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "all", str(v), "--provider", "fake"])

    assert result.exit_code == 1
    assert "manifest is not ready for generation" in result.output
    assert not (v / "assets" / "voiceover" / "s1.mp3").exists()


def test_manifest_compile_writes_current_plan_provenance(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    plan_result = runner.invoke(cli, ["plan", str(video)])
    assert plan_result.exit_code == 0, plan_result.output

    result = runner.invoke(cli, ["manifest", "compile", str(video), "--force"])

    assert result.exit_code == 0, result.output
    data = yaml.safe_load((video / "manifest.yaml").read_text(encoding="utf-8"))
    assert data["provenance"]["plan_hash"].startswith("sha256:")
    assert "approved_at" not in data["provenance"]


def test_manifest_compile_rejects_removed_approval_option(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    plan_result = runner.invoke(cli, ["plan", str(video)])
    assert plan_result.exit_code == 0, plan_result.output

    result = runner.invoke(
        cli,
        ["manifest", "compile", str(video), "--force", "--allow-unapproved"],
    )

    assert result.exit_code == 2
    assert "No such option: --allow-unapproved" in result.output
