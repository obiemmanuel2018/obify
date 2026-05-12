from __future__ import annotations

import shutil
from pathlib import Path

import click
import yaml

from obify.cli.progress import BatchProgress, BuildProgress
from obify.core.assembler import assemble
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
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        click.secho(f"error: no manifest.yaml at {manifest}", fg="red")
        raise SystemExit(2)
    try:
        sl = assemble(manifest, settings=settings)
    except Exception as e:
        click.secho(f"validation error: {e}", fg="red")
        raise SystemExit(1)
    click.secho(f"OK: {sl.title} ({sl.slug}) — {len(sl.scenes)} scenes, "
                f"{sl.total_duration_sec:.2f}s total", fg="green")


@cli.command(name="inspect")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def inspect_cmd(ctx: click.Context, video_path: Path) -> None:
    """Fast readiness check without transcription, agent calls, or rendering."""
    from obify.core.inspect import inspect_video

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    report = inspect_video(video_path, agent_available=bool(settings.agent.api_key))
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


@cli.group(name="manifest")
def manifest_cmd() -> None:
    """Inspect and maintain video manifests."""


@manifest_cmd.command(name="audit")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--write-report",
    is_flag=True,
    help="Write manifest.audit.md inside the video folder.",
)
@click.pass_context
def manifest_audit_cmd(ctx: click.Context, video_path: Path, write_report: bool) -> None:
    """Audit transcript anchors, music timing, and referenced assets."""
    from obify.core.manifest_audit import audit_manifest

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        click.secho(f"error: no manifest.yaml at {manifest}", fg="red")
        raise SystemExit(2)

    report = audit_manifest(manifest)
    if write_report:
        report_path = video_path / "manifest.audit.md"
        report_path.write_text(report.to_markdown(), encoding="utf-8")
        click.echo(f"wrote: {report_path}")

    color = "green" if report.ok else "red"
    click.secho(
        f"Manifest audit: {video_path.name} - "
        f"{len(report.visual_anchors)} anchors, {len(report.music_cues)} music cues, "
        f"{report.total_duration_sec:.2f}s estimated",
        fg=color,
    )
    if not report.issues:
        click.secho("OK: no manifest audit issues found", fg="green")
        return
    for issue in report.issues:
        fg = "red" if issue.level == "error" else "yellow"
        click.secho(f"{issue.level.upper()}: {issue.message}", fg=fg)
    if not report.ok:
        raise SystemExit(1)


@manifest_cmd.command(name="generate")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--output-name",
    default="manifest.generated.yaml",
    show_default=True,
    help="Generated manifest filename.",
)
@click.pass_context
def manifest_generate_cmd(
    ctx: click.Context,
    video_path: Path,
    output_name: str,
) -> None:
    """Generate a candidate manifest with the configured Claude/Anthropic agent."""
    from obify.cli.progress import GenerateProgress
    from obify.core.manifest_builder import ManifestBuilderError, generate_manifest

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not video_path.exists():
        click.secho(f"error: video folder not found: {video_path}", fg="red")
        raise SystemExit(2)
    try:
        with GenerateProgress(video_name=video_path.name) as gp:
            result = generate_manifest(
                video_path,
                settings,
                output_name=output_name,
                status_cb=gp.set_status,
            )
    except ManifestBuilderError as exc:
        click.secho(f"manifest generate error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"generated: {result.output_path}", fg="green")
    for note in result.notes:
        click.echo(f"- {note}")


def _select_renderer(name: str, *, ffmpeg_exe: str | None = None):
    if name == "fake":
        return FakeRenderer()
    if name == "ffmpeg":
        from obify.renderers.ffmpeg.renderer import FFmpegRenderer
        return FFmpegRenderer(ffmpeg_exe=ffmpeg_exe)
    raise click.UsageError(f"unknown renderer: {name!r}")


_RENDERER_CHOICE = click.Choice(["fake", "ffmpeg"], case_sensitive=False)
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


@cli.command(name="init")
@click.argument("workspace", type=click.Path(file_okay=False, path_type=Path))
def init_workspace(workspace: Path) -> None:
    """Create an obify workspace in a directory."""
    workspace.mkdir(parents=True, exist_ok=True)
    settings_path = workspace / "obify.settings.yaml"
    content_dir = workspace / "content"
    (content_dir / "channels").mkdir(parents=True, exist_ok=True)
    _write_yaml_new(settings_path, {
        "content_root": "./content",
        "renderer": {"default": "ffmpeg"},
    })
    click.secho(f"created workspace: {workspace.resolve()}", fg="green")
    click.echo(f"settings: {settings_path}")
    click.echo(f"content: {content_dir}")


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

    (channel_dir / "brand").mkdir(parents=True)
    (channel_dir / "videos").mkdir()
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

    for subdir in (
        "assets/voiceover",
        "assets/stills",
        "assets/motion",
        "assets/music",
        "output",
        "cache",
    ):
        (video_dir / subdir).mkdir(parents=True, exist_ok=True)
    _write_yaml_new(video_dir / "manifest.yaml", {
        "version": 1,
        "title": title or _title_from_slug(video_slug),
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


def _clear_agent_cache(video_dir: Path) -> int:
    """Delete all `*.agent-*.json` cache files under the video's voiceover dir.

    Returns the number of files removed. The Whisper transcription cache is
    intentionally left alone — it's expensive to regenerate and rarely the
    source of an alignment problem.
    """
    vo_dir = video_dir / "assets" / "voiceover"
    if not vo_dir.exists():
        return 0
    count = 0
    for f in vo_dir.glob("*.agent-*.json"):
        f.unlink()
        count += 1
    return count


@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True, help="Re-render even if state says done.")
@click.option("--reagent", is_flag=True,
              help="Clear cached agent alignments and re-call the LLM. Implies --force.")
@click.option("--renderer", type=_RENDERER_CHOICE, default=None,
              show_default=True, help="Renderer to use (default from settings or 'ffmpeg').")
@click.pass_context
def build(ctx: click.Context, video_path: Path, force: bool, reagent: bool,
          renderer: str | None) -> None:
    """Render a single video."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if reagent:
        n = _clear_agent_cache(video_path)
        click.secho(f"cleared {n} agent cache file(s)", fg="cyan")
        force = True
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


@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def qa(ctx: click.Context, video_path: Path) -> None:
    """Inspect the rendered MP4 against the manifest's YouTube-ready basics."""
    from obify.core.quality import inspect_output

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        click.secho(f"error: no manifest.yaml at {manifest}", fg="red")
        raise SystemExit(2)
    try:
        scene_list = assemble(manifest, settings=settings)
        output_path = video_path / "output" / f"{scene_list.slug}.mp4"
        report = inspect_output(output_path, scene_list)
    except Exception as e:
        click.secho(f"qa error: {e}", fg="red")
        raise SystemExit(1)

    color = "green" if report.ok else "red"
    click.secho(f"QA {report.summary()}: {report.output_path}", fg=color)
    for check in report.checks:
        mark = "OK" if check.ok else "FAIL"
        click.secho(f"{mark:<4} {check.name:<14} {check.detail}", fg="green" if check.ok else "red")
    if not report.ok:
        raise SystemExit(1)


@cli.command()
@click.argument("channel_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True)
@click.option("--reagent", is_flag=True,
              help="Clear cached agent alignments for every video and re-call the LLM. Implies --force.")
@click.option("--renderer", type=_RENDERER_CHOICE, default=None, show_default=True)
@click.option("--fail-fast", is_flag=True)
@click.pass_context
def batch(ctx: click.Context, channel_path: Path, force: bool, reagent: bool,
          renderer: str | None, fail_fast: bool) -> None:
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

    if reagent:
        total = sum(_clear_agent_cache(v) for v in video_dirs)
        click.secho(f"cleared {total} agent cache file(s) across {len(video_dirs)} videos", fg="cyan")
        force = True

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
        )
    failed = sum(1 for res in results if res.outcome == JobOutcome.FAILED)
    for res in results:
        if res.outcome == JobOutcome.FAILED:
            click.secho(f"  FAILED {res.video_dir.name}: {res.error}", fg="red")
    if failed:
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
