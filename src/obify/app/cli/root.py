"""Public CLI root for the V2-only Obify product."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import click

from obify.app.settings import Settings, SettingsError, load_settings


@click.group()
@click.version_option()
@click.option(
    "--settings",
    "settings_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Path to settings.yaml.",
)
@click.option(
    "--content-root",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    default=None,
    help="Override the configured content root.",
)
@click.pass_context
def cli(ctx: click.Context, settings_path: Path | None, content_root: Path | None) -> None:
    """Plan, render, review, and approve professional video episodes."""
    ctx.ensure_object(dict)
    try:
        settings = load_settings(settings_path)
    except SettingsError as exc:
        raise click.UsageError(str(exc)) from exc
    if content_root is not None:
        settings = replace(settings, content_root=content_root)
    ctx.obj["settings"] = settings


def project_settings(ctx: click.Context) -> Settings:
    """Return the resolved application settings for a CLI command."""
    return ctx.obj["settings"]
