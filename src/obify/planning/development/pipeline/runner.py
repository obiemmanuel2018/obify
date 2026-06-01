from __future__ import annotations

from dataclasses import replace
from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.agents import RoleAgentProvider, resolve_stage_prompt, run_role_agent
from obify.planning.development.agents.producer import run as producer
from obify.planning.development.agents.presentation_director.run import (
    SPEC as PRESENTATION_DIRECTOR_SPEC,
    normalize_artifact as normalize_presentation_director_artifact,
    run as run_presentation_director,
)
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

ROLE_AGENT_SPECS = (
    ("01-producer.json", "producer", producer.SPEC, producer.run),
    ("02-story-editor.json", "story_editor", story_editor.SPEC, story_editor.run),
    ("03-scene-writer.json", "scene_writer", scene_writer.SPEC, scene_writer.run),
    (
        "04-presentation-director.json",
        "presentation_director",
        PRESENTATION_DIRECTOR_SPEC,
        run_presentation_director,
    ),
    ("05-visual-director.json", "visual_director", visual_director.SPEC, visual_director.run),
    ("06-sound-music-designer.json", "sound_music_designer", sound_music_designer.SPEC, sound_music_designer.run),
)
DEVELOPMENT_STAGE_SPECS = ROLE_AGENT_SPECS
DEVELOPMENT_STAGE_NAMES = tuple(role for _, role, _, _ in ROLE_AGENT_SPECS)
DEFAULT_AGENTIC_STAGE_NAMES = DEVELOPMENT_STAGE_NAMES
DEVELOPMENT_CACHE_VERSION = "role-agent-development-v7"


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
            },
        )

        context = DevelopmentChainContext(request=request)
        cache_prefix_is_valid = True
        for filename, role_name, spec, fallback in ROLE_AGENT_SPECS:
            self._emit_stage("development_role_start", filename, role_name)
            artifact = _read_cached_stage(cache_dir, filename, role_name) if cache_prefix_is_valid else None
            if artifact is not None:
                self._emit_stage("development_role_cached", filename, artifact.stage)
            else:
                cache_prefix_is_valid = False
                spec = resolve_stage_prompt(role_name, self.settings)
                artifact = run_role_agent(
                    spec,
                    context,
                    self.settings,
                    self._stage_provider if role_name in self._agentic_stages else None,
                    fallback,
                    stream_callback=self._stream_callback,
                    allow_fallback=self.settings.development.allow_deterministic_fallback,
                )
            if role_name == "presentation_director":
                artifact = normalize_presentation_director_artifact(artifact, context)
            context = context.add(artifact)
            write_stage_artifact(cache_dir, filename, _public_artifact(artifact))
            self._emit_stage("development_role_complete", filename, artifact.stage)

        script = assemble_developed_script(context)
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
        write_stage_artifact(cache_dir, "07-script-assembly.json", _public_artifact(assembly_artifact))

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


def _read_cached_stage(cache_dir, filename: str, stage_name: str) -> StageResult | None:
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
    if cache_version is not None and cache_version != DEVELOPMENT_CACHE_VERSION:
        return None
    return StageResult(stage=stage_name, summary=summary, data=data)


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
