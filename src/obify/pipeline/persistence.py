from __future__ import annotations

import json
import re
from dataclasses import MISSING, dataclass, fields, is_dataclass, replace
from pathlib import Path
from types import UnionType
from typing import Any, get_args, get_origin, get_type_hints

from obify.domain import (
    ApprovalRecord,
    AssemblyPlan,
    AssetDecisionPlan,
    AssetPlan,
    CharacterProfile,
    CharacterPlan,
    Clip,
    ClipPlan,
    ContinuityBinding,
    ContinuityPlan,
    EditorialPlan,
    EpisodePlan,
    EpisodeStrategyBrief,
    MarketCreativeStrategy,
    MotionPlan,
    ProductionBrief,
    PublishPackage,
    ResearchDossier,
    RetentionPlan,
    RenderPlan,
    ReviewReport,
    ScenePlan,
    ScriptPlan,
    ScriptSegment,
    StrategyQualityReport,
    TimingPlan,
    VoiceoverAlignment,
    VoiceoverChunkPlan,
    VisualPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.graph import (
    PIPELINE_STAGE_GRAPH_VERSION,
)
from obify.pipeline.state import PipelineState
from obify.motion.providers.depthflow.presets import DEPTHFLOW_PRESET_LIBRARY_VERSION
from obify.storage import ArtifactRef


PLAN_ATTRS: tuple[tuple[str, str], ...] = (
    ("episode", "episode-plan"),
    ("production_brief", "production-brief"),
    ("research", "research-dossier"),
    ("retention", "retention-plan"),
    ("editorial", "editorial-plan"),
    ("script", "script-plan"),
    ("voiceover_chunks", "voiceover-chunk-plan"),
    ("timing", "timing-plan"),
    ("voiceover_alignment", "voiceover-alignment"),
    ("clips", "clip-plan"),
    ("visual_plan", "visual-plan"),
    ("asset_decisions", "asset-decision-plan"),
    ("assets", "asset-plan"),
    ("character_plan", "character-plan"),
    ("continuity", "continuity-plan"),
    ("motion", "motion-plan"),
    ("render", "render-plan"),
    ("assembly", "assembly-plan"),
    ("review", "review-report"),
    ("approval", "approval-record"),
    ("publish_package", "publish-package"),
)


PERSISTED_ARTIFACTS_PLAN = "pipeline-artifacts"
ARTIFACT_LOADERS: dict[str, type[Any]] = {
    "episode_strategy_brief": EpisodeStrategyBrief,
    "market_creative_strategy": MarketCreativeStrategy,
    "strategy_quality_report": StrategyQualityReport,
}


PLAN_LOADERS: tuple[tuple[str, str, type[Any]], ...] = (
    ("episode", "episode-plan", EpisodePlan),
    ("production_brief", "production-brief", ProductionBrief),
    ("research", "research-dossier", ResearchDossier),
    ("retention", "retention-plan", RetentionPlan),
    ("editorial", "editorial-plan", EditorialPlan),
    ("script", "script-plan", ScriptPlan),
    ("voiceover_chunks", "voiceover-chunk-plan", VoiceoverChunkPlan),
    ("timing", "timing-plan", TimingPlan),
    ("voiceover_alignment", "voiceover-alignment", VoiceoverAlignment),
    ("clips", "clip-plan", ClipPlan),
    ("visual_plan", "visual-plan", VisualPlan),
    ("asset_decisions", "asset-decision-plan", AssetDecisionPlan),
    ("assets", "asset-plan", AssetPlan),
    ("character_plan", "character-plan", CharacterPlan),
    ("continuity", "continuity-plan", ContinuityPlan),
    ("motion", "motion-plan", MotionPlan),
    ("render", "render-plan", RenderPlan),
    ("assembly", "assembly-plan", AssemblyPlan),
    ("review", "review-report", ReviewReport),
    ("approval", "approval-record", ApprovalRecord),
    ("publish_package", "publish-package", PublishPackage),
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
        context.ensure_structure()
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
    stage_graph_version: int = PIPELINE_STAGE_GRAPH_VERSION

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
    graph_version = (
        latest.get("stage_graph_version") if latest else PIPELINE_STAGE_GRAPH_VERSION
    )
    if graph_version != PIPELINE_STAGE_GRAPH_VERSION:
        raise PipelineRehydrationError(
            f"Unsupported pipeline graph version {graph_version!r}; expected "
            f"{PIPELINE_STAGE_GRAPH_VERSION}."
        )
    state_index = latest.get("state") if isinstance(latest.get("state"), dict) else {}
    return PipelineResumeSnapshot(
        project_root=context.project.root,
        latest_stage=latest_stage,
        completed_stages=_completed_stage_names(context),
        available_plans=_available_plan_names(context),
        state_index=state_index,
        stage_graph_version=graph_version,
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
    artifacts_path = context.cache.plan_artifact(PERSISTED_ARTIFACTS_PLAN)
    if artifacts_path.exists():
        artifact_payload = _read_json(artifacts_path)
        raw_artifacts = (
            artifact_payload.get("artifacts") if isinstance(artifact_payload, dict) else None
        )
        if not isinstance(raw_artifacts, dict):
            raise PipelineRehydrationError(f"{artifacts_path} must contain an artifacts mapping.")
        for name, value in raw_artifacts.items():
            model = ARTIFACT_LOADERS.get(str(name))
            if model is not None and isinstance(value, dict):
                value = _dataclass_from_dict(model, value)
            state = state.with_artifact(str(name), value)

    script_quality_path = context.cache.plan_artifact("script-quality")
    if script_quality_path.exists() and "script_quality" not in state.artifacts:
        state = state.with_artifact("script_quality", _read_json(script_quality_path))
    character_reference_path = context.cache.plan_artifact("character-reference-plan")
    if character_reference_path.exists():
        character_reference = _read_json(character_reference_path)
        state = state.with_artifact(
            "character_reference",
            {
                "path": context.project.relative_path(character_reference_path),
                "generated_count": int(character_reference.get("generated_count") or 0),
                "generated_character_ids": tuple(
                    character_reference.get("generated_character_ids") or ()
                ),
            },
        )
    state = _invalidate_legacy_depthflow_state(context, state)
    return _rehydrate_artifact_registry(context, state)


def _invalidate_legacy_depthflow_state(
    context: PipelineContext, state: PipelineState
) -> PipelineState:
    motion_settings = (
        context.settings.get("motion") if isinstance(context.settings.get("motion"), dict) else {}
    )
    provider = str(motion_settings.get("provider") or "depthflow").strip().lower()
    if motion_settings.get("enabled") is not True or provider != "depthflow":
        return state
    if state.motion is None or (
        state.motion.metadata.get("preset_library_version") == DEPTHFLOW_PRESET_LIBRARY_VERSION
    ):
        return state
    return replace(
        state,
        motion=None,
        render=None,
        assembly=None,
        review=None,
        approval=None,
        publish_package=None,
    )


def _write_stage_snapshot(
    context: PipelineContext, state: PipelineState, *, stage_name: str
) -> None:
    context.manifests.write_json(
        context.cache.pipeline_artifact(stage_name),
        {
            "stage": stage_name,
            "stage_graph_version": PIPELINE_STAGE_GRAPH_VERSION,
            "state": _state_index(state),
        },
    )


def _write_plan_snapshots(
    context: PipelineContext, state: PipelineState, *, prune_missing: bool = True
) -> None:
    if state.scenes:
        context.manifests.write_json(
            context.cache.plan_artifact("scene-plan"), {"scenes": state.scenes}
        )
    for attr, artifact_name in PLAN_ATTRS:
        value = getattr(state, attr)
        path = context.cache.plan_artifact(artifact_name)
        if value is not None:
            context.manifests.write_json(path, value)
            if attr == "script":
                _write_script_markdown(context, value)
            if attr == "research":
                _write_research_sources_markdown(context, value)
            if attr == "publish_package":
                from obify.quality.publisher import write_publish_handoff

                write_publish_handoff(context, value)
        elif prune_missing and path.exists():
            path.unlink()
            if attr == "script":
                script_md = context.project.root / "script.md"
                if script_md.exists():
                    script_md.unlink()
                production_notes = context.project.root / "production-notes.md"
                if production_notes.exists():
                    production_notes.unlink()
                stale_cache_script = context.project.plans_dir / "script.md"
                if stale_cache_script.exists():
                    stale_cache_script.unlink()
            if attr == "research":
                research_sources = context.project.root / "research-sources.md"
                if research_sources.exists():
                    research_sources.unlink()

    artifacts_path = context.cache.plan_artifact(PERSISTED_ARTIFACTS_PLAN)
    if state.artifacts:
        context.manifests.write_json(
            artifacts_path,
            {"artifacts": state.artifacts},
        )
    elif prune_missing and artifacts_path.exists():
        artifacts_path.unlink()


def _write_pipeline_state(
    context: PipelineContext, state: PipelineState, *, stage_name: str
) -> None:
    context.manifests.write_json(
        context.cache.pipeline_artifact("latest"),
        {
            "stage": stage_name,
            "stage_graph_version": PIPELINE_STAGE_GRAPH_VERSION,
            "state": _state_index(state),
        },
    )


def _write_script_markdown(context: PipelineContext, script: ScriptPlan) -> None:
    path = context.project.root / "script.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_script_markdown(script), encoding="utf-8")
    notes_path = context.project.root / "production-notes.md"
    notes_path.write_text(_production_notes_markdown(script), encoding="utf-8")
    stale_cache_script = context.project.plans_dir / "script.md"
    if stale_cache_script.exists():
        stale_cache_script.unlink()


def _write_research_sources_markdown(context: PipelineContext, research: ResearchDossier) -> None:
    path = context.project.root / "research-sources.md"
    lines: list[str] = [
        f"# {_clean_export_text(research.topic or 'Research Sources')}",
        "",
        "## Claims",
        "",
    ]
    if research.claims:
        for claim in research.claims:
            lines.append(f"### {_clean_export_text(claim.claim_id)}")
            lines.append("")
            lines.append(_clean_export_text(claim.text))
            if claim.source_ids:
                lines.append("")
                lines.append(f"Sources: {_inline_value(claim.source_ids)}")
            lines.append("")
    else:
        lines.extend(("No normalized claims were available.", ""))
    lines.extend(("## Sources", ""))
    if research.sources:
        for source in research.sources:
            title = _clean_export_text(source.title or source.source_id)
            lines.append(f"### {_clean_export_text(source.source_id)} - {title}")
            if source.url:
                lines.append("")
                lines.append(_clean_export_text(source.url))
            if source.publisher:
                lines.append("")
                lines.append(f"Publisher: {_clean_export_text(source.publisher)}")
            lines.append("")
    else:
        lines.extend(("No normalized sources were available.", ""))
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _script_markdown(script: ScriptPlan) -> str:
    lines: list[str] = [
        f"# {_clean_export_text(script.title)}",
        "",
    ]
    if script.synopsis:
        lines.extend(("## Synopsis", "", _creator_text(script.synopsis), ""))
    retention_lines = _retention_markdown_lines(script)
    if retention_lines:
        lines.extend(("## Retention Spine", ""))
        lines.extend(retention_lines)
        lines.append("")
    quality_lines = _script_quality_markdown_lines(script)
    if quality_lines:
        lines.extend(("## Quality Snapshot", ""))
        lines.extend(quality_lines)
        lines.append("")
    lines.extend(("## Script", ""))
    for index, segment in enumerate(script.segments, start=1):
        title = _creator_scene_title(segment, index)
        lines.extend((f"### Scene {index}: {title}", ""))
        if segment.estimated_duration_sec:
            lines.append(f"Duration: {segment.estimated_duration_sec:.1f}s")
        if segment.speaker:
            lines.append(f"Voice: {_clean_export_text(segment.speaker)}")
        if segment.estimated_duration_sec or segment.speaker:
            lines.append("")
        lines.extend(("Narration:", "", _creator_text(segment.text), ""))
        visual = _creator_text(segment.metadata.get("visual_anchor") if segment.metadata else "")
        if visual:
            lines.extend(("Visual Direction:", "", visual, ""))
        on_screen = _on_screen_text(segment)
        if on_screen:
            lines.extend(("On-Screen Text:", "", on_screen, ""))
        sound = _sound_text(segment)
        if sound:
            lines.extend(("Sound:", "", sound, ""))
        notes = _creator_notes(segment)
        if notes:
            lines.extend(("Notes:", ""))
            lines.extend(f"- {note}" for note in notes)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _production_notes_markdown(script: ScriptPlan) -> str:
    lines: list[str] = [
        f"# {_clean_export_text(script.title)} - Production Notes",
        "",
    ]
    if script.metadata:
        lines.extend(("## Plan Summary", ""))
        for key in (
            "source",
            "research_status",
            "estimated_duration_sec",
            "target_duration_sec",
            "duration_ratio",
            "duration_fit",
            "compliance_status",
            "compliance_score",
            "compliance_summary",
            "compliance_repair_attempted",
            "compliance_selected_candidate",
        ):
            if key in script.metadata and script.metadata[key] not in (None, "", (), []):
                lines.append(f"- **{_human_label(key)}:** {_inline_value(script.metadata[key])}")
        lines.append("")
    lines.extend(("## Scene Notes", ""))
    for index, segment in enumerate(script.segments, start=1):
        lines.extend((f"### Scene {index}: {_creator_scene_title(segment, index)}", ""))
        if segment.segment_id:
            lines.append(f"- **Segment ID:** {_clean_export_text(segment.segment_id)}")
        if segment.scene_id:
            lines.append(f"- **Scene ID:** {_clean_export_text(segment.scene_id)}")
        metadata_lines = _technical_segment_metadata_lines(segment)
        lines.extend(metadata_lines)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _retention_markdown_lines(script: ScriptPlan) -> list[str]:
    retention = script.metadata.get("retention") if isinstance(script.metadata, dict) else None
    if not isinstance(retention, dict):
        return []
    fields = (
        ("core_question", "Core Question"),
        ("opening_hook", "Opening Hook"),
        ("viewer_implication", "Viewer Implication"),
        ("closing_payoff", "Closing Payoff"),
        ("direct_address_guidance", "Direct Address"),
    )
    lines: list[str] = []
    for key, label in fields:
        value = _creator_text(retention.get(key))
        if value:
            lines.append(f"- **{label}:** {value}")
    ladder = retention.get("reveal_ladder")
    if isinstance(ladder, (list, tuple)) and ladder:
        lines.append("- **Reveal Ladder:**")
        lines.extend(f"  - {_creator_text(item)}" for item in ladder if str(item).strip())
    return lines


def _script_quality_markdown_lines(script: ScriptPlan) -> list[str]:
    metadata = script.metadata or {}
    status = metadata.get("script_quality_status")
    score = metadata.get("script_quality_score")
    findings = metadata.get("script_quality_findings")
    lines: list[str] = []
    if status not in (None, "", (), []):
        lines.append(f"- **Status:** {_inline_value(status)}")
    if score not in (None, "", (), []):
        lines.append(f"- **Score:** {_inline_value(score)}")
    if isinstance(findings, (list, tuple)) and findings:
        lines.append(f"- **Findings:** {_inline_value(findings)}")
    compliance_status = metadata.get("compliance_status")
    if compliance_status:
        lines.append(f"- **Instruction Compliance:** {_inline_value(compliance_status)}")
    if metadata.get("compliance_score") is not None:
        lines.append(
            f"- **Instruction Compliance Score:** {_inline_value(metadata.get('compliance_score'))}"
        )
    violations = metadata.get("compliance_violations")
    if isinstance(violations, (list, tuple)) and violations:
        lines.append(f"- **Instruction Risks:** {_inline_value(violations)}")
    return lines


def _technical_segment_metadata_lines(segment: ScriptSegment) -> list[str]:
    metadata = segment.metadata or {}
    fields = (
        ("visual_anchor", "Visual"),
        ("source_ids", "Sources"),
        ("claim_ids", "Claims"),
        ("character_ids", "Characters"),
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


def _creator_scene_title(segment: ScriptSegment, index: int) -> str:
    metadata = segment.metadata or {}
    for key in ("lower_third", "scene_title", "title_card"):
        value = _clean_export_text(metadata.get(key))
        if value and len(value) <= 72 and ":" not in value:
            return value
    if index == 1 and _clean_export_text(metadata.get("title_card")):
        return "Opening"
    for key in ("visual_anchor", "viewer_question", "tension"):
        value = _short_scene_title(metadata.get(key))
        if value:
            return value
    value = _short_scene_title(segment.text)
    if value:
        return value
    return f"Scene {index}"


def _short_scene_title(value: Any) -> str:
    text = _clean_export_text(value)
    if not text:
        return ""
    text = re.sub(r"\[[^\]]+\]", " ", text)
    text = re.sub(r"\bclaim-\d+\b", " ", text)
    sentences = [
        item.strip(" .?!:;,-")
        for item in re.split(r"(?<=[.!?])\s+|[.;:]", text)
        if item.strip(" .?!:;,-")
    ]
    for sentence in sentences:
        words = sentence.split()
        if len(words) < 4:
            continue
        if len(words) > 8:
            sentence = " ".join(words[:8]).rstrip(",.;:") + "..."
        return sentence[0].upper() + sentence[1:]
    return ""


def _on_screen_text(segment: ScriptSegment) -> str:
    metadata = segment.metadata or {}
    items: list[str] = []
    title_card = _creator_text(metadata.get("title_card"))
    lower_third = _creator_text(metadata.get("lower_third"))
    if title_card:
        items.append(f"Title card: {title_card}")
    if lower_third:
        items.append(f"Lower third: {lower_third}")
    return "\n".join(items)


def _sound_text(segment: ScriptSegment) -> str:
    metadata = segment.metadata or {}
    items: list[str] = []
    music = _creator_text(metadata.get("music_note"))
    sfx = _creator_text(metadata.get("sfx_note"))
    if music:
        items.append(f"Music: {music}")
    if sfx:
        items.append(f"SFX: {sfx}")
    return "\n".join(items)


def _creator_notes(segment: ScriptSegment) -> list[str]:
    metadata = segment.metadata or {}
    notes: list[str] = []
    timing_risk = _creator_text(metadata.get("timing_risk"))
    if timing_risk:
        notes.append(timing_risk)
    return notes


def _inline_value(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return ", ".join(_clean_export_text(item) for item in value if str(item).strip())
    if isinstance(value, dict):
        return ", ".join(
            f"{key}={_clean_export_text(item)}"
            for key, item in value.items()
            if item not in (None, "", (), [])
        )
    return _clean_export_text(value)


def _human_label(value: str) -> str:
    return value.replace("_", " ").title()


def _clean_export_text(value: Any) -> str:
    text = str(value or "").strip()
    text = text.replace("\ufeff", "").replace("ï»¿", "")
    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2014": " - ",
        "\u2013": "-",
        "\u2011": "-",
        "\u2026": "...",
        "â€™": "'",
        "â€˜": "'",
        "â€œ": '"',
        "â€": '"',
        "â€”": "-",
        "â€“": "-",
        "â€¦": "...",
        "Â ": " ",
        "Â": "",
    }
    for bad, good in replacements.items():
        text = text.replace(bad, good)
    return text


def _creator_text(value: Any) -> str:
    text = _clean_export_text(value)
    text = re.sub(r"\s*\[claim-\d+\]", "", text)
    return " ".join(text.splitlines()).strip() if "\n" not in text.strip("\n") else text.strip()


def _state_index(state: PipelineState) -> dict[str, Any]:
    return {
        "episode": state.episode is not None,
        "production_brief": state.production_brief is not None,
        "research": state.research is not None,
        "retention": state.retention is not None,
        "editorial": state.editorial is not None,
        "script": state.script is not None,
        "scene_count": len(state.scenes),
        "timing": state.timing is not None,
        "voiceover_alignment": state.voiceover_alignment is not None,
        "clip_count": len(state.clips.clips) if state.clips is not None else 0,
        "asset_decisions": state.asset_decisions is not None,
        "assets": state.assets is not None,
        "character_plan": state.character_plan is not None,
        "continuity": state.continuity is not None,
        "motion": state.motion is not None,
        "motion_clip_count": len(state.motion.clips) if state.motion is not None else 0,
        "render": state.render is not None,
        "assembly": state.assembly is not None,
        "review": state.review is not None,
        "approval": state.approval is not None,
        "publish_package": state.publish_package is not None,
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
        if path.parent.name not in stage_names:
            stage_names.append(path.parent.name)
    return tuple(stage_names)


def _available_plan_names(context: PipelineContext) -> tuple[str, ...]:
    plans_dir = context.project.plans_dir
    if not plans_dir.exists():
        return ()
    internal_names = {f"{PERSISTED_ARTIFACTS_PLAN}.json"}
    return tuple(
        path.name for path in sorted(plans_dir.glob("*.json")) if path.name not in internal_names
    )


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _state_with_attr(state: PipelineState, attr: str, value: Any) -> PipelineState:
    if attr == "episode":
        return state.with_episode(value)
    if attr == "production_brief":
        return state.with_production_brief(value)
    if attr == "research":
        return state.with_research(value)
    if attr == "retention":
        return state.with_retention(value)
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
    if attr == "visual_plan":
        return state.with_visual_plan(value)
    if attr == "asset_decisions":
        return state.with_asset_decisions(value)
    if attr == "assets":
        return state.with_assets(value)
    if attr == "character_plan":
        return state.with_character_plan(value)
    if attr == "continuity":
        return state.with_continuity(value)
    if attr == "motion":
        return state.with_motion(value)
    if attr == "render":
        return state.with_render(value)
    if attr == "assembly":
        return state.with_assembly(value)
    if attr == "review":
        return state.with_review(value)
    if attr == "approval":
        return state.with_approval(value)
    if attr == "publish_package":
        return state.with_publish_package(value)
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

    if state.motion is not None:
        for clip in state.motion.clips:
            if clip.status != "rendered":
                continue
            output_path = _project_path(context, clip.output_path)
            if not output_path.exists():
                continue
            updated = updated.with_registered_artifact(
                ArtifactRef(
                    artifact_id=f"motion:{clip.clip_id}",
                    path=output_path,
                    kind="motion",
                    stage="motion_render",
                    metadata={
                        "clip_id": clip.clip_id,
                        "source_asset_id": clip.source_asset_id,
                        "provider": clip.provider,
                        "duration_sec": clip.duration_sec,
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
    data = _migrate_legacy_dataclass_payload(model, data)
    field_map = {field.name: field for field in fields(model)}
    type_hints = get_type_hints(model)
    unknown = sorted(set(data) - set(field_map))
    if unknown:
        raise PipelineRehydrationError(
            f"{model.__name__} contains unknown field(s): {', '.join(unknown)}."
        )
    values: dict[str, Any] = {}
    for name, field in field_map.items():
        if name not in data:
            if field.default is not MISSING or field.default_factory is not MISSING:  # type: ignore[comparison-overlap]
                continue
            raise PipelineRehydrationError(f"{model.__name__} is missing required field {name!r}.")
        values[name] = _coerce_value(type_hints.get(name, field.type), data[name])
    return model(**values)


def _migrate_legacy_dataclass_payload(model: type[Any], data: dict[str, Any]) -> dict[str, Any]:
    legacy_character_reference_keys = ("character_reference_mode", "character_reference_rule")
    if model is Clip:
        present = {key: data[key] for key in legacy_character_reference_keys if key in data}
        if present:
            migrated = dict(data)
            metadata = dict(migrated.get("metadata") or {})
            for key, value in present.items():
                metadata.setdefault(key, value)
                migrated.pop(key, None)
            migrated["metadata"] = metadata
            return migrated
    if model in (CharacterProfile, ContinuityBinding) and any(
        key in data for key in legacy_character_reference_keys
    ):
        migrated = dict(data)
        for key in legacy_character_reference_keys:
            migrated.pop(key, None)
        return migrated
    return data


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
