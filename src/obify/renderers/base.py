from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from obify.core.models import SceneList


@dataclass(frozen=True)
class RenderRequest:
    scene_list: SceneList
    output_path: Path
    video_dir: Path | None = None
    scope_id: str | None = None


class Renderer(Protocol):
    def render(self, request: RenderRequest) -> Path: ...


class FakeRenderer:
    """In-process renderer that writes a marker file. For tests and CLI dev."""

    def render(self, request: RenderRequest) -> Path:
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        marker = (
            f"FAKE_RENDER\n"
            f"slug={request.scene_list.slug}\n"
            f"title={request.scene_list.title}\n"
            f"scenes={len(request.scene_list.scenes)}\n"
            f"duration_sec={request.scene_list.total_duration_sec}\n"
        )
        request.output_path.write_text(marker, encoding="utf-8")
        return request.output_path
