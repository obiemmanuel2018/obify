from __future__ import annotations

import json
import os
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from obify.core.manifest import GeneratedVoiceoverSpec, load_manifest
from obify.core.models import MotionVisual, SceneList, StillVisual, VideoVisual
from obify.core.project import load_project_config
from obify.renderers.remotion.contract import build_presentation_contract


class RemotionExportError(ValueError):
    pass


DEFAULT_STYLE_PACK = {
    "id": "default",
    "fonts": {
        "display": "Arial",
        "body": "Arial",
        "mono": "Courier New",
    },
    "colors": {
        "ink": "#111111",
        "paper": "#f5f5f5",
        "accent": "#c84b3f",
        "signal": "#d6a43d",
        "cool": "#4f7b86",
    },
}


def export_remotion_props(
    video_dir: Path,
    scene_list: SceneList,
    *,
    plan_path: Path | None = None,
    output_path: Path | None = None,
    public_dir: Path | None = None,
) -> Path:
    """Export the complete, renderer-ready Remotion props contract."""

    if scene_list.intro is not None or scene_list.outro is not None:
        raise RemotionExportError("hybrid rendering does not yet support intro/outro segments")
    del plan_path
    public_dir = public_dir or remotion_public_dir(video_dir, scene_list)
    props = _props_payload(
        video_dir,
        scene_list,
        public_dir=public_dir,
    )
    destination = output_path or video_dir / "cache" / "render" / "remotion" / "props.json"
    _write_json(destination, props)
    _write_public_dir_sidecar(destination, public_dir)
    return destination


def remotion_public_dir(video_dir: Path, scene_list: SceneList | None = None) -> Path:
    """Return the public asset root Remotion should serve for this episode.

    Channel episodes live at ``<channel>/videos/<episode>`` and may reference
    shared channel assets such as ``<channel>/assets/brand/ident-card.png``.
    Standalone video folders keep the narrower episode folder root.
    """

    video_dir = Path(video_dir)
    if scene_list is not None:
        asset_root = _common_asset_root(video_dir, scene_list)
        if asset_root is not None:
            return asset_root
    if scene_list is not None and _all_visual_assets_inside(video_dir, scene_list):
        return video_dir
    if video_dir.parent.name == "videos":
        return video_dir.parent.parent
    return video_dir


def _all_visual_assets_inside(video_dir: Path, scene_list: SceneList) -> bool:
    root = video_dir.resolve()
    for scene in scene_list.scenes:
        for clip in scene.visuals:
            try:
                clip.visual.path.resolve().relative_to(root)
            except ValueError:
                return False
    return True


def _common_asset_root(video_dir: Path, scene_list: SceneList) -> Path | None:
    asset_dirs = [clip.visual.path.resolve().parent for scene in scene_list.scenes for clip in scene.visuals]
    if not asset_dirs:
        return None
    try:
        common = Path(os.path.commonpath([str(path) for path in asset_dirs]))
    except ValueError:
        return None

    allowed_roots = [video_dir.resolve() / "assets"]
    if video_dir.parent.name == "videos":
        allowed_roots.append(video_dir.parent.parent.resolve() / "assets")
    for root in allowed_roots:
        try:
            common.relative_to(root)
        except ValueError:
            continue
        return common
    return None


def _props_payload(
    video_dir: Path,
    scene_list: SceneList,
    *,
    public_dir: Path,
) -> dict[str, Any]:
    fonts = _style_pack_fonts(video_dir, dict(DEFAULT_STYLE_PACK["fonts"]))
    colors = _style_pack_colors(video_dir, dict(DEFAULT_STYLE_PACK["colors"]))
    payload = {
        "timeline": {
            "width": scene_list.output.width,
            "height": scene_list.output.height,
            "fps": scene_list.output.framerate,
            "durationInFrames": _duration_frames(
                scene_list.total_duration_sec,
                scene_list.output.framerate,
            ),
            "scenes": [
                {
                    "sceneId": scene.id,
                    "from": _position_frames(scene.start_sec, scene_list.output.framerate),
                    "durationInFrames": _duration_frames(
                        scene.duration_sec,
                        scene_list.output.framerate,
                    ),
                }
                for scene in scene_list.scenes
            ],
        },
        "stylePack": {
            "id": DEFAULT_STYLE_PACK["id"],
            "fonts": fonts,
            "colors": colors,
        },
        "assets": {
            scene.id: _scene_assets(
                scene,
                public_dir=public_dir,
                fps=scene_list.output.framerate,
            )
            for scene in scene_list.scenes
        },
        "presentation": build_presentation_contract(
            scene_list=scene_list,
            public_dir=public_dir,
            fps=scene_list.output.framerate,
            fonts=fonts,
            colors=colors,
            default_profile=_presentation_default_profile(video_dir),
            source_label=_presentation_source_label(video_dir),
            scene_contexts=_presentation_scene_contexts(video_dir),
        ),
        "render": {
            "publicDir": str(public_dir.resolve()),
        },
    }
    return payload


def _presentation_default_profile(video_dir: Path) -> str | None:
    try:
        project_config = load_project_config(video_dir)
    except ValueError as exc:
        raise RemotionExportError(str(exc)) from exc
    for key in ("presentation_profile", "default_profile"):
        value = project_config.effective_config.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    presentation = project_config.effective_config.get("presentation")
    if isinstance(presentation, dict):
        value = (
            presentation.get("profile")
            or presentation.get("default_profile")
            or presentation.get("template_family")
        )
        if isinstance(value, str) and value.strip():
            return value.strip()
    content = project_config.effective_config.get("content")
    if isinstance(content, dict):
        value = content.get("default_format")
        if _is_specialized_presentation_format(value):
            return value.strip()
    for key in ("format_profile", "default_format"):
        value = project_config.effective_config.get(key)
        if _is_specialized_presentation_format(value):
            return value.strip()
    for key in (
        "content_profile",
        "content_mode",
        "default_content",
    ):
        value = project_config.effective_config.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    if isinstance(content, dict):
        value = content.get("mode") or content.get("default_format")
        if isinstance(value, str) and value.strip():
            return value.strip()
    for key in ("format_profile", "default_format"):
        value = project_config.effective_config.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _is_specialized_presentation_format(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    normalized = value.strip().lower().replace("-", "_")
    return normalized in {
        "market_explainer",
        "macro",
        "macroeconomic",
        "microeconomic",
        "economics",
        "business",
        "markets",
        "tech_review",
        "product_review",
        "tech",
        "technology",
        "educational_explainer",
        "education",
        "educational",
        "sports_report",
        "sport",
        "sports",
    }


def _presentation_source_label(video_dir: Path) -> str | None:
    try:
        project_config = load_project_config(video_dir)
    except ValueError as exc:
        raise RemotionExportError(str(exc)) from exc
    for key in ("source_label", "name", "title"):
        value = project_config.effective_config.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _presentation_scene_contexts(video_dir: Path) -> dict[str, dict[str, Any]]:
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        return {}
    try:
        manifest = load_manifest(manifest_path)
    except Exception:
        return {}
    contexts: dict[str, dict[str, Any]] = {}
    for scene in manifest.scenes:
        presentation = getattr(scene, "presentation", None)
        voiceover_text = _voiceover_text(scene.voiceover)
        headline = _presentation_value(presentation, "headline") or _headline_from_voiceover(voiceover_text)
        highlight = _presentation_value(presentation, "highlight")
        context = _drop_none(
            {
                "profile": _presentation_value(presentation, "profile"),
                "headline": headline,
                "supporting_line": _presentation_value(presentation, "supporting_line"),
                "highlight": highlight,
                "highlight_kind": _presentation_value(presentation, "highlight_kind") or ("fact" if highlight else None),
                "highlight_anchor": _presentation_value(presentation, "highlight_anchor"),
            }
        )
        if context:
            contexts[scene.id] = context
    return contexts


def _presentation_value(presentation: Any, key: str) -> str | None:
    if presentation is None:
        return None
    value = getattr(presentation, key, None)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _voiceover_text(voiceover: Any) -> str | None:
    if isinstance(voiceover, GeneratedVoiceoverSpec):
        return voiceover.generation.text
    return None


def _headline_from_voiceover(text: str | None) -> str | None:
    if not text:
        return None
    for sentence in _sentences(text):
        clean = _clean_sentence(sentence)
        if _usable_headline(clean):
            return clean
    return None


def _sentences(text: str) -> list[str]:
    normalized = " ".join(text.split())
    parts = []
    start = 0
    for index, char in enumerate(normalized):
        if char in ".!?":
            parts.append(normalized[start:index + 1])
            start = index + 1
    if start < len(normalized):
        parts.append(normalized[start:])
    return parts


def _clean_sentence(value: str) -> str:
    return " ".join(value.strip(" \t\r\n\"'").split())


def _usable_headline(value: str) -> bool:
    if not (18 <= len(value) <= 92):
        return False
    lowered = value.lower().strip(".")
    generic = {
        "that is the headline this week",
        "this is the story",
        "here is what happened",
    }
    return lowered not in generic


def _comparison_key(value: str | None) -> str:
    if not value:
        return ""
    return "".join(char.lower() for char in value if char.isalnum())


def _drop_none(value: dict[str, Any]) -> dict[str, Any]:
    return {key: item for key, item in value.items() if item is not None}


def _style_pack_fonts(video_dir: Path, base_fonts: dict[str, Any]) -> dict[str, Any]:
    fonts = dict(base_fonts)
    try:
        project_config = load_project_config(video_dir)
    except ValueError as exc:
        raise RemotionExportError(str(exc)) from exc
    brand = project_config.effective_config.get("brand")
    if brand is None:
        return fonts
    if not isinstance(brand, dict):
        raise RemotionExportError("brand must be an object")
    raw_fonts = brand.get("fonts")
    if raw_fonts is None:
        return fonts
    if not isinstance(raw_fonts, dict):
        raise RemotionExportError("brand.fonts must be an object")

    aliases = {
        "displayFont": "display",
        "bodyFont": "body",
        "monoFont": "mono",
        "monospace": "mono",
    }
    allowed = {"display", "body", "mono"}
    for key, value in raw_fonts.items():
        if not isinstance(key, str):
            continue
        normalized_key = aliases.get(key, key)
        if normalized_key not in allowed:
            continue
        if not isinstance(value, str) or not value.strip():
            raise RemotionExportError(f"brand.fonts.{key} must be a non-empty string")
        fonts[normalized_key] = value.strip()

    for key in allowed:
        value = fonts.get(key)
        if not isinstance(value, str) or not value.strip():
            raise RemotionExportError(f"style pack font {key!r} must be a non-empty string")
    return fonts


def _style_pack_colors(video_dir: Path, base_colors: dict[str, Any]) -> dict[str, Any]:
    colors = dict(base_colors)
    try:
        project_config = load_project_config(video_dir)
    except ValueError as exc:
        raise RemotionExportError(str(exc)) from exc
    brand = project_config.effective_config.get("brand")
    if brand is None:
        return colors
    if not isinstance(brand, dict):
        raise RemotionExportError("brand must be an object")
    raw_colors = brand.get("colors")
    if raw_colors is None:
        return colors
    if not isinstance(raw_colors, dict):
        raise RemotionExportError("brand.colors must be an object")

    aliases = {
        "primaryColor": "primary",
        "secondaryColor": "secondary",
        "tertiaryColor": "tertiary",
        "backgroundColor": "background",
        "foregroundColor": "foreground",
    }
    normalized: dict[str, str] = {}
    for key, value in raw_colors.items():
        if not isinstance(key, str):
            continue
        if not isinstance(value, str) or not value.strip():
            raise RemotionExportError(f"brand.colors.{key} must be a non-empty string")
        normalized[aliases.get(key, key)] = value.strip()

    canonical = {
        "ink": ("ink", "foreground", "text"),
        "paper": ("paper", "background", "surface"),
        "accent": ("accent", "primary"),
        "signal": ("signal", "secondary"),
        "cool": ("cool", "tertiary"),
    }
    for target, sources in canonical.items():
        for source in sources:
            if source in normalized:
                colors[target] = normalized[source]
                break

    for key in (
        "primary",
        "secondary",
        "tertiary",
        "background",
        "foreground",
    ):
        if key in normalized:
            colors[key] = normalized[key]
    colors.setdefault("primary", colors["accent"])
    colors.setdefault("secondary", colors["signal"])
    colors.setdefault("tertiary", colors["cool"])
    colors.setdefault("background", colors["paper"])
    colors.setdefault("foreground", colors["ink"])
    return colors


def _scene_assets(scene, *, public_dir: Path, fps: int) -> list[dict[str, Any]]:
    assets: list[dict[str, Any]] = []
    cursor_sec = 0.0
    durations = _clip_durations(scene)
    for index, clip in enumerate(scene.visuals, start=1):
        visual = clip.visual
        if isinstance(visual, StillVisual):
            kind = "still"
        elif isinstance(visual, MotionVisual):
            kind = "motion"
        elif isinstance(visual, VideoVisual):
            kind = "video"
        else:
            raise RemotionExportError(f"unsupported scene visual: {visual!r}")
        assets.append(
            {
                "id": clip.id or f"{scene.id}-visual-{index:02d}",
                "kind": kind,
                "src": _public_asset_src(visual.path, public_dir=public_dir),
                "from": _position_frames(cursor_sec, fps),
                "durationInFrames": _duration_frames(durations[index - 1], fps),
                "shotType": clip.shot_type,
                "kenBurns": visual.ken_burns if isinstance(visual, StillVisual) else None,
                "fit": visual.fit,
                "camera": _settings_dict(clip.camera),
                "grade": _settings_dict(clip.grade),
                "edit": _settings_dict(clip.edit),
            }
        )
        cursor_sec += durations[index - 1]
    return assets


def _clip_durations(scene) -> list[float]:
    explicit = [max(0.0, clip.duration_sec) for clip in scene.visuals if clip.duration_sec is not None]
    implicit_count = sum(1 for clip in scene.visuals if clip.duration_sec is None)
    remaining = max(0.0, scene.duration_sec - sum(explicit))
    implicit_duration = remaining / implicit_count if implicit_count else 0.0
    return [
        max(0.001, clip.duration_sec if clip.duration_sec is not None else implicit_duration)
        for clip in scene.visuals
    ]


def _public_asset_src(path: Path, *, public_dir: Path) -> str:
    try:
        relative = path.resolve().relative_to(public_dir.resolve())
    except ValueError as exc:
        raise RemotionExportError(
            f"Remotion asset must be inside the Remotion public directory: {path}"
        ) from exc
    return f"public:{relative.as_posix()}"


def _duration_frames(seconds: float, fps: int) -> int:
    return max(1, round(seconds * fps))


def _position_frames(seconds: float, fps: int) -> int:
    return max(0, round(seconds * fps))


def _settings_dict(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, dict):
        return dict(value)
    return None


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _write_public_dir_sidecar(props_path: Path, public_dir: Path) -> None:
    sidecar = props_path.with_suffix(props_path.suffix + ".public-dir.txt")
    temporary = sidecar.with_suffix(sidecar.suffix + ".tmp")
    temporary.write_text(str(public_dir.resolve()) + "\n", encoding="utf-8")
    temporary.replace(sidecar)
