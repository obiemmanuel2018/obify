from __future__ import annotations

from typing import Any

from obify.pipeline.state import PipelineState


def build_template_readiness_report(state: PipelineState) -> dict[str, Any]:
    """Build the reusable v2 template readiness contract."""

    assignments = state.templates.assignments if state.templates is not None else ()
    warnings = tuple(
        warning
        for assignment in assignments
        for warning in _recommendation_warnings(assignment)
    )
    return {
        "kind": "obify.v2.template_readiness",
        "version": 1,
        "scene_count": len(state.scenes),
        "assignment_count": len(assignments),
        "warning_count": len(warnings),
        "warnings": list(warnings),
        "scene_coverage": scene_coverage(state),
        "slot_coverage": slot_coverage(assignments),
        "asset_source_coverage": asset_source_coverage(assignments, state),
        "readiness": readiness(state),
    }


def template_readiness_findings(report: dict[str, Any]) -> tuple[dict[str, str | None], ...]:
    readiness_report = report.get("readiness") if isinstance(report.get("readiness"), dict) else {}
    status = str(readiness_report.get("status") or "unknown")
    if status == "ready":
        return ()
    findings: list[dict[str, str | None]] = [
        {
            "severity": "error",
            "scene_id": None,
            "code": f"template_readiness_{status}",
            "message": str(readiness_report.get("summary") or "Template readiness is not ready."),
            "fix_hint": "; ".join(str(action) for action in readiness_report.get("actions") or ()),
        }
    ]
    for fix in readiness_report.get("fixes") or ():
        if not isinstance(fix, dict):
            continue
        findings.append(
            {
                "severity": "error" if status == "blocked" else "warning",
                "scene_id": str(fix.get("scene_id") or "") or None,
                "code": str(fix.get("kind") or "template_readiness_fix"),
                "message": str(fix.get("message") or "Template readiness fix is required."),
                "fix_hint": str(fix.get("fix_hint") or ""),
            }
        )
    return tuple(findings)


def scene_coverage(state: PipelineState) -> dict[str, Any]:
    scene_ids = tuple(scene.scene_id for scene in state.scenes)
    assignments = state.templates.assignments if state.templates is not None else ()
    assigned_scene_ids = tuple(assignment.scene_id for assignment in assignments)
    scene_id_set = set(scene_ids)
    assigned_id_set = set(assigned_scene_ids)
    missing_scene_ids = tuple(scene_id for scene_id in scene_ids if scene_id not in assigned_id_set)
    duplicate_scene_ids = tuple(scene_id for scene_id in scene_ids if assigned_scene_ids.count(scene_id) > 1)
    orphaned_scene_ids = tuple(scene_id for scene_id in assigned_scene_ids if scene_id not in scene_id_set)
    return {
        "status": "incomplete" if missing_scene_ids or duplicate_scene_ids or orphaned_scene_ids else "complete",
        "scene_count": len(scene_ids),
        "assignment_count": len(assignments),
        "assigned_scene_count": len(assigned_id_set.intersection(scene_id_set)),
        "missing_count": len(missing_scene_ids),
        "duplicate_count": len(duplicate_scene_ids),
        "orphaned_count": len(orphaned_scene_ids),
        "scene_ids": list(scene_ids),
        "assigned_scene_ids": list(assigned_scene_ids),
        "missing_scene_ids": list(missing_scene_ids),
        "duplicate_scene_ids": list(duplicate_scene_ids),
        "orphaned_scene_ids": list(orphaned_scene_ids),
    }


def slot_coverage(assignments: tuple) -> dict[str, Any]:
    by_kind = {
        kind: {
            "required": 0,
            "filled_required": 0,
            "missing_required": 0,
            "optional": 0,
            "filled_optional": 0,
            "missing_optional": 0,
            "missing_required_slots": [],
            "missing_optional_slots": [],
        }
        for kind in slot_coverage_kind_order()
    }
    for assignment in assignments:
        metadata = assignment.metadata
        slot_kinds = _metadata_mapping(metadata, "slot_kinds")
        filled_slot_ids = set(_metadata_items(metadata, "filled_slot_ids"))
        required_slot_ids = _metadata_items(metadata, "required_slot_ids")
        optional_slot_ids = _metadata_items(metadata, "optional_slot_ids")
        missing_required_slot_ids = set(_metadata_items(metadata, "missing_required_slot_ids"))
        missing_optional_slot_ids = set(_metadata_items(metadata, "missing_optional_slot_ids"))

        for slot_id in required_slot_ids:
            kind = _slot_kind_for_id(slot_id, slot_kinds=slot_kinds, assignment=assignment)
            item = by_kind.setdefault(kind, _empty_slot_coverage_kind())
            item["required"] += 1
            if slot_id in missing_required_slot_ids:
                item["missing_required"] += 1
                item["missing_required_slots"].append(_slot_ref(assignment, slot_id, kind))
            elif slot_id in filled_slot_ids:
                item["filled_required"] += 1
        for slot_id in optional_slot_ids:
            kind = _slot_kind_for_id(slot_id, slot_kinds=slot_kinds, assignment=assignment)
            item = by_kind.setdefault(kind, _empty_slot_coverage_kind())
            item["optional"] += 1
            if slot_id in missing_optional_slot_ids:
                item["missing_optional"] += 1
                item["missing_optional_slots"].append(_slot_ref(assignment, slot_id, kind))
            elif slot_id in filled_slot_ids:
                item["filled_optional"] += 1

    used_by_kind = {kind: item for kind, item in by_kind.items() if _slot_coverage_kind_used(item)}
    required_count = sum(int(item["required"]) for item in used_by_kind.values())
    filled_required_count = sum(int(item["filled_required"]) for item in used_by_kind.values())
    missing_required_count = sum(int(item["missing_required"]) for item in used_by_kind.values())
    optional_count = sum(int(item["optional"]) for item in used_by_kind.values())
    filled_optional_count = sum(int(item["filled_optional"]) for item in used_by_kind.values())
    missing_optional_count = sum(int(item["missing_optional"]) for item in used_by_kind.values())
    return {
        "status": "complete" if missing_required_count == 0 else "missing_required",
        "required_count": required_count,
        "filled_required_count": filled_required_count,
        "missing_required_count": missing_required_count,
        "optional_count": optional_count,
        "filled_optional_count": filled_optional_count,
        "missing_optional_count": missing_optional_count,
        "by_kind": used_by_kind,
    }


def asset_source_coverage(assignments: tuple, state: PipelineState) -> dict[str, Any]:
    asset_by_id = {asset.asset_id: asset for asset in (state.assets.assets if state.assets is not None else ())}
    by_source: dict[str, dict] = {}
    by_kind: dict[str, dict] = {}
    refs: list[dict] = []
    for assignment in assignments:
        for fill in assignment.slot_fills:
            source = slot_fill_source(fill, asset_by_id)
            source_item = by_source.setdefault(source, {"count": 0, "kinds": {}, "slots": []})
            source_item["count"] += 1
            source_item["kinds"][fill.kind] = int(source_item["kinds"].get(fill.kind, 0)) + 1
            ref = {
                "source": source,
                "kind": fill.kind,
                "scene_id": assignment.scene_id,
                "assignment_id": assignment.assignment_id,
                "template_id": assignment.template_id,
                "slot_id": fill.slot_id,
                "asset_id": fill.asset_id,
            }
            source_item["slots"].append(ref)
            kind_item = by_kind.setdefault(fill.kind, {"count": 0, "sources": {}})
            kind_item["count"] += 1
            kind_item["sources"][source] = int(kind_item["sources"].get(source, 0)) + 1
            refs.append(ref)
    return {
        "filled_slot_count": len(refs),
        "by_source": by_source,
        "by_kind": by_kind,
        "slots": refs,
    }


def readiness(state: PipelineState) -> dict[str, Any]:
    assignments = state.templates.assignments if state.templates is not None else ()
    coverage = scene_coverage(state)
    assignment_readiness = tuple(_assignment_readiness(assignment) for assignment in assignments)
    statuses = {item["status"] for item in assignment_readiness}
    warning_count = sum(int(item["warning_count"]) for item in assignment_readiness)
    blocker_count = sum(int(item["blocker_count"]) for item in assignment_readiness)
    action_count = sum(int(item["action_count"]) for item in assignment_readiness)
    fixes = tuple(fix for item in assignment_readiness for fix in item.get("fixes", ()))

    if coverage["status"] != "complete":
        status = "blocked"
        summary = "Template preview scene coverage is incomplete."
        actions = ("Fix missing, duplicated, or orphaned scene-template assignments.",)
        coverage_fixes = _coverage_fixes(coverage)
        final_fixes = (*coverage_fixes, *fixes)
        blocker_count = max(len(coverage_fixes), 1, blocker_count)
        action_count = max(1, action_count)
    elif "blocked" in statuses or ({"needs_media", "needs_template_config"} <= statuses):
        status = "blocked"
        summary = "Template preview needs both media/content and template configuration fixes before production."
        actions = ("Fill missing required template slots.", "Fix Creative Director template recommendations.")
        final_fixes = fixes
    elif "needs_template_config" in statuses:
        status = "needs_template_config"
        summary = "Template preview has Creative Director recommendations that cannot be honored."
        actions = ("Fix missing, filtered, or avoided template recommendations.",)
        final_fixes = fixes
    elif "needs_media" in statuses:
        status = "needs_media"
        summary = "Template preview is missing required slot content."
        actions = ("Add creator media or enable placeholder asset preview/generation for required slots.",)
        final_fixes = fixes
    else:
        status = "ready"
        summary = "Template preview is ready to continue."
        actions = ()
        final_fixes = ()

    return {
        "status": status,
        "summary": summary,
        "blocker_count": blocker_count,
        "warning_count": warning_count,
        "action_count": action_count,
        "actions": list(actions),
        "fixes": list(final_fixes),
    }


def slot_fill_source(fill, asset_by_id: dict) -> str:
    if fill.asset_id:
        asset = asset_by_id.get(fill.asset_id)
        if asset is not None:
            if asset.metadata.get("creator_media") is True:
                return "creator_media"
            if asset.metadata.get("synthetic_placeholder") is True:
                return "synthetic_preview"
        if fill.asset_id == "voiceover-main":
            return "voiceover"
        return "asset"
    if fill.kind == "text":
        return "text"
    if fill.kind == "audio":
        return "voiceover"
    return "literal"


def slot_coverage_kind_order() -> tuple[str, ...]:
    return ("text", "image", "video", "audio", "color", "data", "unknown")


def assignment_readiness(assignment) -> dict[str, Any]:
    return _assignment_readiness(assignment)


def recommendation_warnings(assignment) -> tuple[dict, ...]:
    return _recommendation_warnings(assignment)


def _assignment_readiness(assignment) -> dict[str, Any]:
    missing_required = _metadata_items(assignment.metadata, "missing_required_slot_ids")
    recommendation_warnings = _recommendation_warnings(assignment)
    fixes = _assignment_fixes(
        assignment,
        missing_required=missing_required,
        recommendation_warnings=recommendation_warnings,
    )
    actions: list[str] = []
    if missing_required:
        actions.append(f"Fill required slot(s): {', '.join(missing_required)}.")
    if recommendation_warnings:
        actions.append("Fix Creative Director recommendation warnings for this scene.")

    if missing_required and recommendation_warnings:
        status = "blocked"
        summary = "Scene has missing required content and template recommendation issues."
    elif missing_required:
        status = "needs_media"
        summary = "Scene is missing required template slot content."
    elif recommendation_warnings:
        status = "needs_template_config"
        summary = "Scene has template recommendation issues."
    else:
        status = "ready"
        summary = "Scene template assignment is ready."

    return {
        "status": status,
        "summary": summary,
        "blocker_count": 1 if status == "blocked" else 0,
        "warning_count": len(recommendation_warnings),
        "action_count": len(actions),
        "actions": actions,
        "fixes": list(fixes),
    }


def _recommendation_warnings(assignment) -> tuple[dict, ...]:
    metadata = assignment.metadata
    creative = metadata.get("creative_director") if isinstance(metadata.get("creative_director"), dict) else {}
    if creative.get("used") is not True:
        return ()
    warnings: list[dict] = []
    preferred_template_id = _string_or_none(creative.get("preferred_template_id"))
    candidate_template_ids = _metadata_items(metadata, "candidate_template_ids")
    avoid_template_ids = _string_tuple(creative.get("avoid_template_ids"))
    if not candidate_template_ids:
        warnings.append(
            _recommendation_warning(
                assignment=assignment,
                code="empty_candidate_set",
                message="No registered scene template remained after recommendation filters, so Obify used fallback routing.",
                fix_hint="Relax avoid_template_ids or install a scene-capable template that matches this scene.",
            )
        )
    if preferred_template_id and preferred_template_id not in candidate_template_ids:
        warnings.append(
            _recommendation_warning(
                assignment=assignment,
                code="preferred_template_unavailable_or_filtered",
                message=f"Creative Director requested {preferred_template_id}, but it was not an available scene candidate.",
                fix_hint="Install that template, enable scene support, or remove filters that exclude it.",
            )
        )
    if preferred_template_id and assignment.template_id != preferred_template_id:
        warnings.append(
            _recommendation_warning(
                assignment=assignment,
                code="preferred_template_not_selected",
                message=f"Creative Director requested {preferred_template_id}, but Obify selected {assignment.template_id}.",
                fix_hint="Check the template id, renderer mode, scene support, and avoid list.",
            )
        )
    if assignment.template_id in avoid_template_ids:
        warnings.append(
            _recommendation_warning(
                assignment=assignment,
                code="avoided_template_selected",
                message=f"Creative Director avoid list includes the selected template {assignment.template_id}.",
                fix_hint="Remove this template from avoid_template_ids or choose another available template.",
            )
        )
    return tuple(warnings)


def _recommendation_warning(*, assignment, code: str, message: str, fix_hint: str) -> dict:
    return {
        "level": "warning",
        "code": code,
        "scene_id": assignment.scene_id,
        "assignment_id": assignment.assignment_id,
        "template_id": assignment.template_id,
        "message": message,
        "fix_hint": fix_hint,
    }


def _assignment_fixes(
    assignment,
    *,
    missing_required: tuple[str, ...],
    recommendation_warnings: tuple[dict, ...],
) -> tuple[dict, ...]:
    fixes: list[dict] = []
    for slot_id in missing_required:
        fixes.append(
            {
                "kind": "missing_required_slot",
                "scene_id": assignment.scene_id,
                "assignment_id": assignment.assignment_id,
                "template_id": assignment.template_id,
                "slot_id": slot_id,
                "message": f"Scene {assignment.scene_id} needs required slot {slot_id} for template {assignment.template_id}.",
                "fix_hint": "Add creator media for this scene or run preview/production with generated placeholder assets.",
            }
        )
    for warning in recommendation_warnings:
        fixes.append(
            {
                "kind": "template_recommendation",
                "scene_id": assignment.scene_id,
                "assignment_id": assignment.assignment_id,
                "template_id": assignment.template_id,
                "slot_id": None,
                "warning_code": warning["code"],
                "message": warning["message"],
                "fix_hint": warning["fix_hint"],
            }
        )
    return tuple(fixes)


def _coverage_fixes(coverage: dict) -> tuple[dict, ...]:
    fixes: list[dict] = []
    for scene_id in coverage["missing_scene_ids"]:
        fixes.append(
            {
                "kind": "missing_scene_assignment",
                "scene_id": scene_id,
                "assignment_id": None,
                "template_id": None,
                "slot_id": None,
                "message": f"Scene {scene_id} has no template assignment.",
                "fix_hint": "Install or enable a scene-capable template and rerun preview.",
            }
        )
    for scene_id in coverage["duplicate_scene_ids"]:
        fixes.append(
            {
                "kind": "duplicate_scene_assignment",
                "scene_id": scene_id,
                "assignment_id": None,
                "template_id": None,
                "slot_id": None,
                "message": f"Scene {scene_id} has more than one template assignment.",
                "fix_hint": "Keep one template assignment per scene before render planning.",
            }
        )
    for scene_id in coverage["orphaned_scene_ids"]:
        fixes.append(
            {
                "kind": "orphaned_scene_assignment",
                "scene_id": scene_id,
                "assignment_id": None,
                "template_id": None,
                "slot_id": None,
                "message": f"Template assignment points at unknown scene {scene_id}.",
                "fix_hint": "Remove the orphaned assignment or restore the missing scene.",
            }
        )
    return tuple(fixes)


def _slot_kind_for_id(slot_id: str, *, slot_kinds: dict, assignment) -> str:
    value = slot_kinds.get(slot_id)
    if isinstance(value, str) and value:
        return value
    for fill in assignment.slot_fills:
        if fill.slot_id == slot_id:
            return fill.kind
    return "unknown"


def _slot_ref(assignment, slot_id: str, kind: str) -> dict:
    return {
        "scene_id": assignment.scene_id,
        "assignment_id": assignment.assignment_id,
        "template_id": assignment.template_id,
        "slot_id": slot_id,
        "kind": kind,
    }


def _empty_slot_coverage_kind() -> dict:
    return {
        "required": 0,
        "filled_required": 0,
        "missing_required": 0,
        "optional": 0,
        "filled_optional": 0,
        "missing_optional": 0,
        "missing_required_slots": [],
        "missing_optional_slots": [],
    }


def _slot_coverage_kind_used(item: dict) -> bool:
    return any(
        int(item[key]) > 0
        for key in ("required", "filled_required", "missing_required", "optional", "filled_optional", "missing_optional")
    )


def _metadata_items(metadata: dict, key: str) -> tuple[str, ...]:
    value = metadata.get(key)
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value)
    return ()


def _metadata_mapping(metadata: dict, key: str) -> dict:
    value = metadata.get(key)
    if not isinstance(value, dict):
        return {}
    return {str(item_key): item_value for item_key, item_value in value.items()}


def _string_or_none(value) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _string_tuple(value) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
