from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from obify.research.models import RawResearchResult, ResearchClaim, ResearchDossier, ResearchRequest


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
    dossier = ResearchDossier.from_dict(data)
    if dossier.claims or not dossier.sources:
        return dossier
    return replace(
        dossier,
        claims=tuple(
            ResearchClaim(
                id=f"claim_{source.id}",
                text=f"The research report cites {source.title!r} as evidence for the reported update.",
                source_ids=(source.id,),
                status="supported",
                confidence="medium",
                requires_attribution=True,
                metadata={"derived_from": "report_source"},
            )
            for source in dossier.sources
        ),
        metadata={
            **dossier.metadata,
            "derived_claim_count": len(dossier.sources),
        },
    )


def _write_json(path: Path, payload: Any) -> Path:
    return _write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def _write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)
    return path
