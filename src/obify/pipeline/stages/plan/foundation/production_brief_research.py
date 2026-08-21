from __future__ import annotations

from typing import Any

from obify.domain import ProductionBrief, ResearchClaim, ResearchDossier, ResearchSource
from obify.pipeline.contracts.context import PipelineContext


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


def research_required_dossier(brief: ProductionBrief) -> ResearchDossier:
    return ResearchDossier(
        topic=brief.title,
        summary="Research required before final source-grounded script development.",
        uncertainties=(
            "Research has not been collected yet.",
            "Do not treat this dossier as evidence.",
        ),
        metadata={
            "stage": "production_brief",
            "status": "required_not_collected",
            "research_need": brief.research_need,
        },
    )


def research_dossier_from_settings(value: Any) -> ResearchDossier | None:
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
        metadata={**metadata, "source": metadata.get("source") or "settings"},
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


def research_need(context: PipelineContext, premise: str) -> str:
    explicit = context.settings.get("research_need")
    configured = _configured_research_need(explicit)
    if configured in {"none", "quick", "standard", "deep"}:
        return configured
    text = " ".join(
        str(value or "")
        for value in (
            premise,
            context.settings.get("title"),
            context.settings.get("content"),
            context.settings.get("mode"),
            context.settings.get("genre"),
            context.settings.get("category"),
            context.settings.get("topic_type"),
            context.settings.get("source_url"),
        )
    ).lower()
    if any(
        keyword in text
        for keyword in (
            "news", "breaking", "explainer", "history", "historical", "documentary",
            "research", "investigation", "case study", "war", "battle", "election",
            "biography", "true story", "fact", "claim",
        )
    ):
        return "standard"
    if any(
        keyword in text
        for keyword in ("bible", "biblical", "scripture", "source", "article", "report", "study")
    ):
        return "quick"
    return "none"


def apply_research_need_setting(context: PipelineContext, candidate: str, *, fallback: str) -> str:
    explicit = _configured_research_need(context.settings.get("research_need"))
    if explicit in {"none", "quick", "standard", "deep"}:
        return explicit
    if explicit == "always":
        return candidate if candidate in {"quick", "standard", "deep"} else "standard"
    if candidate in {"none", "quick", "standard", "deep"}:
        return candidate
    return fallback if fallback in {"none", "quick", "standard", "deep"} else "none"


def _configured_research_need(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    if normalized in {"never", "none", "off", "false", "no"}:
        return "none"
    if normalized in {"quick", "standard", "deep"}:
        return normalized
    if normalized in {"always", "required", "yes", "true"}:
        return "always"
    if normalized == "auto":
        return None
    return None
