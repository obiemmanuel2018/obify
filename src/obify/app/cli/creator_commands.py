"""Creator-facing orchestration commands."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import click
from rich.console import Console, Group
from rich.panel import Panel
from rich.text import Text

from obify.agents.runtime import agent_timeout_sec
from obify.app.cli.creator_progress import CreatorProgress
from obify.app.cli.root import cli, project_settings
from obify.app.next_video import (
    CreatorRecommendation,
    NextVideoError,
    NextVideoOptions,
    NextVideoOrchestrator,
    NextVideoRunResult,
)
from obify.app.next_video_setup import (
    NextVideoSetupAnswers,
    NextVideoSetupError,
    apply_guided_next_video_setup,
    guided_setup_required,
)
from obify.app.projects import load_project_config
from obify.intelligence.channel.channel_memory import ChannelStrategyValidationError
from obify.intelligence.strategy.creator_backlog import (
    CreatorBacklogError,
    mark_creator_video_episode,
    save_creator_video_choices,
)
from obify.intelligence.market import MarketProfileError
from obify.intelligence.strategy.preview_selection import select_previewed_opportunity
from obify.storage import ChannelRef

_CREATOR_PAGE_SIZE = 3
_CREATOR_POOL_SIZE = 9


@cli.command(name="next-video")
@click.argument("channel_id")
@click.option(
    "--refresh",
    is_flag=True,
    help="Collect fresh public and connected owner YouTube evidence.",
)
@click.option("--json", "as_json", is_flag=True, help="Return structured output without prompts.")
@click.option("--choose", default=None, help="Choose numbers or IDs, separated by commas.")
@click.option("--limit", type=click.IntRange(3, 9), default=3, show_default=True)
@click.option("--episode-id", default=None, help="Create an episode with this folder ID.")
@click.option("--plan", "plan_now", is_flag=True, help="Plan the newly created episode.")
@click.pass_context
def next_video_cmd(
    ctx: click.Context,
    channel_id: str,
    refresh: bool,
    as_json: bool,
    choose: str | None,
    limit: int,
    episode_id: str | None,
    plan_now: bool,
) -> None:
    """Find, compare, and choose this channel's next video."""

    choice_tokens = _choice_tokens(choose)
    if episode_id and not choose:
        raise click.UsageError("--episode-id requires --choose")
    if episode_id and len(choice_tokens) != 1:
        raise click.UsageError("--episode-id supports exactly one --choose value")
    if plan_now and not episode_id:
        raise click.UsageError("--plan requires --episode-id")
    if as_json and plan_now:
        raise click.UsageError("--json cannot be combined with --plan")

    channel = _channel_ref(ctx, channel_id)
    try:
        if guided_setup_required(channel):
            if as_json:
                raise NextVideoSetupError(
                    "Channel setup is incomplete. Run obify next-video interactively once."
                )
            _run_guided_setup(channel)
        config = load_project_config(channel.root / "videos" / "__next_video__").channel_config
        market_researcher, opportunity_strategist = _configured_agents(ctx, config)
    except (
        ChannelStrategyValidationError,
        NextVideoError,
        NextVideoSetupError,
        MarketProfileError,
        OSError,
        UnicodeError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc

    requested_limit = _requested_visible_limit(choose, default=limit)
    result = _run_recommendation_page(
        ctx,
        channel,
        config,
        market_researcher=market_researcher,
        opportunity_strategist=opportunity_strategist,
        refresh=refresh,
        limit=requested_limit,
        as_json=as_json,
    )
    if not as_json:
        _print_owner_connection_hint(channel.channel_id, result)
        _print_recommendations(channel.channel_id, result.recommendations)

    requested_choice = choose
    if requested_choice is None and not as_json:
        while True:
            more_hint = ", type more" if result.has_more else ""
            requested_choice = click.prompt(
                (
                    f"Choose videos [1-{len(result.recommendations)}] "
                    f"(commas allowed){more_hint}, or press Enter to cancel"
                ),
                default="",
                show_default=False,
            ).strip()
            if requested_choice.casefold() != "more":
                break
            previous_count = len(result.recommendations)
            next_limit = min(
                result.opportunity_count,
                previous_count + _CREATOR_PAGE_SIZE,
            )
            result = _run_recommendation_page(
                ctx,
                channel,
                config,
                market_researcher=market_researcher,
                opportunity_strategist=opportunity_strategist,
                refresh=False,
                limit=next_limit,
                as_json=False,
            )
            _print_recommendations(
                channel.channel_id,
                result.recommendations[previous_count:],
                show_heading=False,
            )

    selected = ()
    if requested_choice:
        selected = _resolve_choices(result.recommendations, requested_choice)
        try:
            save_creator_video_choices(
                channel,
                tuple(item.opportunity_id for item in selected),
                current_evidence_map_id=result.evidence_map_id,
            )
        except (CreatorBacklogError, OSError, UnicodeError) as exc:
            raise click.ClickException(str(exc)) from exc
        if not as_json:
            label = "video idea" if len(selected) == 1 else "video ideas"
            click.secho(
                f"Saved {len(selected)} {label} to the content backlog.",
                fg="green",
                bold=True,
            )

    episode_paths: list[Path] = []
    should_create = bool(episode_id)
    if selected and not as_json and episode_id is None:
        prompt = (
            "Create this episode now?"
            if len(selected) == 1
            else f"Create episodes for these {len(selected)} saved ideas now?"
        )
        should_create = click.confirm(prompt, default=len(selected) == 1)
    if selected and should_create:
        for item in selected:
            try:
                select_previewed_opportunity(
                    channel,
                    item.opportunity_id,
                    current_evidence_map_id=result.evidence_map_id,
                )
                episode_path = _create_selected_episode(
                    ctx,
                    channel,
                    item,
                    episode_id=episode_id if len(selected) == 1 else None,
                    interactive=not as_json,
                )
                mark_creator_video_episode(channel, item.opportunity_id, episode_path.name)
            except (ValueError, OSError, UnicodeError) as exc:
                raise click.ClickException(str(exc)) from exc
            episode_paths.append(episode_path)
            if not as_json:
                click.secho(f"Episode created: {episode_path.name}", fg="green")
                click.echo(f"path: {episode_path}")

    episode_path = episode_paths[0] if len(episode_paths) == 1 else None
    should_plan = plan_now
    if episode_path is not None and not as_json and not plan_now:
        should_plan = click.confirm(
            "Plan this video now? This may use research and creative providers.",
            default=False,
        )
    if should_plan and episode_path is not None:
        from obify.app.cli.commands import run_guided_plan_entrypoint

        run_guided_plan_entrypoint(
            ctx,
            episode_path,
            title=None,
            prompt=None,
            prompt_file=None,
            production_mode=None,
        )

    if as_json:
        payload = result.to_dict()
        selected_ids = [item.opportunity_id for item in selected]
        payload.update(
            {
                "selected_opportunity_id": selected_ids[0] if len(selected_ids) == 1 else None,
                "selected_opportunity_ids": selected_ids,
                "episode_path": str(episode_path) if episode_path else None,
                "episode_paths": [str(path) for path in episode_paths],
                "planned": bool(should_plan and episode_path is not None),
            }
        )
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
    elif not selected:
        click.echo("Nothing was selected. Your recommendations are saved for later.")
    elif not episode_paths:
        click.echo("Choices saved. Run next-video again when you are ready to create them.")
    elif not should_plan:
        for path in episode_paths:
            click.echo(f'next: obify plan "{path.resolve()}"')


def _run_recommendation_page(
    ctx: click.Context,
    channel: ChannelRef,
    config: dict,
    *,
    market_researcher,
    opportunity_strategist,
    refresh: bool,
    limit: int,
    as_json: bool,
) -> NextVideoRunResult:
    loader = CreatorProgress(enabled=not as_json)
    try:
        loader.start()
        result = NextVideoOrchestrator(
            channel,
            project_settings(ctx),
            market_researcher=market_researcher,
            opportunity_strategist=opportunity_strategist,
            channel_config=config,
            progress=loader.advance if not as_json else None,
        ).run(
            NextVideoOptions(
                refresh=refresh,
                limit=limit,
                pool_size=_CREATOR_POOL_SIZE,
                agent_fallback="block",
                agent_timeout_sec=agent_timeout_sec(config),
            )
        )
        loader.complete(
            f"{_count_word(len(result.recommendations))} recommendations prepared",
            details=_reuse_messages(result),
        )
        return result
    except (NextVideoError, NextVideoSetupError, MarketProfileError, OSError, UnicodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise click.ClickException(
            "Obify could not prepare creator-ready recommendations. "
            f"Your completed evidence is saved; retry this command. Details: {exc}"
        ) from exc
    finally:
        loader.stop()


def _requested_visible_limit(choice: str | None, *, default: int) -> int:
    tokens = _choice_tokens(choice)
    numbers = tuple(int(value) for value in tokens if value.isdigit())
    if any(not value.isdigit() for value in tokens):
        return _CREATOR_POOL_SIZE
    return min(_CREATOR_POOL_SIZE, max((default, *numbers)))


def _choice_tokens(choice: str | None) -> tuple[str, ...]:
    if not choice:
        return ()
    return tuple(dict.fromkeys(value.strip() for value in choice.split(",") if value.strip()))


def _count_word(value: int) -> str:
    words = {1: "One", 2: "Two", 3: "Three"}
    return words.get(value, str(value))


def _run_guided_setup(channel: ChannelRef) -> None:
    click.secho("Let us set up this channel first.", fg="cyan", bold=True)
    answers = NextVideoSetupAnswers(
        niche=click.prompt("What is the channel about?"),
        audience=click.prompt("Who is it for?"),
        viewer_gain=click.prompt("What should viewers gain?"),
        own_channel_id=(
            click.prompt(
                "Public YouTube channel ID (optional)",
                default="",
                show_default=False,
            ).strip()
            or None
        ),
    )
    apply_guided_next_video_setup(channel, answers)
    click.secho("Channel intelligence setup complete.", fg="green")


def _reuse_messages(result: NextVideoRunResult) -> tuple[str, ...]:
    return (
        _owner_sync_detail(result),
        (
            "Reused recent YouTube evidence"
            if result.scan_reused
            else "Collected fresh public YouTube evidence"
        ),
        (
            "Reused completed market analysis"
            if result.evidence_map_reused
            else "Completed fresh market analysis"
        ),
        (
            "Reused creator-ready recommendations"
            if result.queue_reused and result.preview_reused
            else (
                "Reused ranking; prepared missing creator previews"
                if result.queue_reused
                else "Created creator-ready recommendations"
            )
        ),
    )


def _owner_sync_detail(result: NextVideoRunResult) -> str:
    if result.owner_sync_warning:
        return result.owner_sync_warning
    if result.owner_sync_status == "synced":
        return f"Synchronized owner analytics for {result.owner_sync_video_count} videos"
    if result.owner_sync_status == "reused":
        return f"Reused owner analytics for {result.owner_sync_video_count} videos"
    return "Using public evidence; private channel analytics are not connected"


def _print_owner_connection_hint(
    channel_id: str,
    result: NextVideoRunResult,
) -> None:
    if result.owner_sync_status != "not_connected":
        return
    click.secho("TIP Private channel analytics are not connected.", fg="cyan", bold=True)
    click.echo(
        "    Recommendations are using public YouTube evidence and your channel strategy."
    )
    click.echo("    For more personalized recommendations, run:")
    click.secho(f"    obify youtube connect {channel_id}", fg="cyan")

def _configured_agents(ctx: click.Context, config: dict):
    from obify.app.cli.commands import _v2_agent_registry_for_settings

    try:
        registry = _v2_agent_registry_for_settings(config, project_settings(ctx))
    except Exception as exc:
        raise NextVideoSetupError(
            "Creative intelligence is not configured. Add the provider API key selected "
            "by channel.yaml, then retry."
        ) from exc
    market_researcher = registry.get("market_researcher") if registry else None
    opportunity_strategist = registry.get("opportunity_strategist") if registry else None
    if market_researcher is None or opportunity_strategist is None:
        raise NextVideoSetupError(
            "Enable market_researcher and opportunity_strategist in channel.yaml."
        )
    return market_researcher, opportunity_strategist


def _print_recommendations(
    channel_id: str,
    recommendations: tuple[CreatorRecommendation, ...],
    *,
    show_heading: bool = True,
) -> None:
    console = Console(file=click.get_text_stream("stdout"), highlight=False)
    console.print()
    if show_heading:
        console.print(Text(f"What should {channel_id} create next?", style="bold"))
        console.print(
            Text(
                "Priority follows the overall opportunity score; confidence shows how certain "
                "the supporting evidence is.",
                style="dim",
            )
        )
    for item in recommendations:
        confidence = item.confidence_label
        if item.confidence is not None:
            confidence += f" ({item.confidence:.0%})"
        score = (
            f"{item.opportunity_score * 100:.0f}/100"
            if item.opportunity_score is not None
            else "Not available"
        )
        lines = [
            *_creator_card_section("Title direction", item.starting_title, body_style="bold"),
            *_creator_card_section(
                "Decision snapshot",
                "\n".join(
                    (
                        f"Priority rank: #{item.number}",
                        f"Opportunity score: {score}",
                        f"Recommendation confidence: {confidence}",
                    )
                ),
            ),
            *_creator_card_section("Viewer promise", item.viewer_promise),
            *_creator_card_section("Why it fits", item.why_it_fits),
            *_creator_card_section("Channel fit", item.channel_fit),
            *_creator_card_section("Owner history", _owner_history_summary(item)),
            *_creator_card_section("Main risk", item.selection_risk),
        ]
        body = Group(*lines)
        console.print(Panel(body, title=f"{item.number}. {item.topic}", border_style="cyan"))


def _creator_card_section(
    heading: str,
    body: str,
    *,
    body_style: str | None = None,
) -> tuple[Text, ...]:
    return (
        Text(heading, style="bold cyan"),
        Text(body, style=body_style),
        Text(),
    )


def _owner_history_summary(item: CreatorRecommendation) -> str:
    if item.owner_evidence_status == "insufficient":
        return (
            f"Insufficient: {item.owner_history_video_count}/"
            f"{item.owner_history_required_count} comparable uploads. "
            "Owner performance is not used in this ranking yet."
        )
    if item.owner_evidence_status == "unavailable":
        return "Unavailable. This ranking uses public evidence and channel strategy."

    explanation = item.owner_evidence_explanation or "No owner-history explanation is available."
    details = []
    if item.owner_evidence_status == "applied":
        details.append("used in ranking")
    elif item.owner_evidence_status == "no_match":
        details.append("no sufficiently similar upload; not used in ranking")
    if item.owner_evidence_score is not None:
        details.append(f"channel-relative fit {item.owner_evidence_score:.0%}")
    if item.owner_evidence_confidence is not None:
        details.append(f"evidence coverage {item.owner_evidence_confidence:.0%}")
    if details:
        explanation += f" ({'; '.join(details)})"
    return explanation


def _resolve_choices(
    recommendations: tuple[CreatorRecommendation, ...],
    choice: str,
) -> tuple[CreatorRecommendation, ...]:
    tokens = _choice_tokens(choice)
    if not tokens:
        return ()
    return tuple(_resolve_choice(recommendations, token) for token in tokens)


def _resolve_choice(
    recommendations: tuple[CreatorRecommendation, ...],
    choice: str,
) -> CreatorRecommendation:
    normalized = choice.strip()
    if normalized.isdigit():
        number = int(normalized)
        selected = next((item for item in recommendations if item.number == number), None)
    else:
        selected = next(
            (item for item in recommendations if item.opportunity_id == normalized),
            None,
        )
    if selected is None:
        maximum = len(recommendations)
        raise click.ClickException(
            f"Choose a displayed number from 1 to {maximum}, or a displayed opportunity ID."
        )
    if not selected.ready:
        raise click.ClickException("That recommendation still needs review and cannot be selected.")
    return selected


def _create_selected_episode(
    ctx: click.Context,
    channel: ChannelRef,
    selected: CreatorRecommendation,
    *,
    episode_id: str | None,
    interactive: bool,
) -> Path:
    from obify.app.cli.commands import _clean_workspace_slug, _create_episode_workspace

    title = selected.starting_title
    suggested_slug = _slug(title)
    if interactive:
        title = click.prompt("Episode title", default=title)
        suggested_slug = _slug(title)
        episode_id = click.prompt("Episode folder", default=suggested_slug)
    slug = _clean_workspace_slug(episode_id or suggested_slug, label="episode id")
    episode = (channel.root / "videos" / slug).resolve()
    if episode.exists():
        raise click.ClickException(
            f"Episode already exists: {episode}. Choose another episode folder."
        )
    source = (
        f"Selected opportunity: {selected.opportunity_id}\n\n"
        f"Topic: {selected.topic}\n\n"
        f"Viewer promise: {selected.viewer_promise}\n\n"
        f"Opening hook: {selected.opening_hook}\n"
    )
    _create_episode_workspace(
        episode,
        channel_id=channel.channel_id,
        episode_id=slug,
        title=title,
        prompt=source,
        production_mode="ffmpeg",
        selected_opportunity_id=selected.opportunity_id,
        force=False,
    )
    return episode


def _channel_ref(ctx: click.Context, channel_id: str) -> ChannelRef:
    slug = channel_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", slug):
        raise click.BadParameter("channel id must be a simple folder name")
    root = project_settings(ctx).content_root / "channels" / slug
    if not root.exists():
        raise click.ClickException(
            f"Channel does not exist: {root}. Run: obify init channel {slug}"
        )
    return ChannelRef(root=root, channel_id=slug)


def _slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.casefold()).strip("-")
    return slug[:64].rstrip("-") or "next-video"
