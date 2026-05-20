from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from obify.core.run_context import utc_now_iso


@dataclass(frozen=True)
class OperationEvent:
    version: int
    created_at: str
    event: str
    run_id: str | None
    status: str
    details: dict[str, Any]


def operational_log_path(video_dir: Path) -> Path:
    return video_dir / "cache" / "ops" / "events.jsonl"


def write_operation_event(
    video_dir: Path,
    *,
    event: str,
    run_id: str | None,
    status: str,
    details: dict[str, Any] | None = None,
) -> Path:
    path = operational_log_path(video_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = OperationEvent(
        version=1,
        created_at=utc_now_iso(),
        event=event,
        run_id=run_id,
        status=status,
        details=details or {},
    )
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(payload), sort_keys=True))
        f.write("\n")
    return path


def read_operation_events(video_dir: Path) -> list[OperationEvent]:
    path = operational_log_path(video_dir)
    if not path.exists():
        return []
    events: list[OperationEvent] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        events.append(OperationEvent(**json.loads(line)))
    return events
