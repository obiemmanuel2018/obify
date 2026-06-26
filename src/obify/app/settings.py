"""Minimal runtime settings for the V2-only Obify application."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


class SettingsError(ValueError):
    """Raised when the V2 settings file is invalid."""


@dataclass(frozen=True)
class FFmpegSettings:
    exe: str | None = None
    temp_dir: Path | None = None


@dataclass(frozen=True)
class AfterEffectsSettings:
    app_exe: str | None = None
    aerender_exe: str | None = None
    nexrender_work_dir: Path | None = None
    nexrender_min_free_gb: float = 10.0
    templates_dir: Path = field(default_factory=lambda: Path.home() / "obify" / "templates")


@dataclass(frozen=True)
class FalSettings:
    api_key: str | None = None


@dataclass(frozen=True)
class ElevenLabsSettings:
    api_key: str | None = None


@dataclass(frozen=True)
class OpenAISettings:
    api_key: str | None = None


@dataclass(frozen=True)
class AnthropicSettings:
    api_key: str | None = None


@dataclass(frozen=True)
class TavilySettings:
    api_key: str | None = None


@dataclass(frozen=True)
class ProviderSettings:
    fal: FalSettings = field(default_factory=FalSettings)
    elevenlabs: ElevenLabsSettings = field(default_factory=ElevenLabsSettings)
    openai: OpenAISettings = field(default_factory=OpenAISettings)
    anthropic: AnthropicSettings = field(default_factory=AnthropicSettings)
    tavily: TavilySettings = field(default_factory=TavilySettings)


@dataclass(frozen=True)
class Settings:
    content_root: Path = field(default_factory=lambda: Path.home() / "obify" / "content")
    ffmpeg: FFmpegSettings = field(default_factory=FFmpegSettings)
    after_effects: AfterEffectsSettings = field(default_factory=AfterEffectsSettings)
    providers: ProviderSettings = field(default_factory=ProviderSettings)


def default_settings_path() -> Path:
    home = os.environ.get("OBIFY_HOME")
    if home:
        return Path(home) / "settings.yaml"
    cwd = Path.cwd().resolve()
    for parent in (cwd, *cwd.parents):
        candidate = parent / "obify.settings.yaml"
        if candidate.exists():
            return candidate
    return Path.home() / ".config" / "obify" / "settings.yaml"


def load_settings(path: Path | None = None) -> Settings:
    path = path or default_settings_path()
    try:
        exists = path.exists()
    except OSError:
        # A user-level default path can be inaccessible in sandboxed or managed
        # environments; V2 remains usable with its self-contained defaults.
        return Settings()
    if not exists:
        return Settings()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise SettingsError(f"could not parse {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise SettingsError(f"{path}: top-level must be a mapping")
    # Existing installations may still contain retired V1 configuration blocks.
    # V2 deliberately reads only the runtime fields it owns during cutover.
    return Settings(
        content_root=_path(raw.get("content_root"), default=Settings().content_root),
        ffmpeg=_ffmpeg_settings(raw.get("ffmpeg") or {}),
        after_effects=_after_effects_settings(raw.get("after_effects") or {}),
        providers=_provider_settings(raw.get("providers") or {}),
    )


def _ffmpeg_settings(raw: object) -> FFmpegSettings:
    if not isinstance(raw, dict):
        raise SettingsError("ffmpeg must be a mapping")
    unknown = sorted(set(raw) - {"exe", "temp_dir"})
    if unknown:
        raise SettingsError("ffmpeg contains unsupported key(s): " + ", ".join(unknown))
    return FFmpegSettings(exe=_optional_string(raw.get("exe"), "ffmpeg.exe"), temp_dir=_optional_path(raw.get("temp_dir")))


def _after_effects_settings(raw: object) -> AfterEffectsSettings:
    if not isinstance(raw, dict):
        raise SettingsError("after_effects must be a mapping")
    allowed = {"app_exe", "aerender_exe", "nexrender_work_dir", "nexrender_min_free_gb", "templates_dir"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise SettingsError("after_effects contains unsupported key(s): " + ", ".join(unknown))
    minimum = raw.get("nexrender_min_free_gb", 10.0)
    if not isinstance(minimum, (int, float)) or minimum < 0.1:
        raise SettingsError("after_effects.nexrender_min_free_gb must be at least 0.1")
    default = AfterEffectsSettings()
    return AfterEffectsSettings(
        app_exe=_optional_string(raw.get("app_exe"), "after_effects.app_exe"),
        aerender_exe=_optional_string(raw.get("aerender_exe"), "after_effects.aerender_exe"),
        nexrender_work_dir=_optional_path(raw.get("nexrender_work_dir")),
        nexrender_min_free_gb=float(minimum),
        templates_dir=_path(raw.get("templates_dir"), default=default.templates_dir),
    )


def _provider_settings(raw: object) -> ProviderSettings:
    if not isinstance(raw, dict):
        raise SettingsError("providers must be a mapping")
    unknown = sorted(set(raw) - {"fal", "elevenlabs", "openai", "anthropic", "tavily"})
    if unknown:
        raise SettingsError("providers contains unsupported key(s): " + ", ".join(unknown))
    return ProviderSettings(
        fal=FalSettings(api_key=_provider_key(raw.get("fal") or {}, "providers.fal")),
        elevenlabs=ElevenLabsSettings(api_key=_provider_key(raw.get("elevenlabs") or {}, "providers.elevenlabs")),
        openai=OpenAISettings(api_key=_provider_key(raw.get("openai") or {}, "providers.openai")),
        anthropic=AnthropicSettings(api_key=_provider_key(raw.get("anthropic") or {}, "providers.anthropic")),
        tavily=TavilySettings(api_key=_provider_key(raw.get("tavily") or {}, "providers.tavily")),
    )


def _provider_key(raw: object, label: str) -> str | None:
    if not isinstance(raw, dict):
        raise SettingsError(f"{label} must be a mapping")
    unknown = sorted(set(raw) - {"api_key"})
    if unknown:
        raise SettingsError(f"{label} contains unsupported key(s): " + ", ".join(unknown))
    return _optional_string(raw.get("api_key"), f"{label}.api_key")


def _path(value: object, *, default: Path) -> Path:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise SettingsError("path settings must be non-empty strings")
    return Path(value).expanduser()


def _optional_path(value: object) -> Path | None:
    return None if value is None else _path(value, default=Path())


def _optional_string(value: object, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{label} must be a non-empty string")
    return value.strip()
