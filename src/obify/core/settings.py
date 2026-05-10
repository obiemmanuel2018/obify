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
class AgentSettings:
    api_key: str | None = None
    model: str = "claude-sonnet-4-6"


def _default_content_root() -> Path:
    return Path.home() / "obify" / "content"


@dataclass(frozen=True)
class Settings:
    content_root: Path = field(default_factory=_default_content_root)
    renderer: RendererSettings = field(default_factory=RendererSettings)
    ffmpeg: FFmpegSettings = field(default_factory=FFmpegSettings)
    agent: AgentSettings = field(default_factory=AgentSettings)
    whisper_cache_dir: Path | None = None
    agent_cache_dir: Path | None = None


def default_settings_path() -> Path:
    """Return the auto-discovery path for settings.yaml.

    Order of preference:
      1. $OBIFY_HOME/settings.yaml (if OBIFY_HOME is set)
      2. ~/.config/obify/settings.yaml (XDG-style fallback)
    """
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
    """Load settings from `path`, or auto-discover, or return all-defaults.

    If the file is missing, returns a fresh `Settings()` (defaults). If the
    file exists but is malformed YAML or has the wrong shape, raises
    `SettingsError` so the caller can surface a clear CLI error.
    """
    if path is None:
        path = default_settings_path()
    if not path.exists():
        # Still check environment variable for agent API key even if config file missing
        agent = AgentSettings(
            api_key=os.environ.get("ANTHROPIC_API_KEY"),
            model="claude-sonnet-4-6",
        )
        return Settings(agent=agent)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise SettingsError(f"could not parse {path}: {e}") from e
    if not isinstance(raw, dict):
        raise SettingsError(f"{path}: top-level must be a mapping, got {type(raw).__name__}")

    cr = raw.get("content_root")
    rd = raw.get("renderer", {}) or {}
    fm = raw.get("ffmpeg", {}) or {}
    ag = raw.get("agent", {}) or {}

    agent = AgentSettings(
        api_key=ag.get("api_key") or os.environ.get("ANTHROPIC_API_KEY"),
        model=ag.get("model", "claude-sonnet-4-6"),
    )

    return Settings(
        content_root=Path(cr).expanduser() if cr else _default_content_root(),
        renderer=RendererSettings(default=rd.get("default", "ffmpeg")),
        ffmpeg=FFmpegSettings(exe=fm.get("exe")),
        agent=agent,
    )


class SettingsError(Exception):
    """Raised when a settings file is unparseable or malformed."""
