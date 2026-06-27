from __future__ import annotations

import json
from dataclasses import MISSING, dataclass, fields, is_dataclass
from pathlib import Path
from types import UnionType
from typing import Any, get_args, get_origin, get_type_hints

from obify.domain import (
    ApprovalRecord,
    AssemblyPlan,
    AssetDecisionPlan,
    AssetPlan,
    ClipPlan,
    ContinuityPlan,
    CopyPlan,
    EditorialPlan,
    EpisodePlan,
    ProductionBrief,
    ResearchDossier,
    RenderPlan,
    ReviewReport,
    ScenePlan,
    ScriptPlan,
    ScriptSegment,
    TemplatePlan,
    TemplateDirectionPlan,
    TemplateTimingPlan,
    TemplateUsagePlan,
    TimingPlan,
    VoiceoverAlignment,
    VoiceoverChunkPlan,
    VisualQualityPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.storage import ArtifactRef


PLAN_ATTRS: tuple[tuple[str, str], ...] = (
    ("episode", "episode-plan"),
    ("production_brief", "production-brief"),
    ("research", "research-dossier"),
    ("editorial", "editorial-plan"),
    ("script", "script-plan"),
    ("voiceover_chunks", "voiceover-chunk-plan"),
    ("timing", "timing-plan"),
    ("voiceover_alignment", "voiceover-alignment"),
    ("clips", "clip-plan"),
    ("asset_decisions", "asset-decision-plan"),
    ("assets", "asset-plan"),
    ("continuity", "continuity-plan"),
    ("copy", "copy-plan"),
    ("visual_quality", "visual-quality-plan"),
    ("template_direction", "template-direction-plan"),
    ("template_usage", "template-usage-plan"),
    ("templates", "template-plan"),
    ("template_timing", "template-timing-plan"),
    ("render", "render-plan"),
    ("assembly", "assembly-plan"),
    ("review", "review-report"),
    ("approval", "approval-record"),
)


PLAN_LOADERS: tuple[tuple[str, str, type[Any]], ...] = (
    ("episode", "episode-plan", EpisodePlan),
    ("production_brief", "production-brief", ProductionBrief),
    ("research", "research-dossier", ResearchDossier),
    ("editorial", "editorial-plan", EditorialPlan),
    ("script", "script-plan", ScriptPlan),
    ("voiceover_chunks", "voiceover-chunk-plan", VoiceoverChunkPlan),
    ("timing", "timing-plan", TimingPlan),
    ("voiceover_alignment", "voiceover-alignment", VoiceoverAlignment),
    ("clips", "clip-plan", ClipPlan),
    ("asset_decisions", "asset-decision-plan", AssetDecisionPlan),
    ("assets", "asset-plan", AssetPlan),
    ("continuity", "continuity-plan", ContinuityPlan),
    ("copy", "copy-plan", CopyPlan),
    ("visual_quality", "visual-quality-plan", VisualQualityPlan),
    ("template_direction", "template-direction-plan", TemplateDirectionPlan),
    ("template_usage", "template-usage-plan", TemplateUsagePlan),
    ("templates", "template-plan", TemplatePlan),
    ("template_timing", "template-timing-plan", TemplateTimingPlan),
    ("render", "render-plan", RenderPlan),
    ("assembly", "assembly-plan", AssemblyPlan),
    ("review", "review-report", ReviewReport),
    ("approval", "approval-record", ApprovalRecord),
)


class PipelineRehydrationError(ValueError):
    """Raised when persisted v2 plans cannot be loaded into typed state."""


@dataclass(frozen=True)
class PipelineStatePersistence:
    """Persist inspectable v2 pipeline state snapshots."""

    enabled: bool = True

    def persist(
        self,
        context: PipelineContext,
        state: PipelineState,
        *,
        stage_name: str,
        prune_missing_plans: bool = True,
    ) -> None:
        if not self.enabled:
            return
        context.ensure_layout()
        _write_stage_snapshot(context, state, stage_name=stage_name)
        _write_plan_snapshots(context, state, prune_missing=prune_missing_plans)
        _write_pipeline_state(context, state, stage_name=stage_name)


@dataclass(frozen=True)
class PipelineResumeSnapshot:
    """Read-only summary of persisted v2 pipeline state available for resume."""

    project_root: Path
    latest_stage: str | None
    completed_stages: tuple[str, ...]
    available_plans: tuple[str, ...]
    state_index: dict[str, Any]

    @property
    def resumable(self) -> bool:
        return self.latest_stage is not None

    def has_plan(self, plan_name: str) -> bool:
        return f"{plan_name}.json" in self.available_plans


def load_resume_snapshot(context: PipelineContext) -> PipelineResumeSnapshot:
    """Load persisted v2 resume metadata without rehydrating or running stages."""

    latest_path = context.cache.pipeline_artifact("latest")
    latest = _read_json(latest_path) if latest_path.exists() else {}
    latest_stage = latest.get("stage") if isinstance(latest.get("stage"), str) else None
    state_index = latest.get("state") if isinstance(latest.get("state"), dict) else {}
    return PipelineResumeSnapshot(
        project_root=context.project.root,
        latest_stage=latest_stage,
        completed_stages=_completed_stage_names(context),
        available_plans=_available_plan_names(context),
        state_index=state_index,
    )


def load_state_from_plans(context: PipelineContext) -> PipelineState:
    """Rebuild typed pipeline state from persisted v2 plan JSON artifacts."""

    state = PipelineState()
    scene_path = context.cache.plan_artifact("scene-plan")
    if scene_path.exists():
        scene_data = _read_json(scene_path)
        scenes = scene_data.get("scenes") if isinstance(scene_data, dict) else None
        if not isinstance(scenes, list):
            raise PipelineRehydrationError(f"{scene_path} must contain a scenes list.")
        state = state.with_scenes(tuple(_dataclass_from_dict(ScenePlan, scene) for scene in scenes))

    for attr, artifact_name, model in PLAN_LOADERS:
        path = context.cache.plan_artifact(artifact_name)
        if not path.exists():
            continue
        value = _dataclass_from_dict(model, _read_json(path))
        state = _state_with_attr(state, attr, value)
    readiness_path = context.cache.plan_artifact("template-readiness")
    if readiness_path.exists():
        readiness_report = _read_json(readiness_path)
        readiness = readiness_report.get("readiness") if isinstance(readiness_report.get("readiness"), dict) else {}
        state = state.with_artifact(
            "template_readiness",
            {
                "path": context.project.relative_path(readiness_path),
                "status": str(readiness.get("status") or "unknown"),
                "action_count": int(readiness.get("action_count") or 0),
            },
        )
    character_reference_path = context.cache.plan_artifact("character-reference-plan")
    if character_reference_path.exists():
        character_reference = _read_json(character_reference_path)
        state = state.with_artifact(
            "character_reference",
            {
                "path": context.project.relative_path(character_reference_path),
                "generated_count": int(character_reference.get("generated_count") or 0),
                "generated_character_ids": tuple(character_reference.get("generated_character_ids") or ()),
            },
        )
    return _rehydrate_artifact_registry(context, state)


def _write_stage_snapshot(context: PipelineContext, state: PipelineState, *, stage_name: str) -> None:
    context.manifests.write_json(
        context.cache.pipeline_artifact(stage_name),
        {
            "stage": stage_name,
            "state": _state_index(state),
        },
    )


def _write_plan_snapshots(context: PipelineContext, state: PipelineState, *, prune_missing: bool = True) -> None:
    if state.scenes:
        context.manifests.write_json(context.cache.plan_artifact("scene-plan"), {"scenes": state.scenes})
    for attr, artifact_name in PLAN_ATTRS:
        value = getattr(state, attr)
        path = context.cache.plan_artifact(artifact_name)
        if value is not None:
            context.manifests.write_json(path, value)
            if attr == "script":
                _write_script_markdown(context, value)
        elif prune_missing and path.exists():
            path.unlink()
            if attr == "script":
                script_md = context.project.root / "script.md"
                if script_md.exists():
                    script_md.unlink()
                stale_cache_script = context.project.plans_dir / "script.md"
                if stale_cache_script.exists():
                    stale_cache_script.unlink()


def _write_pipeline_state(context: PipelineContext, state: PipelineState, *, stage_name: str) -> None:
    context.manifests.write_json(
        context.cache.pipeline_artifact("latest"),
        {
            "stage": stage_name,
            "state": _state_index(state),
        },
    )


def _write_script_markdown(context: PipelineContext, script: ScriptPlan) -> None:
    path = context.project.root / "script.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_script_markdown(script), encoding="utf-8")
    stale_cache_script = context.project.plans_dir / "script.md"
    if stale_cache_script.exists():
        stale_cache_script.unlink()


def _script_markdown(script: ScriptPlan) -> str:
    lines: list[str] = [
        f"# {script.title}",
        "",
    ]
    if script.synopsis:
        lines.extend(("## Synopsis", "", str(script.synopsis).strip(), ""))
    if script.metadata:
        lines.extend(("## Script Summary", ""))
        for key in (
            "source",
            "research_status",
            "estimated_duration_sec",
            "target_duration_sec",
            "duration_ratio",
            "duration_fit",
        ):
            if key in script.metadata and script.metadata[key] not in (None, "", (), []):
                lines.append(f"- **{_human_label(key)}:** {_inline_value(script.metadata[key])}")
        lines.append("")
    lines.extend(("## Narration", ""))
    for index, segment in enumerate(script.segments, start=1):
        heading = segment.scene_id or segment.segment_id or f"segment-{index:03d}"
        duration = f" - {segment.estimated_duration_sec:.1f}s" if segment.estimated_duration_sec else ""
        speaker = f" - {segment.speaker}" if segment.speaker else ""
        lines.extend((f"### {index}. {heading}{duration}{speaker}", "", segment.text.strip(), ""))
        metadata_lines = _segment_metadata_lines(segment)
        if metadata_lines:
            lines.extend(metadata_lines)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _segment_metadata_lines(segment: ScriptSegment) -> list[str]:
    metadata = segment.metadata or {}
    fields = (
        ("visual_anchor", "Visual"),
        ("source_ids", "Sources"),
        ("claim_ids", "Claims"),
        ("character_ids", "Characters"),
        ("template_tags", "Template Tags"),
        ("lower_third", "Lower Third"),
        ("title_card", "Title Card"),
        ("music_note", "Music"),
        ("sfx_note", "SFX"),
        ("timing_risk", "Timing Risk"),
    )
    lines: list[str] = []
    for key, label in fields:
        value = metadata.get(key)
        if value not in (None, "", (), []):
            lines.append(f"- **{label}:** {_inline_value(value)}")
    source_notes = metadata.get("source_notes")
    if source_notes not in (None, "", (), []):
        lines.append(f"- **Source Notes:** {_inline_value(source_notes)}")
    return lines


def _inline_value(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value if str(item).strip())
    if isinstance(value, dict):
        return ", ".join(f"{key}={item}" for key, item in value.items() if item not in (None, "", (), []))
    return str(value)


def _human_label(value: str) -> str:
    return value.replace("_", " ").title()


def _state_index(state: PipelineState) -> dict[str, Any]:
    return {
        "episode": state.episode is not None,
        "production_brief": state.production_brief is not None,
        "research": state.research is not None,
        "editorial": state.editorial is not None,
        "script": state.script is not None,
        "scene_count": len(state.scenes),
        "timing": state.timing is not None,
        "voiceover_alignment": state.voiceover_alignment is not None,
        "clip_count": len(state.clips.clips) if state.clips is not None else 0,
        "asset_decisions": state.asset_decisions is not None,
        "assets": state.assets is not None,
        "continuity": state.continuity is not None,
        "copy": state.copy is not None,
        "visual_quality": state.visual_quality is not None,
        "template_direction": state.template_direction is not None,
        "template_usage": state.template_usage is not None,
        "templates": state.templates is not None,
        "render": state.render is not None,
        "assembly": state.assembly is not None,
        "review": state.review is not None,
        "approval": state.approval is not None,
        "artifact_count": len(state.artifact_registry.artifacts),
        "artifact_keys": sorted(state.artifacts.keys()),
    }


def _completed_stage_names(context: PipelineContext) -> tuple[str, ...]:
    pipeline_dir = context.project.pipeline_dir
    if not pipeline_dir.exists():
        return ()
    stage_names: list[str] = []
    for path in sorted(pipeline_dir.glob("*/state.json")):
        if path.parent.name == "latest":
            continue
        stage_names.append(path.parent.name)
    return tuple(stage_names)


def _available_plan_names(context: PipelineContext) -> tuple[str, ...]:
    plans_dir = context.project.plans_dir
    if not plans_dir.exists():
        return ()
    return tuple(path.name for path in sorted(plans_dir.glob("*.json")))


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _state_with_attr(state: PipelineState, attr: str, value: Any) -> PipelineState:
    if attr == "episode":
        return state.with_episode(value)
    if attr == "production_brief":
        return state.with_production_brief(value)
    if attr == "research":
        return state.with_research(value)
    if attr == "editorial":
        return state.with_editorial(value)
    if attr == "script":
        return state.with_script(value)
    if attr == "voiceover_chunks":
        return state.with_voiceover_chunks(value)
    if attr == "timing":
        return state.with_timing(value)
    if attr == "voiceover_alignment":
        return state.with_voiceover_alignment(value)
    if attr == "clips":
        return state.with_clips(value)
    if attr == "template_timing":
        return state.with_template_timing(value)
    if attr == "asset_decisions":
        return state.with_asset_decisions(value)
    if attr == "assets":
        return state.with_assets(value)
    if attr == "continuity":
        return state.with_continuity(value)
    if attr == "copy":
        return state.with_copy(value)
    if attr == "visual_quality":
        return state.with_visual_quality(value)
    if attr == "template_direction":
        return state.with_template_direction(value)
    if attr == "template_usage":
        return state.with_template_usage(value)
    if attr == "templates":
        return state.with_templates(value)
    if attr == "render":
        return state.with_render(value)
    if attr == "assembly":
        return state.with_assembly(value)
    if attr == "review":
        return state.with_review(value)
    if attr == "approval":
        return state.with_approval(value)
    raise PipelineRehydrationError(f"Unsupported pipeline state attribute {attr!r}.")


def _rehydrate_artifact_registry(context: PipelineContext, state: PipelineState) -> PipelineState:
    updated = state
    if state.timing is not None and state.timing.voiceover is not None:
        voiceover = state.timing.voiceover
        updated = updated.with_registered_artifact(
            ArtifactRef(
                artifact_id=voiceover.asset_id,
                path=_project_path(context, voiceover.path),
                kind="voiceover",
                stage="voiceover",
                metadata={
                    **voiceover.metadata,
                    "duration_sec": voiceover.duration_sec,
                    "provider": voiceover.provider,
                    "rehydrated": True,
                },
            )
        )

    if state.assets is not None:
        for asset in state.assets.assets:
            updated = updated.with_registered_artifact(
                ArtifactRef(
                    artifact_id=asset.asset_id,
                    path=_project_path(context, asset.path),
                    kind=asset.kind,
                    stage="assets",
                    metadata={
                        **asset.metadata,
                        "scene_id": asset.scene_id,
                        "beat_id": asset.beat_id,
                        "status": asset.status,
                        "duration_sec": asset.duration_sec,
                        "rehydrated": True,
                    },
                )
            )

    if state.render is not None:
        for job in state.render.jobs:
            output_path = _project_path(context, job.output_path)
            if job.status != "rendered" and not output_path.exists():
                continue
            updated = updated.with_registered_artifact(
                ArtifactRef(
                    artifact_id=job.job_id,
                    path=output_path,
                    kind="render",
                    stage="render",
                    metadata={
                        "renderer": job.renderer,
                        "scene_id": job.scene_id,
                        "status": job.status,
                        "template_assignment_id": job.template_assignment_id,
                        "rehydrated": True,
                    },
                )
            )

    if state.assembly is not None:
        output_path = _project_path(context, state.assembly.output_path)
        if output_path.exists():
            updated = updated.with_registered_artifact(
                ArtifactRef(
                    artifact_id="assembly-final",
                    path=output_path,
                    kind="video",
                    stage="assembly",
                    metadata={"rehydrated": True},
                )
            )
    return updated


def _project_path(context: PipelineContext, value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return context.project.root / path


def _dataclass_from_dict(model: type[Any], data: Any) -> Any:
    if not is_dataclass(model):
        return data
    if not isinstance(data, dict):
        raise PipelineRehydrationError(f"{model.__name__} must be loaded from an object.")
    field_map = {field.name: field for field in fields(model)}
    type_hints = get_type_hints(model)
    unknown = sorted(set(data) - set(field_map))
    if unknown:
        raise PipelineRehydrationError(f"{model.__name__} contains unknown field(s): {', '.join(unknown)}.")
    values: dict[str, Any] = {}
    for name, field in field_map.items():
        if name not in data:
            if field.default is not MISSING or field.default_factory is not MISSING:  # type: ignore[comparison-overlap]
                continue
            raise PipelineRehydrationError(f"{model.__name__} is missing required field {name!r}.")
        values[name] = _coerce_value(type_hints.get(name, field.type), data[name])
    return model(**values)


def _coerce_value(annotation: Any, value: Any) -> Any:
    origin = get_origin(annotation)
    args = get_args(annotation)
    if annotation is Any:
        return value
    if origin in (UnionType, getattr(__import__("typing"), "Union")):
        if value is None and type(None) in args:
            return None
        non_none_args = tuple(arg for arg in args if arg is not type(None))
        for arg in non_none_args:
            try:
                return _coerce_value(arg, value)
            except (TypeError, PipelineRehydrationError):
                continue
        return value
    if origin is tuple:
        item_type = args[0] if args else Any
        if value is None:
            return ()
        if not isinstance(value, list):
            raise PipelineRehydrationError("Tuple fields must be loaded from lists.")
        return tuple(_coerce_value(item_type, item) for item in value)
    if origin is dict:
        return dict(value or {})
    if origin is list:
        item_type = args[0] if args else Any
        return [_coerce_value(item_type, item) for item in value or []]
    if origin is not None:
        return value
    if isinstance(annotation, type) and is_dataclass(annotation):
        return _dataclass_from_dict(annotation, value)
    return value
