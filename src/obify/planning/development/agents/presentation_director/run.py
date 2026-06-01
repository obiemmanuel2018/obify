from __future__ import annotations

from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleAgentError, RoleSpec
from obify.planning.development.pipeline.context import (
    DevelopmentChainContext,
    StageResult,
    artifact_data,
)
from obify.presentation.loader import load_builtin_catalog
from obify.presentation.models import (
    EpisodeTreatment,
    PresentationError,
    PresentationIntent,
    ScenePresentationIntent,
)


SPEC = RoleSpec(
    role="presentation_director",
    title="Presentation Director",
    instructions=(
        "Choose bounded semantic presentation intent for each locked Scene Writer scene. "
        "Use only the registered template families, style packs, scene patterns, and intensity "
        "values listed in production_constraints.presentation. Match each scene_id exactly once. "
        "Choose a pattern based on the scene's narrative job: use expressive patterns selectively "
        "for hooks, evidence, quotes, locations, and chronology. Keep the episode "
        "treatment concise. "
        "Do not return JSX, CSS, React component names, asset paths, renderer instructions, "
        "animation code, transitions, timing values, or visual-generation prompts."
    ),
    expected_data={
        "version": 1,
        "treatment": {
            "template_family": "registered template family id",
            "style_pack": "registered style pack id",
            "mood": "short semantic mood or null",
            "visual_rhythm": "short semantic rhythm or null",
            "motif": "short recurring visual idea or null",
        },
        "scenes": [
            {
                "scene_id": "exact Scene Writer scene id",
                "pattern": "registered scene pattern id",
                "intensity": "restrained|low|medium|high",
                "purpose": "short semantic reason for this presentation choice or null",
            }
        ],
    },
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del settings
    scenes = artifact_data(context, "scene_writer").get("scenes", [])
    scene_ids = [
        item.get("id")
        for item in scenes
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]
    artifact = StageResult(
        stage="presentation_director",
        summary="Applied the default documentary presentation treatment.",
        data={
            "version": 1,
            "treatment": {
                "template_family": "documentary",
                "style_pack": "documentary_editorial",
                "mood": "restrained editorial",
                "visual_rhythm": "measured build",
            },
            "scenes": [
                {
                    "scene_id": scene_id,
                    "pattern": "full_frame_visual",
                    "intensity": "medium",
                    "purpose": "Use the default immersive documentary treatment.",
                }
                for scene_id in scene_ids
            ],
        },
    )
    return normalize_artifact(artifact, context)


def normalize_artifact(
    artifact: StageResult,
    context: DevelopmentChainContext,
) -> StageResult:
    """Validate and canonicalize semantic intent before downstream stages see it."""

    if artifact.stage != "presentation_director":
        raise RoleAgentError("presentation director artifact has an invalid stage")
    expected_scene_ids = _scene_writer_ids(context)
    try:
        intent = _intent_from_data(artifact.data)
        _validate_catalog_references(intent)
        _validate_scene_assignments(intent, expected_scene_ids)
    except (PresentationError, ValueError) as exc:
        raise RoleAgentError(f"invalid presentation_director artifact: {exc}") from exc
    return StageResult(
        stage=artifact.stage,
        summary=artifact.summary,
        data=intent.to_dict(),
    )


def presentation_constraints() -> dict[str, Any]:
    catalog = load_builtin_catalog()
    return {
        "template_families": {
            family.id: list(family.patterns)
            for family in catalog.template_families
        },
        "style_packs": {
            style_pack.id: list(style_pack.template_families)
            for style_pack in catalog.style_packs
        },
        "scene_patterns": [pattern.id for pattern in catalog.patterns],
        "intensities": ["restrained", "low", "medium", "high"],
        "rules": [
            "Assign every locked Scene Writer scene_id exactly once.",
            "Return semantic intent only.",
            "Do not return JSX, CSS, React component names, paths, prompts, transitions, "
            "or animation code.",
        ],
    }


def _intent_from_data(data: Any) -> PresentationIntent:
    _require_mapping(data, "data")
    _require_only_keys(data, {"version", "treatment", "episode_treatment", "scenes"}, "data")
    if "treatment" in data and "episode_treatment" in data:
        raise PresentationError("data must not contain both treatment and episode_treatment")
    treatment_data = data.get("treatment", data.get("episode_treatment"))
    _require_mapping(treatment_data, "data.treatment")
    _require_only_keys(
        treatment_data,
        {"template_family", "style_pack", "mood", "visual_rhythm", "motif"},
        "data.treatment",
    )
    scene_data = data.get("scenes")
    if not isinstance(scene_data, list):
        raise PresentationError("data.scenes must be a list")
    return PresentationIntent(
        version=data.get("version", 1),
        treatment=EpisodeTreatment(
            template_family=_required_text(treatment_data, "template_family"),
            style_pack=_required_text(treatment_data, "style_pack"),
            mood=_optional_text(treatment_data, "mood"),
            visual_rhythm=_optional_text(treatment_data, "visual_rhythm"),
            motif=_optional_text(treatment_data, "motif"),
        ),
        scenes=tuple(_scene_from_data(item, index) for index, item in enumerate(scene_data)),
    )


def _scene_from_data(data: Any, index: int) -> ScenePresentationIntent:
    label = f"data.scenes[{index}]"
    _require_mapping(data, label)
    _require_only_keys(data, {"scene_id", "pattern", "intensity", "purpose", "reason"}, label)
    return ScenePresentationIntent(
        scene_id=_required_text(data, "scene_id"),
        pattern=_required_text(data, "pattern"),
        intensity=data.get("intensity", "medium"),
        purpose=_optional_text(data, "purpose", fallback_key="reason"),
    )


def _validate_catalog_references(intent: PresentationIntent) -> None:
    catalog = load_builtin_catalog()
    family = catalog.template_family(intent.treatment.template_family)
    if family is None:
        raise PresentationError(
            f"unknown template family: {intent.treatment.template_family!r}"
        )
    style_pack = catalog.style_pack(intent.treatment.style_pack)
    if style_pack is None:
        raise PresentationError(f"unknown style pack: {intent.treatment.style_pack!r}")
    if (
        style_pack.template_families
        and intent.treatment.template_family not in style_pack.template_families
    ):
        raise PresentationError(
            f"style pack {style_pack.id!r} does not support template family {family.id!r}"
        )
    for scene in intent.scenes:
        if scene.pattern not in family.patterns:
            raise PresentationError(
                f"scene {scene.scene_id!r} uses pattern {scene.pattern!r} "
                f"outside template family {family.id!r}"
            )


def _validate_scene_assignments(
    intent: PresentationIntent,
    expected_scene_ids: tuple[str, ...],
) -> None:
    actual = {scene.scene_id for scene in intent.scenes}
    expected = set(expected_scene_ids)
    missing = sorted(expected - actual)
    unknown = sorted(actual - expected)
    if missing:
        raise PresentationError(f"missing scene assignments: {', '.join(missing)}")
    if unknown:
        raise PresentationError(f"unknown scene assignments: {', '.join(unknown)}")


def _scene_writer_ids(context: DevelopmentChainContext) -> tuple[str, ...]:
    scenes = artifact_data(context, "scene_writer").get("scenes")
    if not isinstance(scenes, list):
        raise RoleAgentError("scene_writer artifact scenes must be a list")
    scene_ids: list[str] = []
    for index, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            raise RoleAgentError(f"scene_writer scene {index} must be an object")
        scene_ids.append(_required_text(scene, "id"))
    if len(scene_ids) != len(set(scene_ids)):
        raise RoleAgentError("scene_writer artifact contains duplicate scene ids")
    return tuple(scene_ids)


def _require_mapping(value: Any, label: str) -> None:
    if not isinstance(value, dict):
        raise PresentationError(f"{label} must be an object")


def _require_only_keys(data: dict[str, Any], allowed: set[str], label: str) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise PresentationError(f"{label} contains unsupported fields: {', '.join(unknown)}")


def _required_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PresentationError(f"{key} must be a non-empty string")
    return value.strip()


def _optional_text(
    data: dict[str, Any],
    key: str,
    *,
    fallback_key: str | None = None,
) -> str | None:
    value = data.get(key)
    if value is None and fallback_key is not None:
        value = data.get(fallback_key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise PresentationError(f"{key} must be a non-empty string or null")
    return value.strip()
