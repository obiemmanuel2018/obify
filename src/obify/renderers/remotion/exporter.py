from __future__ import annotations

import json
import os
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from obify.core.models import MotionVisual, SceneList, StillVisual
from obify.core.project import load_project_config
from obify.presentation.loader import load_builtin_catalog
from obify.renderers.remotion.registry_contract import (
    RemotionRegistryContractError,
    assert_operating_contract_alignment,
    assert_plan_alignment,
)


class RemotionExportError(ValueError):
    pass


def export_remotion_props(
    video_dir: Path,
    scene_list: SceneList,
    *,
    plan_path: Path | None = None,
    operating_contract_path: Path | None = None,
    output_path: Path | None = None,
    public_dir: Path | None = None,
) -> Path:
    """Export the complete, renderer-ready Remotion props contract."""

    if scene_list.intro is not None or scene_list.outro is not None:
        raise RemotionExportError("hybrid rendering does not yet support intro/outro segments")
    plan = _read_json(plan_path or video_dir / "cache" / "presentation" / "plan.json")
    try:
        assert_plan_alignment(plan)
    except RemotionRegistryContractError as exc:
        raise RemotionExportError(str(exc)) from exc
    template_family = _required_text(plan, "template_family")
    public_dir = public_dir or remotion_public_dir(video_dir, scene_list)
    operating_contract = _optional_operating_contract(
        video_dir,
        operating_contract_path=operating_contract_path,
        scene_ids=[scene.id for scene in scene_list.scenes],
        render_family=template_family,
    )
    props = _props_payload(
        video_dir,
        scene_list,
        plan,
        public_dir=public_dir,
        operating_contract=operating_contract,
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
    plan: dict[str, Any],
    *,
    public_dir: Path,
    operating_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scene_plans = _scene_plans(plan, operating_contract=operating_contract)
    scene_ids = [scene.id for scene in scene_list.scenes]
    missing = sorted(set(scene_ids) - set(scene_plans))
    if missing:
        raise RemotionExportError(
            "presentation plan scene ids must match the SceneList scope; missing: "
            + ", ".join(missing)
        )
    template_family = _required_text(plan, "template_family")
    style_pack_id = _required_text(plan, "style_pack")
    style_pack = load_builtin_catalog(template_family).style_pack(style_pack_id)
    if style_pack is None:
        raise RemotionExportError(f"unknown style pack: {style_pack_id!r}")
    metadata = style_pack.metadata
    fonts = _style_pack_fonts(video_dir, _required_mapping(metadata, "fonts"))
    colors = _style_pack_colors(video_dir, _required_mapping(metadata, "colors"))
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
        "presentation": {
            "version": plan.get("version", 1),
            "templateFamily": template_family,
            "stylePack": style_pack_id,
            "seed": _required_text(plan, "seed"),
            "scenes": [scene_plans[scene_id] for scene_id in scene_ids],
            "events": _presentation_events(
                plan,
                scene_ids,
                plan_scene_ids=list(scene_plans),
            ),
        },
        "stylePack": {
            "id": style_pack.id,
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
        "render": {
            "publicDir": str(public_dir.resolve()),
        },
    }
    if operating_contract is not None:
        payload["presentationOperatingContract"] = operating_contract
    return payload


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


def _optional_operating_contract(
    video_dir: Path,
    *,
    operating_contract_path: Path | None,
    scene_ids: list[str],
    render_family: str,
) -> dict[str, Any] | None:
    path = operating_contract_path or video_dir / "cache" / "presentation" / "contract.json"
    if operating_contract_path is None and not path.exists():
        return None
    contract = _read_json(path)
    _validate_operating_contract(contract, scene_ids=scene_ids)
    try:
        assert_operating_contract_alignment(contract, render_family=render_family)
    except RemotionRegistryContractError as exc:
        raise RemotionExportError(str(exc)) from exc
    return contract


def _validate_operating_contract(contract: dict[str, Any], *, scene_ids: list[str]) -> None:
    layout = _required_mapping(contract, "layout")
    raw_scenes = layout.get("scenes")
    if not isinstance(raw_scenes, list):
        raise RemotionExportError("presentation operating contract layout.scenes must be a list")
    contract_scene_ids: list[str] = []
    for item in raw_scenes:
        if not isinstance(item, dict):
            raise RemotionExportError("presentation operating contract layout scenes must be objects")
        contract_scene_ids.append(_required_text(item, "scene_id"))
    missing = sorted(set(scene_ids) - set(contract_scene_ids))
    if missing:
        raise RemotionExportError(
            "presentation operating contract scene ids must match the SceneList scope; missing: "
            + ", ".join(missing)
        )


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


def _scene_plans(
    plan: dict[str, Any],
    *,
    operating_contract: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    raw = plan.get("scenes")
    if not isinstance(raw, list):
        raise RemotionExportError("presentation plan scenes must be a list")
    tone_metadata = _contract_scene_metadata(operating_contract)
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
            "metadata": {
                **tone_metadata.get("_global", {}),
                **tone_metadata.get(scene_id, {}),
                **item.get("metadata", {}),
            },
        }
    return scenes


def _contract_scene_metadata(contract: dict[str, Any] | None) -> dict[str, dict[str, str]]:
    if contract is None:
        return {}
    result: dict[str, dict[str, str]] = {"_global": _tone_metadata_from_mapping(contract.get("metadata"))}
    draft = contract.get("draft")
    if isinstance(draft, dict):
        result["_global"] = {
            **result["_global"],
            **_tone_metadata_from_mapping(draft.get("metadata")),
        }
        raw_draft_scenes = draft.get("scenes")
        if isinstance(raw_draft_scenes, list):
            for scene in raw_draft_scenes:
                if not isinstance(scene, dict):
                    continue
                scene_id = scene.get("scene_id")
                if isinstance(scene_id, str):
                    result.setdefault(scene_id, {}).update(
                        _tone_metadata_from_mapping(scene.get("metadata"))
                    )
    layout = contract.get("layout")
    if isinstance(layout, dict):
        raw_layout_scenes = layout.get("scenes")
        if isinstance(raw_layout_scenes, list):
            for scene in raw_layout_scenes:
                if not isinstance(scene, dict):
                    continue
                scene_id = scene.get("scene_id")
                if isinstance(scene_id, str):
                    result.setdefault(scene_id, {}).update(
                        _tone_metadata_from_mapping(scene.get("metadata"))
                    )
    return {key: value for key, value in result.items() if value}


def _tone_metadata_from_mapping(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, str] = {}
    for key in ("news_tone", "channel_kind", "content_profile"):
        item = value.get(key)
        if isinstance(item, str) and item.strip():
            result[key] = item.strip()
    return result


def _presentation_events(
    plan: dict[str, Any],
    scene_ids: list[str],
    *,
    plan_scene_ids: list[str],
) -> dict[str, list[dict[str, Any]]]:
    scoped_scene_ids = set(scene_ids)
    known_scene_ids = set(plan_scene_ids)
    events_by_scene = {scene_id: [] for scene_id in scene_ids}
    raw = plan.get("events", [])
    if raw is None:
        return events_by_scene
    if not isinstance(raw, list):
        raise RemotionExportError("presentation plan events must be a list")
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise RemotionExportError("presentation plan event entries must be objects")
        event_id = _required_text(item, "id")
        if event_id in seen:
            raise RemotionExportError(f"duplicate presentation event: {event_id!r}")
        seen.add(event_id)
        scene_id = _required_text(item, "scene_id")
        if scene_id not in known_scene_ids:
            raise RemotionExportError(
                f"presentation event {event_id!r} references unknown scene: {scene_id!r}"
            )
        if scene_id not in scoped_scene_ids:
            continue
        event_payload = {
            "id": event_id,
            "sceneId": scene_id,
            "component": _required_text(item, "component"),
            "from": _required_non_negative_int(item, "from_frame"),
            "durationInFrames": _required_positive_int(item, "duration_in_frames"),
            "props": item.get("props", {}),
            "metadata": item.get("metadata", {}),
        }
        display = item.get("display")
        if isinstance(display, dict):
            event_payload["display"] = display
        child_timings = item.get("child_timings")
        if isinstance(child_timings, list):
            event_payload["childTimings"] = child_timings
        for key in ("variant", "placement", "weight"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                event_payload[key] = value
        events_by_scene[scene_id].append(event_payload)
    return events_by_scene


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


def _required_positive_int(data: dict[str, Any], key: str) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise RemotionExportError(f"{key} must be a positive integer")
    return value


def _required_non_negative_int(data: dict[str, Any], key: str) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise RemotionExportError(f"{key} must be a non-negative integer")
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


def _write_public_dir_sidecar(props_path: Path, public_dir: Path) -> None:
    sidecar = props_path.with_suffix(props_path.suffix + ".public-dir.txt")
    temporary = sidecar.with_suffix(sidecar.suffix + ".tmp")
    temporary.write_text(str(public_dir.resolve()) + "\n", encoding="utf-8")
    temporary.replace(sidecar)
