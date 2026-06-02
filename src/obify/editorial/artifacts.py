from __future__ import annotations

import json
from pathlib import Path

from obify.editorial.models import EditorialVerificationReport


def default_editorial_artifact_dir(content_path: Path) -> Path:
    return Path(content_path).parent / "cache" / "editorial"


def write_editorial_verification(
    cache_dir: Path,
    report: EditorialVerificationReport,
) -> Path:
    path = Path(cache_dir) / "verification.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    return path
