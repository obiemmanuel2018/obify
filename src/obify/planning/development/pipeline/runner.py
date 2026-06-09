from __future__ import annotations

import re
from dataclasses import asdict, replace
from typing import Any

from obify.core.settings import PlanningSettings
from obify.editorial.artifacts import (
    default_editorial_artifact_dir,
    write_editorial_verification,
)
from obify.editorial.profiles import resolve_request_profiles
from obify.editorial.verification import EditorialVerificationError, verify_scene_writer_artifact
from obify.media.artifacts import default_media_artifact_dir, write_media_resolution
from obify.media.resolution import MediaResolutionError, resolve_media, validate_visual_media_usage
from obify.planning.development.agents import RoleAgentProvider, resolve_stage_prompt, run_role_agent
from obify.planning.development.agents.producer import run as producer
from obify.planning.development.agents.scene_writer import run as scene_writer
from obify.planning.development.agents.sound_music_designer import run as sound_music_designer
from obify.planning.development.agents.story_editor import run as story_editor
from obify.planning.development.agents.visual_director import run as visual_director
from obify.planning.development.assembly import assemble_developed_script
from obify.planning.development.models import DevelopedScript, StoryDevelopmentRequest
from obify.planning.development.pipeline.artifacts import (
    default_artifact_dir,
    read_stage_artifact,
    write_stage_artifact,
)
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult
from obify.planning.development.pipeline.qa import (
    attempt_deterministic_repair,
    qa_report_payload,
    run_chain_qa,
)
from obify.planning.development.pipeline.shards import run_visual_director_scene_shards
from obify.planning.development.validation.normalizer import normalize_developed_script_budgets

ROLE_AGENT_SPECS = (
    ("01-producer.json", "producer", producer.SPEC, producer.run),
    ("02-story-editor.json", "story_editor", story_editor.SPEC, story_editor.run),
    ("03-scene-writer.json", "scene_writer", scene_writer.SPEC, scene_writer.run),
    ("04-visual-director.json", "visual_director", visual_director.SPEC, visual_director.run),
    ("05-sound-music-designer.json", "sound_music_designer", sound_music_designer.SPEC, sound_music_designer.run),
)
DEVELOPMENT_STAGE_SPECS = ROLE_AGENT_SPECS
DEVELOPMENT_STAGE_NAMES = tuple(role for _, role, _, _ in ROLE_AGENT_SPECS)
DEFAULT_AGENTIC_STAGE_NAMES = DEVELOPMENT_STAGE_NAMES
DEVELOPMENT_CACHE_VERSION = "role-agent-development-v13"


class DevelopmentPipelineError(ValueError):
    pass


class DevelopmentPipelineRunner:
    def __init__(
        self,
        settings: PlanningSettings | None = None,
        stream_callback: Any | None = None,
        stage_provider: RoleAgentProvider | None = None,
        agentic_stages: set[str] | None = None,
    ):
        self.settings = settings or PlanningSettings()
        self._stream_callback = stream_callback
        self._stage_provider = stage_provider
        self._agentic_stages = set(agentic_stages or ())

    def run(self, request: StoryDevelopmentRequest) -> DevelopedScript:
        cache_dir = default_artifact_dir(request.path)
        content_profile, format_profile = resolve_request_profiles(request)
        write_stage_artifact(
            cache_dir,
            "development.input.json",
            {
                "path": request.path,
                "title": request.title,
                "frontmatter": request.frontmatter,
                "target_duration": request.target_duration,
                "tone": request.tone,
                "visual_style": request.visual_style,
                "audience": request.audience,
                "constraints": request.constraints,
                "body": request.body,
                "content_mode": request.content_mode,
                "format_profile": request.format_profile,
                "topic": request.topic,
                "source_material": request.source_material,
                "reporting_cutoff": request.reporting_cutoff,
                "metadata": request.metadata,
                "research_dossier": request.research_dossier,
                "media_approvals": request.media_approvals,
                "resolved_profiles": {
                    "content": asdict(content_profile),
                    "format": asdict(format_profile),
                },
            },
        )

        context = DevelopmentChainContext(request=request)
        cache_prefix_is_valid = True
        for filename, role_name, spec, fallback in ROLE_AGENT_SPECS:
            self._emit_stage("development_role_start", filename, role_name)
            if role_name == "visual_director":
                context = _with_media_resolution(context)
            artifact = _read_cached_stage(cache_dir, filename, role_name) if cache_prefix_is_valid else None
            if artifact is not None:
                self._emit_stage("development_role_cached", filename, artifact.stage)
            else:
                cache_prefix_is_valid = False
                spec = resolve_stage_prompt(role_name, self.settings)
                provider = self._stage_provider if role_name in self._agentic_stages else None
                allow_fallback = (
                    self.settings.development.allow_deterministic_fallback
                    or (
                        self._stage_provider is not None
                        and role_name not in self._agentic_stages
                    )
                )
                if role_name == "visual_director":
                    artifact = run_visual_director_scene_shards(
                        context=context,
                        settings=self.settings,
                        spec=spec,
                        provider=provider,
                        fallback=fallback,
                        cache_dir=cache_dir,
                        cache_version=DEVELOPMENT_CACHE_VERSION,
                        stream_callback=self._stream_callback,
                        allow_fallback=allow_fallback,
                    )
                else:
                    artifact = run_role_agent(
                        spec,
                        context,
                        self.settings,
                        provider,
                        fallback,
                        stream_callback=self._stream_callback,
                        allow_fallback=allow_fallback,
                    )
            if role_name == "visual_director":
                _validate_visual_media_artifact(context, artifact)
            context = context.add(artifact)
            write_stage_artifact(cache_dir, filename, _public_artifact(artifact))
            self._emit_stage("development_role_complete", filename, artifact.stage)
            if role_name == "scene_writer":
                context = _with_editorial_verification(context)
            if role_name == "visual_director":
                context = _with_media_resolution(context)

        script = normalize_developed_script_budgets(
            assemble_developed_script(context),
            settings=self.settings,
        )
        assembly_artifact = StageResult(
            stage="script_assembly",
            summary=f"Assembled DevelopedScript with {len(script.scenes)} scene(s).",
            data={
                "title": script.title,
                "scene_count": len(script.scenes),
                "character_count": len(script.characters),
            },
        )
        context = context.add(assembly_artifact).with_script(script)
        write_stage_artifact(cache_dir, "06-script-assembly.json", _public_artifact(assembly_artifact))

        report = run_chain_qa(context, self.settings)
        if not report.ok and self.settings.max_repair_attempts > 0:
            for _ in range(self.settings.max_repair_attempts):
                context, report = attempt_deterministic_repair(context, self.settings, report)
                if report.ok:
                    break
        write_stage_artifact(cache_dir, "development.qa.json", qa_report_payload(report))
        if not report.ok:
            write_stage_artifact(
                cache_dir,
                "development.error.json",
                {"error": "; ".join(report.errors), "stage": "chain_qa", "qa": qa_report_payload(report)},
            )
            raise DevelopmentPipelineError("; ".join(report.errors))

        method = "role_agent_pipeline"
        write_stage_artifact(
            cache_dir,
            "development.raw.json",
            {
                "method": method,
                "agentic_stages": sorted(self._agentic_stages),
                "artifacts": [_public_artifact(item) for item in context.artifacts],
                "qa": qa_report_payload(report),
            },
        )
        return _stamp_chain_metadata(context.developed_script, qa_report_payload(report), method=method)

    def _emit_stage(self, event: str, artifact: str, stage: str | None = None) -> None:
        if self._stream_callback is None:
            return
        self._stream_callback(
            {
                "provider": "development_chain",
                "event": event,
                "artifact": artifact,
                "stage": stage or artifact.removesuffix(".json"),
            }
        )


def run_development_chain(
    request: StoryDevelopmentRequest,
    settings: PlanningSettings | None = None,
    stream_callback: Any | None = None,
    stage_provider: RoleAgentProvider | None = None,
    agentic_stages: set[str] | None = None,
) -> DevelopedScript:
    return DevelopmentPipelineRunner(
        settings,
        stream_callback=stream_callback,
        stage_provider=stage_provider,
        agentic_stages=agentic_stages,
    ).run(request)


def run_development_pipeline(
    request: StoryDevelopmentRequest,
    settings: PlanningSettings | None = None,
    stream_callback: Any | None = None,
    stage_provider: RoleAgentProvider | None = None,
    agentic_stages: set[str] | None = None,
) -> DevelopedScript:
    return run_development_chain(
        request,
        settings=settings,
        stream_callback=stream_callback,
        stage_provider=stage_provider,
        agentic_stages=agentic_stages,
    )


def run_development_stage(
    request: StoryDevelopmentRequest,
    stage_name: str,
    *,
    settings: PlanningSettings | None = None,
    stream_callback: Any | None = None,
    stage_provider: RoleAgentProvider | None = None,
    allow_stale_prefix: bool = False,
) -> StageResult:
    """Run one development stage from locked cached predecessor artifacts."""

    selected_settings = settings or PlanningSettings()
    resolve_request_profiles(request)
    cache_dir = default_artifact_dir(request.path)
    context = DevelopmentChainContext(request=request)
    target = next(
        (item for item in ROLE_AGENT_SPECS if item[1] == stage_name),
        None,
    )
    if target is None:
        raise DevelopmentPipelineError(f"unknown development stage: {stage_name!r}")

    for filename, role_name, _, _ in ROLE_AGENT_SPECS:
        if role_name == stage_name:
            break
        artifact = _read_cached_stage(
            cache_dir,
            filename,
            role_name,
            allow_stale_version=allow_stale_prefix,
        )
        if artifact is None:
            raise DevelopmentPipelineError(
                f"cannot run {stage_name!r}: required cached predecessor "
                f"{filename!r} is missing, invalid, or stale"
            )
        context = context.add(artifact)
        if role_name == "scene_writer":
            context = _with_editorial_verification(context)
        if role_name == "visual_director":
            context = _with_media_resolution(context)

    if stage_name == "visual_director":
        context = _with_media_resolution(context)

    filename, role_name, _, fallback = target
    _emit_stage_event(stream_callback, "development_role_start", filename, role_name)
    spec = resolve_stage_prompt(role_name, selected_settings)
    if role_name == "visual_director":
        artifact = run_visual_director_scene_shards(
            context=context,
            settings=selected_settings,
            spec=spec,
            provider=stage_provider,
            fallback=fallback,
            cache_dir=cache_dir,
            cache_version=DEVELOPMENT_CACHE_VERSION,
            stream_callback=stream_callback,
            allow_fallback=selected_settings.development.allow_deterministic_fallback,
        )
    else:
        artifact = run_role_agent(
            spec,
            context,
            selected_settings,
            stage_provider,
            fallback,
            stream_callback=stream_callback,
            allow_fallback=selected_settings.development.allow_deterministic_fallback,
        )
    if role_name == "visual_director":
        _validate_visual_media_artifact(context, artifact)
    if role_name == "scene_writer":
        artifact = _repair_scene_writer_unbacked_quote_marks(context.request, artifact)
    write_stage_artifact(cache_dir, filename, _public_artifact(artifact))
    if role_name == "scene_writer":
        _with_editorial_verification(context.add(artifact))
    if role_name == "visual_director":
        _with_media_resolution(context.add(artifact))
    _emit_stage_event(stream_callback, "development_role_complete", filename, role_name)
    return artifact


DevelopmentChainError = DevelopmentPipelineError
DevelopmentChainRunner = DevelopmentPipelineRunner


def _public_artifact(artifact: StageResult) -> StageResult:
    data = {
        key: value
        for key, value in artifact.data.items()
        if key != "_developed_script"
    }
    data["cache_version"] = DEVELOPMENT_CACHE_VERSION
    return StageResult(stage=artifact.stage, summary=artifact.summary, data=data)


def _read_cached_stage(
    cache_dir,
    filename: str,
    stage_name: str,
    *,
    allow_stale_version: bool = False,
) -> StageResult | None:
    try:
        payload = read_stage_artifact(cache_dir, filename)
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("stage") != stage_name:
        return None
    summary = payload.get("summary")
    data = payload.get("data")
    if not isinstance(summary, str) or not summary.strip() or not isinstance(data, dict):
        return None
    cache_version = data.get("cache_version")
    if (
        not allow_stale_version
        and cache_version is not None
        and cache_version != DEVELOPMENT_CACHE_VERSION
    ):
        return None
    return StageResult(stage=stage_name, summary=summary, data=data)


def _emit_stage_event(
    stream_callback: Any | None,
    event: str,
    artifact: str,
    stage: str,
) -> None:
    if stream_callback is not None:
        stream_callback(
            {
                "provider": "development_chain",
                "event": event,
                "artifact": artifact,
                "stage": stage,
            }
        )


def _with_editorial_verification(
    context: DevelopmentChainContext,
) -> DevelopmentChainContext:
    scene_writer_data = next(
        (
            artifact.data
            for artifact in reversed(context.artifacts)
            if artifact.stage == "scene_writer"
        ),
        None,
    )
    if scene_writer_data is None:
        return context
    try:
        report = verify_scene_writer_artifact(context.request, scene_writer_data)
    except EditorialVerificationError as exc:
        write_editorial_verification(
            default_editorial_artifact_dir(context.request.path),
            exc.report,
        )
        raise DevelopmentPipelineError(f"editorial verification failed: {exc}") from exc
    write_editorial_verification(
        default_editorial_artifact_dir(context.request.path),
        report,
    )
    return context.add(
        StageResult(
            stage="editorial_verification",
            summary=(
                f"Editorial verification passed with {len(report.warnings)} warning(s)."
            ),
            data=report.to_dict(),
        )
    )


_QUOTE_MARK_RE = re.compile(r"[\"“”‘’â€œâ€â€˜â€™]")


def _repair_scene_writer_unbacked_quote_marks(
    request: StoryDevelopmentRequest,
    artifact: StageResult,
) -> StageResult:
    dossier = request.research_dossier
    quotes = dossier.get("quotes") if isinstance(dossier, dict) else None
    if quotes:
        return artifact
    scenes = artifact.data.get("scenes")
    if not isinstance(scenes, list):
        return artifact

    repaired_scenes: list[object] = []
    changed = False
    for scene in scenes:
        if not isinstance(scene, dict):
            repaired_scenes.append(scene)
            continue
        if scene.get("quote_ids"):
            repaired_scenes.append(scene)
            continue
        repaired_scene = dict(scene)
        for key in ("voiceover", "voiceover_tts"):
            value = repaired_scene.get(key)
            if isinstance(value, str) and _QUOTE_MARK_RE.search(value):
                repaired_scene[key] = _QUOTE_MARK_RE.sub("", value)
                changed = True
        repaired_scenes.append(repaired_scene)

    if not changed:
        return artifact
    return StageResult(
        stage=artifact.stage,
        summary=f"{artifact.summary} Repaired unbacked quote marks in narration.",
        data={**artifact.data, "scenes": repaired_scenes},
    )


def _with_media_resolution(
    context: DevelopmentChainContext,
) -> DevelopmentChainContext:
    if any(artifact.stage == "media_resolution" for artifact in context.artifacts):
        return context
    try:
        report = resolve_media(context.request)
    except MediaResolutionError as exc:
        write_media_resolution(
            default_media_artifact_dir(context.request.path),
            exc.report,
        )
        raise DevelopmentPipelineError(f"media resolution failed: {exc}") from exc
    write_media_resolution(default_media_artifact_dir(context.request.path), report)
    return context.add(
        StageResult(
            stage="media_resolution",
            summary=(
                f"Resolved {len(report.candidates)} media candidate(s); "
                f"{len(report.production_assets)} production-ready."
            ),
            data=report.to_dict(),
        )
    )


def _validate_visual_media_artifact(
    context: DevelopmentChainContext,
    artifact: StageResult,
) -> None:
    try:
        validate_visual_media_usage(context.request, artifact.data, context.artifacts)
    except ValueError as exc:
        raise DevelopmentPipelineError(f"visual media validation failed: {exc}") from exc


def _stamp_chain_metadata(script: DevelopedScript | None, qa: dict[str, Any], *, method: str) -> DevelopedScript:
    if script is None:
        raise DevelopmentPipelineError("development pipeline did not produce a DevelopedScript")
    frontmatter = {
        **script.frontmatter,
        "development_stage": "final",
        "development_method": method,
    }
    return replace(
        script,
        frontmatter=frontmatter,
        notes=(
            *script.notes,
            "Development chain artifacts are available in cache/development.",
        ),
        quality_check={
            **script.quality_check,
            "chain_qa": qa,
        },
    )
