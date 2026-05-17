from __future__ import annotations

from pathlib import Path
import os

import pytest

from obify.core.settings import (
    Settings, RendererSettings, FFmpegSettings, AgentApiKeyEnvSettings, AgentSettings,
    ManifestModelSettings, ManifestSettings, ElevenLabsProviderSettings,
    SettingsError, agent_api_key_from_env, default_settings_path, load_settings,
)


def test_missing_file_returns_defaults(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    s = load_settings(tmp_path / "nope.yaml")
    assert s == Settings()
    assert s.renderer.default == "ffmpeg"
    assert s.ffmpeg.exe is None
    assert s.content_root == Path.home() / "obify" / "content"
    assert s.manifest.asset_coverage == "flexible"
    assert s.manifest.min_fit_score == 0.8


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


def test_manifest_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "manifest:\n"
        "  asset_coverage: flexible\n"
        "  min_fit_score: 0.72\n"
        "  models:\n"
        "    shot_plan: anthropic:claude-sonnet-4-6\n"
        "    music_plan: openai:gpt-5.4-mini\n",
        encoding="utf-8",
    )
    s = load_settings(p)
    assert s.manifest == ManifestSettings(
        asset_coverage="flexible",
        min_fit_score=0.72,
        models=ManifestModelSettings(
            shot_plan="anthropic:claude-sonnet-4-6",
            music_plan="openai:gpt-5.4-mini",
        ),
    )


def test_generation_provider_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    elevenlabs:\n"
        "      api_key_env: OBIFY_ELEVENLABS_API_KEY\n"
        "      base_url: https://example.test\n"
        "      voice_id: voice-123\n"
        "      model_id: eleven_turbo_v2_5\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.generation.providers.elevenlabs == ElevenLabsProviderSettings(
        api_key_env="OBIFY_ELEVENLABS_API_KEY",
        base_url="https://example.test",
        voice_id="voice-123",
        model_id="eleven_turbo_v2_5",
    )


def test_generation_provider_settings_reject_unknown_provider(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    other: {}\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="generation.providers"):
        load_settings(p)


def test_manifest_min_fit_score_must_be_between_zero_and_one(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("manifest:\n  min_fit_score: 1.2\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="manifest.min_fit_score"):
        load_settings(p)


def test_manifest_models_reject_unknown_stage(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("manifest:\n  models:\n    thumbnail: openai:gpt-5.4\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="manifest.models"):
        load_settings(p)


def test_partial_yaml_uses_defaults_for_missing(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("renderer:\n  default: fake\n", encoding="utf-8")
    s = load_settings(p)
    assert s.renderer.default == "fake"
    assert s.ffmpeg.exe is None
    assert s.content_root == Path.home() / "obify" / "content"


def test_empty_file_returns_defaults(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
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


def test_agent_settings_default_model(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    s = Settings()
    assert s.agent.model == "anthropic:claude-sonnet-4-6"


def test_agent_settings_keeps_default_env_mapping(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    s = load_settings(tmp_path / "missing.yaml")
    assert s.agent.api_key_env == AgentApiKeyEnvSettings()
    assert agent_api_key_from_env(s.agent.model, s.agent.api_key_env) == "sk-ant-from-env"


def test_agent_api_key_in_yaml_is_rejected(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "agent:\n"
        "  api_key: sk-ant-from-yaml\n"
        "  model: anthropic:claude-haiku-4-5-20251001\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="agent.api_key"):
        load_settings(p)


def test_agent_settings_yaml_uses_env_mapping(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    p = tmp_path / "settings.yaml"
    p.write_text(
        "agent:\n"
        "  model: anthropic:claude-haiku-4-5-20251001\n",
        encoding="utf-8",
    )
    s = load_settings(p)
    assert s.agent.model == "anthropic:claude-haiku-4-5-20251001"
    assert agent_api_key_from_env(s.agent.model, s.agent.api_key_env) == "sk-ant-from-env"


def test_agent_settings_openai_model_uses_openai_env(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-from-env")
    p = tmp_path / "settings.yaml"
    p.write_text("agent:\n  model: openai:gpt-5.4\n", encoding="utf-8")
    s = load_settings(p)
    assert s.agent.model == "openai:gpt-5.4"
    assert agent_api_key_from_env(s.agent.model, s.agent.api_key_env) == "sk-openai-from-env"


def test_agent_settings_can_map_provider_keys_to_custom_env_names(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OBIFY_OPENAI_API_KEY", "sk-openai-custom")
    p = tmp_path / "settings.yaml"
    p.write_text(
        "agent:\n"
        "  model: openai:gpt-5.4\n"
        "  api_key_env:\n"
        "    openai: OBIFY_OPENAI_API_KEY\n"
        "    anthropic: OBIFY_ANTHROPIC_API_KEY\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.agent.api_key_env == AgentApiKeyEnvSettings(
        openai="OBIFY_OPENAI_API_KEY",
        anthropic="OBIFY_ANTHROPIC_API_KEY",
    )
    assert agent_api_key_from_env(s.agent.model, s.agent.api_key_env) == "sk-openai-custom"


def test_agent_api_key_env_rejects_unknown_provider(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("agent:\n  api_key_env:\n    google: GOOGLE_API_KEY\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="agent.api_key_env"):
        load_settings(p)


def test_load_settings_reads_dotenv_next_to_settings(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("agent:\n  model: claude-haiku-4-5-20251001\n", encoding="utf-8")
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-from-dotenv\n", encoding="utf-8")

    s = load_settings(settings)

    assert agent_api_key_from_env(s.agent.model, s.agent.api_key_env) == "sk-ant-from-dotenv"


def test_load_settings_dotenv_does_not_override_real_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("agent:\n  model: claude-haiku-4-5-20251001\n", encoding="utf-8")
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-from-dotenv\n", encoding="utf-8")

    s = load_settings(settings)

    assert agent_api_key_from_env(s.agent.model, s.agent.api_key_env) == "sk-ant-from-env"


def test_load_settings_reads_dotenv_from_cwd(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    missing_settings = tmp_path / "missing.yaml"
    (tmp_path / ".env").write_text(
        'ANTHROPIC_API_KEY="sk-ant-from-cwd-dotenv"\n',
        encoding="utf-8",
    )

    s = load_settings(missing_settings)

    assert agent_api_key_from_env(s.agent.model, s.agent.api_key_env) == "sk-ant-from-cwd-dotenv"
