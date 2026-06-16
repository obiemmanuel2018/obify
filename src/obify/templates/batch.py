from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from obify.core.settings import Settings
from obify.templates.adapters import (
    TemplateAdapterError,
    resolve_template_adapter,
    validate_adapter_against_template,
)
from obify.templates.compatibility import analyze_template_compatibility
from obify.templates.discovery import TemplateDiscoveryError, resolve_template_package
from obify.templates.smoke import smoke_passed
from obify.templates.validation import TemplateValidationError

BATCH_COMPATIBILITY_REPORT = Path("cache") / "ae" / "batch-compatibility.json"


class TemplateBatchError(RuntimeError):
    """Raised when a channel AE batch compatibility report cannot be produced."""


@dataclass(frozen=True)
class BatchTemplateCheck:
    video_dir: Path
    template_id: str | None
    render_mode: str | None
    adapter_id: str | None
    ok: bool
    issues: list[dict[str, Any]]
    compatibility: dict[str, Any] | None = None
    smoke: dict[str, Any] | None = None

    def to_dict(self, channel_dir: Path) -> dict[str, Any]:
        return {
            "video": _relative_path(self.video_dir, channel_dir),
            "template_id": self.template_id,
            "render_mode": self.render_mode,
            "adapter_id": self.adapter_id,
            "ok": self.ok,
            "issues": self.issues,
            "compatibility": self.compatibility,
            "smoke": self.smoke,
        }


@dataclass(frozen=True)
class BatchCompatibilityReport:
    channel_dir: Path
    items: list[BatchTemplateCheck]
    smoke_cache: dict[str, dict[str, Any]]
    report_path: Path

    @property
    def ok(self) -> bool:
        return all(item.ok for item in self.items)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "ok": self.ok,
            "channel_dir": str(self.channel_dir),
            "items": [item.to_dict(self.channel_dir) for item in self.items],
            "smoke_cache": self.smoke_cache,
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


def check_channel_template_compatibility(
    channel_dir: Path,
    *,
    settings: Settings,
    write_report: bool = True,
) -> BatchCompatibilityReport:
    channel_dir = Path(channel_dir).resolve()
    videos_dir = channel_dir / "videos"
    if not videos_dir.exists():
        raise TemplateBatchError(f"no videos/ directory under {channel_dir}")
    items: list[BatchTemplateCheck] = []
    smoke_cache: dict[str, dict[str, Any]] = {}
    for video_dir in _iter_episode_dirs(videos_dir):
        item = _check_video(video_dir, channel_dir=channel_dir, settings=settings, smoke_cache=smoke_cache)
        items.append(item)
    report_path = channel_dir / BATCH_COMPATIBILITY_REPORT
    report = BatchCompatibilityReport(
        channel_dir=channel_dir,
        items=items,
        smoke_cache=smoke_cache,
        report_path=report_path,
    )
    if write_report:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def effective_after_effects_channel_config(video_dir: Path) -> dict[str, Any]:
    video_dir = Path(video_dir)
    channel_dir = _channel_dir_for_episode(video_dir)
    channel = _load_yaml(channel_dir / "channel.yaml") if channel_dir else {}
    episode = _load_yaml(video_dir / "obify.yaml") or _load_yaml(video_dir / "config.yaml")
    return {
        "renderer": _first_string(
            _nested(episode, ("render", "renderer")),
            _nested(channel, ("render", "renderer")),
        ),
        "template": _first_string(
            _nested(episode, ("after_effects", "template")),
            _nested(episode, ("render", "template")),
            _nested(channel, ("after_effects", "template")),
            _nested(channel, ("render", "template")),
        ),
        "render_mode": _first_string(
            _nested(episode, ("after_effects", "render_mode")),
            _nested(episode, ("render", "mode")),
            _nested(channel, ("after_effects", "render_mode")),
            _nested(channel, ("render", "mode")),
        ),
        "adapter": _first_string(
            _nested(episode, ("after_effects", "adapter")),
            _nested(episode, ("render", "adapter")),
            _nested(channel, ("after_effects", "adapter")),
            _nested(channel, ("render", "adapter")),
        ),
    }


def _check_video(
    video_dir: Path,
    *,
    channel_dir: Path,
    settings: Settings,
    smoke_cache: dict[str, dict[str, Any]],
) -> BatchTemplateCheck:
    config = effective_after_effects_channel_config(video_dir)
    template_id = config.get("template")
    render_mode = config.get("render_mode")
    adapter_id = config.get("adapter")
    issues: list[dict[str, Any]] = []
    compatibility: dict[str, Any] | None = None
    smoke: dict[str, Any] | None = None
    if config.get("renderer") not in {None, "after_effects", "AfterEffectsRenderer"}:
        return BatchTemplateCheck(video_dir, template_id, render_mode, adapter_id, True, [])
    if not template_id:
        issues.append(_issue("error", "missing_template", "No AE template is selected for this episode."))
        return BatchTemplateCheck(video_dir, template_id, render_mode, adapter_id, False, issues)
    try:
        package = resolve_template_package(template_id, settings=settings, project_dir=video_dir)
        compatibility_report = analyze_template_compatibility(package)
        compatibility = {
            "class_id": compatibility_report.class_id,
            "class_label": compatibility_report.class_label,
            "recommended_render_mode": compatibility_report.recommended_render_mode,
            "confidence": compatibility_report.confidence,
        }
        if compatibility_report.blocking_issues:
            for issue in compatibility_report.blocking_issues:
                issues.append(_issue("error", issue.code, issue.message))
        if render_mode and render_mode not in {"after_effects", "hybrid", "overlay"}:
            issues.append(_issue("error", "invalid_render_mode", f"Unsupported AE render mode: {render_mode}"))
        if adapter_id:
            adapter = resolve_template_adapter(adapter_id)
            adapter_report = validate_adapter_against_template(adapter, package)
            for issue in adapter_report.issues:
                issues.append(issue.to_dict())
        smoke = _cached_smoke_status(package, smoke_cache)
    except (TemplateDiscoveryError, TemplateValidationError, TemplateAdapterError, RuntimeError) as exc:
        issues.append(_issue("error", "compatibility_check_failed", str(exc)))
    return BatchTemplateCheck(
        video_dir=video_dir,
        template_id=template_id,
        render_mode=render_mode,
        adapter_id=adapter_id,
        ok=not any(issue.get("level") == "error" for issue in issues),
        issues=issues,
        compatibility=compatibility,
        smoke=smoke,
    )


def _cached_smoke_status(package, smoke_cache: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if package.id in smoke_cache:
        return smoke_cache[package.id]
    report_path = package.root / "cache" / "smoke" / "smoke-report.json"
    payload = {
        "template_id": package.id,
        "passed": smoke_passed(package),
        "report_path": str(report_path),
        "status": "missing",
    }
    if report_path.exists():
        try:
            data = json.loads(report_path.read_text(encoding="utf-8"))
            payload["status"] = str(data.get("status") or ("passed" if data.get("passed") else "prepared"))
            payload["executed"] = data.get("executed")
        except (OSError, json.JSONDecodeError):
            payload["status"] = "invalid"
    smoke_cache[package.id] = payload
    return payload


def _iter_episode_dirs(videos_dir: Path) -> tuple[Path, ...]:
    return tuple(
        path
        for path in sorted(videos_dir.iterdir())
        if path.is_dir() and (path / "manifest.yaml").exists()
    )


def _channel_dir_for_episode(video_dir: Path) -> Path | None:
    return video_dir.parent.parent if video_dir.parent.name == "videos" else None


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return raw if isinstance(raw, dict) else {}


def _nested(data: dict[str, Any], path: tuple[str, ...]) -> Any:
    current: Any = data
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _first_string(*values: Any) -> str | None:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _issue(level: str, code: str, message: str) -> dict[str, Any]:
    return {"level": level, "code": code, "message": message}


def _relative_path(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path)
