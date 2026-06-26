from __future__ import annotations

from typing import Any

from obify.domain import ReviewFinding
from obify.pipeline.state import PipelineState
from obify.research import research_validation_issues


def build_source_grounding_report(state: PipelineState) -> dict[str, Any]:
    """Audit how source-grounded research is carried through creative handoffs."""

    research_need = _research_need(state)
    required = _source_grounding_required(state, research_need)
    source_ids = _known_source_ids(state)
    claim_ids = _known_claim_ids(state)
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

    checks.extend(_editorial_checks(state, required, source_ids, claim_ids, issues))
    checks.extend(_script_checks(state, required, source_ids, claim_ids, issues))
    checks.extend(_scene_checks(state, required, source_ids, claim_ids, issues))
    checks.extend(_visual_checks(state, required, source_ids, claim_ids, issues))
    checks.append(
        _check(
            "review",
            "source_grounding_audit",
            not issues,
            detail=f"{len(issues)} issue(s)",
            required=required,
        )
    )
    status = "ready" if not issues else "blocked" if required else "advisory"
    return {
        "kind": "obify.v2.source_grounding_report",
        "status": status,
        "ready": not issues,
        "required": required,
        "research_need": research_need,
        "source_count": len(source_ids),
        "claim_count": len(claim_ids),
        "check_count": len(checks),
        "issue_count": len(issues),
        "checks": tuple(checks),
        "issues": tuple(issues),
    }


def source_grounding_findings(report: dict[str, Any]) -> tuple[ReviewFinding, ...]:
    """Convert source-grounding proof issues into review findings."""

    findings: list[ReviewFinding] = []
    for issue in report.get("issues", ()) or ():
        if not isinstance(issue, dict):
            continue
        findings.append(
            ReviewFinding(
                severity="error" if report.get("required") else "warning",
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
            source_ids,
            claim_ids,
            issues,
            stage="editorial",
            artifact_id=beat.beat_id,
            text=beat.summary,
            required=required,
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
            source_ids,
            claim_ids,
            issues,
            stage="script",
            artifact_id=segment.segment_id,
            scene_id=segment.scene_id,
            text=segment.text,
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
    for scene in state.scenes:
        evidence = _evidence(scene.metadata)
        has_evidence = _evidence_has_known_reference(evidence, source_ids, claim_ids)
        if has_evidence:
            grounded_count += 1
        _validate_evidence(
            evidence,
            source_ids,
            claim_ids,
            issues,
            stage="scene",
            artifact_id=scene.scene_id,
            scene_id=scene.scene_id,
            text=scene.narration,
            required=required and _looks_factual(scene.narration),
        )
        for beat in scene.beats:
            _validate_evidence(
                _evidence(beat.metadata),
                source_ids,
                claim_ids,
                issues,
                stage="scene_beat",
                artifact_id=beat.beat_id,
                scene_id=scene.scene_id,
                text=beat.description,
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
            source_ids,
            claim_ids,
            issues,
            stage="visual",
            artifact_id=request.request_id,
            scene_id=request.scene_id,
            text=request.prompt or "",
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
    source_ids: set[str],
    claim_ids: set[str],
    issues: list[dict[str, Any]],
    *,
    stage: str,
    artifact_id: str,
    text: str,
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
            )
        )


def _source_grounding_required(state: PipelineState, research_need: str) -> bool:
    if research_need not in {"none", "optional"}:
        return True
    if state.research is None:
        return False
    status = str(state.research.metadata.get("status") or "")
    return status in {"ready", "source_grounded"} or bool(state.research.claims)


def _producer_ok(state: PipelineState, research_need: str, required: bool) -> bool:
    if state.production_brief is None:
        return not required
    if required:
        return research_need != "none"
    return True


def _research_need(state: PipelineState) -> str:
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


def _evidence_has_known_reference(
    evidence: dict[str, tuple[str, ...]],
    source_ids: set[str],
    claim_ids: set[str],
) -> bool:
    return any(source_id in source_ids for source_id in evidence["source_ids"]) or any(
        claim_id in claim_ids for claim_id in evidence["claim_ids"]
    )


def _looks_factual(text: str) -> bool:
    words = [word for word in text.split() if word.strip()]
    return len(words) >= 4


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
) -> dict[str, Any]:
    return {
        "stage": stage,
        "code": code,
        "message": message,
        **({"artifact_id": artifact_id} if artifact_id else {}),
        **({"scene_id": scene_id} if scene_id else {}),
        **({"fix_hint": fix_hint} if fix_hint else {}),
        **({"text": text} if text else {}),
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
