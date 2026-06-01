from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from obify.core.models import MotionVisual, SceneList, StillVisual
from obify.presentation.loader import load_builtin_catalog


class RemotionExportError(ValueError):
    pass


def export_remotion_props(
    video_dir: Path,
    scene_list: SceneList,
    *,
    plan_path: Path | None = None,
    output_path: Path | None = None,
) -> Path:
    """Export the complete, renderer-ready Remotion props contract."""

    if scene_list.intro is not None or scene_list.outro is not None:
        raise RemotionExportError("hybrid rendering does not yet support intro/outro segments")
    plan = _read_json(plan_path or video_dir / "cache" / "presentation" / "plan.json")
    public_dir = remotion_public_dir(video_dir)
    props = _props_payload(video_dir, scene_list, plan, public_dir=public_dir)
    destination = output_path or video_dir / "cache" / "render" / "remotion" / "props.json"
    _write_json(destination, props)
    return destination


def remotion_public_dir(video_dir: Path) -> Path:
    """Return the public asset root Remotion should serve for this episode.

    Channel episodes live at ``<channel>/videos/<episode>`` and may reference
    shared channel assets such as ``<channel>/assets/brand/ident-card.png``.
    Standalone video folders keep the narrower episode folder root.
    """

    video_dir = Path(video_dir)
    if video_dir.parent.name == "videos":
        return video_dir.parent.parent
    return video_dir


def _props_payload(
    video_dir: Path,
    scene_list: SceneList,
    plan: dict[str, Any],
    *,
    public_dir: Path,
) -> dict[str, Any]:
    scene_plans = _scene_plans(plan)
    scene_ids = [scene.id for scene in scene_list.scenes]
    if set(scene_plans) != set(scene_ids):
        raise RemotionExportError("presentation plan scene ids must match SceneList scene ids")
    template_family = _required_text(plan, "template_family")
    style_pack_id = _required_text(plan, "style_pack")
    style_pack = load_builtin_catalog(template_family).style_pack(style_pack_id)
    if style_pack is None:
        raise RemotionExportError(f"unknown style pack: {style_pack_id!r}")
    metadata = style_pack.metadata
    return {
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
        "presentation": {
            "version": plan.get("version", 1),
            "templateFamily": template_family,
            "stylePack": style_pack_id,
            "seed": _required_text(plan, "seed"),
            "scenes": [scene_plans[scene_id] for scene_id in scene_ids],
        },
        "stylePack": {
            "id": style_pack.id,
            "fonts": _required_mapping(metadata, "fonts"),
            "colors": _required_mapping(metadata, "colors"),
        },
        "assets": {
            scene.id: _scene_assets(scene, public_dir=public_dir)
            for scene in scene_list.scenes
        },
    }


def _scene_plans(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = plan.get("scenes")
    if not isinstance(raw, list):
        raise RemotionExportError("presentation plan scenes must be a list")
    scenes: dict[str, dict[str, Any]] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise RemotionExportError("presentation plan scene entries must be objects")
        scene_id = _required_text(item, "scene_id")
        if scene_id in scenes:
            raise RemotionExportError(f"duplicate presentation scene: {scene_id!r}")
        scenes[scene_id] = {
            "sceneId": scene_id,
            "pattern": _required_text(item, "pattern"),
            "variant": _required_text(item, "variant"),
            "intensity": item.get("intensity", "medium"),
            "props": item.get("props", {}),
        }
    return scenes


def _scene_assets(scene, *, public_dir: Path) -> list[dict[str, Any]]:
    assets: list[dict[str, Any]] = []
    for index, clip in enumerate(scene.visuals, start=1):
        visual = clip.visual
        if isinstance(visual, StillVisual):
            kind = "still"
        elif isinstance(visual, MotionVisual):
            kind = "motion"
        else:
            raise RemotionExportError(f"unsupported scene visual: {visual!r}")
        assets.append(
            {
                "id": clip.id or f"{scene.id}-visual-{index:02d}",
                "kind": kind,
                "src": _public_asset_src(visual.path, public_dir=public_dir),
            }
        )
    return assets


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


def _required_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RemotionExportError(f"{key} must be a non-empty string")
    return value


def _required_mapping(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    if not isinstance(value, dict):
        raise RemotionExportError(f"{key} must be an object")
    return value


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RemotionExportError(f"presentation plan not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise RemotionExportError(f"invalid presentation plan JSON: {path}") from exc
    if not isinstance(payload, dict):
        raise RemotionExportError("presentation plan must be an object")
    return payload


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
