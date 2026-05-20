from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict, replace
from enum import Enum
from pathlib import Path


class RenderStatus(str, Enum):
    NEVER_RUN = "never_run"
    QUEUED = "queued"
    RENDERING = "rendering"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class VideoState:
    version: int = 1
    status: RenderStatus = RenderStatus.NEVER_RUN
    input_hash: str | None = None
    asset_hashes: dict[str, str] = field(default_factory=dict)
    duration_cache: dict[str, float] = field(default_factory=dict)
    output_path: str | None = None
    output_size_bytes: int | None = None
    output_duration_sec: float | None = None
    render_time_sec: float | None = None
    run_id: str | None = None
    last_run: str | None = None
    last_error: str | None = None

    @classmethod
    def fresh(cls) -> "VideoState":
        return cls()

    def with_status(self, status: RenderStatus, last_error: str | None = None) -> "VideoState":
        return replace(self, status=status, last_error=last_error)

    def with_render_done(
        self,
        *,
        input_hash: str,
        asset_hashes: dict[str, str],
        duration_cache: dict[str, float],
        output_path: str,
        output_size_bytes: int,
        output_duration_sec: float,
        render_time_sec: float,
        run_id: str | None = None,
        last_run: str,
    ) -> "VideoState":
        return replace(
            self,
            status=RenderStatus.DONE,
            input_hash=input_hash,
            asset_hashes=asset_hashes,
            duration_cache=duration_cache,
            output_path=output_path,
            output_size_bytes=output_size_bytes,
            output_duration_sec=output_duration_sec,
            render_time_sec=render_time_sec,
            run_id=run_id,
            last_run=last_run,
            last_error=None,
        )

    def should_skip(self, *, input_hash: str) -> bool:
        return self.status == RenderStatus.DONE and self.input_hash == input_hash

    def recover_from_crash(self) -> "VideoState":
        if self.status == RenderStatus.RENDERING:
            return replace(
                self,
                status=RenderStatus.FAILED,
                last_error="previous run did not finish (crash recovery)",
            )
        return self


def load_state(path: Path) -> VideoState:
    if not path.exists():
        return VideoState.fresh()
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("run_id", None)
    data["status"] = RenderStatus(data["status"])
    return VideoState(**data)


def save_state(path: Path, state: VideoState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(state)
    data["status"] = state.status.value
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    tmp.replace(path)
