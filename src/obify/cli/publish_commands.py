from __future__ import annotations

from pathlib import Path

import click

from obify.cli.root import _resolve_video_path, cli
from obify.cli.script_commands import _GenerationLoader
from obify.core.settings import Settings
from obify.generation.runner import RetryPolicy
from obify.publishing import (
    generate_publish_thumbnails,
    package_publish_assets,
    plan_publish_package,
    review_publish_package,
)


@cli.group(name="publish")
def publish_cmd() -> None:
    """Prepare YouTube upload titles, descriptions, thumbnails, and package files."""


@publish_cmd.command(name="plan")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--brief", default=None, help="Extra packaging or thumbnail direction.")
@click.option("--force", is_flag=True, help="Overwrite an existing publish plan.")
@click.pass_context
def publish_plan_cmd(
    ctx: click.Context,
    video_path: Path,
    brief: str | None,
    force: bool,
) -> None:
    """Create the YouTube title, description, thumbnail prompt, and SEO package."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        from obify.planning.development.providers.factory import build_story_development_provider

        with _GenerationLoader("planning publish package") as loader:
            result = plan_publish_package(
                video_path,
                settings=settings,
                provider=build_story_development_provider(settings.planning),
                brief=brief,
                force=force,
                stream_callback=loader.update,
            )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho("Publish plan ready", fg="green")
    click.echo(f"package: {result.package_json_path}")
    click.echo(f"markdown: {result.package_markdown_path}")
    click.echo(f"thumbnail prompt: {result.thumbnail_prompt_path}")


@publish_cmd.command(name="thumbnail")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--count",
    type=int,
    default=None,
    help="Number of thumbnail images to generate. Defaults to publishing.youtube.thumbnail.default_count or 1.",
)
@click.option(
    "--provider",
    type=click.Choice(["fal", "fake"], case_sensitive=False),
    default="fal",
    show_default=True,
    help="Image provider to use.",
)
@click.option("--force", is_flag=True, help="Overwrite existing thumbnail outputs.")
@click.option("--dry-run", is_flag=True, help="Plan thumbnail jobs without creating images.")
@click.option("--retry-attempts", type=int, default=None, help="Override generation retry attempts.")
@click.pass_context
def publish_thumbnail_cmd(
    ctx: click.Context,
    video_path: Path,
    count: int | None,
    provider: str,
    force: bool,
    dry_run: bool,
    retry_attempts: int | None,
) -> None:
    """Generate YouTube thumbnail image options. Default is one image."""
    if count is not None and count < 1:
        raise click.UsageError("--count must be at least 1")
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    retry_policy = RetryPolicy(max_attempts=retry_attempts) if retry_attempts is not None else None
    try:
        label = "planning publish thumbnails" if dry_run else "generating publish thumbnails"
        with _GenerationLoader(label) as loader:
            result = generate_publish_thumbnails(
                video_path,
                settings=settings,
                count=count,
                provider=provider.lower(),
                force=force,
                dry_run=dry_run,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(
        f"Thumbnail jobs {'planned' if dry_run else 'complete'}: {len(result.output_paths)}",
        fg="green",
    )
    for path in result.output_paths:
        click.echo(f"- {path}")
    click.echo(f"package: {result.package_json_path}")


@publish_cmd.command(name="review")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True, help="Overwrite an existing publish review.")
@click.pass_context
def publish_review_cmd(ctx: click.Context, video_path: Path, force: bool) -> None:
    """Review the YouTube package for common upload issues."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = review_publish_package(video_path, force=force)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    color = "yellow" if result.issues else "green"
    click.secho(f"Publish review: {len(result.issues)} issue(s)", fg=color)
    click.echo(f"review: {result.review_path}")
    for issue in result.issues:
        click.echo(f"- {issue}")


@publish_cmd.command(name="package")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True, help="Overwrite final package files.")
@click.pass_context
def publish_package_cmd(ctx: click.Context, video_path: Path, force: bool) -> None:
    """Write final upload-ready YouTube package files."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = package_publish_assets(video_path, force=force)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho("Final publish package ready", fg="green")
    click.echo(f"json: {result.final_json_path}")
    click.echo(f"markdown: {result.final_markdown_path}")


@publish_cmd.command(name="all")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--brief", default=None, help="Extra packaging or thumbnail direction.")
@click.option(
    "--count",
    type=int,
    default=None,
    help="Number of thumbnail images to generate. Defaults to publishing.youtube.thumbnail.default_count or 1.",
)
@click.option(
    "--provider",
    type=click.Choice(["fal", "fake"], case_sensitive=False),
    default="fal",
    show_default=True,
    help="Image provider to use.",
)
@click.option("--force", is_flag=True, help="Overwrite publish outputs.")
@click.option("--dry-run", is_flag=True, help="Plan thumbnail jobs without creating images.")
@click.pass_context
def publish_all_cmd(
    ctx: click.Context,
    video_path: Path,
    brief: str | None,
    count: int | None,
    provider: str,
    force: bool,
    dry_run: bool,
) -> None:
    """Run publish plan, thumbnail generation, review, and final package."""
    if count is not None and count < 1:
        raise click.UsageError("--count must be at least 1")
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        from obify.planning.development.providers.factory import build_story_development_provider

        with _GenerationLoader("planning publish package") as loader:
            plan_result = plan_publish_package(
                video_path,
                settings=settings,
                provider=build_story_development_provider(settings.planning),
                brief=brief,
                force=force,
                stream_callback=loader.update,
            )
        label = "planning publish thumbnails" if dry_run else "generating publish thumbnails"
        with _GenerationLoader(label) as loader:
            thumbnail_result = generate_publish_thumbnails(
                video_path,
                settings=settings,
                count=count,
                provider=provider.lower(),
                force=force,
                dry_run=dry_run,
                progress_callback=loader.update,
            )
        review_result = review_publish_package(video_path, force=force)
        package_result = package_publish_assets(video_path, force=True if force else False)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho("Publish workflow complete", fg="green")
    click.echo(f"package: {plan_result.package_json_path}")
    click.echo(f"thumbnails: {len(thumbnail_result.output_paths)}")
    click.echo(f"review: {review_result.review_path}")
    click.echo(f"final: {package_result.final_markdown_path}")
