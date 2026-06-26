from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from obify.domain import ScenePlan, TemplateRecommendation, TemplateRenderer, TemplateSlot, TemplateSlotKind


@dataclass(frozen=True)
class TemplateSpec:
    """Renderer-neutral template metadata used by the v2 pipeline."""

    template_id: str
    name: str
    renderer: TemplateRenderer
    slots: tuple[TemplateSlot, ...] = ()
    tags: tuple[str, ...] = ()
    duration_sec: float | None = None
    supports_scene: bool = True
    supports_episode: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def role(self) -> str:
        value = self.metadata.get("role")
        if isinstance(value, str) and value.strip():
            return value.strip()
        for tag in self.tags:
            if tag in {"opener", "lower-third", "timeline", "quote-card", "photo-card", "map", "chapter-card", "outro"}:
                return tag
        return "photo-card"

    def slots_by_kind(self, kind: TemplateSlotKind) -> tuple[TemplateSlot, ...]:
        return tuple(slot for slot in self.slots if slot.kind == kind)

    def required_slots(self) -> tuple[TemplateSlot, ...]:
        return tuple(slot for slot in self.slots if slot.required)


@dataclass(frozen=True)
class TemplateCompatibilityIssue:
    """One compatibility finding for a template candidate."""

    level: str
    code: str
    message: str


@dataclass(frozen=True)
class TemplateCompatibilityReport:
    """Compatibility result before a template can be assigned to a scene."""

    template_id: str
    compatible: bool
    issues: tuple[TemplateCompatibilityIssue, ...] = ()

    @property
    def errors(self) -> tuple[TemplateCompatibilityIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "error")


@dataclass(frozen=True)
class TemplateCandidateScore:
    """One scored template candidate for a scene."""

    template_id: str
    renderer: TemplateRenderer
    score: float
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class TemplateRoute:
    """Chosen template and alternatives for one scene."""

    scene_id: str
    template: TemplateSpec
    score: float
    reason: str
    candidates: tuple[TemplateCandidateScore, ...] = ()
    selection_kind: str = "scored"


class TemplateAdapter(Protocol):
    """Renderer-neutral adapter boundary for template families."""

    renderer: TemplateRenderer

    def inspect(self, template_id: str) -> TemplateSpec:
        """Return template slots and metadata without rendering."""

    def check_compatibility(self, spec: TemplateSpec) -> TemplateCompatibilityReport:
        """Validate whether this adapter can use the template."""


@dataclass(frozen=True)
class StaticTemplateAdapter:
    """Minimal built-in adapter for FFmpeg/static placeholder templates."""

    renderer: TemplateRenderer = "static"

    def inspect(self, template_id: str) -> TemplateSpec:
        return TemplateSpec(
            template_id=template_id,
            name=template_id.replace("-", " ").title(),
            renderer=self.renderer,
            slots=(
                TemplateSlot(slot_id="image", kind="image", label="Main image"),
                TemplateSlot(slot_id="title", kind="text", label="Title", required=False),
                TemplateSlot(slot_id="voiceover", kind="audio", label="Voiceover", required=False),
            ),
            tags=("static", "ffmpeg-compatible"),
            supports_scene=True,
            supports_episode=False,
            metadata={
                "adapter": "static",
                "role": "photo-card",
                "repeatable": True,
                "composition_hints": ("use full-frame visual safely behind title treatment",),
            },
        )

    def check_compatibility(self, spec: TemplateSpec) -> TemplateCompatibilityReport:
        issues: list[TemplateCompatibilityIssue] = []
        if spec.renderer not in {"static", "ffmpeg"}:
            issues.append(
                TemplateCompatibilityIssue(
                    level="error",
                    code="renderer_mismatch",
                    message=f"Static adapter cannot render {spec.renderer!r} templates.",
                )
            )
        if not spec.supports_scene and not spec.supports_episode:
            issues.append(
                TemplateCompatibilityIssue(
                    level="error",
                    code="unsupported_scope",
                    message="Template must support scene or episode scope.",
                )
            )
        return TemplateCompatibilityReport(
            template_id=spec.template_id,
            compatible=not any(issue.level == "error" for issue in issues),
            issues=tuple(issues),
        )


@dataclass(frozen=True)
class TemplateRegistry:
    """In-memory v2 template registry."""

    templates: tuple[TemplateSpec, ...] = ()

    def add(self, spec: TemplateSpec) -> "TemplateRegistry":
        remaining = tuple(template for template in self.templates if template.template_id != spec.template_id)
        return TemplateRegistry(templates=(*remaining, spec))

    def get(self, template_id: str) -> TemplateSpec | None:
        for template in self.templates:
            if template.template_id == template_id:
                return template
        return None

    def by_renderer(self, renderer: TemplateRenderer) -> tuple[TemplateSpec, ...]:
        return tuple(template for template in self.templates if template.renderer == renderer)

    def matching_tags(self, tags: tuple[str, ...]) -> tuple[TemplateSpec, ...]:
        wanted = set(tags)
        if not wanted:
            return self.templates
        return tuple(template for template in self.templates if wanted.intersection(template.tags))


@dataclass(frozen=True)
class TemplateRouter:
    """Scene-level template router used by the creative/template stage."""

    registry: TemplateRegistry
    renderer_preference: tuple[TemplateRenderer, ...] = ("static", "ffmpeg", "after_effects", "remotion")

    def route_scene(self, scene: ScenePlan, recommendation: TemplateRecommendation | None = None) -> TemplateRoute:
        if recommendation is not None and recommendation.preferred_template_id:
            preferred = self.registry.get(recommendation.preferred_template_id)
            if preferred is not None and preferred.supports_scene and preferred.template_id not in recommendation.avoid_template_ids:
                candidates = tuple(
                    self._score(scene=scene, template=template, recommendation=recommendation)
                    for template in self.registry.templates
                    if template.supports_scene and template.template_id not in recommendation.avoid_template_ids
                )
                ranked = tuple(sorted(candidates, key=lambda candidate: candidate.score, reverse=True))
                return TemplateRoute(
                    scene_id=scene.scene_id,
                    template=preferred,
                    score=next(
                        (candidate.score for candidate in ranked if candidate.template_id == preferred.template_id),
                        0.0,
                    ),
                    reason=recommendation.reason or "Creative Director preferred template.",
                    candidates=ranked,
                    selection_kind="creative_director_preferred",
                )
        candidates = tuple(
            self._score(scene=scene, template=template, recommendation=recommendation)
            for template in self.registry.templates
            if template.supports_scene and (
                recommendation is None or template.template_id not in recommendation.avoid_template_ids
            )
        )
        if not candidates:
            fallback = StaticTemplateAdapter().inspect("documentary-photo-card")
            return TemplateRoute(
                scene_id=scene.scene_id,
                template=fallback,
                score=0.0,
                reason="No scene-capable templates were registered; using built-in static fallback.",
                candidates=(),
                selection_kind="fallback",
            )

        ranked = tuple(sorted(candidates, key=lambda candidate: candidate.score, reverse=True))
        selected = self.registry.get(ranked[0].template_id) or self.registry.templates[0]
        return TemplateRoute(
            scene_id=scene.scene_id,
            template=selected,
            score=ranked[0].score,
            reason="; ".join(ranked[0].reasons) or "Selected highest-scoring scene template.",
            candidates=ranked,
            selection_kind="scored",
        )

    def _score(
        self,
        *,
        scene: ScenePlan,
        template: TemplateSpec,
        recommendation: TemplateRecommendation | None = None,
    ) -> TemplateCandidateScore:
        score = 0.0
        reasons: list[str] = []
        if recommendation is not None:
            recommended_tags = tuple(tag for tag in recommendation.preferred_tags if tag in template.tags)
            if recommended_tags:
                score += 8.0 * len(recommended_tags)
                reasons.append(f"matched creative director tags: {', '.join(recommended_tags)}")
        tag_matches = tuple(tag for tag in scene.desired_template_tags if tag in template.tags)
        if tag_matches:
            score += 10.0 * len(tag_matches)
            reasons.append(f"matched scene tags: {', '.join(tag_matches)}")
        if scene.role in template.tags:
            score += 6.0
            reasons.append(f"matched scene role: {scene.role}")
        if template.slots_by_kind("image") or template.slots_by_kind("video"):
            score += 2.0
            reasons.append("has visual slot")
        if template.slots_by_kind("text"):
            score += 1.0
            reasons.append("has text slot")
        if template.renderer in self.renderer_preference:
            preference_index = self.renderer_preference.index(template.renderer)
            score += max(0.0, 1000.0 - (preference_index * 100.0))
            reasons.append(f"renderer preference: {template.renderer}")
        return TemplateCandidateScore(
            template_id=template.template_id,
            renderer=template.renderer,
            score=score,
            reasons=tuple(reasons),
        )
