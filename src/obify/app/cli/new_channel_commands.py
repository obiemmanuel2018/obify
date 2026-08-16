"""Creator-facing guided niche discovery and channel creation."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict

import click
from rich.console import Console, Group
from rich.panel import Panel
from rich.text import Text

from obify.app.cli.creator_progress import CreatorProgress
from obify.app.cli.niche_commands import _configured_niche_strategist
from obify.app.cli.root import cli, project_settings
from obify.app.niche_channel import (
    NicheChannelError,
    NicheDiscoveryOrchestrator,
    NicheRunOptions,
    create_channel_from_niche,
)
from obify.app.visual_presets import (
    DEFAULT_VISUAL_PRESET,
    DEFAULT_VISUAL_STRENGTH,
    VISUAL_PRESET_IDS,
    VISUAL_STRENGTHS,
    visual_preset_choices,
    visual_preset_label,
)
from obify.domain.niche_discovery import NicheAngle, NicheDiscoveryBrief, NicheDiscoveryReport
from obify.intelligence.market.collection.scan import MarketScanError, MarketScanQuotaExceeded
from obify.intelligence.market.collection.store import MarketStoreError
from obify.intelligence.market.operations.service import MarketOperationsError
from obify.intelligence.niche import NicheDiscoveryError, NicheDiscoveryStoreError
from obify.intelligence.youtube import PublicYouTubeApiError


@cli.command(name="new-channel")
@click.argument("interest", required=False)
@click.option("--audience", default=None, help="The people this channel should serve.")
@click.option("--region", "regions", multiple=True, help="ISO country code; repeat as needed.")
@click.option(
    "--format",
    "content_format",
    type=click.Choice(("long_form", "shorts", "live")),
    default="long_form",
    show_default=True,
)
@click.option("--language", default="en", show_default=True)
@click.option("--constraint", "constraints", multiple=True)
@click.option("--refresh", is_flag=True, help="Ignore a matching saved discovery report.")
@click.option("--limit", type=click.IntRange(3, 8), default=3, show_default=True)
@click.option(
    "--model",
    default="openai:gpt-4.1-mini",
    show_default=True,
    help="Niche strategy model; provider:model overrides the default provider.",
)
@click.option("--choose", default=None, help="Choose numbers or angle IDs, separated by commas.")
@click.option("--channel-id", default=None, help="Create the selected channel in this folder.")
@click.option("--name", "channel_name", default=None, help="Name for the selected channel.")
@click.option(
    "--visual-preset",
    type=click.Choice(VISUAL_PRESET_IDS),
    default=None,
    help="Starting faceless YouTube visual format for created channels.",
)
@click.option(
    "--visual-strength",
    type=click.Choice(VISUAL_STRENGTHS),
    default=DEFAULT_VISUAL_STRENGTH,
    show_default=True,
    help="How strongly Obify should lock the channel visual style.",
)
@click.option("--json", "as_json", is_flag=True, help="Return structured output without prompts.")
@click.pass_context
def new_channel_cmd(
    ctx: click.Context,
    interest: str | None,
    audience: str | None,
    regions: tuple[str, ...],
    content_format: str,
    language: str,
    constraints: tuple[str, ...],
    model: str,
    choose: str | None,
    channel_id: str | None,
    channel_name: str | None,
    visual_preset: str | None,
    visual_strength: str,
    as_json: bool,
    refresh: bool,
    limit: int,
) -> None:
    """Discover, choose, and create a source-informed YouTube channel."""

    choice_tokens = _choice_tokens(choose)
    if channel_id and not choose:
        raise click.UsageError("--channel-id requires --choose")
    if channel_name and not choose:
        raise click.UsageError("--name requires --choose")
    if as_json and (not interest or not audience):
        raise click.UsageError("--json requires INTEREST and --audience")
    if (channel_id or channel_name) and len(choice_tokens) != 1:
        raise click.UsageError("--channel-id and --name support exactly one --choose value")

    if not interest:
        interest = click.prompt("What subjects are you interested in creating videos about?")
    if not audience:
        audience = click.prompt("Who would you most like this channel to help or entertain?")

    settings = project_settings(ctx)
    loader: CreatorProgress | None = None
    try:
        agent = _configured_niche_strategist(ctx, model=model)
        loader = CreatorProgress(enabled=not as_json)
        loader.start()
        run = NicheDiscoveryOrchestrator(
            settings,
            agent=agent,
            progress=loader.advance if not as_json else None,
        ).run(
            NicheDiscoveryBrief(
                interest=interest.strip(),
                audience=audience.strip(),
                language=language.strip(),
                regions=tuple(dict.fromkeys(region.strip().upper() for region in regions)),
                formats=(content_format,),
                constraints=tuple(value.strip() for value in constraints if value.strip()),
            ),
            NicheRunOptions(
                candidate_count=8,
                queries_per_angle=2,
                max_results=10,
                refresh=refresh,
            ),
        )
        details = (
            (
                "Reused a matching saved channel discovery"
                if run.report_reused
                else "Compared qualitative public YouTube evidence"
            ),
            (
                "A recommended direction is ready for your decision"
                if run.report.recommended_angle_id
                else "No automatic winner; review the directions carefully"
            ),
        )
        loader.complete(
            (
                "Three channel directions prepared"
                if len(run.report.angles) == 3
                else f"{len(run.report.angles)} channel directions prepared"
            ),
            details=details,
        )
    except (
        NicheChannelError,
        NicheDiscoveryError,
        NicheDiscoveryStoreError,
        MarketScanError,
        MarketScanQuotaExceeded,
        MarketStoreError,
        MarketOperationsError,
        PublicYouTubeApiError,
        OSError,
        UnicodeError,
        RuntimeError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        if loader is not None:
            loader.stop()

    choices = _creator_choices(run.report)
    visible_count = _requested_visible_limit(choose, default=limit)
    visible = choices[:visible_count]
    if not as_json:
        _print_channel_choices(run.report, visible)

    selected = ()
    requested_choice = choose
    if requested_choice is None and not as_json:
        while True:
            more_hint = ", type more" if len(visible) < len(choices) else ""
            requested_choice = click.prompt(
                (
                    f"Choose channels [1-{len(visible)}] "
                    f"(commas allowed){more_hint}, or press Enter to cancel"
                ),
                default="",
                show_default=False,
            ).strip()
            if requested_choice.casefold() != "more":
                break
            previous_count = len(visible)
            visible = choices[: min(len(choices), previous_count + 3)]
            _print_channel_choices(
                run.report,
                visible[previous_count:],
                show_heading=False,
                start=previous_count + 1,
            )
    if requested_choice:
        selected = _resolve_choices(visible, requested_choice)

    creations = []
    for angle in selected:
        name = channel_name or angle.suggested_channel_names[0]
        folder = channel_id
        should_create = bool(folder)
        if not as_json:
            name = click.prompt(f"Channel name for {angle.name}", default=name)
            folder = click.prompt("Channel folder", default=_slug(name))
            if visual_preset is None:
                visual_preset = _prompt_visual_preset()
                visual_strength = _prompt_visual_strength(visual_strength)
            should_create = click.confirm("Create this channel now?", default=True)
        else:
            visual_preset = visual_preset or DEFAULT_VISUAL_PRESET
        if should_create:
            try:
                creation = create_channel_from_niche(
                    settings.content_root,
                    run.report,
                    angle_id=angle.angle_id,
                    channel_id=folder or _slug(name),
                    channel_name=name,
                    visual_preset=visual_preset,
                    visual_strength=visual_strength,
                )
            except (NicheChannelError, OSError, UnicodeError, ValueError) as exc:
                raise click.ClickException(str(exc)) from exc
            creations.append(creation)
            if not as_json:
                click.secho(
                    f"Channel created: {creation.channel_name}",
                    fg="green",
                    bold=True,
                )
                click.echo(f"path: {creation.channel_path}")
                click.echo(
                    f"strategy: {creation.channel_path / 'strategy' / 'channel-strategy.yaml'}"
                )
                click.echo(
                    f"market profile: {creation.channel_path / 'strategy' / 'market-profile.yaml'}"
                )
                click.echo(f"visual preset: {visual_preset_label(visual_preset)}")
                click.echo(f"next: obify next-video {creation.channel_id}")

    if as_json:
        selected_ids = [angle.angle_id for angle in selected]
        click.echo(
            json.dumps(
                {
                    "report": asdict(run.report),
                    "report_path": str(run.report_path),
                    "choices": [angle.angle_id for angle in choices],
                    "selected_angle_id": selected_ids[0] if len(selected_ids) == 1 else None,
                    "selected_angle_ids": selected_ids,
                    "channel_path": (
                        str(creations[0].channel_path) if len(creations) == 1 else None
                    ),
                    "channel_paths": [str(item.channel_path) for item in creations],
                },
                indent=2,
                sort_keys=True,
            )
        )
    elif not creations:
        click.echo("No channel was created. Your niche recommendations are saved for later.")

def _prompt_visual_preset() -> str:
    console = Console(file=click.get_text_stream("stdout"), highlight=False)
    console.print()
    console.print(Text("Pick a starting visual format", style="bold"))
    choices = visual_preset_choices()
    for number, preset in enumerate(choices, start=1):
        default = " (default)" if preset.preset_id == DEFAULT_VISUAL_PRESET else ""
        console.print(f"{number}. {preset.label}{default} - {preset.description}")
    selected = click.prompt(
        "Visual format",
        default=str(VISUAL_PRESET_IDS.index(DEFAULT_VISUAL_PRESET) + 1),
        show_default=False,
    ).strip()
    if selected.isdigit():
        index = int(selected)
        if 1 <= index <= len(choices):
            return choices[index - 1].preset_id
    normalized = selected.strip().lower().replace("-", "_")
    if normalized in VISUAL_PRESET_IDS:
        return normalized
    raise click.ClickException("Choose a visual format number or preset id from the displayed list.")


def _prompt_visual_strength(default: str) -> str:
    return click.prompt(
        "Style lock",
        default=default,
        type=click.Choice(VISUAL_STRENGTHS),
        show_choices=True,
    )

def _creator_choices(report: NicheDiscoveryReport) -> tuple[NicheAngle, ...]:
    ordered_ids = tuple(
        dict.fromkeys(
            (
                *((report.recommended_angle_id,) if report.recommended_angle_id else ()),
                *report.alternative_angle_ids,
                *(angle.angle_id for angle in report.angles),
            )
        )
    )
    return tuple(angle for angle_id in ordered_ids if (angle := report.angle(angle_id)) is not None)


def _print_channel_choices(
    report: NicheDiscoveryReport,
    choices: tuple[NicheAngle, ...],
    *,
    show_heading: bool = True,
    start: int = 1,
) -> None:
    console = Console(file=click.get_text_stream("stdout"), highlight=False)
    console.print()
    if show_heading:
        console.print(Text("Which channel should you build?", style="bold"))
    for number, angle in enumerate(choices, start=start):
        label = "Recommended" if angle.angle_id == report.recommended_angle_id else "Alternative"
        evidence = angle.evidence_summary or "This direction still needs creator judgment."
        risk = angle.risks[0] if angle.risks else "Keep the channel promise specific."
        body = Group(
            Text(angle.channel_promise, style="bold"),
            Text(f"For: {angle.target_audience}"),
            Text(f"Why it is different: {angle.differentiation}"),
            Text(f"Content pillars: {', '.join(angle.content_pillars)}"),
            Text(f"Evidence fit: {evidence}"),
            Text(f"Watch out: {risk}"),
            Text(f"Suggested name: {angle.suggested_channel_names[0]}"),
        )
        console.print(
            Panel(
                body,
                title=f"{number}. {angle.name} [{label}]",
                border_style="green" if label == "Recommended" else "cyan",
            )
        )
    if report.rationale:
        console.print(Text(f"Why Obify recommends it: {report.rationale}"))


def _resolve_choices(
    choices: tuple[NicheAngle, ...],
    choice: str,
) -> tuple[NicheAngle, ...]:
    return tuple(_resolve_choice(choices, token) for token in _choice_tokens(choice))


def _requested_visible_limit(choice: str | None, *, default: int) -> int:
    tokens = _choice_tokens(choice)
    numbers = tuple(int(value) for value in tokens if value.isdigit())
    if any(not value.isdigit() for value in tokens):
        return 8
    return min(8, max((default, *numbers)))


def _choice_tokens(choice: str | None) -> tuple[str, ...]:
    if not choice:
        return ()
    return tuple(dict.fromkeys(value.strip() for value in choice.split(",") if value.strip()))


def _resolve_choice(choices: tuple[NicheAngle, ...], choice: str) -> NicheAngle:
    normalized = choice.strip()
    if normalized.isdigit():
        number = int(normalized)
        selected = choices[number - 1] if 1 <= number <= len(choices) else None
    else:
        selected = next((angle for angle in choices if angle.angle_id == normalized), None)
    if selected is None:
        raise click.ClickException("Choose 1, 2, 3, or one of the displayed angle IDs.")
    return selected


def _slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.casefold()).strip("-")
    return slug[:64].rstrip("-") or "new-channel"
