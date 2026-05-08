from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class FFmpegSettings:
    exe: str | None = None  # None means use "ffmpeg" from PATH


@dataclass(frozen=True)
class RendererSettings:
    default: str = "ffmpeg"


@dataclass(frozen=True)
class Settings:
    content_root: Path | None = None
    renderer: RendererSettings = field(default_factory=RendererSettings)
    ffmpeg: FFmpegSettings = field(default_factory=FFmpegSettings)


def default_settings_path() -> Path:
    """Return the auto-discovery path for settings.yaml.

    Order of preference:
      1. $OBIFY_HOME/settings.yaml (if OBIFY_HOME is set)
      2. ~/.config/obify/settings.yaml (XDG-style fallback)
    """
    home = os.environ.get("OBIFY_HOME")
    if home:
        return Path(home) / "settings.yaml"
    return Path.home() / ".config" / "obify" / "settings.yaml"


def load_settings(path: Path | None = None) -> Settings:
    """Load settings from `path`, or auto-discover, or return all-defaults.

    If the file is missing, returns a fresh `Settings()` (defaults). If the
    file exists but is malformed YAML or has the wrong shape, raises
    `SettingsError` so the caller can surface a clear CLI error.
    """
    if path is None:
        path = default_settings_path()
    if not path.exists():
        return Settings()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise SettingsError(f"could not parse {path}: {e}") from e
    if not isinstance(raw, dict):
        raise SettingsError(f"{path}: top-level must be a mapping, got {type(raw).__name__}")

    cr = raw.get("content_root")
    rd = raw.get("renderer", {}) or {}
    fm = raw.get("ffmpeg", {}) or {}

    return Settings(
        content_root=Path(cr) if cr else None,
        renderer=RendererSettings(default=rd.get("default", "ffmpeg")),
        ffmpeg=FFmpegSettings(exe=fm.get("exe")),
    )


class SettingsError(Exception):
    """Raised when a settings file is unparseable or malformed."""
