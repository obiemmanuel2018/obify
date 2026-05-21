from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


@dataclass(frozen=True)
class ScriptScene:
    id: str
    title: str
    heading: str
    voiceover: str
    voiceover_direction: str | None = None
    visual: str | None = None
    motion: str | None = None
    music: str | None = None
    sfx: str | None = None
    characters: tuple[str, ...] = ()
    duration: str | None = None
    notes: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    line: int = 0


@dataclass(frozen=True)
class ScriptDocument:
    path: Path | None
    frontmatter: dict[str, Any]
    title: str | None
    scenes: tuple[ScriptScene, ...]


@dataclass(frozen=True)
class ScriptIssue:
    level: Literal["error", "warning"]
    message: str
    line: int | None = None
