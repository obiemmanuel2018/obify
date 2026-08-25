"""Stable, per-user locations used by the packaged Obify runtime."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


class RuntimeLayoutError(ValueError):
    """Raised when a runtime location would escape its per-user root."""


class UnsupportedRuntimeError(RuntimeError):
    """Raised when the private beta is used outside its supported Windows platform."""


@dataclass(frozen=True)
class RuntimeLayout:
    """The versioned runtime layout shared by installers, MCP, and updater code."""

    root: Path

    @property
    def versions_dir(self) -> Path:
        return self.root / "versions"

    @property
    def current_dir(self) -> Path:
        return self.root / "current"

    @property
    def plugin_dir(self) -> Path:
        return self.root / "plugin"

    @property
    def launcher_dir(self) -> Path:
        return self.root / "bin"

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    @property
    def bundled_ffmpeg_dir(self) -> Path:
        return self.current_dir / "ffmpeg"

    def bundled_executable(self, name: str) -> Path | None:
        suffix = ".exe" if sys.platform == "win32" else ""
        candidate = self.bundled_ffmpeg_dir / f"{name}{suffix}"
        return candidate if candidate.is_file() else None

    def version_dir(self, version: str) -> Path:
        if not version or any(part in {"", ".", ".."} for part in Path(version).parts):
            raise RuntimeLayoutError("runtime version must be a simple non-empty identifier")
        return self.versions_dir / version

    def launcher_path(self, name: str) -> Path:
        suffix = ".cmd" if sys.platform == "win32" else ""
        return self.launcher_dir / f"{name}{suffix}"


def default_runtime_layout() -> RuntimeLayout:
    """Return the supported no-admin Windows x64 per-user runtime location."""

    override = os.environ.get("OBIFY_RUNTIME_HOME")
    if override:
        return RuntimeLayout(Path(override).expanduser().resolve())
    if sys.platform != "win32":
        raise UnsupportedRuntimeError(
            "Obify private beta currently supports Windows x64 only. "
            "macOS, Linux, and Windows ARM are not available yet."
        )
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return RuntimeLayout(Path(local_app_data) / "Obify")
    return RuntimeLayout(Path.home() / "AppData" / "Local" / "Obify")
