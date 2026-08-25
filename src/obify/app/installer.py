"""Installer-side activation for the packaged, per-user Obify runtime."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Callable

from obify.app.marketplace import default_marketplace_path, register_bundled_plugin
from obify.app.runtime import RuntimeLayout


class InstallError(RuntimeError):
    """Raised when a staged runtime cannot safely become the active runtime."""


def activate_staged_runtime(
    *,
    layout: RuntimeLayout,
    version: str,
    staged_runtime: Path,
    bundled_plugin: Path,
    readiness_check: Callable[[Path], bool] | None = None,
    marketplace_path: Path | None = None,
) -> None:
    """Atomically activate a verified staged build and preserve the previous healthy runtime."""

    if not staged_runtime.is_dir() or not (staged_runtime / "runtime-manifest.json").is_file():
        raise InstallError("The staged Obify runtime is incomplete.")
    if not (bundled_plugin / ".codex-plugin" / "plugin.json").is_file():
        raise InstallError("The bundled Codex plugin is incomplete.")
    target = layout.version_dir(version)
    if target.exists():
        raise InstallError(f"Obify version {version} is already installed.")
    layout.versions_dir.mkdir(parents=True, exist_ok=True)
    layout.state_dir.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.installing")
    if temporary.exists():
        shutil.rmtree(temporary)
    shutil.copytree(staged_runtime, temporary)
    temporary.replace(target)
    previous = layout.root / "previous"
    _replace_current(layout, target, previous)
    _write_launchers(layout)
    _install_plugin(layout, bundled_plugin)
    check = readiness_check or _default_readiness_check
    if not check(layout.current_dir):
        _restore_previous(layout, previous)
        raise InstallError("The updated runtime did not pass readiness; the previous runtime was restored.")
    _write_install_state(layout, version)
    register_bundled_plugin(
        marketplace_path=marketplace_path or default_marketplace_path(),
        plugin_path=layout.plugin_dir,
    )


def _replace_current(layout: RuntimeLayout, target: Path, previous: Path) -> None:
    if previous.exists():
        shutil.rmtree(previous)
    if layout.current_dir.exists():
        layout.current_dir.replace(previous)
    shutil.copytree(target, layout.current_dir)


def _restore_previous(layout: RuntimeLayout, previous: Path) -> None:
    if layout.current_dir.exists():
        shutil.rmtree(layout.current_dir)
    if previous.exists():
        previous.replace(layout.current_dir)


def _write_launchers(layout: RuntimeLayout) -> None:
    layout.launcher_dir.mkdir(parents=True, exist_ok=True)
    for command in ("obify", "obify-mcp"):
        executable = layout.current_dir / "bin" / (f"{command}.exe" if sys.platform == "win32" else command)
        if not executable.exists():
            raise InstallError(f"Runtime does not contain {command} launcher.")
        launcher = layout.launcher_path(command)
        if sys.platform == "win32":
            launcher.write_text(f'@echo off\r\n"{executable}" %*\r\n', encoding="utf-8")
        else:
            launcher.write_text(f'#!/bin/sh\nexec "{executable}" "$@"\n', encoding="utf-8")
            launcher.chmod(0o700)


def _install_plugin(layout: RuntimeLayout, bundled_plugin: Path) -> None:
    if layout.plugin_dir.exists():
        shutil.rmtree(layout.plugin_dir)
    shutil.copytree(bundled_plugin, layout.plugin_dir)
    config_path = layout.plugin_dir / ".mcp.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["mcpServers"]["obify"]["command"] = str(layout.launcher_path("obify-mcp"))
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def _default_readiness_check(current_dir: Path) -> bool:
    executable = current_dir / "bin" / ("obify-mcp.exe" if sys.platform == "win32" else "obify-mcp")
    try:
        completed = subprocess.run(
            [str(executable), "doctor"],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except OSError:
        return False
    return completed.returncode == 0


def _write_install_state(layout: RuntimeLayout, version: str) -> None:
    state_path = layout.state_dir / "install.json"
    payload = {"active_version": version, "pid": os.getpid()}
    state_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
