from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from obify.presentation.communication import (
    CommunicationIntentPlan,
    CommunicationJob,
    SceneCommunicationIntent,
)
from obify.presentation.component_selection import select_component_for_job
from obify.presentation.grammar import ChannelPresentationGrammar
from obify.presentation.profiles import FormatProfile
from obify.presentation.tone import news_tone_metadata


class PresentationPlannerError(ValueError):
    pass


PresentationJobDecisionStatus = Literal["visible", "deferred", "suppressed"]


@dataclass(frozen=True)
class PresentationJobDecision:
    job_id: str
    scene_id: str
    job_type: str
    status: PresentationJobDecisionStatus
    priority: str
    component: str | None = None
    reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.component is None:
            data.pop("component")
        if self.reason is None:
            data.pop("reason")
        if not self.metadata:
            data.pop("metadata")
        return data


@dataclass(frozen=True)
class ScenePresentationPlanDraft:
    scene_id: str
    base_pattern: str | None
    decisions: tuple[PresentationJobDecision, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def visible(self) -> tuple[PresentationJobDecision, ...]:
        return tuple(item for item in self.decisions if item.status == "visible")

    @property
    def deferred(self) -> tuple[PresentationJobDecision, ...]:
        return tuple(item for item in self.decisions if item.status == "deferred")

    @property
    def suppressed(self) -> tuple[PresentationJobDecision, ...]:
        return tuple(item for item in self.decisions if item.status == "suppressed")

    def to_dict(self) -> dict[str, Any]:
        data = {
            "scene_id": self.scene_id,
            "base_pattern": self.base_pattern,
            "decisions": [decision.to_dict() for decision in self.decisions],
            "metadata": self.metadata,
        }
        if self.base_pattern is None:
            data.pop("base_pattern")
        if not self.metadata:
            data.pop("metadata")
        return data


@dataclass(frozen=True)
class PresentationPlanDraft:
    version: int
    content_mode: str
    format_profile: str
    scenes: tuple[ScenePresentationPlanDraft, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = {
            "version": self.version,
            "content_mode": self.content_mode,
            "format_profile": self.format_profile,
            "scenes": [scene.to_dict() for scene in self.scenes],
            "metadata": self.metadata,
        }
        if not self.metadata:
            data.pop("metadata")
        return data


def plan_presentation_jobs(
    intent: CommunicationIntentPlan,
    profile: FormatProfile,
    grammar: ChannelPresentationGrammar | None = None,
) -> PresentationPlanDraft:
    """Convert communication jobs into a restrained pre-layout plan."""

    grammar = grammar or ChannelPresentationGrammar()
    if intent.format_profile != profile.id:
        raise PresentationPlannerError(
            "communication intent format_profile does not match profile: "
            f"{intent.format_profile!r} != {profile.id!r}"
        )
    if intent.content_mode != profile.content_mode:
        raise PresentationPlannerError(
            "communication intent content_mode does not match profile: "
            f"{intent.content_mode!r} != {profile.content_mode!r}"
        )

    visible_limit = min(profile.max_active_overlays, grammar.max_active_overlays)
    if grammar.density == "low":
        job_limit = min(profile.preferred_jobs_per_scene, 1)
    elif grammar.density == "low_to_medium":
        job_limit = min(profile.preferred_jobs_per_scene, 2)
    elif grammar.density == "high":
        job_limit = max(profile.preferred_jobs_per_scene, visible_limit)
    else:
        job_limit = profile.preferred_jobs_per_scene
    visible_limit = max(1, min(visible_limit, job_limit))

    tone_metadata = news_tone_metadata(profile)
    scene_drafts = tuple(
        _plan_scene(
            scene,
            profile=profile,
            visible_limit=visible_limit,
            tone_metadata=tone_metadata,
        )
        for scene in intent.scenes
    )
    return PresentationPlanDraft(
        version=1,
        content_mode=intent.content_mode,
        format_profile=intent.format_profile,
        scenes=scene_drafts,
        metadata={
            "planner": "deterministic-v1",
            "density": grammar.density,
            "max_active_overlays": grammar.max_active_overlays,
            "source_policy": grammar.source_policy,
            "chart_policy": grammar.chart_policy,
            "motion_style": grammar.motion_style,
            "darkness_limit": grammar.darkness_limit,
            "avoid": list(grammar.avoid),
            **tone_metadata,
        },
    )


def _plan_scene(
    scene: SceneCommunicationIntent,
    *,
    profile: FormatProfile,
    visible_limit: int,
    tone_metadata: dict[str, str],
) -> ScenePresentationPlanDraft:
    ordered = sorted(
        scene.jobs,
        key=lambda job: (_priority_rank(job.priority), _job_rank(job.type), job.id),
    )
    decisions: list[PresentationJobDecision] = []
    visible_count = 0
    base_pattern: str | None = None

    for job in ordered:
        selection = select_component_for_job(job, scene, profile)
        component = selection.component
        if not profile.allows_job(job.type):
            decisions.append(_decision(job, scene.scene_id, "suppressed", reason="job_not_allowed"))
            continue
        if (
            job.type == "verified_claim"
            and profile.layout_rules.require_source_for_verified_claim
            and not job.source_ids
        ):
            decisions.append(
                _decision(job, scene.scene_id, "suppressed", reason="missing_source")
            )
            continue
        if component is None:
            decisions.append(_decision(job, scene.scene_id, "suppressed", reason="no_component"))
            continue

        if base_pattern is None and job.priority == "primary":
            base_pattern = component
            decisions.append(
                _decision(
                    job,
                    scene.scene_id,
                    "visible",
                    component=component,
                    reason="primary_base",
                    metadata=_selection_metadata(selection),
                )
            )
            visible_count += 1
            continue

        if visible_count < visible_limit:
            decisions.append(
                _decision(
                    job,
                    scene.scene_id,
                    "visible",
                    component=component,
                    reason="within_density_limit",
                    metadata=_selection_metadata(selection),
                )
            )
            visible_count += 1
            continue

        decisions.append(
            _decision(
                job,
                scene.scene_id,
                "deferred",
                component=component,
                reason="density_limit",
                metadata=_selection_metadata(selection),
            )
        )

    if base_pattern is None:
        first_visible = next((item for item in decisions if item.status == "visible"), None)
        base_pattern = first_visible.component if first_visible is not None else None

    return ScenePresentationPlanDraft(
        scene_id=scene.scene_id,
        base_pattern=base_pattern,
        decisions=tuple(decisions),
        metadata={"purpose": scene.purpose, **tone_metadata},
    )


def _decision(
    job: CommunicationJob,
    scene_id: str,
    status: PresentationJobDecisionStatus,
    *,
    component: str | None = None,
    reason: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> PresentationJobDecision:
    return PresentationJobDecision(
        job_id=job.id,
        scene_id=scene_id,
        job_type=job.type,
        status=status,
        priority=job.priority,
        component=component,
        reason=reason,
        metadata=metadata or {},
    )


def _selection_metadata(selection) -> dict[str, Any]:
    if not selection.metadata:
        return {}
    return {
        "component_selection": {
            "reason": selection.reason,
            **selection.metadata,
        }
    }


def _priority_rank(priority: str) -> int:
    return {
        "primary": 0,
        "secondary": 1,
        "supporting": 2,
        "background": 3,
    }.get(priority, 99)


def _job_rank(job_type: str) -> int:
    return {
        "headline": 0,
        "source_citation": 1,
        "verified_claim": 2,
        "timeline_step": 3,
        "cause_effect": 4,
        "comparison": 5,
        "market_metric": 6,
        "chart": 7,
        "map_location": 8,
        "quote": 9,
        "definition": 10,
        "product_feature": 11,
        "risk_warning": 12,
        "watch_next": 13,
        "scene_reset": 14,
        "emotional_pause": 15,
    }.get(job_type, 99)
