from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from obify.domain import ReviewFinding
from obify.research.briefing import research_validation_issues
from obify.quality.requirement_coverage import build_research_to_script_requirement_report
from obify.research.source_alignment import claim_alignment_issues

if TYPE_CHECKING:
    from obify.pipeline.contracts.state import PipelineState


def build_source_grounding_report(state: PipelineState) -> dict[str, Any]:
    """Audit how source-grounded research is carried through creative handoffs."""

    research_need = _research_need(state)
    required = _source_grounding_required(state, research_need)
    source_ids = _known_source_ids(state)
    claim_ids = _known_claim_ids(state)
    requirement_coverage = build_research_to_script_requirement_report(state)
    issues: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []

    checks.append(
        _check(
            "producer",
            "research_requirement",
            _producer_ok(state, research_need, required),
            detail=f"research_need={research_need}",
            required=required,
        )
    )

    if required:
        if state.research is None:
            issues.append(_issue("research", "missing_dossier", "Research dossier is missing."))
        else:
            for issue in research_validation_issues(state.research, required=True):
                issues.append(_issue("research", "invalid_dossier", issue))
            status = str(state.research.metadata.get("status") or "")
            if status in {"needs_synthesis", "needs_normalization", "required_not_collected"}:
                issues.append(
                    _issue(
                        "research",
                        "intermediate_dossier",
                        f"Research dossier status is {status}; run research normalize before production.",
                    )
                )

    for item in requirement_coverage.get("issues", ()):
        if not isinstance(item, dict):
            continue
        segment_ids = _string_tuple(item.get("segment_ids"))
        issues.append(
            _issue(
                "script_requirement",
                str(item.get("code") or "selected_requirement_coverage"),
                str(item.get("message") or "Selected evidence requirement issue."),
                artifact_id=segment_ids[0] if segment_ids else None,
                fix_hint=str(
                    item.get("fix_hint")
                    or "Inspect the research-to-script requirement coverage report."
                ),
                severity=str(item.get("severity") or "warning"),
                metadata={
                    "requirement_id": item.get("requirement_id"),
                    "segment_ids": segment_ids,
                },
            )
        )
    checks.append(
        _check(
            "script",
            "selected_requirement_coverage",
            bool(requirement_coverage.get("ready")),
            detail=(
                f"status={requirement_coverage.get('status')} "
                f"covered={requirement_coverage.get('covered_supported_count', 0)}/"
                f"{requirement_coverage.get('supported_requirement_count', 0)}"
            ),
            required=bool(requirement_coverage.get("required")),
        )
    )

    checks.extend(_editorial_checks(state, required, source_ids, claim_ids, issues))
    checks.extend(_script_checks(state, required, source_ids, claim_ids, issues))
    checks.extend(_scene_checks(state, required, source_ids, claim_ids, issues))
    checks.extend(_visual_checks(state, required, source_ids, claim_ids, issues))
    checks.append(
        _check(
            "review",
            "source_grounding_audit",
            not _blocking_issues(issues),
            detail=f"{len(_blocking_issues(issues))} blocking issue(s), {len(_advisory_issues(issues))} advisory issue(s)",
            required=required,
        )
    )
    blocking_issues = _blocking_issues(issues)
    advisory_issues = _advisory_issues(issues)
    creator_action_issues = tuple(
        issue for issue in issues if issue.get("creator_action_required") is not False
    )
    internal_advisory_issues = tuple(
        issue for issue in advisory_issues if issue.get("creator_action_required") is False
    )
    status = "ready" if not blocking_issues else "blocked" if required else "advisory"
    return {
        "kind": "obify.v2.source_grounding_report",
        "status": status,
        "ready": not blocking_issues,
        "required": required,
        "research_need": research_need,
        "source_count": len(source_ids),
        "claim_count": len(claim_ids),
        "check_count": len(checks),
        "issue_count": len(issues),
        "blocking_issue_count": len(blocking_issues),
        "advisory_issue_count": len(advisory_issues),
        "creator_action_issue_count": len(creator_action_issues),
        "internal_advisory_issue_count": len(internal_advisory_issues),
        "checks": tuple(checks),
        "issues": tuple(issues),
        "selected_requirement_coverage": requirement_coverage,
    }


def source_grounding_findings(report: dict[str, Any]) -> tuple[ReviewFinding, ...]:
    """Convert source-grounding proof issues into review findings."""

    findings: list[ReviewFinding] = []
    for issue in report.get("issues", ()) or ():
        if not isinstance(issue, dict):
            continue
        severity = _issue_severity(issue, required=bool(report.get("required")))
        if severity != "error" and issue.get("creator_action_required") is False:
            continue
        findings.append(
            ReviewFinding(
                severity="error" if severity == "error" else "warning",
                category="editorial",
                scene_id=_string_or_none(issue.get("scene_id")),
                artifact_id=_string_or_none(issue.get("artifact_id") or issue.get("code")),
                message=_string_or_none(issue.get("message")) or "Source-grounding handoff issue.",
                fix_hint=_string_or_none(issue.get("fix_hint")) or "Attach valid source_ids or claim_ids before review.",
            )
        )
    return tuple(findings)


def _editorial_checks(
    state: PipelineState,
    required: bool,
    source_ids: set[str],
    claim_ids: set[str],
    issues: list[dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    if state.editorial is None:
        return (_check("editorial", "plan_present", not required, detail="missing", required=required),)
    checks: list[dict[str, Any]] = []
    evidence_count = 0
    for beat in state.editorial.beats:
        evidence = _evidence(beat.metadata)
        if _evidence_has_known_reference(evidence, source_ids, claim_ids):
            evidence_count += 1
        _validate_evidence(
            evidence,
            state,
            source_ids,
            claim_ids,
            issues,
            stage="editorial",
            artifact_id=beat.beat_id,
            text=beat.summary,
            focus_text=_focus_text(beat.summary, beat.metadata),
            required=False,
        )
    if required and state.editorial.beats and evidence_count == 0:
        issues.append(
            _issue(
                "editorial",
                "missing_editorial_evidence",
                "Editorial plan has no beats linked to source_ids or claim_ids.",
                fix_hint="Rerun story editor with the normalized ResearchDossier.",
            )
        )
    checks.append(_check("editorial", "evidence_handoff", evidence_count > 0 or not required, detail=f"{evidence_count} beat(s)"))
    return tuple(checks)


def _script_checks(
    state: PipelineState,
    required: bool,
    source_ids: set[str],
    claim_ids: set[str],
    issues: list[dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    if state.script is None:
        return (_check("script", "plan_present", not required, detail="missing", required=required),)
    checks: list[dict[str, Any]] = []
    grounded_count = 0
    for segment in state.script.segments:
        evidence = _evidence(segment.metadata)
        has_evidence = _evidence_has_known_reference(evidence, source_ids, claim_ids)
        if has_evidence:
            grounded_count += 1
        _validate_evidence(
            evidence,
            state,
            source_ids,
            claim_ids,
            issues,
            stage="script",
            artifact_id=segment.segment_id,
            scene_id=segment.scene_id,
            text=segment.text,
            focus_text=_focus_text(segment.text, segment.metadata),
            required=required and _looks_factual(segment.text),
        )
    if required and state.script.segments and grounded_count == 0:
        issues.append(
            _issue(
                "script",
                "missing_script_evidence",
                "Script has no segments linked to source_ids or claim_ids.",
                fix_hint="Rerun scene writer with normalized research evidence.",
            )
        )
    checks.append(_check("script", "evidence_handoff", grounded_count > 0 or not required, detail=f"{grounded_count} segment(s)"))
    return tuple(checks)


def _scene_checks(
    state: PipelineState,
    required: bool,
    source_ids: set[str],
    claim_ids: set[str],
    issues: list[dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    checks: list[dict[str, Any]] = []
    grounded_count = 0
    script_evidence_by_scene = _script_evidence_by_scene(state, source_ids, claim_ids)
    for scene in state.scenes:
        evidence = _evidence(scene.metadata)
        has_evidence = _evidence_has_known_reference(evidence, source_ids, claim_ids)
        if has_evidence:
            grounded_count += 1
        _validate_evidence(
            evidence,
            state,
            source_ids,
            claim_ids,
            issues,
            stage="scene",
            artifact_id=scene.scene_id,
            scene_id=scene.scene_id,
            text=scene.narration,
            focus_text=_focus_text(scene.narration, scene.metadata),
            required=required and _looks_factual(scene.narration) and scene.scene_id not in script_evidence_by_scene,
        )
        for beat in scene.beats:
            _validate_evidence(
                _evidence(beat.metadata),
                state,
                source_ids,
                claim_ids,
                issues,
                stage="scene_beat",
                artifact_id=beat.beat_id,
                scene_id=scene.scene_id,
                text=beat.description,
                focus_text=_focus_text(beat.description, beat.metadata),
                required=False,
            )
    if required and state.scenes and grounded_count == 0:
        issues.append(
            _issue(
                "scene",
                "missing_scene_evidence",
                "Scene plans have no source_ids or claim_ids.",
                fix_hint="Rerun scene planning after script evidence is present.",
            )
        )
    checks.append(_check("scene", "evidence_handoff", grounded_count > 0 or not required, detail=f"{grounded_count} scene(s)"))
    return tuple(checks)


def _visual_checks(
    state: PipelineState,
    required: bool,
    source_ids: set[str],
    claim_ids: set[str],
    issues: list[dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    if state.assets is None:
        return (_check("visual", "asset_request_handoff", not required, detail="missing assets", required=required),)
    grounded_count = 0
    for request in state.assets.requests:
        if request.kind not in {"image", "video"}:
            continue
        evidence = _evidence(request.metadata)
        if _evidence_has_known_reference(evidence, source_ids, claim_ids):
            grounded_count += 1
        _validate_evidence(
            evidence,
            state,
            source_ids,
            claim_ids,
            issues,
            stage="visual",
            artifact_id=request.request_id,
            scene_id=request.scene_id,
            text=request.prompt or "",
            focus_text=_focus_text(request.prompt or "", request.metadata),
            required=False,
        )
    if required and state.assets.requests and grounded_count == 0:
        issues.append(
            _issue(
                "visual",
                "missing_visual_evidence",
                "Visual asset requests have no source_ids or claim_ids.",
                fix_hint="Rerun visual planning after scene evidence is present.",
            )
            )
    return (
        _check(
            "visual",
            "asset_request_handoff",
            grounded_count > 0 or not required,
            detail=f"{grounded_count} request(s)",
        ),
    )


def _validate_evidence(
    evidence: dict[str, tuple[str, ...]],
    state: PipelineState,
    source_ids: set[str],
    claim_ids: set[str],
    issues: list[dict[str, Any]],
    *,
    stage: str,
    artifact_id: str,
    text: str,
    focus_text: str,
    required: bool,
    scene_id: str | None = None,
) -> None:
    unknown_sources = tuple(source_id for source_id in evidence["source_ids"] if source_id not in source_ids)
    unknown_claims = tuple(claim_id for claim_id in evidence["claim_ids"] if claim_id not in claim_ids)
    if unknown_sources:
        issues.append(
            _issue(
                stage,
                "unknown_source_ids",
                f"{stage} item references unknown source_id(s): {', '.join(unknown_sources)}.",
                artifact_id=artifact_id,
                scene_id=scene_id,
                fix_hint="Use source_ids from the normalized ResearchDossier.",
            )
        )
    if unknown_claims:
        issues.append(
            _issue(
                stage,
                "unknown_claim_ids",
                f"{stage} item references unknown claim_id(s): {', '.join(unknown_claims)}.",
                artifact_id=artifact_id,
                scene_id=scene_id,
                fix_hint="Use claim_ids from the normalized ResearchDossier.",
            )
        )
    if required and not _evidence_has_known_reference(evidence, source_ids, claim_ids):
        issues.append(
            _issue(
                stage,
                "missing_evidence",
                f"{stage} item has factual narration without valid source_ids or claim_ids.",
                artifact_id=artifact_id,
                scene_id=scene_id,
                fix_hint="Attach source_ids or claim_ids to this handoff before rendering.",
                text=text,
                severity="error",
            )
        )
    if stage in {"editorial", "script"} and evidence["claim_ids"] and state.research is not None:
        for issue in claim_alignment_issues(state.research, focus_text, claim_ids=evidence["claim_ids"]):
            severity = _weak_alignment_severity(evidence, state=state, stage=stage, artifact_id=artifact_id)
            issues.append(
                _issue(
                    stage,
                    "weak_claim_alignment",
                    (
                        f"{stage} item references {issue['claim_id']}, but the claim does not appear to support this text."
                        if severity == "error"
                        else f"{stage} item has a weak internal evidence alignment for {issue['claim_id']}."
                    ),
                    artifact_id=artifact_id,
                    scene_id=scene_id,
                    fix_hint=(
                        "Rerun source-grounding repair, or let Obify rewrite/remove the unsupported factual line."
                        if severity == "error"
                        else "No creator action required unless this becomes a publish-review blocker."
                    ),
                    text=text,
                    severity=severity,
                    creator_action_required=severity == "error",
                    metadata={
                        "claim_id": issue["claim_id"],
                        "alignment_score": issue["score"],
                        "candidate_claim_ids": issue["candidate_claim_ids"],
                        "claim_text": issue["claim_text"],
                    },
                )
            )


def _source_grounding_required(state: PipelineState, research_need: str) -> bool:
    return research_need not in {"none", "optional"}


def _producer_ok(state: PipelineState, research_need: str, required: bool) -> bool:
    if state.production_brief is None:
        return not required
    if required:
        return research_need != "none"
    return True


def _research_need(state: PipelineState) -> str:
    if (
        state.research is not None
        and isinstance(state.research.metadata, dict)
        and isinstance(
            state.research.metadata.get("selected_opportunity_research_contract"),
            dict,
        )
    ):
        return "standard"
    if state.production_brief is None:
        return "none"
    return str(state.production_brief.research_need or "none").strip().lower()


def _known_source_ids(state: PipelineState) -> set[str]:
    if state.research is None:
        return set()
    return {source.source_id for source in state.research.sources}


def _known_claim_ids(state: PipelineState) -> set[str]:
    if state.research is None:
        return set()
    return {claim.claim_id for claim in state.research.claims}


def _evidence(metadata: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    return {
        "source_ids": _string_tuple(metadata.get("source_ids")),
        "claim_ids": _string_tuple(metadata.get("claim_ids")),
    }


def _focus_text(text: str, metadata: dict[str, Any]) -> str:
    values = [
        text,
        metadata.get("visual_anchor"),
        metadata.get("lower_third"),
        metadata.get("title_card"),
        metadata.get("viewer_question"),
        metadata.get("tension"),
        metadata.get("transition_hook"),
    ]
    return " ".join(str(value or "") for value in values)


def _evidence_has_known_reference(
    evidence: dict[str, tuple[str, ...]],
    source_ids: set[str],
    claim_ids: set[str],
) -> bool:
    return any(source_id in source_ids for source_id in evidence["source_ids"]) or any(
        claim_id in claim_ids for claim_id in evidence["claim_ids"]
    )


def _script_evidence_by_scene(
    state: PipelineState,
    source_ids: set[str],
    claim_ids: set[str],
) -> set[str]:
    if state.script is None:
        return set()
    grounded: set[str] = set()
    for segment in state.script.segments:
        if segment.scene_id and _evidence_has_known_reference(_evidence(segment.metadata), source_ids, claim_ids):
            grounded.add(segment.scene_id)
    return grounded


def _weak_alignment_severity(
    evidence: dict[str, tuple[str, ...]],
    *,
    state: PipelineState,
    stage: str,
    artifact_id: str,
) -> str:
    alignment_status = _artifact_alignment_status(state, stage=stage, artifact_id=artifact_id)
    if alignment_status in {"aligned", "partially_aligned", "repaired", "inferred"}:
        return "warning"
    return "error"


def _artifact_alignment_status(state: PipelineState, *, stage: str, artifact_id: str) -> str:
    metadata: dict[str, Any] = {}
    if stage == "editorial" and state.editorial is not None:
        for beat in state.editorial.beats:
            if beat.beat_id == artifact_id:
                metadata = beat.metadata
                break
    elif stage == "script" and state.script is not None:
        for segment in state.script.segments:
            if segment.segment_id == artifact_id:
                metadata = segment.metadata
                break
    alignment = metadata.get("source_alignment") if isinstance(metadata.get("source_alignment"), dict) else {}
    return str(alignment.get("status") or "").strip().lower()


def _blocking_issues(issues: list[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    return tuple(issue for issue in issues if str(issue.get("severity") or "error").strip().lower() == "error")


def _advisory_issues(issues: list[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    return tuple(issue for issue in issues if str(issue.get("severity") or "error").strip().lower() != "error")


def _issue_severity(issue: dict[str, Any], *, required: bool) -> str:
    explicit = str(issue.get("severity") or "").strip().lower()
    if explicit in {"error", "warning"}:
        return explicit
    return "error" if required else "warning"


def _looks_factual(text: str) -> bool:
    lowered = str(text or "").lower()
    if re.search(r"\b\d+(?:\.\d+)?%?\b", lowered):
        return True
    factual_terms = (
        "according",
        "analysis",
        "classified",
        "contractor",
        "data",
        "documented",
        "elijah",
        "estimate",
        "found",
        "legal",
        "monthly fee",
        "pollution",
        "research",
        "researcher",
        "source",
        "study",
        "subscription",
        "survey",
        "traffic",
        "trial",
        "unemployment",
        "wage",
        "waste",
        "worker",
    )
    return any(term in lowered for term in factual_terms)


def _check(stage: str, check_id: str, passed: bool, *, detail: str, required: bool = False) -> dict[str, Any]:
    return {
        "stage": stage,
        "id": check_id,
        "status": "passed" if passed else "failed",
        "required": required,
        "detail": detail,
    }


def _issue(
    stage: str,
    code: str,
    message: str,
    *,
    artifact_id: str | None = None,
    scene_id: str | None = None,
    fix_hint: str | None = None,
    text: str | None = None,
    severity: str | None = None,
    creator_action_required: bool | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "stage": stage,
        "code": code,
        "message": message,
        **({"severity": severity} if severity else {}),
        **(
            {"creator_action_required": creator_action_required}
            if creator_action_required is not None
            else {}
        ),
        **({"artifact_id": artifact_id} if artifact_id else {}),
        **({"scene_id": scene_id} if scene_id else {}),
        **({"fix_hint": fix_hint} if fix_hint else {}),
        **({"text": text} if text else {}),
        **({"metadata": metadata} if metadata else {}),
    }


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
