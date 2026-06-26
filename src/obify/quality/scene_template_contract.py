from __future__ import annotations

from typing import Any

from obify.pipeline.state import PipelineState


def build_scene_template_contract_report(state: PipelineState) -> dict[str, Any]:
    """Summarize whether scenes stay aligned through template, asset, render, and assembly."""

    rows = [_scene_contract_row(state, scene.scene_id) for scene in state.scenes]
    issue_count = sum(len(row["issues"]) for row in rows)
    return {
        "kind": "obify.v2.scene_template_contract",
        "version": 1,
        "scene_count": len(rows),
        "issue_count": issue_count,
        "ready": issue_count == 0,
        "scenes": rows,
    }


def scene_template_contract_findings(report: dict[str, Any]) -> tuple[dict[str, str | None], ...]:
    findings: list[dict[str, str | None]] = []
    for row in report.get("scenes", []):
        if not isinstance(row, dict):
            continue
        scene_id = str(row.get("scene_id") or "")
        for issue in row.get("issues", []) or []:
            if not isinstance(issue, dict):
                continue
            severity = "error" if issue.get("severity") == "error" else "warning"
            findings.append(
                {
                    "severity": severity,
                    "scene_id": scene_id or None,
                    "code": str(issue.get("code") or "scene_template_contract_issue"),
                    "message": str(issue.get("message") or "Scene/template/render contract issue."),
                    "fix_hint": str(issue.get("fix_hint") or ""),
                }
            )
    return tuple(findings)


def _scene_contract_row(state: PipelineState, scene_id: str) -> dict[str, Any]:
    scene = next(scene for scene in state.scenes if scene.scene_id == scene_id)
    assignment = _assignment_for_scene(state, scene_id)
    visual_assets = _visual_assets_for_scene(state, scene_id)
    render_job = _render_job_for_scene(state, scene_id)
    assembly_included = _assembly_includes_job(state, render_job.output_path if render_job else None)
    issues = _scene_contract_issues(
        state=state,
        scene_id=scene_id,
        assignment=assignment,
        visual_asset_ids=tuple(asset.asset_id for asset in visual_assets),
        render_job=render_job,
        assembly_included=assembly_included,
    )
    return {
        "scene_id": scene_id,
        "title": scene.title,
        "role": scene.role,
        "template_assignment_id": assignment.assignment_id if assignment else None,
        "template_id": assignment.template_id if assignment else None,
        "template_renderer": assignment.renderer if assignment else None,
        "slot_count": len(assignment.slot_fills) if assignment else 0,
        "required_slot_ids": _metadata_tuple(assignment, "required_slot_ids"),
        "optional_slot_ids": _metadata_tuple(assignment, "optional_slot_ids"),
        "filled_slot_ids": _metadata_tuple(assignment, "filled_slot_ids"),
        "missing_required_slot_ids": _metadata_tuple(assignment, "missing_required_slot_ids"),
        "missing_optional_slot_ids": _metadata_tuple(assignment, "missing_optional_slot_ids"),
        "slot_asset_ids": tuple(
            fill.asset_id for fill in assignment.slot_fills if fill.asset_id
        )
        if assignment
        else (),
        "visual_asset_ids": tuple(asset.asset_id for asset in visual_assets),
        "render_job_id": render_job.job_id if render_job else None,
        "render_renderer": render_job.renderer if render_job else None,
        "render_status": render_job.status if render_job else None,
        "render_input_asset_ids": render_job.input_asset_ids if render_job else (),
        "assembly_included": assembly_included,
        "issues": issues,
    }


def _scene_contract_issues(
    *,
    state: PipelineState,
    scene_id: str,
    assignment,
    visual_asset_ids: tuple[str, ...],
    render_job,
    assembly_included: bool,
) -> tuple[dict[str, str], ...]:
    issues: list[dict[str, str]] = []
    if assignment is None:
        issues.append(
            _issue(
                "error",
                "missing_template_assignment",
                "Scene has no template assignment.",
                "Run the template stage after scene planning.",
            )
        )
    elif not assignment.slot_fills:
        issues.append(
            _issue(
                "warning",
                "template_has_no_slot_fills",
                "Template assignment has no filled slots.",
                "Check template slots and asset generation before rendering.",
            )
        )
    if assignment is not None:
        missing_required = _metadata_tuple(assignment, "missing_required_slot_ids")
        if missing_required:
            issues.append(
                _issue(
                    "error",
                    "template_missing_required_slots",
                    f"Template is missing required slot fill(s): {', '.join(missing_required)}.",
                    "Generate the required assets/text or choose a template that fits the scene.",
                )
            )
        missing_optional = _metadata_tuple(assignment, "missing_optional_slot_ids")
        if missing_optional:
            issues.append(
                _issue(
                    "warning",
                    "template_missing_optional_slots",
                    f"Template is missing optional slot fill(s): {', '.join(missing_optional)}.",
                    "Fill optional slots for polish, or leave them intentionally empty.",
                )
            )
    if not visual_asset_ids:
        issues.append(
            _issue(
                "warning",
                "missing_visual_asset",
                "Scene has no resolved image or video asset.",
                "Run the visual and asset stages, or provide creator media.",
            )
        )
    if assignment is not None:
        known_asset_ids = _known_asset_ids(state)
        for asset_id in (fill.asset_id for fill in assignment.slot_fills if fill.asset_id):
            if asset_id not in known_asset_ids:
                issues.append(
                    _issue(
                        "error",
                        "template_slot_asset_missing",
                        f"Template slot references missing asset {asset_id}.",
                        "Regenerate assets or rebuild the template assignment.",
                    )
                )
    if render_job is None:
        issues.append(
            _issue(
                "error",
                "missing_render_job",
                "Scene has no render job.",
                "Run render planning after template assignment.",
            )
        )
    else:
        if assignment is not None and render_job.template_assignment_id != assignment.assignment_id:
            issues.append(
                _issue(
                    "error",
                    "render_template_assignment_mismatch",
                    "Render job is linked to a different template assignment.",
                    "Rebuild the render plan from the current template plan.",
                )
            )
        if render_job.status in {"blocked", "failed"}:
            issues.append(
                _issue(
                    "error",
                    f"render_job_{render_job.status}",
                    f"Render job is {render_job.status}.",
                    "Inspect renderer configuration and rerun render.",
                )
            )
        elif render_job.status != "rendered":
            issues.append(
                _issue(
                    "warning",
                    "render_job_not_rendered",
                    f"Render job status is {render_job.status}.",
                    "Execute render jobs before final publish.",
                )
            )
        if state.assembly is not None and render_job.status in {"ready", "rendered"} and not assembly_included:
            issues.append(
                _issue(
                    "error",
                    "assembly_missing_scene_segment",
                    "Assembly plan does not include this scene render output.",
                    "Rerun assembly from the current render plan.",
                )
            )
    return tuple(issues)


def _issue(severity: str, code: str, message: str, fix_hint: str) -> dict[str, str]:
    return {"severity": severity, "code": code, "message": message, "fix_hint": fix_hint}


def _assignment_for_scene(state: PipelineState, scene_id: str):
    if state.templates is None:
        return None
    for assignment in state.templates.assignments:
        if assignment.scene_id == scene_id:
            return assignment
    return None


def _visual_assets_for_scene(state: PipelineState, scene_id: str):
    if state.assets is None:
        return ()
    return tuple(
        asset
        for asset in state.assets.assets
        if asset.scene_id == scene_id and asset.kind in {"image", "video"}
    )


def _render_job_for_scene(state: PipelineState, scene_id: str):
    if state.render is None:
        return None
    for job in state.render.jobs:
        if job.scene_id == scene_id:
            return job
    return None


def _assembly_includes_job(state: PipelineState, output_path: str | None) -> bool:
    if state.assembly is None or output_path is None:
        return False
    return output_path in state.assembly.segment_paths


def _known_asset_ids(state: PipelineState) -> set[str]:
    ids: set[str] = set()
    if state.assets is not None:
        ids.update(asset.asset_id for asset in state.assets.assets)
    if state.timing is not None and state.timing.voiceover is not None:
        ids.add(state.timing.voiceover.asset_id)
    return ids


def _metadata_tuple(assignment, key: str) -> tuple[str, ...]:
    if assignment is None:
        return ()
    value = assignment.metadata.get(key)
    if isinstance(value, tuple):
        return tuple(str(item) for item in value)
    if isinstance(value, list):
        return tuple(str(item) for item in value)
    return ()
