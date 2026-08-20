from __future__ import annotations

from pathlib import Path

from obify.app.cli.commands import _resolve_plan_episode_path
from obify.app.projects import load_project_config
from obify.characters.registry import load_character_registry
from obify.intelligence.strategy.recommendations import load_episode_topic_references
from obify.storage import ChannelRef


def _nested_episode(tmp_path: Path, *, episode_id: str = "episode-001") -> tuple[Path, Path]:
    channel = tmp_path / "content" / "channels" / "demo"
    episode = channel / "videos" / "football" / f"01-{episode_id}"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "channel_id: demo\n"
        "tone: channel tone\n"
        "characters:\n"
        "  channel:\n"
        "    host:\n"
        "      lock: high\n"
        "      description: Recurring channel host.\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text(
        f"channel_id: demo\nepisode_id: {episode_id}\ntitle: Nested Episode\n",
        encoding="utf-8",
    )
    (episode / "input.md").write_text("# Nested football history\n", encoding="utf-8")
    return channel, episode


def test_channel_ref_resolves_nested_episode_layout(tmp_path: Path) -> None:
    channel_root, episode = _nested_episode(tmp_path)

    channel = ChannelRef.from_episode_root(episode)

    assert channel is not None
    assert channel.root == channel_root
    assert channel.channel_id == "demo"


def test_nested_episode_inherits_channel_config_and_characters(tmp_path: Path) -> None:
    channel_root, episode = _nested_episode(tmp_path)

    project = load_project_config(episode)
    registry = load_character_registry(
        episode,
        {"characters": project.effective_config["characters"]},
    )

    assert project.channel_dir == channel_root
    assert project.effective_config["tone"] == "channel tone"
    assert registry.get("host") is not None
    assert registry.get("host").scope == "channel"


def test_plan_path_resolution_finds_nested_episode(tmp_path: Path) -> None:
    _, episode = _nested_episode(tmp_path)

    resolved = _resolve_plan_episode_path(
        Path(episode.name),
        content_root=tmp_path / "content",
    )

    assert resolved == episode.resolve()


def test_topic_references_include_nested_episodes_and_skip_internal_directories(
    tmp_path: Path,
) -> None:
    channel_root, episode = _nested_episode(tmp_path)
    internal = channel_root / "videos" / "__catalog" / "ignored"
    internal.mkdir(parents=True)
    (internal / "obify.yaml").write_text("title: Ignore Me\n", encoding="utf-8")

    references = load_episode_topic_references(
        ChannelRef(root=channel_root, channel_id="demo")
    )

    assert tuple(item.reference_id for item in references) == (f"episode:{episode.name}",)
    assert references[0].text == "Nested Episode Nested football history"
