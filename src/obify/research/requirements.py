from __future__ import annotations

import re
from dataclasses import asdict, replace
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

from obify.domain import ProductionBrief, ResearchClaim, ResearchDossier, ResearchSource
from obify.domain.research import (
    ResearchRequirementResolution,
    SelectedOpportunityResearchContract,
)


RESEARCH_CONTRACT_SCHEMA_VERSION = 2
_EXCLUDED_SOURCE_TYPES = {"forum", "social", "social_media", "video", "youtube"}
_CONFLICT_TERMS = {
    "conflict",
    "conflicting",
    "contradict",
    "contradiction",
    "dispute",
    "disputed",
}
_CONDITIONAL_EVIDENCE_PREFIXES = (
    "check ",
    "confirm ",
    "corroborate ",
    "verify ",
)
_EVIDENCE_DIRECTIVE_PHRASES = (
    "attributable source",
    "do not rely",
    "how specific systems operate",
    "how systems operate",
    "independent source",
    "not use youtube",
)
_OPERATIONAL_TERMS = {
    "contacts",
    "contributes",
    "counterpart",
    "distributed",
    "gives",
    "hawaladar",
    "paid",
    "passes",
    "pooled",
    "receives",
    "rotation",
    "sends",
    "settles",
    "transfers",
}
_POLICY_TERMS = {
    "attributable",
    "check",
    "claims",
    "confirm",
    "corroborate",
    "expert",
    "operate",
    "proof",
    "rely",
    "specific",
    "systems",
    "verify",
    "youtube",
}
_STOP_WORDS = {
    "about",
    "after",
    "against",
    "before",
    "between",
    "documentation",
    "evidence",
    "from",
    "into",
    "primary",
    "requirement",
    "source",
    "that",
    "their",
    "then",
    "there",
    "this",
    "through",
    "with",
}


def selected_opportunity_research_requirements(
    brief: ProductionBrief | None,
) -> tuple[str, ...]:
    preview = _preview_contract(brief)
    if not preview:
        return ()
    return _strings(preview.get("evidence_requirements"))


def build_selected_opportunity_research_contract(
    brief: ProductionBrief | None,
    dossier: ResearchDossier | None,
) -> SelectedOpportunityResearchContract | None:
    preview = _preview_contract(brief)
    requirements = selected_opportunity_research_requirements(brief)
    if not preview or not requirements:
        return None
    source_by_id = (
        {source.source_id: source for source in dossier.sources}
        if dossier is not None
        else {}
    )
    claims = dossier.claims if dossier is not None else ()
    bindings = _bindings(dossier.metadata.get("requirement_bindings")) if dossier else {}
    uncertainties = dossier.uncertainties if dossier is not None else ()
    resolutions = tuple(
        _resolve_requirement(
            requirement_id=f"req-{index:03d}",
            requirement=requirement,
            claims=claims,
            source_by_id=source_by_id,
            uncertainties=uncertainties,
            binding=bindings.get(f"req-{index:03d}") or bindings.get(requirement),
        )
        for index, requirement in enumerate(requirements, start=1)
    )
    status = (
        "ready"
        if all(item.status in {"supported", "not_applicable"} for item in resolutions)
        else "needs_resolution"
    )
    return SelectedOpportunityResearchContract(
        opportunity_id=str(
            preview.get("opportunity_id")
            or (brief.metadata.get("strategy_opportunity_id") if brief else "")
            or ""
        ),
        preview_id=str(preview.get("preview_id") or ""),
        evidence_map_id=str(preview.get("evidence_map_id") or ""),
        requirements=resolutions,
        status=status,
        schema_version=RESEARCH_CONTRACT_SCHEMA_VERSION,
        metadata={
            "source_policy": "independent_non_youtube_source_required",
            "creator_selected": True,
            "requirement_count": len(resolutions),
            "supported_count": sum(item.status == "supported" for item in resolutions),
            "not_applicable_count": sum(
                item.status == "not_applicable" for item in resolutions
            ),
            "conflicting_count": sum(item.status == "conflicting" for item in resolutions),
            "unresolved_count": sum(item.status == "unresolved" for item in resolutions),
        },
    )


def attach_selected_opportunity_research_contract(
    dossier: ResearchDossier,
    contract: SelectedOpportunityResearchContract | None,
) -> ResearchDossier:
    if contract is None:
        return dossier
    return replace(
        dossier,
        metadata={
            **dossier.metadata,
            "selected_opportunity_research_contract": asdict(contract),
            "selected_requirements_status": contract.status,
        },
    )


def selected_opportunity_research_issues(
    contract: SelectedOpportunityResearchContract | None,
) -> tuple[str, ...]:
    if contract is None:
        return ()
    return tuple(
        (
            f"selected evidence requirement {item.requirement_id} "
            f"is {item.status}: {item.requirement}"
        )
        for item in contract.requirements
        if item.status not in {"supported", "not_applicable"}
    )


def selected_opportunity_research_contract_payload(
    contract: SelectedOpportunityResearchContract | None,
) -> dict[str, Any] | None:
    return asdict(contract) if contract is not None else None


def _resolve_requirement(
    *,
    requirement_id: str,
    requirement: str,
    claims: tuple[ResearchClaim, ...],
    source_by_id: Mapping[str, ResearchSource],
    uncertainties: tuple[str, ...],
    binding: Mapping[str, Any] | None,
) -> ResearchRequirementResolution:
    requirement_type = _requirement_type(requirement)
    explicit_claim_ids = _strings(binding.get("claim_ids")) if binding else ()
    if explicit_claim_ids:
        matched = tuple(claim for claim in claims if claim.claim_id in explicit_claim_ids)
        match_method = "explicit_binding"
    elif requirement_type == "evidence_directive":
        matched = tuple(
            claim
            for claim in claims
            if _is_operational_claim(claim)
            and any(
                _is_independent_source(source_by_id.get(source_id))
                for source_id in claim.source_ids
            )
        )
        match_method = "evidence_directive"
    elif requirement_type == "conditional_evidence":
        matched = tuple(
            claim
            for claim in claims
            if _conditional_subject_overlap(requirement, claim.text, claim.notes)
        )
        match_method = "conditional_subject"
    else:
        matched = tuple(
            claim
            for claim in claims
            if _meaningful_overlap(requirement, claim.text, claim.notes)
        )
        match_method = "semantic"
    independent_source_ids = tuple(
        dict.fromkeys(
            source_id
            for claim in matched
            for source_id in claim.source_ids
            if _is_independent_source(source_by_id.get(source_id))
        )
    )
    verified_claim_ids = tuple(
        claim.claim_id
        for claim in matched
        if claim.status == "verified"
        and any(source_id in independent_source_ids for source_id in claim.source_ids)
    )
    conflicting_claim_ids = tuple(
        claim.claim_id
        for claim in matched
        if claim.status in {"uncertain", "unsupported"}
    )
    conflict_text = any(
        _meaningful_overlap(requirement, item)
        and bool(_tokens(item) & _CONFLICT_TERMS)
        for item in uncertainties
    )
    explicit_status = str(binding.get("status") or "").strip().lower() if binding else ""
    if explicit_status == "not_applicable":
        status = "not_applicable"
    elif requirement_type == "conditional_evidence" and not matched:
        status = "not_applicable"
    elif (
        explicit_status == "conflicting"
        or conflict_text
        or (verified_claim_ids and conflicting_claim_ids)
    ):
        status = "conflicting"
    elif verified_claim_ids:
        status = "supported"
    else:
        status = "unresolved"
    notes: list[str] = []
    if status == "not_applicable":
        notes.append(
            "No matching factual claim was made, so this conditional evidence policy was not triggered."
        )
    elif not matched:
        notes.append("No matching research claim was found.")
    elif not verified_claim_ids and status != "conflicting":
        notes.append(
            "No matching verified claim has an independent non-YouTube source."
        )
    if conflicting_claim_ids or conflict_text or explicit_status == "conflicting":
        notes.append(
            "The dossier contains uncertainty or conflicting evidence for this requirement."
        )
    return ResearchRequirementResolution(
        requirement_id=requirement_id,
        requirement=requirement,
        status=status,  # type: ignore[arg-type]
        claim_ids=tuple(dict.fromkeys(claim.claim_id for claim in matched)),
        source_ids=independent_source_ids,
        notes=tuple(notes),
        match_method=match_method,
        requirement_type=requirement_type,
    )


def _requirement_type(requirement: str) -> str:
    normalized = " ".join(str(requirement or "").lower().split())
    if any(phrase in normalized for phrase in _EVIDENCE_DIRECTIVE_PHRASES):
        return "evidence_directive"
    if "claims" in normalized and normalized.startswith(_CONDITIONAL_EVIDENCE_PREFIXES):
        return "conditional_evidence"
    return "factual"


def _is_operational_claim(claim: ResearchClaim) -> bool:
    return bool(_tokens(f"{claim.text} {claim.notes or ''}") & _OPERATIONAL_TERMS)


def _conditional_subject_overlap(
    requirement: str,
    *claim_text: str | None,
) -> bool:
    requirement_tokens = _tokens(requirement) - _POLICY_TERMS
    claim_tokens = _tokens(" ".join(item for item in claim_text if item))
    return bool(requirement_tokens & claim_tokens)


def _preview_contract(brief: ProductionBrief | None) -> Mapping[str, Any]:
    if brief is None or not isinstance(brief.metadata, dict):
        return {}
    value = brief.metadata.get("opportunity_preview_contract")
    if isinstance(value, Mapping):
        return value
    episode_strategy = brief.metadata.get("episode_strategy")
    if isinstance(episode_strategy, Mapping):
        nested = episode_strategy.get("opportunity_preview_contract")
        return nested if isinstance(nested, Mapping) else {}
    return {}


def _bindings(value: Any) -> dict[str, Mapping[str, Any]]:
    if isinstance(value, Mapping):
        return {
            str(key): item
            for key, item in value.items()
            if isinstance(item, Mapping)
        }
    return {}


def _is_independent_source(source: ResearchSource | None) -> bool:
    if source is None or not source.url:
        return False
    source_type = str(source.source_type or "").strip().lower()
    if source_type in _EXCLUDED_SOURCE_TYPES:
        return False
    host = urlparse(source.url).netloc.lower().removeprefix("www.")
    return bool(host and host not in {"youtube.com", "m.youtube.com", "youtu.be"})


def _meaningful_overlap(left: str, *right: str | None) -> bool:
    left_tokens = _tokens(left)
    right_tokens = _tokens(" ".join(item for item in right if item))
    overlap = left_tokens & right_tokens
    threshold = 1 if len(left_tokens) <= 3 else 2
    return len(overlap) >= threshold


def _tokens(value: object) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(value or "").lower())
        if len(token) > 3 and token not in _STOP_WORDS
    }


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, Iterable) and not isinstance(value, (bytes, Mapping)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
