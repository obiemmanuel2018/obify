from __future__ import annotations

import json
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any, Callable

from obify.core.assembler import assemble
from obify.core.manifest import (
    GeneratedMotionVisualClipSpec,
    GeneratedStillVisualClipSpec,
    MotionVisualClipSpec,
    StillVisualClipSpec,
    load_manifest,
)
from obify.core.settings import Settings
from obify.presentation import (
    EpisodeTreatment,
    PresentationEventIntent,
    PresentationEventTrigger,
    PresentationIntent,
    PresentationPlan,
    PresentationQAReport,
    PresentationVariationReport,
    ResolvedPresentationEvent,
    ResolvedScenePresentation,
    ScenePresentationEventIntent,
    ScenePresentationIntent,
    check_presentation_quality,
    compile_presentation_plan,
    evaluate_presentation_variation,
    load_builtin_catalog,
    load_presentation_history,
    resolve_presentation_events,
    write_presentation_history,
    write_presentation_artifacts,
)
from obify.presentation.review import (
    PresentationReviewStatus,
    inspect_presentation_review,
)
from obify.presentation.validation import validate_intent_against_catalog
from obify.generation.timing import load_voiceover_alignment_cache
from obify.renderers.remotion.exporter import export_remotion_props, remotion_public_dir
from obify.renderers.remotion.renderer import RemotionRenderer
from obify.services.projects import resolve_video_path

StatusCallback = Callable[[str], None]
SYNTHETIC_PRESENTATION_SCENES = {
    "channel_announcement": ScenePresentationIntent(
        scene_id="channel_announcement",
        pattern="full_frame_visual",
        intensity="restrained",
        purpose="Use the configured channel ident as a restrained opening treatment.",
    ),
}


@dataclass(frozen=True)
class PresentationPreparationResult:
    video_dir: Path
    intent: PresentationIntent
    plan: PresentationPlan
    qa: PresentationQAReport
    variation: PresentationVariationReport
    artifact_paths: tuple[Path, ...]


@dataclass(frozen=True)
class PresentationPreviewResult:
    video_dir: Path
    props_path: Path
    preview_path: Path
    frame: int


@dataclass(frozen=True)
class PresentationReviewBundleResult:
    video_dir: Path
    preparation: PresentationPreparationResult
    props_path: Path
    preview_paths: tuple[Path, ...]
    contact_sheet_path: Path
    review: PresentationReviewStatus


def prepare_presentation(
    video_dir: Path,
    *,
    settings: Settings,
) -> PresentationPreparationResult:
    video_dir = resolve_video_path(video_dir, settings)
    manifest = load_manifest(video_dir / "manifest.yaml")
    manifest_scene_ids = tuple(scene.id for scene in manifest.scenes)
    intent = _load_presentation_intent(video_dir, manifest_scene_ids)
    intent = _with_synthetic_scene_intents(intent, manifest_scene_ids)
    _validate_scene_assignments(intent, manifest_scene_ids)
    catalog = load_builtin_catalog(intent.treatment.template_family)
    validate_intent_against_catalog(intent, catalog)
    history = load_presentation_history(presentation_history_path(video_dir))
    intents_by_scene = {scene.scene_id: scene for scene in intent.scenes}
    plan = compile_presentation_plan(
        intent,
        catalog,
        scene_assets={
            scene.id: _scene_asset_kinds(
                scene,
                presentation_scene=intents_by_scene.get(scene.id),
            )
            for scene in manifest.scenes
        },
        history=history,
        seed=manifest.slug,
    )
    event_intents = intent.event_intents()
    if event_intents:
        scene_list = assemble(video_dir / "manifest.yaml", settings=settings)
        plan = _with_resolved_events(
            plan,
            events=resolve_presentation_events(
                event_intents,
                scene_list,
                load_voiceover_alignment_cache(video_dir),
            ),
        )
    qa = check_presentation_quality(
        plan,
        catalog,
        scene_ids=(scene.id for scene in manifest.scenes),
    )
    if not qa.ok:
        raise ValueError(qa.summary())
    variation = evaluate_presentation_variation(plan, history, episode_id=manifest.slug)
    paths = write_presentation_artifacts(
        video_dir / "cache" / "presentation",
        intent=intent,
        plan=plan,
        qa=qa,
    )
    variation_path = video_dir / "cache" / "presentation" / "variation.json"
    _write_json(variation_path, variation.to_dict())
    review_sheet_path = video_dir / "cache" / "presentation" / "review.html"
    _write_review_sheet(review_sheet_path, plan=plan, variation=variation, history=history)
    return PresentationPreparationResult(
        video_dir=video_dir,
        intent=intent,
        plan=plan,
        qa=qa,
        variation=variation,
        artifact_paths=(*paths, variation_path, review_sheet_path),
    )


def render_presentation_preview(
    video_dir: Path,
    *,
    settings: Settings,
    frame: int = 0,
    output_path: Path | None = None,
    status_cb: StatusCallback | None = None,
) -> PresentationPreviewResult:
    if frame < 0:
        raise ValueError("preview frame must be >= 0")
    _emit_status(status_cb, "preparing presentation plan")
    prepared = prepare_presentation(video_dir, settings=settings)
    _emit_status(status_cb, "assembling manifest timeline")
    scene_list = assemble(prepared.video_dir / "manifest.yaml", settings=settings)
    _emit_status(status_cb, "exporting Remotion props")
    public_dir = remotion_public_dir(prepared.video_dir, scene_list)
    props_path = export_remotion_props(prepared.video_dir, scene_list, public_dir=public_dir)
    preview_path = output_path or (
        prepared.video_dir
        / "cache"
        / "presentation"
        / "previews"
        / f"frame-{frame:06d}.png"
    )
    if not preview_path.is_absolute():
        preview_path = prepared.video_dir / preview_path
    _emit_status(status_cb, f"rendering preview frame {frame}")
    RemotionRenderer(
        workspace=settings.remotion.workspace,
        composition=settings.remotion.composition,
        concurrency=settings.remotion.concurrency,
    ).render_preview_still(
        props_path,
        preview_path,
        public_dir=public_dir,
        frame=frame,
    )
    return PresentationPreviewResult(
        video_dir=prepared.video_dir,
        props_path=props_path,
        preview_path=preview_path,
        frame=frame,
    )


def review_presentation(
    video_dir: Path,
    *,
    settings: Settings,
    frames: tuple[int, ...] | None = None,
    status_cb: StatusCallback | None = None,
) -> PresentationReviewBundleResult:
    _emit_status(status_cb, "preparing presentation plan")
    prepared = prepare_presentation(video_dir, settings=settings)
    _emit_status(status_cb, "assembling manifest timeline")
    scene_list = assemble(prepared.video_dir / "manifest.yaml", settings=settings)
    _emit_status(status_cb, "exporting Remotion props")
    public_dir = remotion_public_dir(prepared.video_dir, scene_list)
    props_path = export_remotion_props(prepared.video_dir, scene_list, public_dir=public_dir)
    selected_frames = _review_frames(
        frames,
        duration_in_frames=max(1, round(scene_list.total_duration_sec * scene_list.output.framerate)),
    )
    _emit_status(
        status_cb,
        f"rendering {len(selected_frames)} preview frame(s): "
        + ", ".join(str(frame) for frame in selected_frames),
    )
    renderer = RemotionRenderer(
        workspace=settings.remotion.workspace,
        composition=settings.remotion.composition,
        concurrency=settings.remotion.concurrency,
    )
    preview_paths: list[Path] = []
    preview_dir = prepared.video_dir / "cache" / "presentation" / "previews"
    for index, frame in enumerate(selected_frames, start=1):
        preview_path = preview_dir / f"frame-{frame:06d}.png"
        _emit_status(
            status_cb,
            f"rendering preview frame {index}/{len(selected_frames)} (frame {frame})",
        )
        renderer.render_preview_still(
            props_path,
            preview_path,
            public_dir=public_dir,
            frame=frame,
        )
        preview_paths.append(preview_path)
    contact_sheet_path = prepared.video_dir / "cache" / "presentation" / "contact-sheet.html"
    _emit_status(status_cb, "writing presentation contact sheet")
    _write_contact_sheet(
        contact_sheet_path,
        preview_paths=tuple(preview_paths),
        preparation=prepared,
    )
    plan = _plan_from_file(prepared.video_dir / "cache" / "presentation" / "plan.json")
    history_path = presentation_history_path(prepared.video_dir)
    history = load_presentation_history(history_path).with_plan(prepared.video_dir.name, plan)
    write_presentation_history(history, history_path)
    _emit_status(status_cb, "checking presentation plan status")
    return PresentationReviewBundleResult(
        video_dir=prepared.video_dir,
        preparation=prepared,
        props_path=props_path,
        preview_paths=tuple(preview_paths),
        contact_sheet_path=contact_sheet_path,
        review=inspect_presentation_review(prepared.video_dir),
    )


def inspect_presentation_status(
    video_dir: Path,
    *,
    settings: Settings,
) -> PresentationReviewStatus:
    return inspect_presentation_review(resolve_video_path(video_dir, settings))


def _load_presentation_intent(
    video_dir: Path,
    scene_ids: tuple[str, ...],
) -> PresentationIntent:
    artifact_path = video_dir / "cache" / "development" / "04-presentation-director.json"
    if not artifact_path.exists():
        return _default_intent(scene_ids)
    try:
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        data = artifact["data"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"invalid presentation director artifact: {artifact_path}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"invalid presentation director artifact: {artifact_path}")
    return _intent_from_data({key: value for key, value in data.items() if key != "cache_version"})


def presentation_history_path(video_dir: Path) -> Path:
    video_dir = Path(video_dir)
    if video_dir.parent.name == "videos":
        return video_dir.parent.parent / "cache" / "presentation" / "history.json"
    return video_dir / "cache" / "presentation" / "history.json"


def _default_intent(scene_ids: tuple[str, ...]) -> PresentationIntent:
    return PresentationIntent(
        version=1,
        treatment=EpisodeTreatment(
            template_family="documentary",
            style_pack="documentary_editorial",
            mood="restrained editorial",
            visual_rhythm="measured build",
        ),
        scenes=tuple(
            ScenePresentationIntent(
                scene_id=scene_id,
                pattern="full_frame_visual",
                purpose="Use the default immersive documentary treatment.",
            )
            for scene_id in scene_ids
        ),
        events=(),
        metadata={"source": "deterministic_fallback"},
    )


def _intent_from_data(data: dict[str, Any]) -> PresentationIntent:
    treatment = data.get("treatment")
    scenes = data.get("scenes")
    if not isinstance(treatment, dict) or not isinstance(scenes, list):
        raise ValueError("presentation director artifact must contain treatment and scenes")
    events = data.get("events", [])
    if not isinstance(events, list):
        raise ValueError("presentation director artifact events must be a list")
    return PresentationIntent(
        version=data.get("version", 1),
        treatment=EpisodeTreatment(
            template_family=_required_text(treatment, "template_family"),
            style_pack=_required_text(treatment, "style_pack"),
            mood=_optional_text(treatment, "mood"),
            visual_rhythm=_optional_text(treatment, "visual_rhythm"),
            motif=_optional_text(treatment, "motif"),
        ),
        scenes=tuple(_scene_intent(item) for item in scenes),
        events=tuple(_event_intent(item) for item in events),
        metadata={"source": "development_pipeline"},
    )


def _scene_intent(data: Any) -> ScenePresentationIntent:
    if not isinstance(data, dict):
        raise ValueError("presentation director scene assignment must be an object")
    props = data.get("props", {})
    if not isinstance(props, dict):
        raise ValueError("presentation director scene props must be an object")
    events = data.get("events", [])
    if not isinstance(events, list):
        raise ValueError("presentation director scene events must be a list")
    return ScenePresentationIntent(
        scene_id=_required_text(data, "scene_id"),
        pattern=_required_text(data, "pattern"),
        implementation=_optional_text(data, "implementation"),
        intensity=data.get("intensity", "medium"),
        purpose=_optional_text(data, "purpose"),
        props=props,
        events=tuple(_scene_event_intent(item) for item in events),
    )


def _scene_event_intent(data: Any) -> ScenePresentationEventIntent:
    if not isinstance(data, dict):
        raise ValueError("presentation director scene event must be an object")
    props = data.get("props", {})
    if not isinstance(props, dict):
        raise ValueError("presentation director scene event props must be an object")
    metadata = data.get("metadata", {})
    if not isinstance(metadata, dict):
        raise ValueError("presentation director scene event metadata must be an object")
    return ScenePresentationEventIntent(
        id=_required_text(data, "id"),
        component=_required_text(data, "component"),
        anchor=_required_text(data, "anchor"),
        variant=_optional_text(data, "variant"),
        placement=_optional_text(data, "placement"),
        weight=_optional_text(data, "weight"),
        duration_sec=_optional_number(data, "duration_sec"),
        props=props,
        metadata=metadata,
    )


def _event_intent(data: Any) -> PresentationEventIntent:
    if not isinstance(data, dict):
        raise ValueError("presentation director event assignment must be an object")
    trigger = data.get("trigger")
    anchor = data.get("anchor")
    if trigger is None and isinstance(anchor, str):
        trigger = {"kind": "phrase", "phrase": anchor}
    if not isinstance(trigger, dict):
        raise ValueError("presentation director event trigger must be an object")
    props = data.get("props", {})
    if not isinstance(props, dict):
        raise ValueError("presentation director event props must be an object")
    metadata = data.get("metadata", {})
    if not isinstance(metadata, dict):
        raise ValueError("presentation director event metadata must be an object")
    return PresentationEventIntent(
        id=_required_text(data, "id"),
        scene_id=_required_text(data, "scene_id"),
        component=_required_text(data, "component"),
        trigger=_event_trigger(trigger),
        variant=_optional_text(data, "variant"),
        placement=_optional_text(data, "placement"),
        weight=_optional_text(data, "weight"),
        duration_sec=_optional_number(data, "duration_sec"),
        props=props,
        metadata=metadata,
    )


def _event_trigger(data: dict[str, Any]) -> PresentationEventTrigger:
    return PresentationEventTrigger(
        kind=_required_text(data, "kind"),
        phrase=_optional_text(data, "phrase"),
        start_sec=_optional_number(data, "start_sec"),
        sentence_index=_optional_int(data, "sentence_index"),
        word_start=_optional_int(data, "word_start"),
        word_end=_optional_int(data, "word_end"),
        clip_id=_optional_text(data, "clip_id"),
        clip_index=_optional_int(data, "clip_index"),
    )


def _with_resolved_events(
    plan: PresentationPlan,
    *,
    events: tuple[ResolvedPresentationEvent, ...],
) -> PresentationPlan:
    return PresentationPlan(
        version=plan.version,
        template_family=plan.template_family,
        style_pack=plan.style_pack,
        seed=plan.seed,
        scenes=plan.scenes,
        events=events,
        metadata=plan.metadata,
    )


def _plan_from_file(path: Path) -> PresentationPlan:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid presentation plan: {path}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"invalid presentation plan: {path}")
    scenes = data.get("scenes")
    if not isinstance(scenes, list):
        raise ValueError(f"invalid presentation plan: {path}")
    events = data.get("events", [])
    if not isinstance(events, list):
        raise ValueError(f"invalid presentation plan: {path}")
    return PresentationPlan(
        version=data.get("version", 1),
        template_family=_required_text(data, "template_family"),
        style_pack=_required_text(data, "style_pack"),
        seed=_required_text(data, "seed"),
        scenes=tuple(_resolved_scene_from_data(scene, path=path) for scene in scenes),
        events=tuple(_resolved_event_from_data(event, path=path) for event in events),
        metadata=data.get("metadata", {}) if isinstance(data.get("metadata", {}), dict) else {},
    )


def _resolved_scene_from_data(data: Any, *, path: Path) -> ResolvedScenePresentation:
    if not isinstance(data, dict):
        raise ValueError(f"invalid presentation plan: {path}")
    return ResolvedScenePresentation(
        scene_id=_required_text(data, "scene_id"),
        pattern=_required_text(data, "pattern"),
        variant=_required_text(data, "variant"),
        implementation=_optional_text(data, "implementation") or "custom",
        intensity=data.get("intensity", "medium"),
        props=data.get("props", {}) if isinstance(data.get("props", {}), dict) else {},
        metadata=data.get("metadata", {}) if isinstance(data.get("metadata", {}), dict) else {},
    )


def _resolved_event_from_data(data: Any, *, path: Path) -> ResolvedPresentationEvent:
    if not isinstance(data, dict):
        raise ValueError(f"invalid presentation plan: {path}")
    return ResolvedPresentationEvent(
        id=_required_text(data, "id"),
        scene_id=_required_text(data, "scene_id"),
        component=_required_text(data, "component"),
        from_frame=_required_int(data, "from_frame", path=path, minimum=0),
        duration_in_frames=_required_int(data, "duration_in_frames", path=path, minimum=1),
        variant=_optional_text(data, "variant"),
        placement=_optional_text(data, "placement"),
        weight=_optional_text(data, "weight"),
        props=data.get("props", {}) if isinstance(data.get("props", {}), dict) else {},
        metadata=data.get("metadata", {}) if isinstance(data.get("metadata", {}), dict) else {},
    )


def _scene_asset_kinds(
    scene,
    *,
    presentation_scene: ScenePresentationIntent | None = None,
) -> set[str]:
    kinds: set[str] = set()
    if scene.still is not None:
        kinds.add("still")
    for visual in scene.visuals:
        if isinstance(visual, (StillVisualClipSpec, GeneratedStillVisualClipSpec)):
            kinds.add("still")
        if isinstance(visual, (MotionVisualClipSpec, GeneratedMotionVisualClipSpec)):
            kinds.update({"motion", "video"})
    if scene.title_card is not None:
        kinds.add("title")
    if scene.text_overlays:
        kinds.add("caption")
    props = presentation_scene.props if presentation_scene is not None else {}
    if _has_semantic_prop(props, "quote"):
        kinds.add("quote")
    if _has_semantic_prop(props, "date"):
        kinds.add("date")
    if _has_semantic_prop(props, "location") or _has_semantic_prop(props, "map"):
        kinds.add("map")
    if any(_has_semantic_prop(props, key) for key in ("title", "chapter", "name", "source")):
        kinds.add("title")
    if any(_has_semantic_prop(props, key) for key in ("caption", "context", "body", "label")):
        kinds.add("caption")
    return kinds


def _has_semantic_prop(props: dict[str, Any], key: str) -> bool:
    value = props.get(key)
    return isinstance(value, str) and bool(value.strip())


def _validate_scene_assignments(
    intent: PresentationIntent,
    expected_scene_ids: tuple[str, ...],
) -> None:
    actual = {scene.scene_id for scene in intent.scenes}
    expected = set(expected_scene_ids)
    if actual != expected:
        missing = sorted(expected - actual)
        unknown = sorted(actual - expected)
        details = []
        if missing:
            details.append(f"missing: {', '.join(missing)}")
        if unknown:
            details.append(f"unknown: {', '.join(unknown)}")
        raise ValueError(f"presentation scene assignments do not match manifest ({'; '.join(details)})")


def _with_synthetic_scene_intents(
    intent: PresentationIntent,
    manifest_scene_ids: tuple[str, ...],
) -> PresentationIntent:
    by_scene = {scene.scene_id: scene for scene in intent.scenes}
    missing = set(manifest_scene_ids) - set(by_scene)
    unsupported = sorted(missing - set(SYNTHETIC_PRESENTATION_SCENES))
    if unsupported:
        return intent
    added = sorted(missing)
    if not added:
        return intent
    by_scene.update(
        {
            scene_id: SYNTHETIC_PRESENTATION_SCENES[scene_id]
            for scene_id in added
        }
    )
    return PresentationIntent(
        version=intent.version,
        treatment=intent.treatment,
        scenes=tuple(by_scene[scene_id] for scene_id in manifest_scene_ids),
        events=intent.events,
        metadata={
            **intent.metadata,
            "synthetic_scene_defaults": added,
        },
    )


def _required_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    return value.strip()


def _optional_text(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string or null")
    return value.strip()


def _optional_number(data: dict[str, Any], key: str) -> float | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{key} must be a number or null")
    return float(value)


def _optional_int(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{key} must be an integer or null")
    return value


def _required_int(data: dict[str, Any], key: str, *, path: Path, minimum: int) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ValueError(f"invalid presentation plan {path}: {key} must be >= {minimum}")
    return value


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _write_review_sheet(
    path: Path,
    *,
    plan: PresentationPlan,
    variation: PresentationVariationReport,
    history,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    scenes = "\n".join(
        (
            "<div class=\"scene\">"
            f"<strong>{escape(scene.scene_id)}</strong>"
            f"<span>{escape(scene.pattern)} / {escape(scene.variant)}</span>"
            f"<small>{escape(scene.metadata.get('resolution', 'resolved'))}</small>"
            "</div>"
        )
        for scene in plan.scenes
    )
    history_items = "\n".join(
        (
            "<li>"
            f"{escape(entry.episode_id)}: "
            f"{escape(', '.join(entry.patterns))}"
            "</li>"
        )
        for entry in history.entries[-5:]
    ) or "<li>No presentation history yet.</li>"
    issues = "\n".join(
        f"<li>{escape(issue.level.upper())}: {escape(issue.message)}</li>"
        for issue in variation.issues
    ) or "<li>No variation warnings.</li>"
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Presentation Review</title>
  <style>
    body {{ font-family: Arial, sans-serif; margin: 32px; color: #17191c; background: #f7f5ef; }}
    h1, h2 {{ margin: 0 0 12px; }}
    section {{ margin: 0 0 28px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }}
    .scene {{ border: 1px solid #d5d0c4; background: white; padding: 12px; border-radius: 6px; }}
    .scene span, .scene small {{ display: block; margin-top: 6px; }}
    .metric {{ display: inline-block; margin-right: 18px; }}
  </style>
</head>
<body>
  <h1>Presentation Review</h1>
  <section>
    <span class="metric">template: {escape(plan.template_family)}</span>
    <span class="metric">style: {escape(plan.style_pack)}</span>
    <span class="metric">dominant pattern: {escape(variation.dominant_pattern or 'none')}</span>
    <span class="metric">closest recent: {escape(variation.closest_episode_id or 'none')}</span>
  </section>
  <section>
    <h2>Scene Contact Sheet</h2>
    <div class="grid">{scenes}</div>
  </section>
  <section>
    <h2>Variation Warnings</h2>
    <ul>{issues}</ul>
  </section>
  <section>
    <h2>Recent Reviewed Episodes</h2>
    <ul>{history_items}</ul>
  </section>
</body>
</html>
"""
    path.write_text(html, encoding="utf-8")


def _review_frames(frames: tuple[int, ...] | None, *, duration_in_frames: int) -> tuple[int, ...]:
    if frames:
        normalized = tuple(sorted({frame for frame in frames if frame >= 0}))
        if not normalized:
            raise ValueError("review frames must include at least one frame >= 0")
        return tuple(min(frame, duration_in_frames - 1) for frame in normalized)
    return tuple(sorted({
        0,
        max(0, duration_in_frames // 2),
        max(0, duration_in_frames - 1),
    }))


def _write_contact_sheet(
    path: Path,
    *,
    preview_paths: tuple[Path, ...],
    preparation: PresentationPreparationResult,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cards = "\n".join(
        (
            "<figure>"
            f"<img src=\"{escape(_relative_html_path(preview, path.parent))}\" "
            f"alt=\"Presentation preview {index + 1}\">"
            f"<figcaption>{escape(preview.name)}</figcaption>"
            "</figure>"
        )
        for index, preview in enumerate(preview_paths)
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Presentation Preview Contact Sheet</title>
  <style>
    body {{ font-family: Arial, sans-serif; margin: 32px; color: #17191c; background: #f7f5ef; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 18px; }}
    figure {{ margin: 0; background: white; border: 1px solid #d5d0c4; border-radius: 6px; padding: 10px; }}
    img {{ display: block; width: 100%; height: auto; background: #17191c; }}
    figcaption {{ margin-top: 8px; font-size: 13px; color: #4f565c; }}
  </style>
</head>
<body>
  <h1>Presentation Preview Contact Sheet</h1>
  <p>{escape(preparation.plan.template_family)} / {escape(preparation.plan.style_pack)}</p>
  <p>{escape(preparation.qa.summary())}</p>
  <p>{escape(preparation.variation.summary())}</p>
  <div class="grid">{cards}</div>
</body>
</html>
"""
    path.write_text(html, encoding="utf-8")


def _relative_html_path(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _emit_status(status_cb: StatusCallback | None, message: str) -> None:
    if status_cb is not None:
        status_cb(message)
