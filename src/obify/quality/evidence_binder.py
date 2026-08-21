from __future__ import annotations

import re
from typing import Any, Literal

from obify.pipeline.contracts.state import PipelineState
from obify.quality.requirement_coverage import build_research_to_script_requirement_report
from obify.quality.source_grounding import build_source_grounding_report


EvidenceBinderStatus = Literal["ready", "advisory", "blocked"]


def build_evidence_binder_report(state: PipelineState) -> dict[str, Any]:
    """Build a creator-readable proof map between script narration and research evidence."""

    source_grounding = build_source_grounding_report(state)
    requirement_coverage = build_research_to_script_requirement_report(state)
    required = bool(source_grounding.get("required"))
    script_segments = tuple(state.script.segments) if state.script is not None else ()
    source_lookup = _source_lookup(state)
    claim_lookup = _claim_lookup(state)
    bindings = tuple(_binding_for_segment(segment, source_lookup=source_lookup, claim_lookup=claim_lookup) for segment in script_segments)
    unbound_factual = tuple(item for item in bindings if item["looks_factual"] and not item["bound"])
    unknown_references = tuple(item for item in bindings if item["unknown_source_ids"] or item["unknown_claim_ids"])
    issues: list[dict[str, Any]] = [
        dict(item)
        for item in requirement_coverage.get("issues", ())
        if isinstance(item, dict)
    ]

    for issue in source_grounding.get("issues") or ():
        if isinstance(issue, dict) and issue.get("stage") == "script":
            severity = str(issue.get("severity") or "").strip().lower()
            if severity not in {"error", "warning"}:
                severity = "error" if required else "warning"
            if severity != "error" and issue.get("creator_action_required") is False:
                continue
            issues.append(
                {
                    "severity": severity,
                    "code": str(issue.get("code") or "source_grounding"),
                    "segment_id": issue.get("artifact_id"),
                    "message": str(issue.get("message") or "Script evidence issue."),
                    "fix_hint": str(issue.get("fix_hint") or "Attach valid evidence metadata to the script segment."),
                }
            )

    if required and script_segments and not any(item["bound"] for item in bindings):
        issues.append(
            {
                "severity": "error",
                "code": "no_script_evidence_bindings",
                "message": "Research is required, but no script segment is bound to a source or claim.",
                "fix_hint": "Rerun planning with normalized research so Scene Writer can attach claim_ids/source_ids.",
            }
        )
    if not required and unbound_factual:
        issues.append(
            {
                "severity": "warning",
                "code": "source_free_factual_language",
                "message": (
                    f"{len(unbound_factual)} source-free script segment(s) look factual. "
                    "This is advisory because research is not required."
                ),
                "fix_hint": "Keep as-is for opinion/fiction, or set research_need to quick/standard/deep for factual production.",
            }
        )
    if unknown_references:
        issues.append(
            {
                "severity": "error" if required else "warning",
                "code": "unknown_evidence_reference",
                "message": f"{len(unknown_references)} script segment(s) reference unknown source or claim IDs.",
                "fix_hint": "Use IDs from the normalized ResearchDossier or remove stale evidence metadata.",
            }
        )

    status: EvidenceBinderStatus = "ready"
    if any(item["severity"] == "error" for item in issues):
        status = "blocked"
    elif requirement_coverage.get("status") == "advisory":
        status = "advisory"
    elif issues or not required:
        status = "advisory" if not required else "ready"

    bound_count = sum(1 for item in bindings if item["bound"])
    factual_count = sum(1 for item in bindings if item["looks_factual"])
    return {
        "kind": "obify.v2.evidence_binder",
        "status": status,
        "ready": status != "blocked",
        "required": required,
        "research_need": source_grounding.get("research_need"),
        "source_count": source_grounding.get("source_count"),
        "claim_count": source_grounding.get("claim_count"),
        "segment_count": len(bindings),
        "bound_segment_count": bound_count,
        "factual_segment_count": factual_count,
        "unbound_factual_count": len(unbound_factual),
        "issue_count": len(issues),
        "bindings": bindings,
        "issues": tuple(issues),
        "source_grounding_status": source_grounding.get("status"),
        "source_grounding_ready": source_grounding.get("ready"),
        "selected_requirement_coverage_status": requirement_coverage.get("status"),
        "selected_requirement_coverage_ready": requirement_coverage.get("ready"),
        "selected_requirement_coverage": requirement_coverage,
    }


def _binding_for_segment(segment, *, source_lookup: dict[str, Any], claim_lookup: dict[str, Any]) -> dict[str, Any]:
    metadata = segment.metadata if isinstance(segment.metadata, dict) else {}
    source_ids = _string_tuple(metadata.get("source_ids"))
    claim_ids = _string_tuple(metadata.get("claim_ids"))
    known_source_ids = tuple(source_id for source_id in source_ids if source_id in source_lookup)
    known_claim_ids = tuple(claim_id for claim_id in claim_ids if claim_id in claim_lookup)
    claim_source_ids = tuple(
        source_id
        for claim_id in known_claim_ids
        for source_id in getattr(claim_lookup[claim_id], "source_ids", ())
        if source_id in source_lookup
    )
    resolved_source_ids = tuple(dict.fromkeys((*known_source_ids, *claim_source_ids)))
    return {
        "segment_id": segment.segment_id,
        "scene_id": segment.scene_id,
        "bound": bool(resolved_source_ids or known_claim_ids),
        "looks_factual": _looks_factual(segment.text),
        "source_ids": resolved_source_ids,
        "claim_ids": known_claim_ids,
        "unknown_source_ids": tuple(source_id for source_id in source_ids if source_id not in source_lookup),
        "unknown_claim_ids": tuple(claim_id for claim_id in claim_ids if claim_id not in claim_lookup),
        "source_titles": tuple(_title(source_lookup[source_id]) for source_id in resolved_source_ids),
        "claim_texts": tuple(str(getattr(claim_lookup[claim_id], "text", "") or "") for claim_id in known_claim_ids),
        "narration_preview": _preview(segment.text),
    }


def _source_lookup(state: PipelineState) -> dict[str, Any]:
    if state.research is None:
        return {}
    return {source.source_id: source for source in state.research.sources}


def _claim_lookup(state: PipelineState) -> dict[str, Any]:
    if state.research is None:
        return {}
    return {claim.claim_id: claim for claim in state.research.claims}


def _looks_factual(text: str) -> bool:
    lowered = str(text or "").lower()
    if re.search(r"\b\d+(?:\.\d+)?%?\b", lowered):
        return True
    terms = (
        "according",
        "analysis",
        "data",
        "documented",
        "estimate",
        "found",
        "law",
        "legal",
        "report",
        "research",
        "study",
        "survey",
        "trial",
    )
    return any(term in lowered for term in terms)


def _title(source: Any) -> str:
    return str(getattr(source, "title", None) or getattr(source, "url", None) or getattr(source, "source_id", "") or "")


def _preview(text: str) -> str:
    cleaned = " ".join(str(text or "").split()).strip()
    return cleaned[:157] + "..." if len(cleaned) > 160 else cleaned


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
