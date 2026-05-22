from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from obify.core.settings import Settings, load_settings


def load_tool_settings(
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> Settings:
    settings = load_settings(Path(settings_path) if settings_path else None)
    if content_root:
        settings = replace(settings, content_root=Path(content_root).expanduser())
    return settings
