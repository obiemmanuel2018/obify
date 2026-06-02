from __future__ import annotations

import json
from pathlib import Path

from obify.media.models import MediaResolutionReport


def default_media_artifact_dir(content_path: Path) -> Path:
    return Path(content_path).parent / "cache" / "media"


def write_media_resolution(cache_dir: Path, report: MediaResolutionReport) -> Path:
    path = Path(cache_dir) / "resolution.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    return path
