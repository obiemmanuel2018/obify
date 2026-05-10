from __future__ import annotations

from pathlib import Path
import os

import pytest

from obify.core.settings import (
    Settings, RendererSettings, FFmpegSettings, AgentSettings,
    SettingsError, default_settings_path, load_settings,
)


def test_missing_file_returns_defaults(tmp_path: Path):
    s = load_settings(tmp_path / "nope.yaml")
    assert s == Settings()
    assert s.renderer.default == "ffmpeg"
    assert s.ffmpeg.exe is None
    assert s.content_root == Path.home() / "obify" / "content"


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
    assert s.content_root == Path.home() / "obify" / "content"


def test_empty_file_returns_defaults(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("", encoding="utf-8")
    s = load_settings(p)
    assert s == Settings()


def test_tilde_in_content_root_expands(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("content_root: ~/my-content\n", encoding="utf-8")
    s = load_settings(p)
    assert s.content_root == Path.home() / "my-content"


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


def test_default_path_falls_back_to_home_config(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("OBIFY_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    p = default_settings_path()
    assert p.parts[-3:] == (".config", "obify", "settings.yaml")


def test_default_path_discovers_parent_obify_settings(monkeypatch, tmp_path):
    monkeypatch.delenv("OBIFY_HOME", raising=False)
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("content_root: C:/content\n", encoding="utf-8")
    child = tmp_path / "project" / "sub"
    child.mkdir(parents=True)
    monkeypatch.chdir(child)
    assert default_settings_path() == settings


def test_agent_settings_default_no_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    s = Settings()
    assert s.agent.api_key is None
    assert s.agent.model == "claude-sonnet-4-6"


def test_agent_settings_from_env_var(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    s = load_settings(tmp_path / "missing.yaml")
    assert s.agent.api_key == "sk-ant-from-env"


def test_agent_settings_from_yaml_overrides_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    p = tmp_path / "settings.yaml"
    p.write_text(
        "agent:\n"
        "  api_key: sk-ant-from-yaml\n"
        "  model: claude-haiku-4-5-20251001\n",
        encoding="utf-8",
    )
    s = load_settings(p)
    assert s.agent.api_key == "sk-ant-from-yaml"
    assert s.agent.model == "claude-haiku-4-5-20251001"


def test_agent_settings_yaml_falls_back_to_env_when_key_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    p = tmp_path / "settings.yaml"
    p.write_text("agent:\n  model: claude-haiku-4-5-20251001\n", encoding="utf-8")
    s = load_settings(p)
    assert s.agent.api_key == "sk-ant-from-env"
    assert s.agent.model == "claude-haiku-4-5-20251001"
