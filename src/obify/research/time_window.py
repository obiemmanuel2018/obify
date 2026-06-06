from __future__ import annotations

from datetime import datetime, timedelta

from obify.core.settings import ResearchSettings
from obify.research.models import ResearchRequest


def resolve_time_window(
    request: ResearchRequest,
    settings: ResearchSettings | None,
) -> tuple[datetime, datetime] | None:
    if not settings or not settings.time_window:
        return None
    cutoff = _parse_datetime(request.reporting_cutoff)
    if cutoff is None:
        return None
    window = settings.time_window
    if window == "daily":
        start = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
    elif window == "weekly":
        day_start = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
        start = day_start - timedelta(days=day_start.weekday())
    elif window == "monthly":
        start = cutoff.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        return None
    return start, cutoff


def time_window_instruction(
    settings: ResearchSettings | None,
    resolved: tuple[datetime, datetime] | None,
) -> str | None:
    if not settings or not settings.time_window:
        return None
    if resolved is None:
        return (
            f"Research time window: focus on the current {settings.time_window} reporting "
            "window. Use older sources only for background or long-running context."
        )
    start, cutoff = resolved
    return (
        "Research time window: focus on developments from "
        f"{format_datetime(start)} through {format_datetime(cutoff)} "
        f"(the current {settings.time_window} reporting window). Use older sources only "
        "for background or long-running context."
    )


def format_datetime(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
