from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.domain import ResearchClaim, ResearchDossier, ResearchSource
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState


@dataclass(frozen=True)
class ManualResearchProvider:
    """Load user-supplied research from V2 settings."""

    name: str = "manual_research"

    def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier | None:
        del state
        dossier = research_dossier_from_mapping(context.settings.get("research_dossier"))
        if dossier is not None:
            return dossier
        research = context.settings.get("research")
        if isinstance(research, dict):
            dossier = research_dossier_from_mapping(research.get("dossier") or research)
            if dossier is not None:
                return dossier
        cached = context.cache.plan_artifact("research-dossier")
        if cached.exists():
            try:
                loaded = context.manifests.read_json(cached)
            except (OSError, ValueError):
                return None
            return research_dossier_from_mapping(loaded)
        return None


def research_dossier_from_mapping(value: Any) -> ResearchDossier | None:
    if not isinstance(value, dict):
        return None
    topic = _string_or_none(value.get("topic") or value.get("title"))
    if topic is None:
        return None
    metadata = value.get("metadata") if isinstance(value.get("metadata"), dict) else {}
    return ResearchDossier(
        topic=topic,
        summary=_string_or_none(value.get("summary")),
        sources=tuple(_research_source_from_dict(item) for item in _dict_items(value.get("sources"))),
        claims=tuple(_research_claim_from_dict(item) for item in _dict_items(value.get("claims"))),
        timeline=tuple(_dict_items(value.get("timeline"))),
        quotes=tuple(_dict_items(value.get("quotes"))),
        uncertainties=_string_tuple(value.get("uncertainties")),
        visual_opportunities=_string_tuple(value.get("visual_opportunities")),
        metadata={**metadata, "source": metadata.get("source") or "manual"},
    )


def _research_source_from_dict(value: dict[str, Any]) -> ResearchSource:
    return ResearchSource(
        source_id=_string_or_none(value.get("source_id") or value.get("id")) or "source-001",
        title=_string_or_none(value.get("title")) or "Untitled source",
        url=_string_or_none(value.get("url")),
        publisher=_string_or_none(value.get("publisher")),
        published_at=_string_or_none(value.get("published_at")),
        source_type=_string_or_none(value.get("source_type") or value.get("type")),
        notes=_string_or_none(value.get("notes")),
    )


def _research_claim_from_dict(value: dict[str, Any]) -> ResearchClaim:
    status = str(value.get("status") or "verified").strip().lower()
    if status not in {"verified", "uncertain", "unsupported"}:
        status = "uncertain"
    return ResearchClaim(
        claim_id=_string_or_none(value.get("claim_id") or value.get("id")) or "claim-001",
        text=_string_or_none(value.get("text") or value.get("claim")) or "",
        status=status,  # type: ignore[arg-type]
        source_ids=_string_tuple(value.get("source_ids") or value.get("sources")),
        notes=_string_or_none(value.get("notes")),
    )


def _dict_items(value: Any) -> tuple[dict[str, Any], ...]:
    if isinstance(value, dict):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(item for item in value if isinstance(item, dict))
    return ()


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
