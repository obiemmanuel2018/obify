from __future__ import annotations

from pathlib import Path

import click

from obify.cli.generation_commands import _GEN_PROVIDER_CHOICE, _RENDERER_CHOICE
from obify.cli.root import _resolve_video_path, cli
from obify.core.settings import Settings
from obify.produce import ProduceError, ProduceOptions, produce_video


@cli.command(name="produce")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--template", "template_id", default=None, help="AE template package ID to use.")
@click.option("--renderer", type=_RENDERER_CHOICE, default="after_effects", show_default=True)
@click.option(
    "--render-mode",
    type=click.Choice(["after_effects", "hybrid", "overlay"], case_sensitive=False),
    default=None,
    help="Override AE render mode for template direction.",
)
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute generation with a provider override.",
)
@click.option("--max-cost", "max_cost_usd", type=float, default=None)
@click.option("--force", is_flag=True, help="Refresh plan, manifest, generation, and render artifacts.")
@click.option("--skip-plan", is_flag=True, help="Do not create or refresh cache/planning/plan.json.")
@click.option("--skip-manifest", is_flag=True, help="Do not compile manifest.yaml from the plan.")
@click.option("--skip-generation", is_flag=True, help="Do not run generated asset providers.")
@click.option("--skip-render", is_flag=True, help="Stop after AE config export.")
@click.option("--skip-qa", is_flag=True, help="Do not run output QA.")
@click.option("--skip-review", is_flag=True, help="Do not run AE template review.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Allow generation/rendering when manifest provenance has not been approved.",
)
@click.option(
    "--approve-template-risk",
    is_flag=True,
    help="Continue after reviewing template security/licensing warnings.",
)
@click.pass_context
def produce_cmd(
    ctx: click.Context,
    episode: Path,
    template_id: str | None,
    renderer: str,
    render_mode: str | None,
    provider_override: str | None,
    max_cost_usd: float | None,
    force: bool,
    skip_plan: bool,
    skip_manifest: bool,
    skip_generation: bool,
    skip_render: bool,
    skip_qa: bool,
    skip_review: bool,
    allow_unapproved_plan: bool,
    approve_template_risk: bool,
) -> None:
    """Run the staged Obify production pipeline for one episode."""
    settings: Settings = ctx.obj["settings"]
    video_dir = _resolve_video_path(episode, settings)
    options = ProduceOptions(
        template_id=template_id,
        renderer=renderer,  # type: ignore[arg-type]
        render_mode=render_mode,  # type: ignore[arg-type]
        provider_override=provider_override,
        max_cost_usd=max_cost_usd,
        force=force,
        skip_plan=skip_plan,
        skip_manifest=skip_manifest,
        skip_generation=skip_generation,
        skip_render=skip_render,
        skip_qa=skip_qa,
        skip_review=skip_review,
        allow_unapproved_plan=allow_unapproved_plan,
        approve_template_risk=approve_template_risk,
    )
    try:
        result = produce_video(video_dir, settings=settings, options=options)
    except ProduceError as exc:
        click.secho(f"produce failed: {exc}", fg="red")
        raise SystemExit(1) from exc

    click.secho(f"Produce complete: {video_dir.name}", fg="green")
    click.echo(f"report: {result.report_path}")
    if result.output_path:
        click.echo(f"output: {result.output_path}")
    if result.production_report_path:
        click.echo(f"production report: {result.production_report_path}")
    for stage in result.stages:
        fg = "green" if stage.status == "completed" else ("yellow" if stage.status == "skipped" else "red")
        click.secho(f"- {stage.status:<9} {stage.name}: {stage.detail}", fg=fg)
