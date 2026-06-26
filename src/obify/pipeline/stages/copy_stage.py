from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, agent_failure_diagnostic, validated_intent
from obify.domain import CopyItem, CopyPlan, ScenePlan, TemplateDirection, TemplateSlot
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.templates.abstraction import StaticTemplateAdapter, TemplateRegistry
from obify.templates.library_v2 import discover_template_library_paths, load_template_registry


DEFAULT_TEXT_MAX_CHARS = 42
MIN_COPY_QUALITY_SCORE = 0.72


@dataclass(frozen=True)
class CopyStage:
    """Create slot-safe text before templates are assigned and rendered."""

    registry: TemplateRegistry | None = None
    agents: AgentRegistry | None = None
    fallback_template_id: str = "documentary-photo-card"
    name: str = "copy"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.copy is not None and state.copy.items:
            return state
        registry = self.registry or _registry_from_context(context) or _fallback_registry(self.fallback_template_id)
        items: list[CopyItem] = []
        diagnostics: list[dict] = []
        for scene in state.scenes:
            direction = _template_direction_for_scene(state, scene.scene_id)
            slots = _text_slots_for_scene(registry, direction)
            if not slots:
                slots = (TemplateSlot(slot_id="title", kind="text", label="Title", required=False),)
            for slot in slots:
                agent_copy, diagnostic = self._agent_copy(scene=scene, slot=slot, direction=direction)
                if diagnostic:
                    diagnostics.append(diagnostic)
                items.append(_copy_item(scene=scene, slot=slot, agent_copy=agent_copy, diagnostic=diagnostic))
        scores = tuple(float(item.metadata.get("quality_score", 1.0)) for item in items)
        plan = CopyPlan(
            items=tuple(items),
            metadata={
                "stage": self.name,
                "item_count": len(items),
                "source": "copy_director" if any(item.source == "copy_director" for item in items) else "deterministic",
                "min_quality_score": min(scores) if scores else None,
                "weak_copy_count": sum(score < MIN_COPY_QUALITY_SCORE for score in scores),
                "repair_count": sum(1 for item in items if item.metadata.get("repaired") is True),
                **({"agent_diagnostics": tuple(diagnostics)} if diagnostics else {}),
            },
        )
        return state.with_copy(plan)

    def _agent_copy(
        self,
        *,
        scene: ScenePlan,
        slot: TemplateSlot,
        direction: TemplateDirection | None,
    ) -> tuple[dict[str, Any] | None, dict | None]:
        if self.agents is None or self.agents.get("copy_director") is None:
            return None, None
        max_chars = _slot_max_chars(slot)
        result = self.agents.run(
            AgentInput(
                role="copy_director",
                task="Create concise on-screen template text for one scene slot.",
                context={
                    "scene_id": scene.scene_id,
                    "scene_title": scene.title,
                    "scene_role": scene.role,
                    "narration": scene.narration,
                    "slot_id": slot.slot_id,
                    "slot_label": slot.label,
                    "slot_max_chars": max_chars,
                    "template_id": direction.template_id if direction else None,
                    "template_role": direction.role if direction else None,
                    "composition_hints": direction.composition_hints if direction else (),
                    "scene_metadata": scene.metadata,
                },
                constraints=(
                    "return readable professional text only",
                    "fit the slot_max_chars limit",
                    "do not add hashtags or markdown",
                    "avoid duplicating narration verbatim unless it is a quote slot",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="copy_director", required_keys=("text",))
            _validate_copy_intent(intent, max_chars=max_chars)
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="copy_director",
                source="copy_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic slot-safe copy",
            )
        return dict(intent), None


def _copy_item(
    *,
    scene: ScenePlan,
    slot: TemplateSlot,
    agent_copy: dict[str, Any] | None,
    diagnostic: dict | None,
) -> CopyItem:
    max_chars = _slot_max_chars(slot)
    role = _copy_role(slot, scene)
    raw_text = _string_or_none(agent_copy.get("text")) if agent_copy else None
    source = "copy_director" if raw_text else "deterministic"
    original_text = raw_text or _default_text(scene=scene, slot=slot, role=role)
    fitted_text = _fit_text(original_text, max_chars=max_chars)
    repaired_text, review = _review_and_repair_text(
        fitted_text,
        scene=scene,
        slot=slot,
        role=role,
        max_chars=max_chars,
    )
    variants = _copy_variants(scene=scene, slot=slot, role=role, selected_text=repaired_text, max_chars=max_chars)
    return CopyItem(
        copy_id=f"copy-{scene.scene_id}-{slot.slot_id}",
        scene_id=scene.scene_id,
        slot_id=slot.slot_id,
        text=repaired_text,
        role=role,
        max_chars=max_chars,
        source=source,
        confidence=_float_or_none(agent_copy.get("confidence")) if agent_copy else 0.75,
        metadata={
            "slot_label": slot.label,
            "original_text": original_text,
            "original_char_count": len(original_text),
            "final_char_count": len(repaired_text),
            "truncated": len(fitted_text) < len(original_text),
            "repaired": review["repaired"],
            "repair_reason": review["repair_reason"],
            "quality_score": review["quality_score"],
            "quality_status": review["quality_status"],
            "quality_findings": review["quality_findings"],
            "variants": variants,
            **({"copy_director_role": _string_or_none(agent_copy.get("role"))} if agent_copy else {}),
            **({"agent_diagnostics": (diagnostic,)} if diagnostic else {}),
        },
    )


def _validate_copy_intent(intent: dict[str, Any], *, max_chars: int) -> None:
    text = _string_or_none(intent.get("text"))
    if text is None:
        raise AgentContractError("copy_director text must be a non-empty string.")
    if len(text) > max_chars:
        raise AgentContractError(f"copy_director text exceeds slot limit ({len(text)} > {max_chars}).")
    role = _string_or_none(intent.get("role"))
    if role is not None and role not in {"title", "lower_third", "caption", "quote", "chapter", "timeline", "date", "cta", "generic"}:
        raise AgentContractError("copy_director role is not supported.")


def _text_slots_for_scene(registry: TemplateRegistry, direction: TemplateDirection | None) -> tuple[TemplateSlot, ...]:
    if direction is None:
        return ()
    template = registry.get(direction.template_id)
    if template is None:
        return ()
    return tuple(slot for slot in template.slots if slot.kind == "text")


def _template_direction_for_scene(state: PipelineState, scene_id: str) -> TemplateDirection | None:
    if state.template_direction is None:
        return None
    return next((item for item in state.template_direction.directions if item.scene_id == scene_id), None)


def _registry_from_context(context: PipelineContext) -> TemplateRegistry | None:
    raw_paths = context.settings.get("template_library_paths")
    paths = tuple(raw_paths) if isinstance(raw_paths, (list, tuple)) else ()
    registry = load_template_registry((*paths, *discover_template_library_paths(context.project.root)))
    return registry if registry.templates else None


def _fallback_registry(template_id: str) -> TemplateRegistry:
    return TemplateRegistry().add(StaticTemplateAdapter().inspect(template_id))


def _copy_role(slot: TemplateSlot, scene: ScenePlan) -> str:
    raw = slot.metadata.get("role") or slot.slot_id or slot.label or ""
    normalized = str(raw).strip().lower().replace("-", "_")
    if "lower" in normalized or "third" in normalized:
        return "lower_third"
    if "quote" in normalized:
        return "quote"
    if "chapter" in normalized:
        return "chapter"
    if "timeline" in normalized:
        return "timeline"
    if "date" in normalized or "year" in normalized:
        return "date"
    if "caption" in normalized or "subtitle" in normalized:
        return "caption"
    if "cta" in normalized or "outro" in normalized:
        return "cta"
    if "title" in normalized or "headline" in normalized or scene.role == "intro":
        return "title"
    return "generic"


def _default_text(*, scene: ScenePlan, slot: TemplateSlot, role: str) -> str:
    metadata = scene.metadata
    if role == "lower_third" and _string_or_none(metadata.get("lower_third")):
        return str(metadata["lower_third"])
    if role == "title" and _string_or_none(metadata.get("title_card")):
        return str(metadata["title_card"])
    if role == "quote":
        return _first_sentence(scene.narration)
    if role == "date":
        return _string_or_none(metadata.get("date") or metadata.get("year")) or scene.title
    return scene.title


def _review_and_repair_text(
    text: str,
    *,
    scene: ScenePlan,
    slot: TemplateSlot,
    role: str,
    max_chars: int,
) -> tuple[str, dict[str, Any]]:
    cleaned = _sanitize_text(text)
    findings = list(_quality_findings(cleaned, scene=scene, role=role, max_chars=max_chars))
    repaired = cleaned
    repair_reason = None
    if _should_repair(findings):
        repaired_candidate = _repair_text(cleaned, scene=scene, slot=slot, role=role, max_chars=max_chars)
        if repaired_candidate and repaired_candidate != cleaned:
            repaired = repaired_candidate
            repair_reason = ",".join(findings)
            findings = list(_quality_findings(repaired, scene=scene, role=role, max_chars=max_chars))
    score = _quality_score(findings)
    return repaired, {
        "repaired": repair_reason is not None,
        "repair_reason": repair_reason,
        "quality_score": score,
        "quality_status": "approved" if score >= MIN_COPY_QUALITY_SCORE else "weak",
        "quality_findings": tuple(findings),
    }


def _quality_findings(text: str, *, scene: ScenePlan, role: str, max_chars: int) -> tuple[str, ...]:
    findings: list[str] = []
    normalized = _normalize_text(text)
    if not text:
        findings.append("empty")
    if len(text) > max_chars:
        findings.append("over_slot_limit")
    if normalized in {"untitled", "untitled_scene", "scene", "title", "headline"}:
        findings.append("generic_placeholder")
    if role not in {"date", "cta"} and len(text.split()) < 2:
        findings.append("too_short")
    if role != "quote" and normalized and normalized == _normalize_text(_first_sentence(scene.narration)):
        findings.append("duplicates_narration")
    if any(mark in text for mark in ("#", "*", "`", "_")):
        findings.append("contains_markup")
    if text.isupper() and len(text) > 12:
        findings.append("shouting_case")
    return tuple(findings)


def _should_repair(findings: list[str]) -> bool:
    repairable = {"empty", "generic_placeholder", "too_short", "duplicates_narration", "contains_markup", "shouting_case"}
    return any(finding in repairable for finding in findings)


def _repair_text(
    text: str,
    *,
    scene: ScenePlan,
    slot: TemplateSlot,
    role: str,
    max_chars: int,
) -> str:
    sanitized = _sanitize_text(text).title() if text.isupper() and len(text) > 12 else _sanitize_text(text)
    default = _fit_text(_default_text(scene=scene, slot=slot, role=role), max_chars=max_chars)
    if _quality_score(_quality_findings(default, scene=scene, role=role, max_chars=max_chars)) > _quality_score(
        _quality_findings(sanitized, scene=scene, role=role, max_chars=max_chars)
    ):
        return default
    return _fit_text(sanitized, max_chars=max_chars)


def _quality_score(findings: tuple[str, ...] | list[str]) -> float:
    penalty = 0.0
    weights = {
        "empty": 1.0,
        "over_slot_limit": 0.45,
        "generic_placeholder": 0.5,
        "too_short": 0.25,
        "duplicates_narration": 0.35,
        "contains_markup": 0.25,
        "shouting_case": 0.15,
    }
    for finding in findings:
        penalty += weights.get(finding, 0.1)
    return round(max(0.0, 1.0 - penalty), 2)


def _copy_variants(
    *,
    scene: ScenePlan,
    slot: TemplateSlot,
    role: str,
    selected_text: str,
    max_chars: int,
) -> tuple[dict[str, str], ...]:
    candidates = [
        ("selected", selected_text),
        ("scene_title", scene.title),
        ("default", _default_text(scene=scene, slot=slot, role=role)),
    ]
    if _string_or_none(scene.metadata.get("lower_third")):
        candidates.append(("lower_third", str(scene.metadata["lower_third"])))
    if _string_or_none(scene.metadata.get("title_card")):
        candidates.append(("title_card", str(scene.metadata["title_card"])))
    if _string_or_none(scene.metadata.get("date") or scene.metadata.get("year")):
        candidates.append(("date", str(scene.metadata.get("date") or scene.metadata.get("year"))))
    if scene.narration:
        candidates.append(("narration_sentence", _first_sentence(scene.narration)))
    seen: set[str] = set()
    variants: list[dict[str, str]] = []
    for source, value in candidates:
        fitted = _fit_text(value, max_chars=max_chars)
        key = _normalize_text(fitted)
        if not key or key in seen:
            continue
        seen.add(key)
        variants.append({"source": source, "text": fitted})
    return tuple(variants[:4])


def _sanitize_text(value: str) -> str:
    text = " ".join(value.split()).strip()
    text = re.sub(r"^[#*_`\\-]+", "", text).strip()
    text = re.sub(r"[#*_`]+$", "", text).strip()
    return text


def _slot_max_chars(slot: TemplateSlot) -> int:
    for key in ("max_chars", "max_length", "character_limit"):
        value = slot.metadata.get(key)
        if isinstance(value, int) and value > 0:
            return value
        if isinstance(value, str) and value.isdigit() and int(value) > 0:
            return int(value)
    return DEFAULT_TEXT_MAX_CHARS


def _fit_text(value: str, *, max_chars: int) -> str:
    text = _sanitize_text(value)
    if len(text) <= max_chars:
        return text
    suffix = "..."
    return text[: max_chars - len(suffix)].rstrip(" ,.;:-") + suffix


def _first_sentence(value: str) -> str:
    text = " ".join(value.split()).strip()
    for delimiter in (".", "?", "!"):
        index = text.find(delimiter)
        if index > 0:
            return text[: index + 1]
    return text


def _string_or_none(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _float_or_none(value) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _normalize_text(value: str) -> str:
    return "_".join(re.findall(r"[a-z0-9]+", value.lower()))
