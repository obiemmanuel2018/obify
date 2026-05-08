from __future__ import annotations

from pathlib import Path

import click

from obify.core.assembler import assemble


@click.group()
@click.version_option()
def cli() -> None:
    """obify — compile multi-channel story videos via DaVinci Resolve."""


@cli.command()
@click.argument("video_path", type=click.Path(exists=True, file_okay=False, path_type=Path))
def validate(video_path: Path) -> None:
    """Validate a video's manifest and assets without rendering."""
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        click.secho(f"error: no manifest.yaml at {manifest}", fg="red")
        raise SystemExit(2)
    try:
        sl = assemble(manifest)
    except Exception as e:
        click.secho(f"validation error: {e}", fg="red")
        raise SystemExit(1)
    click.secho(f"OK: {sl.title} ({sl.slug}) — {len(sl.scenes)} scenes, "
                f"{sl.total_duration_sec:.2f}s total", fg="green")
