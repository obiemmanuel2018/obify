from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from obify.presentation.catalog import PresentationCatalog
from obify.presentation.contract import PresentationOperatingContract
from obify.presentation.layout import LayoutZone, boxes_overlap
from obify.presentation.models import PresentationPlan, ResolvedScenePresentation
from obify.presentation.validation import validate_pattern_props


@dataclass(frozen=True)
class PresentationQAIssue:
    level: str
    check: str
    message: str
    scene_id: str | None = None
    pattern: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(frozen=True)
class PresentationQAReport:
    template_family: str
    style_pack: str
    issues: tuple[PresentationQAIssue, ...]

    @property
    def errors(self) -> list[PresentationQAIssue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self) -> list[PresentationQAIssue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        if self.ok and not self.warnings:
            return "OK: presentation plan is ready"
        if self.ok:
            return f"OK: presentation plan has {len(self.warnings)} warning(s)"
        return f"FAILED: presentation plan has {len(self.errors)} error(s)"

    def to_dict(self) -> dict[str, Any]:
        return {
            "template_family": self.template_family,
            "style_pack": self.style_pack,
            "ok": self.ok,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "summary": self.summary(),
            "issues": [issue.to_dict() for issue in self.issues],
        }


def check_presentation_quality(
    plan: PresentationPlan,
    catalog: PresentationCatalog,
    *,
    scene_ids: Iterable[str] | None = None,
    contract: PresentationOperatingContract | None = None,
) -> PresentationQAReport:
    """Check a compiled plan against registered design vocabulary and scenes."""

    issues: list[PresentationQAIssue] = []
    family = catalog.template_family(plan.template_family)
    style_pack = catalog.style_pack(plan.style_pack)

    if family is None:
        _issue(
            issues,
            "error",
            "template_family",
            f"unknown template family: {plan.template_family}",
        )
    if style_pack is None:
        _issue(
            issues,
            "error",
            "style_pack",
            f"unknown style pack: {plan.style_pack}",
        )
    elif (
        style_pack.template_families
        and plan.template_family not in style_pack.template_families
    ):
        _issue(
            issues,
            "error",
            "style_pack",
            (
                f"style pack {style_pack.id} does not support template family "
                f"{plan.template_family}"
            ),
        )

    known_scene_ids = set(scene_ids) if scene_ids is not None else None
    assigned_scene_ids = {scene.scene_id for scene in plan.scenes}
    if known_scene_ids is not None:
        for scene_id in sorted(assigned_scene_ids - known_scene_ids):
            _issue(
                issues,
                "error",
                "scene_reference",
                f"presentation plan references unknown scene: {scene_id}",
                scene_id=scene_id,
            )
        for scene_id in sorted(known_scene_ids - assigned_scene_ids):
            _issue(
                issues,
                "warning",
                "scene_assignment",
                f"production scene has no presentation assignment: {scene_id}",
                scene_id=scene_id,
            )

    for scene in plan.scenes:
        _check_scene(scene, catalog, family.patterns if family is not None else (), issues)
    _check_events(plan, catalog, family.patterns if family is not None else (), issues)
    _check_variation_policy(plan, catalog, issues)
    if contract is not None:
        _check_operating_contract(contract, assigned_scene_ids=assigned_scene_ids, issues=issues)

    return PresentationQAReport(
        template_family=plan.template_family,
        style_pack=plan.style_pack,
        issues=tuple(issues),
    )


def _check_scene(
    scene: ResolvedScenePresentation,
    catalog: PresentationCatalog,
    family_patterns: tuple[str, ...],
    issues: list[PresentationQAIssue],
) -> None:
    pattern = catalog.pattern(scene.pattern)
    if pattern is None:
        _issue(
            issues,
            "error",
            "pattern",
            f"scene references unknown pattern: {scene.pattern}",
            scene=scene,
        )
        return
    if family_patterns and scene.pattern not in family_patterns:
        _issue(
            issues,
            "error",
            "pattern",
            (
                f"pattern {scene.pattern} is not supported by the selected "
                "template family"
            ),
            scene=scene,
        )
    if scene.variant not in pattern.variants:
        _issue(
            issues,
            "error",
            "variant",
            f"pattern {scene.pattern} does not support variant {scene.variant}",
            scene=scene,
        )


def _check_variation_policy(
    plan: PresentationPlan,
    catalog: PresentationCatalog,
    issues: list[PresentationQAIssue],
) -> None:
    previous: ResolvedScenePresentation | None = None
    for scene in plan.scenes:
        if previous is not None and scene.pattern == previous.pattern:
            _issue(
                issues,
                "warning",
                "pattern_repeat",
                f"pattern repeats immediately after {previous.scene_id}: {scene.pattern}",
                scene=scene,
            )
        previous = scene

    usage = Counter(scene.pattern for scene in plan.scenes)
    for pattern_id, count in sorted(usage.items()):
        pattern = catalog.pattern(pattern_id)
        limit = pattern.metadata.get("max_uses_per_episode") if pattern is not None else None
        if isinstance(limit, int) and count > limit:
            _issue(
                issues,
                "warning",
                "pattern_limit",
                f"pattern {pattern_id} is used {count} times; configured limit is {limit}",
            )


def _check_events(
    plan: PresentationPlan,
    catalog: PresentationCatalog,
    family_patterns: tuple[str, ...],
    issues: list[PresentationQAIssue],
) -> None:
    scene_ids = {scene.scene_id for scene in plan.scenes}
    for event in plan.events:
        if event.scene_id not in scene_ids:
            _issue(
                issues,
                "error",
                "event_scene_reference",
                f"presentation event {event.id} references unknown scene: {event.scene_id}",
                scene_id=event.scene_id,
            )
        pattern = catalog.pattern(event.component)
        if pattern is None:
            _issue(
                issues,
                "error",
                "event_component",
                f"presentation event {event.id} references unknown component: {event.component}",
                scene_id=event.scene_id,
            )
            continue
        if family_patterns and event.component not in family_patterns:
            _issue(
                issues,
                "error",
                "event_component",
                (
                    f"presentation event {event.id} component {event.component} is not "
                    "supported by the selected template family"
                ),
                scene_id=event.scene_id,
            )
        try:
            validate_pattern_props(event.id, event.props, pattern)
        except ValueError as exc:
            _issue(
                issues,
                "error",
                "event_props",
                str(exc),
                scene_id=event.scene_id,
            )


def _issue(
    issues: list[PresentationQAIssue],
    level: str,
    check: str,
    message: str,
    *,
    scene: ResolvedScenePresentation | None = None,
    scene_id: str | None = None,
) -> None:
    issues.append(
        PresentationQAIssue(
            level=level,
            check=check,
            message=message,
            scene_id=scene.scene_id if scene is not None else scene_id,
            pattern=scene.pattern if scene is not None else None,
        )
    )


def _check_operating_contract(
    contract: PresentationOperatingContract,
    *,
    assigned_scene_ids: set[str],
    issues: list[PresentationQAIssue],
) -> None:
    layout = contract.layout
    if layout.width <= 0 or layout.height <= 0:
        _issue(
            issues,
            "error",
            "contract_layout_dimensions",
            "presentation operating contract layout dimensions must be positive",
        )

    layout_scene_ids = {scene.scene_id for scene in layout.scenes}
    for scene_id in sorted(layout_scene_ids - assigned_scene_ids):
        _issue(
            issues,
            "error",
            "contract_scene_reference",
            f"presentation operating contract references unknown scene: {scene_id}",
            scene_id=scene_id,
        )
    for scene_id in sorted(assigned_scene_ids - layout_scene_ids):
        _issue(
            issues,
            "error",
            "contract_scene_reference",
            f"presentation operating contract is missing scene layout: {scene_id}",
            scene_id=scene_id,
        )

    critical_deferred: list[tuple[str, str]] = []
    jobs_by_scene = {
        scene.scene_id: {job.id: job for job in scene.jobs}
        for scene in contract.communication.scenes
    }
    for scene in layout.scenes:
        _check_scene_layout(
            scene,
            issues,
            one_active_overlay=contract.profile.layout_rules.one_active_overlay,
        )
        scene_jobs = jobs_by_scene.get(scene.scene_id, {})
        for job_id in scene.deferred_job_ids:
            job = scene_jobs.get(job_id)
            if job is not None and job.priority == "primary":
                critical_deferred.append((scene.scene_id, job_id))
    if critical_deferred:
        scene_count = len({scene_id for scene_id, _ in critical_deferred})
        _issue(
            issues,
            "warning",
            "layout_deferred_critical_jobs",
            (
                "episode layout deferred "
                f"{len(critical_deferred)} primary communication job(s) "
                f"across {scene_count} scene(s)"
            ),
        )


def _check_scene_layout(
    scene,
    issues: list[PresentationQAIssue],
    *,
    one_active_overlay: bool,
) -> None:
    zones = {zone.id: zone for zone in scene.zones}
    if len(zones) != len(scene.zones):
        _issue(
            issues,
            "error",
            "layout_zone_duplicate",
            "scene layout contains duplicate zone ids",
            scene_id=scene.scene_id,
        )
    for zone in scene.zones:
        _check_zone_bounds(zone, scene_id=scene.scene_id, width=scene.width, height=scene.height, issues=issues)

    placed: list[tuple[str, LayoutZone, tuple[int, int] | None]] = []
    for element in scene.elements:
        zone = zones.get(element.zone_id)
        if zone is None:
            _issue(
                issues,
                "error",
                "layout_element_zone",
                f"layout element {element.id} references unknown zone: {element.zone_id}",
                scene_id=scene.scene_id,
            )
            continue
        active_window = _element_active_window(element)
        for other_id, other_zone, other_window in placed:
            if (
                boxes_overlap(zone.box, other_zone.box, padding=16)
                and _windows_overlap(active_window, other_window)
            ):
                _issue(
                    issues,
                    "error",
                    "layout_collision",
                    f"layout element {element.id} overlaps {other_id}",
                    scene_id=scene.scene_id,
                )
        placed.append((element.id, zone, active_window))
        if element.truncated:
            _issue(
                issues,
                "warning",
                "layout_text_truncated",
                f"layout element {element.id} text was truncated",
                scene_id=scene.scene_id,
            )

    if one_active_overlay:
        _check_active_overlay_timing(scene, issues)

    suppressed = scene.metadata.get("suppressed_job_ids")
    if isinstance(suppressed, list) and suppressed:
        _issue(
            issues,
            "warning",
            "layout_suppressed_jobs",
            f"scene layout suppressed {len(suppressed)} communication job(s)",
            scene_id=scene.scene_id,
        )


def _check_active_overlay_timing(scene, issues: list[PresentationQAIssue]) -> None:
    timed: list[tuple[str, tuple[int, int]]] = []
    for element in scene.elements:
        if element.metadata.get("timed_overlay") is not True:
            continue
        active_window = _element_active_window(element)
        if active_window is None:
            continue
        for other_id, other_window in timed:
            if _windows_overlap(active_window, other_window):
                _issue(
                    issues,
                    "error",
                    "layout_active_overlay_overlap",
                    f"timed overlay {element.id} is active while {other_id} is still visible",
                    scene_id=scene.scene_id,
                )
        timed.append((element.id, active_window))


def _check_zone_bounds(
    zone: LayoutZone,
    *,
    scene_id: str,
    width: int,
    height: int,
    issues: list[PresentationQAIssue],
) -> None:
    if zone.x < 0 or zone.y < 0 or zone.width <= 0 or zone.height <= 0:
        _issue(
            issues,
            "error",
            "layout_zone_bounds",
            f"layout zone {zone.id} has invalid dimensions",
            scene_id=scene_id,
        )
        return
    if zone.x + zone.width > width or zone.y + zone.height > height:
        _issue(
            issues,
            "error",
            "layout_zone_bounds",
            f"layout zone {zone.id} exceeds scene bounds",
            scene_id=scene_id,
        )


def _element_active_window(element) -> tuple[int, int] | None:
    from_frame = element.metadata.get("from_frame")
    duration = element.metadata.get("duration_in_frames")
    if not isinstance(from_frame, int) or isinstance(from_frame, bool):
        return None
    if not isinstance(duration, int) or isinstance(duration, bool) or duration <= 0:
        return None
    return (from_frame, from_frame + duration)


def _windows_overlap(
    first: tuple[int, int] | None,
    second: tuple[int, int] | None,
) -> bool:
    if first is None or second is None:
        return True
    return first[0] < second[1] and second[0] < first[1]
