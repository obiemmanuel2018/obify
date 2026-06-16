from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import click

from obify.cli.root import _resolve_video_path, cli
from obify.core.settings import Settings
from obify.templates import (
    AEConfigExportError,
    TemplateDiscoveryError,
    TemplateInspectionError,
    TemplateMappingError,
    TemplateMapProposalError,
    TemplateAdapterError,
    TemplateBatchError,
    TemplatePackage,
    TemplateReviewError,
    TemplateSmokeError,
    TemplateValidationError,
    analyze_template_compatibility,
    apply_template_mapping_proposal,
    build_template_direction,
    check_channel_template_compatibility,
    discover_template_packages,
    export_ae_config,
    inspect_template_package,
    list_template_adapters,
    load_template_package,
    merge_template_review_into_quality_report,
    resolve_template_adapter,
    resolve_template_package,
    review_after_effects_episode,
    assess_template_security,
    smoke_template_package,
    suggest_template_mapping,
    validate_adapter_against_template,
    validate_template_mapping,
    write_template_adapter,
    write_template_review_report,
)


@cli.group(name="ae")
def ae_cmd() -> None:
    """Manage Adobe After Effects support."""


@ae_cmd.group(name="template")
def ae_template_cmd() -> None:
    """Manage installed After Effects template packages."""


@ae_cmd.group(name="adapter")
def ae_adapter_cmd() -> None:
    """Manage known-good AE template adapters."""


@ae_cmd.command(name="doctor")
@click.option(
    "--template",
    "template_id",
    default=None,
    help="Optional template ID to include in the AE environment check.",
)
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Episode/project path used to resolve scoped templates.",
)
@click.pass_context
def ae_doctor_cmd(
    ctx: click.Context,
    template_id: str | None,
    project_path: Path | None,
) -> None:
    """Check After Effects automation readiness before inspection or rendering."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    failures: list[str] = []

    click.secho("After Effects doctor", fg="cyan")
    app_exe = settings.after_effects.app_exe
    if app_exe:
        app_path = Path(app_exe)
        if app_path.exists():
            click.secho(f"OK After Effects app: {app_path}", fg="green")
        else:
            failures.append(f"after_effects.app_exe does not exist: {app_path}")
    else:
        discovered = shutil.which("AfterFX") or shutil.which("AfterFX.exe")
        if discovered:
            click.secho(f"OK After Effects app on PATH: {discovered}", fg="green")
        else:
            failures.append(
                "After Effects app not found. Set after_effects.app_exe to AfterFX.exe in settings."
            )

    if importlib.util.find_spec("ae_automation") is None:
        failures.append("after-effects-automation is not installed; run `pip install -e .[after-effects]`.")
    else:
        click.secho("OK after-effects-automation package", fg="green")

    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        click.secho(f"OK ffprobe: {ffprobe}", fg="green")
    else:
        failures.append("ffprobe not found on PATH; smoke render verification will fail.")

    templates_dir = settings.after_effects.templates_dir
    if templates_dir.exists():
        click.secho(f"OK global templates dir: {templates_dir}", fg="green")
    else:
        click.secho(f"INFO global templates dir does not exist yet: {templates_dir}", fg="cyan")

    if template_id:
        try:
            package = resolve_template_package(template_id, settings=settings, project_dir=project_dir)
            click.secho(f"OK template resolved: {package.id}", fg="green")
            click.echo(f"template path: {package.root}")
            security = assess_template_security(package)
            if security.warnings:
                click.secho(
                    "WARN template security needs review: "
                    + ", ".join(issue.code for issue in security.warnings[:5]),
                    fg="yellow",
                )
            else:
                click.secho("OK template security metadata", fg="green")
            inspection = package.root / "cache" / "inspection.json"
            layer_index = package.root / "cache" / "layer-index.json"
            if inspection.exists() and layer_index.exists():
                click.secho("OK inspection cache exists", fg="green")
            else:
                click.secho(
                    "INFO inspection cache missing; run `obify ae template inspect <template>`.",
                    fg="cyan",
                )
        except (TemplateDiscoveryError, TemplateValidationError) as exc:
            failures.append(str(exc))

    if failures:
        for failure in failures:
            click.secho(f"FAIL {failure}", fg="red")
        raise SystemExit(1)


@ae_cmd.command(name="export")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--template", "template_id", required=True, help="Template package ID to export for.")
@click.option("--summary", is_flag=True, help="Print a human-readable config summary.")
@click.pass_context
def ae_export_cmd(
    ctx: click.Context,
    episode: Path,
    template_id: str,
    summary: bool,
) -> None:
    """Export cache/ae/render-config.json without rendering."""
    settings: Settings = ctx.obj["settings"]
    video_dir = _resolve_video_path(episode, settings)
    try:
        result = export_ae_config(video_dir, template_id=template_id, settings=settings)
    except (AEConfigExportError, TemplateDiscoveryError, TemplateMappingError) as exc:
        raise click.ClickException(str(exc)) from exc

    click.secho(f"AE config exported: {result.config_path}", fg="green")
    if summary:
        config = result.config
        click.echo(f"template: {config['template']['id']}")
        click.echo(f"render comp: {config['mapping'].get('render_comp') or config['mapping'].get('render_comp_pattern')}")
        click.echo(f"output: {config['output']['path']}")
        click.echo(f"duration: {config['output']['duration_sec']:.2f}s")
        click.echo(f"replacements: {len(config['replacements'])}")
        click.echo(f"scenes: {len(config['timeline']['scenes'])}")


@ae_cmd.command(name="direct")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--template", "template_id", required=True, help="Template package ID to direct for.")
@click.option(
    "--render-mode",
    type=click.Choice(["after_effects", "hybrid", "overlay"], case_sensitive=False),
    default=None,
    help="Override the template render mode for directing artifacts.",
)
@click.option("--summary", is_flag=True, help="Print a human-readable direction summary.")
@click.pass_context
def ae_direct_cmd(
    ctx: click.Context,
    episode: Path,
    template_id: str,
    render_mode: str | None,
    summary: bool,
) -> None:
    """Write template-aware story, visual, typography, and motion briefs."""
    settings: Settings = ctx.obj["settings"]
    video_dir = _resolve_video_path(episode, settings)
    try:
        result = build_template_direction(
            video_dir,
            template_id=template_id,
            settings=settings,
            render_mode=render_mode,
        )
    except (TemplateDiscoveryError, TemplateMappingError, TemplateValidationError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc

    click.secho(f"AE template direction exported: {result.artifact_dir}", fg="green")
    if summary:
        click.echo(f"template: {result.template_id}")
        click.echo(f"render mode: {result.render_mode}")
        for name, path in result.paths.items():
            click.echo(f"{name}: {path}")


@ae_cmd.command(name="review")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--output",
    "output_path",
    type=click.Path(exists=False, dir_okay=False, path_type=Path),
    default=None,
    help="Rendered video to inspect. Defaults to AE/render summary output.",
)
@click.option(
    "--no-frames",
    is_flag=True,
    help="Skip ffmpeg frame extraction and only run artifact checks.",
)
@click.pass_context
def ae_review_cmd(
    ctx: click.Context,
    episode: Path,
    output_path: Path | None,
    no_frames: bool,
) -> None:
    """Review AE typography, safe areas, and template adaptation artifacts."""
    settings: Settings = ctx.obj["settings"]
    video_dir = _resolve_video_path(episode, settings)
    try:
        report = review_after_effects_episode(
            video_dir,
            settings=settings,
            output_path=output_path,
            extract_frames=not no_frames,
        )
        report_path = write_template_review_report(report)
        qa_path = merge_template_review_into_quality_report(report)
    except TemplateReviewError as exc:
        raise click.ClickException(str(exc)) from exc

    fg = "green" if report.ok else "red"
    click.secho(f"AE template review: {report.summary()}", fg=fg)
    click.echo(f"report: {report_path}")
    click.echo(f"frames: {report.frame_dir}")
    if qa_path:
        click.echo(f"qa report updated: {qa_path}")
    for issue in report.issues:
        issue_fg = "red" if issue.level == "error" else ("yellow" if issue.level == "warning" else "cyan")
        label = issue.level.upper()
        scope = f" {issue.scene_id or issue.slot_id}:" if issue.scene_id or issue.slot_id else ""
        click.secho(f"- {label}{scope} {issue.code}: {issue.message}", fg=issue_fg)
    if not report.ok:
        raise SystemExit(1)


@ae_cmd.command(name="batch-check")
@click.argument("channel", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def ae_batch_check_cmd(ctx: click.Context, channel: Path) -> None:
    """Check AE template compatibility for every episode in a channel."""
    from obify.cli.root import _resolve_channel_path

    settings: Settings = ctx.obj["settings"]
    channel_dir = _resolve_channel_path(channel, settings)
    try:
        report = check_channel_template_compatibility(channel_dir, settings=settings)
    except TemplateBatchError as exc:
        raise click.ClickException(str(exc)) from exc

    fg = "green" if report.ok else "red"
    click.secho(
        f"AE batch compatibility: {'OK' if report.ok else 'needs attention'}: {channel_dir.name}",
        fg=fg,
    )
    click.echo(f"report: {report.report_path}")
    click.echo(f"templates in smoke cache: {len(report.smoke_cache)}")
    if not report.items:
        click.echo("No videos found.")
        return
    for item in report.items:
        item_fg = "green" if item.ok else "red"
        click.secho(
            f"- {'ok' if item.ok else 'failed':<7} {item.video_dir.name}: "
            f"template={item.template_id or '-'} mode={item.render_mode or '-'}",
            fg=item_fg,
        )
        for issue in item.issues[:3]:
            issue_fg = "red" if issue.get("level") == "error" else "yellow"
            click.secho(f"  - {issue.get('level', 'info').upper()} {issue.get('code')}: {issue.get('message')}", fg=issue_fg)
    if not report.ok:
        raise SystemExit(1)


@ae_adapter_cmd.command(name="list")
def adapter_list_cmd() -> None:
    """List built-in AE template adapters."""
    adapters = list_template_adapters()
    click.secho("AE template adapters:", fg="cyan")
    for adapter in adapters:
        click.echo(
            f"- {adapter.adapter_id:<24} {adapter.adapter_version:<8} "
            f"{adapter.recommended_render_mode:<15} {adapter.label}"
        )


@ae_adapter_cmd.command(name="show")
@click.argument("adapter_id")
def adapter_show_cmd(adapter_id: str) -> None:
    """Show a known-good adapter profile."""
    try:
        adapter = resolve_template_adapter(adapter_id)
    except TemplateAdapterError as exc:
        raise click.ClickException(str(exc)) from exc
    _print_adapter(adapter)


@ae_adapter_cmd.command(name="export")
@click.argument("adapter_id")
@click.argument("destination", type=click.Path(exists=False, file_okay=False, path_type=Path))
def adapter_export_cmd(adapter_id: str, destination: Path) -> None:
    """Export adapter metadata without copying template assets."""
    try:
        adapter = resolve_template_adapter(adapter_id)
        adapter_path, snapshot_path = write_template_adapter(adapter, destination)
    except TemplateAdapterError as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"AE adapter exported: {adapter.adapter_id}", fg="green")
    click.echo(f"adapter: {adapter_path}")
    click.echo(f"snapshot: {snapshot_path}")
    click.secho("No After Effects template assets were copied.", fg="yellow")


@ae_adapter_cmd.command(name="check")
@click.argument("adapter_id")
@click.argument("template", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Resolve TEMPLATE as an installed template ID within this project scope.",
)
@click.pass_context
def adapter_check_cmd(
    ctx: click.Context,
    adapter_id: str,
    template: Path,
    project_path: Path | None,
) -> None:
    """Check whether a template package matches a known-good adapter."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        adapter = resolve_template_adapter(adapter_id)
        package = (
            load_template_package(template)
            if template.exists()
            else resolve_template_package(str(template), settings=settings, project_dir=project_dir)
        )
        report = validate_adapter_against_template(adapter, package)
    except (TemplateAdapterError, TemplateDiscoveryError, TemplateValidationError) as exc:
        raise click.ClickException(str(exc)) from exc

    fg = "green" if report.ok else "red"
    click.secho(
        f"AE adapter check: {'OK' if report.ok else 'needs attention'}: "
        f"{adapter.adapter_id} -> {package.id}",
        fg=fg,
    )
    click.echo(f"recommended render mode: {adapter.recommended_render_mode}")
    for issue in report.issues:
        issue_fg = "red" if issue.level == "error" else "yellow"
        click.secho(f"- {issue.level.upper()} {issue.code}: {issue.message}", fg=issue_fg)
    if not report.ok:
        raise SystemExit(1)


@ae_template_cmd.command(name="list")
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Episode/project path used to include local template scopes.",
)
@click.pass_context
def template_list_cmd(ctx: click.Context, project_path: Path | None) -> None:
    """List discoverable AE template packages."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        packages = discover_template_packages(settings=settings, project_dir=project_dir)
    except TemplateDiscoveryError as exc:
        raise click.ClickException(str(exc)) from exc

    if not packages:
        click.secho("No AE template packages found.", fg="yellow")
        click.echo(f"global templates: {settings.after_effects.templates_dir}")
        return

    click.secho("AE templates:", fg="cyan")
    for package in packages:
        click.echo(
            f"- {package.id:<24} {package.manifest.render_mode:<13} "
            f"slots={len(package.manifest.slots):<2} {package.root}"
        )


@ae_template_cmd.command(name="show")
@click.argument("template_id")
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Episode/project path used to include local template scopes.",
)
@click.pass_context
def template_show_cmd(ctx: click.Context, template_id: str, project_path: Path | None) -> None:
    """Show a template package summary."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        package = resolve_template_package(template_id, settings=settings, project_dir=project_dir)
    except TemplateDiscoveryError as exc:
        raise click.ClickException(str(exc)) from exc
    _print_template_package(package)


@ae_template_cmd.command(name="validate")
@click.argument("template", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Resolve TEMPLATE as an installed template ID within this project scope.",
)
@click.pass_context
def template_validate_cmd(
    ctx: click.Context,
    template: Path,
    project_path: Path | None,
) -> None:
    """Validate an installed template ID or package path."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        package = (
            load_template_package(template)
            if template.exists()
            else resolve_template_package(str(template), settings=settings, project_dir=project_dir)
        )
    except (TemplateDiscoveryError, TemplateValidationError) as exc:
        raise click.ClickException(str(exc)) from exc

    click.secho(f"OK: template package is valid: {package.id}", fg="green")
    _print_template_package(package)


@ae_template_cmd.command(name="security")
@click.argument("template", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Resolve TEMPLATE as an installed template ID within this project scope.",
)
@click.option("--strict", is_flag=True, help="Exit non-zero when security warnings are found.")
@click.pass_context
def template_security_cmd(
    ctx: click.Context,
    template: Path,
    project_path: Path | None,
    strict: bool,
) -> None:
    """Audit trust, licensing, scripts, and expression warnings for a template."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        package = (
            load_template_package(template)
            if template.exists()
            else resolve_template_package(str(template), settings=settings, project_dir=project_dir)
        )
        report = assess_template_security(package)
    except (TemplateDiscoveryError, TemplateValidationError) as exc:
        raise click.ClickException(str(exc)) from exc

    fg = "green" if report.ok else "yellow"
    click.secho(f"AE template security: {'OK' if report.ok else 'needs review'}: {package.id}", fg=fg)
    click.echo(f"report: {report.report_path}")
    click.echo(f"trust reviewed: {report.trust.get('reviewed')}")
    click.echo(f"license confirmed: {report.trust.get('license_confirmed')}")
    click.echo(f"source: {report.trust.get('source') or '-'}")
    for issue in report.issues:
        issue_fg = "yellow" if issue.level == "warning" else "cyan"
        path = f" [{issue.path}]" if issue.path else ""
        click.secho(f"- {issue.level.upper()} {issue.code}{path}: {issue.message}", fg=issue_fg)
    if strict and not report.ok:
        raise SystemExit(1)


@ae_template_cmd.command(name="inspect")
@click.argument("template", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Resolve TEMPLATE as an installed template ID within this project scope.",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Validate the package and write package-derived inspection files without opening AE.",
)
@click.option("--force", is_flag=True, help="Refresh cached inspection files.")
@click.pass_context
def template_inspect_cmd(
    ctx: click.Context,
    template: Path,
    project_path: Path | None,
    dry_run: bool,
    force: bool,
) -> None:
    """Inspect an AE template project and cache layer metadata."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        package = (
            load_template_package(template)
            if template.exists()
            else resolve_template_package(str(template), settings=settings, project_dir=project_dir)
        )
        result = inspect_template_package(
            package,
            settings=settings,
            dry_run=dry_run,
            force=force,
        )
    except (TemplateDiscoveryError, TemplateInspectionError, TemplateValidationError) as exc:
        raise click.ClickException(str(exc)) from exc

    mode = "dry inspection" if result.dry_run else "inspection"
    click.secho(f"AE template {mode}: {package.id}", fg="green")
    click.echo(f"inspection: {result.inspection_path}")
    click.echo(f"layer index: {result.layer_index_path}")


@ae_template_cmd.command(name="install")
@click.argument("source", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option(
    "--name",
    "install_name",
    required=True,
    help="Folder name under after_effects.templates_dir.",
)
@click.option("--force", is_flag=True, help="Replace an existing installed package.")
@click.pass_context
def template_install_cmd(
    ctx: click.Context,
    source: Path,
    install_name: str,
    force: bool,
) -> None:
    """Copy a local AE template package into Obify's global template directory."""
    settings: Settings = ctx.obj["settings"]
    install_name = _template_install_name(install_name)
    try:
        source_package = load_template_package(source)
    except TemplateValidationError as exc:
        raise click.ClickException(str(exc)) from exc

    destination = settings.after_effects.templates_dir / install_name
    if destination.exists():
        if not force:
            raise click.ClickException(f"template already installed: {destination}")
        shutil.rmtree(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source_package.root, destination)

    try:
        installed = load_template_package(destination)
    except TemplateValidationError as exc:
        raise click.ClickException(f"installed package failed validation: {exc}") from exc

    click.secho(f"installed template: {installed.id}", fg="green")
    click.echo(f"path: {installed.root}")
    if installed.root.name != installed.id:
        click.secho(
            f"note: install folder is {installed.root.name!r}; manifest id is {installed.id!r}",
            fg="yellow",
        )


@ae_template_cmd.group(name="map")
def ae_template_map_cmd() -> None:
    """Validate manual AE template slot mappings."""


@ae_template_map_cmd.command(name="validate")
@click.argument("template", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Resolve TEMPLATE as an installed template ID within this project scope.",
)
@click.pass_context
def template_map_validate_cmd(
    ctx: click.Context,
    template: Path,
    project_path: Path | None,
) -> None:
    """Validate template.mapping.yaml against inspection.json."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        package = (
            load_template_package(template)
            if template.exists()
            else resolve_template_package(str(template), settings=settings, project_dir=project_dir)
        )
        report = validate_template_mapping(package)
    except (TemplateDiscoveryError, TemplateMappingError, TemplateValidationError) as exc:
        raise click.ClickException(str(exc)) from exc

    fg = "green" if report.ok else "red"
    click.secho(
        f"Template mapping: {'OK' if report.ok else 'needs attention'}: {package.id}",
        fg=fg,
    )
    click.echo(f"mapping: {report.mapping_path}")
    for issue in report.issues:
        label = issue.level.upper()
        scope = f" {issue.slot_id}:" if issue.slot_id else ""
        issue_fg = "red" if issue.level == "error" else "yellow"
        click.secho(f"- {label}{scope} {issue.message}", fg=issue_fg)
    if not report.ok:
        raise SystemExit(1)


@ae_template_map_cmd.command(name="suggest")
@click.argument("template", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Resolve TEMPLATE as an installed template ID within this project scope.",
)
@click.option("--purpose", default=None, help="Optional user-provided template purpose.")
@click.option("--force", is_flag=True, help="Regenerate an existing map proposal.")
@click.pass_context
def template_map_suggest_cmd(
    ctx: click.Context,
    template: Path,
    project_path: Path | None,
    purpose: str | None,
    force: bool,
) -> None:
    """Suggest template.mapping.yaml from inspection and layer-index caches."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        package = (
            load_template_package(template)
            if template.exists()
            else resolve_template_package(str(template), settings=settings, project_dir=project_dir)
        )
        result = suggest_template_mapping(package, purpose=purpose, force=force)
    except (TemplateDiscoveryError, TemplateMapProposalError, TemplateValidationError) as exc:
        raise click.ClickException(str(exc)) from exc

    proposal = result.proposal
    click.secho(f"Template map proposal: {package.id}", fg="green")
    click.echo(f"proposal: {result.proposal_path}")
    click.echo(f"overall confidence: {proposal.get('overall_confidence')}")
    compatibility = proposal.get("compatibility") or {}
    click.echo(f"compatibility: {compatibility.get('class_id')} - {compatibility.get('recommended_render_mode')}")
    for slot in proposal.get("slot_confidence") or []:
        click.echo(
            f"- {slot.get('slot_id')}: {slot.get('confidence')} -> {slot.get('layer_path') or 'unmapped'}"
        )
    unresolved = proposal.get("unresolved_questions") or []
    if unresolved:
        click.secho("unresolved questions:", fg="yellow")
        for question in unresolved:
            click.echo(f"- {question}")


@ae_template_map_cmd.command(name="apply")
@click.argument("template", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Resolve TEMPLATE as an installed template ID within this project scope.",
)
@click.option(
    "--proposal",
    "proposal_path",
    type=click.Path(exists=False, dir_okay=False, path_type=Path),
    default=None,
    help="Proposal JSON path. Defaults to cache/template/map-proposal.json.",
)
@click.option("--approve-low-confidence", is_flag=True, help="Apply reviewed low-confidence mappings.")
@click.option("--force", is_flag=True, help="Replace an existing template.mapping.yaml.")
@click.pass_context
def template_map_apply_cmd(
    ctx: click.Context,
    template: Path,
    project_path: Path | None,
    proposal_path: Path | None,
    approve_low_confidence: bool,
    force: bool,
) -> None:
    """Apply a reviewed map proposal after deterministic validation."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        package = (
            load_template_package(template)
            if template.exists()
            else resolve_template_package(str(template), settings=settings, project_dir=project_dir)
        )
        result = apply_template_mapping_proposal(
            package,
            proposal_path=proposal_path,
            approve_low_confidence=approve_low_confidence,
            force=force,
        )
    except (TemplateDiscoveryError, TemplateMapProposalError, TemplateValidationError) as exc:
        raise click.ClickException(str(exc)) from exc

    click.secho(f"applied template mapping: {package.root / 'template.mapping.yaml'}", fg="green")
    click.echo(f"proposal: {result.proposal_path}")


@ae_template_cmd.command(name="compatibility")
@click.argument("template", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Resolve TEMPLATE as an installed template ID within this project scope.",
)
@click.pass_context
def template_compatibility_cmd(
    ctx: click.Context,
    template: Path,
    project_path: Path | None,
) -> None:
    """Classify a template and recommend how Obify should use it."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        package = (
            load_template_package(template)
            if template.exists()
            else resolve_template_package(str(template), settings=settings, project_dir=project_dir)
        )
        report = analyze_template_compatibility(package)
    except (TemplateDiscoveryError, TemplateMappingError, TemplateValidationError) as exc:
        raise click.ClickException(str(exc)) from exc

    fg = "red" if report.recommended_render_mode == "unsupported" else "green"
    click.secho(f"Template compatibility: {package.id}", fg=fg)
    click.echo(f"class: {report.class_id} - {report.class_label}")
    click.echo(f"recommended render mode: {report.recommended_render_mode}")
    click.echo(f"confidence: {report.confidence:.2f}")
    click.echo(f"report: {report.report_path}")
    for issue in report.issues:
        issue_fg = "red" if issue.level == "blocking" else "yellow"
        click.secho(f"- {issue.level.upper()} {issue.code}: {issue.message}", fg=issue_fg)
    if report.blocking_issues:
        raise SystemExit(1)


@ae_template_cmd.command(name="smoke")
@click.argument("template", type=click.Path(exists=False, path_type=Path))
@click.option(
    "--project",
    "project_path",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
    default=None,
    help="Resolve TEMPLATE as an installed template ID within this project scope.",
)
@click.option(
    "--execute",
    is_flag=True,
    help="Run the smoke config through after-effects-automation.",
)
@click.option("--force", is_flag=True, help="Refresh smoke config and report files.")
@click.pass_context
def template_smoke_cmd(
    ctx: click.Context,
    template: Path,
    project_path: Path | None,
    execute: bool,
    force: bool,
) -> None:
    """Generate or execute a smoke render config for a template."""
    settings: Settings = ctx.obj["settings"]
    project_dir = _resolve_video_path(project_path, settings) if project_path else None
    try:
        package = (
            load_template_package(template)
            if template.exists()
            else resolve_template_package(str(template), settings=settings, project_dir=project_dir)
        )
        result = smoke_template_package(
            package,
            settings=settings,
            execute=execute,
            force=force,
        )
    except (TemplateDiscoveryError, TemplateMappingError, TemplateSmokeError, TemplateValidationError) as exc:
        raise click.ClickException(str(exc)) from exc

    fg = "green" if result.passed else ("yellow" if not result.executed else "red")
    click.secho(f"AE template smoke: {package.id} ({result.status})", fg=fg)
    click.echo(f"config: {result.config_path}")
    click.echo(f"output: {result.output_path}")
    click.echo(f"report: {result.report_path}")
    if result.executed and not result.passed:
        raise SystemExit(1)


def _print_template_package(package: TemplatePackage) -> None:
    manifest = package.manifest
    click.secho(f"Template: {manifest.name} ({manifest.id})", fg="cyan")
    click.echo(f"path: {package.root}")
    click.echo(f"project: {manifest.ae_project}")
    click.echo(f"entry comp: {manifest.entry_comp}")
    click.echo(f"render mode: {manifest.render_mode}")
    if manifest.preview:
        click.echo(f"preview: {manifest.preview}")
    if manifest.docs:
        click.echo("docs: " + ", ".join(manifest.docs))
    if manifest.style_profile.visual_style:
        click.echo(f"visual style: {manifest.style_profile.visual_style}")
    if manifest.style_profile.typography:
        click.echo(f"typography: {manifest.style_profile.typography}")
    if manifest.style_profile.palette:
        click.echo("palette: " + ", ".join(manifest.style_profile.palette))
    if manifest.style_profile.motion_pace:
        click.echo(f"motion pace: {manifest.style_profile.motion_pace}")
    trust = manifest.trust
    click.echo(f"trust reviewed: {trust.reviewed}")
    click.echo(f"license confirmed: {trust.license_confirmed}")
    if trust.source:
        click.echo(f"source: {trust.source}")
    if trust.notes:
        click.echo(f"trust notes: {trust.notes}")
    click.echo("slots:")
    for slot in manifest.slots:
        target = slot.layer or slot.comp or "-"
        req = "required" if slot.required else "optional"
        detail = f"{slot.kind} -> {target} ({req})"
        if slot.max_chars:
            detail += f", max_chars={slot.max_chars}"
        if slot.width and slot.height:
            detail += f", {slot.width}x{slot.height}"
        click.echo(f"- {slot.id}: {detail}")


def _print_adapter(adapter) -> None:
    click.secho(f"Adapter: {adapter.label} ({adapter.adapter_id})", fg="cyan")
    click.echo(f"version: {adapter.adapter_version}")
    click.echo(f"family: {adapter.family}")
    click.echo(f"recommended render mode: {adapter.recommended_render_mode}")
    click.echo("allowed render modes: " + ", ".join(adapter.allowed_render_modes))
    click.echo(f"description: {adapter.description}")
    click.echo("required slots:")
    for requirement in adapter.required_slots:
        ids = ", ".join(requirement.recommended_ids) if requirement.recommended_ids else "-"
        click.echo(f"- {requirement.kind}: min={requirement.min_count}, recommended={ids}")
    snapshot = adapter.compatibility_snapshot
    if snapshot:
        click.echo(
            "compatibility snapshot: "
            f"{snapshot.get('class_id')} - {snapshot.get('class_label')} "
            f"({snapshot.get('confidence')})"
        )
    licensing = adapter.licensing
    if licensing:
        copied = licensing.get("redistributes_template_assets")
        supplied = licensing.get("user_must_supply_licensed_template")
        click.echo(f"redistributes template assets: {copied}")
        click.echo(f"user supplies licensed template: {supplied}")


def _template_install_name(value: str) -> str:
    import re

    value = value.strip()
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", value):
        raise click.UsageError("--name must be lowercase-kebab-case")
    return value
    apply_template_mapping_proposal,
