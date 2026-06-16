from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.core.assembler import assemble
from obify.core.models import MotionVisual, SceneList, StillVisual, VideoVisual
from obify.core.settings import Settings
from obify.templates.discovery import resolve_template_package
from obify.templates.mapping import TemplateMapping, TemplateMappingError, validate_template_mapping
from obify.templates.models import TemplatePackage


class AEConfigExportError(RuntimeError):
    """Raised when Obify cannot export an After Effects render config."""


@dataclass(frozen=True)
class AEConfigExportResult:
    video_dir: Path
    template: TemplatePackage
    config_path: Path
    config: dict[str, Any]


def export_ae_config(
    video_dir: Path,
    *,
    template_id: str,
    settings: Settings,
    render_mode: str | None = None,
    output_path: Path | None = None,
    base_video_path: Path | None = None,
    ae_pass_output_path: Path | None = None,
) -> AEConfigExportResult:
    video_dir = video_dir.resolve()
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        raise AEConfigExportError(f"manifest not found: {manifest_path}")

    template = resolve_template_package(template_id, settings=settings, project_dir=video_dir)
    mapping_report = validate_template_mapping(template)
    if not mapping_report.ok or mapping_report.mapping is None:
        errors = "; ".join(issue.message for issue in mapping_report.errors)
        raise AEConfigExportError(
            "template mapping is not valid"
            + (f": {errors}" if errors else ". Run `obify ae template map validate`.")
        )

    scene_list = assemble(manifest_path, settings=settings)
    config = build_ae_render_config(
        scene_list,
        video_dir=video_dir,
        template=template,
        mapping=mapping_report.mapping,
        render_mode=render_mode,
        output_path=output_path,
        base_video_path=base_video_path,
        ae_pass_output_path=ae_pass_output_path,
    )
    config_path = video_dir / "cache" / "ae" / "render-config.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return AEConfigExportResult(
        video_dir=video_dir,
        template=template,
        config_path=config_path,
        config=config,
    )


def build_ae_render_config(
    scene_list: SceneList,
    *,
    video_dir: Path,
    template: TemplatePackage,
    mapping: TemplateMapping,
    render_mode: str | None = None,
    output_path: Path | None = None,
    base_video_path: Path | None = None,
    ae_pass_output_path: Path | None = None,
) -> dict[str, Any]:
    effective_mode = render_mode or template.manifest.render_mode
    output_path = output_path or video_dir / "output" / f"{scene_list.slug}.mp4"
    scenes = [_scene_payload(scene) for scene in scene_list.scenes]
    slot_values = _slot_values(scene_list)
    return {
        "version": 1,
        "renderer": "after_effects",
        "render_mode": effective_mode,
        "template": {
            "id": template.id,
            "root": str(template.root),
            "ae_project": str(template.ae_project_path),
            "entry_comp": template.manifest.entry_comp,
            "render_mode": template.manifest.render_mode,
        },
        "mapping": {
            "render_comp": mapping.render_comp,
            "render_comp_pattern": mapping.render_comp_pattern,
            "duration_behavior": mapping.duration_behavior,
            "render_modes": list(mapping.render_modes),
        },
        "output": {
            "path": str(output_path),
            "width": scene_list.output.width,
            "height": scene_list.output.height,
            "framerate": scene_list.output.framerate,
            "codec": scene_list.output.codec,
            "duration_sec": scene_list.total_duration_sec,
        },
        "intermediates": {
            "base_video": str(base_video_path) if base_video_path else None,
            "ae_pass_output": str(ae_pass_output_path) if ae_pass_output_path else None,
            "final_video": str(output_path),
        },
        "timeline": {
            "title": scene_list.title,
            "slug": scene_list.slug,
            "duration_sec": scene_list.total_duration_sec,
            "scenes": scenes,
        },
        "replacements": _replacement_payloads(mapping, slot_values),
        "audio": _audio_payload(scene_list),
        "render_settings": {
            "quality": scene_list.output.render_quality,
            "style": scene_list.output.style,
            "transition_dur_sec": scene_list.output.transition_dur_sec,
        },
    }


def _slot_values(scene_list: SceneList) -> dict[str, Any]:
    first_scene = scene_list.scenes[0] if scene_list.scenes else None
    first_visual = first_scene.visuals[0].visual if first_scene and first_scene.visuals else None
    title_text = _first_title_text(scene_list)
    voiceover_path = first_scene.voiceover_path if first_scene else None
    return {
        "title": title_text,
        "headline": title_text,
        "subtitle": scene_list.title,
        "hero-image": str(first_visual.path) if isinstance(first_visual, StillVisual) else None,
        "hero-video": str(first_visual.path) if isinstance(first_visual, (MotionVisual, VideoVisual)) else None,
        "voiceover": str(voiceover_path) if voiceover_path else None,
    }


def _replacement_payloads(mapping: TemplateMapping, slot_values: dict[str, Any]) -> list[dict[str, Any]]:
    replacements: list[dict[str, Any]] = []
    for slot in mapping.slots:
        value = slot_values.get(slot.slot_id)
        if value is None:
            value = _default_slot_value(slot.kind)
        replacements.append(
            {
                "slot_id": slot.slot_id,
                "kind": slot.kind,
                "comp": slot.comp,
                "comp_pattern": slot.comp_pattern,
                "layer": slot.layer,
                "layer_path": slot.layer_path,
                "required": slot.required,
                "duration_behavior": slot.duration_behavior,
                "value": value,
                "safe_area": (
                    slot.safe_area.model_dump(mode="json") if slot.safe_area is not None else None
                ),
            }
        )
    return replacements


def _scene_payload(scene) -> dict[str, Any]:
    return {
        "id": scene.id,
        "start_sec": scene.start_sec,
        "duration_sec": scene.duration_sec,
        "voiceover": str(scene.voiceover_path) if scene.voiceover_path else None,
        "visuals": [
            {
                "id": clip.id,
                "path": str(clip.visual.path),
                "type": _visual_type(clip.visual),
                "duration_sec": clip.duration_sec,
            }
            for clip in scene.visuals
        ],
        "text_overlays": [
            {
                "text": overlay.text,
                "start_sec": overlay.start_sec,
                "duration_sec": overlay.duration_sec,
                "kind": overlay.kind,
                "position": overlay.position,
            }
            for overlay in scene.text_overlays
        ],
    }


def _audio_payload(scene_list: SceneList) -> dict[str, Any]:
    return {
        "music": [
            {
                "path": str(cue.path),
                "start_sec": cue.start_sec,
                "duration_sec": cue.duration_sec,
                "role": cue.mix.role,
                "base_gain_db": cue.mix.base_gain_db,
            }
            for cue in scene_list.audio.music
        ],
        "sound_effects": [
            {
                "path": str(cue.path),
                "start_sec": cue.start_sec,
                "duration_sec": cue.duration_sec,
                "role": cue.mix.role,
                "base_gain_db": cue.mix.base_gain_db,
            }
            for cue in scene_list.audio.sound_effects
        ],
        "ambience": [
            {
                "path": str(cue.path),
                "start_sec": cue.start_sec,
                "duration_sec": cue.duration_sec,
                "role": cue.mix.role,
                "base_gain_db": cue.mix.base_gain_db,
            }
            for cue in scene_list.audio.ambience
        ],
    }


def _first_title_text(scene_list: SceneList) -> str:
    for scene in scene_list.scenes:
        for overlay in scene.text_overlays:
            if overlay.kind == "title":
                return overlay.text
    return scene_list.title


def _visual_type(visual) -> str:
    if isinstance(visual, StillVisual):
        return "image"
    if isinstance(visual, MotionVisual):
        return "motion"
    if isinstance(visual, VideoVisual):
        return "video"
    return "unknown"


def _default_slot_value(kind: str) -> str:
    if kind == "text":
        return ""
    if kind == "color":
        return "#ffffff"
    return ""
