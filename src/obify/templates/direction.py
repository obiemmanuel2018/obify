from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from obify.core.assembler import assemble
from obify.core.settings import Settings
from obify.templates.discovery import resolve_template_package
from obify.templates.mapping import TemplateMapping, validate_template_mapping
from obify.templates.models import TemplatePackage, TemplateSlot


TEMPLATE_DIRECTION_DIR = Path("cache") / "ae" / "directing"
TEMPLATE_BRIEF_NAME = "template-brief.json"
SCENE_SLOT_PLAN_NAME = "scene-slot-plan.json"
VISUAL_STYLE_BRIEFS_NAME = "visual-style-briefs.json"
TYPOGRAPHY_PLAN_NAME = "typography-plan.json"
MOTION_PLAN_NAME = "motion-plan.json"


class TemplateDirectionError(RuntimeError):
    """Raised when template-aware directing artifacts cannot be produced."""


@dataclass(frozen=True)
class TemplateDirectionResult:
    video_dir: Path
    template_id: str
    render_mode: str
    artifact_dir: Path
    paths: dict[str, Path]
    payload: dict[str, Any]


def build_template_direction(
    video_dir: Path,
    *,
    template_id: str,
    settings: Settings,
    render_mode: str | None = None,
) -> TemplateDirectionResult:
    video_dir = video_dir.resolve()
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        raise TemplateDirectionError(f"manifest not found: {manifest_path}")
    package = resolve_template_package(template_id, settings=settings, project_dir=video_dir)
    mapping_report = validate_template_mapping(package)
    if not mapping_report.ok or mapping_report.mapping is None:
        errors = "; ".join(issue.message for issue in mapping_report.errors)
        raise TemplateDirectionError(
            "template mapping is not valid"
            + (f": {errors}" if errors else ". Run `obify ae template map validate`.")
        )
    scene_list = assemble(manifest_path, settings=settings)
    manifest = _load_manifest_yaml(manifest_path)
    effective_mode = render_mode or package.manifest.render_mode
    artifact_dir = video_dir / TEMPLATE_DIRECTION_DIR
    artifact_dir.mkdir(parents=True, exist_ok=True)

    payload = _direction_payload(
        video_dir=video_dir,
        package=package,
        mapping=mapping_report.mapping,
        render_mode=effective_mode,
        scene_list=scene_list,
        manifest=manifest,
    )
    files = {
        TEMPLATE_BRIEF_NAME: payload["template_brief"],
        SCENE_SLOT_PLAN_NAME: payload["scene_slot_plan"],
        VISUAL_STYLE_BRIEFS_NAME: payload["visual_style_briefs"],
        TYPOGRAPHY_PLAN_NAME: payload["typography_plan"],
        MOTION_PLAN_NAME: payload["motion_plan"],
    }
    paths: dict[str, Path] = {}
    for name, data in files.items():
        path = artifact_dir / name
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        paths[name] = path
    return TemplateDirectionResult(
        video_dir=video_dir,
        template_id=template_id,
        render_mode=effective_mode,
        artifact_dir=artifact_dir,
        paths=paths,
        payload=payload,
    )


def load_template_direction_context(video_dir: Path) -> dict[str, Any] | None:
    artifact_dir = Path(video_dir) / TEMPLATE_DIRECTION_DIR
    template_brief = _load_json(artifact_dir / TEMPLATE_BRIEF_NAME)
    scene_slot_plan = _load_json(artifact_dir / SCENE_SLOT_PLAN_NAME)
    visual_style_briefs = _load_json(artifact_dir / VISUAL_STYLE_BRIEFS_NAME)
    typography_plan = _load_json(artifact_dir / TYPOGRAPHY_PLAN_NAME)
    motion_plan = _load_json(artifact_dir / MOTION_PLAN_NAME)
    if template_brief is None:
        return None
    return {
        "artifact_dir": str(artifact_dir),
        "template_brief": template_brief,
        "scene_slot_plan": scene_slot_plan,
        "visual_style_briefs": visual_style_briefs,
        "typography_plan": typography_plan,
        "motion_plan": motion_plan,
    }


def scene_generation_context(video_dir: Path, scene_id: str) -> dict[str, Any]:
    context = load_template_direction_context(video_dir)
    if context is None:
        return {}
    scene_slot = _find_by_scene_id(
        (context.get("scene_slot_plan") or {}).get("scenes"),
        scene_id,
    )
    visual_brief = _find_by_scene_id(
        (context.get("visual_style_briefs") or {}).get("briefs"),
        scene_id,
    )
    typography = _find_by_scene_id(
        (context.get("typography_plan") or {}).get("scenes"),
        scene_id,
    )
    motion = _find_by_scene_id(
        (context.get("motion_plan") or {}).get("scenes"),
        scene_id,
    )
    return {
        key: value
        for key, value in {
            "template": (context.get("template_brief") or {}).get("template"),
            "render_mode": (context.get("template_brief") or {}).get("render_mode"),
            "scene_slot_plan": scene_slot,
            "visual_style_brief": visual_brief,
            "typography_plan": typography,
            "motion_plan": motion,
        }.items()
        if value
    }


def _direction_payload(
    *,
    video_dir: Path,
    package: TemplatePackage,
    mapping: TemplateMapping,
    render_mode: str,
    scene_list,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    slot_payloads = [_slot_payload(slot) for slot in package.manifest.slots]
    mapped_slots = {
        slot.slot_id: {
            "kind": slot.kind,
            "comp": slot.comp,
            "comp_pattern": slot.comp_pattern,
            "layer": slot.layer,
            "layer_path": slot.layer_path,
            "required": slot.required,
            "duration_behavior": slot.duration_behavior,
            "safe_area": slot.safe_area.model_dump(mode="json") if slot.safe_area else None,
        }
        for slot in mapping.slots
    }
    style_profile = package.manifest.style_profile.model_dump(mode="json")
    template_brief = {
        "version": 1,
        "video_dir": str(video_dir),
        "template": {
            "id": package.id,
            "name": package.manifest.name,
            "entry_comp": package.manifest.entry_comp,
            "render_mode": package.manifest.render_mode,
        },
        "render_mode": render_mode,
        "style_profile": style_profile,
        "slots": slot_payloads,
        "mapped_slots": mapped_slots,
    }
    scenes = []
    visual_briefs = []
    typography_scenes = []
    motion_scenes = []
    manifest_scenes = {
        str(scene.get("id")): scene
        for scene in manifest.get("scenes", [])
        if isinstance(scene, dict) and scene.get("id")
    }
    visual_slots = [slot for slot in package.manifest.slots if slot.kind in {"image", "video"}]
    text_slots = [slot for slot in package.manifest.slots if slot.kind == "text"]
    for scene in scene_list.scenes:
        raw_scene = manifest_scenes.get(scene.id, {})
        voiceover = _scene_voiceover_text(raw_scene)
        title_text = _scene_title(scene, raw_scene)
        script_intent = _script_intent(scene_id=scene.id, title=title_text, voiceover=voiceover)
        must_preserve = _must_preserve(scene_id=scene.id, title=title_text, voiceover=voiceover)
        scenes.append(
            {
                "scene_id": scene.id,
                "script_intent": script_intent,
                "voiceover": voiceover,
                "must_preserve": must_preserve,
                "slots": [_scene_slot_payload(slot) for slot in package.manifest.slots],
            }
        )
        visual_briefs.append(
            {
                "scene_id": scene.id,
                "script_intent": script_intent,
                "must_preserve": must_preserve,
                "template_slots": [slot.id for slot in visual_slots],
                "visual_requirements": _visual_requirements(visual_slots, style_profile),
                "prompt_guidance": _prompt_guidance(script_intent, must_preserve, visual_slots, style_profile),
            }
        )
        typography_scenes.append(
            {
                "scene_id": scene.id,
                "title_card_copy": _truncate(title_text, _text_limit(text_slots) or 64),
                "lower_third_copy": _truncate(title_text, 42),
                "caption_density": _caption_density(text_slots),
                "line_length_constraints": _line_length_constraints(text_slots),
                "hierarchy": _typography_hierarchy(style_profile, text_slots),
                "script_fidelity_notes": must_preserve,
            }
        )
        motion_scenes.append(
            {
                "scene_id": scene.id,
                "motion_pace": style_profile.get("motion_pace") or "moderate",
                "transition_feel": _transition_feel(style_profile),
                "ae_native_animation": render_mode in {"after_effects", "hybrid", "overlay"},
                "generated_motion_guidance": _motion_guidance(script_intent, style_profile),
                "script_fidelity_notes": must_preserve,
            }
        )
    return {
        "template_brief": template_brief,
        "scene_slot_plan": {"version": 1, "template_id": package.id, "scenes": scenes},
        "visual_style_briefs": {"version": 1, "template_id": package.id, "briefs": visual_briefs},
        "typography_plan": {
            "version": 1,
            "template_id": package.id,
            "typography": style_profile.get("typography"),
            "palette": style_profile.get("palette") or [],
            "scenes": typography_scenes,
        },
        "motion_plan": {
            "version": 1,
            "template_id": package.id,
            "render_mode": render_mode,
            "motion_pace": style_profile.get("motion_pace"),
            "scenes": motion_scenes,
        },
    }


def _slot_payload(slot: TemplateSlot) -> dict[str, Any]:
    return {
        "id": slot.id,
        "kind": slot.kind,
        "required": slot.required,
        "purpose": slot.purpose,
        "max_chars": slot.max_chars,
        "duration_sec": slot.duration_sec,
        "width": slot.width,
        "height": slot.height,
        "safe_area": slot.safe_area.model_dump(mode="json") if slot.safe_area else None,
    }


def _scene_slot_payload(slot: TemplateSlot) -> dict[str, Any]:
    payload = _slot_payload(slot)
    if slot.safe_area is not None:
        payload["composition_guidance"] = _safe_area_guidance(slot.safe_area.model_dump(mode="json"))
    return payload


def _visual_requirements(slots: list[TemplateSlot], style_profile: dict[str, Any]) -> dict[str, Any]:
    safe_areas = {
        slot.id: slot.safe_area.model_dump(mode="json")
        for slot in slots
        if slot.safe_area is not None
    }
    return {
        "visual_style": style_profile.get("visual_style"),
        "palette": style_profile.get("palette") or [],
        "safe_areas": safe_areas,
        "composition": [_safe_area_guidance(area) for area in safe_areas.values()],
        "negative_space": "leave clean space for template typography and overlays",
    }


def _prompt_guidance(
    script_intent: str,
    must_preserve: list[str],
    slots: list[TemplateSlot],
    style_profile: dict[str, Any],
) -> str:
    parts = []
    visual_style = style_profile.get("visual_style")
    if visual_style:
        parts.append(str(visual_style))
    palette = style_profile.get("palette") or []
    if palette:
        parts.append("palette " + ", ".join(str(item) for item in palette))
    if slots:
        safe = [slot.safe_area.model_dump(mode="json") for slot in slots if slot.safe_area]
        if safe:
            parts.append("compose around template safe areas and leave negative space for text")
    parts.append(script_intent)
    if must_preserve:
        parts.append("must preserve: " + "; ".join(must_preserve))
    parts.append("no readable text, captions, logos, watermarks, or unsupported story additions")
    return ". ".join(part for part in parts if part)


def _scene_voiceover_text(raw_scene: dict[str, Any]) -> str:
    voiceover = raw_scene.get("voiceover")
    if isinstance(voiceover, str):
        return voiceover.strip()
    if isinstance(voiceover, dict):
        generation = voiceover.get("generation")
        if isinstance(generation, dict):
            text = generation.get("text") or generation.get("prompt")
            if isinstance(text, str):
                return text.strip()
    return ""


def _scene_title(scene, raw_scene: dict[str, Any]) -> str:
    title = raw_scene.get("title_card") or raw_scene.get("title") or scene.id
    return str(title).strip()


def _script_intent(*, scene_id: str, title: str, voiceover: str) -> str:
    if voiceover:
        return _truncate(voiceover, 220)
    if title and title != scene_id:
        return f"Preserve the scene meaning expressed by title card: {title}"
    return f"Preserve the narrative job of {scene_id}"


def _must_preserve(*, scene_id: str, title: str, voiceover: str) -> list[str]:
    items = []
    if title and title != scene_id:
        items.append(f"title meaning: {title}")
    if voiceover:
        sentences = [part.strip() for part in voiceover.replace("?", ".").replace("!", ".").split(".")]
        items.extend(part for part in sentences[:2] if part)
    if not items:
        items.append(f"do not introduce facts outside {scene_id}")
    return [_truncate(item, 160) for item in items]


def _caption_density(text_slots: list[TemplateSlot]) -> str:
    if not text_slots:
        return "minimal"
    max_chars = _text_limit(text_slots)
    if max_chars is not None and max_chars <= 32:
        return "very sparse"
    if max_chars is not None and max_chars <= 64:
        return "short title phrases only"
    return "moderate, avoid paragraphs"


def _line_length_constraints(text_slots: list[TemplateSlot]) -> dict[str, Any]:
    max_chars = _text_limit(text_slots)
    return {
        "max_chars": max_chars,
        "max_lines": 2 if max_chars is None or max_chars > 32 else 1,
        "avoid": ["unsupported claims", "long sentences", "tiny captions"],
    }


def _typography_hierarchy(style_profile: dict[str, Any], text_slots: list[TemplateSlot]) -> dict[str, Any]:
    return {
        "style": style_profile.get("typography") or "match template typography",
        "primary_slots": [slot.id for slot in text_slots if slot.required],
        "secondary_slots": [slot.id for slot in text_slots if not slot.required],
    }


def _transition_feel(style_profile: dict[str, Any]) -> str:
    pace = style_profile.get("motion_pace")
    if pace == "fast":
        return "crisp and energetic"
    if pace == "slow":
        return "restrained and cinematic"
    return "smooth and narration-led"


def _motion_guidance(script_intent: str, style_profile: dict[str, Any]) -> str:
    pace = style_profile.get("motion_pace") or "moderate"
    return (
        f"Use {pace} motion that supports the emotional beat, preserves the visible story facts, "
        f"and does not add events beyond: {script_intent}"
    )


def _safe_area_guidance(area: dict[str, Any]) -> str:
    left = float(area.get("left", 0))
    right = float(area.get("right", 1))
    top = float(area.get("top", 0))
    bottom = float(area.get("bottom", 1))
    return (
        f"keep key subject inside x={left:.2f}-{right:.2f}, y={top:.2f}-{bottom:.2f}; "
        "leave outside regions clean for template text or motion"
    )


def _text_limit(slots: list[TemplateSlot]) -> int | None:
    values = [slot.max_chars for slot in slots if slot.max_chars is not None]
    return min(values) if values else None


def _truncate(value: str, limit: int) -> str:
    value = " ".join(value.split())
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)].rstrip() + "..."


def _load_manifest_yaml(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise TemplateDirectionError(f"manifest must be a mapping: {path}")
    return raw


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _find_by_scene_id(value: Any, scene_id: str) -> dict[str, Any] | None:
    if not isinstance(value, list):
        return None
    for item in value:
        if isinstance(item, dict) and item.get("scene_id") == scene_id:
            return item
    return None
