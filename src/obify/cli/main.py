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


class _NullCM:
    """Wraps an existing RenderProgress so it can be used as a context manager
    that yields itself without doing anything on enter/exit.  Lets ``build``
    create one BuildProgress for its single render and reuse it inside
    run_videos's loop.
    """

    def __init__(self, rp):
        self._rp = rp

    def __enter__(self):
        return self._rp

    def __exit__(self, *a):
        pass


@click.group()
@click.version_option()
@click.option(
    "--settings",
    "settings_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Path to settings.yaml. Defaults to $OBIFY_HOME/settings.yaml or ~/.config/obify/settings.yaml.",
)
@click.option(
    "--content-root",
    "content_root",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    default=None,
    help="Override content_root from settings. Directory containing channels/videos.",
)
@click.pass_context
def cli(ctx: click.Context, settings_path: Path | None, content_root: Path | None) -> None:
    """obify — compile multi-channel story videos via FFmpeg."""
    ctx.ensure_object(dict)
    try:
        settings = load_settings(settings_path)
    except SettingsError as e:
        raise click.UsageError(str(e))
    if content_root is not None:
        from dataclasses import replace
        settings = replace(settings, content_root=content_root)
    ctx.obj["settings"] = settings


def _resolve_video_path(raw: Path, settings: Settings) -> Path:
    """Resolve a video argument to a real directory.

    Order of precedence:
      1. Literal path (absolute or relative to CWD) that exists.
      2. If content_root is configured: glob ``<root>/channels/*/videos/<raw>``.
         - Exactly one match → return it.
         - Multiple matches → raise UsageError listing the channels.
         - Zero matches → fall through and let the caller error on the original.
    """
    if raw.exists():
        return raw
    channels_dir = settings.content_root / "channels"
    if not channels_dir.exists():
        return raw
    # Use as_posix so the glob pattern is forward-slash on Windows.
    matches = list(channels_dir.glob(f"*/videos/{raw.as_posix()}"))
    matches = [m for m in matches if m.is_dir()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        channel_names = sorted(m.parents[1].name for m in matches)
        raise click.UsageError(
            f"video {raw.as_posix()!r} is ambiguous; found in channels: "
            f"{', '.join(channel_names)}. Pass a full path to disambiguate."
        )
    return raw


def _resolve_story_path(raw: Path, settings: Settings) -> Path:
    """Resolve a script-development input to a story.md file.

    Accepts a direct story file path, an episode directory, or an episode slug
    that can be found under content_root.
    """
    if raw.exists() and raw.is_file():
        return raw
    if raw.exists() and raw.is_dir():
        return raw / "story.md"
    video_path = _resolve_video_path(raw, settings)
    if video_path != raw or video_path.exists() and video_path.is_dir():
        return video_path / "story.md"
    return raw


def _resolve_channel_path(raw: Path, settings: Settings) -> Path:
    """Resolve a channel argument to its directory under content_root.

    Order:
      1. Literal path that exists.
      2. ``<content_root>/channels/<raw>``.
    """
    if raw.exists():
        return raw
    candidate = settings.content_root / "channels" / raw
    if candidate.exists():
        return candidate
    return raw


@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def validate(ctx: click.Context, video_path: Path) -> None:
    """Validate a video's manifest and assets without rendering."""
    from obify.core.anchor_validation import validate_manifest_anchors

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        click.secho(f"error: no manifest.yaml at {manifest}", fg="red")
        raise SystemExit(2)
    try:
        anchor_validation = validate_manifest_anchors(manifest, settings=settings)
        _print_anchor_validation(anchor_validation)
        if not anchor_validation.ok:
            click.secho("validation error: visual anchors failed strict timing validation", fg="red")
            raise SystemExit(1)
        sl = assemble(manifest, settings=settings)
    except Exception as e:
        if isinstance(e, SystemExit):
            raise
        click.secho(f"validation error: {e}", fg="red")
        raise SystemExit(1)
    click.secho(f"OK: {sl.title} ({sl.slug}) — {len(sl.scenes)} scenes, "
                f"{sl.total_duration_sec:.2f}s total", fg="green")


def _print_anchor_validation(anchor_validation) -> None:
    if not anchor_validation.scenes:
        click.echo("Anchor validation: no anchored inferred visual scenes")
        return

    click.secho(
        (
            "Anchor validation: "
            f"{anchor_validation.checked_anchor_count} anchors across "
            f"{len(anchor_validation.scenes)} scenes"
        ),
        fg="cyan",
    )
    for scene in anchor_validation.scenes:
        color = "green" if scene.report.ok else "red"
        click.secho(
            (
                f"- {scene.scene_id}: {len(scene.report.clips)} clips, "
                f"{scene.scene_duration_sec:.2f}s voiceover, {scene.source}"
            ),
            fg=color,
        )
        for clip in scene.report.clips:
            start = "unmatched" if clip.start_sec is None else f"{clip.start_sec:.2f}s"
            duration = "-" if clip.duration_sec is None else f"{clip.duration_sec:.2f}s"
            anchor = clip.anchor or "<missing>"
            click.echo(
                f"  {clip.clip_id}: start={start}, duration={duration}, anchor={anchor!r}"
            )
        for issue in scene.report.issues:
            anchor = f" anchor={issue.anchor!r}" if issue.anchor else ""
            clip_id = f"{issue.clip_id}: " if issue.clip_id else ""
            click.secho(
                f"  {issue.level.upper()}: {clip_id}{issue.message}{anchor}",
                fg="red" if issue.level == "error" else "yellow",
            )


@cli.command(name="inspect")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def inspect_cmd(ctx: click.Context, video_path: Path) -> None:
    """Fast readiness check without transcription, agent calls, or rendering."""
    from obify.core.inspect import inspect_video

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    report = inspect_video(video_path)
    color = "green" if report.ok else "red"
    click.secho(
        f"Inspect: {video_path} - {report.scenes} scenes, "
        f"{report.referenced_assets} referenced assets",
        fg=color,
    )
    if not report.issues:
        click.secho("OK: no readiness issues found", fg="green")
        return
    for issue in report.issues:
        fg = "red" if issue.level == "error" else "yellow"
        click.secho(f"{issue.level.upper()}: {issue.message}", fg=fg)
    if not report.ok:
        raise SystemExit(1)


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
    from obify.planning.development.validation.validator import validate_developed_script
    from obify.planning.development.story import StoryParseError
    from obify.planning.script import parse_script, validate_script
    from obify.services.scripts import stamp_script_generator

    settings: Settings = ctx.obj["settings"]
    story_path = _resolve_story_path(story_path, settings)
    target = output_path or story_path.with_name("script.md")
    click.secho(f"script develop: {story_path}", fg="cyan")
    click.echo(f"target: {target}")
    click.echo(
        f"provider: {settings.planning.provider}, model: {settings.planning.model}, "
        f"repair attempts: {settings.planning.max_repair_attempts}"
    )

    try:
        click.echo("reading story...")
        request = parse_story_file(story_path)
        click.echo(f"story title: {request.title or story_path.stem}")
        if mode != "intelligent":
            raise ValueError(f"unsupported script development mode: {mode}")
        with _ScriptDevelopmentLoader(settings.planning.provider, settings.planning.model) as loader:
            developed = _story_development_service(
                StoryDevelopmentService,
                settings.planning,
                provider=build_story_development_provider(settings.planning),
                stream_callback=loader.update,
            ).develop(request)
        click.echo(
            f"agent returned: {len(developed.scenes)} scenes, "
            f"{len(developed.characters)} character designs"
        )
        developed = stamp_script_generator(developed, settings.planning)
        click.echo("validating developed script schema...")
        development_errors = validate_developed_script(developed, settings=settings.planning)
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
            self._active_agent = _development_agent_label(event.get("stage"))
            return f"running {self._active_agent}"
        if name in {"development_role_complete", "development_chain_stage_complete"}:
            agent = _development_agent_label(event.get("stage") or self._active_agent)
            self._active_agent = ""
            return f"completed {agent}"
        if name in {"development_role_cached", "development_chain_stage_cached"}:
            agent = _development_agent_label(event.get("stage"))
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


@cli.command(
    name="plan",
    context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
)
@click.argument("args", nargs=-1, type=click.UNPROCESSED)
@click.pass_context
def plan_cmd(
    ctx: click.Context,
    args: tuple[str, ...],
) -> None:
    """Create a production plan from script.md."""
    if not args:
        raise click.UsageError("missing video path")
    if args[0] == "inspect":
        if len(args) < 2:
            raise click.UsageError("missing video path")
        plan_path = _parse_plan_path_args(list(args[2:]), default=None)
        _run_plan_inspect(ctx, Path(args[1]), plan_path)
        return
    if args[0] == "status":
        if len(args) < 2:
            raise click.UsageError("missing video path")
        if len(args) > 2:
            raise click.UsageError(f"unknown plan status option: {args[2]}")
        _run_plan_status(ctx, Path(args[1]))
        return
    if args[0] == "smoke":
        video_path = _parse_plan_smoke_args(list(args[1:]))
        _run_plan_smoke(ctx, video_path)
        return
    if args[0] == "readiness":
        if len(args) < 2:
            raise click.UsageError("missing video path")
        if len(args) > 2:
            raise click.UsageError(f"unknown plan readiness option: {args[2]}")
        _run_plan_readiness(ctx, Path(args[1]))
        return
    video_path = Path(args[0])
    output_path, dry_run = _merge_plan_extra_args(
        list(args[1:]),
        output_path=None,
        dry_run=False,
    )
    _run_plan(ctx, video_path, output_path, dry_run)


def _run_plan_readiness(
    ctx: click.Context,
    video_path: Path,
) -> None:
    """Check whether script.md can be planned."""
    from obify.planning import (
        PlanningError,
        build_planning_context,
    )
    from obify.planning.script import ScriptParseError

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    issues: list[tuple[str, str]] = []

    click.secho(f"Planning readiness: {video_path.name}", fg="cyan")
    if not video_path.exists():
        click.secho(f"ERROR: video folder not found: {video_path}", fg="red")
        raise SystemExit(2)

    try:
        build_planning_context(video_path)
    except (PlanningError, ScriptParseError, ValueError) as exc:
        issues.append(("error", str(exc)))
    else:
        click.secho("OK: script is ready", fg="green")
        click.secho("OK: project config loaded", fg="green")

    click.secho("OK: script planner is local and requires no agent", fg="green")
    for level, message in issues:
        fg = "red" if level == "error" else "yellow"
        click.secho(f"{level.upper()}: {message}", fg=fg)
    if any(level == "error" for level, _ in issues):
        raise SystemExit(1)


def _run_plan_inspect(
    ctx: click.Context,
    video_path: Path,
    plan_path: Path | None,
) -> None:
    from obify.planning import inspect_plan

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    target = _resolve_plan_path(video_path, plan_path)
    if not target.exists():
        click.secho(f"error: no plan JSON at {target}", fg="red")
        raise SystemExit(2)
    try:
        report = inspect_plan(target)
    except Exception as exc:
        click.secho(f"plan inspect error: {exc}", fg="red")
        raise SystemExit(1)

    color = "green" if report.ok else "red"
    plan = report.plan
    click.secho(f"Plan inspect: {plan.title} - {len(plan.scenes)} scenes", fg=color)
    click.echo(f"slug: {plan.slug}")
    click.echo(f"plan hash: {report.plan_hash}")
    if report.total_duration_sec is not None:
        click.echo(f"duration: {report.total_duration_sec:g}s")
    click.echo("assets:")
    for kind, count in report.asset_counts.items():
        click.echo(f"- {kind}: {count}")
    if report.providers:
        click.echo("providers:")
        for provider, count in sorted(report.providers.items()):
            click.echo(f"- {provider}: {count}")
    if report.models:
        click.echo("models:")
        for model, count in sorted(report.models.items()):
            click.echo(f"- {model}: {count}")
    if report.issues:
        click.echo("issues:")
        for issue in report.issues:
            fg = "red" if issue.level == "error" else "yellow"
            scene = f"{issue.scene_id}: " if issue.scene_id else ""
            click.secho(f"- {issue.level.upper()}: {scene}{issue.message}", fg=fg)
    else:
        click.secho("OK: plan is ready for manifest compile", fg="green")
    if not report.ok:
        raise SystemExit(1)


def _run_plan_status(ctx: click.Context, video_path: Path) -> None:
    from obify.planning import inspect_plan_status

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    status = inspect_plan_status(video_path)
    color = "green" if status.ok_for_generation else "red"
    click.secho(f"Plan status: {video_path.name}", fg=color)
    click.echo(f"script.md: {'yes' if status.script_exists else 'no'}")
    click.echo(f"plan.json: {'yes' if status.plan_exists else 'no'}")
    click.echo(f"manifest.yaml: {'yes' if status.manifest_exists else 'no'}")
    click.echo(f"manifest provenance: {'yes' if status.manifest_has_provenance else 'no'}")
    if status.current_plan_hash:
        click.echo(f"current plan hash: {status.current_plan_hash}")
    if status.manifest_plan_hash:
        click.echo(f"manifest plan hash: {status.manifest_plan_hash}")
    if status.issues:
        click.echo("issues:")
        for issue in status.issues:
            fg = "red" if issue.level == "error" else "yellow"
            click.secho(f"- {issue.level.upper()}: {issue.message}", fg=fg)
    if status.ok_for_generation:
        click.secho("OK: manifest is ready for generation", fg="green")
        return
    click.echo("next:")
    if not status.plan_exists:
        click.echo(f"obify plan {video_path}")
    click.echo(f"obify manifest compile {video_path} --force")
    raise SystemExit(1)


def _run_plan_smoke(ctx: click.Context, video_path: Path) -> None:
    from obify.planning import (
        PlanningError,
        build_planning_context,
        build_production_plan,
        write_plan_json,
    )
    from obify.planning.script import ScriptParseError

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not video_path.exists():
        click.secho(f"error: video folder not found: {video_path}", fg="red")
        raise SystemExit(2)

    click.secho(f"Planning smoke: {video_path}", fg="cyan")
    try:
        build_planning_context(video_path)
    except (PlanningError, ScriptParseError, ValueError) as exc:
        click.secho(f"planning smoke error: {exc}", fg="red")
        raise SystemExit(1)

    try:
        plan = build_production_plan(video_path, planning_settings=settings.planning)
    except (PlanningError, ScriptParseError, ValueError) as exc:
        click.secho(f"planning smoke error: {exc}", fg="red")
        raise SystemExit(1)

    target = video_path / "cache" / "planning" / "plan.json"
    write_plan_json(plan, target)
    click.secho(f"Plan smoke: {plan.title} - {len(plan.scenes)} scenes", fg="green")
    click.secho(f"wrote: {target}", fg="green")


def _parse_plan_smoke_args(args: list[str]) -> Path:
    video_path = Path("examples/script-first-video")
    remaining = list(args)
    while remaining:
        token = remaining.pop(0)
        if token.startswith("--"):
            raise click.UsageError(f"unknown plan smoke option: {token}")
        video_path = Path(token)
    return video_path


def _parse_plan_path_args(args: list[str], *, default: Path | None) -> Path | None:
    plan_path = default
    remaining = list(args)
    while remaining:
        token = remaining.pop(0)
        if token == "--plan":
            if not remaining:
                raise click.UsageError("--plan requires an argument")
            plan_path = Path(remaining.pop(0))
            continue
        raise click.UsageError(f"unknown plan option: {token}")
    return plan_path


def _run_plan(
    ctx: click.Context,
    video_path: Path,
    output_path: Path | None,
    dry_run: bool,
) -> None:
    from obify.planning import PlanningError, build_production_plan, write_plan_json
    from obify.planning.script import ScriptParseError

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not video_path.exists():
        click.secho(f"error: video folder not found: {video_path}", fg="red")
        raise SystemExit(2)
    try:
        plan = build_production_plan(
            video_path,
            planning_settings=settings.planning,
        )
    except (PlanningError, ScriptParseError, ValueError) as exc:
        click.secho(f"planning error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(
        f"Production plan: {plan.title} - {len(plan.scenes)} scenes",
        fg="cyan",
    )
    for scene in plan.scenes:
        assets = ["voiceover"]
        if scene.still:
            assets.append("still")
        if scene.motion:
            assets.append("motion")
        if scene.music:
            assets.append("music")
        if scene.sfx:
            assets.append("sfx")
        duration = f", duration={scene.duration}" if scene.duration else ""
        click.echo(f"- {scene.id}: {scene.title}{duration} ({', '.join(assets)})")

    if dry_run:
        click.secho("no file written; remove --dry-run to save the plan", fg="yellow")
        return

    target = _resolve_plan_path(video_path, output_path)
    write_plan_json(plan, target)
    click.secho(f"wrote: {target}", fg="green")


def _resolve_plan_path(video_path: Path, plan_path: Path | None) -> Path:
    if plan_path is None:
        return video_path / "cache" / "planning" / "plan.json"
    target = plan_path
    if not target.is_absolute():
        target = video_path / target
    return target


def _merge_plan_extra_args(
    args: list[str],
    *,
    output_path: Path | None,
    dry_run: bool,
) -> tuple[Path | None, bool]:
    remaining = list(args)
    while remaining:
        token = remaining.pop(0)
        if token == "--dry-run":
            dry_run = True
            continue
        if token == "--output":
            if not remaining:
                raise click.UsageError("--output requires an argument")
            output_path = Path(remaining.pop(0))
            continue
        raise click.UsageError(f"unknown plan option: {token}")
    return output_path, dry_run


@cli.group(name="manifest")
def manifest_cmd() -> None:
    """Inspect and maintain video manifests."""


@manifest_cmd.command(name="compile")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--plan",
    "plan_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Plan JSON path. Defaults to cache/planning/plan.json.",
)
@click.option(
    "--output",
    "output_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Manifest output path. Defaults to manifest.yaml.",
)
@click.option("--force", is_flag=True, help="Overwrite an existing manifest output.")
@click.option("--dry-run", is_flag=True, help="Validate and summarize without writing YAML.")
@click.pass_context
def manifest_compile_cmd(
    ctx: click.Context,
    video_path: Path,
    plan_path: Path | None,
    output_path: Path | None,
    force: bool,
    dry_run: bool,
) -> None:
    """Compile cache/planning/plan.json into manifest.yaml."""
    from obify.planning import (
        ManifestCompileError,
        load_plan_json,
        manifest_from_plan,
        provenance_for_plan,
    )
    from obify.planning import write_manifest_from_plan

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not video_path.exists():
        click.secho(f"error: video folder not found: {video_path}", fg="red")
        raise SystemExit(2)

    plan_file = _resolve_plan_path(video_path, plan_path)
    manifest_file = output_path or Path("manifest.yaml")
    if not manifest_file.is_absolute():
        manifest_file = video_path / manifest_file

    if not plan_file.exists():
        click.secho(f"error: no plan JSON at {plan_file}", fg="red")
        raise SystemExit(2)
    provenance = None if dry_run else provenance_for_plan(
        plan_file,
        source_plan=_relative_to_video(plan_file, video_path),
    )
    if manifest_file.exists() and not force and not dry_run:
        click.secho(
            f"error: {manifest_file} already exists; pass --force to overwrite",
            fg="red",
        )
        raise SystemExit(2)

    try:
        plan = load_plan_json(plan_file)
        manifest = manifest_from_plan(plan, provenance=provenance)
    except (ManifestCompileError, ValueError) as exc:
        click.secho(f"manifest compile error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(
        f"Manifest: {manifest.title} - {len(manifest.scenes)} scenes",
        fg="cyan",
    )
    click.echo(f"source plan: {plan_file}")
    if dry_run:
        click.secho("no file written; remove --dry-run to save the manifest", fg="yellow")
        return

    write_manifest_from_plan(plan, manifest_file, provenance=provenance)
    click.secho(f"wrote: {manifest_file}", fg="green")


@cli.group(name="generate")
def generate_cmd() -> None:
    """Plan and create generated source assets."""


_GEN_PROVIDER_CHOICE = click.Choice(
    ["fake", "elevenlabs", "elevenlabs_music", "elevenlabs_sfx", "fal"],
    case_sensitive=False,
)
_RENDERER_CHOICE = click.Choice(["fake", "ffmpeg"], case_sensitive=False)


def _generation_provider_registry(
    settings: Settings,
    *,
    provider_override: str | None = None,
):
    from obify.generation.providers import build_provider_registry

    return build_provider_registry(
        settings,
        include_fake=provider_override == "fake",
        include_elevenlabs=provider_override in {None, "elevenlabs"},
        include_elevenlabs_music=provider_override in {None, "elevenlabs_music"},
        include_elevenlabs_sfx=provider_override in {None, "elevenlabs_sfx"},
        include_fal=provider_override in {None, "fal"},
    )


def _generation_retry_policy(
    settings: Settings,
    *,
    max_attempts: int | None = None,
    initial_delay_sec: float | None = None,
    backoff_factor: float | None = None,
):
    from obify.generation import RetryPolicy

    retry = settings.generation.retry
    return RetryPolicy(
        max_attempts=max_attempts if max_attempts is not None else retry.max_attempts,
        initial_delay_sec=(
            initial_delay_sec
            if initial_delay_sec is not None
            else retry.initial_delay_sec
        ),
        backoff_factor=backoff_factor if backoff_factor is not None else retry.backoff_factor,
    )


def _require_current_plan_for_generation(
    video_path: Path,
    *,
    allow_unapproved_plan: bool,
    dry_run: bool,
) -> None:
    if dry_run or allow_unapproved_plan:
        return
    from obify.planning import assert_manifest_from_current_plan

    assert_manifest_from_current_plan(video_path)


def _validate_retry_options(
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
) -> None:
    if retry_attempts is not None and retry_attempts < 1:
        raise click.UsageError("--retry-attempts must be at least 1")
    if retry_delay is not None and retry_delay < 0:
        raise click.UsageError("--retry-delay must be at least 0")
    if retry_backoff is not None and retry_backoff < 1:
        raise click.UsageError("--retry-backoff must be at least 1")


def _print_generation_plan(plan, video_path: Path) -> None:
    if not plan.jobs:
        click.echo("No generated assets declared.")
        return
    for job in plan.jobs:
        rel_output = _relative_to_video(job.output_path, video_path)
        provider = job.provider or "default-provider"
        model = job.model or "default-model"
        click.echo(
            f"- {job.status.value:<7} {job.asset_type.value:<9} {job.scene_id:<12} "
            f"{rel_output} ({provider}/{model})"
        )
        if job.source_path is not None:
            click.echo(f"  source: {_relative_to_video(job.source_path, video_path)}")
        timing_source = job.params.get("timing_source")
        if timing_source:
            click.echo(f"  timing: {_format_timing_mode(str(timing_source))}")
        if job.reason:
            click.echo(f"  reason: {job.reason}")


def _print_generation_cost(estimate) -> None:
    if not estimate.lines:
        click.echo("No pending generated assets.")
        return
    for line in estimate.lines:
        quantity = line.quantity if line.quantity is not None else line.count
        click.echo(
            f"- {line.asset_type.value:<9} {line.count:>3} job(s) "
            f"{line.label} {quantity:g} {line.unit_label}(s) x "
            f"${line.unit_cost_usd:.4f} = {_format_estimated_usd(line.total_usd)}"
        )
    click.echo(f"Total: {_format_estimated_usd(estimate.total_usd)}")
    if estimate.timing_mode != "not_applicable":
        click.echo(f"Timing: {_format_timing_mode(estimate.timing_mode)}")
    click.secho("Note: estimates use configured provider/model pricing and may drift.", fg="yellow")


def _format_estimated_usd(value: float) -> str:
    return f"~${value:.2f}"


def _format_timing_mode(mode: str) -> str:
    if mode == "measured_voiceover":
        return "locked to measured voiceover"
    if mode == "hint":
        return "using script/manifest duration hints"
    if mode == "mixed":
        return "mixed measured voiceover and hint-based durations"
    return mode.replace("_", " ")


@cli.group(name="characters")
def characters_cmd() -> None:
    """Sync, generate, approve, and inspect character references."""


@characters_cmd.command(name="sync")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def characters_sync_cmd(ctx: click.Context, video_path: Path) -> None:
    """Sync the character registry from script.md or plan.json."""
    from obify.core.characters import sync_character_registry

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        registry = sync_character_registry(video_path)
    except Exception as exc:
        click.secho(f"characters sync error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Character sync: {video_path.name}", fg="cyan")
    click.echo(f"registry: {video_path / 'inputs' / 'references' / 'characters.yaml'}")
    if not registry.characters:
        click.echo("No characters declared in script.md or plan.json.")
        return
    for character in registry.characters:
        state = "approved" if character.approved else "draft"
        click.echo(f"- {character.id:<20} {state:<8} lock={character.lock_strength}")


@characters_cmd.command(name="status")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def characters_status_cmd(ctx: click.Context, video_path: Path) -> None:
    """Show character reference readiness for a video."""
    from obify.core.characters import inspect_character_status

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        report = inspect_character_status(video_path)
    except Exception as exc:
        click.secho(f"characters status error: {exc}", fg="red")
        raise SystemExit(1)

    color = "green" if report.ready else "red"
    click.secho(f"Character status: {video_path.name}", fg=color)
    click.echo(f"registry: {report.registry_path}")
    if not report.characters:
        click.echo("No characters declared.")
        return
    for item in report.characters:
        state = "ready" if item.ready else "blocked"
        fg = "green" if item.ready else "red"
        refs = len(item.reference_images)
        click.secho(
            f"- {state:<7} {item.id:<20} lock={item.lock_strength} refs={refs} "
            f"approved={'yes' if item.approved else 'no'}",
            fg=fg,
        )
        for missing in item.missing_reference_images:
            click.secho(f"  missing: {missing}", fg="red")
        if item.next_command:
            click.secho(f"  next: {item.next_command}", fg="yellow")
    if not report.ready:
        raise SystemExit(1)


@characters_cmd.command(name="generate")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--dry-run", is_flag=True, default=False, help="Preview character reference jobs.")
@click.option("--force", is_flag=True, help="Regenerate candidate references.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default="fal",
    show_default=True,
    help="Provider used for reference image generation.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.pass_context
def characters_generate_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
) -> None:
    """Generate candidate reference images for registered characters."""
    from obify.generation.references import build_character_references

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating character references") as loader:
            result = build_character_references(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"characters generate error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Character reference dry run" if dry_run else "Character reference generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No characters declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<24} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@characters_cmd.command(name="approve")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.argument("character_id")
@click.option(
    "--candidate",
    "candidate_path",
    type=click.Path(exists=False, dir_okay=False, path_type=Path),
    default=None,
    help="Candidate image to approve. Defaults to assets/references/characters/<id>/candidate.png.",
)
@click.pass_context
def characters_approve_cmd(
    ctx: click.Context,
    video_path: Path,
    character_id: str,
    candidate_path: Path | None,
) -> None:
    """Approve a candidate reference image for one character."""
    from obify.core.characters import approve_character_reference

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        if candidate_path is not None and not candidate_path.is_absolute():
            candidate_path = video_path / candidate_path
        character = approve_character_reference(
            video_path,
            character_id,
            candidate_path=candidate_path,
        )
    except Exception as exc:
        click.secho(f"characters approve error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"approved character: {character.id}", fg="green")
    for image in character.reference_images:
        click.echo(f"reference: {image}")


@generate_cmd.command(name="plan")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def generate_plan_cmd(ctx: click.Context, video_path: Path) -> None:
    """Show generated assets that Obify would create."""
    from obify.generation import plan_generation

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        plan = plan_generation(video_path)
    except Exception as exc:
        click.secho(f"generation plan error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Generation plan: {video_path.name}", fg="cyan")
    _print_generation_plan(plan, video_path)


@generate_cmd.command(name="readiness")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True, help="Treat existing outputs as pending.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Check readiness using a provider override.",
)
@click.pass_context
def generate_readiness_cmd(
    ctx: click.Context,
    video_path: Path,
    force: bool,
    provider_override: str | None,
) -> None:
    """Check generated asset readiness before paid provider calls."""
    from obify.generation import check_generation_readiness

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        report = check_generation_readiness(
            video_path,
            settings=settings,
            providers=providers,
            provider_override=provider_override,
            force=force,
        )
    except Exception as exc:
        click.secho(f"generation readiness error: {exc}", fg="red")
        raise SystemExit(1)

    _print_generation_readiness(report, video_path)
    if not report.ok:
        raise SystemExit(1)


@generate_cmd.command(name="cost")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def generate_cost_cmd(ctx: click.Context, video_path: Path) -> None:
    """Estimate generated asset cost from the current manifest."""
    from obify.generation import estimate_plan_cost, plan_generation

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        estimate = estimate_plan_cost(plan_generation(video_path))
    except Exception as exc:
        click.secho(f"generation cost error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Generation cost estimate: {video_path.name}", fg="cyan")
    _print_generation_cost(estimate)


@generate_cmd.command(name="report")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def generate_report_cmd(ctx: click.Context, video_path: Path) -> None:
    """Report provider usage from the latest generation summary."""
    from obify.generation import load_generation_usage_report

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        report = load_generation_usage_report(video_path)
    except Exception as exc:
        click.secho(f"generation report error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Generation usage report: {video_path.name}", fg="cyan")
    click.echo(f"Summary: {_relative_to_video(report.summary_path, video_path)}")
    if report.run_id:
        click.echo(f"Run ID: {report.run_id}")
    if report.generated_at:
        click.echo(f"Generated at: {report.generated_at}")
    click.echo(f"Status: {'ok' if report.ok else 'failed'}")
    click.echo(f"Total jobs: {report.total_jobs}")
    click.echo(f"Estimated successful cost: {_format_estimated_usd(report.estimated_total_usd)}")
    if report.timing_mode != "not_applicable":
        click.echo(f"Timing: {_format_timing_mode(report.timing_mode)}")
    if report.counts:
        click.echo(
            "Counts: "
            + ", ".join(f"{name}={count}" for name, count in sorted(report.counts.items()))
        )
    if report.character_locks:
        click.echo("Character locks:")
        for lock in report.character_locks:
            approved = "approved" if lock.approved else "unapproved"
            characters = ", ".join(lock.characters)
            click.echo(
                f"- {lock.asset_type:<9} {lock.scene_id}: {characters} "
                f"lock={lock.lock_strength or 'unknown'} refs={lock.reference_image_count} "
                f"{approved}"
            )
    if not report.providers:
        return
    click.echo("Providers:")
    for provider in report.providers:
        click.echo(
            f"- {provider.asset_type:<9} {provider.label}: "
            f"{provider.jobs} job(s), {provider.succeeded} succeeded, "
            f"{provider.failed} failed, {_format_estimated_usd(provider.estimated_total_usd)}"
        )
        if provider.timing_mode != "not_applicable":
            click.echo(f"  timing: {_format_timing_mode(provider.timing_mode)}")


@generate_cmd.command(name="all")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview generation job statuses without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Ignore existing outputs and cache metadata.")
@click.option(
    "--max-cost",
    "max_cost_usd",
    type=float,
    default=None,
    help="Abort if estimated pending generation cost exceeds this USD amount.",
)
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_all_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    max_cost_usd: float | None,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Prepare generation jobs for all declared generated assets."""
    from obify.generation import generate_all_assets
    from obify.planning import assert_manifest_from_current_plan

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        if not dry_run:
            if not allow_unapproved_plan:
                assert_manifest_from_current_plan(video_path)
            from obify.generation import check_generation_readiness

            readiness = check_generation_readiness(
                video_path,
                settings=settings,
                providers=providers,
                provider_override=provider_override,
                force=force,
            )
            if not readiness.ok:
                raise RuntimeError(_readiness_error_summary(readiness))
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating assets") as loader:
            result = generate_all_assets(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                max_cost_usd=max_cost_usd,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"generation run error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Generation dry run" if dry_run else "Generation run"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.results:
        click.echo("No generated assets declared.")
        return
    for stage in result.stages:
        if not stage.run.results:
            continue
        click.echo(f"{stage.name}:")
        for item in stage.run.results:
            rel_output = _relative_to_video(item.job.output_path, video_path)
            click.echo(
                f"- {item.status.value:<7} {item.job.asset_type.value:<9} "
                f"{item.job.scene_id:<12} {rel_output}"
            )
            if item.error:
                click.echo(f"  error: {item.error}")
    if not dry_run:
        if provider_override:
            click.secho("Provider execution completed where jobs were pending.", fg="green")
        else:
            click.secho(
                "Configured provider execution completed where jobs were pending.",
                fg="green",
            )
    if result.failed:
        raise SystemExit(1)


@cli.group(name="smoke")
def smoke_cmd() -> None:
    """Run the official Obify smoke workflow."""


@cli.group(name="cache")
def cache_cmd() -> None:
    """Inspect and maintain Obify cache artifacts."""


@cache_cmd.command(name="clean")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--planning", "areas", flag_value="planning", multiple=True, help="Clean cache/planning.")
@click.option("--generation", "areas", flag_value="generation", multiple=True, help="Clean cache/generation.")
@click.option("--render", "areas", flag_value="render", multiple=True, help="Clean cache/render.")
@click.option("--qa", "areas", flag_value="qa", multiple=True, help="Clean cache/qa.")
@click.option("--ops", "areas", flag_value="ops", multiple=True, help="Clean cache/ops.")
@click.option("--all", "all_areas", is_flag=True, help="Clean all known cache areas.")
@click.option("--dry-run", is_flag=True, help="Show what would be removed.")
@click.pass_context
def cache_clean_cmd(
    ctx: click.Context,
    video_path: Path,
    areas: tuple[str, ...],
    all_areas: bool,
    dry_run: bool,
) -> None:
    """Clean selected cache folders for one video."""
    from obify.core.cache_maintenance import clean_video_cache

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = clean_video_cache(
            video_path,
            areas=set(areas) if areas else None,
            all_areas=all_areas,
            dry_run=dry_run,
        )
    except Exception as exc:
        click.secho(f"cache clean error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Cache clean dry run" if dry_run else "Cache clean"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    for target in result.targets:
        click.echo(f"- {_relative_to_video(target, video_path)}")
    click.echo(
        f"{'Would remove' if dry_run else 'Removed'} "
        f"{result.removed_files} file(s), {result.removed_dirs} folder(s)."
    )


@smoke_cmd.command(name="run")
@click.argument(
    "video_path",
    required=False,
    default="examples/smoke-video",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
)
@click.option("--live", is_flag=True, help="Actually call paid providers and render.")
@click.option("--force", is_flag=True, help="Regenerate and re-render even if outputs exist.")
@click.option(
    "--max-cost",
    "max_cost_usd",
    type=float,
    default=2.0,
    show_default=True,
    help="Abort live smoke if estimated pending generation cost exceeds this USD amount.",
)
@click.option(
    "--renderer",
    type=_RENDERER_CHOICE,
    default=None,
    show_default=True,
    help="Renderer to use for the live smoke render.",
)
@click.pass_context
def smoke_run_cmd(
    ctx: click.Context,
    video_path: Path,
    live: bool,
    force: bool,
    max_cost_usd: float,
    renderer: str | None,
) -> None:
    """Run the official one-video smoke test.

    Without --live this is free: it only prints the generation plan, cost
    estimate, and the guarded command sequence.
    """
    from obify.core.quality import default_quality_report_path
    from obify.core.render_readiness import check_render_readiness
    from obify.generation import (
        check_generation_readiness,
        estimate_plan_cost,
        generate_all_assets,
        plan_generation,
    )

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        plan = plan_generation(video_path)
        estimate = estimate_plan_cost(plan)
    except Exception as exc:
        click.secho(f"smoke plan error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Smoke test: {video_path}", fg="cyan")
    click.secho("Generation plan:", fg="cyan")
    _print_generation_plan(plan, video_path)
    click.secho("Cost estimate:", fg="cyan")
    _print_generation_cost(estimate)

    if not live:
        click.secho("Dry run only. No provider calls, files, or renders were created.", fg="yellow")
        click.echo("Live command:")
        click.echo(f"obify smoke run {video_path} --live --force --max-cost {max_cost_usd:g}")
        click.echo("Equivalent manual sequence:")
        click.echo(f"obify generate readiness {video_path}")
        click.echo(f"obify generate cost {video_path}")
        click.echo(f"obify generate all {video_path} --force --max-cost {max_cost_usd:g}")
        click.echo(f"obify render readiness {video_path}")
        click.echo(f"obify build {video_path} --force")
        click.echo(f"obify qa {video_path}")
        return

    try:
        providers = _generation_provider_registry(settings)
        readiness = check_generation_readiness(
            video_path,
            settings=settings,
            providers=providers,
            force=force,
        )
        _print_generation_readiness(readiness, video_path)
        if not readiness.ok:
            raise RuntimeError(_readiness_error_summary(readiness))

        with _GenerationLoader("running smoke generation") as loader:
            generation = generate_all_assets(
                video_path,
                force=force,
                providers=providers,
                max_cost_usd=max_cost_usd,
                retry_policy=_generation_retry_policy(settings),
                progress_callback=loader.update,
            )
        if generation.failed:
            raise RuntimeError("one or more smoke generation jobs failed")

        render_report = check_render_readiness(video_path, settings=settings)
        _print_render_readiness(render_report, video_path)
        if not render_report.ok:
            raise RuntimeError("smoke render readiness failed")

        renderer_name = renderer or settings.renderer.default
        selected_renderer = _select_renderer(renderer_name, ffmpeg_exe=settings.ffmpeg.exe)
        result = run_videos(
            [video_path],
            renderer=selected_renderer,
            force=force,
            settings=settings,
        )[0]
        if result.outcome != JobOutcome.RENDERED:
            raise RuntimeError(result.error or f"smoke render outcome: {result.outcome.value}")
    except Exception as exc:
        click.secho(f"smoke error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"smoke rendered: {result.output_path}", fg="green")
    click.secho(f"qa report: {default_quality_report_path(video_path)}", fg="cyan")


@cli.group(name="render")
def render_cmd() -> None:
    """Inspect render readiness before building final MP4s."""


@render_cmd.command(name="readiness")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def render_readiness_cmd(ctx: click.Context, video_path: Path) -> None:
    """Check whether a video can be rendered safely."""
    from obify.core.render_readiness import check_render_readiness

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    report = check_render_readiness(video_path, settings=settings)
    _print_render_readiness(report, video_path)
    if not report.ok:
        raise SystemExit(1)


@generate_cmd.command(name="voiceover")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview voiceover generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if voiceover outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute voiceover generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run voiceover generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_voiceover_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared voiceover assets."""
    from obify.generation.voiceover import build_voiceovers

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating voiceovers") as loader:
            result = build_voiceovers(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"voiceover generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Voiceover generation dry run" if dry_run else "Voiceover generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated voiceovers declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@generate_cmd.command(name="stills")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview still generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if still outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute still generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run still generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_stills_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared still image assets."""
    from obify.generation.stills import build_stills

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating stills") as loader:
            result = build_stills(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"still generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Still generation dry run" if dry_run else "Still generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated stills declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@generate_cmd.command(name="motion")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview motion generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if motion outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute motion generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run motion generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_motion_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared motion video assets."""
    from obify.generation.motion import build_motion

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating motion") as loader:
            result = build_motion(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"motion generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Motion generation dry run" if dry_run else "Motion generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated motion declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@generate_cmd.command(name="music")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview music generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if music outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute music generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run music generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_music_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared music assets."""
    from obify.generation.music import build_music

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating music") as loader:
            result = build_music(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"music generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Music generation dry run" if dry_run else "Music generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated music declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@generate_cmd.command(name="sfx")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview sound effect generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if sound effect outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute sound effect generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run sound effect generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_sfx_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared sound effect assets."""
    from obify.generation.sfx import build_sound_effects

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating sound effects") as loader:
            result = build_sound_effects(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"sound effect generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Sound effect generation dry run" if dry_run else "Sound effect generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated sound effects declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


def _relative_to_video(path: Path, video_dir: Path) -> str:
    try:
        return path.resolve().relative_to(video_dir.resolve()).as_posix()
    except ValueError:
        return str(path)


def _print_generation_readiness(report, video_dir: Path) -> None:
    color = "green" if report.ok else "red"
    click.secho(f"Generation readiness: {video_dir.name}", fg=color)
    if not report.plan.jobs:
        click.echo("No generated assets declared.")
        return
    click.echo(
        "Assets: "
        + ", ".join(f"{kind}={count}" for kind, count in report.asset_counts.items())
    )
    click.echo(
        "Statuses: "
        + ", ".join(f"{status}={count}" for status, count in report.status_counts.items())
    )
    if report.issues:
        click.echo("Issues:")
        for issue in report.issues:
            fg = "red" if issue.level == "error" else "yellow"
            prefix = issue.level.upper()
            scope = ""
            if issue.asset_type and issue.scene_id:
                scope = f" {issue.asset_type.value}/{issue.scene_id}:"
            click.secho(f"- {prefix}{scope} {issue.message}", fg=fg)
    if report.ok:
        click.secho("OK: generation is ready", fg="green")


def _readiness_error_summary(report) -> str:
    first = report.errors[0].message if report.errors else "unknown readiness error"
    count = len(report.errors)
    suffix = "" if count == 1 else f" and {count - 1} more error(s)"
    return f"generation readiness failed: {first}{suffix}. Run `obify generate readiness`."


def _print_render_readiness(report, video_dir: Path) -> None:
    color = "green" if report.ok else "red"
    click.secho(f"Render readiness: {video_dir.name}", fg=color)
    if report.scene_list is None:
        click.echo("Scenes: 0")
    else:
        click.echo(
            f"Scenes: {len(report.scene_list.scenes)}, "
            f"duration={report.scene_list.total_duration_sec:.2f}s"
        )
        if report.output_path is not None:
            click.echo(f"Output: {_relative_to_video(report.output_path, video_dir)}")
    if report.issues:
        click.echo("Issues:")
        for issue in report.issues:
            fg = "red" if issue.level == "error" else "yellow"
            scope = f" {issue.scene_id}:" if issue.scene_id else ""
            click.secho(f"- {issue.level.upper()}{scope} {issue.message}", fg=fg)
    if report.ok:
        click.secho("OK: render is ready", fg="green")


def _select_renderer(name: str, *, ffmpeg_exe: str | None = None):
    if name == "fake":
        return FakeRenderer()
    if name == "ffmpeg":
        from obify.renderers.ffmpeg.renderer import FFmpegRenderer
        return FFmpegRenderer(ffmpeg_exe=ffmpeg_exe)
    raise click.UsageError(f"unknown renderer: {name!r}")


_KEN_BURNS_QUALITY_CHOICE = click.Choice(["standard", "premium"], case_sensitive=False)


def _ensure_slug(value: str, *, label: str) -> str:
    import re
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", value):
        raise click.UsageError(f"{label} must be lowercase-kebab-case, got {value!r}")
    return value


def _title_from_slug(slug: str) -> str:
    return " ".join(part.capitalize() for part in slug.split("-") if part)


def _write_yaml_new(path: Path, data: dict) -> None:
    if path.exists():
        raise click.ClickException(f"already exists: {path}")
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def _write_text_new(path: Path, text: str) -> None:
    if path.exists():
        raise click.ClickException(f"already exists: {path}")
    path.write_text(text, encoding="utf-8")


@cli.command(name="init")
@click.argument("workspace", type=click.Path(file_okay=False, path_type=Path))
def init_workspace(workspace: Path) -> None:
    """Create an obify workspace in a directory."""
    from obify.services.configuration import write_env_template

    workspace.mkdir(parents=True, exist_ok=True)
    settings_path = workspace / "obify.settings.yaml"
    env_path = workspace / ".env"
    content_dir = workspace / "content"
    (content_dir / "channels").mkdir(parents=True, exist_ok=True)
    _write_yaml_new(settings_path, {
        "content_root": "./content",
        "renderer": {"default": "ffmpeg"},
    })
    click.secho(f"created workspace: {workspace.resolve()}", fg="green")
    click.echo(f"settings: {settings_path}")
    click.echo(f"content: {content_dir}")
    if write_env_template(env_path):
        click.echo(f"env template: {env_path}")
    else:
        click.echo(f"env template exists: {env_path}")


@cli.command(name="init-config")
@click.option(
    "--config-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="User config directory. Defaults to ~/.config/obify.",
)
@click.option(
    "--content-root",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Content root to write into settings.yaml. Defaults to ~/obify/content.",
)
@click.option("--force", is_flag=True, help="Overwrite existing settings.yaml and .env template.")
def init_config(config_dir: Path | None, content_root: Path | None, force: bool) -> None:
    """Create user-level settings.yaml and .env template."""
    from obify.services.configuration import init_user_config

    result = init_user_config(config_dir=config_dir, content_root=content_root, force=force)
    click.secho(f"created config directory: {result.config_dir}", fg="green")
    click.echo(f"settings: {result.settings_path}")
    click.echo(f"env template: {result.env_path}")
    click.echo(f"content root: {result.content_root}")
    if result.skipped:
        click.secho("skipped existing files; pass --force to overwrite:", fg="yellow")
        for path in result.skipped:
            click.echo(f"- {path}")
    click.echo("Fill in provider keys in .env, then restart Codex/MCP clients.")


@cli.group()
def create() -> None:
    """Create channel and video skeletons."""


@create.command(name="channel")
@click.argument("channel_slug")
@click.option("--name", default=None, help="Human-readable channel name.")
@click.option(
    "--ken-burns-quality",
    type=_KEN_BURNS_QUALITY_CHOICE,
    default="standard",
    show_default=True,
    help="Ken Burns render quality for this channel.",
)
@click.pass_context
def create_channel(
    ctx: click.Context,
    channel_slug: str,
    name: str | None,
    ken_burns_quality: str,
) -> None:
    """Create a channel skeleton under content_root."""
    settings: Settings = ctx.obj["settings"]
    channel_slug = _ensure_slug(channel_slug, label="channel slug")
    channel_dir = settings.content_root / "channels" / channel_slug
    if channel_dir.exists():
        raise click.ClickException(f"channel already exists: {channel_dir}")

    create_channel_layout(channel_dir)
    _write_yaml_new(channel_dir / "channel.yaml", {
        "name": name or _title_from_slug(channel_slug),
        "defaults": {
            "output": {
                "resolution": "1920x1080",
                "framerate": 30,
                "format": "mp4",
                "codec": "h264",
                "style": "cinematic",
                "default_ken_burns": "subtle_zoom_in",
                "ken_burns_quality": ken_burns_quality,
                "transition_dur_sec": 0.4,
            },
            "audio": {"voiceover_gain_db": 0},
        },
    })
    click.secho(f"created channel: {channel_dir}", fg="green")


@create.command(name="video")
@click.argument("channel_slug")
@click.argument("video_slug")
@click.option("--title", default=None, help="Human-readable video title.")
@click.pass_context
def create_video(
    ctx: click.Context,
    channel_slug: str,
    video_slug: str,
    title: str | None,
) -> None:
    """Create a video skeleton under a channel."""
    settings: Settings = ctx.obj["settings"]
    channel_slug = _ensure_slug(channel_slug, label="channel slug")
    video_slug = _ensure_slug(video_slug, label="video slug")
    channel_dir = _resolve_channel_path(Path(channel_slug), settings)
    if not channel_dir.exists():
        raise click.ClickException(
            f"channel not found: {channel_slug}. Create it first with "
            f"`obify create channel {channel_slug}`."
        )
    video_dir = channel_dir / "videos" / video_slug
    if video_dir.exists():
        raise click.ClickException(f"video already exists: {video_dir}")

    create_video_layout(video_dir)
    resolved_title = title or _title_from_slug(video_slug)
    _write_text_new(video_dir / "script.md", default_script_template(resolved_title))
    _write_yaml_new(video_dir / "obify.yaml", default_video_config(resolved_title, video_slug))
    _write_yaml_new(video_dir / "manifest.yaml", {
        "version": 1,
        "title": resolved_title,
        "slug": video_slug,
        "scenes": [
            {
                "id": "scene-01",
                "voiceover": "assets/voiceover/01-scene.mp3",
                "visual": {
                    "type": "still",
                    "path": "assets/stills/shot-01.png",
                    "fit": "cover",
                },
            },
        ],
    })
    click.secho(f"created video: {video_dir}", fg="green")


@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True, help="Re-render even if state says done.")
@click.option("--renderer", type=_RENDERER_CHOICE, default=None,
              show_default=True, help="Renderer to use (default from settings or 'ffmpeg').")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Render even when manifest.yaml lacks current approved-plan provenance.",
)
@click.option(
    "--trace-visual-timing",
    is_flag=True,
    help="Print assembled visual clip timing and exit before rendering.",
)
@click.pass_context
def build(
    ctx: click.Context,
    video_path: Path,
    force: bool,
    renderer: str | None,
    allow_unapproved_plan: bool,
    trace_visual_timing: bool,
) -> None:
    """Render a single video."""
    from obify.planning import assert_manifest_from_current_plan
    from obify.core.render_readiness import check_render_readiness, render_readiness_error_summary

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)
    if not allow_unapproved_plan:
        try:
            assert_manifest_from_current_plan(video_path)
        except Exception as exc:
            click.secho(f"build error: {exc}", fg="red")
            raise SystemExit(1)
    if trace_visual_timing:
        readiness = check_render_readiness(video_path, settings=settings)
        if not readiness.ok:
            click.secho(render_readiness_error_summary(readiness), fg="red")
            raise SystemExit(1)
        assert readiness.scene_list is not None
        _print_visual_timing_trace(readiness.scene_list)
        return
    name = renderer or settings.renderer.default
    r = _select_renderer(name, ffmpeg_exe=settings.ffmpeg.exe)

    bp = BuildProgress(video_name=video_path.name)
    with bp as rp:
        results = run_videos(
            [video_path],
            renderer=r,
            force=force,
            progress=lambda _vname: _NullCM(rp),
            settings=settings,
            status_cb=bp.set_status,
        )
    result = results[0]
    if result.outcome == JobOutcome.RENDERED:
        click.secho(f"rendered: {result.output_path}", fg="green")
    elif result.outcome == JobOutcome.SKIPPED:
        click.secho(f"skipped (already done): {video_path}", fg="yellow")
    else:
        click.secho(f"failed: {result.error}", fg="red")
        raise SystemExit(1)


def _print_visual_timing_trace(scene_list) -> None:
    click.secho(
        f"Visual timing: {scene_list.title} ({scene_list.slug}) "
        f"{scene_list.total_duration_sec:.2f}s",
        fg="cyan",
    )
    for scene in scene_list.scenes:
        scene_start = scene.start_sec
        scene_end = scene.start_sec + scene.duration_sec
        click.secho(
            f"- {scene.id}: {scene_start:.2f}s -> {scene_end:.2f}s "
            f"({scene.duration_sec:.2f}s)",
            fg="cyan",
        )
        cursor = scene_start
        for index, clip in enumerate(scene.visuals, start=1):
            duration = float(clip.duration_sec or 0.0)
            start = cursor
            end = cursor + duration
            clip_id = clip.id or f"{scene.id}_clip_{index:02d}"
            click.echo(
                f"  {clip_id}: {start:.2f}s -> {end:.2f}s "
                f"({duration:.2f}s, scene {start - scene_start:.2f}s -> {end - scene_start:.2f}s)"
            )
            cursor = end


@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--allow-stale-render",
    is_flag=True,
    help="Run QA even when cache/render/summary.json is missing or stale.",
)
@click.pass_context
def qa(ctx: click.Context, video_path: Path, allow_stale_render: bool) -> None:
    """Inspect the rendered MP4 against the manifest's YouTube-ready basics."""
    from obify.core.quality import (
        default_quality_report_path,
        inspect_output,
        write_quality_report,
    )
    from obify.core.render_summary import (
        assert_render_summary_current,
        load_render_summary,
        production_metadata_from_render_summary,
    )

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        click.secho(f"error: no manifest.yaml at {manifest}", fg="red")
        raise SystemExit(2)
    try:
        if allow_stale_render:
            try:
                render_summary = load_render_summary(video_path)
            except Exception:
                render_summary = {}
        else:
            render_summary = assert_render_summary_current(video_path)
        scene_list = assemble(manifest, settings=settings)
        output_path = video_path / "output" / f"{scene_list.slug}.mp4"
        report = inspect_output(output_path, scene_list)
        report = type(report)(
            output_path=report.output_path,
            checks=report.checks,
            expected_duration_sec=report.expected_duration_sec,
            actual_duration_sec=report.actual_duration_sec,
            production=(
                production_metadata_from_render_summary(render_summary)
                if render_summary
                else None
            ),
        )
        report_path = write_quality_report(report, default_quality_report_path(video_path))
    except Exception as e:
        click.secho(f"qa error: {e}", fg="red")
        raise SystemExit(1)

    color = "green" if report.ok else "red"
    click.secho(f"QA {report.summary()}: {report.output_path}", fg=color)
    for check in report.checks:
        mark = "OK" if check.ok else ("WARN" if check.severity == "warning" else "FAIL")
        fg = "green" if check.ok else ("yellow" if check.severity == "warning" else "red")
        click.secho(f"{mark:<4} {check.name:<14} {check.detail}", fg=fg)
    click.secho(f"report: {report_path}", fg="cyan")
    if not report.ok:
        raise SystemExit(1)


@cli.group(name="production")
def production_cmd() -> None:
    """Inspect final production readiness and release reports."""


@production_cmd.command(name="status")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def production_status_cmd(ctx: click.Context, video_path: Path) -> None:
    """Check whether one video is ready to publish."""
    from obify.core.production_status import inspect_production_status

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    status = inspect_production_status(video_path)
    color = "green" if status.ok else "red"
    click.secho(f"Production status: {video_path.name}", fg=color)
    for check in status.checks:
        mark = "OK" if check.ok else "BLOCKED"
        fg = "green" if check.ok else "red"
        click.secho(f"{mark:<7} {check.name:<20} {check.detail}", fg=fg)
    if status.next_command:
        click.secho(f"next: {status.next_command}", fg="yellow")
    if not status.ok:
        raise SystemExit(1)


@production_cmd.command(name="report")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def production_report_cmd(ctx: click.Context, video_path: Path) -> None:
    """Write a consolidated production readiness report."""
    from obify.core.production_status import (
        inspect_production_status,
        write_production_report,
    )

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    status = inspect_production_status(video_path)
    report_path = write_production_report(status)
    color = "green" if status.ok else "red"
    click.secho(f"production report: {report_path}", fg=color)
    if status.next_command:
        click.secho(f"next: {status.next_command}", fg="yellow")
    if not status.ok:
        raise SystemExit(1)


@cli.command()
@click.argument("channel_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True)
@click.option("--renderer", type=_RENDERER_CHOICE, default=None, show_default=True)
@click.option("--fail-fast", is_flag=True)
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Render channel videos even when manifests lack current approved-plan provenance.",
)
@click.pass_context
def batch(ctx: click.Context, channel_path: Path, force: bool,
          renderer: str | None, fail_fast: bool, allow_unapproved_plan: bool) -> None:
    """Render every video in a channel."""
    settings: Settings = ctx.obj["settings"]
    channel_path = _resolve_channel_path(channel_path, settings)
    videos_dir = channel_path / "videos"
    if not videos_dir.exists():
        raise click.ClickException(f"no videos/ directory under {channel_path}")
    video_dirs = sorted(d for d in videos_dir.iterdir()
                         if d.is_dir() and (d / "manifest.yaml").exists())
    if not video_dirs:
        click.secho("no videos found", fg="yellow")
        return

    name = renderer or settings.renderer.default
    r = _select_renderer(name, ffmpeg_exe=settings.ffmpeg.exe)

    with BatchProgress(total_videos=len(video_dirs)) as bp:
        results = run_videos(
            video_dirs,
            renderer=r,
            force=force,
            fail_fast=fail_fast,
            progress=bp.start_video,
            on_video_done=bp.video_done,
            settings=settings,
            status_cb=bp.set_status,
            require_approved_plan=not allow_unapproved_plan,
        )
    failed = sum(1 for res in results if res.outcome == JobOutcome.FAILED)
    for res in results:
        if res.outcome == JobOutcome.FAILED:
            click.secho(f"  FAILED {res.video_dir.name}: {res.error}", fg="red")
    if failed:
        raise SystemExit(1)


@cli.command(name="batch-generate")
@click.argument("channel_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--dry-run", is_flag=True, default=False)
@click.option("--force", is_flag=True)
@click.option("--fail-fast", is_flag=True)
@click.option(
    "--max-cost",
    "max_cost_usd",
    type=float,
    default=None,
    help="Abort if estimated pending batch generation cost exceeds this USD amount.",
)
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run batch generation even when manifests lack current approved-plan provenance.",
)
@click.pass_context
def batch_generate(
    ctx: click.Context,
    channel_path: Path,
    dry_run: bool,
    force: bool,
    fail_fast: bool,
    max_cost_usd: float | None,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared source assets for every video in a channel."""
    from obify.generation import generate_channel_assets

    settings: Settings = ctx.obj["settings"]
    channel_path = _resolve_channel_path(channel_path, settings)
    try:
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        result = generate_channel_assets(
            channel_path,
            force=force,
            dry_run=dry_run,
            providers=providers,
            provider_override=provider_override,
            max_cost_usd=max_cost_usd,
            fail_fast=fail_fast,
            retry_policy=retry_policy,
            require_approved_plan=not allow_unapproved_plan,
        )
    except Exception as exc:
        click.secho(f"batch generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Batch generation dry run" if dry_run else "Batch generation"
    click.secho(f"{label}: {channel_path.name}", fg="cyan")
    if not result.items:
        click.echo("No videos found.")
        return
    click.echo(f"Estimated pending cost: {_format_estimated_usd(result.estimate.total_usd)}")
    for item in result.items:
        if item.error:
            click.secho(f"- failed   {item.video_dir.name}: {item.error}", fg="red")
            continue
        assert item.result is not None
        status = "ok" if item.result.ok else "failed"
        total = len(item.result.results)
        failed = len(item.result.failed)
        fg = "green" if item.result.ok else "red"
        click.secho(
            f"- {status:<7} {item.video_dir.name}: {total} job(s), {failed} failed",
            fg=fg,
        )
    if result.failed:
        raise SystemExit(1)


@cli.command(name="list")
@click.argument("channel_path", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.pass_context
def list_videos(ctx: click.Context, channel_path: Path) -> None:
    """List videos in a channel and their render state."""
    videos_dir = channel_path / "videos"
    if not videos_dir.exists():
        raise click.ClickException(f"no videos/ directory under {channel_path}")
    for d in sorted(videos_dir.iterdir()):
        if not d.is_dir() or not (d / "manifest.yaml").exists():
            continue
        state = load_state(d / ".state.json")
        click.echo(f"{d.name:<40} {state.status.value}")


@cli.command()
@click.pass_context
def doctor(ctx: click.Context) -> None:
    """Preflight checks: ffprobe, ffmpeg."""
    settings: Settings = ctx.obj["settings"]
    ffmpeg_path = settings.ffmpeg.exe or shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    failures: list[str] = []

    if ffprobe_path is None:
        failures.append("ffprobe not found on PATH (install ffmpeg)")
    else:
        click.secho(f"OK ffprobe: {ffprobe_path}", fg="green")

    if ffmpeg_path is None:
        failures.append("ffmpeg not found on PATH (install ffmpeg or set ffmpeg.exe in settings)")
    elif settings.ffmpeg.exe and not Path(ffmpeg_path).exists():
        failures.append(f"ffmpeg.exe in settings points at non-existent path: {ffmpeg_path}")
    else:
        click.secho(f"OK ffmpeg: {ffmpeg_path}", fg="green")

    if failures:
        for f in failures:
            click.secho(f"FAIL {f}", fg="red")
        raise SystemExit(1)


@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--model", default="small.en", show_default=True,
              help="Whisper model: tiny, base, small, medium, large (or .en variants for English-only)")
@click.option("--force", is_flag=True, help="Re-transcribe even if cached.")
@click.pass_context
def transcribe(ctx: click.Context, video_path: Path, model: str, force: bool) -> None:
    """Transcribe all voiceovers for a video. Caches results next to each MP3."""
    from obify.core.transcription import transcribe as transcribe_audio
    settings = ctx.obj["settings"]
    resolved = _resolve_video_path(video_path, settings)
    vo_dir = resolved / "assets" / "voiceover"
    if not vo_dir.exists():
        raise click.ClickException(f"no assets/voiceover/ under {resolved}")
    mp3s = sorted(vo_dir.glob("*.mp3"))
    if not mp3s:
        click.secho("no voiceover MP3s found", fg="yellow")
        return
    for mp3 in mp3s:
        click.echo(f"transcribing {mp3.name} ...", nl=False)
        result = transcribe_audio(mp3, model_name=model, force=force)
        click.echo(f" {len(result.words)} words")
