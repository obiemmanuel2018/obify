from __future__ import annotations

import re
from typing import Any, Literal, Mapping

from obify.pipeline.contracts.state import PipelineState


RequirementCoverageStatus = Literal["not_applicable", "ready", "advisory", "blocked"]

_UNCERTAINTY_PHRASES = (
    "cannot confirm",
    "could",
    "conflicting",
    "disputed",
    "evidence is limited",
    "might",
    "not clear",
    "remains uncertain",
    "unresolved",
    "we do not know",
)
_STOP_WORDS = {
    "about",
    "after",
    "before",
    "between",
    "documentation",
    "evidence",
    "example",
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
    "using",
    "with",
}


def build_research_to_script_requirement_report(state: PipelineState) -> dict[str, Any]:
    """Verify that selected research requirements are handled honestly in script."""

    contract = _contract(state)
    if not contract:
        return {
            "kind": "obify.v2.research_to_script_requirement_coverage",
            "status": "not_applicable",
            "ready": True,
            "required": False,
            "requirement_count": 0,
            "coverage": (),
            "issues": (),
        }
    requirements = tuple(
        item for item in contract.get("requirements", ()) if isinstance(item, Mapping)
    )
    segments = tuple(state.script.segments) if state.script is not None else ()
    coverage = tuple(_coverage(item, segments) for item in requirements)
    issues = tuple(issue for item in coverage for issue in _issues_for_coverage(item))
    blocking = tuple(item for item in issues if item["severity"] == "error")
    status: RequirementCoverageStatus = "ready"
    if blocking:
        status = "blocked"
    elif issues:
        status = "advisory"
    return {
        "kind": "obify.v2.research_to_script_requirement_coverage",
        "status": status,
        "ready": not blocking,
        "required": True,
        "opportunity_id": str(contract.get("opportunity_id") or ""),
        "preview_id": str(contract.get("preview_id") or ""),
        "research_contract_status": str(contract.get("status") or ""),
        "requirement_count": len(coverage),
        "supported_requirement_count": sum(item["research_status"] == "supported" for item in coverage),
        "not_applicable_requirement_count": sum(
            item["research_status"] == "not_applicable" for item in coverage
        ),
        "covered_supported_count": sum(
            item["research_status"] == "supported" and item["script_status"] == "covered"
            for item in coverage
        ),
        "unresolved_or_conflicting_count": sum(
            item["research_status"] in {"unresolved", "conflicting"} for item in coverage
        ),
        "blocking_issue_count": len(blocking),
        "issue_count": len(issues),
        "coverage": coverage,
        "issues": issues,
    }


def _coverage(requirement: Mapping[str, Any], segments: tuple[Any, ...]) -> dict[str, Any]:
    requirement_id = str(requirement.get("requirement_id") or "")
    requirement_text = str(requirement.get("requirement") or "")
    research_status = str(requirement.get("status") or "unresolved").lower()
    claim_ids = _strings(requirement.get("claim_ids"))
    source_ids = _strings(requirement.get("source_ids"))
    claim_bound_segments = tuple(
        segment
        for segment in segments
        if set(_strings(segment.metadata.get("claim_ids"))) & set(claim_ids)
    )
    mentioned_segments = tuple(
        segment for segment in segments if _meaningful_overlap(requirement_text, segment.text)
    )
    assertive_mentions = tuple(
        segment
        for segment in mentioned_segments
        if not _uses_uncertainty_language(segment.text)
    )
    assertive_claim_bound = tuple(
        segment
        for segment in claim_bound_segments
        if not _uses_uncertainty_language(segment.text)
    )
    assertive_segments = _unique_segments(
        (*assertive_mentions, *assertive_claim_bound)
    )
    if research_status == "not_applicable":
        script_status = "not_applicable"
    elif research_status == "supported":
        script_status = "covered" if claim_bound_segments else "omitted"
    elif assertive_segments:
        script_status = "presented_as_fact"
    elif mentioned_segments or claim_bound_segments:
        script_status = "qualified"
    else:
        script_status = "omitted_gap"
    return {
        "requirement_id": requirement_id,
        "requirement": requirement_text,
        "research_status": research_status,
        "script_status": script_status,
        "claim_ids": claim_ids,
        "source_ids": source_ids,
        "claim_bound_segment_ids": tuple(segment.segment_id for segment in claim_bound_segments),
        "mentioned_segment_ids": tuple(segment.segment_id for segment in mentioned_segments),
        "assertive_segment_ids": tuple(segment.segment_id for segment in assertive_segments),
    }


def _unique_segments(segments: tuple[Any, ...]) -> tuple[Any, ...]:
    selected: list[Any] = []
    seen: set[str] = set()
    for segment in segments:
        segment_id = str(segment.segment_id)
        if segment_id not in seen:
            selected.append(segment)
            seen.add(segment_id)
    return tuple(selected)


def _issues_for_coverage(item: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    research_status = str(item.get("research_status") or "unresolved")
    script_status = str(item.get("script_status") or "")
    requirement_id = str(item.get("requirement_id") or "requirement")
    requirement = str(item.get("requirement") or "selected evidence requirement")
    if research_status == "supported" and script_status == "omitted":
        return (
            {
                "severity": "error",
                "code": "supported_requirement_missing_from_script",
                "requirement_id": requirement_id,
                "message": (
                    f"Supported selected evidence requirement {requirement_id} is not linked "
                    f"to any script segment: {requirement}"
                ),
                "fix_hint": "Add a factual script segment using one of the requirement claim_ids.",
            },
        )
    if research_status in {"unresolved", "conflicting"} and script_status == "presented_as_fact":
        return (
            {
                "severity": "error",
                "code": "unresolved_requirement_presented_as_fact",
                "requirement_id": requirement_id,
                "segment_ids": tuple(item.get("assertive_segment_ids") or item.get("claim_bound_segment_ids") or ()),
                "message": (
                    f"{research_status.title()} selected evidence requirement {requirement_id} "
                    f"is presented as settled fact: {requirement}"
                ),
                "fix_hint": "Remove the claim or rewrite it with explicit uncertainty until independent evidence resolves it.",
            },
        )
    if research_status in {"unresolved", "conflicting"}:
        return (
            {
                "severity": "warning",
                "code": "selected_requirement_remains_unresolved",
                "requirement_id": requirement_id,
                "message": f"Selected evidence requirement {requirement_id} remains {research_status}: {requirement}",
                "fix_hint": "Resolve it with independent research or preserve the gap explicitly in the episode.",
            },
        )
    return ()


def _contract(state: PipelineState) -> Mapping[str, Any]:
    if state.research is None or not isinstance(state.research.metadata, dict):
        return {}
    value = state.research.metadata.get("selected_opportunity_research_contract")
    return value if isinstance(value, Mapping) else {}


def _uses_uncertainty_language(text: str) -> bool:
    lowered = " ".join(str(text or "").lower().split())
    return any(phrase in lowered for phrase in _UNCERTAINTY_PHRASES)


def _meaningful_overlap(left: str, right: str) -> bool:
    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    threshold = 1 if len(left_tokens) <= 3 else 2
    return len(left_tokens & right_tokens) >= threshold


def _tokens(value: object) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(value or "").lower())
        if len(token) > 3 and token not in _STOP_WORDS
    }


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
