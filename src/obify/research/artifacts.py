from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from obify.research.models import RawResearchResult, ResearchDossier, ResearchRequest


def default_research_artifact_dir(content_path: Path) -> Path:
    return Path(content_path).parent / "cache" / "research"


def write_raw_research_artifacts(
    cache_dir: Path,
    *,
    request: ResearchRequest,
    result: RawResearchResult,
) -> tuple[Path, ...]:
    return (
        _write_json(cache_dir / "request.json", request.to_dict()),
        _write_json(cache_dir / "raw.json", result.to_dict()),
        _write_text(cache_dir / "report.md", result.report),
        _write_json(cache_dir / "sources.json", list(result.sources)),
        _write_json(cache_dir / "media-candidates.json", list(result.media_candidates)),
        _write_json(cache_dir / "costs.json", result.costs),
    )


def write_research_dossier(cache_dir: Path, dossier: ResearchDossier) -> Path:
    return _write_json(cache_dir / "dossier.json", dossier.to_dict())


def load_research_dossier(path: Path) -> ResearchDossier:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("research dossier must contain a JSON object")
    return ResearchDossier.from_dict(data)


def _write_json(path: Path, payload: Any) -> Path:
    return _write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def _write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)
    return path
