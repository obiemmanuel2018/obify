from __future__ import annotations

import re
from dataclasses import asdict
from typing import Any

from obify.domain import ResearchClaim, ResearchDossier, ResearchEvidencePacket, ResearchSource
from obify.pipeline.context import PipelineContext


RoleName = str


def evidence_packet_for_role(
    dossier: ResearchDossier | None,
    role: RoleName,
    *,
    focus_text: str | None = None,
    source_ids: object = None,
    claim_ids: object = None,
    max_claims: int | None = None,
    max_sources: int | None = None,
) -> dict[str, Any] | None:
    """Build a compact, role-specific evidence packet for one agent call."""

    if dossier is None:
        return None
    role = str(role).strip() or "agent"
    selected_claims = _select_claims(
        dossier,
        focus_text=focus_text,
        claim_ids=_string_tuple(claim_ids),
        max_claims=max_claims or _default_claim_limit(role),
    )
    selected_sources = _select_sources(
        dossier,
        claims=selected_claims,
        focus_text=focus_text,
        source_ids=_string_tuple(source_ids),
        max_sources=max_sources or _default_source_limit(role),
    )
    packet = ResearchEvidencePacket(
        role=role,
        topic=dossier.topic,
        status=str(dossier.metadata.get("status") or dossier.metadata.get("source") or "supplied"),
        summary=_trim(dossier.summary, _summary_limit(role)),
        claims=tuple(_claim_payload(claim) for claim in selected_claims),
        sources=tuple(_source_payload(source, include_notes=_include_source_notes(role)) for source in selected_sources),
        uncertainties=tuple(_trim(item, 400) for item in dossier.uncertainties[: _uncertainty_limit(role)]),
        timeline=tuple(_timeline_payload(item) for item in dossier.timeline[: _timeline_limit(role)]),
        quotes=tuple(_quote_payload(item) for item in dossier.quotes[: _quote_limit(role)]),
        visual_opportunities=tuple(_trim(item, 280) for item in dossier.visual_opportunities[:6]),
        instructions=_instructions_for_role(role),
        metadata={
            "source": "research_evidence_packet",
            "claim_count": len(selected_claims),
            "source_count": len(selected_sources),
            "focus_terms": tuple(sorted(_tokens(focus_text)))[:16],
            "selected_claim_ids": tuple(claim.claim_id for claim in selected_claims),
            "selected_source_ids": tuple(source.source_id for source in selected_sources),
            "dossier_status": dossier.metadata.get("status") or dossier.metadata.get("source"),
            "selected_opportunity_research_contract": dossier.metadata.get(
                "selected_opportunity_research_contract"
            ),
        },
    )
    return asdict(packet)


def evidence_packet_handoff_metadata(packet: dict[str, Any] | None) -> dict[str, Any]:
    """Record the bounded evidence packet supplied to a creative role."""

    if not packet:
        return {}
    metadata = packet.get("metadata") if isinstance(packet.get("metadata"), dict) else {}
    return {
        "research_handoff": {
            "packet_role": packet.get("role"),
            "packet_status": packet.get("status"),
            "claim_count": metadata.get("claim_count"),
            "source_count": metadata.get("source_count"),
            "selected_claim_ids": tuple(metadata.get("selected_claim_ids") or ()),
            "selected_source_ids": tuple(metadata.get("selected_source_ids") or ()),
            "timeline_count": len(packet.get("timeline") or ()),
            "quote_count": len(packet.get("quotes") or ()),
        }
    }


def evidence_packets_for_agents(
    dossier: ResearchDossier | None,
    *,
    focus_text: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Build the default global evidence packets used by planning agents."""

    if dossier is None:
        return {}
    return {
        role: packet
        for role in (
            "producer",
            "retention_director",
            "story_editor",
            "scene_writer",
            "creative_director",
            "visual_director",
            "sound_director",
            "quality_reviewer",
        )
        if (packet := evidence_packet_for_role(dossier, role, focus_text=focus_text)) is not None
    }


def persist_evidence_packets(
    context: PipelineContext,
    dossier: ResearchDossier | None,
    *,
    focus_text: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Persist role packets so creators can inspect what agents received."""

    packets = evidence_packets_for_agents(dossier, focus_text=focus_text)
    if not packets:
        return packets
    context.ensure_structure()
    context.manifests.write_json(context.cache.plan_artifact("research-evidence-packets"), packets)
    return packets


def _select_claims(
    dossier: ResearchDossier,
    *,
    focus_text: str | None,
    claim_ids: tuple[str, ...],
    max_claims: int,
) -> tuple[ResearchClaim, ...]:
    claims = tuple(claim for claim in dossier.claims if claim.status != "unsupported")
    if not claims:
        return ()
    by_id = {claim.claim_id: claim for claim in claims}
    selected = [by_id[claim_id] for claim_id in claim_ids if claim_id in by_id]
    selected_ids = {claim.claim_id for claim in selected}
    scored = [
        (claim, _claim_score(claim, focus_text))
        for claim in claims
        if claim.claim_id not in selected_ids
    ]
    scored.sort(key=lambda item: (item[1], item[0].status == "verified", item[0].claim_id), reverse=True)
    selected.extend(claim for claim, _score in scored if len(selected) < max_claims)
    return tuple(selected[:max_claims])


def _select_sources(
    dossier: ResearchDossier,
    *,
    claims: tuple[ResearchClaim, ...],
    focus_text: str | None,
    source_ids: tuple[str, ...],
    max_sources: int,
) -> tuple[ResearchSource, ...]:
    sources = tuple(dossier.sources)
    if not sources:
        return ()
    by_id = {source.source_id: source for source in sources}
    selected: list[ResearchSource] = []
    for source_id in (*source_ids, *(source_id for claim in claims for source_id in claim.source_ids)):
        if source_id in by_id and by_id[source_id] not in selected:
            selected.append(by_id[source_id])
    selected_ids = {source.source_id for source in selected}
    scored = [
        (source, _source_score(source, focus_text))
        for source in sources
        if source.source_id not in selected_ids
    ]
    scored.sort(key=lambda item: (item[1], item[0].source_id), reverse=True)
    selected.extend(source for source, _score in scored if len(selected) < max_sources)
    return tuple(selected[:max_sources])


def _claim_score(claim: ResearchClaim, focus_text: str | None) -> int:
    score = 3 if claim.status == "verified" and claim.source_ids else 0
    score += len(_tokens(claim.text) & _tokens(focus_text)) * 4
    score += len(_tokens(claim.notes) & _tokens(focus_text))
    return score


def _source_score(source: ResearchSource, focus_text: str | None) -> int:
    score = 2 if source.url else 0
    score += len(_tokens(source.title) & _tokens(focus_text)) * 4
    score += len(_tokens(source.notes) & _tokens(focus_text))
    return score


def _claim_payload(claim: ResearchClaim) -> dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "text": _trim(claim.text, 520),
        "status": claim.status,
        "source_ids": claim.source_ids,
        **({"notes": _trim(claim.notes, 300)} if claim.notes else {}),
    }


def _source_payload(source: ResearchSource, *, include_notes: bool) -> dict[str, Any]:
    return {
        "source_id": source.source_id,
        "title": source.title,
        "url": source.url,
        "publisher": source.publisher,
        "published_at": source.published_at,
        "source_type": source.source_type,
        **({"notes": _trim(source.notes, 900)} if include_notes and source.notes else {}),
    }


def _timeline_payload(item: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in {
            "date": _trim(item.get("date") or item.get("year") or item.get("time"), 80),
            "event": _trim(item.get("event") or item.get("title") or item.get("description"), 320),
            "source_ids": _string_tuple(item.get("source_ids")),
            "claim_ids": _string_tuple(item.get("claim_ids")),
        }.items()
        if value not in (None, "", ())
    }


def _quote_payload(item: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in {
            "text": _trim(item.get("text") or item.get("quote"), 360),
            "speaker": _trim(item.get("speaker") or item.get("source"), 120),
            "source_ids": _string_tuple(item.get("source_ids")),
            "claim_ids": _string_tuple(item.get("claim_ids")),
        }.items()
        if value not in (None, "", ())
    }


def _instructions_for_role(role: str) -> tuple[str, ...]:
    common = (
        "Use only packet claim_ids/source_ids for factual claims.",
        "Do not invent facts, dates, numbers, locations, quotes, causes, or names not supported by this packet.",
        "If evidence is weak or missing, use uncertainty language and mark the gap.",
        "When a selected opportunity research contract is present, use only supported requirement claim_ids/source_ids and preserve conflicting or unresolved requirements as explicit gaps.",
    )
    role_specific = {
        "producer": (
            "Turn evidence into a production promise, audience hook, risks, and source constraints.",
            "Do not write the script.",
        ),
        "story_editor": (
            "Build the narrative structure from verified claims, timeline, tension, and uncertainties.",
            "Attach claim_ids/source_ids to factual beats.",
        ),
        "retention_director": (
            "Turn evidence, uncertainty, and consequence into honest viewer questions and reveal escalation.",
            "Do not create hooks that exaggerate or outrun the evidence packet.",
        ),
        "scene_writer": (
            "Write scene narration with claim_ids/source_ids on every factual segment.",
            "Separate sourced fact from speculation or atmosphere.",
        ),
        "visual_director": (
            "Use evidence to guide period, location, objects, maps, archival motifs, and visual avoidances.",
            "Do not put readable factual text inside generated images.",
        ),
        "quality_reviewer": (
            "Check whether script, visuals, and sound stayed inside the evidence packet.",
        ),
    }
    return (*common, *role_specific.get(role, ()))


def _default_claim_limit(role: str) -> int:
    if role in {"visual_director", "sound_director"}:
        return 5
    if role == "quality_reviewer":
        return 16
    return 10


def _default_source_limit(role: str) -> int:
    if role in {"visual_director", "sound_director"}:
        return 4
    if role == "quality_reviewer":
        return 10
    return 6


def _summary_limit(role: str) -> int:
    return 1400 if role in {"producer", "story_editor", "scene_writer", "quality_reviewer"} else 700


def _uncertainty_limit(role: str) -> int:
    return 8 if role in {"producer", "story_editor", "scene_writer", "quality_reviewer"} else 4


def _timeline_limit(role: str) -> int:
    return 8 if role in {"producer", "story_editor", "scene_writer", "visual_director", "quality_reviewer"} else 4


def _quote_limit(role: str) -> int:
    return 6 if role in {"story_editor", "scene_writer", "quality_reviewer"} else 3


def _include_source_notes(role: str) -> bool:
    return role in {"story_editor", "scene_writer", "visual_director", "quality_reviewer"}


def _tokens(value: object) -> set[str]:
    if not value:
        return set()
    stop_words = {
        "about",
        "after",
        "also",
        "and",
        "because",
        "before",
        "between",
        "from",
        "into",
        "that",
        "the",
        "their",
        "then",
        "there",
        "this",
        "with",
    }
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(value).lower())
        if len(token) > 2 and token not in stop_words
    }


def _string_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _trim(value: object, limit: int) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).replace("\ufeff", "").split())
    if not text:
        return None
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."
