from __future__ import annotations

import shutil
import time
from dataclasses import replace
from pathlib import Path

import click
import yaml
from rich.console import Console

from obify.cli.progress import BatchProgress, BuildProgress
from obify.core.assembler import assemble
from obify.core.project import (
    create_channel_layout,
    create_video_layout,
    default_script_template,
    default_video_config,
)
from obify.core.settings import Settings, load_settings, SettingsError
from obify.orchestration.queue import run_videos, JobOutcome
from obify.orchestration.state import load_state
from obify.renderers.base import FakeRenderer

from obify.cli.root import (
    _NullCM,
    _resolve_channel_path,
    _resolve_story_path,
    _resolve_video_path,
    cli,
)

@cli.group(name="script")
def script_cmd() -> None:
    """Inspect and validate script-first video inputs."""


@script_cmd.command(name="validate")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def script_validate_cmd(ctx: click.Context, video_path: Path) -> None:
    """Validate a video's script.md before planning."""
    from obify.planning.script import ScriptParseError, parse_script_file, validate_script

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    script_path = video_path / "script.md"
    if not script_path.exists():
        click.secho(f"error: no script.md at {script_path}", fg="red")
        raise SystemExit(2)
    try:
        document = parse_script_file(script_path)
    except ScriptParseError as exc:
        click.secho(f"script parse error: {exc}", fg="red")
        raise SystemExit(1)

    issues = validate_script(document)
    errors = [issue for issue in issues if issue.level == "error"]
    color = "red" if errors else "green"
    title = document.title or video_path.name
    click.secho(f"Script: {title} - {len(document.scenes)} scenes", fg=color)
    for scene in document.scenes:
        duration = f", duration={scene.duration}" if scene.duration else ""
        click.echo(f"- {scene.id}: {scene.title}{duration}")
    for issue in issues:
        fg = "red" if issue.level == "error" else "yellow"
        location = f"line {issue.line}: " if issue.line else ""
        click.secho(f"{issue.level.upper()}: {location}{issue.message}", fg=fg)
    if errors:
        raise SystemExit(1)
    click.secho("OK: script is ready for planning", fg="green")


@script_cmd.command(name="smoke")
def script_smoke_cmd() -> None:
    """Run the free story-to-script smoke test."""
    from obify.planning.development import develop_story, parse_story_file, render_developed_script
    from obify.planning.development.story import StoryParseError
    from obify.planning.script import parse_script, validate_script

    story_path = Path("examples/story-development-video/story.md")
    target = story_path.with_name("script.md")
    click.secho(f"Script smoke: {story_path}", fg="cyan")
    if not story_path.exists():
        click.secho(f"script smoke error: missing example story at {story_path}", fg="red")
        raise SystemExit(2)

    try:
        request = parse_story_file(story_path)
        developed = develop_story(request)
        rendered = render_developed_script(developed)
        document = parse_script(rendered, path=target)
    except StoryParseError as exc:
        click.secho(f"story parse error: {exc}", fg="red")
        raise SystemExit(1)
    except Exception as exc:
        click.secho(f"script smoke error: {exc}", fg="red")
        raise SystemExit(1)

    issues = validate_script(document)
    errors = [issue for issue in issues if issue.level == "error"]
    if errors:
        click.secho("script smoke error: generated script failed validation", fg="red")
        for issue in errors:
            location = f"line {issue.line}: " if issue.line else ""
            click.secho(f"- ERROR: {location}{issue.message}", fg="red")
        raise SystemExit(1)

    target.write_text(rendered, encoding="utf-8")
    click.secho(f"wrote: {target}", fg="green")
    _print_script_development_summary(document, developed.title, issues)
    click.secho("OK: script smoke passed", fg="green")


@script_cmd.command(name="develop")
@click.argument("story_path", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--output",
    "output_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Output script path. Defaults to script.md beside the story file.",
)
@click.option(
    "--mode",
    type=click.Choice(["intelligent"]),
    default="intelligent",
    show_default=True,
    help="Development mode. Uses the configured story development agent.",
)
@click.option("--dry-run", is_flag=True, help="Print the developed script without writing it.")
@click.pass_context
def script_develop_cmd(
    ctx: click.Context,
    story_path: Path,
    output_path: Path | None,
    mode: str,
    dry_run: bool,
) -> None:
    """Develop story.md into an Obify-ready script.md."""
    from obify.planning.development import (
        StoryDevelopmentService,
        StoryDevelopmentAgentError,
        parse_story_file,
        render_developed_script,
    )
    from obify.planning.development.providers.factory import build_story_development_provider
    from obify.planning.development.validation.normalizer import normalize_developed_script_budgets
    from obify.planning.development.validation.validator import validate_developed_script
    from obify.planning.development.story import StoryParseError
    from obify.planning.script import parse_script, validate_script
    from obify.services.scripts import (
        effective_planning_settings_for_request,
        stamp_script_generator,
        with_channel_context,
    )

    settings: Settings = ctx.obj["settings"]
    story_path = _resolve_story_path(story_path, settings)
    target = output_path or story_path.with_name("script.md")
    click.secho(f"script develop: {story_path}", fg="cyan")
    click.echo(f"target: {target}")
    click.echo(
        f"model: {settings.planning.model}, "
        f"repair attempts: {settings.planning.max_repair_attempts}"
    )
    if settings.planning.development.models:
        click.echo("development stage models:")
        for stage, model in settings.planning.development.models.items():
            click.echo(f"- {stage}: {model}")

    try:
        click.echo("reading story...")
        request = with_channel_context(parse_story_file(story_path))
        planning_settings = effective_planning_settings_for_request(request, settings.planning)
        click.echo(f"story title: {request.title or story_path.stem}")
        if mode != "intelligent":
            raise ValueError(f"unsupported script development mode: {mode}")
        with _ScriptDevelopmentLoader(planning_settings.provider, planning_settings.model_for_stage("")) as loader:
            developed = _story_development_service(
                StoryDevelopmentService,
                planning_settings,
                provider=build_story_development_provider(planning_settings),
                stream_callback=loader.update,
            ).develop(request)
        click.echo(
            f"agent returned: {len(developed.scenes)} scenes, "
            f"{len(developed.characters)} character designs"
        )
        developed = normalize_developed_script_budgets(developed, settings=planning_settings)
        developed = stamp_script_generator(developed, planning_settings)
        click.echo("validating developed script schema...")
        development_errors = validate_developed_script(developed, settings=planning_settings)
        if development_errors:
            raise ValueError("; ".join(development_errors))
        click.echo("rendering script.md...")
        rendered = render_developed_script(developed)
        click.echo("validating rendered script...")
        document = parse_script(rendered, path=output_path)
    except StoryParseError as exc:
        click.secho(f"story parse error: {exc}", fg="red")
        raise SystemExit(1)
    except StoryDevelopmentAgentError as exc:
        click.secho(f"story development error: {exc}", fg="red")
        raise SystemExit(1)
    except Exception as exc:
        click.secho(f"script develop error: {exc}", fg="red")
        raise SystemExit(1)

    issues = validate_script(document)
    errors = [issue for issue in issues if issue.level == "error"]
    if errors:
        click.secho("script develop error: generated script failed validation", fg="red")
        for issue in errors:
            location = f"line {issue.line}: " if issue.line else ""
            click.secho(f"- ERROR: {location}{issue.message}", fg="red")
        raise SystemExit(1)

    if dry_run:
        click.echo("dry run: printing rendered script without writing files")
        click.echo(rendered)
    else:
        click.echo("writing outputs...")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
        from obify.core.characters import write_developed_character_registry

        character_registry = write_developed_character_registry(target.parent, developed)
        click.secho(f"wrote: {target}", fg="green")
        if character_registry is not None:
            click.secho(
                f"wrote character registry: {target.parent / 'inputs' / 'references' / 'characters.yaml'}",
                fg="green",
            )

    _print_script_development_summary(document, developed.title, issues)
    click.secho("OK: script is ready for planning", fg="green")


@script_cmd.command(name="develop-stage")
@click.argument("story_path", type=click.Path(exists=False, path_type=Path))
@click.argument(
    "stage",
    type=click.Choice(
        [
            "producer",
            "story_editor",
            "scene_writer",
            "visual_director",
            "sound_music_designer",
        ]
    ),
)
@click.option(
    "--allow-stale-prefix",
    is_flag=True,
    help="Reuse cached predecessor artifacts from an older development cache version.",
)
@click.pass_context
def script_develop_stage_cmd(
    ctx: click.Context,
    story_path: Path,
    stage: str,
    allow_stale_prefix: bool,
) -> None:
    """Generate one development-stage artifact from cached predecessors."""

    from obify.planning.development import parse_story_file
    from obify.planning.development.pipeline import (
        DevelopmentPipelineError,
        run_development_stage,
    )
    from obify.planning.development.providers.contracts import StoryDevelopmentAgentError
    from obify.planning.development.providers.factory import build_story_development_provider
    from obify.planning.development.story import StoryParseError
    from obify.services.scripts import effective_planning_settings_for_request, with_channel_context

    settings: Settings = ctx.obj["settings"]
    story_path = _resolve_story_path(story_path, settings)
    click.secho(f"script develop-stage: {story_path}", fg="cyan")
    click.echo(f"stage: {stage}")
    click.echo(
        f"model: {settings.planning.model_ref_for_stage(stage)}"
    )
    try:
        request = with_channel_context(parse_story_file(story_path))
        planning_settings = effective_planning_settings_for_request(request, settings.planning)
        with _ScriptDevelopmentLoader(planning_settings.provider_for_stage(stage), planning_settings.model_for_stage(stage)) as loader:
            artifact = run_development_stage(
                request,
                stage,
                settings=planning_settings,
                stream_callback=loader.update,
                stage_provider=build_story_development_provider(planning_settings),
                allow_stale_prefix=allow_stale_prefix,
            )
    except StoryParseError as exc:
        click.secho(f"story parse error: {exc}", fg="red")
        raise SystemExit(1)
    except (StoryDevelopmentAgentError, DevelopmentPipelineError, ValueError) as exc:
        click.secho(f"script develop-stage error: {exc}", fg="red")
        raise SystemExit(1)

    artifact_path = story_path.parent / "cache" / "development" / {
        "producer": "01-producer.json",
        "story_editor": "02-story-editor.json",
        "scene_writer": "03-scene-writer.json",
        "visual_director": "04-visual-director.json",
        "sound_music_designer": "05-sound-music-designer.json",
    }[stage]
    click.secho(f"wrote: {artifact_path}", fg="green")
    click.echo(f"summary: {artifact.summary}")


def _human_development_delta_status(delta_type: str) -> str:
    return {
        "thinking_delta": "analyzing story",
        "signature_delta": "finalizing reasoning",
        "text_delta": "drafting script",
        "input_json_delta": "preparing tool input",
    }.get(delta_type, "working")


class _ScriptDevelopmentLoader:
    def __init__(self, provider: str, model: str | None = None):
        self.provider = provider
        self.model = model
        self._started_at = 0.0
        self._stage = "starting development"
        self._status = None
        self._console = Console()
        self._last_logged_stage = ""
        self._active_agent = ""

    def __enter__(self):
        self._started_at = time.monotonic()
        if self._console.is_terminal:
            self._status = self._console.status(self._message(), spinner="dots")
            self._status.__enter__()
        else:
            click.echo(f"developing script with {self._provider_label()}...")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._status is not None:
            if exc_type is None:
                self._set_stage("development complete")
            self._status.__exit__(exc_type, exc_val, exc_tb)
        return False

    def update(self, event: dict) -> None:
        stage = self._stage_from_event(event)
        if stage is not None:
            self._set_stage(stage)

    def _set_stage(self, stage: str) -> None:
        if stage == self._stage:
            return
        self._stage = stage
        if self._status is not None:
            self._status.update(self._message())
            if not _should_log_development_stage(stage):
                return
        if stage != self._last_logged_stage:
            self._last_logged_stage = stage
            message = f"developing script with {self._provider_label()}: {stage} {self._elapsed()}"
            self._console.print(message, style=_development_stage_style(stage))

    def _message(self) -> str:
        return f"developing script with {self._provider_label()}: {self._stage} {self._elapsed()}"

    def _elapsed(self) -> str:
        seconds = int(time.monotonic() - self._started_at)
        minutes, remainder = divmod(seconds, 60)
        return f"{minutes:02d}:{remainder:02d}"

    def _provider_label(self) -> str:
        if self.provider == "anthropic":
            return "Claude"
        return self.provider

    def _stage_from_event(self, event: dict) -> str | None:
        name = event.get("event")
        if name in {"development_role_start", "development_chain_stage_start"}:
            self._active_agent = _development_agent_label_from_event(event)
            return f"running {self._active_agent}"
        if name in {"development_role_complete", "development_chain_stage_complete"}:
            agent = _development_agent_label_from_event(event, fallback=self._active_agent)
            self._active_agent = ""
            return f"completed {agent}"
        if name in {"development_role_cached", "development_chain_stage_cached"}:
            agent = _development_agent_label_from_event(event)
            self._active_agent = ""
            return f"using cached {agent}"
        if name == "stage_start":
            agent = _development_agent_label(event.get("stage") or self._active_agent)
            self._active_agent = agent
            return f"calling {agent} with {_development_provider_label(event, self.provider, self.model)}"
        if name == "stage_result":
            agent = _development_agent_label(event.get("stage") or self._active_agent)
            return f"{agent} returned output"
        if name == "message_start":
            return self._with_active_agent("starting provider message")
        if name == "content_block_start":
            block_type = event.get("block_type")
            if block_type == "thinking":
                return self._with_active_agent("analyzing story")
            if block_type == "tool_use":
                tool = event.get("tool")
                if isinstance(tool, str) and tool:
                    return self._with_active_agent(f"checking context with {tool}")
                return self._with_active_agent("checking context")
            if block_type == "text":
                return self._with_active_agent("drafting script")
            return None
        if name == "content_block_delta":
            delta_type = event.get("delta_type")
            if isinstance(delta_type, str):
                return self._with_active_agent(_human_development_delta_status(delta_type))
            return None
        if name == "message_stop":
            return self._with_active_agent("assembling response")
        if name == "structured_output":
            return self._with_active_agent("building final script structure")
        if name == "result":
            return self._with_active_agent("finalizing output")
        if name == "rate_limit_retry":
            wait = event.get("wait_seconds")
            if isinstance(wait, (int, float)):
                return self._with_active_agent(f"rate limited; retrying in {int(wait)}s")
            return self._with_active_agent("rate limited; retrying")
        return None

    def _with_active_agent(self, stage: str) -> str:
        if self._active_agent:
            return f"{self._active_agent}: {stage}"
        return stage


def _development_stage_style(stage: str) -> str:
    if stage in {"development complete", "building final script structure", "finalizing output"}:
        return "green"
    if stage.startswith("completed ") or "returned output" in stage:
        return "green"
    if stage.startswith("checking context") or stage.startswith("rate limited"):
        return "yellow"
    if "checking context" in stage or "rate limited" in stage:
        return "yellow"
    if stage in {"preparing tool input", "finalizing reasoning"}:
        return "yellow"
    if stage in {"analyzing story", "drafting script", "assembling response"}:
        return "cyan"
    return "cyan"


def _should_log_development_stage(stage: str) -> bool:
    if (
        stage.startswith("running ")
        or stage.startswith("calling ")
        or stage.startswith("completed ")
        or stage.startswith("using cached ")
        or "returned output" in stage
    ):
        return True
    return (
        stage == "development complete"
        or "building final script structure" in stage
        or "rate limited" in stage
    )


def _development_agent_label(value) -> str:
    if isinstance(value, str) and value.strip():
        base = value.strip().replace("_", " ").replace("-", " ")
    else:
        base = "development"
    if base.endswith(" agent"):
        return base
    return f"{base} agent"


def _development_agent_label_from_event(event: dict, *, fallback: str | None = None) -> str:
    stage = event.get("stage") or fallback
    label = _development_agent_label(stage)
    if stage != "visual_director":
        return label
    scene_id = event.get("scene_id")
    scene_index = event.get("scene_index")
    scene_count = event.get("scene_count")
    if isinstance(scene_index, int) and isinstance(scene_count, int) and isinstance(scene_id, str):
        return f"visual director scene {scene_index}/{scene_count} {scene_id} agent"
    if isinstance(scene_id, str) and scene_id.strip():
        return f"visual director scene {scene_id.strip()} agent"
    return label


def _development_provider_label(event: dict, default_provider: str, default_model: str | None) -> str:
    provider = event.get("provider")
    if not isinstance(provider, str) or not provider.strip() or provider == "development_chain":
        provider = default_provider
    model = event.get("model")
    if not isinstance(model, str) or not model.strip():
        model = default_model
    if model:
        return f"{provider} {model}"
    return provider


def _story_development_service(service_cls, planning_settings, *, provider=None, stream_callback):
    try:
        return service_cls(planning_settings, provider=provider, stream_callback=stream_callback)
    except TypeError as exc:
        if "stream_callback" not in str(exc) and "provider" not in str(exc):
            raise
        return service_cls(planning_settings)


class _GenerationLoader:
    def __init__(self, label: str):
        self.label = label
        self._started_at = 0.0
        self._stage = "starting"
        self._status = None
        self._console = Console()
        self._last_logged_stage = ""

    def __enter__(self):
        self._started_at = time.monotonic()
        if self._console.is_terminal:
            self._status = self._console.status(self._spinner_message(), spinner="dots")
            self._status.__enter__()
        else:
            click.echo(f"{self.label}...")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._status is not None:
            if exc_type is None:
                self._set_stage("complete")
            self._status.__exit__(exc_type, exc_val, exc_tb)
        return False

    def update(self, event: dict) -> None:
        stage = _generation_stage_from_event(event)
        if stage:
            self._set_stage(stage)

    def _set_stage(self, stage: str) -> None:
        if stage == self._stage:
            return
        self._stage = stage
        if self._status is not None:
            self._status.update(self._spinner_message())
        if stage != self._last_logged_stage:
            self._last_logged_stage = stage
            message = f"{self.label}: {stage} {self._elapsed()}"
            if self._status is not None:
                self._console.print(message)
            else:
                click.echo(message)

    def _message(self) -> str:
        return f"{self.label}: {self._stage} {self._elapsed()}"

    def _spinner_message(self) -> str:
        if self._stage == "complete":
            return f"{self.label}: complete {self._elapsed()}"
        return f"{self.label}: running {self._elapsed()}"

    def _elapsed(self) -> str:
        seconds = int(time.monotonic() - self._started_at)
        minutes, remainder = divmod(seconds, 60)
        return f"{minutes:02d}:{remainder:02d}"


def _generation_stage_from_event(event: dict) -> str | None:
    name = event.get("event")
    scene_id = str(event.get("scene_id") or "job")
    asset_type = str(event.get("asset_type") or "asset")
    provider = str(event.get("provider") or "provider")
    provider_label = provider.replace("_", " ")
    stage = event.get("stage")
    if isinstance(stage, str) and stage.strip():
        return f"{scene_id} / {asset_type} / {provider_label}: {stage.strip()}"
    if name == "job_start":
        return f"preparing {asset_type} for {scene_id}"
    if name == "provider_attempt":
        attempt = event.get("attempt")
        max_attempts = event.get("max_attempts")
        if isinstance(attempt, int) and isinstance(max_attempts, int):
            return f"calling {provider_label} for {scene_id} ({attempt}/{max_attempts})"
        return f"calling {provider_label} for {scene_id}"
    if name == "provider_retry":
        delay = event.get("delay_sec")
        if isinstance(delay, (int, float)):
            return f"retrying {scene_id} in {delay:.1f}s"
        return f"retrying {scene_id}"
    if name == "job_cached":
        return f"reusing cached {asset_type} for {scene_id}"
    if name == "job_skipped":
        return f"skipping existing {asset_type} for {scene_id}"
    if name == "job_pending":
        return f"waiting on provider setup for {scene_id}"
    if name == "job_succeeded":
        return f"finished {asset_type} for {scene_id}"
    if name == "job_failed":
        return f"failed {asset_type} for {scene_id}"
    return None


def _print_script_development_summary(document, fallback_title: str, issues) -> None:
    total_duration = sum(
        int(scene.duration[:-1])
        for scene in document.scenes
        if scene.duration and scene.duration.endswith("s") and scene.duration[:-1].isdigit()
    )
    click.secho(f"Developed script: {document.title or fallback_title}", fg="cyan")
    click.echo(f"scenes: {len(document.scenes)}")
    if total_duration:
        click.echo(f"estimated duration: {total_duration}s")
    click.echo(f"characters: {_character_count(document.scenes)}")
    click.echo(f"voiceover cues: {sum(1 for scene in document.scenes if scene.voiceover)}")
    click.echo(f"still cues: {_still_cue_count(document.scenes)}")
    click.echo(f"motion cues: {_motion_cue_count(document.scenes)}")
    click.echo(f"music arcs: {len(document.frontmatter.get('music_arcs') or [])}")
    click.echo(f"sfx cues: {len(document.sfx_cues) + sum(1 for scene in document.scenes if scene.sfx)}")
    warnings = [issue for issue in issues if issue.level == "warning"]
    if warnings:
        click.echo("warnings:")
        for issue in warnings:
            location = f"line {issue.line}: " if issue.line else ""
            click.secho(f"- WARNING: {location}{issue.message}", fg="yellow")


def _character_count(scenes) -> int:
    characters = {
        character.strip()
        for scene in scenes
        for character in getattr(scene, "characters", ())
        if character and character.strip()
    }
    return len(characters)


def _still_cue_count(scenes) -> int:
    total = 0
    for scene in scenes:
        if scene.visual:
            total += 1
        total += sum(
            1 for clip in getattr(scene, "visual_clips", ()) if clip.type.strip().lower() == "still"
        )
    return total


def _motion_cue_count(scenes) -> int:
    total = 0
    for scene in scenes:
        if scene.motion:
            total += 1
        total += sum(
            1 for clip in getattr(scene, "visual_clips", ()) if clip.type.strip().lower() == "motion"
        )
    return total
