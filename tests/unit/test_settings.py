from __future__ import annotations

from pathlib import Path
import os

import pytest

from obify.core.settings import (
    Settings, RendererSettings, FFmpegSettings,
    SettingsError, default_settings_path, load_settings,
)


def test_missing_file_returns_defaults(tmp_path: Path):
    s = load_settings(tmp_path / "nope.yaml")
    assert s == Settings()
    assert s.renderer.default == "ffmpeg"
    assert s.ffmpeg.exe is None
    assert s.content_root is None


def test_full_yaml_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "content_root: C:/content\n"
        "renderer:\n"
        "  default: fake\n"
        "ffmpeg:\n"
        "  exe: 'C:\\bin\\ffmpeg.exe'\n",
        encoding="utf-8",
    )
    s = load_settings(p)
    assert s.content_root == Path("C:/content")
    assert s.renderer.default == "fake"
    assert s.ffmpeg.exe == r"C:\bin\ffmpeg.exe"


def test_partial_yaml_uses_defaults_for_missing(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("renderer:\n  default: fake\n", encoding="utf-8")
    s = load_settings(p)
    assert s.renderer.default == "fake"
    assert s.ffmpeg.exe is None
    assert s.content_root is None


def test_empty_file_returns_defaults(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("", encoding="utf-8")
    s = load_settings(p)
    assert s == Settings()


def test_malformed_yaml_raises(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("content_root: [unclosed\n", encoding="utf-8")
    with pytest.raises(SettingsError):
        load_settings(p)


def test_top_level_not_mapping_raises(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(SettingsError):
        load_settings(p)


def test_default_path_uses_obify_home(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OBIFY_HOME", str(tmp_path))
    assert default_settings_path() == tmp_path / "settings.yaml"


def test_default_path_falls_back_to_home_config(monkeypatch):
    monkeypatch.delenv("OBIFY_HOME", raising=False)
    p = default_settings_path()
    assert p.parts[-3:] == (".config", "obify", "settings.yaml")
