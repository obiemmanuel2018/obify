from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import json

from obify.presentation.models import PresentationPlan


class PresentationHistoryError(ValueError):
    pass


@dataclass(frozen=True)
class PresentationHistoryEntry:
    episode_id: str
    patterns: tuple[str, ...]
    template_family: str | None = None
    style_pack: str | None = None
    approved_at: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.episode_id, "presentation history episode_id")
        for pattern in self.patterns:
            _require_text(pattern, "presentation history pattern")

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "episode_id": self.episode_id,
            "patterns": list(self.patterns),
        }
        if self.template_family is not None:
            data["template_family"] = self.template_family
        if self.style_pack is not None:
            data["style_pack"] = self.style_pack
        if self.approved_at is not None:
            data["approved_at"] = self.approved_at
        return data


@dataclass(frozen=True)
class PresentationHistory:
    entries: tuple[PresentationHistoryEntry, ...] = ()

    def pattern_usage(self, *, recent_episodes: int | None = None) -> dict[str, int]:
        entries = self.entries[-recent_episodes:] if recent_episodes else self.entries
        usage: dict[str, int] = {}
        for entry in entries:
            for pattern in entry.patterns:
                usage[pattern] = usage.get(pattern, 0) + 1
        return usage

    def with_plan(self, episode_id: str, plan: PresentationPlan) -> PresentationHistory:
        entry = PresentationHistoryEntry(
            episode_id=episode_id,
            patterns=tuple(scene.pattern for scene in plan.scenes),
            template_family=plan.template_family,
            style_pack=plan.style_pack,
            approved_at=datetime.now(timezone.utc).isoformat(),
        )
        retained = tuple(item for item in self.entries if item.episode_id != episode_id)
        return PresentationHistory(entries=(*retained, entry))

    def to_dict(self) -> dict[str, Any]:
        return {"episodes": [entry.to_dict() for entry in self.entries]}


def load_presentation_history(path: Path) -> PresentationHistory:
    if not path.exists():
        return PresentationHistory()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PresentationHistoryError(f"invalid presentation history: {path}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("episodes"), list):
        raise PresentationHistoryError(f"{path}: presentation history must contain episodes")
    return PresentationHistory(
        entries=tuple(_entry_from_dict(item, path=path) for item in raw["episodes"])
    )


def write_presentation_history(history: PresentationHistory, path: Path) -> None:
    _write_json(path, history.to_dict())


def _entry_from_dict(data: Any, *, path: Path) -> PresentationHistoryEntry:
    if not isinstance(data, dict):
        raise PresentationHistoryError(f"{path}: history episode must be an object")
    episode_id = data.get("episode_id")
    patterns = data.get("patterns")
    if not isinstance(episode_id, str) or not isinstance(patterns, list):
        raise PresentationHistoryError(f"{path}: invalid history episode")
    if not all(isinstance(pattern, str) for pattern in patterns):
        raise PresentationHistoryError(f"{path}: history patterns must be strings")
    return PresentationHistoryEntry(
        episode_id=episode_id,
        patterns=tuple(patterns),
        template_family=_optional_text(data.get("template_family")),
        style_pack=_optional_text(data.get("style_pack")),
        approved_at=_optional_text(data.get("approved_at")),
    )


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise PresentationHistoryError(f"{field_name} must be a non-empty string")


def _optional_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
