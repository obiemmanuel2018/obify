from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from obify.presentation.communication import CommunicationIntentPlan, CommunicationJob
from obify.presentation.layout.collision import boxes_overlap
from obify.presentation.planner import PresentationPlanDraft
from obify.presentation.profiles import FormatProfile
from obify.presentation.tone import news_tone_metadata


class LayoutCompileError(ValueError):
    pass


@dataclass(frozen=True)
class LayoutZone:
    id: str
    x: int
    y: int
    width: int
    height: int
    role: str

    @property
    def box(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.width, self.height)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LayoutElement:
    id: str
    scene_id: str
    job_id: str
    component: str
    zone_id: str
    text: str | None = None
    props: dict[str, Any] = field(default_factory=dict)
    max_chars: int | None = None
    truncated: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.text is None:
            data.pop("text")
        if not self.props:
            data.pop("props")
        if self.max_chars is None:
            data.pop("max_chars")
        if not self.metadata:
            data.pop("metadata")
        return data


@dataclass(frozen=True)
class LayoutPlan:
    version: int
    width: int
    height: int
    scene_id: str
    zones: tuple[LayoutZone, ...]
    elements: tuple[LayoutElement, ...]
    deferred_job_ids: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def zone(self, zone_id: str) -> LayoutZone | None:
        return next((item for item in self.zones if item.id == zone_id), None)

    def to_dict(self) -> dict[str, Any]:
        data = {
            "version": self.version,
            "width": self.width,
            "height": self.height,
            "scene_id": self.scene_id,
            "zones": [zone.to_dict() for zone in self.zones],
            "elements": [element.to_dict() for element in self.elements],
            "deferred_job_ids": list(self.deferred_job_ids),
            "metadata": self.metadata,
        }
        if not self.deferred_job_ids:
            data.pop("deferred_job_ids")
        if not self.metadata:
            data.pop("metadata")
        return data


@dataclass(frozen=True)
class EpisodeLayoutPlan:
    version: int
    width: int
    height: int
    scenes: tuple[LayoutPlan, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    def scene(self, scene_id: str) -> LayoutPlan | None:
        return next((item for item in self.scenes if item.scene_id == scene_id), None)

    def to_dict(self) -> dict[str, Any]:
        data = {
            "version": self.version,
            "width": self.width,
            "height": self.height,
            "scenes": [scene.to_dict() for scene in self.scenes],
            "metadata": self.metadata,
        }
        if not self.metadata:
            data.pop("metadata")
        return data


def compile_episode_layout_plan(
    draft: PresentationPlanDraft,
    intent: CommunicationIntentPlan,
    profile: FormatProfile,
    *,
    width: int = 1920,
    height: int = 1080,
) -> EpisodeLayoutPlan:
    """Compile every scene draft into safe renderer zones."""

    scenes = tuple(
        compile_layout_plan(
            draft,
            intent,
            profile,
            width=width,
            height=height,
            scene_id=scene.scene_id,
        )
        for scene in draft.scenes
    )
    return EpisodeLayoutPlan(
        version=1,
        width=width,
        height=height,
        scenes=scenes,
        metadata={"compiler": "layout-v1", **news_tone_metadata(profile)},
    )


def compile_layout_plan(
    draft: PresentationPlanDraft,
    intent: CommunicationIntentPlan,
    profile: FormatProfile,
    *,
    width: int = 1920,
    height: int = 1080,
    scene_id: str,
) -> LayoutPlan:
    """Compile visible planner decisions into fixed safe zones for one scene."""

    _require_positive_int(width, "layout width")
    _require_positive_int(height, "layout height")
    scene_draft = next((scene for scene in draft.scenes if scene.scene_id == scene_id), None)
    if scene_draft is None:
        raise LayoutCompileError(f"presentation draft does not contain scene: {scene_id}")
    scene_intent = next((scene for scene in intent.scenes if scene.scene_id == scene_id), None)
    if scene_intent is None:
        raise LayoutCompileError(f"communication intent does not contain scene: {scene_id}")
    jobs = {job.id: job for job in scene_intent.jobs}
    tone_metadata = news_tone_metadata(profile)
    zones = _zones(width, height)
    zones_by_id = {zone.id: zone for zone in zones}
    used: list[tuple[LayoutZone, tuple[int, int] | None]] = []
    elements: list[LayoutElement] = []
    deferred: list[str] = []
    suppressed = list(item.job_id for item in scene_draft.suppressed)

    for decision in scene_draft.visible:
        if decision.component is None:
            deferred.append(decision.job_id)
            continue
        job = jobs.get(decision.job_id)
        if job is None:
            raise LayoutCompileError(f"planner decision references unknown job: {decision.job_id}")
        zone = _available_zone(
            decision.component,
            decision.job_type,
            zones_by_id=zones_by_id,
            used=used,
            is_base=decision.reason == "primary_base",
            active_window=None,
        )
        if zone is None:
            deferred.append(decision.job_id)
            continue
        used.append((zone, None))
        text, max_chars, truncated = _fit_text(job, profile, decision.component)
        metadata: dict[str, Any] = {
            "job_type": decision.job_type,
            "decision_reason": decision.reason,
        }
        if truncated and job.text is not None:
            metadata["original_text_length"] = len(job.text)
        props = _renderer_props(job, decision.component, text)
        if props:
            metadata["props_shaper"] = PROPS_SHAPER_VERSION
        elements.append(
            LayoutElement(
                id=f"{decision.scene_id}-{decision.job_id}",
                scene_id=decision.scene_id,
                job_id=decision.job_id,
                component=decision.component,
                zone_id=zone.id,
                text=text,
                props=props,
                max_chars=max_chars,
                truncated=truncated,
                metadata=metadata,
            )
        )

    for decision in scene_draft.deferred:
        if decision.component is None:
            deferred.append(decision.job_id)
            continue
        job = jobs.get(decision.job_id)
        if job is None:
            raise LayoutCompileError(f"planner decision references unknown job: {decision.job_id}")
        active_window = _active_window(job)
        if active_window is None:
            deferred.append(decision.job_id)
            continue
        if profile.layout_rules.one_active_overlay and _timed_window_is_active(
            active_window,
            used,
        ):
            deferred.append(decision.job_id)
            continue
        zone = _available_zone(
            decision.component,
            decision.job_type,
            zones_by_id=zones_by_id,
            used=used,
            is_base=False,
            active_window=active_window,
        )
        if zone is None:
            deferred.append(decision.job_id)
            continue
        used.append((zone, active_window))
        text, max_chars, truncated = _fit_text(job, profile, decision.component)
        metadata = {
            "job_type": decision.job_type,
            "decision_reason": decision.reason,
            "from_frame": active_window[0],
            "duration_in_frames": active_window[1] - active_window[0],
            "timed_overlay": True,
        }
        if truncated and job.text is not None:
            metadata["original_text_length"] = len(job.text)
        props = _renderer_props(job, decision.component, text)
        if props:
            metadata["props_shaper"] = PROPS_SHAPER_VERSION
        elements.append(
            LayoutElement(
                id=f"{decision.scene_id}-{decision.job_id}",
                scene_id=decision.scene_id,
                job_id=decision.job_id,
                component=decision.component,
                zone_id=zone.id,
                text=text,
                props=props,
                max_chars=max_chars,
                truncated=truncated,
                metadata=metadata,
            )
        )

    return LayoutPlan(
        version=1,
        width=width,
        height=height,
        scene_id=scene_id,
        zones=zones,
        elements=tuple(elements),
        deferred_job_ids=tuple(dict.fromkeys(deferred)),
        metadata={
            "compiler": "layout-v1",
            "suppressed_job_ids": list(dict.fromkeys(suppressed)),
            **tone_metadata,
        },
    )


PROPS_SHAPER_VERSION = "layout-props-v1"


def _zones(width: int, height: int) -> tuple[LayoutZone, ...]:
    sx = round(width * 0.05)
    top = round(height * 0.08)
    bottom = round(height * 0.86)
    return (
        LayoutZone("headline_main", sx, round(height * 0.58), round(width * 0.58), round(height * 0.24), "primary"),
        LayoutZone("source_tag", sx, bottom, round(width * 0.34), round(height * 0.07), "source"),
        LayoutZone("top_right", round(width * 0.68), top, round(width * 0.27), round(height * 0.20), "callout"),
        LayoutZone("right_rail", round(width * 0.62), round(height * 0.22), round(width * 0.33), round(height * 0.52), "rail"),
        LayoutZone("lower_right", round(width * 0.68), round(height * 0.68), round(width * 0.27), round(height * 0.20), "callout"),
        LayoutZone("bottom_strip", sx, round(height * 0.78), round(width * 0.90), round(height * 0.14), "strip"),
    )


def _zone_for(component: str, job_type: str, *, is_base: bool) -> str:
    return _candidate_zones(component, job_type, is_base=is_base)[0]


def _candidate_zones(component: str, job_type: str, *, is_base: bool) -> tuple[str, ...]:
    if is_base or job_type in {"headline", "scene_reset", "watch_next"}:
        return ("headline_main",)
    if job_type == "source_citation" or component == "source_lower_third":
        return ("source_tag", "top_right", "lower_right")
    if job_type in {"chart", "comparison", "cause_effect"}:
        return ("right_rail", "bottom_strip")
    if job_type in {"verified_claim", "market_metric", "definition", "product_feature", "risk_warning"}:
        return ("top_right", "lower_right", "right_rail")
    if job_type in {"timeline_step", "map_location"}:
        return ("right_rail", "lower_right")
    return ("lower_right", "top_right")


def _available_zone(
    component: str,
    job_type: str,
    *,
    zones_by_id: dict[str, LayoutZone],
    used: list[tuple[LayoutZone, tuple[int, int] | None]],
    is_base: bool,
    active_window: tuple[int, int] | None,
) -> LayoutZone | None:
    for zone_id in _candidate_zones(component, job_type, is_base=is_base):
        zone = zones_by_id[zone_id]
        if not any(
            boxes_overlap(zone.box, used_zone.box, padding=16)
            and _windows_overlap(active_window, used_window)
            for used_zone, used_window in used
        ):
            return zone
    return None


def _fit_text(
    job: CommunicationJob,
    profile: FormatProfile,
    component: str,
) -> tuple[str | None, int | None, bool]:
    text = job.text
    if text is None:
        return None, None, False
    max_chars = _max_chars(job.type, profile, component)
    if len(text) <= max_chars:
        return text, max_chars, False
    if max_chars <= 3:
        return text[:max_chars], max_chars, True
    return text[: max_chars - 3].rstrip() + "...", max_chars, True


def _renderer_props(job: CommunicationJob, component: str, text: str | None) -> dict[str, Any]:
    base = _jsonable_mapping(job.props)
    display = text or _first_text(base, ("title", "headline", "caption", "label", "value", "source", "location"))

    if component in {"headline_card", "chapter_card"}:
        return _drop_empty(
            {
                **base,
                "title": _first_text(base, ("title", "headline")) or display,
                "caption": _first_text(base, ("caption", "context")),
            }
        )
    if component == "source_lower_third":
        return _drop_empty(
            {
                **base,
                "source": _first_text(base, ("source", "title", "name")) or display or _first_source_id(job),
                "context": _first_text(base, ("context", "caption", "date")),
                "date": _first_text(base, ("date",)),
            }
        )
    if component in {"fact_card", "data_moment"}:
        value = _first_text(base, ("value", "metric", "number")) or display
        label = _first_text(base, ("label", "caption", "title"))
        return _drop_empty(
            {
                **base,
                "value": value,
                "label": label,
                "source": _first_text(base, ("source", "attribution")) or _first_source_id(job),
            }
        )
    if component == "simple_chart":
        items = _normalized_items(base)
        return _drop_empty(
            {
                **base,
                "title": _first_text(base, ("title", "caption", "label")) or display,
                "items": list(items),
                "source": _first_text(base, ("source", "attribution")) or _first_source_id(job),
            }
        )
    if component == "comparison_card":
        items = _normalized_items(base)
        if not items:
            items = tuple(
                item
                for item in (
                    _first_text(base, ("before", "left", "earlier")),
                    _first_text(base, ("after", "right", "latest")),
                )
                if item
            )
        return _drop_empty(
            {
                **base,
                "title": _first_text(base, ("title", "caption")) or display,
                "items": list(items),
            }
        )
    if component == "map_focus":
        return _drop_empty(
            {
                **base,
                "location": _first_text(base, ("location", "route", "place", "title")) or display,
                "caption": _first_text(base, ("caption", "context")),
            }
        )
    if component == "timeline_beat":
        return _drop_empty(
            {
                **base,
                "title": _first_text(base, ("title", "caption")) or display,
                "date": _first_text(base, ("date", "time")),
            }
        )
    return _drop_empty({**base, "title": _first_text(base, ("title", "caption")) or display})


def _jsonable_mapping(value: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            continue
        result[key] = _jsonable_value(item)
    return result


def _jsonable_value(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return _jsonable_mapping(value)
    if isinstance(value, (list, tuple)):
        return [_jsonable_value(item) for item in value]
    return str(value)


def _first_text(props: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = props.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return ""


def _first_source_id(job: CommunicationJob) -> str:
    return job.source_ids[0] if job.source_ids else ""


def _normalized_items(props: dict[str, Any]) -> tuple[str, ...]:
    raw = props.get("items", props.get("values", ()))
    if not isinstance(raw, list):
        return ()
    items: list[str] = []
    for item in raw:
        normalized = _normalized_item(item)
        if normalized:
            items.append(normalized)
    return tuple(items)


def _normalized_item(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, dict):
        label = _first_text(value, ("label", "name", "title"))
        amount = _first_text(value, ("value", "amount", "number"))
        text = _first_text(value, ("text",))
        if label and amount:
            return f"{label}: {amount}"
        return text or label or amount
    return ""


def _drop_empty(props: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in props.items()
        if value not in ("", None, (), [])
    }


def _max_chars(job_type: str, profile: FormatProfile, component: str) -> int:
    if component in {"headline_card", "chapter_card"} or job_type == "headline":
        return profile.text_limits.headline
    if component == "source_lower_third" or job_type == "source_citation":
        return profile.text_limits.source_context
    if component in {"simple_chart", "comparison_card", "map_focus", "timeline_beat"}:
        return profile.text_limits.label
    if component in {"fact_card", "data_moment"} or job_type in {"verified_claim", "market_metric", "definition", "product_feature", "risk_warning"}:
        return profile.text_limits.fact_value
    if job_type == "quote":
        return profile.text_limits.quote
    return profile.text_limits.label


def _require_positive_int(value: int, label: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise LayoutCompileError(f"{label} must be a positive integer")


def _active_window(job: CommunicationJob) -> tuple[int, int] | None:
    from_frame = job.metadata.get("from_frame")
    duration = job.metadata.get("duration_in_frames")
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


def _timed_window_is_active(
    active_window: tuple[int, int],
    used: list[tuple[LayoutZone, tuple[int, int] | None]],
) -> bool:
    return any(
        used_window is not None and _windows_overlap(active_window, used_window)
        for _, used_window in used
    )
