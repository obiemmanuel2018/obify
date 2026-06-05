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
from obify.core.models import SceneList
from obify.core.settings import Settings
from obify.presentation import (
    CommunicationIntentPlan,
    CommunicationJob,
    EpisodeTreatment,
    PresentationEventIntent,
    PresentationEventTrigger,
    PresentationIntent,
    PresentationOperatingContract,
    PresentationPlan,
    PresentationQAReport,
    PresentationVariationReport,
    ResolvedPresentationEvent,
    ResolvedScenePresentation,
    ScenePresentationEventIntent,
    SceneCommunicationIntent,
    ScenePresentationIntent,
    build_presentation_contract,
    check_presentation_quality,
    compile_episode_layout_plan,
    compile_presentation_plan,
    evaluate_presentation_variation,
    load_builtin_catalog,
    load_builtin_format_profiles,
    load_presentation_history,
    plan_presentation_jobs,
    resolve_presentation_events,
    shape_communication_text,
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
    contract: PresentationOperatingContract | None = None


@dataclass(frozen=True)
class PresentationPreviewResult:
    video_dir: Path
    props_path: Path
    public_dir: Path
    preview_path: Path
    frame: int


@dataclass(frozen=True)
class PresentationReviewBundleResult:
    video_dir: Path
    preparation: PresentationPreparationResult
    props_path: Path
    public_dir: Path
    preview_frames: tuple[int, ...]
    preview_paths: tuple[Path, ...]
    contact_sheet_path: Path
    review: PresentationReviewStatus


@dataclass(frozen=True)
class PresentationContractRefreshResult:
    video_dir: Path
    contract: PresentationOperatingContract
    contract_path: Path


@dataclass(frozen=True)
class PresentationQAResult:
    video_dir: Path
    preparation: PresentationPreparationResult
    props_path: Path
    public_dir: Path
    preview_frames: tuple[int, ...]
    preview_paths: tuple[Path, ...]
    preview_clip_path: Path | None
    preview_clip_frames: tuple[int, int] | None
    contact_sheet_path: Path
    summary_path: Path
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
    contract = _build_operating_contract(
        intent,
        plan,
        settings=settings,
    )
    qa = check_presentation_quality(
        plan,
        catalog,
        scene_ids=(scene.id for scene in manifest.scenes),
        contract=contract,
    )
    if not qa.ok:
        raise ValueError(qa.summary())
    variation = evaluate_presentation_variation(plan, history, episode_id=manifest.slug)
    paths = write_presentation_artifacts(
        video_dir / "cache" / "presentation",
        intent=intent,
        plan=plan,
        qa=qa,
        contract=contract,
    )
    variation_path = video_dir / "cache" / "presentation" / "variation.json"
    _write_json(variation_path, variation.to_dict())
    review_sheet_path = video_dir / "cache" / "presentation" / "review.html"
    _write_review_sheet(
        review_sheet_path,
        plan=plan,
        qa=qa,
        variation=variation,
        history=history,
        contract=contract,
    )
    return PresentationPreparationResult(
        video_dir=video_dir,
        intent=intent,
        plan=plan,
        qa=qa,
        variation=variation,
        artifact_paths=(*paths, variation_path, review_sheet_path),
        contract=contract,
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
    props_path = export_remotion_props(
        prepared.video_dir,
        scene_list,
        public_dir=public_dir,
        operating_contract_path=(
            prepared.video_dir / "cache" / "presentation" / "contract.json"
            if prepared.contract is not None
            else None
        ),
    )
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
        timeout_ms=settings.remotion.timeout_ms,
    ).render_preview_still(
        props_path,
        preview_path,
        public_dir=public_dir,
        frame=frame,
    )
    return PresentationPreviewResult(
        video_dir=prepared.video_dir,
        props_path=props_path,
        public_dir=public_dir,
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
    props_path = export_remotion_props(
        prepared.video_dir,
        scene_list,
        public_dir=public_dir,
        operating_contract_path=(
            prepared.video_dir / "cache" / "presentation" / "contract.json"
            if prepared.contract is not None
            else None
        ),
    )
    selected_frames = _review_frames(
        frames,
        duration_in_frames=max(1, round(scene_list.total_duration_sec * scene_list.output.framerate)),
        contract=prepared.contract,
        scene_list=scene_list,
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
        timeout_ms=settings.remotion.timeout_ms,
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
        public_dir=public_dir,
        preview_frames=selected_frames,
        preview_paths=tuple(preview_paths),
        contact_sheet_path=contact_sheet_path,
        review=inspect_presentation_review(prepared.video_dir),
    )


def qa_presentation(
    video_dir: Path,
    *,
    settings: Settings,
    frames: tuple[int, ...] | None = None,
    clip_frames: tuple[int, int] | None = None,
    render_clip: bool = True,
    status_cb: StatusCallback | None = None,
) -> PresentationQAResult:
    _emit_status(status_cb, "preparing presentation QA bundle")
    review = review_presentation(
        video_dir,
        settings=settings,
        frames=frames,
        status_cb=status_cb,
    )
    renderer = RemotionRenderer(
        workspace=settings.remotion.workspace,
        composition=settings.remotion.composition,
        concurrency=settings.remotion.concurrency,
        timeout_ms=settings.remotion.timeout_ms,
    )
    scene_list = assemble(review.video_dir / "manifest.yaml", settings=settings)
    duration_in_frames = max(1, round(scene_list.total_duration_sec * scene_list.output.framerate))
    clip_path: Path | None = None
    normalized_clip_frames = _qa_clip_frames(
        clip_frames,
        duration_in_frames=duration_in_frames,
        contract=review.preparation.contract,
        scene_list=scene_list,
    )
    if render_clip:
        clip_path = review.video_dir / "cache" / "presentation" / "previews" / (
            f"clip-{normalized_clip_frames[0]:06d}-{normalized_clip_frames[1]:06d}.mp4"
        )
        _emit_status(
            status_cb,
            f"rendering preview clip frames {normalized_clip_frames[0]}-{normalized_clip_frames[1]}",
        )
        renderer.render_preview_clip(
            review.props_path,
            clip_path,
            public_dir=review.public_dir,
            frames=normalized_clip_frames,
        )
    summary_path = review.video_dir / "cache" / "presentation" / "qa-bundle.json"
    _write_presentation_qa_summary(
        summary_path,
        review=review,
        preview_clip_path=clip_path,
        preview_clip_frames=normalized_clip_frames if render_clip else None,
    )
    _write_contact_sheet(
        review.contact_sheet_path,
        preview_paths=review.preview_paths,
        preparation=review.preparation,
        props_path=review.props_path,
        public_dir=review.public_dir,
        preview_clip_path=clip_path,
        summary_path=summary_path,
    )
    _emit_status(status_cb, "wrote presentation QA bundle")
    return PresentationQAResult(
        video_dir=review.video_dir,
        preparation=review.preparation,
        props_path=review.props_path,
        public_dir=review.public_dir,
        preview_frames=review.preview_frames,
        preview_paths=review.preview_paths,
        preview_clip_path=clip_path,
        preview_clip_frames=normalized_clip_frames if render_clip else None,
        contact_sheet_path=review.contact_sheet_path,
        summary_path=summary_path,
        review=review.review,
    )


def inspect_presentation_status(
    video_dir: Path,
    *,
    settings: Settings,
) -> PresentationReviewStatus:
    return inspect_presentation_review(resolve_video_path(video_dir, settings))


def refresh_presentation_contract(
    video_dir: Path,
    *,
    settings: Settings,
) -> PresentationContractRefreshResult:
    """Rebuild cache/presentation/contract.json from prepared intent and plan."""

    video_dir = resolve_video_path(video_dir, settings)
    presentation_dir = video_dir / "cache" / "presentation"
    intent = _intent_from_file(presentation_dir / "intent.json")
    plan = _plan_from_file(presentation_dir / "plan.json")
    contract = _build_operating_contract(
        intent,
        plan,
        settings=settings,
    )
    if contract is None:
        raise ValueError(
            "presentation contract refresh is only available for profiles with an "
            "operating contract"
        )
    contract_path = presentation_dir / "contract.json"
    _write_json(contract_path, contract.to_dict())
    return PresentationContractRefreshResult(
        video_dir=video_dir,
        contract=contract,
        contract_path=contract_path,
    )


def _build_operating_contract(
    intent: PresentationIntent,
    plan: PresentationPlan,
    *,
    settings: Settings,
) -> PresentationOperatingContract | None:
    grammar = settings.planning.presentation.grammar
    profile_id = grammar.format_profile
    if profile_id is None and plan.template_family == "news":
        profile_id = "reported_update"
    if profile_id is None:
        return None

    catalog = load_builtin_format_profiles("news")
    profile = catalog.profile(profile_id)
    if profile is None or profile.content_mode not in {"news", "review"}:
        return None

    communication = _communication_intent_from_plan(
        intent,
        plan,
        content_mode=profile.content_mode,
        format_profile=profile.id,
    )
    communication = shape_communication_text(communication, profile)
    draft = plan_presentation_jobs(communication, profile, grammar)
    layout = compile_episode_layout_plan(draft, communication, profile)
    return build_presentation_contract(
        communication,
        profile,
        grammar,
        draft,
        layout,
        metadata={
            "source": "presentation_service",
            "legacy_template_family": plan.template_family,
            "legacy_style_pack": plan.style_pack,
        },
    )


def _communication_intent_from_plan(
    intent: PresentationIntent,
    plan: PresentationPlan,
    *,
    content_mode: str,
    format_profile: str,
) -> CommunicationIntentPlan:
    intent_by_scene = {scene.scene_id: scene for scene in intent.scenes}
    events_by_scene: dict[str, list[ResolvedPresentationEvent]] = {}
    for event in plan.events:
        events_by_scene.setdefault(event.scene_id, []).append(event)
    return CommunicationIntentPlan(
        version=1,
        content_mode=content_mode,
        format_profile=format_profile,
        scenes=tuple(
            _scene_communication_intent(
                scene,
                authored=intent_by_scene.get(scene.scene_id),
                events=tuple(events_by_scene.get(scene.scene_id, ())),
            )
            for scene in plan.scenes
        ),
        metadata={
            "source": "legacy_presentation_plan_adapter",
            "plan_seed": plan.seed,
        },
    )


def _scene_communication_intent(
    scene: ResolvedScenePresentation,
    *,
    authored: ScenePresentationIntent | None,
    events: tuple[ResolvedPresentationEvent, ...] = (),
) -> SceneCommunicationIntent:
    props = dict(scene.props)
    purpose = authored.purpose if authored is not None else scene.metadata.get("purpose")
    jobs: list[CommunicationJob] = []
    primary = _primary_job_for_scene(scene, props)
    if primary is not None:
        jobs.append(primary)
    source = _source_job_for_scene(scene, props)
    if source is not None:
        jobs.append(source)
    for event in events:
        event_job = _communication_job_for_event(scene, event)
        if event_job is not None and event_job.id not in {job.id for job in jobs}:
            jobs.append(event_job)
    supporting = _supporting_job_for_scene(scene, props)
    if supporting is not None and supporting.id not in {job.id for job in jobs}:
        jobs.append(supporting)
    return SceneCommunicationIntent(
        scene_id=scene.scene_id,
        purpose=purpose if isinstance(purpose, str) and purpose.strip() else None,
        jobs=tuple(jobs),
        metadata={
            "legacy_pattern": scene.pattern,
            "legacy_variant": scene.variant,
        },
    )


def _communication_job_for_event(
    scene: ResolvedScenePresentation,
    event: ResolvedPresentationEvent,
) -> CommunicationJob | None:
    props = dict(event.props)
    metadata = {
        "legacy_pattern": scene.pattern,
        "source_event_id": event.id,
        "source_event_component": event.component,
        "from_frame": event.from_frame,
        "duration_in_frames": event.duration_in_frames,
    }
    if event.component == "source_lower_third":
        text = ": ".join(
            part
            for part in (
                _first_text(props, "source", "name", "title"),
                _first_text(props, "context", "date", "caption"),
            )
            if part
        )
        return CommunicationJob(
            id=f"{scene.scene_id}-{event.id}-source",
            type="source_citation",
            priority="secondary",
            text=text or "Source",
            source_ids=_source_ids_from_event(scene, event),
            metadata=metadata,
        )
    if event.component in {"fact_card", "data_moment"}:
        text = " ".join(
            part
            for part in (
                _first_text(props, "value", "title"),
                _first_text(props, "label", "caption"),
            )
            if part
        ).strip()
        return CommunicationJob(
            id=f"{scene.scene_id}-{event.id}-claim",
            type="verified_claim",
            priority="secondary",
            text=text or "Reported fact",
            claim_ids=_claim_ids_from_event(scene, event),
            source_ids=_source_ids_from_event(scene, event),
            metadata=metadata,
        )
    if event.component == "comparison_card":
        return CommunicationJob(
            id=f"{scene.scene_id}-{event.id}-comparison",
            type="comparison",
            priority="secondary",
            text=_first_text(props, "title", "caption") or _items_text(props) or "Comparison",
            metadata=metadata,
        )
    if event.component == "simple_chart":
        return CommunicationJob(
            id=f"{scene.scene_id}-{event.id}-chart",
            type="chart",
            priority="secondary",
            text=_first_text(props, "title", "caption") or "Reported trend",
            metadata=metadata,
        )
    if event.component == "map_focus":
        return CommunicationJob(
            id=f"{scene.scene_id}-{event.id}-map",
            type="map_location",
            priority="secondary",
            text=_first_text(props, "location", "title", "caption") or "Location context",
            metadata=metadata,
        )
    if event.component in {"headline_card", "chapter_card"}:
        return CommunicationJob(
            id=f"{scene.scene_id}-{event.id}-headline",
            type="headline",
            priority="secondary",
            text=_first_text(props, "title", "headline", "caption") or "Update",
            metadata=metadata,
        )
    return None


def _source_ids_from_event(
    scene: ResolvedScenePresentation,
    event: ResolvedPresentationEvent,
) -> tuple[str, ...]:
    props = event.props
    source_id = props.get("source_id") or props.get("sourceId")
    if isinstance(source_id, str) and source_id.strip():
        return (source_id.strip(),)
    metadata_source_id = event.metadata.get("source_id") or event.metadata.get("sourceId")
    if isinstance(metadata_source_id, str) and metadata_source_id.strip():
        return (metadata_source_id.strip(),)
    return (f"{scene.scene_id}-{event.id}-source",)


def _claim_ids_from_event(
    scene: ResolvedScenePresentation,
    event: ResolvedPresentationEvent,
) -> tuple[str, ...]:
    props = event.props
    claim_id = props.get("claim_id") or props.get("claimId")
    if isinstance(claim_id, str) and claim_id.strip():
        return (claim_id.strip(),)
    metadata_claim_id = event.metadata.get("claim_id") or event.metadata.get("claimId")
    if isinstance(metadata_claim_id, str) and metadata_claim_id.strip():
        return (metadata_claim_id.strip(),)
    return (f"{scene.scene_id}-{event.id}-claim",)


def _primary_job_for_scene(
    scene: ResolvedScenePresentation,
    props: dict[str, Any],
) -> CommunicationJob | None:
    title = _first_text(props, "title", "headline", "caption", "location", "date")
    if scene.pattern in {"headline_card", "chapter_card"}:
        return CommunicationJob(
            id=f"{scene.scene_id}-headline",
            type="headline",
            priority="primary",
            text=title or scene.scene_id.replace("-", " ").title(),
            metadata={"legacy_pattern": scene.pattern},
        )
    if scene.pattern == "timeline_beat":
        return CommunicationJob(
            id=f"{scene.scene_id}-timeline",
            type="timeline_step",
            priority="primary",
            text=title or "Timeline update",
            metadata={"legacy_pattern": scene.pattern},
        )
    if scene.pattern == "map_focus":
        return CommunicationJob(
            id=f"{scene.scene_id}-map",
            type="map_location",
            priority="primary",
            text=title or "Location context",
            metadata={"legacy_pattern": scene.pattern},
        )
    if scene.pattern == "comparison_card":
        return CommunicationJob(
            id=f"{scene.scene_id}-comparison",
            type="comparison",
            priority="primary",
            text=title or _items_text(props) or "Comparison",
            metadata={"legacy_pattern": scene.pattern},
        )
    if scene.pattern == "simple_chart":
        return CommunicationJob(
            id=f"{scene.scene_id}-chart",
            type="chart",
            priority="primary",
            text=title or "Reported trend",
            metadata={"legacy_pattern": scene.pattern},
        )
    if scene.pattern == "kinetic_quote":
        quote = _first_text(props, "quote", "body", "caption")
        if quote:
            return CommunicationJob(
                id=f"{scene.scene_id}-quote",
                type="quote",
                priority="primary",
                text=quote,
                quote_ids=(f"{scene.scene_id}-quote",),
                metadata={"legacy_pattern": scene.pattern},
            )
    return None


def _source_job_for_scene(
    scene: ResolvedScenePresentation,
    props: dict[str, Any],
) -> CommunicationJob | None:
    source = _first_text(props, "source", "attribution")
    context = _first_text(props, "context", "date")
    if not source and not context:
        return None
    text = ": ".join(part for part in (source, context) if part)
    return CommunicationJob(
        id=f"{scene.scene_id}-source",
        type="source_citation",
        priority="secondary",
        text=text,
        source_ids=(f"{scene.scene_id}-source",),
        metadata={"legacy_pattern": scene.pattern},
    )


def _supporting_job_for_scene(
    scene: ResolvedScenePresentation,
    props: dict[str, Any],
) -> CommunicationJob | None:
    if scene.pattern in {"fact_card", "data_moment"}:
        value = _first_text(props, "value", "title")
        label = _first_text(props, "label", "caption")
        text = " ".join(part for part in (value, label) if part).strip()
        return CommunicationJob(
            id=f"{scene.scene_id}-claim",
            type="verified_claim",
            priority="primary",
            text=text or "Reported fact",
            claim_ids=(f"{scene.scene_id}-claim",),
            source_ids=(f"{scene.scene_id}-source",),
            metadata={"legacy_pattern": scene.pattern},
        )
    if scene.pattern == "headline_card":
        caption = _first_text(props, "caption", "context")
        if caption:
            return CommunicationJob(
                id=f"{scene.scene_id}-context",
                type="verified_claim",
                priority="supporting",
                text=caption,
                claim_ids=(f"{scene.scene_id}-context",),
                source_ids=(f"{scene.scene_id}-source",),
                metadata={"legacy_pattern": scene.pattern},
            )
    return None


def _first_text(props: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = props.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return ""


def _items_text(props: dict[str, Any]) -> str:
    items = props.get("items")
    if not isinstance(items, list):
        return ""
    values: list[str] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            values.append(item.strip())
        elif isinstance(item, dict):
            text = item.get("text")
            if isinstance(text, str) and text.strip():
                values.append(text.strip())
    return " | ".join(values[:2])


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


def _intent_from_file(path: Path) -> PresentationIntent:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid presentation intent: {path}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"invalid presentation intent: {path}")
    intent = _intent_from_data(data)
    return PresentationIntent(
        version=intent.version,
        treatment=intent.treatment,
        scenes=intent.scenes,
        events=intent.events,
        metadata=data.get("metadata", {}) if isinstance(data.get("metadata", {}), dict) else {},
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
    qa: PresentationQAReport,
    variation: PresentationVariationReport,
    history,
    contract: PresentationOperatingContract | None,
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
    qa_issues = _qa_issue_items(qa)
    copy_audit = _copy_audit_table(contract)
    layout_audit = _layout_audit_table(contract)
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
    .status {{ display: inline-block; padding: 4px 8px; border-radius: 4px; background: #182026; color: white; }}
    .warn {{ color: #8a3b00; }}
    table {{ border-collapse: collapse; width: 100%; background: white; border: 1px solid #d5d0c4; }}
    th, td {{ border-bottom: 1px solid #e6e0d2; padding: 8px 10px; text-align: left; vertical-align: top; }}
    th {{ background: #eee7d8; font-size: 12px; text-transform: uppercase; letter-spacing: .06em; }}
    td {{ font-size: 13px; }}
    code {{ font-family: Consolas, monospace; font-size: 12px; }}
  </style>
</head>
<body>
  <h1>Presentation Review</h1>
  <section>
    <span class="status">{escape(qa.summary())}</span>
  </section>
  <section>
    <span class="metric">template: {escape(plan.template_family)}</span>
    <span class="metric">style: {escape(plan.style_pack)}</span>
    <span class="metric">dominant pattern: {escape(variation.dominant_pattern or 'none')}</span>
    <span class="metric">closest recent: {escape(variation.closest_episode_id or 'none')}</span>
  </section>
  <section>
    <h2>QA Issues</h2>
    <ul>{qa_issues}</ul>
  </section>
  <section>
    <h2>Scene Contact Sheet</h2>
    <div class="grid">{scenes}</div>
  </section>
  <section>
    <h2>Copy Audit</h2>
    {copy_audit}
  </section>
  <section>
    <h2>Layout Audit</h2>
    {layout_audit}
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


def _review_frames(
    frames: tuple[int, ...] | None,
    *,
    duration_in_frames: int,
    contract: PresentationOperatingContract | None = None,
    scene_list: SceneList | None = None,
) -> tuple[int, ...]:
    if frames:
        normalized = tuple(sorted({frame for frame in frames if frame >= 0}))
        if not normalized:
            raise ValueError("review frames must include at least one frame >= 0")
        return tuple(min(frame, duration_in_frames - 1) for frame in normalized)
    contract_frames = _contract_review_frames(
        contract,
        scene_list,
        duration_in_frames=duration_in_frames,
    )
    if contract_frames:
        return contract_frames
    return tuple(sorted({
        0,
        max(0, duration_in_frames // 2),
        max(0, duration_in_frames - 1),
    }))


def _qa_clip_frames(
    frames: tuple[int, int] | None,
    *,
    duration_in_frames: int,
    contract: PresentationOperatingContract | None = None,
    scene_list: SceneList | None = None,
) -> tuple[int, int]:
    if frames is None:
        return _contract_clip_frames(
            contract,
            scene_list,
            duration_in_frames=duration_in_frames,
        ) or (0, min(duration_in_frames - 1, 180))
    start, end = frames
    if start < 0 or end < start:
        raise ValueError("clip frames must be an inclusive non-negative range")
    return (min(start, duration_in_frames - 1), min(end, duration_in_frames - 1))


def _contract_review_frames(
    contract: PresentationOperatingContract | None,
    scene_list: SceneList | None,
    *,
    duration_in_frames: int,
    max_frames: int = 5,
) -> tuple[int, ...] | None:
    windows = _contract_overlay_windows(
        contract,
        scene_list,
        duration_in_frames=duration_in_frames,
    )
    if not windows:
        return None
    overlay_centers = tuple((start + end) // 2 for start, end in windows)
    selected_centers = _spread_frame_candidates(
        overlay_centers,
        limit=max(0, max_frames - 2),
    )
    frames = _dedupe_nearby_frames(
        (
            0,
            *selected_centers,
            duration_in_frames - 1,
        ),
        duration_in_frames=duration_in_frames,
    )
    if len(frames) < 3:
        frames = _dedupe_nearby_frames(
            (*frames, max(0, duration_in_frames // 2)),
            duration_in_frames=duration_in_frames,
        )
    return tuple(sorted(frames))


def _contract_clip_frames(
    contract: PresentationOperatingContract | None,
    scene_list: SceneList | None,
    *,
    duration_in_frames: int,
    target_frames: int = 180,
) -> tuple[int, int] | None:
    windows = _contract_overlay_windows(
        contract,
        scene_list,
        duration_in_frames=duration_in_frames,
    )
    if not windows:
        return None
    clip_length = min(max(1, target_frames), duration_in_frames)
    best_range: tuple[int, int] | None = None
    best_score: tuple[int, int] | None = None
    for start, end in windows:
        center = (start + end) // 2
        clip_start = max(0, min(duration_in_frames - clip_length, center - (clip_length // 2)))
        clip_end = min(duration_in_frames - 1, clip_start + clip_length)
        score = (
            sum(1 for window in windows if _frame_windows_overlap((clip_start, clip_end), window)),
            -(clip_start),
        )
        if best_score is None or score > best_score:
            best_score = score
            best_range = (clip_start, clip_end)
    return best_range


def _contract_overlay_windows(
    contract: PresentationOperatingContract | None,
    scene_list: SceneList | None,
    *,
    duration_in_frames: int,
) -> tuple[tuple[int, int], ...]:
    if contract is None or scene_list is None:
        return ()
    scene_offsets = {
        scene.id: max(0, round(scene.start_sec * scene_list.output.framerate))
        for scene in scene_list.scenes
    }
    windows: list[tuple[int, int]] = []
    for scene in contract.layout.scenes:
        scene_offset = scene_offsets.get(scene.scene_id)
        if scene_offset is None:
            continue
        for element in scene.elements:
            if element.metadata.get("timed_overlay") is not True:
                continue
            local_start = element.metadata.get("from_frame")
            local_duration = element.metadata.get("duration_in_frames")
            if not isinstance(local_start, int) or isinstance(local_start, bool):
                continue
            if not isinstance(local_duration, int) or isinstance(local_duration, bool) or local_duration <= 0:
                continue
            start = max(0, min(duration_in_frames - 1, scene_offset + local_start))
            end = max(start + 1, min(duration_in_frames - 1, start + local_duration))
            windows.append((start, end))
    return tuple(sorted(set(windows)))


def _spread_frame_candidates(frames: tuple[int, ...], *, limit: int) -> tuple[int, ...]:
    normalized = tuple(sorted(set(frames)))
    if limit <= 0:
        return ()
    if len(normalized) <= limit:
        return normalized
    if limit == 1:
        return (normalized[len(normalized) // 2],)
    step = (len(normalized) - 1) / (limit - 1)
    return tuple(normalized[round(index * step)] for index in range(limit))


def _dedupe_nearby_frames(
    frames: tuple[int, ...],
    *,
    duration_in_frames: int,
    min_gap: int = 12,
) -> tuple[int, ...]:
    selected: list[int] = []
    for frame in sorted({max(0, min(duration_in_frames - 1, item)) for item in frames}):
        if not selected or frame - selected[-1] >= min_gap:
            selected.append(frame)
    return tuple(selected)


def _frame_windows_overlap(first: tuple[int, int], second: tuple[int, int]) -> bool:
    return first[0] < second[1] and second[0] < first[1]


def _write_presentation_qa_summary(
    path: Path,
    *,
    review: PresentationReviewBundleResult,
    preview_clip_path: Path | None,
    preview_clip_frames: tuple[int, int] | None,
) -> None:
    payload = {
        "ok": review.preparation.qa.ok,
        "readiness": review.review.readiness,
        "template_family": review.preparation.plan.template_family,
        "style_pack": review.preparation.plan.style_pack,
        "props_path": str(review.props_path),
        "public_dir": str(review.public_dir),
        "contact_sheet_path": str(review.contact_sheet_path),
        "preview_frames": list(review.preview_frames),
        "preview_paths": [str(path) for path in review.preview_paths],
        "preview_clip_path": str(preview_clip_path) if preview_clip_path is not None else None,
        "preview_clip_frames": list(preview_clip_frames) if preview_clip_frames is not None else None,
        "qa": review.preparation.qa.to_dict(),
        "variation": review.preparation.variation.to_dict(),
    }
    _write_json(path, payload)


def _write_contact_sheet(
    path: Path,
    *,
    preview_paths: tuple[Path, ...],
    preparation: PresentationPreparationResult,
    props_path: Path | None = None,
    public_dir: Path | None = None,
    preview_clip_path: Path | None = None,
    summary_path: Path | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cards = "\n".join(
        (
            "<figure>"
            f"<img src=\"{escape(_relative_html_path(preview, path.parent))}\" "
            f"alt=\"Presentation preview {index + 1}\">"
            f"<figcaption><strong>{escape(_frame_label(preview))}</strong><br>{escape(preview.name)}</figcaption>"
            "</figure>"
        )
        for index, preview in enumerate(preview_paths)
    )
    qa_issues = _qa_issue_items(preparation.qa)
    copy_audit = _copy_audit_table(preparation.contract)
    layout_audit = _layout_audit_table(preparation.contract)
    motion_preview = _motion_preview_section(preview_clip_path, path.parent)
    render_artifacts = _render_artifacts_table(
        path.parent,
        props_path=props_path,
        public_dir=public_dir,
        summary_path=summary_path,
        contact_sheet_path=path,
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
    section {{ margin: 0 0 28px; }}
    .status {{ display: inline-block; padding: 4px 8px; border-radius: 4px; background: #182026; color: white; }}
    table {{ border-collapse: collapse; width: 100%; background: white; border: 1px solid #d5d0c4; }}
    th, td {{ border-bottom: 1px solid #e6e0d2; padding: 8px 10px; text-align: left; vertical-align: top; }}
    th {{ background: #eee7d8; font-size: 12px; text-transform: uppercase; letter-spacing: .06em; }}
    td {{ font-size: 13px; }}
    video {{ display: block; width: 100%; max-width: 960px; background: #17191c; border: 1px solid #d5d0c4; }}
    .artifact-path {{ overflow-wrap: anywhere; }}
    .artifact-note {{ color: #4f565c; font-size: 13px; }}
    code {{ font-family: Consolas, monospace; font-size: 12px; }}
  </style>
</head>
<body>
  <h1>Presentation Preview Contact Sheet</h1>
  <section>
    <p>{escape(preparation.plan.template_family)} / {escape(preparation.plan.style_pack)}</p>
    <p><span class="status">{escape(preparation.qa.summary())}</span></p>
    <p>{escape(preparation.variation.summary())}</p>
  </section>
  <section>
    <h2>Rendered Frames</h2>
    <div class="grid">{cards}</div>
  </section>
  {motion_preview}
  <section>
    <h2>Render Artifacts</h2>
    {render_artifacts}
  </section>
  <section>
    <h2>QA Issues</h2>
    <ul>{qa_issues}</ul>
  </section>
  <section>
    <h2>Copy Audit</h2>
    {copy_audit}
  </section>
  <section>
    <h2>Layout Audit</h2>
    {layout_audit}
  </section>
</body>
</html>
"""
    path.write_text(html, encoding="utf-8")


def _motion_preview_section(preview_clip_path: Path | None, base: Path) -> str:
    if preview_clip_path is None:
        return (
            "<section>"
            "<h2>Motion Preview</h2>"
            '<p class="artifact-note">No motion preview clip rendered for this review.</p>'
            "</section>"
        )
    relative = escape(_relative_html_path(preview_clip_path, base))
    name = escape(preview_clip_path.name)
    return (
        "<section>"
        "<h2>Motion Preview</h2>"
        f'<p><a href="{relative}">{name}</a></p>'
        f'<video controls preload="metadata" src="{relative}"></video>'
        "</section>"
    )


def _render_artifacts_table(
    base: Path,
    *,
    props_path: Path | None,
    public_dir: Path | None,
    summary_path: Path | None,
    contact_sheet_path: Path,
) -> str:
    rows = [
        _artifact_row("contact sheet", contact_sheet_path, base),
    ]
    if summary_path is not None:
        rows.append(_artifact_row("QA bundle", summary_path, base))
    if props_path is not None:
        rows.append(_artifact_row("Remotion props", props_path, base))
    if public_dir is not None:
        rows.append(_artifact_row("public dir", public_dir, base))
    return (
        "<table><thead><tr>"
        "<th>Artifact</th><th>Path</th>"
        "</tr></thead><tbody>"
        + "\n".join(rows)
        + "</tbody></table>"
    )


def _artifact_row(label: str, path: Path, base: Path) -> str:
    relative = _relative_html_path(path, base)
    display = escape(str(path))
    if path.is_file():
        href = escape(relative)
        value = f'<a class="artifact-path" href="{href}"><code>{display}</code></a>'
    else:
        value = f'<code class="artifact-path">{display}</code>'
    return f"<tr><td>{escape(label)}</td><td>{value}</td></tr>"


def _qa_issue_items(qa: PresentationQAReport) -> str:
    return "\n".join(
        (
            "<li>"
            f"<strong>{escape(issue.level.upper())}</strong> "
            f"<code>{escape(issue.check)}</code> "
            f"{escape(issue.scene_id + ': ' if issue.scene_id else '')}"
            f"{escape(issue.message)}"
            "</li>"
        )
        for issue in qa.issues
    ) or "<li>No presentation QA issues.</li>"


def _copy_audit_table(contract: PresentationOperatingContract | None) -> str:
    if contract is None:
        return "<p>No operating contract for this presentation.</p>"
    rows: list[str] = []
    for scene in contract.communication.scenes:
        for job in scene.jobs:
            raw = job.metadata.get("raw_text")
            source = raw if isinstance(raw, str) and raw.strip() else ""
            changed = "yes" if source and source != (job.text or "") else "no"
            rows.append(
                "<tr>"
                f"<td><code>{escape(scene.scene_id)}</code></td>"
                f"<td>{escape(job.type)}</td>"
                f"<td>{escape(job.text or '')}</td>"
                f"<td>{escape(source)}</td>"
                f"<td>{changed}</td>"
                "</tr>"
            )
    if not rows:
        return "<p>No communication jobs.</p>"
    return (
        "<table><thead><tr>"
        "<th>Scene</th><th>Type</th><th>Shaped Text</th><th>Raw Text</th><th>Changed</th>"
        "</tr></thead><tbody>"
        + "\n".join(rows)
        + "</tbody></table>"
    )


def _layout_audit_table(contract: PresentationOperatingContract | None) -> str:
    if contract is None:
        return "<p>No operating contract for this presentation.</p>"
    rows: list[str] = []
    for scene in contract.layout.scenes:
        timed = sum(1 for element in scene.elements if element.metadata.get("timed_overlay") is True)
        truncated = sum(1 for element in scene.elements if element.truncated)
        rows.append(
            "<tr>"
            f"<td><code>{escape(scene.scene_id)}</code></td>"
            f"<td>{len(scene.elements)}</td>"
            f"<td>{timed}</td>"
            f"<td>{truncated}</td>"
            f"<td>{len(scene.deferred_job_ids)}</td>"
            "</tr>"
        )
    return (
        "<table><thead><tr>"
        "<th>Scene</th><th>Elements</th><th>Timed</th><th>Truncated</th><th>Deferred</th>"
        "</tr></thead><tbody>"
        + "\n".join(rows)
        + "</tbody></table>"
    )


def _frame_label(path: Path) -> str:
    stem = path.stem
    if stem.startswith("frame-"):
        frame = stem.removeprefix("frame-").lstrip("0") or "0"
        return f"Frame {frame}"
    return stem


def _relative_html_path(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _emit_status(status_cb: StatusCallback | None, message: str) -> None:
    if status_cb is not None:
        status_cb(message)
