from __future__ import annotations

from pathlib import Path

import pytest

from obify.app.cli.commands import _resolve_plan_episode_path


def _initialized_episode(content_root: Path, channel_id: str, episode_id: str) -> Path:
    episode = content_root / "channels" / channel_id / "videos" / episode_id
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        f"channel_id: {channel_id}\nepisode_id: {episode_id}\n",
        encoding="utf-8",
    )
    return episode


def test_relative_videos_path_resolves_unique_initialized_channel_episode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content_root = tmp_path / "content"
    expected = _initialized_episode(content_root, "demo", "selected-video")
    workspace = tmp_path / "workspace"
    accidental = workspace / "videos" / "selected-video"
    accidental.mkdir(parents=True)
    monkeypatch.chdir(workspace)

    resolved = _resolve_plan_episode_path(
        Path("videos/selected-video"),
        content_root=content_root,
    )

    assert resolved == expected.resolve()


def test_relative_episode_name_must_be_unambiguous(tmp_path: Path) -> None:
    content_root = tmp_path / "content"
    _initialized_episode(content_root, "channel-a", "shared-video")
    _initialized_episode(content_root, "channel-b", "shared-video")

    with pytest.raises(Exception, match="exists in multiple channels"):
        _resolve_plan_episode_path(Path("videos/shared-video"), content_root=content_root)


def test_invalid_episode_directory_is_rejected_without_explicit_prompt(tmp_path: Path) -> None:
    invalid = tmp_path / "videos" / "not-an-episode"

    with pytest.raises(Exception, match="Not an initialized Obify episode"):
        _resolve_plan_episode_path(invalid, content_root=tmp_path / "content")


def test_explicit_prompt_allows_standalone_plan_directory(tmp_path: Path) -> None:
    standalone = tmp_path / "standalone"

    assert _resolve_plan_episode_path(
        standalone,
        content_root=tmp_path / "content",
        allow_uninitialized=True,
    ) == standalone.resolve()