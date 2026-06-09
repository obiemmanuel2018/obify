from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from obify.core.assembler import assemble
from obify.core.manifest import load_manifest
from obify.core.models import Scene, SceneList
from obify.core.settings import Settings
from obify.core.timeline_compiler import timeline_from_scene_list
from obify.planning.development.agents import RoleAgentProvider
from obify.shorts.models import ShortCandidate, ShortScore, ShortsPlan, ShortsPlanResult, ShortsStrategy


DEFAULT_SHORT_COUNT = 3
DEFAULT_MAX_DURATION_SEC = 58.0
MIN_SHORT_DURATION_SEC = 15.0
IDEAL_MIN_DURATION_SEC = 20.0


class ShortsPlanningError(ValueError):
    pass


@dataclass(frozen=True)
class _SceneWindow:
    scene_id: str
    start_sec: float
    duration_sec: float
    hook_text: str
    has_voiceover: bool
    visual_count: int
    has_text_overlay: bool
    emphasis_score: int

    @property
    def end_sec(self) -> float:
        return round(self.start_sec + self.duration_sec, 6)


def plan_shorts(
    video_dir: Path,
    *,
    settings: Settings | None = None,
    count: int = DEFAULT_SHORT_COUNT,
    max_duration_sec: float = DEFAULT_MAX_DURATION_SEC,
    strategy: ShortsStrategy = "deterministic",
    ai_provider: RoleAgentProvider | None = None,
    stream_callback=None,
    force: bool = False,
) -> ShortsPlanResult:
    if count < 1:
        raise ShortsPlanningError("count must be at least 1")
    if max_duration_sec <= 0 or max_duration_sec > 60:
        raise ShortsPlanningError("max_duration_sec must be > 0 and <= 60")
    if strategy not in {"deterministic", "ai"}:
        raise ShortsPlanningError("strategy must be deterministic or ai")
    if strategy == "ai" and settings is None:
        raise ShortsPlanningError("AI shorts planning requires settings")
    if strategy == "ai" and ai_provider is None:
        raise ShortsPlanningError("AI shorts planning requires an agent provider")
    video_dir = Path(video_dir)
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        raise ShortsPlanningError(f"missing manifest.yaml at {manifest_path}")

    out_json = default_shorts_plan_path(video_dir)
    out_md = out_json.with_suffix(".md")
    if out_json.exists() and not force:
        raise ShortsPlanningError(f"shorts plan already exists: {out_json}")

    manifest = load_manifest(manifest_path)
    raw_manifest = _read_manifest_dict(manifest_path)
    scene_list = _try_assemble(video_dir, settings=settings)
    windows = (
        _windows_from_scene_list(scene_list)
        if scene_list is not None
        else _windows_from_manifest(raw_manifest)
    )
    if not windows:
        raise ShortsPlanningError("manifest has no scenes with usable duration hints")

    candidates = _rank_candidates(
        windows,
        source_slug=manifest.slug,
        max_duration_sec=max_duration_sec,
        count=max(count, min(len(windows) * 2, count + 6)) if strategy == "ai" else count,
    )
    if strategy == "ai":
        from obify.shorts.ai_strategy import enhance_candidates_with_ai

        assert settings is not None
        assert ai_provider is not None
        candidates = enhance_candidates_with_ai(
            video_dir=video_dir,
            settings=settings,
            provider=ai_provider,
            candidates=candidates,
            max_duration_sec=max_duration_sec,
            stream_callback=stream_callback,
        )[:count]
    plan = ShortsPlan(
        video_dir=video_dir,
        source_title=manifest.title,
        source_slug=manifest.slug,
        strategy=strategy,
        max_duration_sec=max_duration_sec,
        candidates=tuple(candidates),
    )
    _write_json(out_json, plan.to_dict())
    _write_markdown(out_md, plan)
    return ShortsPlanResult(plan=plan, json_path=out_json, markdown_path=out_md)


def default_shorts_plan_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "shorts" / "plan.json"


def load_shorts_plan(video_dir: Path) -> ShortsPlan:
    path = default_shorts_plan_path(video_dir)
    if not path.exists():
        raise ShortsPlanningError(f"missing shorts plan at {path}; run `obify shorts plan`")
    data = json.loads(path.read_text(encoding="utf-8"))
    candidates = tuple(
        ShortCandidate(
            id=str(item["id"]),
            source_video_slug=str(item["source_video_slug"]),
            source_scenes=tuple(str(scene) for scene in item["source_scenes"]),
            start_sec=float(item["start_sec"]),
            end_sec=float(item["end_sec"]),
            duration_sec=float(item["duration_sec"]),
            hook=str(item["hook"]),
            reason=str(item["reason"]),
            score=ShortScore(
                hook_strength=int(item["score"]["hook_strength"]),
                completeness=int(item["score"]["completeness"]),
                pacing=int(item["score"]["pacing"]),
                visual_quality=int(item["score"]["visual_quality"]),
                total=int(item["score"]["total"]),
            ),
            title=item.get("title"),
            title_options=tuple(str(title) for title in item.get("title_options") or [] if isinstance(title, str)),
            cut_notes=tuple(str(note) for note in item.get("cut_notes") or [] if isinstance(note, str)),
            ai_score=int(item["ai_score"]) if item.get("ai_score") is not None else None,
            ai_reason=item.get("ai_reason"),
            ai_hook=item.get("ai_hook"),
            start_adjustment_sec=float(item.get("start_adjustment_sec") or 0.0),
            end_adjustment_sec=float(item.get("end_adjustment_sec") or 0.0),
            selected=bool(item.get("selected", True)),
            metadata=dict(item.get("metadata") or {}),
        )
        for item in data.get("candidates", [])
    )
    return ShortsPlan(
        video_dir=Path(data.get("video_dir") or video_dir),
        source_title=str(data.get("source_title") or ""),
        source_slug=str(data.get("source_slug") or ""),
        strategy=data.get("strategy") or "deterministic",
        max_duration_sec=float(data.get("max_duration_sec") or DEFAULT_MAX_DURATION_SEC),
        candidates=candidates,
    )


def _try_assemble(video_dir: Path, *, settings: Settings | None) -> SceneList | None:
    try:
        scene_list = assemble(video_dir / "manifest.yaml", settings=settings)
        timeline_from_scene_list(scene_list)
        return scene_list
    except Exception:
        return None


def _windows_from_scene_list(scene_list: SceneList) -> list[_SceneWindow]:
    return [
        _SceneWindow(
            scene_id=scene.id,
            start_sec=scene.start_sec,
            duration_sec=scene.duration_sec,
            hook_text=_scene_hook_from_runtime(scene),
            has_voiceover=scene.voiceover_path is not None,
            visual_count=len(scene.visuals),
            has_text_overlay=bool(scene.text_overlays),
            emphasis_score=max(
                (_emphasis_value(clip.edit.emphasis) for clip in scene.visuals if clip.edit),
                default=1,
            ),
        )
        for scene in scene_list.scenes
    ]


def _windows_from_manifest(raw_manifest: dict[str, Any]) -> list[_SceneWindow]:
    cursor = 0.0
    intro = raw_manifest.get("intro")
    if isinstance(intro, dict):
        cursor += float(intro.get("duration_sec") or 0.0)
    windows: list[_SceneWindow] = []
    for scene in raw_manifest.get("scenes") or []:
        if not isinstance(scene, dict):
            continue
        duration = _scene_duration_hint(scene)
        if duration is None or duration <= 0:
            continue
        visuals = _scene_visuals(scene)
        windows.append(
            _SceneWindow(
                scene_id=str(scene.get("id") or f"scene-{len(windows) + 1:02d}"),
                start_sec=cursor,
                duration_sec=duration,
                hook_text=_scene_hook_from_manifest(scene),
                has_voiceover=scene.get("voiceover") is not None,
                visual_count=len(visuals),
                has_text_overlay=bool(scene.get("title_card") or scene.get("text_overlays")),
                emphasis_score=max((_visual_emphasis(v) for v in visuals), default=1),
            )
        )
        cursor += duration
    return windows


def _rank_candidates(
    windows: list[_SceneWindow],
    *,
    source_slug: str,
    max_duration_sec: float,
    count: int,
) -> list[ShortCandidate]:
    raw: list[ShortCandidate] = []
    max_group = min(4, len(windows))
    for index in range(len(windows)):
        duration = 0.0
        selected: list[_SceneWindow] = []
        for width in range(max_group):
            scene = windows[index + width] if index + width < len(windows) else None
            if scene is None:
                break
            duration += scene.duration_sec
            if duration > max_duration_sec:
                break
            selected.append(scene)
            if duration < MIN_SHORT_DURATION_SEC:
                continue
            score = _score_candidate(selected, duration)
            raw.append(
                ShortCandidate(
                    id="",
                    source_video_slug=source_slug,
                    source_scenes=tuple(scene.scene_id for scene in selected),
                    start_sec=round(selected[0].start_sec, 6),
                    end_sec=round(selected[-1].end_sec, 6),
                    duration_sec=round(duration, 6),
                    hook=_clean_hook(selected[0].hook_text) or _titleize_scene_id(selected[0].scene_id),
                    reason=_candidate_reason(selected, duration),
                    score=score,
                    title=_title_from_hook(selected[0].hook_text),
                    title_options=(),
                    cut_notes=(),
                    selected=True,
                    metadata={"scene_count": len(selected)},
                )
            )
    raw.sort(key=lambda item: (-item.score.total, abs(item.duration_sec - 35), item.start_sec))
    deduped: list[ShortCandidate] = []
    used_scene_sets: set[tuple[str, ...]] = set()
    for candidate in raw:
        if candidate.source_scenes in used_scene_sets:
            continue
        used_scene_sets.add(candidate.source_scenes)
        deduped.append(candidate)
        if len(deduped) >= count:
            break
    if not deduped:
        raise ShortsPlanningError(
            f"no candidate windows fit max duration {max_duration_sec:g}s"
        )
    return [
        ShortCandidate(
            id=f"short-{idx:02d}",
            source_video_slug=candidate.source_video_slug,
            source_scenes=candidate.source_scenes,
            start_sec=candidate.start_sec,
            end_sec=candidate.end_sec,
            duration_sec=candidate.duration_sec,
            hook=candidate.hook,
            reason=candidate.reason,
            score=candidate.score,
            title=candidate.title,
            title_options=candidate.title_options,
            cut_notes=candidate.cut_notes,
            ai_score=candidate.ai_score,
            ai_reason=candidate.ai_reason,
            ai_hook=candidate.ai_hook,
            start_adjustment_sec=candidate.start_adjustment_sec,
            end_adjustment_sec=candidate.end_adjustment_sec,
            selected=candidate.selected,
            metadata=candidate.metadata,
        )
        for idx, candidate in enumerate(deduped, start=1)
    ]


def _score_candidate(scenes: list[_SceneWindow], duration: float) -> ShortScore:
    first = scenes[0]
    hook_strength = 4
    if first.has_text_overlay:
        hook_strength += 2
    if _strong_hook_text(first.hook_text):
        hook_strength += 2
    if first.has_voiceover:
        hook_strength += 1
    completeness = 4 + min(3, len(scenes)) + (2 if duration >= IDEAL_MIN_DURATION_SEC else 0)
    pacing = 10 - min(5, int(abs(duration - 35) / 6))
    visual_quality = min(10, 4 + sum(scene.visual_count for scene in scenes) + max(s.emphasis_score for s in scenes))
    hook_strength = min(10, hook_strength)
    completeness = min(10, completeness)
    pacing = max(1, min(10, pacing))
    total = hook_strength * 3 + completeness * 2 + pacing * 2 + visual_quality
    return ShortScore(
        hook_strength=hook_strength,
        completeness=completeness,
        pacing=pacing,
        visual_quality=visual_quality,
        total=total,
    )


def _candidate_reason(scenes: list[_SceneWindow], duration: float) -> str:
    if len(scenes) == 1:
        return f"Single focused scene with a {duration:g}s standalone beat."
    return f"{len(scenes)} adjacent scenes form a {duration:g}s micro-story."


def _scene_duration_hint(scene: dict[str, Any]) -> float | None:
    if scene.get("duration_sec") is not None:
        return float(scene["duration_sec"])
    visuals = _scene_visuals(scene)
    durations = [visual.get("duration_sec", visual.get("duration")) for visual in visuals]
    if durations and all(value is not None for value in durations):
        return float(sum(float(value) for value in durations))
    return None


def _scene_visuals(scene: dict[str, Any]) -> list[dict[str, Any]]:
    visuals = scene.get("visuals")
    if isinstance(visuals, list):
        return [item for item in visuals if isinstance(item, dict)]
    visual = scene.get("visual")
    return [visual] if isinstance(visual, dict) else []


def _scene_hook_from_runtime(scene: Scene) -> str:
    title = next((item.text for item in scene.text_overlays if item.kind == "title"), None)
    caption = next((item.text for item in scene.text_overlays if item.kind == "caption"), None)
    return title or caption or scene.id


def _scene_hook_from_manifest(scene: dict[str, Any]) -> str:
    title = scene.get("title_card")
    if isinstance(title, str):
        return title
    if isinstance(title, dict) and isinstance(title.get("text"), str):
        return title["text"]
    overlays = scene.get("text_overlays")
    if isinstance(overlays, list):
        for overlay in overlays:
            if isinstance(overlay, dict) and isinstance(overlay.get("text"), str):
                return overlay["text"]
    presentation = scene.get("presentation")
    if isinstance(presentation, dict):
        for key in ("headline", "supporting_line", "highlight"):
            value = presentation.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return str(scene.get("id") or "")


def _visual_emphasis(visual: dict[str, Any]) -> int:
    edit = visual.get("edit")
    if not isinstance(edit, dict):
        return 1
    return _emphasis_value(str(edit.get("emphasis") or "medium"))


def _emphasis_value(value: str) -> int:
    return {"low": 0, "medium": 1, "high": 3}.get(value, 1)


def _strong_hook_text(text: str) -> bool:
    lowered = text.lower()
    words = re.findall(r"[a-z0-9']+", lowered)
    strong = {"why", "how", "secret", "changed", "never", "first", "last", "truth", "but"}
    return "?" in text or any(word in strong for word in words) or len(words) >= 5


def _clean_hook(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text[:110].rstrip()


def _title_from_hook(text: str) -> str | None:
    hook = _clean_hook(text)
    if not hook:
        return None
    return hook if len(hook) <= 70 else f"{hook[:67].rstrip()}..."


def _titleize_scene_id(scene_id: str) -> str:
    return scene_id.replace("_", " ").replace("-", " ").title()


def _read_manifest_dict(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ShortsPlanningError(f"manifest must be a YAML mapping: {path}")
    return data


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_markdown(path: Path, plan: ShortsPlan) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# Shorts Plan: {plan.source_title}",
        "",
        f"- source slug: `{plan.source_slug}`",
        f"- strategy: `{plan.strategy}`",
        f"- max duration: `{plan.max_duration_sec:g}s`",
        "",
        "| short | duration | scenes | score | hook | reason |",
        "| --- | ---: | --- | ---: | --- | --- |",
    ]
    for candidate in plan.candidates:
        scenes = ", ".join(f"`{scene}`" for scene in candidate.source_scenes)
        hook = candidate.hook.replace("|", "\\|")
        reason = candidate.reason.replace("|", "\\|")
        score = candidate.ai_score if candidate.ai_score is not None else candidate.score.total
        lines.append(
            f"| `{candidate.id}` | {candidate.duration_sec:g}s | {scenes} | "
            f"{score} | {hook} | {reason} |"
        )
        if candidate.title_options:
            lines.extend(["", f"### {candidate.id} Title Options", ""])
            lines.extend(f"- {title}" for title in candidate.title_options)
        if candidate.cut_notes:
            lines.extend(["", f"### {candidate.id} Cut Notes", ""])
            lines.extend(f"- {note}" for note in candidate.cut_notes)
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
