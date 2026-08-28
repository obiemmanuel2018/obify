"""Public CLI root for the V2-only Obify product."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import click

from obify.app.settings import Settings, SettingsError, load_settings


def _is_invalid_console_handle(exc: OSError) -> bool:
    """Return whether an OSError is the Windows console handle race."""
    # Colorama/Click can lose the console handle immediately after Rich closes its
    # progress display.  Windows reports this as ERROR_INVALID_HANDLE (6); keep
    # the errno/message checks for wrapped and test-created OSError instances.
    return (
        getattr(exc, "winerror", None) == 6
        or exc.errno == 6
        or "Windows error: 6" in str(exc)
    )


class _ResilientGroup(click.Group):
    """Prevent a completed command becoming a failure during final console output."""

    def invoke(self, ctx: click.Context):  # type: ignore[override]
        try:
            return super().invoke(ctx)
        except OSError as exc:
            if _is_invalid_console_handle(exc):
                return None
            raise


@click.group(cls=_ResilientGroup)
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
