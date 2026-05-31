from __future__ import annotations

import json
import subprocess
from pathlib import Path

import click

from obify.cli.progress import BuildProgress
from obify.cli.root import _resolve_video_path, cli
from obify.core.assembler import assemble
from obify.core.models import Scene
from obify.core.settings import Settings
from obify.core.timeline import EditTimeline
from obify.core.timeline_compiler import timeline_from_scene_list
from obify.core.timeline_quality import TimelineQAReport, check_timeline_quality
from obify.renderers.ffmpeg.filtergraph import build_scene_video_command
from obify.renderers.ffmpeg.renderer import FFmpegRenderer


def _timeline_dir(video_path: Path) -> Path:
    return video_path / "cache" / "timeline"


def _preview_dir(video_path: Path) -> Path:
    return video_path / "cache" / "previews"


def _load_timeline(video_path: Path, settings: Settings) -> EditTimeline:
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        raise click.ClickException(f"no manifest.yaml at {manifest}")
    return timeline_from_scene_list(assemble(manifest, settings=settings))


def _write_timeline_json(timeline: EditTimeline, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(timeline.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return output_path


def _write_timeline_markdown(timeline: EditTimeline, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# {timeline.title}",
        "",
        f"- slug: `{timeline.slug}`",
        f"- duration: `{timeline.duration_sec:g}s`",
        f"- video tracks: `{len(timeline.video_tracks)}`",
        f"- audio tracks: `{len(timeline.audio_tracks)}`",
        f"- transitions: `{len(timeline.transitions)}`",
        "",
        "## Tracks",
        "",
    ]
    for track in (*timeline.video_tracks, *timeline.audio_tracks):
        lines.append(f"### {track.id}")
        lines.append("")
        lines.append("| clip | kind | scene | start | end | role |")
        lines.append("| --- | --- | --- | ---: | ---: | --- |")
        for clip in track.clips:
            lines.append(
                f"| `{clip.id}` | {clip.kind} | {clip.scene_id or ''} | "
                f"{clip.start_sec:g} | {clip.end_sec:g} | {clip.role or ''} |"
            )
        lines.append("")
    if timeline.transitions:
        lines.extend(["## Transitions", ""])
        lines.append("| transition | type | start | duration | from | to |")
        lines.append("| --- | --- | ---: | ---: | --- | --- |")
        for transition in timeline.transitions:
            lines.append(
                f"| `{transition.id}` | {transition.type} | {transition.start_sec:g} | "
                f"{transition.duration_sec:g} | {transition.from_clip_id or ''} | "
                f"{transition.to_clip_id or ''} |"
            )
        lines.append("")
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def _write_timeline_qa_json(report: TimelineQAReport, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return output_path


def _write_timeline_qa_markdown(report: TimelineQAReport, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# Timeline QA: {report.title}",
        "",
        f"- slug: `{report.slug}`",
        f"- duration: `{report.duration_sec:g}s`",
        f"- status: `{report.summary()}`",
        f"- errors: `{len(report.errors)}`",
        f"- warnings: `{len(report.warnings)}`",
        "",
    ]
    if report.issues:
        lines.append("| level | check | track | scene | clip | message |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for issue in report.issues:
            message = issue.message.replace("|", "\\|")
            lines.append(
                f"| {issue.level} | {issue.check} | {issue.track or ''} | "
                f"{issue.scene_id or ''} | {issue.clip_id or ''} | {message} |"
            )
    else:
        lines.append("No timeline QA issues found.")
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def _scene_by_id(scenes: list[Scene], scene_id: str) -> Scene:
    for scene in scenes:
        if scene.id == scene_id:
            return scene
    raise click.ClickException(f"unknown scene id: {scene_id}")


@cli.group(name="timeline")
def timeline_cmd() -> None:
    """Inspect and export the compiled edit timeline."""


@timeline_cmd.command(name="inspect")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def timeline_inspect_cmd(ctx: click.Context, video_path: Path) -> None:
    """Print a compact timeline summary."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    timeline = _load_timeline(video_path, settings)
    click.secho(f"Timeline: {timeline.title}", fg="cyan")
    click.echo(f"slug: {timeline.slug}")
    click.echo(f"duration: {timeline.duration_sec:g}s")
    click.echo(f"video tracks: {len(timeline.video_tracks)}")
    for track in timeline.video_tracks:
        click.echo(f"- {track.id}: {len(track.clips)} clip(s)")
    click.echo(f"audio tracks: {len(timeline.audio_tracks)}")
    for track in timeline.audio_tracks:
        click.echo(f"- {track.id}: {len(track.clips)} clip(s)")
    click.echo(f"transitions: {len(timeline.transitions)}")
    click.echo(f"markers: {len(timeline.markers)}")


@timeline_cmd.command(name="export")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--format", "fmt", type=click.Choice(["json", "md", "both"]), default="both", show_default=True)
@click.pass_context
def timeline_export_cmd(ctx: click.Context, video_path: Path, fmt: str) -> None:
    """Write timeline JSON/Markdown files under cache/timeline."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    timeline = _load_timeline(video_path, settings)
    out_dir = _timeline_dir(video_path)
    written: list[Path] = []
    if fmt in {"json", "both"}:
        written.append(_write_timeline_json(timeline, out_dir / "timeline.json"))
    if fmt in {"md", "both"}:
        written.append(_write_timeline_markdown(timeline, out_dir / "timeline.md"))
    for path in written:
        click.secho(f"wrote: {path}", fg="green")


@timeline_cmd.command(name="qa")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--format", "fmt", type=click.Choice(["json", "md", "both"]), default="both", show_default=True)
@click.pass_context
def timeline_qa_cmd(ctx: click.Context, video_path: Path, fmt: str) -> None:
    """Check the compiled timeline before rendering."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    timeline = _load_timeline(video_path, settings)
    report = check_timeline_quality(timeline)
    color = "green" if report.ok else "red"
    click.secho(f"Timeline QA: {video_path.name}", fg=color)
    click.echo(report.summary())
    for issue in report.issues:
        prefix = "ERROR" if issue.level == "error" else "WARNING"
        scope = " ".join(
            part
            for part in (
                f"track={issue.track}" if issue.track else "",
                f"scene={issue.scene_id}" if issue.scene_id else "",
                f"clip={issue.clip_id}" if issue.clip_id else "",
            )
            if part
        )
        click.echo(f"{prefix}: {issue.message}" + (f" ({scope})" if scope else ""))
    out_dir = _timeline_dir(video_path)
    written: list[Path] = []
    if fmt in {"json", "both"}:
        written.append(_write_timeline_qa_json(report, out_dir / "qa.json"))
    if fmt in {"md", "both"}:
        written.append(_write_timeline_qa_markdown(report, out_dir / "qa.md"))
    for path in written:
        click.secho(f"wrote: {path}", fg="green")
    if not report.ok:
        ctx.exit(1)


@cli.group(name="preview")
def preview_cmd() -> None:
    """Render small preview clips for timeline review."""


@preview_cmd.command(name="scene")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.argument("scene_id")
@click.option("--output", "output_path", type=click.Path(dir_okay=False, path_type=Path), default=None)
@click.pass_context
def preview_scene_cmd(
    ctx: click.Context,
    video_path: Path,
    scene_id: str,
    output_path: Path | None,
) -> None:
    """Render one scene's picture-only preview MP4."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    scene_list = assemble(video_path / "manifest.yaml", settings=settings)
    scene = _scene_by_id(scene_list.scenes, scene_id)
    output_path = output_path or _preview_dir(video_path) / f"{scene_id}.mp4"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    renderer = FFmpegRenderer(
        ffmpeg_exe=settings.ffmpeg.exe,
        temp_dir=settings.ffmpeg.temp_dir,
    )
    cmd = build_scene_video_command(scene, scene_list.output, output_path)
    if settings.ffmpeg.exe:
        cmd[0] = settings.ffmpeg.exe
    progress = BuildProgress(video_name=f"{video_path.name}:{scene_id}")
    with progress as rp:
        progress.set_status("rendering preview")
        renderer._render_command(
            cmd,
            output_path,
            total_duration_sec=scene.duration_sec,
            progress_cb=rp.update,
        )
    click.secho(f"preview: {output_path}", fg="green")


@preview_cmd.command(name="range")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--start", "start_sec", type=float, required=True, help="Start time in seconds.")
@click.option("--duration", "duration_sec", type=float, required=True, help="Preview duration in seconds.")
@click.option("--output", "output_path", type=click.Path(dir_okay=False, path_type=Path), default=None)
@click.pass_context
def preview_range_cmd(
    ctx: click.Context,
    video_path: Path,
    start_sec: float,
    duration_sec: float,
    output_path: Path | None,
) -> None:
    """Trim a preview range from the rendered master MP4."""
    if start_sec < 0:
        raise click.UsageError("--start must be >= 0")
    if duration_sec <= 0:
        raise click.UsageError("--duration must be > 0")
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    scene_list = assemble(video_path / "manifest.yaml", settings=settings)
    master = video_path / "output" / f"{scene_list.slug}.mp4"
    if not master.exists():
        raise click.ClickException(f"rendered master not found: {master}")
    output_path = output_path or _preview_dir(video_path) / (
        f"range_{_filename_number(start_sec)}_{_filename_number(duration_sec)}.mp4"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = settings.ffmpeg.exe or "ffmpeg"
    cmd = [
        ffmpeg,
        "-y",
        "-ss",
        f"{start_sec:g}",
        "-i",
        master.as_posix(),
        "-t",
        f"{duration_sec:g}",
        "-c",
        "copy",
        output_path.as_posix(),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise click.ClickException(f"ffmpeg preview range failed: {result.stderr}")
    click.secho(f"preview: {output_path}", fg="green")


def _filename_number(value: float) -> str:
    return f"{value:g}".replace(".", "_")
