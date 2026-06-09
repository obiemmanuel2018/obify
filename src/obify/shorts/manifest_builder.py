from __future__ import annotations

import copy
import hashlib
import shutil
from pathlib import Path
from typing import Any

import yaml

from obify.core.asset_resolver import resolve_asset
from obify.core.hashing import file_sha256
from obify.core.manifest import load_manifest
from obify.core.run_context import utc_now_iso
from obify.shorts.models import ShortCandidate, ShortManifestResult, ShortsCompileResult
from obify.shorts.planner import ShortsPlanningError, default_shorts_plan_path, load_shorts_plan


SHORTS_ROOT = "shorts"
SHORT_RESOLUTION = "1080x1920"

_ASSET_KEYS = {
    "path",
    "output",
    "source",
    "voiceover",
    "visual",
}


class ShortsCompileError(ValueError):
    pass


def compile_shorts(
    video_dir: Path,
    *,
    selected: list[str] | None = None,
    force: bool = False,
) -> ShortsCompileResult:
    video_dir = Path(video_dir)
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        raise ShortsCompileError(f"missing manifest.yaml at {manifest_path}")
    try:
        plan = load_shorts_plan(video_dir)
    except ShortsPlanningError as exc:
        raise ShortsCompileError(str(exc)) from exc

    selected_ids = set(selected or [])
    candidates = [
        candidate
        for candidate in plan.candidates
        if candidate.selected and (not selected_ids or candidate.id in selected_ids)
    ]
    if selected_ids:
        found = {candidate.id for candidate in candidates}
        missing = sorted(selected_ids - found)
        if missing:
            raise ShortsCompileError(f"unknown selected short id(s): {', '.join(missing)}")
    if not candidates:
        raise ShortsCompileError("no selected shorts to compile")

    source_manifest = _read_manifest_dict(manifest_path)
    outputs = tuple(
        _compile_one(video_dir, source_manifest, candidate, force=force)
        for candidate in candidates
    )
    return ShortsCompileResult(video_dir=video_dir, outputs=outputs)


def short_dir(video_dir: Path, short_id: str) -> Path:
    return Path(video_dir) / SHORTS_ROOT / short_id


def _compile_one(
    video_dir: Path,
    source_manifest: dict[str, Any],
    candidate: ShortCandidate,
    *,
    force: bool,
) -> ShortManifestResult:
    target_dir = short_dir(video_dir, candidate.id)
    manifest_path = target_dir / "manifest.yaml"
    if manifest_path.exists() and not force:
        raise ShortsCompileError(f"short manifest already exists: {manifest_path}")
    target_dir.mkdir(parents=True, exist_ok=True)

    selected_scenes = _selected_scenes(source_manifest, candidate)
    if not selected_scenes:
        raise ShortsCompileError(f"{candidate.id}: no matching source scenes")

    plan_hash = file_sha256(default_shorts_plan_path(video_dir)) or _candidate_hash(candidate)
    derived = _base_manifest(source_manifest, candidate, plan_hash=plan_hash)
    derived["scenes"] = copy.deepcopy(selected_scenes)
    _normalize_short_scenes(derived["scenes"], candidate)
    derived["audio"] = _audio_for_candidate(source_manifest.get("audio"), candidate)
    _drop_intro_outro(derived)

    copied: list[Path] = []
    derived = _rewrite_asset_refs(
        derived,
        source_base=video_dir,
        target_dir=target_dir,
        copied=copied,
    )
    _write_yaml(manifest_path, derived)
    load_manifest(manifest_path)
    return ShortManifestResult(
        candidate=candidate,
        short_dir=target_dir,
        manifest_path=manifest_path,
        copied_assets=tuple(copied),
    )


def _base_manifest(
    source: dict[str, Any],
    candidate: ShortCandidate,
    *,
    plan_hash: str,
) -> dict[str, Any]:
    output = dict(source.get("output") or {})
    output.update(
        {
            "resolution": SHORT_RESOLUTION,
            "format": output.get("format") or "mp4",
            "codec": output.get("codec") or "h264",
            "framerate": output.get("framerate") or 30,
            "style": "shorts",
            "transition_dur_sec": min(float(output.get("transition_dur_sec", 0.3)), 0.25),
        }
    )
    return {
        "version": 1,
        "title": f"{source.get('title') or source.get('slug') or 'Video'} - {candidate.id}",
        "slug": f"{source.get('slug') or 'video'}-{candidate.id}",
        "output": output,
        "provenance": {
            "source_plan": _relative_source_plan(),
            "plan_hash": plan_hash,
            "compiled_at": utc_now_iso(),
            "planner_mode": "shorts",
        },
        "generation": copy.deepcopy(source.get("generation") or {}),
    }


def _relative_source_plan() -> str:
    return "../../cache/shorts/plan.json"


def _candidate_hash(candidate: ShortCandidate) -> str:
    raw = "|".join([candidate.id, *candidate.source_scenes, str(candidate.start_sec), str(candidate.end_sec)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _selected_scenes(source: dict[str, Any], candidate: ShortCandidate) -> list[dict[str, Any]]:
    wanted = set(candidate.source_scenes)
    return [
        scene
        for scene in source.get("scenes") or []
        if isinstance(scene, dict) and str(scene.get("id")) in wanted
    ]


def _normalize_short_scenes(scenes: list[dict[str, Any]], candidate: ShortCandidate) -> None:
    for index, scene in enumerate(scenes):
        scene["transition_in"] = "cut" if index == 0 else scene.get("transition_in") or "cut"
        scene["duration_sec"] = _duration_hint(scene)
        if index == 0:
            scene["title_card"] = {
                "text": candidate.hook,
                "start_sec": 0.0,
                "duration_sec": min(3.0, max(1.2, float(scene["duration_sec"]) / 3)),
                "kind": "title",
                "position": "center",
            }
        overlays = scene.get("text_overlays")
        if not isinstance(overlays, list):
            overlays = []
        if not any(isinstance(item, dict) and item.get("kind") == "caption" for item in overlays):
            overlays.append(
                {
                    "text": candidate.hook,
                    "start_sec": 0.4 if index == 0 else 0.0,
                    "duration_sec": min(4.0, max(1.5, float(scene["duration_sec"]) / 2)),
                    "kind": "caption",
                    "position": "lower",
                }
            )
        scene["text_overlays"] = overlays


def _duration_hint(scene: dict[str, Any]) -> float:
    if scene.get("duration_sec") is not None:
        return float(scene["duration_sec"])
    visuals = scene.get("visuals")
    if not isinstance(visuals, list):
        visual = scene.get("visual")
        visuals = [visual] if isinstance(visual, dict) else []
    durations = [
        visual.get("duration_sec", visual.get("duration"))
        for visual in visuals
        if isinstance(visual, dict)
    ]
    if durations and all(value is not None for value in durations):
        return float(sum(float(value) for value in durations))
    return 6.0


def _audio_for_candidate(raw_audio: Any, candidate: ShortCandidate) -> dict[str, Any]:
    if not isinstance(raw_audio, dict):
        return {"music": [], "sound_effects": [], "ambience": [], "voiceover_gain_db": 0.0}
    scene_ids = set(candidate.source_scenes)
    audio = {
        "voiceover_gain_db": raw_audio.get("voiceover_gain_db", 0.0),
        "voiceover_cleanup": copy.deepcopy(raw_audio.get("voiceover_cleanup", {"enabled": False})),
        "music": [],
        "sound_effects": [],
        "ambience": [],
    }
    for cue in _as_list(raw_audio.get("music")):
        if _music_applies(cue, scene_ids):
            audio["music"].append(copy.deepcopy(cue))
    for cue in _as_list(raw_audio.get("sound_effects") or raw_audio.get("sfx")):
        if _clip_cue_applies(cue, scene_ids):
            audio["sound_effects"].append(copy.deepcopy(cue))
    for cue in _as_list(raw_audio.get("ambience")):
        if _scene_cue_applies(cue, scene_ids):
            audio["ambience"].append(copy.deepcopy(cue))
    return audio


def _music_applies(cue: dict[str, Any], scene_ids: set[str]) -> bool:
    if cue.get("role") == "bed":
        return True
    return _scene_cue_applies(cue, scene_ids)


def _scene_cue_applies(cue: dict[str, Any], scene_ids: set[str]) -> bool:
    start = cue.get("start_scene_id")
    end = cue.get("end_scene_id")
    if start is None and end is None:
        return True
    return start in scene_ids or end in scene_ids


def _clip_cue_applies(cue: dict[str, Any], scene_ids: set[str]) -> bool:
    clip_ids = [cue.get("start_clip_id"), cue.get("end_clip_id")]
    if not any(clip_ids):
        return True
    return any(any(str(clip).startswith(scene_id) for scene_id in scene_ids) for clip in clip_ids if clip)


def _as_list(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _drop_intro_outro(manifest: dict[str, Any]) -> None:
    manifest.pop("intro", None)
    manifest.pop("outro", None)


def _rewrite_asset_refs(
    value: Any,
    *,
    source_base: Path,
    target_dir: Path,
    copied: list[Path],
    key: str | None = None,
) -> Any:
    if isinstance(value, dict):
        return {
            item_key: _rewrite_asset_refs(
                item_value,
                source_base=source_base,
                target_dir=target_dir,
                copied=copied,
                key=item_key,
            )
            for item_key, item_value in value.items()
        }
    if isinstance(value, list):
        return [
            _rewrite_asset_refs(item, source_base=source_base, target_dir=target_dir, copied=copied)
            for item in value
        ]
    if key in _ASSET_KEYS and isinstance(value, str):
        rewritten = _copy_asset_ref(value, source_base=source_base, target_dir=target_dir)
        if rewritten.copied_path is not None:
            copied.append(rewritten.copied_path)
        return rewritten.ref
    return value


class _CopiedRef:
    def __init__(self, ref: str, copied_path: Path | None):
        self.ref = ref
        self.copied_path = copied_path


def _copy_asset_ref(ref: str, *, source_base: Path, target_dir: Path) -> _CopiedRef:
    if _looks_external(ref):
        return _CopiedRef(ref, None)
    try:
        source = resolve_asset(ref, base=source_base, allowed_base=_source_asset_root(source_base))
    except Exception:
        return _CopiedRef(ref, None)
    if not source.exists() or not source.is_file():
        return _CopiedRef(ref, None)
    relative = _safe_asset_relative(source, source_base)
    destination = target_dir / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists() or file_sha256(destination) != file_sha256(source):
        shutil.copy2(source, destination)
    return _CopiedRef(relative.as_posix(), destination)


def _source_asset_root(source_base: Path) -> Path:
    if source_base.parent.name == "videos":
        return source_base.parent.parent
    return source_base


def _safe_asset_relative(source: Path, source_base: Path) -> Path:
    root = _source_asset_root(source_base).resolve()
    try:
        rel = source.resolve().relative_to(root)
    except ValueError:
        rel = Path("assets") / "copied" / source.name
    if rel.parts and rel.parts[0] == "videos":
        rel = Path("assets") / "copied" / Path(*rel.parts[2:])
    if not rel.parts or rel.parts[0] != "assets":
        rel = Path("assets") / "copied" / rel
    return rel


def _looks_external(ref: str) -> bool:
    lowered = ref.lower()
    return lowered.startswith(("http://", "https://", "s3://", "gs://", "public:"))


def _read_manifest_dict(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ShortsCompileError(f"manifest must be a YAML mapping: {path}")
    return data


def _write_yaml(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=False), encoding="utf-8")
